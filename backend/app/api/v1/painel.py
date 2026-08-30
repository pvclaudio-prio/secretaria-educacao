"""Painel da CRE: fila com SLA, inconsistências e motor de convocação.

É a aplicação que o briefing diz não existir hoje — o painel que mostra, por
unidade e por criança, há quanto tempo uma vaga está aguardando confirmação, e
que aponta as inconsistências entre opções de um mesmo cadastro sem checagem
manual linha a linha.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.deps import get_cliente_ia, get_db, get_processo_vigente
from app.models.convocacao import Convocacao, ConvocacaoTentativa
from app.models.enums import DesfechoTentativa, StatusConvocacao
from app.models.inscricao import Inscricao, InscricaoOpcao
from app.models.processo import Processo
from app.schemas.comum import PreviewSaida
from app.services import classificacao, convocacao, eventos, fila
from app.services import notificacao as servico_notificacao
from app.services.ia_client import ClienteIA

router = APIRouter(prefix="/painel", tags=["Painel da CRE"])


@router.get("/fila", response_model=list[dict])
def listar_fila(
    cre: int | None = Query(default=None, ge=1, le=11),
    unidade_id: int | None = None,
    semaforo: str | None = Query(default=None, pattern="^(VERDE|AMBAR|VERMELHO)$"),
    limite: int = Query(default=200, ge=1, le=2000),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Vagas aguardando resposta, com o relógio de cada uma correndo."""
    return [asdict(item) for item in fila.listar_fila(
        db, cre=cre, unidade_id=unidade_id, semaforo=semaforo, limite=limite
    )]


@router.get("/resumo", response_model=dict)
def resumo(db: Session = Depends(get_db)) -> dict:
    """Contagens de topo do painel."""
    return fila.resumo_fila(db)


@router.get("/inconsistencias", response_model=dict)
def inconsistencias(
    base: str = Query(default="viva", pattern="^(viva|historica)$"),
    ano: int | None = None,
    db: Session = Depends(get_db),
) -> dict:
    """Achados do detector (Gap 2).

    Com `base=historica` roda as mesmas regras sobre 2021-2025, o que serve de
    calibração: o detector precisa reencontrar as 668 inscrições com
    "Selecionado" e "Lista de espera" simultâneos e os 36 casos de dupla
    seleção que o briefing aponta.
    """
    if base == "historica":
        medido = fila.detectar_historico(db)
        return {
            "base": "historica",
            "medido": medido,
            "esperado_briefing": {
                "selecionado_e_espera_pct": 0.2,
                "observacao": (
                    "O briefing indica ~0,2% das inscrições com uma opção "
                    "Selecionada enquanto outra segue em Lista de espera."
                ),
            },
            "confere": abs(medido["pct_selecionado_e_espera"] - 0.2) < 0.05,
        }

    achados = fila.detectar(db, ano=ano)
    por_regra: dict[str, int] = {}
    for achado in achados:
        por_regra[achado.regra] = por_regra.get(achado.regra, 0) + 1
    return {
        "base": "viva",
        "total": len(achados),
        "por_regra": por_regra,
        "achados": [asdict(a) for a in achados[:200]],
    }


# --------------------------------------------------------------------------
# Convocação (Eixo 3)
# --------------------------------------------------------------------------


@router.get("/convocacoes/{convocacao_id}", response_model=dict)
def obter_convocacao(convocacao_id: int, db: Session = Depends(get_db)) -> dict:
    registro = db.get(Convocacao, convocacao_id)
    if registro is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "convocação não encontrada")

    inscricao = db.get(Inscricao, registro.inscricao_id)
    opcao = db.get(InscricaoOpcao, registro.opcao_id)
    return {
        "id": registro.id,
        "status": registro.status,
        "protocolo": inscricao.protocolo if inscricao else None,
        "crianca": inscricao.dependente.nome if inscricao else None,
        "unidade": opcao.unidade.nome if opcao else None,
        "classificacao": registro.classificacao,
        "dt_convocacao": registro.dt_convocacao,
        "dt_contato": registro.dt_contato,
        "prazo_contato": registro.prazo_contato,
        "prazo_validacao": registro.prazo_validacao,
        "motivo_encerramento": registro.motivo_encerramento,
        "tentativas": [
            {
                "id": t.id,
                "dia": t.dia,
                "sequencia": t.sequencia,
                "canal": t.canal,
                "janela": t.janela,
                "agendada_para": t.agendada_para,
                "executada_em": t.executada_em,
                "desfecho": t.desfecho,
                "observacao": t.observacao,
                "notificacao_id": t.notificacao_id,
            }
            for t in sorted(registro.tentativas, key=lambda t: t.agendada_para)
        ],
    }


@router.post("/convocacoes/{convocacao_id}/tentativas/{tentativa_id}", response_model=dict)
def registrar_tentativa(
    convocacao_id: int,
    tentativa_id: int,
    desfecho: str = Body(embed=True),
    observacao: str | None = Body(default=None, embed=True),
    db: Session = Depends(get_db),
    processo: Processo = Depends(get_processo_vigente),
) -> dict:
    """Registra o resultado de uma tentativa de contato.

    `ATENDEU` inicia o prazo de comparecimento em dias úteis;
    `CONTATO_INVALIDO` marca o responsável para a fila de atualização
    cadastral, fechando o ciclo com a causa raiz da convocação demorada.
    """
    tentativa = db.get(ConvocacaoTentativa, tentativa_id)
    if tentativa is None or tentativa.convocacao_id != convocacao_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "tentativa não encontrada")
    if desfecho not in {d.value for d in DesfechoTentativa}:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, f"desfecho inválido: {desfecho}"
        )

    registro = convocacao.registrar_tentativa(
        db,
        tentativa,
        desfecho,
        observacao=observacao,
        prazo_validacao_dias_uteis=processo.prazo_validacao_dias_uteis,
    )
    db.commit()
    return {
        "convocacao_id": registro.id,
        "status": registro.status,
        "prazo_validacao": registro.prazo_validacao,
        "dt_contato": registro.dt_contato,
    }


@router.post("/convocacoes/{convocacao_id}/preview", response_model=PreviewSaida)
def preview_convocacao(
    convocacao_id: int,
    tentativa_id: int | None = None,
    usar_ia: bool = True,
    db: Session = Depends(get_db),
    cliente: ClienteIA | None = Depends(get_cliente_ia),
) -> PreviewSaida:
    """Gera a pré-visualização da mensagem nos 4 canais. **Nada é enviado.**"""
    registro = db.get(Convocacao, convocacao_id)
    if registro is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "convocação não encontrada")

    inscricao = db.get(Inscricao, registro.inscricao_id)
    opcao = db.get(InscricaoOpcao, registro.opcao_id)
    if inscricao is None or opcao is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "inscrição da convocação ausente")

    responsavel = inscricao.dependente.responsavel
    contexto = {
        "responsavel": responsavel.nome,
        "crianca": inscricao.dependente.nome,
        "unidade": opcao.unidade.nome,
        "endereco_unidade": opcao.unidade.logradouro,
        "bairro_unidade": opcao.unidade.bairro,
        "grupamento": inscricao.grupamento,
        "turno": inscricao.turno,
        "prazo": registro.prazo_validacao or registro.prazo_contato,
        "protocolo": inscricao.protocolo,
        "distancia_km": opcao.distancia_km,
    }

    corpo_ia = None
    if usar_ia:
        from app.services.ia_insight import redigir_mensagem

        corpo_ia = redigir_mensagem(contexto, cliente=cliente)

    mensagens = servico_notificacao.montar_convocacao(
        responsavel, inscricao, registro, opcao.unidade.nome, corpo_ia=corpo_ia
    )
    persistidas = servico_notificacao.persistir(
        db,
        mensagens,
        tipo=servico_notificacao.TIPO_CONVOCACAO,
        responsavel_id=responsavel.id,
        inscricao_id=inscricao.id,
        convocacao_id=registro.id,
        metadados={"tentativa_id": tentativa_id},
    )
    if tentativa_id:
        tentativa = db.get(ConvocacaoTentativa, tentativa_id)
        if tentativa is not None:
            escolhida = next(
                (n for n in persistidas if n.canal == tentativa.canal), None
            )
            if escolhida is not None:
                tentativa.notificacao_id = escolhida.id
    db.commit()

    return PreviewSaida(
        contexto=contexto,
        mensagens=persistidas,
        gerado_por_ia=corpo_ia is not None,
    )


@router.post("/processar-vencidas", response_model=dict)
def processar_vencidas(
    db: Session = Depends(get_db),
    processo: Processo = Depends(get_processo_vigente),
    referencia: datetime | None = None,
) -> dict:
    """Encerra convocações vencidas e promove o próximo de cada fila.

    É o job que automatiza o que hoje é feito à mão: quem não foi localizado em
    3 dias sai da lista e a vaga passa adiante, com tudo rastreado.
    """
    resultado = classificacao.processar_vencidas(db, processo, momento=referencia)
    db.commit()
    return resultado


@router.post("/opcoes/{opcao_id}/liberar", response_model=dict)
def liberar_vaga(
    opcao_id: int,
    motivo: str = Body(default="Liberação manual pela CRE", embed=True),
    db: Session = Depends(get_db),
    processo: Processo = Depends(get_processo_vigente),
) -> dict:
    """Libera uma vaga e convoca o próximo da fila daquela unidade."""
    opcao = db.get(InscricaoOpcao, opcao_id)
    if opcao is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "opção não encontrada")

    registro = db.execute(
        select(Convocacao).where(Convocacao.opcao_id == opcao_id)
    ).scalar_one_or_none()
    if registro is not None and registro.status in {
        str(StatusConvocacao.AGUARDANDO_CONTATO),
        str(StatusConvocacao.CONTATADO),
    }:
        convocacao.recusar(db, registro, motivo=motivo)

    promovida = classificacao.promover_proximo(db, opcao, processo)
    db.commit()
    return {
        "opcao_liberada": opcao_id,
        "promovido": promovida.id if promovida else None,
        "motivo": motivo,
    }


@router.get("/opcoes/{opcao_id}/historico", response_model=list[dict])
def historico_da_opcao(opcao_id: int, db: Session = Depends(get_db)) -> list[dict]:
    """Linha do tempo completa de uma opção — a prova do Gap 1 fechado."""
    if db.get(InscricaoOpcao, opcao_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "opção não encontrada")
    return [
        {
            "situacao_de": evento.situacao_de,
            "situacao_para": evento.situacao_para,
            "ocorrido_em": evento.ocorrido_em,
            "ator": evento.ator,
            "motivo": evento.motivo,
            "payload": evento.payload,
        }
        for evento in eventos.historico(db, opcao_id)
    ]

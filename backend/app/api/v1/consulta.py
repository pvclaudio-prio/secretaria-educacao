"""Consulta pública do resultado e validação da vaga pela família.

Espelha a tela "Consulta Resultado Creche" do matricula.rio: busca por número
de inscrição e data de nascimento, **ou** por nome do candidato, data de
nascimento e nome da filiação.

Acrescenta o que hoje não existe: a família enxerga o mesmo relógio que a CRE.
O histórico de status com data responde, do lado do cidadão, a pergunta que o
Gap 1 deixa em aberto — desde quando esta vaga está esperando resposta.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.v1.deps import get_cliente_ia, get_db, get_processo_vigente
from app.core.feriados import dias_uteis_entre
from app.core.texto import normalizar
from app.models.convocacao import Convocacao
from app.models.enums import (
    SITUACOES_SELECIONADAS,
    SituacaoOpcao,
    StatusConvocacao,
    TipoInteracao,
)
from app.models.inscricao import Dependente, Inscricao
from app.models.processo import Processo
from app.schemas.comum import (
    ConsultaEntrada,
    EventoSaida,
    LinhaMemoriaSaida,
    MemoriaCalculoSaida,
    PreviewSaida,
    ResultadoConsulta,
)
from app.services import classificacao, convocacao as servico_convocacao
from app.services import eventos, inscricao as servico_inscricao
from app.services import notificacao as servico_notificacao
from app.services import pontuacao
from app.services.ia_client import ClienteIA

router = APIRouter(prefix="/consulta", tags=["Consulta e Validação"])

#: Rate limit simples em memória: a consulta pública não pode virar ferramenta
#: de varredura da base de crianças.
LIMITE_POR_MINUTO = 20
_janelas: dict[str, deque[float]] = defaultdict(deque)


def _checar_limite(request: Request) -> None:
    ip = request.client.host if request.client else "desconhecido"
    agora = time.monotonic()
    janela = _janelas[ip]
    while janela and agora - janela[0] > 60:
        janela.popleft()
    if len(janela) >= LIMITE_POR_MINUTO:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "muitas consultas em sequência; tente novamente em um minuto",
        )
    janela.append(agora)


def _localizar(db: Session, dados: ConsultaEntrada) -> Inscricao | None:
    """Busca pelos dois caminhos aceitos pelo formulário oficial."""
    consulta = (
        select(Inscricao)
        .join(Dependente, Dependente.id == Inscricao.dependente_id)
        .where(Dependente.dt_nascimento == dados.dt_nascimento)
        .options(selectinload(Inscricao.opcoes), selectinload(Inscricao.respostas))
    )

    if dados.protocolo:
        registro = db.execute(
            consulta.where(Inscricao.protocolo == dados.protocolo.strip())
        ).scalar_one_or_none()
        return registro

    if not (dados.nome_candidato and dados.nome_filiacao):
        return None

    alvo_nome = normalizar(dados.nome_candidato)
    alvo_filiacao = normalizar(dados.nome_filiacao)
    for registro in db.execute(consulta).scalars():
        dependente = registro.dependente
        if normalizar(dependente.nome) != alvo_nome:
            continue
        filiacoes = {
            normalizar(dependente.filiacao1),
            normalizar(dependente.filiacao2),
        }
        if alvo_filiacao in filiacoes:
            return registro
    return None


def _memoria(db: Session, registro: Inscricao) -> MemoriaCalculoSaida:
    memoria = pontuacao.montar_memoria(db, registro)
    processo = db.get(Processo, registro.processo_id)
    return MemoriaCalculoSaida(
        inscricao_id=registro.id,
        protocolo=registro.protocolo,
        processo_ano=processo.ano if processo else 0,
        total_declarado=memoria.total_declarado,
        total_confirmado=memoria.total_confirmado,
        linhas=[
            LinhaMemoriaSaida(
                texto=linha.texto,
                ordem=linha.ordem,
                peso=linha.peso,
                is_criterio_desempate=linha.is_criterio_desempate,
                respondeu_sim=linha.respondeu_sim,
                confirmado=linha.confirmado,
                origem_confirmacao=linha.origem_confirmacao,
                pontos_declarados=linha.pontos_declarados,
                pontos_confirmados=linha.pontos_confirmados,
            )
            for linha in memoria.linhas
        ],
    )


@router.post("", response_model=ResultadoConsulta)
def consultar(
    request: Request,
    dados: ConsultaEntrada = Body(...),
    db: Session = Depends(get_db),
) -> ResultadoConsulta:
    """Resultado da inscrição, com pontuação aberta e histórico de status."""
    _checar_limite(request)
    registro = _localizar(db, dados)
    if registro is None:
        # Mensagem única para os dois casos (não existe / dados divergentes):
        # confirmar a existência de um protocolo permitiria enumerar a base.
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "não encontramos inscrição com os dados informados; confira o número, "
            "a data de nascimento e os nomes digitados",
        )

    selecionadas = {str(s) for s in SITUACOES_SELECIONADAS}
    alocada = next(
        (
            o
            for o in registro.opcoes
            if o.situacao in selecionadas
            or o.situacao == str(SituacaoOpcao.CONFIRMADO)
        ),
        None,
    )
    convocacao_ativa = None
    if alocada is not None:
        convocacao_ativa = db.execute(
            select(Convocacao)
            .where(Convocacao.opcao_id == alocada.id)
            .order_by(Convocacao.dt_convocacao.desc())
            .limit(1)
        ).scalar_one_or_none()

    hoje = eventos.agora().date()
    prazo = (
        convocacao_ativa.prazo_validacao or convocacao_ativa.prazo_contato
        if convocacao_ativa
        else None
    )
    restantes = (
        dias_uteis_entre(hoje, prazo)
        if prazo and prazo >= hoje
        else (-dias_uteis_entre(prazo, hoje) if prazo else None)
    )
    pode_validar = bool(
        convocacao_ativa
        and convocacao_ativa.status
        in {str(StatusConvocacao.AGUARDANDO_CONTATO), str(StatusConvocacao.CONTATADO)}
        and (prazo is None or prazo >= hoje)
    )

    posicao = None
    if alocada is None:
        em_espera = [
            o
            for o in registro.opcoes
            if o.situacao == str(SituacaoOpcao.LISTA_DE_ESPERA)
            and o.classificacao is not None
        ]
        if em_espera:
            posicao = min(o.classificacao for o in em_espera)

    historico: list[EventoSaida] = []
    for opcao in sorted(registro.opcoes, key=lambda o: o.ordem):
        for evento in eventos.historico(db, opcao.id):
            historico.append(
                EventoSaida(
                    situacao_de=evento.situacao_de,
                    situacao_para=evento.situacao_para,
                    ocorrido_em=evento.ocorrido_em,
                    ator=evento.ator,
                    motivo=evento.motivo,
                )
            )
    historico.sort(key=lambda e: e.ocorrido_em)

    servico_inscricao.registrar_interacao(
        db,
        registro.dependente.responsavel,
        TipoInteracao.CONSULTA,
        registro.protocolo,
    )
    db.commit()

    return ResultadoConsulta(
        protocolo=registro.protocolo,
        crianca=registro.dependente.nome,
        grupamento=registro.grupamento,
        turno=registro.turno,
        pontuacao=registro.pontuacao_total,
        situacao=alocada.situacao if alocada else registro.situacao,
        unidade_alocada=alocada.unidade.nome if alocada else None,
        posicao_fila=posicao,
        pode_validar=pode_validar,
        prazo_validacao=prazo,
        dias_uteis_restantes=restantes,
        convocacao_id=convocacao_ativa.id if convocacao_ativa else None,
        memoria=_memoria(db, registro),
        historico=historico,
        opcoes=[
            {
                "ordem": o.ordem,
                "unidade": o.unidade.nome,
                "bairro": o.unidade.bairro,
                "distancia_km": o.distancia_km,
                "situacao": o.situacao,
                "classificacao": o.classificacao,
            }
            for o in sorted(registro.opcoes, key=lambda o: o.ordem)
        ],
    )


@router.post("/convocacoes/{convocacao_id}/validar", response_model=dict)
def validar(
    convocacao_id: int,
    db: Session = Depends(get_db),
) -> dict:
    """A família confirma a vaga.

    Cancela em cascata as demais opções do cadastro, que é a rotina que o
    sistema já faz hoje e precisa continuar valendo.
    """
    registro = db.get(Convocacao, convocacao_id)
    if registro is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "convocação não encontrada")

    if registro.status in {
        str(StatusConvocacao.VALIDADO),
        str(StatusConvocacao.RECUSADO),
    }:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"esta convocação já foi encerrada ({registro.status})",
        )

    hoje = eventos.agora().date()
    prazo = registro.prazo_validacao or registro.prazo_contato
    if prazo is not None and prazo < hoje:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"o prazo de confirmação venceu em {prazo:%d/%m/%Y}; a vaga foi "
            f"oferecida ao próximo candidato da lista",
        )

    servico_convocacao.validar(db, registro)
    inscricao = db.get(Inscricao, registro.inscricao_id)
    if inscricao is not None:
        servico_inscricao.registrar_interacao(
            db,
            inscricao.dependente.responsavel,
            TipoInteracao.VALIDACAO,
            inscricao.protocolo,
        )
    db.commit()
    return {
        "convocacao_id": registro.id,
        "status": registro.status,
        "mensagem": (
            "Matrícula confirmada. As demais opções da sua inscrição foram "
            "canceladas automaticamente."
        ),
    }


@router.post("/convocacoes/{convocacao_id}/recusar", response_model=dict)
def recusar(
    convocacao_id: int,
    motivo: str = Body(default="Recusada pela família", embed=True),
    db: Session = Depends(get_db),
    processo: Processo = Depends(get_processo_vigente),
) -> dict:
    """A família recusa a vaga, que é imediatamente oferecida ao próximo."""
    registro = db.get(Convocacao, convocacao_id)
    if registro is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "convocação não encontrada")
    if registro.status in {
        str(StatusConvocacao.VALIDADO),
        str(StatusConvocacao.RECUSADO),
    }:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"convocação já encerrada ({registro.status})"
        )

    servico_convocacao.recusar(db, registro, motivo=motivo)
    from app.models.inscricao import InscricaoOpcao

    opcao = db.get(InscricaoOpcao, registro.opcao_id)
    promovida = (
        classificacao.promover_proximo(db, opcao, processo) if opcao else None
    )
    db.commit()
    return {
        "convocacao_id": registro.id,
        "status": registro.status,
        "proximo_convocado": promovida.id if promovida else None,
    }


@router.post("/inscricoes/{inscricao_id}/preview", response_model=PreviewSaida)
def preview_da_familia(
    inscricao_id: int,
    usar_ia: bool = True,
    db: Session = Depends(get_db),
    cliente: ClienteIA | None = Depends(get_cliente_ia),
) -> PreviewSaida:
    """Mostra à família como seria a mensagem de convocação. Nada é enviado."""
    registro = db.get(Inscricao, inscricao_id)
    if registro is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "inscrição não encontrada")

    selecionadas = {str(s) for s in SITUACOES_SELECIONADAS}
    alocada = next(
        (o for o in registro.opcoes if o.situacao in selecionadas), None
    )
    if alocada is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "esta inscrição ainda não foi convocada para nenhuma unidade",
        )
    convocacao_ativa = db.execute(
        select(Convocacao).where(Convocacao.opcao_id == alocada.id)
    ).scalar_one_or_none()
    if convocacao_ativa is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "convocação não encontrada")

    responsavel = registro.dependente.responsavel
    contexto = {
        "responsavel": responsavel.nome,
        "crianca": registro.dependente.nome,
        "unidade": alocada.unidade.nome,
        "prazo": convocacao_ativa.prazo_validacao or convocacao_ativa.prazo_contato,
        "protocolo": registro.protocolo,
    }
    corpo_ia = None
    if usar_ia:
        from app.services.ia_insight import redigir_mensagem

        corpo_ia = redigir_mensagem(contexto, cliente=cliente)

    mensagens = servico_notificacao.montar_convocacao(
        responsavel, registro, convocacao_ativa, alocada.unidade.nome, corpo_ia=corpo_ia
    )
    persistidas = servico_notificacao.persistir(
        db,
        mensagens,
        tipo=servico_notificacao.TIPO_CONVOCACAO,
        responsavel_id=responsavel.id,
        inscricao_id=registro.id,
        convocacao_id=convocacao_ativa.id,
    )
    db.commit()
    return PreviewSaida(
        contexto=contexto, mensagens=persistidas, gerado_por_ia=corpo_ia is not None
    )

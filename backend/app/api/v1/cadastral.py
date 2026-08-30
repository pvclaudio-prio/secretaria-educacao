"""Atualização e Qualidade Cadastral: risco de contato e colisão de identidade."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.deps import get_cliente_ia, get_db, get_geocodificador
from app.models.analitico import IdentidadeCandidata
from app.models.enums import FaixaRisco, StatusRevisaoIdentidade
from app.models.inscricao import Responsavel
from app.schemas.comum import PreviewSaida
from app.services import cadastral as servico
from app.services import identidade as servico_identidade
from app.services import notificacao as servico_notificacao
from app.services.geo import Geocodificador
from app.services.ia_client import ClienteIA

router = APIRouter(prefix="/cadastral", tags=["Atualização e Qualidade Cadastral"])

BASE_LINK = "/atualizar"


@router.get("/riscos", response_model=list[dict])
def listar_riscos(
    faixa: str | None = Query(default=None, pattern="^(VERDE|AMBAR|VERMELHO|CRITICO)$"),
    busca: str | None = None,
    limite: int = Query(default=200, ge=1, le=2000),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Responsáveis por risco de desatualização, dos mais críticos primeiro."""
    return [
        asdict(item)
        for item in servico.listar_riscos(db, faixa=faixa, busca=busca, limite=limite)
    ]


@router.get("/riscos/resumo", response_model=dict)
def resumo_riscos(db: Session = Depends(get_db)) -> dict:
    return servico.resumo_riscos(db)


@router.post("/lembretes", response_model=list[PreviewSaida])
def gerar_lembretes(
    responsaveis: list[int] = Body(embed=True),
    usar_ia: bool = Body(default=True, embed=True),
    db: Session = Depends(get_db),
    cliente: ClienteIA | None = Depends(get_cliente_ia),
) -> list[PreviewSaida]:
    """Gera o preview do lembrete de atualização em lote. Nada é enviado."""
    if not responsaveis:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "selecione ao menos um responsável"
        )
    if len(responsaveis) > 200:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "no máximo 200 responsáveis por lote",
        )

    saidas: list[PreviewSaida] = []
    for responsavel_id in responsaveis:
        responsavel = db.get(Responsavel, responsavel_id)
        if responsavel is None:
            continue
        _faixa, _motivo, dias = servico.classificar_risco(responsavel)
        link = f"{BASE_LINK}/{responsavel.token_atualizacao}"
        contexto = {
            "responsavel": responsavel.nome,
            "dias_sem_interacao": dias,
            "link": link,
        }
        corpo_ia = None
        if usar_ia:
            from app.services.ia_insight import redigir_mensagem

            corpo_ia = redigir_mensagem(contexto, cliente=cliente)

        mensagens = servico_notificacao.montar_atualizacao_cadastral(
            responsavel, dias, link, corpo_ia=corpo_ia
        )
        persistidas = servico_notificacao.persistir(
            db,
            mensagens,
            tipo=servico_notificacao.TIPO_ATUALIZACAO_CADASTRAL,
            responsavel_id=responsavel.id,
        )
        saidas.append(
            PreviewSaida(
                contexto=contexto,
                mensagens=persistidas,
                gerado_por_ia=corpo_ia is not None,
            )
        )
    db.commit()
    return saidas


@router.get("/atualizar/{token}", response_model=dict)
def dados_para_atualizacao(token: str, db: Session = Depends(get_db)) -> dict:
    """Dados atuais do responsável, para o formulário público de conferência."""
    responsavel = servico.por_token(db, token)
    if responsavel is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "link inválido ou expirado")
    faixa, motivo, dias = servico.classificar_risco(responsavel)
    return {
        "nome": responsavel.nome,
        "email": responsavel.email,
        "ddd_telefone": responsavel.ddd_telefone,
        "telefone": responsavel.telefone,
        "ddd_celular": responsavel.ddd_celular,
        "celular": responsavel.celular,
        "cep": responsavel.cep,
        "logradouro": responsavel.logradouro,
        "numero": responsavel.numero,
        "complemento": responsavel.complemento,
        "bairro": responsavel.bairro,
        "faixa": faixa,
        "motivo": motivo,
        "dias_sem_interacao": dias,
    }


@router.put("/atualizar/{token}", response_model=dict)
def atualizar(
    token: str,
    dados: dict = Body(...),
    db: Session = Depends(get_db),
    geo: Geocodificador = Depends(get_geocodificador),
) -> dict:
    """Aplica a atualização feita pelo responsável.

    Mudar o CEP recalcula a distância das opções ativas na hora — senão a
    ordenação por distância passaria a mentir a partir da primeira mudança de
    endereço.
    """
    responsavel = servico.por_token(db, token)
    if responsavel is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "link inválido ou expirado")

    campos = {
        chave: dados.get(chave)
        for chave in (
            "email",
            "ddd_telefone",
            "telefone",
            "ddd_celular",
            "celular",
            "cep",
            "logradouro",
            "numero",
            "complemento",
            "bairro",
        )
        if chave in dados
    }
    try:
        resultado = servico.atualizar_cadastro(db, responsavel, geo, **campos)
    except ValueError as erro:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(erro)) from erro

    db.commit()
    return {
        **resultado,
        "mensagem": "Dados atualizados. Obrigado por manter seu contato em dia.",
    }


# --------------------------------------------------------------------------
# Qualidade cadastral (Gap 3)
# --------------------------------------------------------------------------


@router.get("/identidade/resumo", response_model=dict)
def resumo_identidade(db: Session = Depends(get_db)) -> dict:
    """Indicadores da colisão de identidade na base histórica."""
    estatisticas = servico_identidade.estatisticas(db)
    estatisticas["explicacao"] = (
        "Sem CPF, DNV ou NIS, o sistema agrupa a criança por nome e data de "
        "nascimento, o que pode misturar crianças diferentes sob o mesmo "
        "código. Sexo divergente dentro de um mesmo código é prova direta de "
        "colisão: sexo não muda."
    )
    return estatisticas


@router.get("/identidade/fila", response_model=list[dict])
def fila_identidade(
    status_revisao: str = Query(default="SUSPEITA"),
    apenas_sexo_divergente: bool = Query(default=False),
    limite: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Fila de revisão, ordenada pelo escore de suspeita."""
    consulta = select(IdentidadeCandidata).where(
        IdentidadeCandidata.status_revisao == status_revisao
    )
    if apenas_sexo_divergente:
        consulta = consulta.where(IdentidadeCandidata.sexo_divergente.is_(True))

    registros = db.execute(
        consulta.order_by(IdentidadeCandidata.escore_colisao.desc()).limit(limite)
    ).scalars()
    return [
        {
            "id": r.id,
            "aluno_anon": r.aluno_anon,
            "escore_colisao": r.escore_colisao,
            "nivel_chave": r.nivel_chave,
            "sexo_divergente": r.sexo_divergente,
            "nascimento_divergente": r.nascimento_divergente,
            "responsavel_divergente": r.responsavel_divergente,
            "bairro_divergente": r.bairro_divergente,
            "n_inscricoes": r.n_inscricoes,
            "n_anos": r.n_anos,
            "sinais": r.sinais,
            "status_revisao": r.status_revisao,
            "revisado_por": r.revisado_por,
            "revisado_em": r.revisado_em,
        }
        for r in registros
    ]


@router.get("/identidade/{candidato_id}/registros", response_model=list[dict])
def registros_identidade(
    candidato_id: int, db: Session = Depends(get_db)
) -> list[dict]:
    """Registros históricos que colidem no código do candidato — para a CRE avaliar."""
    candidato = db.get(IdentidadeCandidata, candidato_id)
    if candidato is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "caso não encontrado")

    registros = servico_identidade.registros_colididos(db, candidato.aluno_anon)
    return [
        {
            "id": r.id,
            "ano": r.ano,
            "unidade": r.unidade,
            "nome_unidade": r.nome_unidade,
            "grupamento": r.grupamento,
            "horario": r.horario,
            "data_criacao": r.data_criacao,
            "sexo_crianca": r.sexo_crianca,
            "nascimento_anomes": r.nascimento_anomes,
            "responsavel_anon": r.responsavel_anon,
            "bairro": r.bairro,
            "situacao": r.situacao,
        }
        for r in registros
    ]


@router.post("/identidade/{candidato_id}/decidir", response_model=dict)
def decidir_identidade(
    candidato_id: int,
    decisao: str = Body(embed=True),
    revisor: str = Body(embed=True),
    observacao: str | None = Body(default=None, embed=True),
    db: Session = Depends(get_db),
) -> dict:
    """Registra a decisão humana da CRE sobre um código suspeito.

    Nada é fundido nem separado automaticamente: o custo de separar por engano
    duas inscrições da mesma criança é alto demais para automatizar.
    """
    candidato = db.get(IdentidadeCandidata, candidato_id)
    if candidato is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "caso não encontrado")

    validos = {s.value for s in StatusRevisaoIdentidade}
    if decisao not in validos:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"decisão inválida: {decisao}. Válidas: {sorted(validos)}",
        )

    servico_identidade.decidir(
        db, candidato, decisao, revisor=revisor, observacao=observacao
    )
    db.commit()
    return {
        "id": candidato.id,
        "aluno_anon": candidato.aluno_anon,
        "status_revisao": candidato.status_revisao,
        "revisado_por": candidato.revisado_por,
        "revisado_em": candidato.revisado_em,
        "impacto": (
            "Este código passa a contar como mais de uma criança na fila."
            if decisao == str(StatusRevisaoIdentidade.CRIANCAS_DISTINTAS)
            else "Contagem de fila mantida."
        ),
    }


@router.get("/faixas", response_model=list[dict])
def faixas() -> list[dict]:
    """As faixas de risco e o que cada uma significa."""
    from app.core.config import settings

    return [
        {
            "faixa": str(FaixaRisco.VERDE),
            "criterio": f"interagiu nos últimos {settings.risco_verde_ate} dias",
        },
        {
            "faixa": str(FaixaRisco.AMBAR),
            "criterio": (
                f"sem interagir entre {settings.risco_verde_ate + 1} e "
                f"{settings.risco_ambar_ate} dias"
            ),
        },
        {
            "faixa": str(FaixaRisco.VERMELHO),
            "criterio": f"sem interagir há mais de {settings.risco_ambar_ate} dias",
        },
        {
            "faixa": str(FaixaRisco.CRITICO),
            "criterio": (
                "sem nenhuma via de contato, ou contato que não respondeu nas "
                "tentativas de convocação"
            ),
        },
    ]

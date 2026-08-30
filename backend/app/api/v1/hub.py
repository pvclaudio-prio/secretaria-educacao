"""Resumo do hub: KPIs ao vivo das seis aplicações."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.deps import get_db
from app.core.config import settings
from app.models.analitico import HistoricoInscricao, IdentidadeCandidata
from app.models.inscricao import Inscricao
from app.models.processo import Processo
from app.models.rede import Oferta, Unidade
from app.schemas.comum import ResumoHub
from app.services import cadastral, fila

router = APIRouter(prefix="/hub", tags=["Hub"])


@router.get("/resumo", response_model=ResumoHub)
def resumo(db: Session = Depends(get_db)) -> ResumoHub:
    """Números que aparecem nos cards do hub — sempre do banco, nunca mock."""
    unidades = db.execute(
        select(func.count()).select_from(Unidade).where(Unidade.ativo.is_(True))
    ).scalar_one()
    com_geo = db.execute(
        select(func.count())
        .select_from(Unidade)
        .where(Unidade.lat.is_not(None), Unidade.ativo.is_(True))
    ).scalar_one()

    vagas_total, vagas_ocupadas = db.execute(
        select(
            func.coalesce(func.sum(Oferta.vagas_total), 0),
            func.coalesce(func.sum(Oferta.vagas_ocupadas), 0),
        )
    ).one()

    processo = db.execute(
        select(Processo).where(Processo.vigente.is_(True))
    ).scalar_one_or_none()

    inscricoes = db.execute(select(func.count()).select_from(Inscricao)).scalar_one()
    vigentes = (
        db.execute(
            select(func.count())
            .select_from(Inscricao)
            .where(Inscricao.processo_id == processo.id)
        ).scalar_one()
        if processo
        else 0
    )

    resumo_fila = fila.resumo_fila(db)
    achados = fila.detectar(db)
    riscos = cadastral.resumo_riscos(db)

    suspeitas = db.execute(
        select(func.count())
        .select_from(IdentidadeCandidata)
        .where(IdentidadeCandidata.status_revisao == "SUSPEITA")
    ).scalar_one()

    historico_opcoes = db.execute(
        select(func.count()).select_from(HistoricoInscricao)
    ).scalar_one()
    historico_criancas = db.execute(
        select(func.count(func.distinct(HistoricoInscricao.aluno_anon)))
    ).scalar_one()

    return ResumoHub(
        unidades=unidades,
        unidades_com_geo=com_geo,
        vagas_ofertadas=int(vagas_total or 0),
        vagas_livres=int((vagas_total or 0) - (vagas_ocupadas or 0)),
        inscricoes=inscricoes,
        inscricoes_vigentes=vigentes,
        aguardando_confirmacao=resumo_fila["aguardando"],
        sla_estourado=resumo_fila["vermelho"],
        inconsistencias=len(achados),
        responsaveis_em_risco=riscos["necessitam_acao"],
        identidades_suspeitas=suspeitas,
        processo_vigente=processo.nome if processo else None,
        historico_opcoes=historico_opcoes,
        historico_criancas=historico_criancas,
        ia_habilitada=settings.ia_habilitada,
    )


@router.get("/aplicacoes", response_model=list[dict])
def aplicacoes() -> list[dict]:
    """As seis caixas do hub e o problema que cada uma resolve."""
    return [
        {
            "chave": "unidades",
            "titulo": "Unidades e Ofertas",
            "descricao": "Cadastro da rede e das vagas por grupamento e turno",
            "rota": "/unidades",
            "icone": "school",
            "eixo": None,
        },
        {
            "chave": "inscricao",
            "titulo": "Inscrição",
            "descricao": "Responsáveis, dependentes, critérios e as 5 opções por distância",
            "rota": "/inscricao",
            "icone": "family",
            "eixo": "Eixo 2 — escolha das unidades",
        },
        {
            "chave": "classificacao",
            "titulo": "Classificação e Simulação",
            "descricao": "Lógica atual x aceitação diferida, medidas sobre os mesmos dados",
            "rota": "/classificacao",
            "icone": "balance",
            "eixo": "Eixo 2 — lógica de classificação",
        },
        {
            "chave": "painel",
            "titulo": "Painel da CRE",
            "descricao": "Fila com relógio de prazo, inconsistências e convocação automatizada",
            "rota": "/painel",
            "icone": "radar",
            "eixo": "Eixo 3 + Gaps 1 e 2",
        },
        {
            "chave": "analise",
            "titulo": "Análise e Planejamento",
            "descricao": "Mapa do Rio, séries históricas, projeção territorial e insights",
            "rota": "/analise",
            "icone": "map",
            "eixo": "Eixo 1 + Gap 5",
        },
        {
            "chave": "cadastral",
            "titulo": "Atualização e Qualidade Cadastral",
            "descricao": "Contatos desatualizados e colisão de identidade das crianças",
            "rota": "/cadastral",
            "icone": "id-card",
            "eixo": "Gap 3",
        },
    ]

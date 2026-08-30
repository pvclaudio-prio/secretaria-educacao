"""Análise e Planejamento: séries, mapa, descompasso, projeção e insights."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.v1.deps import get_cliente_ia, get_db
from app.services import analise as servico
from app.services import projecao as servico_projecao
from app.services.ia_client import ClienteIA
from app.services.ia_insight import gerar_insight

router = APIRouter(prefix="/analise", tags=["Análise e Planejamento"])

ANOS_VALIDOS = (2021, 2022, 2023, 2024, 2025)


def _validar_ano(ano: int) -> int:
    if ano not in ANOS_VALIDOS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"a base histórica cobre {ANOS_VALIDOS[0]} a {ANOS_VALIDOS[-1]}",
        )
    return ano


@router.get("/resumo", response_model=dict)
def resumo(db: Session = Depends(get_db)) -> dict:
    """Números de topo, com o aviso de anonimização exigido pela base."""
    return servico.resumo_geral(db)


@router.get("/series", response_model=dict)
def series(db: Session = Depends(get_db)) -> dict:
    """Séries temporais: inscrições, desfechos e nascidos vivos."""
    return {
        "inscricoes": servico.serie_inscricoes(db),
        "desfechos": servico.composicao_desfechos(db),
        "nascidos_vivos": servico.serie_nascidos_vivos(db),
        "aviso": servico.AVISO_ANONIMIZACAO,
    }


@router.get("/mapa/microareas", response_model=dict)
def microareas(db: Session = Depends(get_db)) -> dict:
    """Camada base do mapa: 233 microáreas em WGS84, servida localmente."""
    return servico.geojson_microareas(db)


@router.get("/mapa/unidades", response_model=list[dict])
def mapa_unidades(
    ano: int = Query(default=2025), db: Session = Depends(get_db)
) -> list[dict]:
    return servico.unidades_no_mapa(db, _validar_ano(ano))


@router.get("/mapa/alocacao", response_model=dict)
def mapa_alocacao(
    ano: int = Query(default=2025),
    raio_km: float = Query(default=3.0, ge=1.0, le=10.0),
    db: Session = Depends(get_db),
) -> dict:
    """Simula alocar cada bairro na unidade mais próxima com vaga, dentro do raio.

    Quanto maior o raio, mais demanda cabe na rede e mais a capacidade ociosa
    é absorvida — a visualização do quanto o problema é geográfico e não de
    escassez agregada (Gap 5).
    """
    return servico.simulacao_alocacao(db, _validar_ano(ano), raio_km=raio_km)


@router.get("/mapa/densidade", response_model=list[dict])
def densidade(
    ano: int = Query(default=2025), db: Session = Depends(get_db)
) -> list[dict]:
    return servico.densidade_por_bairro(db, _validar_ano(ano))


@router.get("/mapa/fluxo", response_model=list[dict])
def fluxo(
    ano: int = Query(default=2025),
    limite: int = Query(default=300, ge=10, le=2000),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Fluxo bairro de residência -> unidade escolhida.

    É a camada que mostra por que certas unidades saturam: a demanda se
    concentra ao redor de casa.
    """
    return servico.fluxo_bairro_unidade(db, _validar_ano(ano), limite=limite)


@router.get("/distancia-escolhas", response_model=dict)
def distancia_escolhas(
    ano: int = Query(default=2025), db: Session = Depends(get_db)
) -> dict:
    """Quão perto de casa a família escolhe — a evidência do Eixo 2."""
    return servico.distancia_das_escolhas(db, _validar_ano(ano))


@router.get("/sobrecarga", response_model=list[dict])
def sobrecarga(
    ano: int = Query(default=2025),
    limite: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Unidades ordenadas pela pressão entre procura e vagas ocupadas."""
    return servico.ranking_sobrecarga(db, _validar_ano(ano), limite=limite)


@router.get("/descompasso", response_model=dict)
def descompasso(
    ano: int = Query(default=2025),
    raio_km: float = Query(default=3.0, ge=0.5, le=15.0),
    limite: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict:
    """Emparelha unidade saturada com unidade ociosa próxima — o Gap 5.

    Quantifica a afirmação do briefing de que a fila é, em boa parte, de
    preferência e não de ausência de vaga.
    """
    return servico.descompasso(db, _validar_ano(ano), raio_km=raio_km, limite=limite)


# --------------------------------------------------------------------------
# Planejamento (Eixo 1)
# --------------------------------------------------------------------------


@router.post("/projecao/{ano_alvo}", response_model=dict)
def projetar(
    ano_alvo: int,
    db: Session = Depends(get_db),
) -> dict:
    """Projeta a demanda por bairro e grupamento para o ano informado."""
    if not 2022 <= ano_alvo <= 2035:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "ano alvo fora do intervalo aceito"
        )
    celulas = servico_projecao.projetar(db, ano_alvo)
    db.commit()

    por_cre: dict[int | None, float] = {}
    for celula in celulas:
        por_cre[celula.cre_numero] = (
            por_cre.get(celula.cre_numero, 0) + celula.demanda_prevista
        )
    return {
        "ano_alvo": ano_alvo,
        "celulas": len(celulas),
        "demanda_total": round(sum(c.demanda_prevista for c in celulas)),
        "por_cre": [
            {"cre": cre, "demanda_prevista": round(valor)}
            for cre, valor in sorted(
                por_cre.items(), key=lambda kv: (kv[0] is None, kv[0])
            )
        ],
        "top_bairros": [
            {
                "bairro": c.bairro,
                "cre": c.cre_numero,
                "grupamento": c.grupamento,
                "demanda_prevista": round(c.demanda_prevista, 1),
                "nascidos_vivos": c.nascidos_vivos,
                "memoria": c.memoria(),
            }
            for c in sorted(
                celulas, key=lambda c: c.demanda_prevista, reverse=True
            )[:30]
        ],
    }


@router.get("/backtest", response_model=dict)
def backtest(
    ano_alvo: int = Query(default=2025),
    db: Session = Depends(get_db),
) -> dict:
    """Mede o erro da projeção contra o que de fato aconteceu.

    Reporta MAPE por célula e wMAPE ponderado por volume. O wMAPE é a métrica
    que importa para dimensionar vaga: errar 3 crianças num bairro de 400 não é
    o mesmo que errar 3 num bairro de 4. Territórios de baixa confiança são
    sinalizados, não escondidos.
    """
    _validar_ano(ano_alvo)
    resultado = servico_projecao.backtest(db, ano_alvo)
    db.commit()
    return resultado


# --------------------------------------------------------------------------
# Insights de IA
# --------------------------------------------------------------------------


@router.post("/insights", response_model=dict)
def insights(
    ano: int = Query(default=2025),
    usar_cache: bool = Query(default=True),
    db: Session = Depends(get_db),
    cliente: ClienteIA | None = Depends(get_cliente_ia),
) -> dict:
    """Narrativa do Claude sobre oferta x demanda.

    O payload é sempre agregado — séries, pressão por unidade, descompasso.
    Nenhum dado pessoal entra no prompt, e há verificação que bloqueia o envio
    se algum campo pessoal escapar.
    """
    _validar_ano(ano)
    resumo_dados = servico.resumo_geral(db)
    payload = {
        "ano_referencia": ano,
        "rede": {
            "unidades": resumo_dados["unidades"],
            "criancas_historico": resumo_dados["criancas"],
            "pct_integral": resumo_dados["pct_integral"],
        },
        "serie_inscricoes": servico.serie_inscricoes(db),
        "desfechos": servico.composicao_desfechos(db),
        "nascidos_vivos": servico.serie_nascidos_vivos(db),
        "distancia_das_escolhas": servico.distancia_das_escolhas(db, ano),
        "top_sobrecarga": [
            {
                "unidade": u["nome"],
                "bairro": u["bairro"],
                "cre": u["cre"],
                "procura": u["procura"],
                "atendidas": u["atendidas"],
                "em_espera": u["em_espera"],
                "pressao": u["pressao"],
            }
            for u in servico.ranking_sobrecarga(db, ano, limite=12)
        ],
        "descompasso": {
            k: v
            for k, v in servico.descompasso(db, ano, limite=8).items()
            if k != "pares"
        },
    }
    return gerar_insight(
        db, f"oferta_demanda_{ano}", payload, cliente=cliente, usar_cache=usar_cache
    )

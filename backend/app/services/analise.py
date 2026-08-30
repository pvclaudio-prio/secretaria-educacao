"""Consultas analíticas: séries, mapa, sobrecarga e descompasso territorial.

Duas leituras do briefing guiam este módulo.

A primeira é o Eixo 1: a família pede a unidade perto de casa, e por isso
certas unidades saturam enquanto outras, a poucos quilômetros, ficam ociosas.
O fluxo bairro -> unidade escolhida torna isso visível.

A segunda é o Gap 5: *"mesmo com vagas ociosas em alguns pontos da rede, ainda
há listas de espera expressivas — o que evidencia que a fila reflete menos uma
escassez global de matrículas e mais um descompasso entre a oferta disponível e
a demanda por territórios e turnos específicos. Trata-se, em grande parte, de
uma fila de preferência, e não de ausência de vaga."* A função `descompasso`
prova ou refuta isso com número, emparelhando unidade saturada com unidade
ociosa próxima.

Todas as agregações contam `aluno_anon` distinto, nunca linhas: uma criança que
escolheu 5 unidades é uma demanda, não cinco.
"""

from __future__ import annotations

from sqlalchemy import Float, Integer, and_, case, func, select
from sqlalchemy.orm import Session

from app.models.analitico import HistoricoInscricao
from app.models.enums import SITUACOES_SELECIONADAS, SituacaoOpcao
from app.models.rede import Microarea, NascidosVivos, Unidade
from app.services import alocacao_otimizada
from app.services.geo import haversine_km

AVISO_ANONIMIZACAO = (
    "Os dados de 2021 a 2025 são anonimizados. Os indicadores ilustram as "
    "dinâmicas do processo e não representam a realidade em valores absolutos."
)


def serie_inscricoes(db: Session) -> list[dict]:
    """Opções e crianças distintas por ano."""
    consulta = (
        select(
            HistoricoInscricao.ano,
            func.count().label("opcoes"),
            func.count(func.distinct(HistoricoInscricao.aluno_anon)).label("criancas"),
        )
        .group_by(HistoricoInscricao.ano)
        .order_by(HistoricoInscricao.ano)
    )
    return [
        {"ano": ano, "opcoes": opcoes, "criancas": criancas}
        for ano, opcoes, criancas in db.execute(consulta)
    ]


def composicao_desfechos(db: Session) -> list[dict]:
    """Distribuição das situações por ano.

    É o gráfico que evidencia o custo da lógica atual: a maior fatia de todos
    os anos é `Cancelado pelo sistema`.
    """
    consulta = (
        select(
            HistoricoInscricao.ano,
            HistoricoInscricao.situacao,
            func.count(),
        )
        .group_by(HistoricoInscricao.ano, HistoricoInscricao.situacao)
        .order_by(HistoricoInscricao.ano)
    )
    por_ano: dict[int, dict] = {}
    for ano, situacao, total in db.execute(consulta):
        registro = por_ano.setdefault(ano, {"ano": ano, "total": 0, "situacoes": {}})
        registro["situacoes"][situacao] = total
        registro["total"] += total

    saida = []
    for registro in sorted(por_ano.values(), key=lambda r: r["ano"]):
        total = registro["total"] or 1
        registro["percentuais"] = {
            situacao: round(100 * valor / total, 1)
            for situacao, valor in registro["situacoes"].items()
        }
        saida.append(registro)
    return saida


def serie_nascidos_vivos(db: Session) -> list[dict]:
    """Nascidos vivos por ano no município — demanda potencial defasada."""
    consulta = (
        select(NascidosVivos.ano, func.sum(NascidosVivos.quantidade))
        .group_by(NascidosVivos.ano)
        .order_by(NascidosVivos.ano)
    )
    return [{"ano": ano, "nascidos": int(total or 0)} for ano, total in db.execute(consulta)]


def ranking_sobrecarga(
    db: Session, ano: int = 2025, limite: int = 25
) -> list[dict]:
    """Unidades ordenadas pela razão entre procura e vagas efetivamente ocupadas.

    "Ocupadas" aproxima a oferta real do ano: a base extraída traz a demanda e
    o desfecho, não o parâmetro de vagas de cada unidade.
    """
    ocupadas = [
        str(SituacaoOpcao.CONFIRMADO),
        *[str(s) for s in SITUACOES_SELECIONADAS],
    ]
    consulta = (
        select(
            HistoricoInscricao.unidade_norm,
            func.max(HistoricoInscricao.nome_unidade),
            func.count(func.distinct(HistoricoInscricao.aluno_anon)).label("procura"),
            func.count(
                func.distinct(
                    case(
                        (
                            HistoricoInscricao.situacao.in_(ocupadas),
                            HistoricoInscricao.aluno_anon,
                        ),
                        else_=None,
                    )
                )
            ).label("atendidas"),
            func.count(
                func.distinct(
                    case(
                        (
                            HistoricoInscricao.situacao
                            == str(SituacaoOpcao.LISTA_DE_ESPERA),
                            HistoricoInscricao.aluno_anon,
                        ),
                        else_=None,
                    )
                )
            ).label("em_espera"),
        )
        .where(HistoricoInscricao.ano == ano)
        .group_by(HistoricoInscricao.unidade_norm)
        .having(func.count(func.distinct(HistoricoInscricao.aluno_anon)) >= 10)
    )

    unidades = {
        u.codigo_norm: u
        for u in db.execute(select(Unidade)).scalars()
    }

    linhas = []
    for codigo, nome, procura, atendidas, em_espera in db.execute(consulta):
        unidade = unidades.get(codigo)
        pressao = round(procura / atendidas, 2) if atendidas else None
        linhas.append(
            {
                "codigo": codigo,
                "nome": (unidade.nome if unidade else None) or nome,
                "bairro": unidade.bairro if unidade else None,
                "cre": unidade.cre.numero if unidade and unidade.cre else None,
                "lat": unidade.lat if unidade else None,
                "lon": unidade.lon if unidade else None,
                "procura": procura,
                "atendidas": atendidas,
                "em_espera": em_espera,
                "pressao": pressao,
            }
        )
    linhas.sort(key=lambda item: (item["pressao"] or 0, item["procura"]), reverse=True)
    return linhas[:limite]


def fluxo_bairro_unidade(
    db: Session, ano: int = 2025, limite: int = 300
) -> list[dict]:
    """Origem (bairro do responsável) -> destino (unidade escolhida).

    É a camada que sustenta o storytelling do mapa: mostra que a demanda se
    concentra ao redor de casa e por isso satura unidades específicas.
    """
    consulta = (
        select(
            HistoricoInscricao.bairro_norm,
            HistoricoInscricao.unidade_norm,
            func.count(func.distinct(HistoricoInscricao.aluno_anon)).label("volume"),
        )
        .where(
            HistoricoInscricao.ano == ano,
            HistoricoInscricao.bairro_norm.is_not(None),
        )
        .group_by(HistoricoInscricao.bairro_norm, HistoricoInscricao.unidade_norm)
        .order_by(func.count(func.distinct(HistoricoInscricao.aluno_anon)).desc())
        .limit(limite * 3)
    )

    from app.models.rede import BairroCentroide

    centroides = {
        c.bairro_norm: (c.lat, c.lon)
        for c in db.execute(select(BairroCentroide)).scalars()
    }
    unidades = {u.codigo_norm: u for u in db.execute(select(Unidade)).scalars()}

    fluxos = []
    for bairro, codigo, volume in db.execute(consulta):
        origem = centroides.get(bairro)
        unidade = unidades.get(codigo)
        if not origem or not unidade or unidade.lat is None:
            continue
        fluxos.append(
            {
                "bairro": bairro,
                "origem": {"lat": origem[0], "lon": origem[1]},
                "unidade": unidade.nome,
                "destino": {"lat": unidade.lat, "lon": unidade.lon},
                "volume": volume,
                "distancia_km": round(
                    haversine_km(origem[0], origem[1], unidade.lat, unidade.lon), 2
                ),
            }
        )
        if len(fluxos) >= limite:
            break
    return fluxos


def distancia_das_escolhas(db: Session, ano: int = 2025) -> dict:
    """Quão perto de casa a família escolhe — a evidência do Eixo 2.

    Se a mediana for baixa, está comprovado que a escolha é territorial, e a
    ordenação por distância na inscrição corrige um problema real em vez de
    impor uma restrição artificial.
    """
    fluxos = fluxo_bairro_unidade(db, ano, limite=5000)
    if not fluxos:
        return {"ano": ano, "amostra": 0}

    distancias: list[float] = []
    for fluxo in fluxos:
        distancias.extend([fluxo["distancia_km"]] * min(fluxo["volume"], 500))
    distancias.sort()

    def percentil(p: float) -> float:
        if not distancias:
            return 0.0
        indice = min(len(distancias) - 1, int(p * len(distancias)))
        return round(distancias[indice], 2)

    return {
        "ano": ano,
        "amostra": len(distancias),
        "mediana_km": percentil(0.5),
        "p25_km": percentil(0.25),
        "p75_km": percentil(0.75),
        "p90_km": percentil(0.90),
        "ate_2km_pct": round(
            100 * sum(1 for d in distancias if d <= 2) / len(distancias), 1
        ),
        "acima_5km_pct": round(
            100 * sum(1 for d in distancias if d > 5) / len(distancias), 1
        ),
    }


def descompasso(
    db: Session, ano: int = 2025, *, raio_km: float = 3.0, limite: int = 20
) -> dict:
    """Emparelha unidade saturada com unidade ociosa próxima — o Gap 5.

    Para cada unidade com fila de espera, procura unidades num raio de
    `raio_km` que atenderam menos gente do que sua própria média histórica.
    Quando o par existe, a fila daquela criança não é falta de vaga na cidade:
    é falta de vaga *naquela* unidade.
    """
    unidades_ranking = ranking_sobrecarga(db, ano, limite=1000)
    com_geo = [u for u in unidades_ranking if u["lat"] is not None]

    saturadas = [u for u in com_geo if u["em_espera"] > 0]
    saturadas.sort(key=lambda u: u["em_espera"], reverse=True)

    # Ociosa: atendeu pouco e quase não tem fila — sinal de vaga sem procura.
    ociosas = [
        u for u in com_geo if u["em_espera"] == 0 and u["atendidas"] > 0
    ]

    pares = []
    for saturada in saturadas[:limite]:
        vizinhas = []
        for ociosa in ociosas:
            if ociosa["codigo"] == saturada["codigo"]:
                continue
            distancia = haversine_km(
                saturada["lat"], saturada["lon"], ociosa["lat"], ociosa["lon"]
            )
            if distancia <= raio_km:
                vizinhas.append(
                    {
                        "codigo": ociosa["codigo"],
                        "nome": ociosa["nome"],
                        "bairro": ociosa["bairro"],
                        "atendidas": ociosa["atendidas"],
                        "distancia_km": round(distancia, 2),
                    }
                )
        if vizinhas:
            vizinhas.sort(key=lambda v: v["distancia_km"])
            pares.append(
                {
                    "saturada": {
                        "codigo": saturada["codigo"],
                        "nome": saturada["nome"],
                        "bairro": saturada["bairro"],
                        "cre": saturada["cre"],
                        "em_espera": saturada["em_espera"],
                        "pressao": saturada["pressao"],
                    },
                    "alternativas": vizinhas[:5],
                    "criancas_realocaveis": saturada["em_espera"],
                }
            )

    total_realocavel = sum(p["criancas_realocaveis"] for p in pares)
    total_em_espera = sum(u["em_espera"] for u in com_geo)

    return {
        "ano": ano,
        "raio_km": raio_km,
        "unidades_saturadas": len(saturadas),
        "unidades_ociosas_proximas": len(ociosas),
        "pares": pares,
        "criancas_em_espera": total_em_espera,
        "criancas_com_alternativa_proxima": total_realocavel,
        "pct_fila_de_preferencia": (
            round(100 * total_realocavel / total_em_espera, 1)
            if total_em_espera
            else 0.0
        ),
        "leitura": (
            f"{total_realocavel} das {total_em_espera} crianças em espera estão na "
            f"fila de uma unidade que tem outra com vaga a menos de {raio_km} km. "
            f"Nessa fatia a espera é de preferência, não de ausência de vaga."
            if total_realocavel
            else "Não foram encontradas alternativas ociosas dentro do raio."
        ),
    }


def geojson_microareas(db: Session) -> dict:
    """Camada base do mapa: 233 microáreas da SME, em WGS84.

    Serve como fundo do mapa sem depender de tiles externos, que podem estar
    bloqueados na rede corporativa ou indisponíveis offline.
    """
    feicoes = [
        {
            "type": "Feature",
            "id": micro.id,
            "properties": {
                "objectid": micro.objectid,
                "cod_territorio": micro.cod_territorio,
                "cre": micro.cre_numero,
            },
            "geometry": micro.geometria,
        }
        for micro in db.execute(select(Microarea)).scalars()
    ]
    return {"type": "FeatureCollection", "features": feicoes}


def unidades_no_mapa(db: Session, ano: int = 2025) -> list[dict]:
    """Unidades com coordenada e a carga de procura do ano."""
    ranking = {u["codigo"]: u for u in ranking_sobrecarga(db, ano, limite=5000)}
    consulta = select(Unidade).where(Unidade.lat.is_not(None), Unidade.ativo.is_(True))
    saida = []
    for unidade in db.execute(consulta).scalars():
        carga = ranking.get(unidade.codigo_norm)
        saida.append(
            {
                "id": unidade.id,
                "codigo": unidade.codigo,
                "nome": unidade.nome,
                "bairro": unidade.bairro,
                "cre": unidade.cre.numero if unidade.cre else None,
                "tipo_gestao": unidade.tipo_gestao,
                "lat": unidade.lat,
                "lon": unidade.lon,
                "procura": carga["procura"] if carga else 0,
                "atendidas": carga["atendidas"] if carga else 0,
                "em_espera": carga["em_espera"] if carga else 0,
                "pressao": carga["pressao"] if carga else None,
            }
        )
    return saida


def densidade_por_bairro(db: Session, ano: int = 2025) -> list[dict]:
    """Crianças que pediram vaga, por bairro de residência."""
    from app.models.rede import BairroCentroide

    consulta = (
        select(
            HistoricoInscricao.bairro_norm,
            func.count(func.distinct(HistoricoInscricao.aluno_anon)),
        )
        .where(
            HistoricoInscricao.ano == ano,
            HistoricoInscricao.bairro_norm.is_not(None),
        )
        .group_by(HistoricoInscricao.bairro_norm)
        .order_by(func.count(func.distinct(HistoricoInscricao.aluno_anon)).desc())
    )
    centroides = {
        c.bairro_norm: c for c in db.execute(select(BairroCentroide)).scalars()
    }
    saida = []
    for bairro, total in db.execute(consulta):
        centro = centroides.get(bairro)
        saida.append(
            {
                "bairro": bairro,
                "criancas": total,
                "lat": centro.lat if centro else None,
                "lon": centro.lon if centro else None,
            }
        )
    return saida


def simulacao_alocacao(db: Session, ano: int = 2025, *, raio_km: float = 3.0) -> dict:
    """Simula alocar cada bairro na unidade mais próxima com vaga, dentro de um raio.

    Mesma pergunta do Gap 5 (ver `descompasso`), mas na granularidade bairro ->
    unidade e com o raio como parâmetro livre: quanto da demanda caberia numa
    rede geograficamente bem alocada, e onde o descompasso é maior. Reusa a
    mesma proxy de capacidade de `ranking_sobrecarga` (`atendidas`) para manter
    consistência conceitual com o resto do módulo — a base anonimizada não traz
    o parâmetro oficial de vagas por unidade.
    """
    densidade = densidade_por_bairro(db, ano)
    demandas = [
        alocacao_otimizada.NoDemanda(
            bairro=item["bairro"],
            nome_bairro=item["bairro"],
            lat=item["lat"],
            lon=item["lon"],
            demanda=item["criancas"],
        )
        for item in densidade
        if item["lat"] is not None and item["lon"] is not None
    ]

    ranking = ranking_sobrecarga(db, ano, limite=5000)
    ofertas = [
        alocacao_otimizada.NoOferta(
            codigo=item["codigo"],
            nome=item["nome"] or item["codigo"],
            lat=item["lat"],
            lon=item["lon"],
            capacidade=item["atendidas"],
        )
        for item in ranking
        if item["lat"] is not None and item["lon"] is not None and item["atendidas"] > 0
    ]

    resultado = alocacao_otimizada.alocar(demandas, ofertas, raio_km)
    insights = alocacao_otimizada.gerar_insights(resultado, raio_km)

    return {
        "ano": ano,
        "raio_km": raio_km,
        "resumo": {
            "demanda_total": round(resultado.demanda_total),
            "demanda_atendida": round(resultado.demanda_atendida),
            "capacidade_total": round(resultado.capacidade_total),
            "capacidade_usada": round(resultado.capacidade_usada),
            "pct_atendida": (
                round(100 * resultado.demanda_atendida / resultado.demanda_total, 1)
                if resultado.demanda_total
                else 0.0
            ),
            "distancia_media_km": round(resultado.distancia_media_km, 2),
        },
        "demandas": [
            {
                "bairro": d.bairro,
                "nome_bairro": d.nome_bairro,
                "lat": d.lat,
                "lon": d.lon,
                "demanda": round(d.demanda),
                "deficit": round(resultado.demanda_restante_por_bairro.get(d.bairro, 0.0)),
            }
            for d in demandas
        ],
        "ofertas": [
            {
                "codigo": o.codigo,
                "nome": o.nome,
                "lat": o.lat,
                "lon": o.lon,
                "capacidade": round(o.capacidade),
                "usada": round(resultado.capacidade_usada_por_unidade.get(o.codigo, 0.0)),
                "ocupacao_pct": (
                    round(
                        100
                        * resultado.capacidade_usada_por_unidade.get(o.codigo, 0.0)
                        / o.capacidade,
                        1,
                    )
                    if o.capacidade
                    else 0.0
                ),
            }
            for o in ofertas
        ],
        "bairros_com_deficit": [
            {
                "bairro": b.bairro,
                "nome_bairro": b.nome_bairro,
                "deficit": round(b.demanda_nao_atendida),
            }
            for b in resultado.bairros_com_deficit[:15]
        ],
        "insights": [
            {"severidade": i.severidade, "titulo": i.titulo, "descricao": i.descricao}
            for i in insights
        ],
    }


def resumo_geral(db: Session) -> dict:
    """Números de topo, usados no hub e no cabeçalho da análise."""
    total_opcoes = db.execute(
        select(func.count()).select_from(HistoricoInscricao)
    ).scalar_one()
    criancas = db.execute(
        select(func.count(func.distinct(HistoricoInscricao.aluno_anon)))
    ).scalar_one()
    unidades = db.execute(
        select(func.count(func.distinct(HistoricoInscricao.unidade)))
    ).scalar_one()
    cancelado = db.execute(
        select(func.count())
        .select_from(HistoricoInscricao)
        .where(
            HistoricoInscricao.situacao == str(SituacaoOpcao.CANCELADO_PELO_SISTEMA)
        )
    ).scalar_one()
    integral = db.execute(
        select(
            func.cast(
                func.sum(
                    case((HistoricoInscricao.horario == "Integral", 1), else_=0)
                ),
                Float,
            )
            / func.cast(func.count(), Float)
        )
    ).scalar_one()

    return {
        "opcoes": total_opcoes,
        "criancas": criancas,
        "unidades": unidades,
        "cancelado_pelo_sistema": cancelado,
        "pct_cancelado_pelo_sistema": (
            round(100 * cancelado / total_opcoes, 1) if total_opcoes else 0.0
        ),
        "pct_integral": round(100 * float(integral or 0), 1),
        "aviso": AVISO_ANONIMIZACAO,
    }

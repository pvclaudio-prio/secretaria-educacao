"""Simulador de alocação otimizada — heurística gulosa "vizinho mais próximo com capacidade".

O PROBLEMA (ver briefing, Gap 5 / Eixo 1): a rede de creches do Rio não sofre
de escassez agregada de vagas — sofre de DESALOCAÇÃO GEOGRÁFICA. Uma família
pode escolher uma unidade perto do trabalho, da casa da avó, ou no caminho do
trabalho — não necessariamente a mais próxima de casa. O resultado: vagas
ociosas em um lado da cidade e fila de espera do outro, mesmo havendo
capacidade total suficiente.

Este módulo responde a uma pergunta objetiva: "se cada bairro fosse alocado na
unidade MAIS PRÓXIMA com vaga disponível, dentro de um raio máximo aceitável,
quanta demanda seria atendida — e onde sobra e onde falta capacidade?"

O ALGORITMO:
    1. Gera todos os pares (bairro, unidade) cuja distância está dentro do raio.
    2. Ordena esses pares do mais perto para o mais longe.
    3. Percorre a lista ordenada alocando o máximo possível em cada par,
       respeitando o que resta de demanda no bairro e de capacidade na unidade.

Por que guloso e não um solver de custo mínimo exato (ex.: simplex/Hungarian)?
Greedy nearest-first roda em O(n·m·log(n·m)) — trivial nas escalas daqui
(centenas de bairros × milhares de unidades) — e o resultado é fácil de
auditar linha a linha ("por que este bairro foi para esta unidade? porque era
a mais próxima com vaga no momento em que a fila foi percorrida"). Um solver
exato minimiza a distância TOTAL globalmente e pode gerar trocas individuais
contra-intuitivas. Para comunicar a gestores, a transparência do guloso vale
mais que o ganho marginal de otimalidade global — fica documentado como
possível evolução, não como limitação escondida.

DADOS DE ENTRADA (montados em app.services.analise.simulacao_alocacao):
    - Demanda: crianças distintas por bairro de residência (real, anonimizado).
    - Capacidade: mesma proxy já usada para "pressão" em ranking_sobrecarga —
      crianças efetivamente atendidas (confirmadas/selecionadas) por unidade,
      porque a base histórica anonimizada não traz o parâmetro oficial de
      vagas de cada unidade.
    - Distância: haversine entre o centroide do bairro e a unidade geolocalizada.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.services.geo import haversine_km


@dataclass(frozen=True)
class NoDemanda:
    bairro: str
    nome_bairro: str
    lat: float
    lon: float
    demanda: float


@dataclass(frozen=True)
class NoOferta:
    codigo: str
    nome: str
    lat: float
    lon: float
    capacidade: float


@dataclass(frozen=True)
class BairroComDeficit:
    bairro: str
    nome_bairro: str
    demanda_nao_atendida: float


@dataclass(frozen=True)
class ResultadoAlocacao:
    demanda_total: float
    demanda_atendida: float
    capacidade_total: float
    capacidade_usada: float
    distancia_media_km: float
    bairros_com_deficit: list[BairroComDeficit]
    demanda_restante_por_bairro: dict[str, float]
    capacidade_usada_por_unidade: dict[str, float]


@dataclass(frozen=True)
class Insight:
    severidade: str  # "positivo" | "atencao" | "critico"
    titulo: str
    descricao: str


@dataclass(frozen=True)
class _ParCandidato:
    demanda: NoDemanda
    oferta: NoOferta
    distancia_km: float


def _gerar_pares_dentro_do_raio(
    demandas: list[NoDemanda], ofertas: list[NoOferta], raio_km: float
) -> list[_ParCandidato]:
    """Passo 1: todo par (bairro, unidade) que está dentro do raio de alocação."""
    pares: list[_ParCandidato] = []
    for demanda in demandas:
        for oferta in ofertas:
            distancia_km = haversine_km(demanda.lat, demanda.lon, oferta.lat, oferta.lon)
            if distancia_km <= raio_km:
                pares.append(_ParCandidato(demanda, oferta, distancia_km))
    return pares


@dataclass
class _AlocacaoGulosa:
    demanda_restante: dict[str, float]
    capacidade_restante: dict[str, float]
    capacidade_usada: dict[str, float] = field(default_factory=dict)
    distancia_ponderada_acumulada: float = 0.0
    demanda_atendida: float = 0.0


def _executar_alocacao_gulosa(
    pares: list[_ParCandidato], demandas: list[NoDemanda], ofertas: list[NoOferta]
) -> _AlocacaoGulosa:
    """Passo 2 + 3: percorre os pares do mais perto pro mais longe, alocando o
    máximo possível em cada um, respeitando o que resta de demanda/capacidade."""
    pares_ordenados = sorted(pares, key=lambda p: p.distancia_km)

    estado = _AlocacaoGulosa(
        demanda_restante={d.bairro: d.demanda for d in demandas},
        capacidade_restante={o.codigo: o.capacidade for o in ofertas},
        capacidade_usada={o.codigo: 0.0 for o in ofertas},
    )

    for par in pares_ordenados:
        demanda_disponivel = estado.demanda_restante[par.demanda.bairro]
        capacidade_disponivel = estado.capacidade_restante[par.oferta.codigo]
        if demanda_disponivel <= 0 or capacidade_disponivel <= 0:
            continue

        quantidade_alocada = min(demanda_disponivel, capacidade_disponivel)
        estado.demanda_restante[par.demanda.bairro] = demanda_disponivel - quantidade_alocada
        estado.capacidade_restante[par.oferta.codigo] = (
            capacidade_disponivel - quantidade_alocada
        )
        estado.capacidade_usada[par.oferta.codigo] += quantidade_alocada
        estado.distancia_ponderada_acumulada += quantidade_alocada * par.distancia_km
        estado.demanda_atendida += quantidade_alocada

    return estado


def alocar(demandas: list[NoDemanda], ofertas: list[NoOferta], raio_km: float) -> ResultadoAlocacao:
    """Roda a simulação completa: casa `demandas` (por bairro) com `ofertas`
    (por unidade) priorizando sempre o par mais próximo, sem nunca ultrapassar
    o `raio_km` nem a capacidade de nenhuma unidade."""
    pares_candidatos = _gerar_pares_dentro_do_raio(demandas, ofertas, raio_km)
    estado = _executar_alocacao_gulosa(pares_candidatos, demandas, ofertas)

    demanda_total = sum(d.demanda for d in demandas)
    capacidade_total = sum(o.capacidade for o in ofertas)
    capacidade_restante_total = sum(estado.capacidade_restante.values())

    bairros_com_deficit = sorted(
        (
            BairroComDeficit(
                bairro=d.bairro,
                nome_bairro=d.nome_bairro,
                demanda_nao_atendida=estado.demanda_restante.get(d.bairro, 0.0),
            )
            for d in demandas
        ),
        key=lambda b: b.demanda_nao_atendida,
        reverse=True,
    )
    bairros_com_deficit = [b for b in bairros_com_deficit if b.demanda_nao_atendida > 0]

    return ResultadoAlocacao(
        demanda_total=demanda_total,
        demanda_atendida=estado.demanda_atendida,
        capacidade_total=capacidade_total,
        capacidade_usada=capacidade_total - capacidade_restante_total,
        distancia_media_km=(
            estado.distancia_ponderada_acumulada / estado.demanda_atendida
            if estado.demanda_atendida > 0
            else 0.0
        ),
        bairros_com_deficit=bairros_com_deficit,
        demanda_restante_por_bairro=estado.demanda_restante,
        capacidade_usada_por_unidade=estado.capacidade_usada,
    )


def gerar_insights(resultado: ResultadoAlocacao, raio_km: float) -> list[Insight]:
    """Traduz os números da simulação em recomendações de gestão. Cada regra
    aqui é uma leitura direta de um recorte do resultado — nenhuma delas
    depende de dado que não esteja em `ResultadoAlocacao`, então qualquer
    pessoa auditando o código consegue conferir a conta que sustenta o texto."""
    insights: list[Insight] = []
    if resultado.demanda_total == 0:
        return insights

    pct_atendida = resultado.demanda_atendida / resultado.demanda_total
    capacidade_ociosa = resultado.capacidade_total - resultado.capacidade_usada
    demanda_nao_atendida_total = resultado.demanda_total - resultado.demanda_atendida

    insights.append(_insight_cobertura(pct_atendida, raio_km))

    # O sinal central do briefing: quanto da demanda não atendida a rede
    # conseguiria cobrir SE a vaga ociosa estivesse no lugar certo — ou seja,
    # o quanto do problema é geográfico (alocação) e não volume (escassez).
    if demanda_nao_atendida_total > 0:
        insights.append(
            _insight_gargalo_geografico(capacidade_ociosa, demanda_nao_atendida_total, raio_km)
        )

    if resultado.bairros_com_deficit:
        insights.append(_insight_ranking_deficit(resultado.bairros_com_deficit))

    return insights


def _insight_cobertura(pct_atendida: float, raio_km: float) -> Insight:
    pct = round(pct_atendida * 100)
    if pct_atendida >= 0.8:
        return Insight(
            severidade="positivo",
            titulo="Cobertura territorial alta neste raio",
            descricao=(
                f"{pct}% da demanda tem uma unidade com vaga a até {raio_km} km. "
                "Vale testar um raio menor para achar o limite real de proximidade "
                "que a rede ainda sustenta."
            ),
        )
    if pct_atendida >= 0.5:
        return Insight(
            severidade="atencao",
            titulo="Cobertura parcial dentro do raio",
            descricao=(
                f"{pct}% da demanda tem unidade com vaga a até {raio_km} km — os "
                f"outros {100 - pct}% dependem de um raio maior ou de oferta nova "
                "perto de onde estão (ver ranking de déficit abaixo)."
            ),
        )
    return Insight(
        severidade="critico",
        titulo="Menos da metade da demanda cabe dentro do raio atual",
        descricao=(
            f"Só {pct}% seria atendida a até {raio_km} km. Ou o raio de convocação "
            "usado hoje é maior que isso na prática, ou há uma lacuna real de "
            "oferta próxima às famílias."
        ),
    )


def _insight_gargalo_geografico(
    capacidade_ociosa: float, demanda_nao_atendida: float, raio_km: float
) -> Insight:
    capacidade_fmt = f"{round(capacidade_ociosa):,}".replace(",", ".")
    if capacidade_ociosa >= demanda_nao_atendida:
        vezes = round(capacidade_ociosa / demanda_nao_atendida, 1)
        return Insight(
            severidade="atencao",
            titulo="O gargalo é geográfico, não de quantidade",
            descricao=(
                f"Há {capacidade_fmt} vagas estimadas ociosas na rede — {vezes}× a "
                f"demanda que ficou sem opção dentro de {raio_km} km. A rede tem "
                "capacidade agregada; ela só não está perto de quem precisa."
            ),
        )
    pct_coberto_pela_ociosa = round(100 * capacidade_ociosa / demanda_nao_atendida)
    return Insight(
        severidade="critico",
        titulo="Vaga ociosa não é suficiente sozinha",
        descricao=(
            f"As {capacidade_fmt} vagas estimadas ociosas cobririam só "
            f"{pct_coberto_pela_ociosa}% da demanda sem opção, mesmo se estivessem "
            "no lugar certo — o resto é falta real de oferta perto dessas "
            "famílias, não só desalocação."
        ),
    )


def _insight_ranking_deficit(bairros_com_deficit: list[BairroComDeficit]) -> Insight:
    top3 = [b.nome_bairro for b in bairros_com_deficit[:3]]
    sufixo = "..." if len(bairros_com_deficit) > 3 else ""
    return Insight(
        severidade="critico",
        titulo=f"{len(bairros_com_deficit)} bairros sem nenhuma opção dentro do raio",
        descricao=(
            f"{', '.join(top3)}{sufixo} concentram o maior déficit. São os "
            "primeiros candidatos a nova oferta, ampliação do raio de convocação "
            "nesses territórios, ou parcerias com unidades vizinhas."
        ),
    )

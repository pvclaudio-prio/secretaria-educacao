"""Projeção de demanda por território — o Eixo 1.

O briefing pergunta: *"como qualificar o planejamento e atender a demanda de
uma metrópole com territórios tão distintos?"* e observa que hoje a definição
de vagas parte da fila do ano anterior como demanda manifesta, dos nascidos
vivos e do histórico de matriculados.

O método aqui é **coorte etária com taxa de captação territorial**:

    demanda[bairro, grupamento, ano] =
        nascidos_vivos[bairro, ano - defasagem]     # quem existe
        x taxa_captacao[bairro, grupamento]          # quem procura vaga
        x fator_tendencia[bairro]                    # para onde a procura vai

Foi escolhido em vez de um modelo estatístico porque com 5 pontos anuais por
território um ajuste de série temporal é frágil, e sobretudo porque cada célula
precisa ser **auditável**: a SME tem de conseguir abrir qualquer número e ver
de onde ele veio para defender a alocação de vagas. Por isso os três
componentes ficam gravados junto com o resultado.

O erro é medido, não presumido: `backtest` projeta 2025 com dados até 2024 e
reporta MAPE por CRE. Territórios de baixa confiança são sinalizados, não
escondidos.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.logging_conf import get_logger
from app.models.analitico import HistoricoInscricao, ProjecaoDemanda
from app.models.enums import DEFASAGEM_GRUPAMENTO, Grupamento
from app.models.rede import NascidosVivos, Unidade

log = get_logger(__name__)

#: Situações que contam como demanda manifesta. Cancelamentos entram: a família
#: pediu a vaga, e o fato de o processo ter cancelado depois é falha do fluxo,
#: não ausência de demanda. Cada criança conta uma vez por ano.
ANOS_HISTORICOS = (2021, 2022, 2023, 2024, 2025)

#: Piso de crianças no histórico para confiar na taxa do próprio bairro.
MINIMO_PARA_TAXA_PROPRIA = 30


@dataclass(slots=True)
class Celula:
    """Uma célula da projeção, com a memória de cálculo completa."""

    bairro_norm: str
    bairro: str
    cre_numero: int | None
    grupamento: str
    ano_alvo: int
    ano_nascimento: int
    nascidos_vivos: int
    taxa_captacao: float
    fator_tendencia: float
    demanda_prevista: float
    fonte_taxa: str
    demanda_observada: int | None = None

    def memoria(self) -> dict:
        """Como o número foi obtido, componente a componente."""
        return {
            "formula": "nascidos_vivos x taxa_captacao x fator_tendencia",
            "nascidos_vivos": {
                "valor": self.nascidos_vivos,
                "ano": self.ano_nascimento,
                "fonte": "Nascidos Vivos RJ por bairro de residência",
            },
            "taxa_captacao": {
                "valor": round(self.taxa_captacao, 4),
                "fonte": self.fonte_taxa,
                "significado": (
                    "fração das crianças nascidas no bairro que se inscreveram "
                    "neste grupamento, média histórica 2021-2025"
                ),
            },
            "fator_tendencia": {
                "valor": round(self.fator_tendencia, 4),
                "fonte": "regressão linear da demanda do bairro nos 5 anos",
                "significado": "acima de 1 a procura vem crescendo",
            },
            "resultado": round(self.demanda_prevista, 1),
        }


def demanda_historica(db: Session) -> dict[tuple[str, str, int], int]:
    """Crianças distintas que pediram vaga, por bairro, grupamento e ano.

    Conta `aluno_anon` distinto e não a linha de opção — uma criança que
    escolheu 5 unidades é uma demanda, não cinco.
    """
    consulta = (
        select(
            HistoricoInscricao.bairro_norm,
            HistoricoInscricao.grupamento,
            HistoricoInscricao.ano,
            func.count(func.distinct(HistoricoInscricao.aluno_anon)),
        )
        .where(
            HistoricoInscricao.bairro_norm.is_not(None),
            HistoricoInscricao.grupamento.is_not(None),
        )
        .group_by(
            HistoricoInscricao.bairro_norm,
            HistoricoInscricao.grupamento,
            HistoricoInscricao.ano,
        )
    )
    return {
        (bairro, grupamento, ano): total
        for bairro, grupamento, ano, total in db.execute(consulta)
    }


def nascidos_por_bairro_ano(db: Session) -> dict[tuple[str, int], int]:
    consulta = select(
        NascidosVivos.bairro_norm, NascidosVivos.ano, NascidosVivos.quantidade
    )
    return {(bairro, ano): qtd for bairro, ano, qtd in db.execute(consulta)}


def cre_por_bairro(db: Session) -> dict[str, int]:
    """CRE predominante de cada bairro, pela contagem de unidades."""
    from app.core.texto import normalizar

    votos: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    consulta = select(Unidade.bairro, Unidade.cre_id).where(
        Unidade.bairro.is_not(None), Unidade.cre_id.is_not(None)
    )
    from app.models.rede import CRE

    numeros = {c.id: c.numero for c in db.execute(select(CRE)).scalars()}
    for bairro, cre_id in db.execute(consulta):
        chave = normalizar(bairro)
        if chave and cre_id in numeros:
            votos[chave][numeros[cre_id]] += 1
    return {
        bairro: max(contagem.items(), key=lambda item: item[1])[0]
        for bairro, contagem in votos.items()
    }


def _tendencia(valores: list[tuple[int, int]]) -> float:
    """Fator de tendência pela inclinação da reta ajustada aos anos.

    Devolve a razão entre o valor previsto pela reta no ano seguinte ao último
    e a média do período, limitada a [0,5 ; 1,5] — com 5 pontos, extrapolação
    mais agressiva que isso diz mais sobre ruído do que sobre tendência.
    """
    if len(valores) < 3:
        return 1.0
    n = len(valores)
    xs = [a for a, _ in valores]
    ys = [float(v) for _, v in valores]
    media_x = sum(xs) / n
    media_y = sum(ys) / n
    if media_y <= 0:
        return 1.0
    denominador = sum((x - media_x) ** 2 for x in xs)
    if denominador == 0:
        return 1.0
    inclinacao = sum((x - media_x) * (y - media_y) for x, y in zip(xs, ys, strict=True)) / denominador
    intercepto = media_y - inclinacao * media_x
    previsto = inclinacao * (max(xs) + 1) + intercepto
    fator = previsto / media_y if media_y else 1.0
    return max(0.5, min(1.5, fator))


def projetar(
    db: Session,
    ano_alvo: int,
    *,
    anos_base: tuple[int, ...] = ANOS_HISTORICOS,
    execucao: str | None = None,
    persistir: bool = True,
) -> list[Celula]:
    """Projeta a demanda de `ano_alvo` usando apenas `anos_base` como histórico.

    Restringir os anos-base é o que permite o backtest honesto: projetar 2025
    com dados até 2024 e comparar com o que de fato aconteceu.
    """
    nome_execucao = execucao or f"projecao_{ano_alvo}_base_{max(anos_base)}"
    demanda = demanda_historica(db)
    nascidos = nascidos_por_bairro_ano(db)
    cres = cre_por_bairro(db)

    # Taxa de captação: crianças inscritas / nascidos vivos da coorte.
    numerador: dict[tuple[str, str], int] = defaultdict(int)
    denominador: dict[tuple[str, str], int] = defaultdict(int)
    serie: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)

    for (bairro, grupamento, ano), total in demanda.items():
        if ano not in anos_base:
            continue
        defasagem = DEFASAGEM_GRUPAMENTO.get(grupamento)
        if defasagem is None:
            continue
        nascidos_coorte = nascidos.get((bairro, ano - defasagem))
        if not nascidos_coorte:
            continue
        numerador[(bairro, grupamento)] += total
        denominador[(bairro, grupamento)] += nascidos_coorte
        serie[(bairro, grupamento)].append((ano, total))

    # Taxa por CRE, usada como fallback em bairros com histórico ralo.
    num_cre: dict[tuple[int, str], int] = defaultdict(int)
    den_cre: dict[tuple[int, str], int] = defaultdict(int)
    for (bairro, grupamento), valor in numerador.items():
        cre = cres.get(bairro)
        if cre is not None:
            num_cre[(cre, grupamento)] += valor
            den_cre[(cre, grupamento)] += denominador[(bairro, grupamento)]

    taxa_global: dict[str, float] = {}
    for grupamento in Grupamento:
        total_num = sum(v for (_b, g), v in numerador.items() if g == str(grupamento))
        total_den = sum(v for (_b, g), v in denominador.items() if g == str(grupamento))
        taxa_global[str(grupamento)] = total_num / total_den if total_den else 0.0

    observada = {
        (b, g): total
        for (b, g, ano), total in demanda.items()
        if ano == ano_alvo
    }

    celulas: list[Celula] = []
    bairros = {b for (b, _a) in nascidos}

    for bairro in sorted(bairros):
        cre = cres.get(bairro)
        for grupamento_enum in Grupamento:
            grupamento = str(grupamento_enum)
            defasagem = DEFASAGEM_GRUPAMENTO[grupamento_enum]
            ano_nascimento = ano_alvo - defasagem
            nascidos_coorte = nascidos.get((bairro, ano_nascimento), 0)
            if not nascidos_coorte:
                continue

            chave = (bairro, grupamento)
            den = denominador.get(chave, 0)
            if den >= MINIMO_PARA_TAXA_PROPRIA:
                taxa = numerador[chave] / den
                fonte = "BAIRRO"
            elif cre is not None and den_cre.get((cre, grupamento), 0) > 0:
                taxa = num_cre[(cre, grupamento)] / den_cre[(cre, grupamento)]
                fonte = "CRE"
            else:
                taxa = taxa_global.get(grupamento, 0.0)
                fonte = "MUNICIPIO"

            fator = _tendencia(sorted(serie.get(chave, [])))
            prevista = nascidos_coorte * taxa * fator

            celulas.append(
                Celula(
                    bairro_norm=bairro,
                    bairro=bairro,
                    cre_numero=cre,
                    grupamento=grupamento,
                    ano_alvo=ano_alvo,
                    ano_nascimento=ano_nascimento,
                    nascidos_vivos=nascidos_coorte,
                    taxa_captacao=taxa,
                    fator_tendencia=fator,
                    demanda_prevista=prevista,
                    fonte_taxa=fonte,
                    demanda_observada=observada.get(chave),
                )
            )

    if persistir:
        db.execute(delete(ProjecaoDemanda).where(ProjecaoDemanda.execucao == nome_execucao))
        for celula in celulas:
            db.add(
                ProjecaoDemanda(
                    execucao=nome_execucao,
                    bairro_norm=celula.bairro_norm,
                    bairro=celula.bairro,
                    cre_numero=celula.cre_numero,
                    grupamento=celula.grupamento,
                    ano_alvo=celula.ano_alvo,
                    nascidos_vivos=celula.nascidos_vivos,
                    ano_nascimento=celula.ano_nascimento,
                    taxa_captacao=celula.taxa_captacao,
                    fator_tendencia=celula.fator_tendencia,
                    demanda_prevista=celula.demanda_prevista,
                    demanda_observada=celula.demanda_observada,
                    fonte_taxa=celula.fonte_taxa,
                )
            )
        db.flush()

    log.info(
        "projeção %s: %d células (base até %d)",
        nome_execucao,
        len(celulas),
        max(anos_base),
    )
    return celulas


def backtest(db: Session, ano_alvo: int = 2025) -> dict:
    """Projeta `ano_alvo` sem usá-lo e mede o erro contra o que aconteceu.

    Reporta MAPE (erro percentual absoluto médio) por CRE. Onde o MAPE é alto,
    o resultado é sinalizado como baixa confiança — a SME precisa saber onde a
    projeção ajuda e onde ela ainda não substitui o olhar humano.
    """
    anos_base = tuple(a for a in ANOS_HISTORICOS if a < ano_alvo)
    if not anos_base:
        raise ValueError(f"sem anos anteriores a {ano_alvo} para treinar")

    celulas = projetar(
        db,
        ano_alvo,
        anos_base=anos_base,
        execucao=f"backtest_{ano_alvo}",
        persistir=True,
    )
    com_observado = [
        c for c in celulas if c.demanda_observada and c.demanda_observada > 0
    ]

    def mape(itens: list[Celula]) -> float | None:
        """Erro percentual absoluto médio, por célula.

        Sensível a células minúsculas: um bairro com 1 criança observada e 5
        previstas contribui com 400%. Útil para achar onde o método falha,
        ruim para julgar o método como um todo.
        """
        if not itens:
            return None
        return round(
            100
            * sum(
                abs(c.demanda_prevista - c.demanda_observada) / c.demanda_observada
                for c in itens
            )
            / len(itens),
            1,
        )

    def wmape(itens: list[Celula]) -> float | None:
        """Erro absoluto total sobre demanda total — ponderado por volume.

        É a métrica que importa para dimensionar vaga: errar 3 crianças num
        bairro de 400 não é o mesmo que errar 3 num bairro de 4, e o MAPE
        simples trata os dois casos como equivalentes.
        """
        if not itens:
            return None
        total = sum(c.demanda_observada for c in itens)
        if not total:
            return None
        erro = sum(
            abs(c.demanda_prevista - c.demanda_observada) for c in itens
        )
        return round(100 * erro / total, 1)

    def vies(itens: list[Celula]) -> float | None:
        """Viés sistemático: positivo superestima, negativo subestima."""
        if not itens:
            return None
        total = sum(c.demanda_observada for c in itens)
        if not total:
            return None
        desvio = sum(c.demanda_prevista - c.demanda_observada for c in itens)
        return round(100 * desvio / total, 1)

    por_cre: dict[int | None, list[Celula]] = defaultdict(list)
    for celula in com_observado:
        por_cre[celula.cre_numero].append(celula)

    detalhe_cre = []
    for cre, itens in sorted(por_cre.items(), key=lambda kv: (kv[0] is None, kv[0])):
        erro_ponderado = wmape(itens)
        detalhe_cre.append(
            {
                "cre": cre,
                "celulas": len(itens),
                "mape": mape(itens),
                "wmape": erro_ponderado,
                "vies": vies(itens),
                "demanda_prevista": round(sum(c.demanda_prevista for c in itens)),
                "demanda_observada": sum(c.demanda_observada for c in itens),
                # A confiança se apoia no erro ponderado, não no MAPE simples:
                # acima de 30% o número serve para ordenar prioridade entre
                # territórios, não para dimensionar vaga. Dizer isso é parte
                # do entregável — projeção que a SME não pode defender não serve.
                "confianca": "BAIXA" if (erro_ponderado or 0) > 30 else "ACEITAVEL",
            }
        )

    return {
        "ano_alvo": ano_alvo,
        "anos_base": list(anos_base),
        "celulas_avaliadas": len(com_observado),
        "mape_geral": mape(com_observado),
        "wmape_geral": wmape(com_observado),
        "vies_geral": vies(com_observado),
        "demanda_prevista_total": round(
            sum(c.demanda_prevista for c in com_observado)
        ),
        "demanda_observada_total": sum(
            c.demanda_observada for c in com_observado
        ),
        "por_cre": detalhe_cre,
    }

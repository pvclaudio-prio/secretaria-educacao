"""Simulação comparativa de políticas de alocação — a resposta do Eixo 2.

O briefing pergunta: *"é possível mudar a lógica de classificação para otimizar
o preenchimento das vagas? Qual seria a melhor forma de reorganizar o processo,
garantindo agilidade e evitando gargalos, sem comprometer o fluxo contínuo de
matrículas?"*

Responder isso com opinião não serve. Este módulo monta os candidatos e os
pools a partir de um processo real — vivo ou histórico — e roda as **duas**
políticas sobre exatamente os mesmos dados, medindo a diferença.

A métrica central é a **vaga fantasma**: vaga contabilizada como ocupada por
uma criança que já tem outra. Na lógica atual ela existe por desenho (o mesmo
CPF é classificado nas 5 opções ao mesmo tempo); na aceitação diferida ela é
zero por construção. Cada vaga fantasma vira, semanas depois, um registro
`Cancelado pelo sistema` — os 326.316 da base.
"""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, selectinload

from app.core.logging_conf import get_logger
from app.models.analitico import (
    HistoricoInscricao,
    HistoricoResposta,
    Simulacao,
    SimulacaoResultado,
)
from app.models.enums import Politica, SituacaoOpcao
from app.models.inscricao import Inscricao, InscricaoOpcao
from app.models.rede import Oferta, Unidade
from app.services.alocacao import (
    Candidato,
    OpcaoCandidato,
    Pool,
    ResultadoAlocacao,
    alocar,
)

log = get_logger(__name__)


def chave_pool(unidade: str | int, grupamento: str | None, turno: str | None) -> str:
    """Identifica um conjunto de vagas: unidade x grupamento x turno."""
    return f"{unidade}|{(grupamento or '').strip()}|{(turno or '').strip()}"


@dataclass(slots=True)
class Cenario:
    """Entrada pronta para as duas políticas."""

    candidatos: list[Candidato]
    pools: dict[str, Pool]
    descricao: str

    @property
    def vagas_ofertadas(self) -> int:
        return sum(p.vagas for p in self.pools.values())


def montar_cenario_processo(db: Session, processo_id: int) -> Cenario:
    """Monta o cenário a partir das inscrições vivas de um processo."""
    ofertas = db.execute(select(Oferta)).scalars()
    unidades = {u.id: u for u in db.execute(select(Unidade)).scalars()}
    pools = {
        chave_pool(o.unidade_id, o.grupamento, o.turno): Pool(
            chave=chave_pool(o.unidade_id, o.grupamento, o.turno),
            vagas=o.vagas_total,
            unidade_id=o.unidade_id,
            grupamento=o.grupamento,
            turno=o.turno,
        )
        for o in ofertas
    }

    inscricoes = db.execute(
        select(Inscricao)
        .where(Inscricao.processo_id == processo_id)
        .options(selectinload(Inscricao.opcoes))
    ).scalars()

    candidatos: list[Candidato] = []
    for inscricao in inscricoes:
        opcoes = [
            OpcaoCandidato(
                ordem=o.ordem,
                pool=chave_pool(o.unidade_id, inscricao.grupamento, inscricao.turno),
                distancia_km=o.distancia_km,
                opcao_id=o.id,
            )
            for o in sorted(inscricao.opcoes, key=lambda o: o.ordem)
        ]
        if not opcoes:
            continue
        criterios = sum(
            1
            for r in inscricao.respostas
            if r.resposta and r.processo_pergunta.is_criterio_desempate
        )
        candidatos.append(
            Candidato(
                chave=inscricao.protocolo,
                pontuacao=inscricao.pontuacao_total,
                opcoes=opcoes,
                criterios_desempate=criterios,
                criado_em=inscricao.dt_criacao.replace(tzinfo=None)
                if inscricao.dt_criacao
                else None,
                inscricao_id=inscricao.id,
            )
        )

    _ = unidades  # mantido para clareza de leitura do cenário
    return Cenario(
        candidatos=candidatos,
        pools=pools,
        descricao=f"processo {processo_id}: {len(candidatos)} crianças",
    )


def montar_cenario_historico(
    db: Session, ano: int, *, limite_criancas: int | None = None
) -> Cenario:
    """Monta o cenário a partir de um ano real de 2021 a 2025.

    A capacidade de cada pool é reconstruída pelo que de fato foi ocupado
    naquele ano — as opções `Confirmado` mais as `Selecionado`. É a melhor
    aproximação disponível da oferta real, já que a base extraída traz a
    demanda e o desfecho, não o parâmetro de vagas.
    """
    situacoes_ocupadas = [
        str(SituacaoOpcao.CONFIRMADO),
        str(SituacaoOpcao.SELECIONADO),
        str(SituacaoOpcao.SELECIONADO_DA_LISTA),
    ]

    capacidade = db.execute(
        select(
            HistoricoInscricao.unidade_norm,
            HistoricoInscricao.grupamento,
            HistoricoInscricao.horario,
            func.count(func.distinct(HistoricoInscricao.aluno_anon)),
        )
        .where(
            HistoricoInscricao.ano == ano,
            HistoricoInscricao.situacao.in_(situacoes_ocupadas),
        )
        .group_by(
            HistoricoInscricao.unidade_norm,
            HistoricoInscricao.grupamento,
            HistoricoInscricao.horario,
        )
    )
    pools: dict[str, Pool] = {}
    for unidade, grupamento, horario, vagas in capacidade:
        chave = chave_pool(unidade, grupamento, horario)
        pools[chave] = Pool(
            chave=chave, vagas=vagas, grupamento=grupamento or "", turno=horario or ""
        )

    pontuacoes = {
        (r.prm_id, r.plm_id, r.ipl_id): r.pontuacao
        for r in db.execute(
            select(HistoricoResposta).where(HistoricoResposta.ano == ano)
        ).scalars()
    }

    linhas = db.execute(
        select(
            HistoricoInscricao.prm_id,
            HistoricoInscricao.plm_id,
            HistoricoInscricao.ipl_id,
            HistoricoInscricao.aluno_anon,
            HistoricoInscricao.opcao,
            HistoricoInscricao.unidade_norm,
            HistoricoInscricao.grupamento,
            HistoricoInscricao.horario,
            HistoricoInscricao.data_criacao,
        )
        .where(HistoricoInscricao.ano == ano)
        .order_by(HistoricoInscricao.aluno_anon, HistoricoInscricao.opcao)
        .execution_options(yield_per=50_000)
    )

    por_crianca: dict[str, dict] = {}
    for prm, plm, ipl, aluno, opcao, unidade, grupamento, horario, criado in linhas:
        registro = por_crianca.get(aluno)
        if registro is None:
            registro = {
                "chave_inscricao": (prm, plm, ipl),
                "opcoes": [],
                "criado": criado,
            }
            por_crianca[aluno] = registro
        chave = chave_pool(unidade, grupamento, horario)
        if chave in pools and all(o.pool != chave for o in registro["opcoes"]):
            registro["opcoes"].append(
                OpcaoCandidato(ordem=opcao or len(registro["opcoes"]) + 1, pool=chave)
            )

    candidatos: list[Candidato] = []
    for aluno, registro in por_crianca.items():
        if not registro["opcoes"]:
            continue
        candidatos.append(
            Candidato(
                chave=aluno,
                pontuacao=pontuacoes.get(registro["chave_inscricao"], 0),
                opcoes=sorted(registro["opcoes"], key=lambda o: o.ordem),
                criado_em=registro["criado"],
            )
        )
        if limite_criancas and len(candidatos) >= limite_criancas:
            break

    return Cenario(
        candidatos=candidatos,
        pools=pools,
        descricao=f"histórico {ano}: {len(candidatos)} crianças, {len(pools)} pools",
    )


def _metricas(resultado: ResultadoAlocacao, cenario: Cenario) -> dict:
    """Traduz o resultado bruto nas métricas que a SME usa para decidir."""
    atendidos = resultado.candidatos_atendidos
    ofertas = resultado.ofertas_emitidas
    fantasma = resultado.vagas_fantasma

    # Cada oferta excedente vira, no fluxo real, um cancelamento: a família
    # confirma numa unidade (as outras viram "Cancelado na confirmacao") ou não
    # responde a tempo (viram "Cancelado pelo sistema").
    cancelamentos = fantasma

    # Rodadas de convocação necessárias para preencher as vagas presas. Na
    # política atual cada vaga fantasma exige uma nova chamada, com seus 3 dias.
    rodadas = resultado.rodadas if resultado.politica == str(Politica.DIFERIDA) else (
        1 + (1 if fantasma else 0)
    )

    return {
        "politica": resultado.politica,
        "criancas": len(cenario.candidatos),
        "vagas_ofertadas": cenario.vagas_ofertadas,
        "ofertas_emitidas": ofertas,
        "vagas_preenchidas": len(atendidos),
        "vagas_fantasma": fantasma,
        "criancas_multi_vaga": resultado.criancas_multi_vaga,
        "cancelamentos_previstos": cancelamentos,
        "rodadas_convocacao": rodadas,
        "sem_vaga": len(cenario.candidatos) - len(atendidos),
        "taxa_preenchimento": (
            round(100 * len(atendidos) / cenario.vagas_ofertadas, 1)
            if cenario.vagas_ofertadas
            else 0.0
        ),
        "ordem_media_atendida": resultado.ordem_media_atendida(),
        "distancia_mediana_km": resultado.distancia_mediana(),
    }


def _calcular_ganho(atual: dict, diferida: dict) -> dict:
    """Diferença entre as duas políticas, na moeda que a SME decide."""
    return {
        "vagas_fantasma_eliminadas": atual["vagas_fantasma"] - diferida["vagas_fantasma"],
        "cancelamentos_evitados": (
            atual["cancelamentos_previstos"] - diferida["cancelamentos_previstos"]
        ),
        "criancas_a_mais_atendidas": (
            diferida["vagas_preenchidas"] - atual["vagas_preenchidas"]
        ),
        "ganho_preenchimento_pp": round(
            diferida["taxa_preenchimento"] - atual["taxa_preenchimento"], 1
        ),
    }


def comparar(
    db: Session,
    cenario: Cenario,
    *,
    seed: int = 42,
    processo_id: int | None = None,
    ano_historico: int | None = None,
    persistir: bool = True,
) -> dict:
    """Roda as duas políticas sobre o mesmo cenário e devolve o comparativo.

    Persiste no máximo uma simulação salva por escopo (ano histórico ou
    processo vivo): cada nova execução apaga a anterior do mesmo escopo antes
    de gravar, para que a tela sempre reflita a última comparação rodada sem
    acumular histórico infinito.
    """
    inicio = time.perf_counter()
    saidas: dict[str, dict] = {}

    for politica in (Politica.ATUAL, Politica.DIFERIDA):
        # Cada política recebe candidatos limpos: `proxima` é estado interno da
        # aceitação diferida e não pode vazar de uma execução para a outra.
        for candidato in cenario.candidatos:
            candidato.proxima = 0
        resultado = alocar(str(politica), cenario.candidatos, cenario.pools, seed=seed)
        saidas[str(politica)] = _metricas(resultado, cenario)

    atual = saidas[str(Politica.ATUAL)]
    diferida = saidas[str(Politica.DIFERIDA)]
    duracao = round(time.perf_counter() - inicio, 2)
    ganho = _calcular_ganho(atual, diferida)

    comparativo = {
        "cenario": cenario.descricao,
        "seed": seed,
        "duracao_s": duracao,
        "resultados": saidas,
        "ganho": ganho,
        "leitura": _narrar(atual, diferida, ganho),
    }

    if persistir:
        filtro_escopo = (
            [Simulacao.ano_historico == ano_historico]
            if ano_historico
            else [Simulacao.processo_id == processo_id]
        )
        db.execute(delete(Simulacao).where(*filtro_escopo))

        simulacao = Simulacao(
            processo_id=processo_id,
            ano_historico=ano_historico,
            escopo="HISTORICO" if ano_historico else "PROCESSO",
            parametros={"seed": seed, "cenario": cenario.descricao},
            duracao_s=duracao,
        )
        db.add(simulacao)
        db.flush()
        for politica, metricas in saidas.items():
            db.add(
                SimulacaoResultado(
                    simulacao_id=simulacao.id,
                    politica=politica,
                    criancas=metricas["criancas"],
                    vagas_ofertadas=metricas["vagas_ofertadas"],
                    vagas_preenchidas=metricas["vagas_preenchidas"],
                    vagas_fantasma=metricas["vagas_fantasma"],
                    criancas_multi_vaga=metricas["criancas_multi_vaga"],
                    cancelamentos_previstos=metricas["cancelamentos_previstos"],
                    rodadas_convocacao=metricas["rodadas_convocacao"],
                    sem_vaga=metricas["sem_vaga"],
                    distancia_mediana_km=metricas["distancia_mediana_km"],
                    ordem_media_atendida=metricas["ordem_media_atendida"],
                    detalhe=metricas,
                )
            )
        db.flush()
        comparativo["simulacao_id"] = simulacao.id

    log.info("simulação concluída em %ss: %s", duracao, ganho)
    return comparativo


def buscar_ultima(
    db: Session,
    *,
    ano_historico: int | None = None,
    processo_id: int | None = None,
) -> dict | None:
    """Reconstrói o último comparativo salvo para o escopo, sem recalcular nada.

    As métricas completas de cada política já ficam guardadas em
    `SimulacaoResultado.detalhe` na hora da execução — aqui só remontamos o
    mesmo formato de dict que `comparar` devolve.
    """
    filtro_escopo = (
        Simulacao.ano_historico == ano_historico
        if ano_historico
        else Simulacao.processo_id == processo_id
    )
    simulacao = db.execute(
        select(Simulacao).where(filtro_escopo).order_by(Simulacao.criado_em.desc())
    ).scalars().first()
    if simulacao is None:
        return None

    resultados = db.execute(
        select(SimulacaoResultado).where(SimulacaoResultado.simulacao_id == simulacao.id)
    ).scalars()
    saidas = {r.politica: r.detalhe for r in resultados}
    if str(Politica.ATUAL) not in saidas or str(Politica.DIFERIDA) not in saidas:
        return None

    atual = saidas[str(Politica.ATUAL)]
    diferida = saidas[str(Politica.DIFERIDA)]
    ganho = _calcular_ganho(atual, diferida)

    return {
        "cenario": (simulacao.parametros or {}).get("cenario", ""),
        "seed": (simulacao.parametros or {}).get("seed", 42),
        "duracao_s": simulacao.duracao_s,
        "resultados": saidas,
        "ganho": ganho,
        "leitura": _narrar(atual, diferida, ganho),
        "simulacao_id": simulacao.id,
        "criado_em": simulacao.criado_em,
    }


def _narrar(atual: dict, diferida: dict, ganho: dict) -> str:
    """Frase pronta para a tela, sem enfeite."""
    if ganho["vagas_fantasma_eliminadas"] <= 0:
        return (
            "Neste cenário as duas políticas produzem o mesmo resultado — não há "
            "concorrência suficiente entre as opções para gerar vaga fantasma."
        )
    return (
        f"A lógica atual emitiu {atual['ofertas_emitidas']} ofertas para "
        f"{atual['vagas_preenchidas']} crianças distintas, deixando "
        f"{atual['vagas_fantasma']} vaga(s) presa(s) com quem já tinha outra. "
        f"A aceitação diferida emitiu exatamente uma oferta por criança, "
        f"eliminou as {ganho['vagas_fantasma_eliminadas']} vagas fantasma e "
        f"atendeu {ganho['criancas_a_mais_atendidas']} criança(s) a mais "
        f"({ganho['ganho_preenchimento_pp']:+} p.p. de preenchimento)."
    )


def desfecho_real(db: Session, ano: int) -> dict:
    """O que de fato aconteceu naquele ano, para ancorar a simulação.

    Sem esta âncora a comparação seria só um exercício teórico: aqui fica claro
    que o volume de cancelamento que a política atual produz na simulação tem
    contraparte medida na base real.
    """
    contagem = dict(
        db.execute(
            select(HistoricoInscricao.situacao, func.count())
            .where(HistoricoInscricao.ano == ano)
            .group_by(HistoricoInscricao.situacao)
        ).all()
    )
    total = sum(contagem.values())
    criancas = db.execute(
        select(func.count(func.distinct(HistoricoInscricao.aluno_anon))).where(
            HistoricoInscricao.ano == ano
        )
    ).scalar_one()
    return {
        "ano": ano,
        "opcoes": total,
        "criancas": criancas,
        "por_situacao": contagem,
        "cancelado_pelo_sistema": contagem.get(
            str(SituacaoOpcao.CANCELADO_PELO_SISTEMA), 0
        ),
        "pct_cancelado_pelo_sistema": (
            round(
                100
                * contagem.get(str(SituacaoOpcao.CANCELADO_PELO_SISTEMA), 0)
                / total,
                1,
            )
            if total
            else 0.0
        ),
    }


def resumo_por_unidade(
    resultado: ResultadoAlocacao, pools: dict[str, Pool]
) -> list[dict]:
    """Ocupação e fila por pool, para o drill-down da tela de simulação."""
    ocupacao: dict[str, int] = defaultdict(int)
    for atribuicao in resultado.atribuicoes:
        ocupacao[atribuicao.pool] += 1
    return [
        {
            "pool": chave,
            "grupamento": pool.grupamento,
            "turno": pool.turno,
            "vagas": pool.vagas,
            "ocupadas": ocupacao.get(chave, 0),
            "em_espera": len(resultado.espera.get(chave, [])),
        }
        for chave, pool in pools.items()
    ]

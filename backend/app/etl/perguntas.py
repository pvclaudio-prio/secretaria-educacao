"""Carga do catálogo de perguntas e da régua de pontuação (Query C).

São 65 linhas — 13 perguntas por ano, 24 perguntas distintas ao longo dos 5
processos. É a tabela que documenta o Gap 4: *"os pesos dos critérios
socioeconômicos foram revisados em 2024 e de novo em 2025, dificultando
explicar às famílias por que sua posição mudou de um ano para outro"*.

O peso é gravado exatamente como veio de cada processo. Normalizar pesos entre
anos produziria série temporal falsa — a pergunta sobre deficiência valia 100
pontos até 2023 e passou a 25 em 2024; o CadÚnico virou 51 pontos isolados
em 2025.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging_conf import get_logger
from app.etl.comum import Contador, como_int, ler_csv_dict, limpar
from app.models.processo import Pergunta, Processo, ProcessoPergunta

log = get_logger(__name__)

#: Processos cobertos pela extração, com o ano de cada um.
PROCESSOS_HISTORICOS = {179: 2021, 181: 2022, 184: 2023, 194: 2024, 195: 2025}

#: Processo vigente, criado a partir da régua de 2025.
PRM_2026 = 196
ANO_2026 = 2026

#: Calendário oficial da Resolução SME 542/2025 (Anexo I, Capítulo III).
CALENDARIO_2026 = {
    "dt_inscricao_ini": date(2025, 12, 9),
    "dt_inscricao_fim": date(2025, 12, 12),
    "dt_classificacao": date(2026, 1, 13),
    "dt_resultado": date(2026, 1, 21),
    "dt_confirmacao_ini": date(2026, 1, 22),
    "dt_confirmacao_fim": date(2026, 1, 29),
}


def carregar_perguntas(db: Session, dados_dir: Path) -> Contador:
    """Cria processos, catálogo de perguntas e a régua de cada ano."""
    contador = Contador("processo_pergunta")
    caminho = (
        dados_dir
        / "Bases IC_ ClassificadoseFila"
        / "03_QueryC_PerguntasComDescricao.csv"
    )
    if not caminho.exists():
        log.warning("catálogo de perguntas não encontrado em %s", caminho)
        return contador

    processos: dict[int, Processo] = {
        p.prm_id: p for p in db.execute(select(Processo)).scalars()
    }
    perguntas: dict[int, Pergunta] = {
        p.perg_id: p for p in db.execute(select(Pergunta)).scalars()
    }
    existentes: dict[tuple[int, int], ProcessoPergunta] = {
        (pp.processo_id, pp.pergunta_id): pp
        for pp in db.execute(select(ProcessoPergunta)).scalars()
    }

    for linha in ler_csv_dict(caminho):
        contador.lidos += 1
        prm_id = como_int(linha.get("prm_id"))
        ano = como_int(linha.get("ano"))
        perg_id = como_int(linha.get("perg_id"))
        ich_perg_id = como_int(linha.get("ich_perg_id"))
        if None in (prm_id, ano, perg_id, ich_perg_id):
            contador.ignorar("chave_incompleta")
            continue

        texto = (limpar(linha.get("pergunta_texto")) or "").strip()
        pontuacao = como_int(linha.get("perg_pontuacao")) or 0
        ordem = como_int(linha.get("perg_ordemVisualizacao")) or 0
        # `perg_criterio = Sim` marca desempate e equivale a pontuação zero.
        criterio = (limpar(linha.get("perg_criterio")) or "Nao").strip().lower() == "sim"

        processo = processos.get(prm_id)
        if processo is None:
            processo = Processo(prm_id=prm_id, ano=ano, nome=f"Inscrição Creche {ano}")
            db.add(processo)
            db.flush()
            processos[prm_id] = processo

        pergunta = perguntas.get(perg_id)
        if pergunta is None:
            pergunta = Pergunta(perg_id=perg_id, texto=texto)
            db.add(pergunta)
            db.flush()
            perguntas[perg_id] = pergunta

        chave = (processo.id, pergunta.id)
        registro = existentes.get(chave)
        if registro is None:
            registro = ProcessoPergunta(
                processo_id=processo.id,
                pergunta_id=pergunta.id,
                ich_perg_id=ich_perg_id,
                ordem=ordem,
                pontuacao=pontuacao,
                is_criterio_desempate=criterio,
                texto=texto,
            )
            db.add(registro)
            existentes[chave] = registro
            contador.inseridos += 1
        else:
            registro.ich_perg_id = ich_perg_id
            registro.ordem = ordem
            registro.pontuacao = pontuacao
            registro.is_criterio_desempate = criterio
            registro.texto = texto
            contador.atualizados += 1

    db.flush()
    contador.registrar_log()
    return contador


def criar_processo_vigente(db: Session) -> Processo:
    """Cria o processo 2026 copiando a régua de 2025.

    É a etapa de *parametrização* descrita pela SME: o processo do ano seguinte
    nasce a partir do anterior e é então ajustado pela equipe. A cópia preserva
    texto, ordem e peso; a partir daí as duas réguas evoluem de forma
    independente, e o histórico de 2025 nunca é alterado.
    """
    vigente = db.execute(
        select(Processo).where(Processo.prm_id == PRM_2026)
    ).scalar_one_or_none()
    if vigente is not None:
        return vigente

    base = db.execute(
        select(Processo).where(Processo.prm_id == 195)
    ).scalar_one_or_none()

    vigente = Processo(
        prm_id=PRM_2026,
        ano=ANO_2026,
        nome="Inscrição Creche 2026",
        vigente=True,
        **CALENDARIO_2026,
    )
    db.add(vigente)
    db.flush()

    if base is not None:
        regua = db.execute(
            select(ProcessoPergunta)
            .where(ProcessoPergunta.processo_id == base.id)
            .order_by(ProcessoPergunta.ordem)
        ).scalars()
        for origem in regua:
            db.add(
                ProcessoPergunta(
                    processo_id=vigente.id,
                    pergunta_id=origem.pergunta_id,
                    ich_perg_id=origem.ich_perg_id,
                    ordem=origem.ordem,
                    pontuacao=origem.pontuacao,
                    is_criterio_desempate=origem.is_criterio_desempate,
                    texto=origem.texto,
                )
            )

    # Garante um único processo vigente.
    for processo in db.execute(select(Processo)).scalars():
        processo.vigente = processo.prm_id == PRM_2026

    db.flush()
    log.info("processo vigente %s/%s criado a partir da régua de 2025", PRM_2026, ANO_2026)
    return vigente

"""Orquestrador da carga inicial.

Uso:

    python -m app.etl.seed --all
    python -m app.etl.seed --rede --territorio      # sem a base histórica
    python -m app.etl.seed --all --dados-dir /caminho/para/criacao/dados

Todas as etapas são idempotentes: rodar duas vezes não duplica nada. As cargas
volumosas detectam que já foram feitas e se pulam, o que torna seguro reexecutar
o seed depois de acrescentar uma etapa nova.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.feriados import feriados_do_ano
from app.core.logging_conf import configurar_logging, get_logger
from app.etl import historico, perguntas, territorio, unidades
from app.models.rede import Feriado
from app.services import identidade

log = get_logger(__name__)

ANOS_FERIADOS = range(2021, 2031)


def carregar_feriados(db: Session) -> int:
    """Materializa os feriados para consulta e auditoria pela SME."""
    from sqlalchemy import select
    from datetime import datetime

    existentes = {
        f.data.date() if isinstance(f.data, datetime) else f.data
        for f in db.execute(select(Feriado)).scalars()
    }
    total = 0
    for ano in ANOS_FERIADOS:
        for dia, nome in feriados_do_ano(ano).items():
            if dia in existentes:
                continue
            ambito = "MUNICIPAL" if (dia.month, dia.day) in {(1, 20), (4, 23)} else "NACIONAL"
            db.add(Feriado(data=datetime.combine(dia, datetime.min.time()), nome=nome, ambito=ambito))
            total += 1
    db.flush()
    log.info("feriados: %d inseridos", total)
    return total


def executar(
    db: Session,
    dados_dir: Path,
    *,
    rede: bool = True,
    processos: bool = True,
    territorio_: bool = True,
    base_historica: bool = True,
    diagnostico: bool = True,
) -> dict:
    """Roda as etapas selecionadas e devolve o relatório consolidado."""
    inicio = time.perf_counter()
    relatorio: dict = {"etapas": []}

    if rede:
        relatorio["etapas"].append(unidades.carregar_cres(db).resumo())
        relatorio["etapas"].append(unidades.carregar_unidades(db, dados_dir).resumo())
        db.commit()

    if processos:
        relatorio["etapas"].append(perguntas.carregar_perguntas(db, dados_dir).resumo())
        vigente = perguntas.criar_processo_vigente(db)
        relatorio["processo_vigente"] = {
            "prm_id": vigente.prm_id,
            "ano": vigente.ano,
            "nome": vigente.nome,
        }
        db.commit()

    if base_historica:
        # A Query A precisa vir antes do mapa de CEP, que a usa como fonte, e
        # antes do diagnóstico de identidade, que varre suas linhas.
        relatorio["etapas"].append(historico.carregar_query_a(db, dados_dir).resumo())
        relatorio["etapas"].append(historico.carregar_query_b(db, dados_dir).resumo())

    if territorio_:
        relatorio["etapas"].append(territorio.carregar_microareas(db, dados_dir).resumo())
        relatorio["etapas"].append(territorio.calcular_centroides(db).resumo())
        relatorio["etapas"].append(
            territorio.calcular_cep_bairro(db, dados_dir).resumo()
        )
        relatorio["etapas"].append(
            territorio.carregar_nascidos_vivos(db, dados_dir).resumo()
        )
        relatorio["feriados"] = carregar_feriados(db)
        db.commit()

    if diagnostico:
        # O diagnóstico depende de a base histórica estar no banco, não de ela
        # ter sido carregada nesta execução — rodar o seed por partes é comum.
        from sqlalchemy import func, select

        from app.models.analitico import HistoricoInscricao

        linhas = db.execute(
            select(func.count()).select_from(HistoricoInscricao)
        ).scalar_one()
        if linhas:
            relatorio["identidade"] = identidade.diagnosticar_historico(db)
            db.commit()
        else:
            log.warning(
                "diagnóstico de identidade pulado: base histórica vazia "
                "(rode antes com --historico)"
            )

    relatorio["duracao_s"] = round(time.perf_counter() - inicio, 1)
    return relatorio


def main() -> None:
    parser = argparse.ArgumentParser(description="Carga inicial da plataforma SME-Rio")
    parser.add_argument("--all", action="store_true", help="roda todas as etapas")
    parser.add_argument("--rede", action="store_true", help="CREs e unidades")
    parser.add_argument("--processos", action="store_true", help="perguntas e régua")
    parser.add_argument("--territorio", action="store_true", help="mapa e nascidos vivos")
    parser.add_argument("--historico", action="store_true", help="Queries A e B")
    parser.add_argument("--identidade", action="store_true", help="diagnóstico do Gap 3")
    parser.add_argument("--dados-dir", type=Path, default=settings.dados_dir)
    args = parser.parse_args()

    configurar_logging(settings.log_level)

    selecionou = any(
        [args.rede, args.processos, args.territorio, args.historico, args.identidade]
    )
    tudo = args.all or not selecionou

    if not args.dados_dir.exists():
        raise SystemExit(f"diretório de dados não encontrado: {args.dados_dir}")

    with SessionLocal() as db:
        relatorio = executar(
            db,
            args.dados_dir,
            rede=tudo or args.rede,
            processos=tudo or args.processos,
            territorio_=tudo or args.territorio,
            base_historica=tudo or args.historico,
            diagnostico=tudo or args.identidade,
        )
        db.commit()

    log.info("=== SEED CONCLUÍDO em %ss ===", relatorio["duracao_s"])
    for etapa in relatorio["etapas"]:
        log.info("  %s", etapa)
    if "identidade" in relatorio:
        log.info("  identidade (Gap 3): %s", relatorio["identidade"])


if __name__ == "__main__":
    main()

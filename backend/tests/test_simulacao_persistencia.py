"""Persistência da comparação de políticas: salvar, sobrescrever, reconstruir.

Cobre a exigência de que a tela de Classificação não precise rodar a
comparação a cada visita: o resultado fica salvo por escopo (ano histórico ou
processo vivo) e cada nova execução substitui a anterior do mesmo escopo, em
vez de acumular.
"""

from __future__ import annotations

from sqlalchemy import select

from app.models.analitico import Simulacao
from app.services.alocacao import Candidato, OpcaoCandidato, Pool
from app.services.simulacao import Cenario, buscar_ultima, comparar


def _cenario_simples() -> Cenario:
    pools = {
        "A": Pool(chave="A", vagas=1, unidade_id=1, grupamento="BERCARIO", turno="INTEGRAL"),
    }
    candidatos = [
        Candidato(
            chave="crianca-1",
            pontuacao=10,
            opcoes=[OpcaoCandidato(ordem=1, pool="A")],
        ),
        Candidato(
            chave="crianca-2",
            pontuacao=5,
            opcoes=[OpcaoCandidato(ordem=1, pool="A")],
        ),
    ]
    return Cenario(candidatos=candidatos, pools=pools, descricao="cenário de teste")


class TestPersistenciaComparacao:
    def test_rodar_de_novo_sobrescreve_em_vez_de_acumular(self, db):
        cenario = _cenario_simples()

        comparar(db, cenario, seed=1, ano_historico=2099)
        comparar(db, cenario, seed=2, ano_historico=2099)
        db.flush()

        registros = db.execute(
            select(Simulacao).where(Simulacao.ano_historico == 2099)
        ).scalars().all()
        assert len(registros) == 1
        assert registros[0].parametros["seed"] == 2

    def test_escopos_diferentes_nao_se_apagam(self, db):
        cenario = _cenario_simples()

        comparar(db, cenario, seed=1, ano_historico=2098)
        comparar(db, cenario, seed=1, ano_historico=2097)
        db.flush()

        anos = {
            row.ano_historico
            for row in db.execute(
                select(Simulacao).where(Simulacao.ano_historico.in_([2098, 2097]))
            ).scalars()
        }
        assert anos == {2098, 2097}

    def test_buscar_ultima_reconstroi_sem_recalcular(self, db):
        cenario = _cenario_simples()
        salvo = comparar(db, cenario, seed=7, ano_historico=2096)
        db.flush()

        lido = buscar_ultima(db, ano_historico=2096)

        assert lido is not None
        assert lido["seed"] == 7
        assert lido["resultados"]["ATUAL"]["criancas"] == salvo["resultados"]["ATUAL"]["criancas"]
        assert lido["ganho"] == salvo["ganho"]
        assert lido["leitura"] == salvo["leitura"]

    def test_buscar_ultima_sem_simulacao_devolve_none(self, db):
        assert buscar_ultima(db, ano_historico=1900) is None

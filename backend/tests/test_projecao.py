"""Testes da projeção territorial (Eixo 1) e das métricas de erro.

A projeção só serve à SME se cada número puder ser aberto e defendido. Estes
testes verificam a fórmula componente a componente e, sobretudo, que as
métricas de erro dizem a verdade — inclusive quando ela é desconfortável.
"""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.models.analitico import HistoricoInscricao
from app.models.enums import DEFASAGEM_GRUPAMENTO, Grupamento
from app.models.rede import NascidosVivos
from app.services import projecao


@pytest.fixture
def base_territorial(db: Session):
    """Um bairro com histórico limpo: 100 nascidos e 20 inscritos por ano.

    Taxa de captação exata de 20%, demanda estável — assim o resultado da
    projeção é conferível na mão.
    """
    for ano in range(2018, 2027):
        db.add(
            NascidosVivos(
                bairro_norm="BAIRRO TESTE",
                bairro="Bairro Teste",
                ano=ano,
                quantidade=100,
            )
        )

    linha = 0
    for ano in (2021, 2022, 2023, 2024, 2025):
        for i in range(20):
            linha += 1
            db.add(
                HistoricoInscricao(
                    ano=ano,
                    prm_id=900,
                    plm_id=1,
                    ipl_id=linha,
                    opcao=1,
                    unidade="9999999",
                    unidade_norm="9999999",
                    grupamento=str(Grupamento.BERCARIO),
                    horario="Integral",
                    aluno_anon=f"teste_{ano}_{i}",
                    sexo_crianca="F",
                    bairro="BAIRRO TESTE",
                    bairro_norm="BAIRRO TESTE",
                    situacao="Confirmado",
                )
            )
    db.flush()


class TestFormulaDeCoorte:
    def test_defasagem_por_grupamento(self):
        """Quem nasce hoje procura Berçário em 1 ano e Maternal II em 3."""
        assert DEFASAGEM_GRUPAMENTO[Grupamento.BERCARIO] == 1
        assert DEFASAGEM_GRUPAMENTO[Grupamento.MATERNAL_I] == 2
        assert DEFASAGEM_GRUPAMENTO[Grupamento.MATERNAL_II] == 3

    def test_projecao_usa_a_coorte_certa(self, db: Session, base_territorial):
        celulas = projecao.projetar(db, 2026, persistir=False)
        bercario = next(
            c
            for c in celulas
            if c.bairro_norm == "BAIRRO TESTE"
            and c.grupamento == str(Grupamento.BERCARIO)
        )
        # Berçário de 2026 vem de quem nasceu em 2025.
        assert bercario.ano_nascimento == 2025
        assert bercario.nascidos_vivos == 100

    def test_taxa_de_captacao_calculada_corretamente(
        self, db: Session, base_territorial
    ):
        celulas = projecao.projetar(db, 2026, persistir=False)
        bercario = next(
            c
            for c in celulas
            if c.bairro_norm == "BAIRRO TESTE"
            and c.grupamento == str(Grupamento.BERCARIO)
        )
        # 20 inscritos / 100 nascidos = 0,20
        assert bercario.taxa_captacao == pytest.approx(0.20, abs=0.001)
        assert bercario.fonte_taxa == "BAIRRO"

    def test_demanda_prevista_e_o_produto_dos_componentes(
        self, db: Session, base_territorial
    ):
        celulas = projecao.projetar(db, 2026, persistir=False)
        for celula in celulas:
            esperado = (
                celula.nascidos_vivos
                * celula.taxa_captacao
                * celula.fator_tendencia
            )
            assert celula.demanda_prevista == pytest.approx(esperado)

    def test_demanda_estavel_projeta_o_mesmo_patamar(
        self, db: Session, base_territorial
    ):
        """Sem tendência nos dados, a projeção não pode inventar crescimento."""
        celulas = projecao.projetar(db, 2026, persistir=False)
        bercario = next(
            c
            for c in celulas
            if c.bairro_norm == "BAIRRO TESTE"
            and c.grupamento == str(Grupamento.BERCARIO)
        )
        assert bercario.fator_tendencia == pytest.approx(1.0, abs=0.05)
        assert bercario.demanda_prevista == pytest.approx(20.0, abs=1.5)

    def test_memoria_de_calculo_expoe_os_tres_componentes(
        self, db: Session, base_territorial
    ):
        """A SME precisa abrir qualquer número e ver de onde ele veio."""
        celulas = projecao.projetar(db, 2026, persistir=False)
        memoria = celulas[0].memoria()

        assert "nascidos_vivos" in memoria
        assert "taxa_captacao" in memoria
        assert "fator_tendencia" in memoria
        assert memoria["formula"].startswith("nascidos_vivos")
        # Cada componente diz a própria fonte.
        assert memoria["nascidos_vivos"]["fonte"]
        assert memoria["taxa_captacao"]["fonte"]


class TestFatorDeTendencia:
    def test_serie_crescente_produz_fator_acima_de_um(self):
        fator = projecao._tendencia([(2021, 10), (2022, 20), (2023, 30), (2024, 40)])
        assert fator > 1.0

    def test_serie_decrescente_produz_fator_abaixo_de_um(self):
        fator = projecao._tendencia([(2021, 40), (2022, 30), (2023, 20), (2024, 10)])
        assert fator < 1.0

    def test_serie_estavel_produz_fator_neutro(self):
        fator = projecao._tendencia([(2021, 20), (2022, 20), (2023, 20), (2024, 20)])
        assert fator == pytest.approx(1.0, abs=0.01)

    def test_fator_e_limitado(self):
        """Com 5 pontos, extrapolação agressiva é ruído, não tendência."""
        explosivo = projecao._tendencia(
            [(2021, 1), (2022, 50), (2023, 200), (2024, 900)]
        )
        assert 0.5 <= explosivo <= 1.5

    def test_serie_curta_nao_extrapola(self):
        assert projecao._tendencia([(2021, 10), (2022, 40)]) == 1.0
        assert projecao._tendencia([]) == 1.0


class TestBacktest:
    def test_nao_usa_o_ano_que_esta_prevendo(self, db: Session, base_territorial):
        """Usar 2025 para prever 2025 seria vazamento de dado."""
        resultado = projecao.backtest(db, 2025)
        assert 2025 not in resultado["anos_base"]
        assert resultado["anos_base"] == [2021, 2022, 2023, 2024]

    def test_reporta_as_tres_metricas(self, db: Session, base_territorial):
        resultado = projecao.backtest(db, 2025)
        assert "mape_geral" in resultado
        assert "wmape_geral" in resultado
        assert "vies_geral" in resultado

    def test_wmape_pondera_por_volume(self, db: Session, base_territorial):
        """Errar 3 crianças num bairro de 400 não é o mesmo que num de 4."""
        resultado = projecao.backtest(db, 2025)
        # Com o cenário limpo da fixture, o erro ponderado é pequeno.
        assert resultado["wmape_geral"] is not None
        assert resultado["wmape_geral"] < 30

    def test_sinaliza_confianca_por_cre(self, db: Session, base_territorial):
        """Território de baixa confiança é sinalizado, nunca escondido."""
        resultado = projecao.backtest(db, 2025)
        for linha in resultado["por_cre"]:
            assert linha["confianca"] in {"BAIXA", "ACEITAVEL"}

    def test_sem_ano_anterior_e_rejeitado(self, db: Session, base_territorial):
        with pytest.raises(ValueError, match="sem anos anteriores"):
            projecao.backtest(db, 2021)


class TestFallbackDaTaxa:
    def test_bairro_sem_historico_usa_taxa_mais_ampla(self, db: Session):
        """Bairro novo não pode ficar sem projeção por falta de histórico."""
        db.add(
            NascidosVivos(
                bairro_norm="BAIRRO NOVO",
                bairro="Bairro Novo",
                ano=2025,
                quantidade=80,
            )
        )
        db.flush()

        celulas = projecao.projetar(db, 2026, persistir=False)
        novos = [c for c in celulas if c.bairro_norm == "BAIRRO NOVO"]
        assert novos, "bairro sem histórico sumiu da projeção"
        assert all(c.fonte_taxa in {"CRE", "MUNICIPIO"} for c in novos)

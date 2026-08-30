"""Testes dos utilitários de base: dias úteis, texto e geometria.

O cálculo de dias úteis é o que sustenta o prazo de confirmação da SME; a
normalização de código de unidade é o que faz 40% da rede aparecer no mapa.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.core.feriados import (
    dias_uteis_entre,
    eh_dia_util,
    eh_feriado,
    feriados_do_ano,
    pascoa,
    proximo_dia_util,
    somar_dias_uteis,
)
from app.core.texto import (
    formatar_cpf,
    normalizar,
    normalizar_bairro_ibge,
    normalizar_codigo_unidade,
    so_digitos,
    validar_cpf,
)
from app.services.geo import (
    dentro_do_rio,
    distancia_opcional,
    haversine_km,
)


class TestFeriados:
    @pytest.mark.parametrize(
        ("ano", "esperado"),
        [(2024, date(2024, 3, 31)), (2025, date(2025, 4, 20)), (2026, date(2026, 4, 5))],
    )
    def test_pascoa(self, ano, esperado):
        assert pascoa(ano) == esperado

    def test_sao_sebastiao_e_feriado_municipal_do_rio(self):
        """20/01 é o padroeiro da cidade — ponto facultativo em outros municípios."""
        assert eh_feriado(date(2026, 1, 20))
        assert not eh_dia_util(date(2026, 1, 20))

    def test_sao_jorge(self):
        assert eh_feriado(date(2026, 4, 23))

    def test_carnaval_e_movel(self):
        # Páscoa 2026 = 05/04; carnaval cai 48 e 47 dias antes.
        assert eh_feriado(date(2026, 2, 16))
        assert eh_feriado(date(2026, 2, 17))

    def test_sexta_santa_e_corpus_christi(self):
        assert eh_feriado(date(2026, 4, 3))
        assert eh_feriado(date(2026, 6, 4))

    def test_sexta_mais_3_dias_uteis_cai_na_quarta(self):
        sexta = date(2026, 3, 6)
        assert sexta.weekday() == 4
        assert somar_dias_uteis(sexta, 3) == date(2026, 3, 11)

    def test_prazo_salta_feriado_municipal(self):
        """Sexta 16/01/2026 + 3 dias úteis pula o feriado de 20/01."""
        resultado = somar_dias_uteis(date(2026, 1, 16), 3)
        assert resultado == date(2026, 1, 22)
        assert eh_feriado(date(2026, 1, 20))

    def test_prazo_atravessa_o_carnaval(self):
        sexta_antes = date(2026, 2, 13)
        assert somar_dias_uteis(sexta_antes, 3) == date(2026, 2, 20)

    def test_dia_de_partida_nao_conta(self):
        segunda = date(2026, 3, 2)
        assert somar_dias_uteis(segunda, 1) == date(2026, 3, 3)
        assert somar_dias_uteis(segunda, 0) == segunda

    def test_confirmacao_oficial_2026(self):
        """Janela de confirmação da Resolução SME 542/2025: 22 a 29/01/2026."""
        assert somar_dias_uteis(date(2026, 1, 22), 3) == date(2026, 1, 27)

    def test_dias_uteis_entre(self):
        assert dias_uteis_entre(date(2026, 3, 2), date(2026, 3, 6)) == 4
        assert dias_uteis_entre(date(2026, 3, 6), date(2026, 3, 9)) == 1
        assert dias_uteis_entre(date(2026, 3, 6), date(2026, 3, 6)) == 0

    def test_proximo_dia_util(self):
        sabado = date(2026, 3, 7)
        assert proximo_dia_util(sabado) == date(2026, 3, 9)
        assert proximo_dia_util(date(2026, 3, 9)) == date(2026, 3, 9)

    def test_dias_negativos_rejeitados(self):
        with pytest.raises(ValueError):
            somar_dias_uteis(date(2026, 1, 1), -1)

    def test_todos_os_feriados_do_ano(self):
        mapa = feriados_do_ano(2026)
        assert len(mapa) == 15
        assert date(2026, 12, 25) in mapa


class TestNormalizacaoTexto:
    @pytest.mark.parametrize(
        ("entrada", "esperado"),
        [
            ("São Cristóvão ", "SAO CRISTOVAO"),
            ("JACAREPAGUÁ", "JACAREPAGUA"),
            ("  campo   grande ", "CAMPO GRANDE"),
            (None, ""),
        ],
    )
    def test_normalizar(self, entrada, esperado):
        assert normalizar(entrada) == esperado

    def test_bairro_com_e_sem_acento_colidem(self):
        """A base mistura as duas grafias do mesmo bairro."""
        assert normalizar("JACAREPAGUÁ") == normalizar("JACAREPAGUA")


class TestCodigoUnidade:
    """A base traz 522 códigos de 7 dígitos e 350 de 5.

    O catálogo geolocalizado grava o mesmo código sem zeros à esquerda; sem
    normalizar, 40% da rede não casa e some do mapa.
    """

    @pytest.mark.parametrize(
        ("entrada", "esperado"),
        [
            ("0101601", "101601"),
            ("101601", "101601"),
            ("101601.0", "101601"),
            ("04041", "4041"),
            ("4041", "4041"),
            (101501, "101501"),
            ("00000", "0"),
            (None, ""),
        ],
    )
    def test_normalizar_codigo(self, entrada, esperado):
        assert normalizar_codigo_unidade(entrada) == esperado

    def test_publica_e_parceira_nao_colidem(self):
        assert normalizar_codigo_unidade("0101601") != normalizar_codigo_unidade("04041")

    def test_zeros_a_esquerda_unificam(self):
        assert normalizar_codigo_unidade("0101601") == normalizar_codigo_unidade(
            "00101601"
        )


class TestCPF:
    @pytest.mark.parametrize("cpf", ["529.982.247-25", "52998224725", "111.444.777-35"])
    def test_cpf_valido(self, cpf):
        assert validar_cpf(cpf)

    @pytest.mark.parametrize(
        "cpf",
        [
            "529.982.247-24",  # dígito verificador errado
            "111.111.111-11",  # repetido: passa no cálculo, mas não existe
            "00000000000",
            "1234567890",  # curto
            "",
            None,
        ],
    )
    def test_cpf_invalido(self, cpf):
        assert not validar_cpf(cpf)

    def test_mascara(self):
        assert formatar_cpf("52998224725") == "529.982.247-25"
        assert formatar_cpf("123") == "123"

    def test_so_digitos(self):
        assert so_digitos("(21) 97959-4550") == "21979594550"


class TestBairroIBGE:
    def test_separa_codigo_do_nome(self):
        assert normalizar_bairro_ibge("001 SAUDE") == ("001", "SAUDE")
        assert normalizar_bairro_ibge("158 CAMPO GRANDE") == ("158", "CAMPO GRANDE")

    def test_sem_codigo(self):
        assert normalizar_bairro_ibge("BOTAFOGO") == (None, "BOTAFOGO")


class TestGeometria:
    def test_haversine_distancia_conhecida(self):
        """Cristo Redentor -> Pão de Açúcar: aproximadamente 5,3 km."""
        distancia = haversine_km(-22.9519, -43.2105, -22.9486, -43.1566)
        assert distancia == pytest.approx(5.53, abs=0.1)

    def test_haversine_mesmo_ponto(self):
        assert haversine_km(-22.9, -43.2, -22.9, -43.2) == pytest.approx(0.0)

    def test_haversine_simetrico(self):
        a = haversine_km(-22.90, -43.20, -22.87, -43.28)
        b = haversine_km(-22.87, -43.28, -22.90, -43.20)
        assert a == pytest.approx(b)

    def test_centro_a_campo_grande(self):
        """Distância real na ordem de 40 km — valida a escala do cálculo."""
        distancia = haversine_km(-22.9068, -43.1729, -22.9035, -43.5591)
        assert 38 < distancia < 42

    def test_bbox_do_rio(self):
        assert dentro_do_rio(-22.9068, -43.1729)  # Centro
        assert dentro_do_rio(-22.9035, -43.5591)  # Campo Grande
        assert not dentro_do_rio(-23.5505, -46.6333)  # São Paulo
        assert not dentro_do_rio(None, -43.2)

    def test_distancia_opcional_tolera_ausencia(self):
        assert distancia_opcional(None, -43.2, -22.9, -43.3) is None
        assert distancia_opcional(-22.9, -43.2, -22.9, -43.2) == pytest.approx(0.0)

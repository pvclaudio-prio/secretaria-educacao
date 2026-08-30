"""Testes do simulador de alocação otimizada (camada "Mapa do Rio" -> raio).

Cobre só a lógica pura em app.services.alocacao_otimizada — sem banco — porque
é o núcleo auditável do recurso: dado um raio, quanta demanda cabe na rede e
onde sobra/falta capacidade.
"""

from __future__ import annotations

from app.services.alocacao_otimizada import NoDemanda, NoOferta, alocar, gerar_insights


def _demandas() -> list[NoDemanda]:
    return [
        NoDemanda(bairro="A", nome_bairro="Bairro A", lat=-22.90, lon=-43.40, demanda=100),
        NoDemanda(bairro="B", nome_bairro="Bairro B", lat=-22.95, lon=-43.45, demanda=50),
    ]


def _ofertas() -> list[NoOferta]:
    return [
        # ~0.7 km de A
        NoOferta(codigo="U1", nome="Unidade 1", lat=-22.905, lon=-43.405, capacidade=60),
        # bem mais longe de A e de B (~9 km de A)
        NoOferta(codigo="U2", nome="Unidade 2", lat=-22.97, lon=-43.48, capacidade=200),
    ]


def test_raio_maior_nunca_reduz_demanda_atendida():
    demandas, ofertas = _demandas(), _ofertas()
    atendida_raio_pequeno = alocar(demandas, ofertas, raio_km=1.0).demanda_atendida
    atendida_raio_grande = alocar(demandas, ofertas, raio_km=10.0).demanda_atendida
    assert atendida_raio_grande >= atendida_raio_pequeno


def test_capacidade_nunca_e_excedida_por_unidade():
    resultado = alocar(_demandas(), _ofertas(), raio_km=10.0)
    for codigo, usada in resultado.capacidade_usada_por_unidade.items():
        capacidade = next(o.capacidade for o in _ofertas() if o.codigo == codigo)
        assert usada <= capacidade


def test_demanda_nunca_excede_o_total_do_bairro():
    resultado = alocar(_demandas(), _ofertas(), raio_km=10.0)
    for bairro, restante in resultado.demanda_restante_por_bairro.items():
        assert restante >= 0
        demanda = next(d.demanda for d in _demandas() if d.bairro == bairro)
        assert demanda - restante <= demanda


def test_raio_pequeno_deixa_bairro_sem_opcao():
    # B está a ~9km de U2 e a mais de 1km de U1 -> sem oferta dentro de 1km.
    resultado = alocar(_demandas(), _ofertas(), raio_km=1.0)
    bairros_com_deficit = {b.bairro for b in resultado.bairros_com_deficit}
    assert "B" in bairros_com_deficit


def test_bairro_some_do_deficit_quando_toda_demanda_e_atendida():
    # raio=15km cobre até o par mais distante (A-U2, ~11.3km).
    resultado = alocar(_demandas(), _ofertas(), raio_km=15.0)
    assert resultado.demanda_atendida == resultado.demanda_total
    assert resultado.bairros_com_deficit == []


def test_insight_de_cobertura_muda_de_severidade_nos_limiares():
    baixa = alocar(_demandas(), _ofertas(), raio_km=1.0)
    alta = alocar(_demandas(), _ofertas(), raio_km=15.0)

    severidade_baixa = gerar_insights(baixa, raio_km=1.0)[0].severidade
    severidade_alta = gerar_insights(alta, raio_km=15.0)[0].severidade

    assert severidade_baixa in {"atencao", "critico"}
    assert severidade_alta == "positivo"


def test_sem_demanda_nao_gera_insights():
    assert gerar_insights(alocar([], _ofertas(), raio_km=5.0), raio_km=5.0) == []

"""Testes do motor de alocação — o núcleo do Eixo 2.

A asserção mais importante do projeto está aqui: na aceitação diferida nenhuma
criança pode terminar com mais de uma vaga. Se este teste falhar, o problema
que a plataforma existe para resolver voltou.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime

import pytest

from app.services.alocacao import (
    Candidato,
    OpcaoCandidato,
    Pool,
    alocar,
    alocar_atual,
    alocar_diferida,
    sorteio_deterministico,
    verificar_invariantes,
)


def criar_candidato(
    chave: str,
    pontuacao: int,
    pools: list[str],
    *,
    distancias: list[float] | None = None,
    criterios: int = 0,
    criado_em: datetime | None = None,
) -> Candidato:
    opcoes = [
        OpcaoCandidato(
            ordem=i + 1,
            pool=pool,
            distancia_km=(distancias[i] if distancias else None),
        )
        for i, pool in enumerate(pools)
    ]
    return Candidato(
        chave=chave,
        pontuacao=pontuacao,
        opcoes=opcoes,
        criterios_desempate=criterios,
        criado_em=criado_em or datetime(2026, 1, 1, 10, 0),
    )


class TestInvarianteUmaVaga:
    """A vaga fantasma some por construção na aceitação diferida."""

    def test_diferida_uma_vaga_por_crianca(self):
        # Cinco crianças, cada uma pedindo as MESMAS cinco unidades.
        # Na lógica atual isso produziria até 25 seleções para 5 vagas.
        pools = {f"U{i}": Pool(chave=f"U{i}", vagas=1) for i in range(1, 6)}
        candidatos = [
            criar_candidato(f"crianca_{n}", 100 - n, [f"U{i}" for i in range(1, 6)])
            for n in range(1, 6)
        ]

        resultado = alocar_diferida(candidatos, pools)

        contagem = Counter(a.candidato for a in resultado.atribuicoes)
        assert all(n == 1 for n in contagem.values()), (
            f"criança com mais de uma vaga: {[k for k, v in contagem.items() if v > 1]}"
        )
        assert resultado.vagas_fantasma == 0
        assert resultado.criancas_multi_vaga == 0
        assert resultado.vagas_preenchidas == 5

    def test_atual_gera_vaga_fantasma(self):
        """A política atual PRECISA reproduzir o defeito.

        Sem isso a comparação do Eixo 2 seria autoelogio: estaríamos medindo a
        política nova contra uma versão idealizada da antiga.
        """
        pools = {f"U{i}": Pool(chave=f"U{i}", vagas=1) for i in range(1, 6)}
        candidatos = [
            criar_candidato(f"crianca_{n}", 100 - n, [f"U{i}" for i in range(1, 6)])
            for n in range(1, 6)
        ]

        resultado = alocar_atual(candidatos, pools)

        # A criança de maior pontuação lidera as 5 filas e ocupa as 5 vagas.
        assert resultado.ofertas_emitidas == 5
        assert resultado.vagas_preenchidas == 1
        assert resultado.vagas_fantasma == 4
        assert resultado.criancas_multi_vaga == 1

    def test_comparacao_atual_versus_diferida(self):
        """O ganho da política nova é mensurável sobre os mesmos dados."""
        pools = {f"U{i}": Pool(chave=f"U{i}", vagas=2) for i in range(1, 4)}
        candidatos = [
            criar_candidato(f"c{n}", 100 - n, ["U1", "U2", "U3"]) for n in range(1, 9)
        ]

        atual = alocar("ATUAL", candidatos, pools)
        diferida = alocar("DIFERIDA", candidatos, pools)

        assert diferida.vagas_fantasma == 0
        assert atual.vagas_fantasma > 0
        assert diferida.vagas_preenchidas > atual.vagas_preenchidas


class TestCapacidadeEEstabilidade:
    def test_respeita_capacidade(self):
        pools = {"U1": Pool(chave="U1", vagas=3)}
        candidatos = [criar_candidato(f"c{n}", 50, ["U1"]) for n in range(10)]

        resultado = alocar_diferida(candidatos, pools)

        assert len(resultado.atribuicoes) == 3
        assert verificar_invariantes(resultado, pools) == []
        assert len(resultado.espera["U1"]) == 7

    def test_maior_pontuacao_nunca_perde_para_menor(self):
        pools = {"U1": Pool(chave="U1", vagas=1)}
        forte = criar_candidato("forte", 90, ["U1"])
        fraco = criar_candidato("fraco", 10, ["U1"])

        resultado = alocar_diferida([fraco, forte], pools)

        assert [a.candidato for a in resultado.atribuicoes] == ["forte"]

    def test_resultado_estavel(self):
        """Não existe par criança-unidade que se prefira ao resultado.

        Estabilidade é a propriedade que torna a fila defensável: se A ficou de
        fora da unidade U, então todo mundo que entrou em U tinha prioridade
        maior que A.
        """
        pools = {"U1": Pool(chave="U1", vagas=2), "U2": Pool(chave="U2", vagas=2)}
        candidatos = [
            criar_candidato("a", 100, ["U1", "U2"]),
            criar_candidato("b", 80, ["U1", "U2"]),
            criar_candidato("c", 60, ["U1", "U2"]),
            criar_candidato("d", 40, ["U2", "U1"]),
        ]

        resultado = alocar_diferida(candidatos, pools)
        alocado_em = {a.candidato: a.pool for a in resultado.atribuicoes}
        pontuacao = {c.chave: c.pontuacao for c in candidatos}

        for candidato in candidatos:
            atual = alocado_em.get(candidato.chave)
            for opcao in candidato.opcoes:
                if atual == opcao.pool:
                    break  # já está na sua preferida disponível
                ocupantes = [
                    c for c, p in alocado_em.items() if p == opcao.pool
                ]
                if len(ocupantes) < pools[opcao.pool].vagas:
                    pytest.fail(
                        f"{candidato.chave} preferia {opcao.pool}, que tem vaga livre"
                    )
                pior = min(ocupantes, key=lambda c: pontuacao[c])
                assert pontuacao[pior] >= candidato.pontuacao, (
                    f"instável: {candidato.chave} ({candidato.pontuacao}) preferia "
                    f"{opcao.pool}, ocupada por {pior} ({pontuacao[pior]})"
                )


class TestDesempate:
    def test_criterio_desempate_vence_com_pontuacao_igual(self):
        pools = {"U1": Pool(chave="U1", vagas=1)}
        com_irmao = criar_candidato("com_irmao", 50, ["U1"], criterios=1)
        sem_irmao = criar_candidato("sem_irmao", 50, ["U1"], criterios=0)

        resultado = alocar_diferida([sem_irmao, com_irmao], pools)

        assert resultado.atribuicoes[0].candidato == "com_irmao"

    def test_distancia_desempata_apos_criterios(self):
        pools = {"U1": Pool(chave="U1", vagas=1)}
        perto = criar_candidato("perto", 50, ["U1"], distancias=[0.8])
        longe = criar_candidato("longe", 50, ["U1"], distancias=[9.4])

        resultado = alocar_diferida([longe, perto], pools)

        assert resultado.atribuicoes[0].candidato == "perto"

    def test_inscricao_mais_antiga_desempata_apos_distancia(self):
        pools = {"U1": Pool(chave="U1", vagas=1)}
        antiga = criar_candidato(
            "antiga", 50, ["U1"], distancias=[2.0], criado_em=datetime(2026, 1, 2, 8)
        )
        recente = criar_candidato(
            "recente", 50, ["U1"], distancias=[2.0], criado_em=datetime(2026, 1, 9, 8)
        )

        resultado = alocar_diferida([recente, antiga], pools)

        assert resultado.atribuicoes[0].candidato == "antiga"

    def test_sorteio_deterministico_resolve_empate_total(self):
        pools = {"U1": Pool(chave="U1", vagas=1)}
        mesmo_instante = datetime(2026, 1, 5, 12)
        a = criar_candidato("a", 50, ["U1"], distancias=[1.0], criado_em=mesmo_instante)
        b = criar_candidato("b", 50, ["U1"], distancias=[1.0], criado_em=mesmo_instante)

        primeiro = alocar_diferida([a, b], pools).atribuicoes[0].candidato
        # A ordem de entrada não pode influenciar o resultado.
        a.proxima = b.proxima = 0
        segundo = alocar_diferida([b, a], pools).atribuicoes[0].candidato

        assert primeiro == segundo


class TestDeterminismo:
    def test_mesma_seed_mesmo_resultado(self):
        pools = {"U1": Pool(chave="U1", vagas=2), "U2": Pool(chave="U2", vagas=2)}

        def executar():
            candidatos = [
                criar_candidato(f"c{n}", 50, ["U1", "U2"]) for n in range(8)
            ]
            resultado = alocar_diferida(candidatos, pools, seed=99)
            return sorted((a.candidato, a.pool) for a in resultado.atribuicoes)

        assert executar() == executar()

    def test_seed_diferente_muda_apenas_empates(self):
        pools = {"U1": Pool(chave="U1", vagas=1)}
        candidatos_a = [criar_candidato(f"c{n}", 50, ["U1"]) for n in range(6)]
        candidatos_b = [criar_candidato(f"c{n}", 50, ["U1"]) for n in range(6)]

        r1 = alocar_diferida(candidatos_a, pools, seed=1)
        r2 = alocar_diferida(candidatos_b, pools, seed=2)

        # Ambos alocam exatamente uma criança; qual delas pode mudar.
        assert len(r1.atribuicoes) == len(r2.atribuicoes) == 1

    def test_sorteio_nao_depende_do_hash_do_processo(self):
        """SHA-256 em vez de hash() embutido: reexecutável entre processos."""
        assert sorteio_deterministico("INSC-0001", 42) == sorteio_deterministico(
            "INSC-0001", 42
        )
        assert sorteio_deterministico("INSC-0001", 42) != sorteio_deterministico(
            "INSC-0001", 43
        )


class TestPreferenciaEEspera:
    def test_criança_fica_na_melhor_opcao_alcancavel(self):
        pools = {"U1": Pool(chave="U1", vagas=1), "U2": Pool(chave="U2", vagas=1)}
        forte = criar_candidato("forte", 90, ["U1", "U2"])
        fraco = criar_candidato("fraco", 10, ["U1", "U2"])

        resultado = alocar_diferida([forte, fraco], pools)
        onde = {a.candidato: a.pool for a in resultado.atribuicoes}

        assert onde["forte"] == "U1"  # conseguiu a 1ª opção
        assert onde["fraco"] == "U2"  # foi rejeitado em U1 e caiu para a 2ª

    def test_sem_vagas_todos_ficam_em_espera(self):
        pools = {"U1": Pool(chave="U1", vagas=0)}
        candidatos = [criar_candidato(f"c{n}", 50, ["U1"]) for n in range(4)]

        resultado = alocar_diferida(candidatos, pools)

        assert resultado.atribuicoes == []
        assert len(resultado.espera["U1"]) == 4

    def test_ordem_media_atendida(self):
        pools = {"U1": Pool(chave="U1", vagas=1), "U2": Pool(chave="U2", vagas=1)}
        resultado = alocar_diferida(
            [
                criar_candidato("forte", 90, ["U1", "U2"]),
                criar_candidato("fraco", 10, ["U1", "U2"]),
            ],
            pools,
        )
        # Um atendido na 1ª opção, outro na 2ª.
        assert resultado.ordem_media_atendida() == pytest.approx(1.5)

    def test_distancia_mediana(self):
        pools = {"U1": Pool(chave="U1", vagas=3)}
        candidatos = [
            criar_candidato("a", 50, ["U1"], distancias=[1.0]),
            criar_candidato("b", 40, ["U1"], distancias=[3.0]),
            criar_candidato("c", 30, ["U1"], distancias=[5.0]),
        ]
        resultado = alocar_diferida(candidatos, pools)
        assert resultado.distancia_mediana() == pytest.approx(3.0)


class TestInvariantesDetectamProblema:
    def test_detecta_excesso_de_capacidade(self):
        from app.services.alocacao import Atribuicao, ResultadoAlocacao

        pools = {"U1": Pool(chave="U1", vagas=1)}
        forjado = ResultadoAlocacao(politica="DIFERIDA")
        forjado.atribuicoes = [
            Atribuicao("a", "U1", 1, 1, None),
            Atribuicao("b", "U1", 1, 2, None),
        ]
        problemas = verificar_invariantes(forjado, pools)
        assert any("2 alocados para 1 vagas" in p for p in problemas)

    def test_detecta_crianca_com_duas_vagas(self):
        from app.services.alocacao import Atribuicao, ResultadoAlocacao

        pools = {"U1": Pool(chave="U1", vagas=1), "U2": Pool(chave="U2", vagas=1)}
        forjado = ResultadoAlocacao(politica="DIFERIDA")
        forjado.atribuicoes = [
            Atribuicao("a", "U1", 1, 1, None),
            Atribuicao("a", "U2", 2, 1, None),
        ]
        problemas = verificar_invariantes(forjado, pools)
        assert any("mais de uma vaga" in p for p in problemas)

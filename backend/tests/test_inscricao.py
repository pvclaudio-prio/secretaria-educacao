"""Testes da inscrição: validações, grupamento por idade e as 5 opções.

O foco está no que o Eixo 2 aponta como ponto crítico — a escolha das unidades
sem critério de distância — e nas validações que o formulário oficial exige.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.orm import Session

from app.models.enums import Grupamento, SituacaoOpcao, Turno
from app.services import eventos, inscricao as servico, pontuacao
from app.services.geo import Geocodificador
from app.services.inscricao import RegraNegocio

CPF_VALIDO = "52998224725"
CPF_VALIDO_2 = "11144477735"


def criar_responsavel(db: Session, bairro: str = "CENTRO", cpf: str = CPF_VALIDO):
    return servico.criar_ou_atualizar_responsavel(
        db,
        Geocodificador(db),
        cpf=cpf,
        nome="Responsável de Teste",
        email="teste@exemplo.test",
        ddd_celular="21",
        celular="988887777",
        bairro=bairro,
    )


class TestValidacaoResponsavel:
    def test_cpf_invalido_bloqueia(self, db: Session, bairros):
        with pytest.raises(RegraNegocio, match="CPF inválido"):
            criar_responsavel(db, cpf="11111111111")

    def test_sem_nenhum_contato_e_rejeitado(self, db: Session, bairros):
        """O formulário oficial marca contato como obrigatório com (**)."""
        with pytest.raises(RegraNegocio, match="ao menos um contato"):
            servico.criar_ou_atualizar_responsavel(
                db,
                Geocodificador(db),
                cpf=CPF_VALIDO,
                nome="Sem Contato",
                bairro="CENTRO",
            )

    def test_apenas_email_e_suficiente(self, db: Session, bairros):
        registro = servico.criar_ou_atualizar_responsavel(
            db,
            Geocodificador(db),
            cpf=CPF_VALIDO,
            nome="Só E-mail",
            email="so@exemplo.test",
            bairro="CENTRO",
        )
        assert registro.tem_contato

    def test_bairro_resolve_coordenada_offline(self, db: Session, bairros):
        registro = criar_responsavel(db, bairro="BOTAFOGO")
        assert registro.lat == pytest.approx(-22.9519, abs=0.001)
        assert registro.origem_geo == "BAIRRO_INFORMADO"

    def test_bairro_desconhecido_nao_quebra(self, db: Session, bairros):
        registro = criar_responsavel(db, bairro="BAIRRO INEXISTENTE")
        assert registro.lat is None  # sem coordenada, mas o cadastro existe


class TestGrupamentoPorIdade:
    """A idade é medida em 31/03 do ano do processo, como no calendário da SME."""

    @pytest.mark.parametrize(
        ("nascimento", "esperado"),
        [
            (date(2025, 6, 15), Grupamento.BERCARIO),
            (date(2024, 6, 15), Grupamento.MATERNAL_I),
            (date(2023, 6, 15), Grupamento.MATERNAL_II),
        ],
    )
    def test_faixas(self, nascimento, esperado):
        assert servico.grupamento_por_idade(nascimento, 2026) == str(esperado)

    def test_aniversario_exatamente_na_data_de_corte(self):
        """Quem faz aniversário em 31/03 já tem a idade completa naquele dia."""
        assert servico.grupamento_por_idade(date(2025, 3, 31), 2026) == str(
            Grupamento.MATERNAL_I
        )
        # Um dia depois do corte, ainda não completou: cai no grupamento anterior.
        assert servico.grupamento_por_idade(date(2025, 4, 1), 2026) == str(
            Grupamento.BERCARIO
        )

    def test_crianca_velha_demais_e_rejeitada(self):
        with pytest.raises(RegraNegocio, match="fora da faixa"):
            servico.grupamento_por_idade(date(2020, 1, 1), 2026)

    def test_crianca_nascida_depois_do_corte(self):
        with pytest.raises(RegraNegocio, match="fora da faixa"):
            servico.grupamento_por_idade(date(2026, 12, 1), 2026)

    def test_sugestao_explica_o_motivo(self):
        resultado = servico.sugerir_grupamentos(date(2019, 1, 1), 2026)
        assert resultado["elegivel"] is False
        assert "fora da faixa" in resultado["motivo"]


class TestBuscaDeUnidades:
    """A correção do ponto crítico do Eixo 2."""

    def test_ordena_por_distancia_crescente(
        self, db: Session, bairros, unidades, processo
    ):
        # Responsável no Centro: a unidade do Centro é a mais próxima e Campo
        # Grande (a ~40 km) é a mais distante.
        lat, lon, _b, _o = Geocodificador(db).localizar(bairro="CENTRO")
        resultado = servico.buscar_unidades(
            db,
            grupamento=str(Grupamento.BERCARIO),
            turno=str(Turno.INTEGRAL),
            ano=processo.ano,
            lat=lat,
            lon=lon,
        )
        distancias = [u.distancia_km for u in resultado]
        assert distancias == sorted(distancias)
        assert resultado[0].nome == "Creche Teste Centro"
        assert resultado[-1].nome == "Creche Teste Campo Grande"

    def test_alerta_de_distancia_acima_do_limite(
        self, db: Session, bairros, unidades, processo
    ):
        lat, lon, _b, _o = Geocodificador(db).localizar(bairro="CENTRO")
        resultado = servico.buscar_unidades(
            db,
            grupamento=str(Grupamento.BERCARIO),
            turno=str(Turno.INTEGRAL),
            ano=processo.ano,
            lat=lat,
            lon=lon,
        )
        campo_grande = next(u for u in resultado if "Campo Grande" in u.nome)
        assert campo_grande.distancia_km > 35
        assert campo_grande.alerta_distancia is True

        centro = next(u for u in resultado if "Centro" in u.nome)
        assert centro.alerta_distancia is False

    def test_so_devolve_unidades_com_vaga(
        self, db: Session, bairros, unidades, processo
    ):
        from app.models.rede import Oferta
        from sqlalchemy import select

        oferta = db.execute(
            select(Oferta).where(Oferta.unidade_id == unidades[0].id)
        ).scalar_one()
        oferta.vagas_ocupadas = oferta.vagas_total  # lotou
        db.flush()

        resultado = servico.buscar_unidades(
            db,
            grupamento=str(Grupamento.BERCARIO),
            turno=str(Turno.INTEGRAL),
            ano=processo.ano,
            apenas_com_vaga=True,
        )
        assert unidades[0].id not in {u.unidade_id for u in resultado}

    def test_grupamento_errado_nao_aparece(
        self, db: Session, bairros, unidades, processo
    ):
        resultado = servico.buscar_unidades(
            db,
            grupamento=str(Grupamento.MATERNAL_II),
            turno=str(Turno.INTEGRAL),
            ano=processo.ano,
        )
        assert resultado == []  # só há oferta de Berçário nas fixtures

    def test_sem_coordenada_ordena_por_folga(
        self, db: Session, bairros, unidades, processo
    ):
        resultado = servico.buscar_unidades(
            db,
            grupamento=str(Grupamento.BERCARIO),
            turno=str(Turno.INTEGRAL),
            ano=processo.ano,
        )
        assert all(u.distancia_km is None for u in resultado)
        assert len(resultado) == 3


class TestCriacaoDeInscricao:
    def _inscrever(
        self, db, processo, unidades, bairros, nascimento, respostas=None, quantas=3
    ):
        responsavel = criar_responsavel(db)
        dependente = servico.criar_dependente(
            db,
            responsavel,
            nome="Criança de Teste",
            dt_nascimento=nascimento,
            sexo="F",
            filiacao1="Responsável de Teste",
        )
        return servico.criar_inscricao(
            db,
            processo,
            dependente,
            turno=str(Turno.INTEGRAL),
            unidades=[u.id for u in unidades[:quantas]],
            respostas=respostas or {},
        )

    def test_cria_com_opcoes_e_protocolo(
        self, db, processo, unidades, bairros, nascimento_bercario
    ):
        registro = self._inscrever(
            db, processo, unidades, bairros, nascimento_bercario
        )
        assert registro.protocolo.startswith(f"SME-{processo.ano}-")
        assert len(registro.opcoes) == 3
        assert [o.ordem for o in registro.opcoes] == [1, 2, 3]
        assert registro.grupamento == str(Grupamento.BERCARIO)

    def test_distancia_gravada_em_cada_opcao(
        self, db, processo, unidades, bairros, nascimento_bercario
    ):
        registro = self._inscrever(
            db, processo, unidades, bairros, nascimento_bercario
        )
        distancias = {o.unidade_id: o.distancia_km for o in registro.opcoes}
        assert all(d is not None for d in distancias.values())
        # A unidade do Centro fica a menos de 1 km do responsável no Centro.
        assert distancias[unidades[0].id] < 1

    def test_mais_de_cinco_opcoes_rejeitado(self, db, processo, unidades, bairros):
        with pytest.raises(RegraNegocio, match="no máximo 5"):
            servico.validar_opcoes([1, 2, 3, 4, 5, 6])

    def test_opcao_duplicada_rejeitada(self, db, processo, unidades, bairros):
        with pytest.raises(RegraNegocio, match="duas vezes"):
            servico.validar_opcoes([1, 2, 2])

    def test_sem_opcao_rejeitado(self):
        with pytest.raises(RegraNegocio, match="ao menos uma"):
            servico.validar_opcoes([])

    def test_inscricao_duplicada_no_mesmo_processo(
        self, db, processo, unidades, bairros, nascimento_bercario
    ):
        responsavel = criar_responsavel(db)
        dependente = servico.criar_dependente(
            db,
            responsavel,
            nome="Criança Única",
            dt_nascimento=nascimento_bercario,
            sexo="M",
        )
        servico.criar_inscricao(
            db,
            processo,
            dependente,
            turno=str(Turno.INTEGRAL),
            unidades=[unidades[0].id],
            respostas={},
        )
        with pytest.raises(RegraNegocio, match="já tem inscrição"):
            servico.criar_inscricao(
                db,
                processo,
                dependente,
                turno=str(Turno.INTEGRAL),
                unidades=[unidades[1].id],
                respostas={},
            )

    def test_cada_opcao_nasce_com_evento_registrado(
        self, db, processo, unidades, bairros, nascimento_bercario
    ):
        """O relógio do Gap 1 precisa existir desde o primeiro instante."""
        registro = self._inscrever(
            db, processo, unidades, bairros, nascimento_bercario
        )
        for opcao in registro.opcoes:
            historico = eventos.historico(db, opcao.id)
            assert len(historico) == 1
            assert historico[0].situacao_de is None
            assert historico[0].situacao_para == str(SituacaoOpcao.ATIVO)
            assert historico[0].ator == "FAMILIA"


class TestPontuacao:
    """A régua é a do processo, nunca uma tabela fixa (Gap 4)."""

    def test_soma_apenas_respostas_sim(
        self, db, processo, unidades, bairros, nascimento_bercario
    ):
        regua = pontuacao.regua_do_processo(db, processo.id)
        cadunico = next(p for p in regua if "CadÚnico" in p.texto)
        monoparental = next(p for p in regua if "monoparental" in p.texto)

        responsavel = criar_responsavel(db)
        dependente = servico.criar_dependente(
            db,
            responsavel,
            nome="Criança Pontuada",
            dt_nascimento=nascimento_bercario,
            sexo="F",
        )
        registro = servico.criar_inscricao(
            db,
            processo,
            dependente,
            turno=str(Turno.INTEGRAL),
            unidades=[unidades[0].id],
            respostas={cadunico.id: True, monoparental.id: True},
        )
        # 51 (CadÚnico) + 4 (monoparental) = 55
        assert registro.pontuacao_total == 55

    def test_criterio_de_desempate_nao_soma(
        self, db, processo, unidades, bairros, nascimento_bercario
    ):
        regua = pontuacao.regua_do_processo(db, processo.id)
        irmao = next(p for p in regua if p.is_criterio_desempate)

        responsavel = criar_responsavel(db)
        dependente = servico.criar_dependente(
            db,
            responsavel,
            nome="Criança Desempate",
            dt_nascimento=nascimento_bercario,
            sexo="M",
        )
        registro = servico.criar_inscricao(
            db,
            processo,
            dependente,
            turno=str(Turno.INTEGRAL),
            unidades=[unidades[0].id],
            respostas={irmao.id: True},
        )
        assert registro.pontuacao_total == 0

    def test_memoria_de_calculo_soma_o_total(
        self, db, processo, unidades, bairros, nascimento_bercario
    ):
        regua = pontuacao.regua_do_processo(db, processo.id)
        cadunico = next(p for p in regua if "CadÚnico" in p.texto)

        responsavel = criar_responsavel(db)
        dependente = servico.criar_dependente(
            db,
            responsavel,
            nome="Criança Memória",
            dt_nascimento=nascimento_bercario,
            sexo="F",
        )
        registro = servico.criar_inscricao(
            db,
            processo,
            dependente,
            turno=str(Turno.INTEGRAL),
            unidades=[unidades[0].id],
            respostas={cadunico.id: True},
        )
        memoria = pontuacao.montar_memoria(db, registro)

        assert memoria.total_declarado == registro.pontuacao_total == 51
        # Todas as perguntas aparecem, inclusive as não respondidas: a família
        # precisa ver o que deixou de pontuar.
        assert len(memoria.linhas) == len(regua)
        assert sum(l.pontos_declarados for l in memoria.linhas) == 51

    def test_pergunta_de_outro_processo_e_rejeitada(
        self, db, processo, unidades, bairros, nascimento_bercario
    ):
        responsavel = criar_responsavel(db)
        dependente = servico.criar_dependente(
            db,
            responsavel,
            nome="Criança Inválida",
            dt_nascimento=nascimento_bercario,
            sexo="F",
        )
        with pytest.raises(RegraNegocio, match="não pertence ao processo"):
            servico.criar_inscricao(
                db,
                processo,
                dependente,
                turno=str(Turno.INTEGRAL),
                unidades=[unidades[0].id],
                respostas={999999: True},
            )

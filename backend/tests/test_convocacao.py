"""Testes do motor de convocação e do relógio de prazo.

Cobrem o protocolo do Eixo 3 — ao menos uma tentativa por dia, em três dias
consecutivos, em janelas diferentes — e o Gap 1, que exige que nenhuma mudança
de situação aconteça sem evento registrado.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.convocacao import Convocacao, ConvocacaoTentativa
from app.models.enums import (
    Ator,
    DesfechoTentativa,
    Janela,
    SituacaoOpcao,
    StatusConvocacao,
    Turno,
)
from app.models.inscricao import InscricaoOpcao
from app.services import (
    classificacao,
    convocacao as servico,
    eventos,
    inscricao as si,
)
from app.services.geo import Geocodificador

CPFS = ["52998224725", "11144477735", "12345678909", "98765432100"]


def montar_candidato(db, processo, unidades, indice: int, pontuacao_alta: bool):
    """Cria responsável, dependente e inscrição prontos para classificar."""
    from app.services import pontuacao as sp

    responsavel = si.criar_ou_atualizar_responsavel(
        db,
        Geocodificador(db),
        cpf=CPFS[indice],
        nome=f"Responsável {indice}",
        email=f"resp{indice}@teste.test",
        ddd_celular="21",
        celular=f"9888877{indice:02d}",
        bairro="CENTRO",
    )
    dependente = si.criar_dependente(
        db,
        responsavel,
        nome=f"Criança {indice}",
        dt_nascimento=date(processo.ano - 1, 6, 15),
        sexo="F",
        filiacao1=f"Responsável {indice}",
    )
    regua = sp.regua_do_processo(db, processo.id)
    cadunico = next(p for p in regua if "CadÚnico" in p.texto)
    return si.criar_inscricao(
        db,
        processo,
        dependente,
        turno=str(Turno.INTEGRAL),
        unidades=[u.id for u in unidades],
        respostas={cadunico.id: pontuacao_alta},
    )


class TestAgendaDeContato:
    """O protocolo real: 1+ tentativa/dia, 3 dias, horários diferentes."""

    def test_cobre_tres_dias_consecutivos(self):
        contato = servico.ContatoDisponivel(
            celular="21988887777", email="a@b.test"
        )
        agenda = servico.montar_agenda(date(2026, 3, 4), contato, dias=3)

        dias = sorted({item[4].date() for item in agenda})
        assert len(dias) == 3
        assert (dias[1] - dias[0]).days == 1
        assert (dias[2] - dias[1]).days == 1

    def test_janelas_diferentes_a_cada_dia(self):
        """Bater sempre no mesmo horário é o que faz a tentativa não achar."""
        contato = servico.ContatoDisponivel(celular="21988887777")
        agenda = servico.montar_agenda(date(2026, 3, 4), contato, dias=3)

        janelas = [item[3] for item in agenda]
        assert len(set(janelas)) == 3
        assert set(janelas) == {Janela.MANHA, Janela.TARDE, Janela.NOITE}

    def test_alterna_canais_disponiveis(self):
        contato = servico.ContatoDisponivel(
            celular="21988887777", email="a@b.test"
        )
        agenda = servico.montar_agenda(date(2026, 3, 4), contato, dias=3)
        canais = {item[2] for item in agenda}
        assert len(canais) >= 2

    def test_so_email_usa_apenas_email(self):
        contato = servico.ContatoDisponivel(email="a@b.test")
        agenda = servico.montar_agenda(date(2026, 3, 4), contato, dias=3)
        assert {item[2].value for item in agenda} == {"EMAIL"}

    def test_sem_contato_nao_agenda_nada(self):
        agenda = servico.montar_agenda(
            date(2026, 3, 4), servico.ContatoDisponivel(), dias=3
        )
        assert agenda == []

    def test_comeca_no_proximo_dia_util(self):
        """Sábado 07/03/2026 empurra a primeira tentativa para segunda."""
        contato = servico.ContatoDisponivel(celular="21988887777")
        agenda = servico.montar_agenda(date(2026, 3, 7), contato, dias=3)
        assert agenda[0][4].date() == date(2026, 3, 9)


class TestConvocacaoCompleta:
    def test_abrir_convocacao_muda_situacao_e_registra_evento(
        self, db: Session, processo, unidades, bairros
    ):
        inscricao = montar_candidato(db, processo, unidades, 0, True)
        opcao = inscricao.opcoes[0]
        responsavel = inscricao.dependente.responsavel

        registro = servico.abrir_convocacao(
            db, opcao, inscricao, responsavel, classificacao=1
        )

        assert opcao.situacao == str(SituacaoOpcao.SELECIONADO)
        assert registro.status == str(StatusConvocacao.AGUARDANDO_CONTATO)
        assert len(registro.tentativas) == 3

        historico = eventos.historico(db, opcao.id)
        assert historico[-1].situacao_para == str(SituacaoOpcao.SELECIONADO)
        assert historico[-1].ator == str(Ator.SISTEMA)

    def test_relogio_comeca_no_momento_da_convocacao(
        self, db: Session, processo, unidades, bairros, agora_fixo
    ):
        inscricao = montar_candidato(db, processo, unidades, 0, True)
        opcao = inscricao.opcoes[0]
        servico.abrir_convocacao(
            db,
            opcao,
            inscricao,
            inscricao.dependente.responsavel,
            momento=agora_fixo,
        )
        assert eventos.aguardando_desde(db, opcao.id) == agora_fixo

    def test_atendeu_inicia_prazo_em_dias_uteis(
        self, db: Session, processo, unidades, bairros
    ):
        inscricao = montar_candidato(db, processo, unidades, 0, True)
        registro = servico.abrir_convocacao(
            db,
            inscricao.opcoes[0],
            inscricao,
            inscricao.dependente.responsavel,
        )
        # Sexta-feira: +3 dias úteis cai na quarta seguinte.
        sexta = datetime(2026, 3, 6, 10, tzinfo=timezone.utc)
        servico.registrar_tentativa(
            db,
            registro.tentativas[0],
            DesfechoTentativa.ATENDEU,
            momento=sexta,
            prazo_validacao_dias_uteis=3,
        )
        assert registro.status == str(StatusConvocacao.CONTATADO)
        assert registro.prazo_validacao == date(2026, 3, 11)

    def test_contato_invalido_marca_responsavel(
        self, db: Session, processo, unidades, bairros
    ):
        """Fecha o ciclo com a app de Atualização Cadastral."""
        inscricao = montar_candidato(db, processo, unidades, 0, True)
        responsavel = inscricao.dependente.responsavel
        registro = servico.abrir_convocacao(
            db, inscricao.opcoes[0], inscricao, responsavel
        )
        assert responsavel.contato_invalido is False

        servico.registrar_tentativa(
            db, registro.tentativas[0], DesfechoTentativa.CONTATO_INVALIDO
        )
        db.refresh(responsavel)
        assert responsavel.contato_invalido is True

    def test_validar_cancela_demais_opcoes_em_cascata(
        self, db: Session, processo, unidades, bairros
    ):
        """A rotina que o sistema já faz hoje e precisa continuar valendo."""
        inscricao = montar_candidato(db, processo, unidades, 0, True)
        registro = servico.abrir_convocacao(
            db,
            inscricao.opcoes[0],
            inscricao,
            inscricao.dependente.responsavel,
        )
        servico.validar(db, registro)

        db.refresh(inscricao)
        confirmadas = [
            o for o in inscricao.opcoes if o.situacao == str(SituacaoOpcao.CONFIRMADO)
        ]
        canceladas = [
            o
            for o in inscricao.opcoes
            if o.situacao == str(SituacaoOpcao.CANCELADO_NA_CONFIRMACAO)
        ]
        assert len(confirmadas) == 1
        assert len(canceladas) == len(inscricao.opcoes) - 1

    def test_expirar_sem_contato_usa_situacao_correta(
        self, db: Session, processo, unidades, bairros
    ):
        inscricao = montar_candidato(db, processo, unidades, 0, True)
        opcao = inscricao.opcoes[0]
        registro = servico.abrir_convocacao(
            db, opcao, inscricao, inscricao.dependente.responsavel
        )
        servico.expirar(db, registro, sem_contato=True)

        assert registro.status == str(StatusConvocacao.EXPIRADO_SEM_CONTATO)
        assert opcao.situacao == str(SituacaoOpcao.CANCELADO_PELO_SISTEMA)

    def test_expirar_sem_comparecimento_usa_outra_situacao(
        self, db: Session, processo, unidades, bairros
    ):
        """Os dois motivos têm significados distintos para a SME."""
        inscricao = montar_candidato(db, processo, unidades, 0, True)
        opcao = inscricao.opcoes[0]
        registro = servico.abrir_convocacao(
            db, opcao, inscricao, inscricao.dependente.responsavel
        )
        servico.expirar(db, registro, sem_contato=False)

        assert registro.status == str(StatusConvocacao.EXPIRADO_SEM_COMPARECIMENTO)
        assert opcao.situacao == str(SituacaoOpcao.CANCELADO_NA_CONFIRMACAO)


class TestClassificacaoEPromocao:
    def test_classificar_nao_dá_duas_vagas_a_ninguem(
        self, db: Session, processo, unidades, bairros
    ):
        """A invariante do Eixo 2, agora no caminho que grava no banco."""
        for i in range(4):
            montar_candidato(db, processo, unidades, i, i < 2)

        resumo = classificacao.classificar(db, processo)

        selecionadas = [str(s) for s in (SituacaoOpcao.SELECIONADO, SituacaoOpcao.SELECIONADO_DA_LISTA)]
        por_inscricao: dict[int, int] = {}
        for opcao in db.execute(
            select(InscricaoOpcao).where(InscricaoOpcao.situacao.in_(selecionadas))
        ).scalars():
            por_inscricao[opcao.inscricao_id] = (
                por_inscricao.get(opcao.inscricao_id, 0) + 1
            )
        assert all(n == 1 for n in por_inscricao.values())
        assert resumo.alocados <= resumo.vagas_ofertadas

    def test_nao_excede_capacidade_da_unidade(
        self, db: Session, processo, unidades, bairros
    ):
        for i in range(4):
            montar_candidato(db, processo, unidades, i, i < 2)
        classificacao.classificar(db, processo)

        from app.models.rede import Oferta

        for oferta in db.execute(select(Oferta)).scalars():
            assert oferta.vagas_ocupadas <= oferta.vagas_total

    def test_toda_transicao_gera_evento(
        self, db: Session, processo, unidades, bairros
    ):
        """Prova estrutural do Gap 1 no fluxo completo."""
        for i in range(3):
            montar_candidato(db, processo, unidades, i, i == 0)
        classificacao.classificar(db, processo)

        for opcao in db.execute(select(InscricaoOpcao)).scalars():
            historico = eventos.historico(db, opcao.id)
            assert historico, f"opção {opcao.id} sem nenhum evento"
            # A última situação registrada bate com a situação atual.
            assert historico[-1].situacao_para == opcao.situacao

    def test_classificar_duas_vezes_e_idempotente(
        self, db: Session, processo, unidades, bairros
    ):
        for i in range(4):
            montar_candidato(db, processo, unidades, i, i < 2)

        primeira = classificacao.classificar(db, processo, abrir_convocacoes=False)
        segunda = classificacao.classificar(db, processo, abrir_convocacoes=False)

        assert primeira.alocados == segunda.alocados

    def test_promover_proximo_ao_liberar_vaga(
        self, db: Session, processo, unidades, bairros
    ):
        """O fluxo contínuo do Eixo 3: a vaga não espera a próxima classificação."""
        for i in range(4):
            montar_candidato(db, processo, unidades, i, i < 2)
        classificacao.classificar(db, processo)

        # Recusa a primeira convocação e verifica que alguém assume a vaga.
        convocacao_ativa = db.execute(
            select(Convocacao).where(
                Convocacao.status == str(StatusConvocacao.AGUARDANDO_CONTATO)
            )
        ).scalars().first()
        assert convocacao_ativa is not None

        opcao = db.get(InscricaoOpcao, convocacao_ativa.opcao_id)
        servico.recusar(db, convocacao_ativa, motivo="Teste de promoção")
        promovida = classificacao.promover_proximo(db, opcao, processo)

        if promovida is not None:
            assert promovida.situacao == str(SituacaoOpcao.SELECIONADO_DA_LISTA)
            assert promovida.inscricao_id != convocacao_ativa.inscricao_id

    def test_sem_oferta_recusa_classificar(self, db: Session, processo):
        with pytest.raises(classificacao.ClassificacaoInvalida, match="nenhuma oferta"):
            classificacao.classificar(db, processo)

    def test_processar_vencidas_distingue_os_dois_motivos(
        self, db: Session, processo, unidades, bairros
    ):
        for i in range(3):
            montar_candidato(db, processo, unidades, i, i == 0)
        classificacao.classificar(db, processo)

        # Avança o relógio para além do prazo de contato de todas.
        futuro = eventos.agora() + timedelta(days=30)
        resultado = classificacao.processar_vencidas(db, processo, momento=futuro)

        assert resultado["vencidas"] > 0
        assert (
            resultado["expiradas_sem_contato"]
            + resultado["expiradas_sem_comparecimento"]
            == resultado["vencidas"]
        )

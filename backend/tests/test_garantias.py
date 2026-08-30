"""Garantias estruturais da plataforma.

Estes testes não verificam uma funcionalidade: verificam que uma promessa
continua verdadeira no código inteiro. São os que devem falhar quando alguém,
meses depois, acrescentar um caminho que viola a regra sem perceber.

Três promessas:

1. **Gap 1** — nenhum serviço altera a situação de uma opção sem passar pelo
   registrador de eventos. Sem isso o relógio do painel mente.
2. **Nada é enviado** — o MVP gera pré-visualizações; nenhum caminho pode abrir
   conexão SMTP ou HTTP para um gateway.
3. **Nenhum dado pessoal vai para a IA** — o payload dos insights é agregado.
"""

from __future__ import annotations

import ast
import smtplib
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

SERVICOS = Path(__file__).resolve().parents[1] / "app" / "services"
API = Path(__file__).resolve().parents[1] / "app" / "api"

#: Único módulo autorizado a atribuir `.situacao` — é o registrador de eventos.
MODULO_AUTORIZADO = "eventos.py"


def _atribuicoes_de_situacao(caminho: Path) -> list[int]:
    """Linhas que atribuem diretamente a `.situacao` de uma opção.

    Procura por `<algo>.situacao = ...`. Atribuições em `Inscricao.situacao` são
    ignoradas: o relógio é da opção, não da inscrição.
    """
    arvore = ast.parse(caminho.read_text(encoding="utf-8"))
    linhas: list[int] = []
    for no in ast.walk(arvore):
        if not isinstance(no, ast.Assign):
            continue
        for alvo in no.targets:
            if not (isinstance(alvo, ast.Attribute) and alvo.attr == "situacao"):
                continue
            base = alvo.value
            nome = base.id if isinstance(base, ast.Name) else ""
            # `inscricao.situacao` e `registro.situacao` são de outra entidade.
            if nome in {"inscricao", "registro", "convocacao"}:
                continue
            linhas.append(no.lineno)
    return linhas


class TestGap1SituacaoSempreComEvento:
    """Nenhuma mudança de situação de opção pode escapar do log."""

    def test_nenhum_servico_altera_situacao_diretamente(self):
        violacoes: list[str] = []
        for arquivo in sorted(SERVICOS.glob("*.py")):
            if arquivo.name == MODULO_AUTORIZADO:
                continue
            for linha in _atribuicoes_de_situacao(arquivo):
                violacoes.append(f"{arquivo.name}:{linha}")

        assert not violacoes, (
            "situação de opção alterada fora de services/eventos.py — o relógio "
            f"do painel da CRE deixaria de refletir a realidade: {violacoes}"
        )

    def test_nenhum_router_altera_situacao_diretamente(self):
        violacoes: list[str] = []
        for arquivo in sorted(API.rglob("*.py")):
            for linha in _atribuicoes_de_situacao(arquivo):
                violacoes.append(f"{arquivo.name}:{linha}")
        assert not violacoes, f"situação alterada direto no router: {violacoes}"

    def test_registrador_grava_transicao_completa(self, db: Session, processo, unidades, bairros):
        """O evento guarda de onde veio, para onde foi, quando e por quem."""
        from app.models.enums import Ator, SituacaoOpcao
        from app.services import eventos

        from tests.test_convocacao import montar_candidato

        inscricao = montar_candidato(db, processo, unidades, 0, True)
        opcao = inscricao.opcoes[0]

        evento = eventos.mudar_situacao(
            db,
            opcao,
            SituacaoOpcao.LISTA_DE_ESPERA,
            ator=Ator.CRE,
            motivo="Ajuste manual de teste",
        )
        assert evento is not None
        assert evento.situacao_de == str(SituacaoOpcao.ATIVO)
        assert evento.situacao_para == str(SituacaoOpcao.LISTA_DE_ESPERA)
        assert evento.ator == str(Ator.CRE)
        assert evento.motivo == "Ajuste manual de teste"

    def test_transicao_nula_nao_polui_o_log(
        self, db: Session, processo, unidades, bairros
    ):
        """Reatribuir a mesma situação não pode reiniciar o relógio."""
        from app.models.enums import SituacaoOpcao
        from app.services import eventos

        from tests.test_convocacao import montar_candidato

        inscricao = montar_candidato(db, processo, unidades, 0, True)
        opcao = inscricao.opcoes[0]
        antes = len(eventos.historico(db, opcao.id))

        assert eventos.mudar_situacao(db, opcao, SituacaoOpcao.ATIVO) is None
        assert len(eventos.historico(db, opcao.id)) == antes

    def test_relogio_conta_da_ultima_entrada(
        self, db: Session, processo, unidades, bairros
    ):
        """Entrou, saiu e voltou: o relógio conta a partir do retorno."""
        from datetime import timedelta

        from app.models.enums import SituacaoOpcao
        from app.services import eventos

        from tests.test_convocacao import montar_candidato

        inscricao = montar_candidato(db, processo, unidades, 0, True)
        opcao = inscricao.opcoes[0]
        base = eventos.agora()

        eventos.mudar_situacao(
            db, opcao, SituacaoOpcao.SELECIONADO, ocorrido_em=base
        )
        eventos.mudar_situacao(
            db,
            opcao,
            SituacaoOpcao.LISTA_DE_ESPERA,
            ocorrido_em=base + timedelta(hours=2),
        )
        retorno = base + timedelta(hours=5)
        eventos.mudar_situacao(
            db, opcao, SituacaoOpcao.SELECIONADO, ocorrido_em=retorno
        )

        assert eventos.aguardando_desde(db, opcao.id) == retorno


class TestMigrationsRefletemOsModelos:
    """A migration precisa produzir exatamente o schema que o código espera.

    Enquanto o schema de teste vinha de `create_all()`, um modelo alterado sem
    a migration correspondente passava na suíte e só quebrava no deploy. Estes
    testes fecham essa brecha.
    """

    def test_nenhuma_alteracao_de_modelo_ficou_sem_migration(self, engine):
        """Compara os modelos com o banco já migrado.

        Se alguém acrescentar uma coluna e esquecer de gerar a migration, o
        autogenerate detecta a diferença e este teste falha com a lista do que
        ficou de fora.
        """
        from alembic.autogenerate import compare_metadata
        from alembic.migration import MigrationContext

        from app.core.db import Base
        import app.models  # noqa: F401 — registra as tabelas no metadata

        with engine.connect() as conexao:
            contexto = MigrationContext.configure(conexao)
            diferencas = compare_metadata(contexto, Base.metadata)

        # Índices e constraints nomeados pelo Postgres geram ruído conhecido;
        # o que não pode escapar é tabela ou coluna faltando.
        relevantes = [
            d
            for d in diferencas
            if isinstance(d, tuple)
            and d[0] in {"add_table", "remove_table", "add_column", "remove_column"}
        ]
        assert not relevantes, (
            "modelos e migrations divergem — gere a migration com "
            f"`alembic revision --autogenerate`: {relevantes}"
        )

    def test_todas_as_tabelas_dos_modelos_existem_no_banco(self, engine):
        from sqlalchemy import inspect

        from app.core.db import Base
        import app.models  # noqa: F401

        existentes = set(inspect(engine).get_table_names())
        esperadas = set(Base.metadata.tables)
        faltando = esperadas - existentes
        assert not faltando, f"tabelas ausentes no banco migrado: {sorted(faltando)}"

    def test_migration_registrou_a_versao(self, engine):
        """Sem `alembic_version` o banco não sabe em que revisão está."""
        from sqlalchemy import inspect, text

        assert "alembic_version" in inspect(engine).get_table_names()
        with engine.connect() as conexao:
            versao = conexao.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one_or_none()
        assert versao, "alembic_version vazia — o schema não veio das migrations"


class TestNenhumEnvioReal:
    """O MVP gera pré-visualização; nada sai da plataforma."""

    def test_gerar_preview_nao_abre_smtp_nem_http(
        self, db: Session, processo, unidades, bairros, monkeypatch
    ):
        chamadas: list[str] = []

        def falhar_smtp(*args, **kwargs):
            chamadas.append("smtplib.SMTP")
            raise AssertionError("tentou abrir conexão SMTP")

        def falhar_http(*args, **kwargs):
            chamadas.append("http")
            raise AssertionError("tentou fazer requisição HTTP")

        monkeypatch.setattr(smtplib, "SMTP", falhar_smtp)
        monkeypatch.setattr(smtplib, "SMTP_SSL", falhar_smtp)

        import http.client

        monkeypatch.setattr(http.client.HTTPConnection, "request", falhar_http)
        monkeypatch.setattr(http.client.HTTPSConnection, "request", falhar_http)

        from app.services import convocacao as sc
        from app.services import notificacao as sn

        from tests.test_convocacao import montar_candidato

        inscricao = montar_candidato(db, processo, unidades, 0, True)
        registro = sc.abrir_convocacao(
            db,
            inscricao.opcoes[0],
            inscricao,
            inscricao.dependente.responsavel,
        )
        mensagens = sn.montar_convocacao(
            inscricao.dependente.responsavel,
            inscricao,
            registro,
            unidades[0].nome,
        )
        persistidas = sn.persistir(
            db,
            mensagens,
            tipo=sn.TIPO_CONVOCACAO,
            responsavel_id=inscricao.dependente.responsavel.id,
            inscricao_id=inscricao.id,
            convocacao_id=registro.id,
        )

        assert chamadas == [], f"houve tentativa de envio real: {chamadas}"
        assert len(persistidas) == 4
        assert all(n.status == "GERADA" for n in persistidas)

    def test_sms_cabe_em_160_caracteres(
        self, db: Session, processo, unidades, bairros
    ):
        from app.services import convocacao as sc
        from app.services import notificacao as sn

        from tests.test_convocacao import montar_candidato

        inscricao = montar_candidato(db, processo, unidades, 0, True)
        registro = sc.abrir_convocacao(
            db,
            inscricao.opcoes[0],
            inscricao,
            inscricao.dependente.responsavel,
        )
        mensagens = sn.montar_convocacao(
            inscricao.dependente.responsavel,
            inscricao,
            registro,
            "Creche Municipal com Nome Bastante Longo Para Testar o Limite",
        )
        sms = next(m for m in mensagens if m.canal.value == "SMS")
        assert len(sms.corpo) <= sn.LIMITE_SMS

    def test_html_do_email_e_sanitizado(self, db: Session, processo, unidades, bairros):
        """Texto de modelo não é HTML confiável."""
        from app.core.html_seguro import sanitizar_html

        sujo = '<p>Olá</p><script>roubar()</script><img src=x onerror=alert(1)>'
        limpo = sanitizar_html(sujo)

        assert "<p>" in limpo
        assert "<script>" not in limpo
        assert "<img" not in limpo
        assert "onerror" not in limpo or "&lt;img" in limpo


class TestPrivacidadeNaIA:
    """Nenhum dado pessoal pode entrar no prompt dos insights."""

    def test_payload_com_campo_pessoal_e_bloqueado(self, db: Session):
        from app.services.ia_client import ClienteFake
        from app.services.ia_insight import gerar_insight

        payload = {
            "serie": [{"ano": 2025, "total": 100}],
            "amostra": [{"aluno_anon": "aluno_0001", "pontuacao": 51}],
        }
        with pytest.raises(ValueError, match="campo pessoal"):
            gerar_insight(
                db, "teste", payload, cliente=ClienteFake(respostas=[{"a": 1}])
            )

    def test_cpf_aninhado_tambem_e_detectado(self):
        from app.services.ia_insight import verificar_payload

        violacoes = verificar_payload(
            {"unidades": [{"nome": "X", "responsavel": {"cpf": "123"}}]}
        )
        assert violacoes == ["unidades[0].responsavel.cpf"]

    def test_payload_agregado_passa(self):
        from app.services.ia_insight import verificar_payload

        assert verificar_payload(
            {
                "serie": [{"ano": 2025, "criancas": 62899}],
                "unidades": [{"nome": "Creche X", "pressao": 12.4}],
            }
        ) == []

    def test_ia_indisponivel_nao_quebra_o_dashboard(self, db: Session):
        from app.services.ia_insight import gerar_insight

        resultado = gerar_insight(db, "teste", {"serie": []}, cliente=None)
        assert resultado["disponivel"] is False
        assert "motivo" in resultado

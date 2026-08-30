"""Fixtures dos testes de integração.

Cada teste roda numa transação revertida ao final, sobre um banco real de
Postgres. SQLite não serviria: o schema usa JSONB e as consultas do painel
dependem de comportamento específico do Postgres — testar contra outro banco
validaria um sistema que não é o que vai para produção.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.models.enums import Grupamento, Turno
from app.models.processo import Pergunta, Processo, ProcessoPergunta
from app.models.rede import CRE, BairroCentroide, Oferta, Unidade

#: Banco padrão dos testes: o efêmero do compose, nunca o de trabalho.
#: As fixtures criam bairros e unidades com chaves que colidiriam com os dados
#: reais já semeados, e o teste falharia por motivo errado.
URL_PADRAO = (
    "postgresql+psycopg://sme:sme-teste@localhost:5461/secretaria_educacao_teste"
)
URL_TESTE = os.getenv("DATABASE_URL_TEST", URL_PADRAO).replace(
    "postgresql://", "postgresql+psycopg://"
)


@pytest.fixture(scope="session")
def engine():
    """Motor apontando para o banco de teste, com o schema já migrado.

    O schema vem das **migrations do Alembic**, não de `create_all()`. A
    diferença importa: com `create_all` os testes passariam mesmo que um modelo
    tivesse sido alterado sem a migration correspondente, e a divergência só
    apareceria no deploy. Rodando o mesmo caminho que produção usa, um modelo
    sem migration quebra aqui — que é onde deve quebrar.
    """
    motor = create_engine(URL_TESTE, pool_pre_ping=True)
    try:
        with motor.connect() as conexao:
            conexao.execute(text("SELECT 1"))
    except Exception as erro:  # noqa: BLE001
        pytest.skip(f"Postgres indisponível para testes de integração: {erro}")

    aplicar_migrations(motor)
    return motor


def aplicar_migrations(motor) -> None:
    """Leva o banco de teste até a revisão mais recente."""
    from alembic import command
    from alembic.config import Config

    raiz = Path(__file__).resolve().parents[1]
    config = Config(str(raiz / "alembic.ini"))
    config.set_main_option("script_location", str(raiz / "alembic"))
    config.set_main_option("sqlalchemy.url", URL_TESTE)
    # O env.py lê a URL de settings; a variável garante que ele use a de teste
    # mesmo quando o ambiente aponta para o banco de trabalho.
    os.environ["DATABASE_URL_DB"] = URL_TESTE
    command.upgrade(config, "head")


@pytest.fixture
def db(engine):
    """Sessão isolada: tudo que o teste grava é revertido no final."""
    conexao = engine.connect()
    transacao = conexao.begin()
    Sessao = sessionmaker(bind=conexao, autoflush=False, expire_on_commit=False)
    sessao: Session = Sessao()

    # Um savepoint deixa o código sob teste chamar commit() livremente sem
    # escapar do isolamento: o rollback externo desfaz tudo mesmo assim.
    sessao.begin_nested()

    from sqlalchemy import event

    @event.listens_for(sessao, "after_transaction_end")
    def reabrir(sessao_, transacao_):  # noqa: ANN001
        if transacao_.nested and not transacao_._parent.nested:
            sessao_.begin_nested()

    try:
        yield sessao
    finally:
        sessao.close()
        transacao.rollback()
        conexao.close()


@pytest.fixture
def agora_fixo() -> datetime:
    """Instante de referência: uma quarta-feira comum, longe de feriado."""
    return datetime(2026, 3, 4, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def cre(db: Session) -> CRE:
    # Número dentro do range real (1 a 11): o endpoint valida essa faixa, e
    # uma CRE fictícia fora dela testaria um cenário que não existe na rede.
    registro = CRE(numero=7, nome="7ª CRE — Barra / Jacarepaguá (teste)")
    db.add(registro)
    db.flush()
    return registro


@pytest.fixture
def processo(db: Session) -> Processo:
    """Processo com uma régua enxuta e conhecida.

    Os pesos imitam a estrutura de 2025 — um critério dominante, alguns médios
    e dois de desempate valendo zero.
    """
    registro = Processo(
        prm_id=9001,
        ano=2026,
        nome="Processo de teste",
        vigente=True,
        prazo_validacao_dias_uteis=3,
        dias_tentativa_contato=3,
        seed_desempate=7,
    )
    db.add(registro)
    db.flush()

    regua = [
        ("Inscrito no CadÚnico?", 51, False),
        ("Público-alvo da educação especial?", 25, False),
        ("Vítima de violência doméstica?", 4, False),
        ("Família monoparental?", 4, False),
        ("Possui irmão matriculado na rede?", 0, True),
        ("Responsável com menos de 18 anos?", 0, True),
    ]
    for ordem, (texto, peso, desempate) in enumerate(regua, start=1):
        pergunta = Pergunta(perg_id=9000 + ordem, texto=texto)
        db.add(pergunta)
        db.flush()
        db.add(
            ProcessoPergunta(
                processo_id=registro.id,
                pergunta_id=pergunta.id,
                ich_perg_id=9100 + ordem,
                ordem=ordem,
                pontuacao=peso,
                is_criterio_desempate=desempate,
                texto=texto,
            )
        )
    db.flush()
    return registro


@pytest.fixture
def bairros(db: Session) -> list[BairroCentroide]:
    """Centroides reais do Rio, para a distância ter significado."""
    dados = [
        ("CENTRO", "Centro", -22.9068, -43.1729),
        ("BOTAFOGO", "Botafogo", -22.9519, -43.1845),
        ("CAMPO GRANDE", "Campo Grande", -22.9035, -43.5591),
        ("TIJUCA", "Tijuca", -22.9249, -43.2277),
    ]
    registros = []
    for chave, nome, lat, lon in dados:
        registro = BairroCentroide(
            bairro_norm=chave,
            bairro=nome,
            lat=lat,
            lon=lon,
            fonte="TESTE",
            n_referencias=10,
        )
        db.add(registro)
        registros.append(registro)
    db.flush()
    return registros


@pytest.fixture
def unidades(db: Session, cre: CRE, processo: Processo) -> list[Unidade]:
    """Três unidades no Rio, com oferta pequena para gerar disputa."""
    dados = [
        ("9900001", "Creche Teste Centro", "CENTRO", -22.9068, -43.1729),
        ("9900002", "Creche Teste Botafogo", "BOTAFOGO", -22.9519, -43.1845),
        ("9900003", "Creche Teste Campo Grande", "CAMPO GRANDE", -22.9035, -43.5591),
    ]
    registros = []
    for codigo, nome, bairro, lat, lon in dados:
        unidade = Unidade(
            codigo=codigo,
            codigo_norm=codigo.lstrip("0"),
            nome=nome,
            tipo_gestao="DIRETA",
            cre_id=cre.id,
            bairro=bairro,
            lat=lat,
            lon=lon,
            origem_geo="TESTE",
            ativo=True,
        )
        db.add(unidade)
        db.flush()
        db.add(
            Oferta(
                unidade_id=unidade.id,
                ano=processo.ano,
                grupamento=str(Grupamento.BERCARIO),
                turno=str(Turno.INTEGRAL),
                vagas_total=2,
                vagas_ocupadas=0,
            )
        )
        registros.append(unidade)
    db.flush()
    return registros


@pytest.fixture
def nascimento_bercario(processo: Processo) -> date:
    """Nascimento que cai em Berçário na data de corte do processo."""
    # Berçário = 0 ano completo em 31/03 do ano do processo.
    return date(processo.ano - 1, 6, 15)


@pytest.fixture
def cliente_ia_fake():
    """Cliente de IA determinístico, sem tocar a rede."""
    from app.services.ia_client import ClienteFake

    return ClienteFake(
        respostas=[
            {
                "tipo_documento": "Comprovante de inscrição no CadÚnico",
                "criterio_atendido": True,
                "campos_extraidos": {"nis": "12345678901"},
                "veredito": "APROVADO",
                "confianca": 0.94,
                "justificativa": "Documento legível e compatível com o critério.",
            }
        ]
    )

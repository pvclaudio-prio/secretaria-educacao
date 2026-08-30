"""Ambiente do Alembic.

A URL do banco vem sempre de `app.core.config`, nunca do alembic.ini — assim a
migration usa exatamente a mesma conexão que a aplicação, seja no Docker, no CI
ou na máquina do desenvolvedor.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import settings
from app.core.db import Base

# Importar o pacote registra todas as tabelas no metadata.
import app.models  # noqa: F401

config = context.config


def url_do_banco() -> str:
    """URL a usar, respeitando quem chamou.

    Quem invoca as migrations pode apontar para outro banco — é o caso da suíte
    de testes e do CI, que rodam contra um Postgres efêmero. Sobrescrever
    incondicionalmente com a URL de `settings` tornaria isso impossível: a
    migration iria sempre para o banco de trabalho, que é o oposto do
    pretendido.
    """
    informada = config.get_main_option("sqlalchemy.url", None)
    if informada:
        return informada.replace("postgresql://", "postgresql+psycopg://", 1)
    return settings.sqlalchemy_url


config.set_main_option("sqlalchemy.url", url_do_banco())

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Gera o SQL sem conectar ao banco."""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Aplica as migrations numa conexão real."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

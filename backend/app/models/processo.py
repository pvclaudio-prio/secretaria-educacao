"""Processo seletivo e a régua de pontuação — versionada por ano (Gap 4)."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


class Processo(Base):
    """Um processo seletivo de Inscrição Creche (ex.: 195 / 2025)."""

    __tablename__ = "processo"

    id: Mapped[int] = mapped_column(primary_key=True)
    prm_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    ano: Mapped[int] = mapped_column(Integer, index=True)
    nome: Mapped[str] = mapped_column(String(120))
    vigente: Mapped[bool] = mapped_column(Boolean, default=False, index=True)

    dt_inscricao_ini: Mapped[date | None] = mapped_column(Date)
    dt_inscricao_fim: Mapped[date | None] = mapped_column(Date)
    dt_classificacao: Mapped[date | None] = mapped_column(Date)
    dt_resultado: Mapped[date | None] = mapped_column(Date)
    dt_confirmacao_ini: Mapped[date | None] = mapped_column(Date)
    dt_confirmacao_fim: Mapped[date | None] = mapped_column(Date)

    prazo_validacao_dias_uteis: Mapped[int] = mapped_column(Integer, default=3)
    dias_tentativa_contato: Mapped[int] = mapped_column(Integer, default=3)
    seed_desempate: Mapped[int] = mapped_column(Integer, default=42)

    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    perguntas: Mapped[list["ProcessoPergunta"]] = relationship(
        back_populates="processo", cascade="all, delete-orphan"
    )


class Pergunta(Base):
    """Catálogo estável de perguntas — `perg_id` é o mesmo entre anos."""

    __tablename__ = "pergunta"

    id: Mapped[int] = mapped_column(primary_key=True)
    perg_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    texto: Mapped[str] = mapped_column(Text)


class ProcessoPergunta(Base):
    """Instância de uma pergunta num processo, com o peso **daquele** ano.

    O peso nunca é normalizado entre anos: a mesma pergunta sobre deficiência
    valia 100 pontos de 2021 a 2023 e passou a 25 em 2024. Comparar posições
    entre anos exige olhar esta tabela, não uma régua única.
    """

    __tablename__ = "processo_pergunta"
    __table_args__ = (
        UniqueConstraint("processo_id", "pergunta_id", name="uq_proc_pergunta"),
        CheckConstraint("pontuacao >= 0", name="ck_pontuacao_nao_negativa"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    processo_id: Mapped[int] = mapped_column(
        ForeignKey("processo.id", ondelete="CASCADE"), index=True
    )
    pergunta_id: Mapped[int] = mapped_column(ForeignKey("pergunta.id"), index=True)
    ich_perg_id: Mapped[int] = mapped_column(Integer, index=True)
    ordem: Mapped[int] = mapped_column(Integer, default=0)
    pontuacao: Mapped[int] = mapped_column(Integer, default=0)
    is_criterio_desempate: Mapped[bool] = mapped_column(Boolean, default=False)
    texto: Mapped[str] = mapped_column(Text)

    processo: Mapped["Processo"] = relationship(back_populates="perguntas")
    pergunta: Mapped["Pergunta"] = relationship()

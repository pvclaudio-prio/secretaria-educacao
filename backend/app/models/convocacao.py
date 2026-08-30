"""Convocação, tentativas de contato, notificações e interações.

O protocolo real da SME, que este módulo automatiza (Eixo 3): quando uma vaga
se abre, a escola faz no mínimo 1 tentativa de contato por dia, durante 3 dias
consecutivos, em horários diferentes, por telefone, e-mail, WhatsApp ou SMS.
Estabelecido o contato, a família tem 3 dias úteis para comparecer. Não
localizar a família retira a criança da lista e passa a vaga adiante.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


class Convocacao(Base):
    """Chamada de uma criança para ocupar uma vaga específica."""

    __tablename__ = "convocacao"
    __table_args__ = (Index("ix_convocacao_status_prazo", "status", "prazo_validacao"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    opcao_id: Mapped[int] = mapped_column(
        ForeignKey("inscricao_opcao.id", ondelete="CASCADE"), index=True
    )
    inscricao_id: Mapped[int] = mapped_column(ForeignKey("inscricao.id"), index=True)
    unidade_id: Mapped[int] = mapped_column(ForeignKey("unidade.id"), index=True)
    classificacao: Mapped[int | None] = mapped_column(Integer)

    status: Mapped[str] = mapped_column(
        String(32), default="AGUARDANDO_CONTATO", index=True
    )
    dt_convocacao: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    dt_contato: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    prazo_contato: Mapped[date | None] = mapped_column(Date)
    prazo_validacao: Mapped[date | None] = mapped_column(Date, index=True)
    dt_validacao: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    motivo_encerramento: Mapped[str | None] = mapped_column(Text)

    tentativas: Mapped[list["ConvocacaoTentativa"]] = relationship(
        back_populates="convocacao",
        cascade="all, delete-orphan",
        order_by="ConvocacaoTentativa.agendada_para",
    )


class ConvocacaoTentativa(Base):
    """Uma tentativa de contato agendada pelo motor de convocação.

    O agendamento cobre `dias_tentativa_contato` dias consecutivos com pelo
    menos uma tentativa por dia, sempre em janelas distintas.
    """

    __tablename__ = "convocacao_tentativa"

    id: Mapped[int] = mapped_column(primary_key=True)
    convocacao_id: Mapped[int] = mapped_column(
        ForeignKey("convocacao.id", ondelete="CASCADE"), index=True
    )
    dia: Mapped[int] = mapped_column(Integer)
    sequencia: Mapped[int] = mapped_column(Integer)
    canal: Mapped[str] = mapped_column(String(16))
    janela: Mapped[str] = mapped_column(String(10))
    agendada_para: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    executada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    desfecho: Mapped[str] = mapped_column(String(20), default="AGENDADA", index=True)
    observacao: Mapped[str | None] = mapped_column(Text)
    notificacao_id: Mapped[int | None] = mapped_column(ForeignKey("notificacao.id"))

    convocacao: Mapped["Convocacao"] = relationship(back_populates="tentativas")
    notificacao: Mapped["Notificacao | None"] = relationship()


class Notificacao(Base):
    """Mensagem gerada para pré-visualização. Nada é enviado de verdade.

    O MVP não integra gateway de e-mail, SMS ou WhatsApp: o conteúdo é
    renderizado na tela para conferência da equipe e fica persistido aqui como
    trilha de auditoria do que teria sido enviado.
    """

    __tablename__ = "notificacao"

    id: Mapped[int] = mapped_column(primary_key=True)
    canal: Mapped[str] = mapped_column(String(16), index=True)
    tipo: Mapped[str] = mapped_column(String(40), index=True)
    responsavel_id: Mapped[int | None] = mapped_column(
        ForeignKey("responsavel.id", ondelete="CASCADE"), index=True
    )
    inscricao_id: Mapped[int | None] = mapped_column(
        ForeignKey("inscricao.id", ondelete="CASCADE"), index=True
    )
    convocacao_id: Mapped[int | None] = mapped_column(ForeignKey("convocacao.id"))

    destino: Mapped[str | None] = mapped_column(String(200))
    assunto: Mapped[str | None] = mapped_column(String(240))
    corpo: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="GERADA", index=True)
    gerado_por_ia: Mapped[bool] = mapped_column(Boolean, default=False)
    metadados: Mapped[dict | None] = mapped_column(JSONB)

    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    visualizado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Interacao(Base):
    """Trilha de contato do responsável com a plataforma.

    Alimenta a classificação de risco de desatualização cadastral.
    """

    __tablename__ = "interacao"

    id: Mapped[int] = mapped_column(primary_key=True)
    responsavel_id: Mapped[int] = mapped_column(
        ForeignKey("responsavel.id", ondelete="CASCADE"), index=True
    )
    tipo: Mapped[str] = mapped_column(String(40), index=True)
    detalhe: Mapped[str | None] = mapped_column(Text)
    ocorrido_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

"""Responsáveis, dependentes, inscrições e o log de eventos (Gap 1)."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


class Responsavel(Base):
    """Responsável pela criança. Contato desatualizado é a raiz do Eixo 3."""

    __tablename__ = "responsavel"

    id: Mapped[int] = mapped_column(primary_key=True)
    cpf: Mapped[str] = mapped_column(String(11), unique=True, index=True)
    nome: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(200))
    ddd_telefone: Mapped[str | None] = mapped_column(String(3))
    telefone: Mapped[str | None] = mapped_column(String(15))
    ddd_celular: Mapped[str | None] = mapped_column(String(3))
    celular: Mapped[str | None] = mapped_column(String(15))

    cep: Mapped[str | None] = mapped_column(String(9))
    logradouro: Mapped[str | None] = mapped_column(String(240))
    numero: Mapped[str | None] = mapped_column(String(30))
    complemento: Mapped[str | None] = mapped_column(String(120))
    bairro: Mapped[str | None] = mapped_column(String(120), index=True)
    bairro_norm: Mapped[str | None] = mapped_column(String(120), index=True)
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    origem_geo: Mapped[str | None] = mapped_column(String(30))

    contato_invalido: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    token_atualizacao: Mapped[str | None] = mapped_column(String(64), unique=True)
    dt_ultima_interacao: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    dt_ultima_atualizacao_cadastral: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    dependentes: Mapped[list["Dependente"]] = relationship(
        back_populates="responsavel", cascade="all, delete-orphan"
    )

    @property
    def tem_contato(self) -> bool:
        """A SME exige e-mail OU telefone/celular preenchido."""
        return bool(self.email or self.telefone or self.celular)


class Dependente(Base):
    """Criança candidata à vaga."""

    __tablename__ = "dependente"

    id: Mapped[int] = mapped_column(primary_key=True)
    responsavel_id: Mapped[int] = mapped_column(
        ForeignKey("responsavel.id", ondelete="CASCADE"), index=True
    )
    nome: Mapped[str] = mapped_column(String(200), index=True)
    dt_nascimento: Mapped[date] = mapped_column(Date, index=True)
    sexo: Mapped[str] = mapped_column(String(1))

    # Cascata de identidade (Gap 3): CPF > DNV > NIS > nome + nascimento.
    cpf: Mapped[str | None] = mapped_column(String(11), unique=True, index=True)
    dnv: Mapped[str | None] = mapped_column(String(20), unique=True, index=True)
    nis: Mapped[str | None] = mapped_column(String(20), index=True)
    chave_identidade: Mapped[str | None] = mapped_column(String(80), index=True)
    nivel_chave: Mapped[str | None] = mapped_column(String(20))

    filiacao1: Mapped[str | None] = mapped_column(String(200))
    filiacao1_consta_certidao: Mapped[bool] = mapped_column(Boolean, default=True)
    filiacao2: Mapped[str | None] = mapped_column(String(200))
    filiacao2_consta_certidao: Mapped[bool] = mapped_column(Boolean, default=True)

    origem_candidato: Mapped[str | None] = mapped_column(String(120))
    possui_deficiencia: Mapped[bool] = mapped_column(Boolean, default=False)
    tipo_deficiencia: Mapped[str | None] = mapped_column(String(80))

    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    responsavel: Mapped["Responsavel"] = relationship(back_populates="dependentes")
    inscricoes: Mapped[list["Inscricao"]] = relationship(
        back_populates="dependente", cascade="all, delete-orphan"
    )


class Inscricao(Base):
    """Uma inscrição num processo. Agrega até 5 opções de unidade."""

    __tablename__ = "inscricao"
    __table_args__ = (
        UniqueConstraint("processo_id", "dependente_id", name="uq_inscricao_proc_dep"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    protocolo: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    processo_id: Mapped[int] = mapped_column(ForeignKey("processo.id"), index=True)
    dependente_id: Mapped[int] = mapped_column(
        ForeignKey("dependente.id", ondelete="CASCADE"), index=True
    )
    grupamento: Mapped[str] = mapped_column(String(20), index=True)
    turno: Mapped[str] = mapped_column(String(12), index=True)
    pontuacao_total: Mapped[int] = mapped_column(Integer, default=0, index=True)
    situacao: Mapped[str] = mapped_column(String(40), default="Ativo", index=True)
    dt_criacao: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    dependente: Mapped["Dependente"] = relationship(back_populates="inscricoes")
    opcoes: Mapped[list["InscricaoOpcao"]] = relationship(
        back_populates="inscricao",
        cascade="all, delete-orphan",
        order_by="InscricaoOpcao.ordem",
    )
    respostas: Mapped[list["InscricaoResposta"]] = relationship(
        back_populates="inscricao", cascade="all, delete-orphan"
    )


class InscricaoOpcao(Base):
    """Uma das até 5 unidades escolhidas, na ordem de preferência da família."""

    __tablename__ = "inscricao_opcao"
    __table_args__ = (
        UniqueConstraint("inscricao_id", "ordem", name="uq_opcao_ordem"),
        UniqueConstraint("inscricao_id", "unidade_id", name="uq_opcao_unidade"),
        CheckConstraint("ordem BETWEEN 1 AND 5", name="ck_opcao_ordem_1_5"),
        Index("ix_opcao_situacao_unidade", "situacao", "unidade_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    inscricao_id: Mapped[int] = mapped_column(
        ForeignKey("inscricao.id", ondelete="CASCADE"), index=True
    )
    unidade_id: Mapped[int] = mapped_column(ForeignKey("unidade.id"), index=True)
    ordem: Mapped[int] = mapped_column(Integer)
    distancia_km: Mapped[float | None] = mapped_column(Float)
    situacao: Mapped[str] = mapped_column(String(40), default="Ativo", index=True)
    classificacao: Mapped[int | None] = mapped_column(Integer)

    inscricao: Mapped["Inscricao"] = relationship(back_populates="opcoes")
    unidade: Mapped["Unidade"] = relationship()  # noqa: F821
    eventos: Mapped[list["OpcaoEvento"]] = relationship(
        back_populates="opcao",
        cascade="all, delete-orphan",
        order_by="OpcaoEvento.ocorrido_em",
    )


class OpcaoEvento(Base):
    """Log append-only de toda transição de situação. Fecha o Gap 1.

    Sem esta tabela não existe resposta para a pergunta central do briefing:
    ha quanto tempo esta vaga esta Selecionada aguardando confirmacao?
    Nenhum servico pode alterar InscricaoOpcao.situacao sem gravar um evento
    aqui; ha teste estrutural garantindo isso.
    """

    __tablename__ = "opcao_evento"
    __table_args__ = (Index("ix_evento_opcao_data", "opcao_id", "ocorrido_em"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    opcao_id: Mapped[int] = mapped_column(
        ForeignKey("inscricao_opcao.id", ondelete="CASCADE"), index=True
    )
    situacao_de: Mapped[str | None] = mapped_column(String(40))
    situacao_para: Mapped[str] = mapped_column(String(40), index=True)
    ocorrido_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    ator: Mapped[str] = mapped_column(String(20), default="SISTEMA")
    motivo: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict | None] = mapped_column(JSONB)

    opcao: Mapped["InscricaoOpcao"] = relationship(back_populates="eventos")


class InscricaoResposta(Base):
    """Resposta a um critério socioeconômico e sua confirmação."""

    __tablename__ = "inscricao_resposta"
    __table_args__ = (
        UniqueConstraint(
            "inscricao_id", "processo_pergunta_id", name="uq_resposta_pergunta"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    inscricao_id: Mapped[int] = mapped_column(
        ForeignKey("inscricao.id", ondelete="CASCADE"), index=True
    )
    processo_pergunta_id: Mapped[int] = mapped_column(
        ForeignKey("processo_pergunta.id"), index=True
    )
    resposta: Mapped[bool] = mapped_column(Boolean, default=False)
    confirmado: Mapped[bool] = mapped_column(Boolean, default=False)
    origem_confirmacao: Mapped[str] = mapped_column(String(20), default="DECLARADO")
    confirmado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmado_por: Mapped[str | None] = mapped_column(String(120))

    inscricao: Mapped["Inscricao"] = relationship(back_populates="respostas")
    processo_pergunta: Mapped["ProcessoPergunta"] = relationship()  # noqa: F821


class Documento(Base):
    """Documento comprobatório analisado pelo agente Claude Sonnet 5."""

    __tablename__ = "documento"

    id: Mapped[int] = mapped_column(primary_key=True)
    inscricao_id: Mapped[int] = mapped_column(
        ForeignKey("inscricao.id", ondelete="CASCADE"), index=True
    )
    processo_pergunta_id: Mapped[int | None] = mapped_column(
        ForeignKey("processo_pergunta.id"), index=True
    )
    nome_arquivo: Mapped[str] = mapped_column(String(255))
    mime: Mapped[str] = mapped_column(String(80))
    tamanho_bytes: Mapped[int] = mapped_column(Integer)
    conteudo: Mapped[bytes] = mapped_column(LargeBinary)

    veredito: Mapped[str] = mapped_column(String(20), default="PENDENTE", index=True)
    confianca: Mapped[float | None] = mapped_column(Float)
    justificativa: Mapped[str | None] = mapped_column(Text)
    analise_ia: Mapped[dict | None] = mapped_column(JSONB)
    modelo: Mapped[str | None] = mapped_column(String(60))
    analisado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    revisado_por: Mapped[str | None] = mapped_column(String(120))
    revisado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

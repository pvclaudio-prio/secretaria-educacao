"""Rede física: coordenadorias, unidades, ofertas e camadas territoriais."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


class CRE(Base):
    """Coordenadoria Regional de Educação — são 11 no município."""

    __tablename__ = "cre"

    id: Mapped[int] = mapped_column(primary_key=True)
    numero: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    nome: Mapped[str] = mapped_column(String(120))

    unidades: Mapped[list["Unidade"]] = relationship(back_populates="cre")


class Unidade(Base):
    """Unidade escolar que oferta vaga de creche."""

    __tablename__ = "unidade"
    __table_args__ = (
        CheckConstraint(
            "lat IS NULL OR (lat BETWEEN -23.10 AND -22.70)", name="ck_unidade_lat_rio"
        ),
        CheckConstraint(
            "lon IS NULL OR (lon BETWEEN -43.80 AND -43.09)", name="ck_unidade_lon_rio"
        ),
        Index("ix_unidade_bairro", "bairro"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    codigo_norm: Mapped[str] = mapped_column(String(16), index=True)
    nome: Mapped[str] = mapped_column(String(200))
    tipo: Mapped[str | None] = mapped_column(String(40))
    tipo_gestao: Mapped[str] = mapped_column(String(20), default="DIRETA", index=True)
    cre_id: Mapped[int | None] = mapped_column(ForeignKey("cre.id"), index=True)
    microarea: Mapped[str | None] = mapped_column(String(20))
    logradouro: Mapped[str | None] = mapped_column(String(240))
    numero: Mapped[str | None] = mapped_column(String(30))
    complemento: Mapped[str | None] = mapped_column(String(120))
    bairro: Mapped[str | None] = mapped_column(String(120))
    cep: Mapped[str | None] = mapped_column(String(12))
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    origem_geo: Mapped[str | None] = mapped_column(String(30))
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    cre: Mapped["CRE | None"] = relationship(back_populates="unidades")
    ofertas: Mapped[list["Oferta"]] = relationship(
        back_populates="unidade", cascade="all, delete-orphan"
    )


class Oferta(Base):
    """Vagas de uma unidade em um ano, grupamento e turno."""

    __tablename__ = "oferta"
    __table_args__ = (
        UniqueConstraint(
            "unidade_id", "ano", "grupamento", "turno", name="uq_oferta_chave"
        ),
        CheckConstraint("vagas_total >= 0", name="ck_oferta_total_nao_negativo"),
        CheckConstraint("vagas_ocupadas >= 0", name="ck_oferta_ocupadas_nao_negativo"),
        CheckConstraint(
            "vagas_ocupadas <= vagas_total", name="ck_oferta_ocupadas_ate_total"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    unidade_id: Mapped[int] = mapped_column(
        ForeignKey("unidade.id", ondelete="CASCADE"), index=True
    )
    ano: Mapped[int] = mapped_column(Integer, index=True)
    grupamento: Mapped[str] = mapped_column(String(20))
    turno: Mapped[str] = mapped_column(String(12))
    vagas_total: Mapped[int] = mapped_column(Integer, default=0)
    vagas_ocupadas: Mapped[int] = mapped_column(Integer, default=0)

    unidade: Mapped["Unidade"] = relationship(back_populates="ofertas")

    @property
    def vagas_livres(self) -> int:
        return max(0, self.vagas_total - self.vagas_ocupadas)


class Microarea(Base):
    """Microárea territorial da SME (revisão IPP) — base do mapa offline."""

    __tablename__ = "microarea"

    id: Mapped[int] = mapped_column(primary_key=True)
    objectid: Mapped[int | None] = mapped_column(Integer)
    cod_territorio: Mapped[str | None] = mapped_column(String(30), index=True)
    cre_numero: Mapped[int | None] = mapped_column(Integer, index=True)
    geometria: Mapped[dict] = mapped_column(JSONB)


class BairroCentroide(Base):
    """Centroide de cada bairro — geocodificação 100% offline."""

    __tablename__ = "bairro_centroide"

    id: Mapped[int] = mapped_column(primary_key=True)
    bairro_norm: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    bairro: Mapped[str] = mapped_column(String(120))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    fonte: Mapped[str] = mapped_column(String(40))
    n_referencias: Mapped[int] = mapped_column(Integer, default=0)


class CepBairro(Base):
    """Prefixo de CEP -> bairro, derivado dos endereços conhecidos."""

    __tablename__ = "cep_bairro"

    id: Mapped[int] = mapped_column(primary_key=True)
    prefixo: Mapped[str] = mapped_column(String(8), unique=True, index=True)
    bairro_norm: Mapped[str] = mapped_column(String(120), index=True)
    n_referencias: Mapped[int] = mapped_column(Integer, default=0)


class NascidosVivos(Base):
    """Nascidos vivos por bairro de residência e ano — demanda potencial."""

    __tablename__ = "nascidos_vivos"
    __table_args__ = (
        UniqueConstraint("bairro_norm", "ano", name="uq_nascidos_bairro_ano"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    codigo_bairro: Mapped[str | None] = mapped_column(String(10))
    bairro_norm: Mapped[str] = mapped_column(String(120), index=True)
    bairro: Mapped[str] = mapped_column(String(120))
    ano: Mapped[int] = mapped_column(Integer, index=True)
    quantidade: Mapped[int] = mapped_column(Integer)


class Feriado(Base):
    """Feriados materializados para consulta e auditoria."""

    __tablename__ = "feriado"

    id: Mapped[int] = mapped_column(primary_key=True)
    data: Mapped[datetime] = mapped_column(DateTime(timezone=False), unique=True)
    nome: Mapped[str] = mapped_column(Text)
    ambito: Mapped[str] = mapped_column(String(20), default="NACIONAL")

"""Base histórica, identidade, simulação, projeção e cache de insights."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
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


class HistoricoInscricao(Base):
    """Query A carregada íntegra: uma linha por opção de creche escolhida.

    São 837.179 linhas cobrindo os processos de 2021 a 2025. É a base de toda
    a análise territorial, das séries temporais e do diagnóstico de identidade.
    """

    __tablename__ = "historico_inscricao"
    __table_args__ = (
        Index("ix_hist_chave", "prm_id", "plm_id", "ipl_id"),
        Index("ix_hist_ano_unidade", "ano", "unidade"),
        Index("ix_hist_aluno", "aluno_anon"),
        Index("ix_hist_bairro_ano", "bairro_norm", "ano"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ano: Mapped[int] = mapped_column(Integer, index=True)
    prm_id: Mapped[int] = mapped_column(Integer)
    plm_id: Mapped[int] = mapped_column(Integer)
    ipl_id: Mapped[int] = mapped_column(Integer)
    opcao: Mapped[int] = mapped_column(Integer)
    unidade: Mapped[str] = mapped_column(String(16))
    unidade_norm: Mapped[str] = mapped_column(String(16), index=True)
    nome_unidade: Mapped[str | None] = mapped_column(String(200))
    grupamento: Mapped[str | None] = mapped_column(String(40))
    horario: Mapped[str | None] = mapped_column(String(12), index=True)
    data_criacao: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    aluno_anon: Mapped[str] = mapped_column(String(30))
    sexo_crianca: Mapped[str | None] = mapped_column(String(2))
    nascimento_anomes: Mapped[str | None] = mapped_column(String(7))
    responsavel_anon: Mapped[str | None] = mapped_column(String(30), index=True)
    cep: Mapped[str | None] = mapped_column(String(12))
    bairro: Mapped[str | None] = mapped_column(String(120))
    bairro_norm: Mapped[str | None] = mapped_column(String(120))
    situacao: Mapped[str] = mapped_column(String(40), index=True)


class HistoricoResposta(Base):
    """Query B agregada: uma linha por inscrição histórica.

    As 4.357.119 linhas do formato longo viram ~343 mil registros com as
    respostas em JSONB e a pontuação já aplicada pela régua daquele ano.
    """

    __tablename__ = "historico_resposta"
    __table_args__ = (
        UniqueConstraint("prm_id", "plm_id", "ipl_id", name="uq_hist_resposta_chave"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ano: Mapped[int] = mapped_column(Integer, index=True)
    prm_id: Mapped[int] = mapped_column(Integer)
    plm_id: Mapped[int] = mapped_column(Integer)
    ipl_id: Mapped[int] = mapped_column(Integer)
    respostas: Mapped[dict] = mapped_column(JSONB)
    n_sim: Mapped[int] = mapped_column(Integer, default=0)
    n_confirmadas: Mapped[int] = mapped_column(Integer, default=0)
    pontuacao: Mapped[int] = mapped_column(Integer, default=0, index=True)
    pontuacao_confirmada: Mapped[int] = mapped_column(Integer, default=0)


class IdentidadeCandidata(Base):
    """Diagnóstico de colisão de identidade. Fecha o Gap 3.

    Quando a criança não tem CPF, DNV nem NIS, a chave de agrupamento cai para
    nome normalizado mais data de nascimento, e crianças diferentes podem
    acabar sob o mesmo código. Sinais divergentes dentro de um mesmo código
    denunciam a colisão: o mais forte deles é o sexo, que não muda.
    """

    __tablename__ = "identidade_candidata"

    id: Mapped[int] = mapped_column(primary_key=True)
    aluno_anon: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    nivel_chave: Mapped[str] = mapped_column(String(20), index=True)
    escore_colisao: Mapped[float] = mapped_column(Float, default=0.0, index=True)

    sexo_divergente: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    nascimento_divergente: Mapped[bool] = mapped_column(Boolean, default=False)
    responsavel_divergente: Mapped[bool] = mapped_column(Boolean, default=False)
    bairro_divergente: Mapped[bool] = mapped_column(Boolean, default=False)

    n_inscricoes: Mapped[int] = mapped_column(Integer, default=0)
    n_anos: Mapped[int] = mapped_column(Integer, default=0)
    sinais: Mapped[dict] = mapped_column(JSONB)

    status_revisao: Mapped[str] = mapped_column(
        String(24), default="SUSPEITA", index=True
    )
    revisado_por: Mapped[str | None] = mapped_column(String(120))
    revisado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    observacao: Mapped[str | None] = mapped_column(Text)


class Simulacao(Base):
    """Execução comparativa de políticas de alocação (Eixo 2)."""

    __tablename__ = "simulacao"

    id: Mapped[int] = mapped_column(primary_key=True)
    processo_id: Mapped[int | None] = mapped_column(ForeignKey("processo.id"))
    ano_historico: Mapped[int | None] = mapped_column(Integer)
    escopo: Mapped[str] = mapped_column(String(20), default="PROCESSO")
    parametros: Mapped[dict | None] = mapped_column(JSONB)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    duracao_s: Mapped[float | None] = mapped_column(Float)

    resultados: Mapped[list["SimulacaoResultado"]] = relationship(
        back_populates="simulacao", cascade="all, delete-orphan"
    )


class SimulacaoResultado(Base):
    """Métricas de uma política dentro de uma simulação."""

    __tablename__ = "simulacao_resultado"
    __table_args__ = (
        UniqueConstraint("simulacao_id", "politica", name="uq_simulacao_politica"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    simulacao_id: Mapped[int] = mapped_column(
        ForeignKey("simulacao.id", ondelete="CASCADE"), index=True
    )
    politica: Mapped[str] = mapped_column(String(20))

    criancas: Mapped[int] = mapped_column(Integer, default=0)
    vagas_ofertadas: Mapped[int] = mapped_column(Integer, default=0)
    vagas_preenchidas: Mapped[int] = mapped_column(Integer, default=0)
    vagas_fantasma: Mapped[int] = mapped_column(Integer, default=0)
    criancas_multi_vaga: Mapped[int] = mapped_column(Integer, default=0)
    cancelamentos_previstos: Mapped[int] = mapped_column(Integer, default=0)
    rodadas_convocacao: Mapped[int] = mapped_column(Integer, default=0)
    sem_vaga: Mapped[int] = mapped_column(Integer, default=0)
    distancia_mediana_km: Mapped[float | None] = mapped_column(Float)
    ordem_media_atendida: Mapped[float | None] = mapped_column(Float)
    detalhe: Mapped[dict | None] = mapped_column(JSONB)

    simulacao: Mapped["Simulacao"] = relationship(back_populates="resultados")


class ProjecaoDemanda(Base):
    """Projeção de demanda por território (Eixo 1), com memória de cálculo.

    Cada célula guarda os três componentes da fórmula de coorte, para que a
    SME possa abrir qualquer número e ver de onde ele veio.
    """

    __tablename__ = "projecao_demanda"
    __table_args__ = (
        UniqueConstraint(
            "execucao", "bairro_norm", "grupamento", "ano_alvo", name="uq_projecao_celula"
        ),
        Index("ix_projecao_exec_ano", "execucao", "ano_alvo"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    execucao: Mapped[str] = mapped_column(String(40), index=True)
    bairro_norm: Mapped[str] = mapped_column(String(120), index=True)
    bairro: Mapped[str] = mapped_column(String(120))
    cre_numero: Mapped[int | None] = mapped_column(Integer, index=True)
    grupamento: Mapped[str] = mapped_column(String(20))
    ano_alvo: Mapped[int] = mapped_column(Integer)

    nascidos_vivos: Mapped[int] = mapped_column(Integer, default=0)
    ano_nascimento: Mapped[int] = mapped_column(Integer)
    taxa_captacao: Mapped[float] = mapped_column(Float, default=0.0)
    fator_tendencia: Mapped[float] = mapped_column(Float, default=1.0)
    demanda_prevista: Mapped[float] = mapped_column(Float, default=0.0)
    demanda_observada: Mapped[int | None] = mapped_column(Integer)
    oferta_cadastrada: Mapped[int | None] = mapped_column(Integer)
    fonte_taxa: Mapped[str] = mapped_column(String(30), default="BAIRRO")


class InsightIA(Base):
    """Cache de narrativas geradas pelo agente, por hash do payload."""

    __tablename__ = "insight_ia"

    id: Mapped[int] = mapped_column(primary_key=True)
    escopo: Mapped[str] = mapped_column(String(60), index=True)
    hash_payload: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    modelo: Mapped[str] = mapped_column(String(60))
    conteudo: Mapped[dict] = mapped_column(JSONB)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

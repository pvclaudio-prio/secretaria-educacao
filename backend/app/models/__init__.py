"""Modelos SQLAlchemy da plataforma.

Importar este pacote registra todas as tabelas no metadata da Base — é o que
permite ao Alembic autogerar as migrations e aos testes criar o schema.
"""

from app.models.analitico import (
    HistoricoInscricao,
    HistoricoResposta,
    IdentidadeCandidata,
    InsightIA,
    ProjecaoDemanda,
    Simulacao,
    SimulacaoResultado,
)
from app.models.convocacao import (
    Convocacao,
    ConvocacaoTentativa,
    Interacao,
    Notificacao,
)
from app.models.inscricao import (
    Dependente,
    Documento,
    Inscricao,
    InscricaoOpcao,
    InscricaoResposta,
    OpcaoEvento,
    Responsavel,
)
from app.models.processo import Pergunta, Processo, ProcessoPergunta
from app.models.rede import (
    CRE,
    BairroCentroide,
    CepBairro,
    Feriado,
    Microarea,
    NascidosVivos,
    Oferta,
    Unidade,
)

__all__ = [
    "CRE",
    "BairroCentroide",
    "CepBairro",
    "Convocacao",
    "ConvocacaoTentativa",
    "Dependente",
    "Documento",
    "Feriado",
    "HistoricoInscricao",
    "HistoricoResposta",
    "IdentidadeCandidata",
    "Inscricao",
    "InscricaoOpcao",
    "InscricaoResposta",
    "InsightIA",
    "Interacao",
    "Microarea",
    "NascidosVivos",
    "Notificacao",
    "Oferta",
    "OpcaoEvento",
    "Pergunta",
    "Processo",
    "ProcessoPergunta",
    "ProjecaoDemanda",
    "Responsavel",
    "Simulacao",
    "SimulacaoResultado",
    "Unidade",
]

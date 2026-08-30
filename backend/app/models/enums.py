"""Enums do domínio da Inscrição Creche.

Os valores de `SituacaoOpcao` reproduzem **exatamente** as strings gravadas na
base de origem da SME — inclusive `Cancelado na confirmacao`, sem cedilha e sem
til. Filtrar pela forma acentuada devolve zero linhas.
"""

from __future__ import annotations

from enum import StrEnum


class SituacaoOpcao(StrEnum):
    ATIVO = "Ativo"
    SELECIONADO = "Selecionado"
    SELECIONADO_DA_LISTA = "Selecionado da lista"
    CONFIRMADO = "Confirmado"
    LISTA_DE_ESPERA = "Lista de espera"
    CANCELADO = "Cancelado"
    CANCELADO_NA_CONFIRMACAO = "Cancelado na confirmacao"
    CANCELADO_PELO_SISTEMA = "Cancelado pelo sistema"


#: Situações que representam uma vaga oferecida e aguardando resposta da família.
SITUACOES_SELECIONADAS = frozenset(
    {SituacaoOpcao.SELECIONADO, SituacaoOpcao.SELECIONADO_DA_LISTA}
)

#: Situações terminais de cancelamento.
SITUACOES_CANCELADAS = frozenset(
    {
        SituacaoOpcao.CANCELADO,
        SituacaoOpcao.CANCELADO_NA_CONFIRMACAO,
        SituacaoOpcao.CANCELADO_PELO_SISTEMA,
    }
)


class Grupamento(StrEnum):
    BERCARIO = "Berçário"
    MATERNAL_I = "Maternal I"
    MATERNAL_II = "Maternal II"


#: Defasagem, em anos, entre o nascimento e a entrada no grupamento (Eixo 1).
DEFASAGEM_GRUPAMENTO: dict[str, int] = {
    Grupamento.BERCARIO: 1,
    Grupamento.MATERNAL_I: 2,
    Grupamento.MATERNAL_II: 3,
}


class Turno(StrEnum):
    INTEGRAL = "Integral"
    PARCIAL = "Parcial"


class TipoGestao(StrEnum):
    DIRETA = "DIRETA"
    CONVENIADA = "CONVENIADA"
    PARCERIA = "PARCERIA"


class Ator(StrEnum):
    """Quem provocou uma transição de situação (Gap 1)."""

    SISTEMA = "SISTEMA"
    CRE = "CRE"
    FAMILIA = "FAMILIA"
    ETL = "ETL"


class OrigemConfirmacao(StrEnum):
    DECLARADO = "DECLARADO"
    IA = "IA"
    MANUAL = "MANUAL"


class VereditoDocumento(StrEnum):
    PENDENTE = "PENDENTE"
    APROVADO = "APROVADO"
    INCONSISTENTE = "INCONSISTENTE"
    ILEGIVEL = "ILEGIVEL"
    ERRO_ANALISE = "ERRO_ANALISE"


class StatusConvocacao(StrEnum):
    AGUARDANDO_CONTATO = "AGUARDANDO_CONTATO"
    CONTATADO = "CONTATADO"
    VALIDADO = "VALIDADO"
    RECUSADO = "RECUSADO"
    EXPIRADO_SEM_CONTATO = "EXPIRADO_SEM_CONTATO"
    EXPIRADO_SEM_COMPARECIMENTO = "EXPIRADO_SEM_COMPARECIMENTO"


class Canal(StrEnum):
    TELEFONE = "TELEFONE"
    EMAIL = "EMAIL"
    WHATSAPP = "WHATSAPP"
    SMS = "SMS"


class Janela(StrEnum):
    """Janelas do dia — o protocolo exige tentativas em horários diferentes."""

    MANHA = "MANHA"
    TARDE = "TARDE"
    NOITE = "NOITE"


class DesfechoTentativa(StrEnum):
    AGENDADA = "AGENDADA"
    ATENDEU = "ATENDEU"
    NAO_ATENDEU = "NAO_ATENDEU"
    CONTATO_INVALIDO = "CONTATO_INVALIDO"


class StatusNotificacao(StrEnum):
    GERADA = "GERADA"
    VISUALIZADA = "VISUALIZADA"


class TipoInteracao(StrEnum):
    INSCRICAO = "INSCRICAO"
    CONSULTA = "CONSULTA"
    VALIDACAO = "VALIDACAO"
    ATUALIZACAO_CADASTRAL = "ATUALIZACAO_CADASTRAL"
    CONTATO_ATENDIDO = "CONTATO_ATENDIDO"


class NivelChaveIdentidade(StrEnum):
    """Cascata de resolução de identidade (Gap 3)."""

    CPF = "CPF"
    DNV = "DNV"
    NIS = "NIS"
    NOME_NASCIMENTO = "NOME_NASCIMENTO"


class StatusRevisaoIdentidade(StrEnum):
    SUSPEITA = "SUSPEITA"
    MESMA_CRIANCA = "MESMA_CRIANCA"
    CRIANCAS_DISTINTAS = "CRIANCAS_DISTINTAS"


class FaixaRisco(StrEnum):
    VERDE = "VERDE"
    AMBAR = "AMBAR"
    VERMELHO = "VERMELHO"
    CRITICO = "CRITICO"


class Politica(StrEnum):
    """Políticas de alocação comparadas no simulador (Eixo 2)."""

    ATUAL = "ATUAL"
    DIFERIDA = "DIFERIDA"

"""Registro de transições de situação. É o que fecha o Gap 1.

O briefing aponta que hoje "não há registro de quando uma opção mudou de
status; famílias e equipe não sabem há quanto tempo uma vaga Selecionada está
aguardando confirmação".

Este módulo é o **único** caminho autorizado para alterar
`InscricaoOpcao.situacao`. Toda mudança grava um `OpcaoEvento` com timestamp,
ator e motivo. Há um teste estrutural que varre os serviços e falha se algum
deles atribuir `.situacao` diretamente.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging_conf import get_logger
from app.models.enums import SITUACOES_SELECIONADAS, Ator, SituacaoOpcao
from app.models.inscricao import InscricaoOpcao, OpcaoEvento

log = get_logger(__name__)


def agora() -> datetime:
    """Instante atual com timezone — centralizado para permitir congelar nos testes."""
    return datetime.now(timezone.utc)


def mudar_situacao(
    db: Session,
    opcao: InscricaoOpcao,
    nova: SituacaoOpcao | str,
    *,
    ator: Ator | str = Ator.SISTEMA,
    motivo: str | None = None,
    payload: dict | None = None,
    ocorrido_em: datetime | None = None,
) -> OpcaoEvento | None:
    """Altera a situação de uma opção e registra o evento correspondente.

    Devolve o evento gravado, ou ``None`` quando a situação já era a desejada
    (transição nula não polui o log nem reinicia o relógio de SLA).
    """
    nova_valor = str(nova)
    anterior = opcao.situacao
    if anterior == nova_valor:
        return None

    opcao.situacao = nova_valor
    evento = OpcaoEvento(
        opcao_id=opcao.id,
        situacao_de=anterior,
        situacao_para=nova_valor,
        ocorrido_em=ocorrido_em or agora(),
        ator=str(ator),
        motivo=motivo,
        payload=payload,
    )
    db.add(evento)
    opcao.eventos.append(evento)
    log.debug(
        "opcao=%s %s -> %s (ator=%s, motivo=%s)",
        opcao.id,
        anterior,
        nova_valor,
        ator,
        motivo,
    )
    return evento


def registrar_situacao_inicial(
    db: Session,
    opcao: InscricaoOpcao,
    situacao: SituacaoOpcao | str = SituacaoOpcao.ATIVO,
    *,
    ator: Ator | str = Ator.FAMILIA,
    motivo: str = "Inscrição criada",
    ocorrido_em: datetime | None = None,
) -> OpcaoEvento:
    """Grava o evento de nascimento da opção, para o relógio começar do zero."""
    opcao.situacao = str(situacao)
    evento = OpcaoEvento(
        opcao_id=opcao.id,
        situacao_de=None,
        situacao_para=str(situacao),
        ocorrido_em=ocorrido_em or agora(),
        ator=str(ator),
        motivo=motivo,
    )
    db.add(evento)
    opcao.eventos.append(evento)
    return evento


def ultimo_evento(db: Session, opcao_id: int) -> OpcaoEvento | None:
    """Evento mais recente de uma opção."""
    db.flush()
    return db.execute(
        select(OpcaoEvento)
        .where(OpcaoEvento.opcao_id == opcao_id)
        .order_by(OpcaoEvento.ocorrido_em.desc(), OpcaoEvento.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def desde_quando(db: Session, opcao_id: int, situacao: str) -> datetime | None:
    """Desde quando a opção está na situação informada.

    Busca a **última entrada** naquela situação: se a opção entrou, saiu e
    voltou, o relógio conta a partir do retorno.

    O `flush` é obrigatório: eventos recém-adicionados na sessão ainda não
    existem para o SELECT, e o relógio devolveria "sem registro" logo depois de
    a vaga ter sido convocada — exatamente o momento em que a informação mais
    importa.
    """
    db.flush()
    return db.execute(
        select(OpcaoEvento.ocorrido_em)
        .where(
            OpcaoEvento.opcao_id == opcao_id,
            OpcaoEvento.situacao_para == situacao,
        )
        .order_by(OpcaoEvento.ocorrido_em.desc(), OpcaoEvento.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def aguardando_desde(db: Session, opcao_id: int) -> datetime | None:
    """Momento em que a vaga passou a aguardar resposta da família.

    Considera as duas situações de seleção — `Selecionado` e
    `Selecionado da lista` — e devolve a mais recente.
    """
    marcos = [
        desde_quando(db, opcao_id, str(situacao))
        for situacao in SITUACOES_SELECIONADAS
    ]
    validos = [m for m in marcos if m is not None]
    return max(validos) if validos else None


def historico(db: Session, opcao_id: int) -> list[OpcaoEvento]:
    """Linha do tempo completa de uma opção, do mais antigo ao mais recente."""
    db.flush()
    return list(
        db.execute(
            select(OpcaoEvento)
            .where(OpcaoEvento.opcao_id == opcao_id)
            .order_by(OpcaoEvento.ocorrido_em, OpcaoEvento.id)
        ).scalars()
    )

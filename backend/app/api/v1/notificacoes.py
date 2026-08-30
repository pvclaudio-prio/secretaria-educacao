"""Trilha das mensagens geradas. Nenhuma é enviada de verdade."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.deps import get_db
from app.models.convocacao import Notificacao
from app.models.enums import Canal, StatusNotificacao
from app.schemas.comum import NotificacaoSaida, Pagina
from app.services import notificacao as servico

router = APIRouter(prefix="/notificacoes", tags=["Notificações (preview)"])

AVISO = (
    "O MVP não integra gateway de e-mail, SMS ou WhatsApp. Todas as mensagens "
    "abaixo foram geradas para pré-visualização e ficam registradas como trilha "
    "de auditoria do que teria sido enviado."
)


@router.get("", response_model=Pagina[NotificacaoSaida])
def listar(
    canal: str | None = Query(default=None),
    tipo: str | None = None,
    responsavel_id: int | None = None,
    inscricao_id: int | None = None,
    convocacao_id: int | None = None,
    pagina: int = Query(default=1, ge=1),
    tamanho: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> Pagina[NotificacaoSaida]:
    consulta = select(Notificacao)
    contagem = select(func.count()).select_from(Notificacao)

    filtros = []
    if canal:
        filtros.append(Notificacao.canal == canal.upper())
    if tipo:
        filtros.append(Notificacao.tipo == tipo.upper())
    if responsavel_id:
        filtros.append(Notificacao.responsavel_id == responsavel_id)
    if inscricao_id:
        filtros.append(Notificacao.inscricao_id == inscricao_id)
    if convocacao_id:
        filtros.append(Notificacao.convocacao_id == convocacao_id)
    for filtro in filtros:
        consulta = consulta.where(filtro)
        contagem = contagem.where(filtro)

    total = db.execute(contagem).scalar_one()
    itens = db.execute(
        consulta.order_by(Notificacao.criado_em.desc())
        .offset((pagina - 1) * tamanho)
        .limit(tamanho)
    ).scalars()
    return Pagina(
        itens=[NotificacaoSaida.model_validate(n) for n in itens],
        total=total,
        pagina=pagina,
        tamanho=tamanho,
    )


@router.get("/resumo", response_model=dict)
def resumo(db: Session = Depends(get_db)) -> dict:
    """Contagem por canal e por status, com o aviso de que nada foi enviado."""
    por_canal = dict(
        db.execute(
            select(Notificacao.canal, func.count()).group_by(Notificacao.canal)
        ).all()
    )
    por_status = dict(
        db.execute(
            select(Notificacao.status, func.count()).group_by(Notificacao.status)
        ).all()
    )
    por_ia = db.execute(
        select(func.count())
        .select_from(Notificacao)
        .where(Notificacao.gerado_por_ia.is_(True))
    ).scalar_one()
    return {
        "total": sum(por_canal.values()),
        "por_canal": por_canal,
        "por_status": por_status,
        "redigidas_por_ia": por_ia,
        "canais_disponiveis": [str(c) for c in Canal],
        "enviadas_de_verdade": 0,
        "aviso": AVISO,
    }


@router.get("/{notificacao_id}", response_model=NotificacaoSaida)
def obter(notificacao_id: int, db: Session = Depends(get_db)) -> Notificacao:
    registro = db.get(Notificacao, notificacao_id)
    if registro is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "notificação não encontrada")
    return registro


@router.post("/{notificacao_id}/visualizar", response_model=NotificacaoSaida)
def marcar_visualizada(
    notificacao_id: int, db: Session = Depends(get_db)
) -> Notificacao:
    """Registra que a equipe abriu a pré-visualização."""
    registro = db.get(Notificacao, notificacao_id)
    if registro is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "notificação não encontrada")
    if registro.status != str(StatusNotificacao.VISUALIZADA):
        servico.marcar_visualizada(db, registro)
        db.commit()
        db.refresh(registro)
    return registro

"""Upload e validação de documentação comprobatória pelo agente Claude."""

from __future__ import annotations

from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.deps import get_cliente_ia, get_db
from app.models.enums import VereditoDocumento
from app.models.inscricao import Documento, Inscricao
from app.services import ia_documento
from app.services.ia_client import ClienteIA

router = APIRouter(prefix="/documentos", tags=["Documentos e Agente de IA"])


def _para_saida(documento: Documento) -> dict:
    return {
        "id": documento.id,
        "inscricao_id": documento.inscricao_id,
        "processo_pergunta_id": documento.processo_pergunta_id,
        "nome_arquivo": documento.nome_arquivo,
        "mime": documento.mime,
        "tamanho_bytes": documento.tamanho_bytes,
        "veredito": documento.veredito,
        "confianca": documento.confianca,
        "justificativa": documento.justificativa,
        "analise_ia": documento.analise_ia,
        "modelo": documento.modelo,
        "analisado_em": documento.analisado_em,
        "revisado_por": documento.revisado_por,
        "revisado_em": documento.revisado_em,
        "criado_em": documento.criado_em,
    }


@router.post("", response_model=dict, status_code=status.HTTP_201_CREATED)
async def enviar(
    inscricao_id: int = Form(...),
    processo_pergunta_id: int | None = Form(default=None),
    arquivo: UploadFile = File(...),
    analisar: bool = Form(default=True),
    db: Session = Depends(get_db),
    cliente: ClienteIA | None = Depends(get_cliente_ia),
) -> dict:
    """Recebe o comprovante e o submete ao agente.

    Substitui a ida física ao polo de avaliação: hoje a família precisa levar o
    documento a uma das unidades escolhidas para que a creche confirme o
    critério à mão, e quem não consegue ir perde a pontuação a que tinha
    direito.

    Falha da API não derruba a requisição — o documento entra na fila de
    revisão manual da CRE.
    """
    inscricao = db.get(Inscricao, inscricao_id)
    if inscricao is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "inscrição não encontrada")

    conteudo = await arquivo.read()
    mime = arquivo.content_type or "application/octet-stream"
    try:
        ia_documento.validar_upload(arquivo.filename or "", mime, len(conteudo))
    except ValueError as erro:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(erro)
        ) from erro
    except MemoryError as erro:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, str(erro)
        ) from erro

    documento = Documento(
        inscricao_id=inscricao_id,
        processo_pergunta_id=processo_pergunta_id,
        nome_arquivo=arquivo.filename or "documento",
        mime=mime,
        tamanho_bytes=len(conteudo),
        conteudo=conteudo,
        veredito=str(VereditoDocumento.PENDENTE),
    )
    db.add(documento)
    db.flush()

    if analisar:
        ia_documento.analisar(db, documento, cliente=cliente)

    db.commit()
    db.refresh(documento)
    db.refresh(inscricao)
    return {
        **_para_saida(documento),
        "pontuacao_atualizada": inscricao.pontuacao_total,
    }


@router.post("/{documento_id}/analisar", response_model=dict)
def reanalisar(
    documento_id: int,
    db: Session = Depends(get_db),
    cliente: ClienteIA | None = Depends(get_cliente_ia),
) -> dict:
    """Reexecuta a análise — útil após uma falha temporária da API."""
    documento = db.get(Documento, documento_id)
    if documento is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "documento não encontrado")
    ia_documento.analisar(db, documento, cliente=cliente)
    db.commit()
    db.refresh(documento)
    return _para_saida(documento)


@router.post("/{documento_id}/revisar", response_model=dict)
def revisar(
    documento_id: int,
    aprovado: bool = Body(embed=True),
    revisor: str = Body(embed=True),
    observacao: str | None = Body(default=None, embed=True),
    db: Session = Depends(get_db),
) -> dict:
    """Decisão humana da CRE, que sempre prevalece sobre a do agente."""
    documento = db.get(Documento, documento_id)
    if documento is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "documento não encontrado")

    ia_documento.confirmar_manualmente(
        db, documento, aprovado=aprovado, revisor=revisor, observacao=observacao
    )
    db.commit()
    db.refresh(documento)

    inscricao = db.get(Inscricao, documento.inscricao_id)
    return {
        **_para_saida(documento),
        "pontuacao_atualizada": inscricao.pontuacao_total if inscricao else None,
    }


@router.get("/fila-revisao", response_model=list[dict])
def fila_revisao(
    limite: int = Query(default=100, ge=1, le=500), db: Session = Depends(get_db)
) -> list[dict]:
    """Documentos que a IA não conseguiu aprovar com confiança suficiente.

    É a fila que a CRE precisa olhar — a IA reduz o trabalho manual, não decide
    sozinha sobre benefício social.
    """
    pendentes = [
        str(VereditoDocumento.INCONSISTENTE),
        str(VereditoDocumento.ILEGIVEL),
        str(VereditoDocumento.ERRO_ANALISE),
        str(VereditoDocumento.PENDENTE),
    ]
    registros = db.execute(
        select(Documento)
        .where(Documento.veredito.in_(pendentes), Documento.revisado_em.is_(None))
        .order_by(Documento.criado_em)
        .limit(limite)
    ).scalars()

    saida = []
    for documento in registros:
        inscricao = db.get(Inscricao, documento.inscricao_id)
        saida.append(
            {
                **_para_saida(documento),
                "protocolo": inscricao.protocolo if inscricao else None,
                "crianca": inscricao.dependente.nome if inscricao else None,
            }
        )
    return saida


@router.get("/inscricoes/{inscricao_id}", response_model=list[dict])
def listar_da_inscricao(
    inscricao_id: int, db: Session = Depends(get_db)
) -> list[dict]:
    registros = db.execute(
        select(Documento)
        .where(Documento.inscricao_id == inscricao_id)
        .order_by(Documento.criado_em)
    ).scalars()
    return [_para_saida(d) for d in registros]


@router.get("/limites", response_model=dict)
def limites() -> dict:
    """Regras de upload, para o front validar antes de subir o arquivo."""
    from app.core.config import settings

    return {
        "tamanho_max_bytes": settings.upload_max_bytes,
        "tamanho_max_mb": settings.upload_max_bytes // (1024 * 1024),
        "tipos_aceitos": list(settings.upload_mimes),
        "confianca_minima": settings.confianca_minima_ia,
        "modelo": settings.anthropic_model,
        "ia_habilitada": settings.ia_habilitada,
    }

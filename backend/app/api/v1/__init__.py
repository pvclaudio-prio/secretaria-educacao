"""Agregação dos routers da API v1."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    analise,
    cadastral,
    classificacao,
    consulta,
    documentos,
    hub,
    inscricoes,
    notificacoes,
    painel,
    processos,
    unidades,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(hub.router)
api_router.include_router(unidades.router)
api_router.include_router(processos.router)
api_router.include_router(inscricoes.router)
api_router.include_router(documentos.router)
api_router.include_router(classificacao.router)
api_router.include_router(painel.router)
api_router.include_router(consulta.router)
api_router.include_router(notificacoes.router)
api_router.include_router(analise.router)
api_router.include_router(cadastral.router)

__all__ = ["api_router"]

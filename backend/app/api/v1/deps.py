"""Dependências compartilhadas pelos routers."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.models.processo import Processo
from app.services.geo import Geocodificador
from app.services.ia_client import ClienteIA, obter_cliente
from app.services.inscricao import RegraNegocio, processo_vigente

#: Instância única de cliente de IA por processo do servidor. Pode ser
#: substituída nos testes com `app.dependency_overrides`.
_cliente_ia: ClienteIA | None = None
_cliente_resolvido = False


def get_geocodificador(db: Session = Depends(get_db)) -> Geocodificador:
    """Geocodificador com as tabelas de referência carregadas sob demanda."""
    return Geocodificador(db)


def get_cliente_ia() -> ClienteIA | None:
    """Cliente Claude, ou ``None`` quando a chave não está configurada.

    Devolver ``None`` é um estado válido e esperado: cada rota degrada de forma
    própria em vez de retornar erro ao usuário.
    """
    global _cliente_ia, _cliente_resolvido
    if not _cliente_resolvido:
        _cliente_ia = obter_cliente()
        _cliente_resolvido = True
    return _cliente_ia


def get_processo_vigente(db: Session = Depends(get_db)) -> Processo:
    try:
        return processo_vigente(db)
    except RegraNegocio as erro:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(erro)
        ) from erro


def obter_processo(db: Session, processo_id: int) -> Processo:
    processo = db.get(Processo, processo_id)
    if processo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"processo {processo_id} não encontrado",
        )
    return processo


__all__ = [
    "Iterator",
    "get_cliente_ia",
    "get_db",
    "get_geocodificador",
    "get_processo_vigente",
    "obter_processo",
]

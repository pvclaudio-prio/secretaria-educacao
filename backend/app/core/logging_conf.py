"""Logging estruturado da aplicação."""

from __future__ import annotations

import logging
import sys

_FORMATO = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


def configurar_logging(nivel: str = "INFO") -> None:
    """Configura o logger raiz uma única vez."""
    raiz = logging.getLogger()
    if raiz.handlers:
        raiz.setLevel(nivel)
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(_FORMATO))
    raiz.addHandler(handler)
    raiz.setLevel(nivel)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


def get_logger(nome: str) -> logging.Logger:
    return logging.getLogger(nome)

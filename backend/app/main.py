"""Aplicação FastAPI — backend e frontend estático no mesmo container.

O React compilado é servido pelo próprio FastAPI, com fallback de SPA: rotas
desconhecidas devolvem o `index.html` para o react-router assumir, mas qualquer
caminho sob `/api` que não exista devolve 404 em JSON, e não a página.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1 import api_router
from app.core.config import settings
from app.core.db import SessionLocal
from app.core.logging_conf import configurar_logging, get_logger

configurar_logging(settings.log_level)
log = get_logger(__name__)

#: backend/app/main.py -> raiz do repositório -> frontend/dist
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"

app = FastAPI(
    title=settings.app_nome,
    version="1.0.0",
    description=(
        "Plataforma de Inscrição Creche da SME-Rio. Cobre os três eixos do "
        "desafio — Planejamento, Classificação e Convocação — e os cinco gaps "
        "operacionais do processo atual."
    ),
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

# Em desenvolvimento o Vite roda em :5173 e o backend em :8000. Em produção
# tudo sai da mesma origem e o CORS deixa de ser exercitado.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8060",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)


@app.get("/api/health", tags=["Infraestrutura"])
def health() -> dict:
    """Sonda de saúde usada pelo healthcheck do container e pelo CD."""
    estado_db = "ok"
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
    except Exception as erro:  # noqa: BLE001 — a sonda precisa reportar qualquer falha
        log.error("healthcheck: banco indisponível: %s", erro)
        estado_db = "erro"

    return {
        "status": "ok" if estado_db == "ok" else "degradado",
        "db": estado_db,
        "app": settings.app_nome,
        "ambiente": settings.app_env,
        "ia_habilitada": settings.ia_habilitada,
        "frontend": "presente" if FRONTEND_DIST.exists() else "ausente",
    }


@app.exception_handler(StarletteHTTPException)
async def spa_fallback(request: Request, exc: StarletteHTTPException):
    """Rotas do react-router caem no index.html; a API mantém seus erros.

    O handler precisa distinguir dois 404 muito diferentes:

    * o que o Starlette gera quando **nenhuma rota casa** — aí o pedido é do
      react-router e deve receber o index.html;
    * o que uma rota da API **levanta de propósito** ("não encontramos inscrição
      com os dados informados") — esse precisa chegar intacto ao cliente.

    Tratar os dois igual fazia a família receber "rota não encontrada" no lugar
    da orientação sobre o que conferir.
    """
    if exc.status_code != status.HTTP_404_NOT_FOUND:
        return JSONResponse(
            status_code=exc.status_code, content={"detail": exc.detail}
        )

    caminho = request.url.path
    if caminho.startswith("/api"):
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            # "Not Found" é o detalhe genérico do Starlette quando nenhuma rota
            # casa; nesse caso a mensagem própria é mais útil. Detalhe vindo de
            # uma rota da API passa intacto.
            content={
                "detail": (
                    f"rota não encontrada: {caminho}"
                    if exc.detail in (None, "Not Found")
                    else exc.detail
                )
            },
        )
    index = FRONTEND_DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={
            "detail": (
                "frontend não compilado. Rode `npm run build` em frontend/ ou "
                "use a imagem Docker, que já compila no build."
            )
        },
    )


if FRONTEND_DIST.exists():
    app.mount(
        "/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend"
    )
    log.info("frontend servido de %s", FRONTEND_DIST)
else:
    log.warning("frontend/dist não encontrado em %s", FRONTEND_DIST)

    @app.get("/", tags=["Infraestrutura"])
    def raiz() -> dict:
        return {
            "app": settings.app_nome,
            "docs": "/api/docs",
            "aviso": "frontend não compilado; rode `npm run build` em frontend/",
        }

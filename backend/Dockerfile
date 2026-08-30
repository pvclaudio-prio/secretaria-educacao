# Imagem única: o FastAPI serve a API e o React compilado.
#
# As camadas seguem a ordem do que muda menos para o que muda mais, de forma que
# alterar código da aplicação não invalide a instalação de dependências.

# --------------------------------------------------------------------------
# Estágio 1 — compila o frontend
# --------------------------------------------------------------------------
FROM node:22-alpine AS frontend

WORKDIR /build

# O manifesto muda com muito menos frequência que o código: instalar antes de
# copiar o restante mantém node_modules em cache entre builds.
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund

COPY frontend/ ./
RUN npm run build

# --------------------------------------------------------------------------
# Estágio 2 — runtime
# --------------------------------------------------------------------------
FROM python:3.11-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=America/Sao_Paulo

# curl entra para o healthcheck; o resto é o mínimo para compilar as rodas que
# não têm binário pronto para slim.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# uv resolve e instala em uma fração do tempo do pip, sem exigir mudança nos
# arquivos de requisitos.
RUN pip install --no-cache-dir uv

# Dependências pesadas primeiro: drivers e libs geoespaciais mudam raramente e
# esta camada fica cacheada por meses.
COPY backend/requirements.heavy.txt ./backend/requirements.heavy.txt
RUN uv pip install --system --no-cache -r backend/requirements.heavy.txt

COPY backend/requirements.txt ./backend/requirements.txt
RUN uv pip install --system --no-cache -r backend/requirements.txt

# Código da aplicação: a camada que muda todo dia fica por último.
COPY backend/ ./backend/
COPY --from=frontend /build/dist ./frontend/dist

# Usuário sem privilégio: o processo não precisa de root para servir HTTP.
RUN useradd --create-home --uid 10001 sme \
    && chown -R sme:sme /app
USER sme

WORKDIR /app/backend
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -fsS http://localhost:8000/api/health || exit 1

# `--proxy-headers` porque a aplicação fica atrás do reverse proxy da PRIO.
CMD ["python", "-m", "uvicorn", "app.main:app", \
     "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

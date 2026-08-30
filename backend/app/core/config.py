"""Configuração central da aplicação.

Lê variáveis de ambiente e, em desenvolvimento local, o `.env` da raiz do
repositório (o mesmo arquivo usado pelos demais projetos da PRIO).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py -> raiz do repositório
RAIZ = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Parâmetros de execução da plataforma."""

    model_config = SettingsConfigDict(
        env_file=(RAIZ / ".env", RAIZ / "backend" / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "development"
    app_nome: str = "Plataforma SME-Rio — Inscrição Creche"
    log_level: str = "INFO"

    # Postgres. DATABASE_URL_DB é o nome usado pelo docker-compose/pipeline.
    database_url_db: str = "postgresql+psycopg://sme:sme@localhost:5460/secretaria_educacao"

    # Diretório com as bases do hackathon (criacao/dados).
    dados_dir: Path = RAIZ / "criacao" / "dados"

    # Agente de IA.
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5"
    anthropic_timeout_s: int = 60
    anthropic_max_retries: int = 2

    # Regras de negócio.
    prazo_validacao_dias_uteis: int = 3
    dias_tentativa_contato: int = 3
    max_opcoes_por_inscricao: int = 5
    distancia_alerta_km: float = 5.0
    confianca_minima_ia: float = 0.80

    # Upload de documentos.
    upload_max_bytes: int = 10 * 1024 * 1024
    upload_mimes: tuple[str, ...] = (
        "application/pdf",
        "image/jpeg",
        "image/png",
    )

    # Faixas de risco cadastral (dias sem interação).
    risco_verde_ate: int = 90
    risco_ambar_ate: int = 180

    @property
    def sqlalchemy_url(self) -> str:
        """Normaliza a URL para o driver psycopg3."""
        url = self.database_url_db
        if url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url

    @property
    def ia_habilitada(self) -> bool:
        return bool(self.anthropic_api_key.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Instância única das configurações."""
    return Settings()


settings = get_settings()

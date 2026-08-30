"""Camada de acesso ao Claude, com contrato injetável para os testes.

Duas regras não negociáveis nesta plataforma:

1. **A IA nunca bloqueia o fluxo transacional.** Se a API estiver fora, sem
   crédito ou sem chave, a inscrição continua, a convocação continua e a
   análise continua — com aviso e caminho manual.
2. **A suíte de testes nunca chama a API real.** O `ClienteFake` é injetado por
   dependência e devolve respostas determinísticas.

O modelo é o `claude-sonnet-5`, escolhido explicitamente para esta plataforma.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Protocol

import anthropic

from app.core.config import settings
from app.core.logging_conf import get_logger

log = get_logger(__name__)


class ErroIA(RuntimeError):
    """Falha ao obter resposta utilizável do modelo."""


@dataclass(slots=True)
class RespostaIA:
    """Resposta normalizada, já com o JSON extraído quando houver."""

    texto: str
    dados: dict[str, Any] | None
    modelo: str
    tokens_entrada: int = 0
    tokens_saida: int = 0


class ClienteIA(Protocol):
    """Contrato mínimo usado pelos serviços de IA."""

    def gerar_json(
        self,
        *,
        system: str,
        conteudo: list[dict[str, Any]] | str,
        schema: dict[str, Any],
        max_tokens: int = 4096,
    ) -> RespostaIA:
        """Pede uma resposta que obedeça ao schema JSON informado."""
        ...


class ClienteAnthropic:
    """Implementação real sobre o SDK oficial."""

    def __init__(
        self,
        api_key: str | None = None,
        modelo: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> None:
        self.modelo = modelo or settings.anthropic_model
        self._cliente = anthropic.Anthropic(
            api_key=api_key or settings.anthropic_api_key,
            timeout=float(timeout or settings.anthropic_timeout_s),
            max_retries=(
                max_retries
                if max_retries is not None
                else settings.anthropic_max_retries
            ),
        )

    def gerar_json(
        self,
        *,
        system: str,
        conteudo: list[dict[str, Any]] | str,
        schema: dict[str, Any],
        max_tokens: int = 4096,
    ) -> RespostaIA:
        mensagem = (
            [{"role": "user", "content": conteudo}]
            if isinstance(conteudo, list)
            else [{"role": "user", "content": conteudo}]
        )
        try:
            resposta = self._cliente.messages.create(
                model=self.modelo,
                max_tokens=max_tokens,
                system=system,
                messages=mensagem,
                thinking={"type": "adaptive"},
                output_config={
                    "effort": "medium",
                    "format": {"type": "json_schema", "schema": schema},
                },
            )
        except anthropic.NotFoundError as erro:
            raise ErroIA(f"modelo indisponível: {erro}") from erro
        except anthropic.RateLimitError as erro:
            raise ErroIA(f"limite de requisições atingido: {erro}") from erro
        except anthropic.APIStatusError as erro:
            raise ErroIA(f"erro da API ({erro.status_code}): {erro}") from erro
        except anthropic.APIConnectionError as erro:
            raise ErroIA(f"falha de conexão com a API: {erro}") from erro

        if resposta.stop_reason == "refusal":
            categoria = getattr(resposta.stop_details, "category", None)
            raise ErroIA(f"solicitação recusada pelo modelo (categoria={categoria})")

        texto = next(
            (b.text for b in resposta.content if b.type == "text"),
            "",
        )
        try:
            dados = json.loads(texto) if texto else None
        except json.JSONDecodeError:
            log.warning("resposta não era JSON válido: %.200s", texto)
            dados = None

        return RespostaIA(
            texto=texto,
            dados=dados,
            modelo=self.modelo,
            tokens_entrada=getattr(resposta.usage, "input_tokens", 0),
            tokens_saida=getattr(resposta.usage, "output_tokens", 0),
        )


@dataclass
class ClienteFake:
    """Cliente determinístico para os testes e para o modo demonstração.

    `respostas` é consumida em ordem; esgotada, repete a última. Definir
    `erro` faz toda chamada levantar `ErroIA`, o que exercita os caminhos de
    degradação sem depender de rede.
    """

    respostas: list[dict[str, Any]] = field(default_factory=list)
    erro: Exception | None = None
    modelo: str = "fake-sonnet"
    chamadas: list[dict[str, Any]] = field(default_factory=list)

    def gerar_json(
        self,
        *,
        system: str,
        conteudo: list[dict[str, Any]] | str,
        schema: dict[str, Any],
        max_tokens: int = 4096,
    ) -> RespostaIA:
        self.chamadas.append(
            {
                "system": system,
                "conteudo": conteudo,
                "schema": schema,
                "max_tokens": max_tokens,
            }
        )
        if self.erro is not None:
            raise ErroIA(str(self.erro))
        if not self.respostas:
            raise ErroIA("ClienteFake sem respostas configuradas")
        dados = self.respostas[0] if len(self.respostas) == 1 else self.respostas.pop(0)
        return RespostaIA(
            texto=json.dumps(dados, ensure_ascii=False),
            dados=dados,
            modelo=self.modelo,
        )


def obter_cliente() -> ClienteIA | None:
    """Cliente real, ou ``None`` quando a chave não está configurada.

    Devolver ``None`` em vez de levantar é deliberado: cada chamador decide
    como degradar — a análise de documento vai para a fila manual, os insights
    exibem aviso na tela, e os lembretes caem no template estático.
    """
    if not settings.ia_habilitada:
        return None
    return ClienteAnthropic()

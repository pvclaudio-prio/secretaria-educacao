"""Validação automática de documentação comprobatória.

Hoje o fluxo é: a família leva o documento a uma das unidades escolhidas, e a
creche confirma manualmente no sistema. Quem não consegue ir perde pontuação a
que tinha direito — o documento da SME chama isso de "proposta de automação da
confirmação de critérios" e o coloca como o desafio do hackathon.

O agente lê o documento enviado, confere contra o critério que a família
declarou e devolve um veredito com justificativa e confiança. Aprovação com
confiança alta confirma o critério automaticamente; abaixo do limiar, o caso
vai para a fila de revisão humana da CRE — a IA reduz o trabalho manual, não
decide sozinha sobre benefício social.
"""

from __future__ import annotations

import base64
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging_conf import get_logger
from app.models.enums import OrigemConfirmacao, VereditoDocumento
from app.models.inscricao import Documento, Inscricao, InscricaoResposta
from app.services import pontuacao
from app.services.eventos import agora
from app.services.ia_client import ClienteIA, ErroIA

log = get_logger(__name__)

SYSTEM = """Você analisa documentos comprobatórios de inscrição em creche da \
Secretaria Municipal de Educação do Rio de Janeiro.

Sua tarefa é verificar se o documento enviado comprova o critério declarado \
pela família. Você não decide sobre a vaga — apenas informa se o documento \
sustenta a declaração.

Regras:
- Julgue apenas o que está visível no documento. Nunca presuma.
- Se o documento estiver ilegível, cortado ou for de outro tipo, use ILEGIVEL.
- Se for legível mas não comprovar o critério declarado, use INCONSISTENTE.
- Use APROVADO somente quando o documento comprova claramente o critério.
- A confiança deve refletir a qualidade da evidência, não o seu otimismo.
- Extraia apenas campos necessários à conferência. Não transcreva o documento \
inteiro nem copie dados pessoais que não sejam necessários.
- Responda em português do Brasil."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "tipo_documento": {
            "type": "string",
            "description": "Que documento é este, na sua leitura",
        },
        "criterio_atendido": {
            "type": "boolean",
            "description": "O documento comprova o critério declarado",
        },
        "campos_extraidos": {
            "type": "object",
            "description": "Campos relevantes lidos no documento",
            "additionalProperties": {"type": "string"},
        },
        "veredito": {
            "type": "string",
            "enum": ["APROVADO", "INCONSISTENTE", "ILEGIVEL"],
        },
        "confianca": {
            "type": "number",
            "description": "0 a 1, quão segura é a leitura",
        },
        "justificativa": {
            "type": "string",
            "description": "Uma ou duas frases explicando o veredito",
        },
    },
    "required": [
        "tipo_documento",
        "criterio_atendido",
        "campos_extraidos",
        "veredito",
        "confianca",
        "justificativa",
    ],
    "additionalProperties": False,
}


def _bloco_do_arquivo(documento: Documento) -> dict[str, Any]:
    """Monta o bloco de conteúdo conforme o tipo do arquivo."""
    dados = base64.standard_b64encode(documento.conteudo).decode("utf-8")
    if documento.mime == "application/pdf":
        return {
            "type": "document",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": dados,
            },
        }
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": documento.mime,
            "data": dados,
        },
    }


def montar_prompt(documento: Documento, criterio: str) -> list[dict[str, Any]]:
    """Conteúdo da requisição: o arquivo mais o critério declarado.

    O critério vai **junto** com o documento porque a pergunta não é "o que é
    isto?", e sim "isto comprova o que a família declarou?". Há teste
    verificando que o texto do critério chega ao prompt.
    """
    return [
        _bloco_do_arquivo(documento),
        {
            "type": "text",
            "text": (
                f"Critério declarado pela família:\n\"{criterio}\"\n\n"
                f"Arquivo enviado: {documento.nome_arquivo}\n\n"
                f"Este documento comprova esse critério?"
            ),
        },
    ]


def analisar(
    db: Session,
    documento: Documento,
    *,
    cliente: ClienteIA | None,
    confianca_minima: float | None = None,
) -> Documento:
    """Analisa o documento e, se for o caso, confirma o critério.

    Nunca levanta exceção para o chamador: falha da API vira `ERRO_ANALISE` e o
    documento segue para revisão manual. Bloquear a inscrição porque um serviço
    externo caiu seria transferir para a família um problema que não é dela.
    """
    limiar = (
        confianca_minima
        if confianca_minima is not None
        else settings.confianca_minima_ia
    )
    criterio = "critério não identificado"
    resposta_alvo: InscricaoResposta | None = None

    inscricao = db.get(Inscricao, documento.inscricao_id)
    if inscricao and documento.processo_pergunta_id:
        for resposta in inscricao.respostas:
            if resposta.processo_pergunta_id == documento.processo_pergunta_id:
                resposta_alvo = resposta
                criterio = resposta.processo_pergunta.texto
                break

    if cliente is None:
        documento.veredito = str(VereditoDocumento.ERRO_ANALISE)
        documento.justificativa = (
            "Agente de IA não configurado — documento encaminhado para revisão "
            "manual da CRE."
        )
        documento.analisado_em = agora()
        db.flush()
        return documento

    try:
        resultado = cliente.gerar_json(
            system=SYSTEM,
            conteudo=montar_prompt(documento, criterio),
            schema=SCHEMA,
            max_tokens=2048,
        )
    except ErroIA as erro:
        log.warning("análise do documento %s falhou: %s", documento.id, erro)
        documento.veredito = str(VereditoDocumento.ERRO_ANALISE)
        documento.justificativa = (
            f"Não foi possível analisar automaticamente ({erro}). "
            f"Documento encaminhado para revisão manual da CRE."
        )
        documento.analisado_em = agora()
        db.flush()
        return documento

    dados = resultado.dados or {}
    veredito = str(dados.get("veredito") or VereditoDocumento.ERRO_ANALISE)
    if veredito not in {v.value for v in VereditoDocumento}:
        veredito = str(VereditoDocumento.ERRO_ANALISE)

    documento.veredito = veredito
    documento.confianca = float(dados.get("confianca") or 0.0)
    documento.justificativa = dados.get("justificativa")
    documento.analise_ia = dados
    documento.modelo = resultado.modelo
    documento.analisado_em = agora()

    aprovado = (
        veredito == str(VereditoDocumento.APROVADO)
        and bool(dados.get("criterio_atendido"))
        and documento.confianca >= limiar
    )
    if aprovado and resposta_alvo is not None:
        resposta_alvo.confirmado = True
        resposta_alvo.origem_confirmacao = str(OrigemConfirmacao.IA)
        resposta_alvo.confirmado_em = agora()
        resposta_alvo.confirmado_por = f"agente:{resultado.modelo}"
        if inscricao is not None:
            pontuacao.recalcular_inscricao(db, inscricao)

    db.flush()
    log.info(
        "documento=%s veredito=%s confianca=%.2f confirmou=%s",
        documento.id,
        veredito,
        documento.confianca or 0,
        aprovado,
    )
    return documento


def confirmar_manualmente(
    db: Session,
    documento: Documento,
    *,
    aprovado: bool,
    revisor: str,
    observacao: str | None = None,
) -> Documento:
    """Decisão humana da CRE, que sempre prevalece sobre a do agente."""
    documento.veredito = str(
        VereditoDocumento.APROVADO if aprovado else VereditoDocumento.INCONSISTENTE
    )
    documento.revisado_por = revisor
    documento.revisado_em = agora()
    if observacao:
        documento.justificativa = observacao

    inscricao = db.get(Inscricao, documento.inscricao_id)
    if inscricao and documento.processo_pergunta_id:
        for resposta in inscricao.respostas:
            if resposta.processo_pergunta_id == documento.processo_pergunta_id:
                resposta.confirmado = aprovado
                resposta.origem_confirmacao = str(OrigemConfirmacao.MANUAL)
                resposta.confirmado_em = agora()
                resposta.confirmado_por = revisor
                break
        pontuacao.recalcular_inscricao(db, inscricao)

    db.flush()
    return documento


def validar_upload(nome: str, mime: str, tamanho: int) -> None:
    """Barra arquivo grande ou de tipo não suportado antes de gastar token."""
    if mime not in settings.upload_mimes:
        raise ValueError(
            f"tipo de arquivo não suportado: {mime}. "
            f"Aceitos: {', '.join(settings.upload_mimes)}"
        )
    if tamanho > settings.upload_max_bytes:
        limite_mb = settings.upload_max_bytes // (1024 * 1024)
        raise MemoryError(f"arquivo excede o limite de {limite_mb} MB")
    if not nome.strip():
        raise ValueError("nome de arquivo vazio")

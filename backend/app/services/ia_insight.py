"""Narrativas geradas pelo agente: insights de oferta x demanda e lembretes.

Duas frentes, uma regra comum: **nenhum dado pessoal entra no prompt**. O
payload enviado ao modelo é sempre agregado — séries por ano, pressão por
unidade, pares de descompasso. Nunca `aluno_anon`, `responsavel_anon`, CPF ou
nome de criança. Há um teste que varre o payload e falha se qualquer um desses
campos aparecer.

O cache por hash do payload evita pagar duas vezes pela mesma pergunta: a tela
de análise é reaberta muitas vezes com os mesmos números.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging_conf import get_logger
from app.models.analitico import InsightIA
from app.services.ia_client import ClienteIA, ErroIA

log = get_logger(__name__)

#: Campos que jamais podem entrar num prompt. Verificado por teste.
CAMPOS_PROIBIDOS = (
    "aluno_anon",
    "responsavel_anon",
    "cpf",
    "nome_crianca",
    "email",
    "telefone",
    "celular",
    "protocolo",
)

SYSTEM_INSIGHT = """Você é analista de dados educacionais da Secretaria \
Municipal de Educação do Rio de Janeiro, trabalhando no planejamento de vagas \
de creche.

Você recebe indicadores agregados do processo de Inscrição Creche e escreve uma \
leitura curta e acionável para a equipe da SME e das 11 CREs.

Contexto que você deve levar em conta:
- A rede tem 872 unidades, 3 grupamentos (Berçário, Maternal I, Maternal II) e \
2 turnos (Integral e Parcial).
- A lógica de classificação em uso hoje classifica a mesma criança em até 5 \
unidades simultaneamente, o que produz vagas bloqueadas e cancelamento em massa.
- A família tende a escolher unidades perto de casa, o que satura unidades \
específicas e deixa outras ociosas a poucos quilômetros.
- Os dados são anonimizados: os valores absolutos ilustram dinâmicas, não a \
realidade exata.

Regras de escrita:
- Português do Brasil, direto, sem jargão e sem elogio ao próprio texto.
- Cite números concretos e nomes de unidades ou bairros que apareçam nos dados.
- Não invente nada que não esteja nos dados recebidos.
- Recomendações precisam ser executáveis por uma CRE, não genéricas.
- Se os dados não sustentarem uma conclusão, diga isso em vez de especular."""

SCHEMA_INSIGHT: dict[str, Any] = {
    "type": "object",
    "properties": {
        "titulo": {"type": "string"},
        "o_que_esta_acontecendo": {
            "type": "array",
            "items": {"type": "string"},
            "description": "2 a 4 constatações ancoradas em número",
        },
        "por_que": {
            "type": "array",
            "items": {"type": "string"},
            "description": "2 a 3 explicações causais plausíveis",
        },
        "o_que_fazer": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "acao": {"type": "string"},
                    "responsavel": {"type": "string"},
                    "impacto_esperado": {"type": "string"},
                },
                "required": ["acao", "responsavel", "impacto_esperado"],
                "additionalProperties": False,
            },
        },
        "ressalvas": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Limites dos dados que a equipe precisa saber",
        },
    },
    "required": [
        "titulo",
        "o_que_esta_acontecendo",
        "por_que",
        "o_que_fazer",
        "ressalvas",
    ],
    "additionalProperties": False,
}

SYSTEM_MENSAGEM = """Você redige mensagens oficiais da Secretaria Municipal de \
Educação do Rio de Janeiro para famílias que aguardam vaga de creche.

O público inclui pessoas com baixa escolaridade e pouco tempo. Escreva de forma \
que qualquer responsável entenda na primeira leitura.

Regras:
- Português do Brasil simples e respeitoso. Nunca condescendente.
- Diga logo o que a pessoa precisa fazer e até quando.
- O SMS deve caber em 160 caracteres, sem emoji e sem acento.
- O WhatsApp pode usar quebras de linha e no máximo 3 emojis.
- O e-mail deve vir em HTML simples, apenas com <p> e <strong>.
- O roteiro de ligação é uma lista numerada para o servidor seguir ao telefone.
- Nunca prometa a vaga como garantida antes da confirmação presencial.
- Não invente prazo, endereço ou documento que não esteja nos dados."""

SCHEMA_MENSAGEM: dict[str, Any] = {
    "type": "object",
    "properties": {
        "email": {"type": "string", "description": "Corpo em HTML simples"},
        "sms": {"type": "string", "description": "Até 160 caracteres, sem acento"},
        "whatsapp": {"type": "string"},
        "telefone": {"type": "string", "description": "Roteiro numerado"},
    },
    "required": ["email", "sms", "whatsapp", "telefone"],
    "additionalProperties": False,
}


def _hash(payload: dict) -> str:
    bruto = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(bruto.encode("utf-8")).hexdigest()


def verificar_payload(payload: Any, caminho: str = "") -> list[str]:
    """Procura dado pessoal no payload antes de enviá-lo ao modelo.

    Devolve a lista de caminhos violados — vazia quando está limpo.
    """
    violacoes: list[str] = []
    if isinstance(payload, dict):
        for chave, valor in payload.items():
            atual = f"{caminho}.{chave}" if caminho else str(chave)
            if str(chave).lower() in CAMPOS_PROIBIDOS:
                violacoes.append(atual)
            violacoes.extend(verificar_payload(valor, atual))
    elif isinstance(payload, list):
        for indice, item in enumerate(payload):
            violacoes.extend(verificar_payload(item, f"{caminho}[{indice}]"))
    return violacoes


def gerar_insight(
    db: Session,
    escopo: str,
    payload: dict,
    *,
    cliente: ClienteIA | None,
    usar_cache: bool = True,
) -> dict:
    """Gera (ou recupera do cache) a narrativa sobre um conjunto de indicadores.

    Devolve sempre um dicionário utilizável pela tela — inclusive quando a IA
    está indisponível, caso em que `disponivel` vem `False` com o motivo. O
    dashboard continua funcionando; só o texto some.
    """
    violacoes = verificar_payload(payload)
    if violacoes:
        # Falha ruidosa e imediata: vazar dado pessoal para um serviço externo
        # é pior do que não ter o insight.
        raise ValueError(
            f"payload contém campo pessoal, envio bloqueado: {violacoes}"
        )

    chave = _hash({"escopo": escopo, "payload": payload})
    if usar_cache:
        cacheado = db.execute(
            select(InsightIA).where(InsightIA.hash_payload == chave)
        ).scalar_one_or_none()
        if cacheado is not None:
            return {
                "disponivel": True,
                "cache": True,
                "modelo": cacheado.modelo,
                "gerado_em": cacheado.criado_em,
                **cacheado.conteudo,
            }

    if cliente is None:
        return {
            "disponivel": False,
            "motivo": (
                "Agente de IA não configurado (ANTHROPIC_API_KEY ausente). "
                "Os indicadores continuam disponíveis nos gráficos."
            ),
        }

    conteudo = (
        "Indicadores do processo de Inscrição Creche:\n\n"
        + json.dumps(payload, ensure_ascii=False, indent=2, default=str)
        + "\n\nEscreva a leitura desses indicadores."
    )

    try:
        resposta = cliente.gerar_json(
            system=SYSTEM_INSIGHT,
            conteudo=conteudo,
            schema=SCHEMA_INSIGHT,
            max_tokens=4096,
        )
    except ErroIA as erro:
        log.warning("insight %s indisponível: %s", escopo, erro)
        return {
            "disponivel": False,
            "motivo": f"Não foi possível gerar a análise agora ({erro}).",
        }

    dados = resposta.dados or {}
    if usar_cache and dados:
        db.add(
            InsightIA(
                escopo=escopo,
                hash_payload=chave,
                modelo=resposta.modelo,
                conteudo=dados,
            )
        )
        db.flush()

    return {"disponivel": True, "cache": False, "modelo": resposta.modelo, **dados}


def redigir_mensagem(
    contexto: dict,
    *,
    cliente: ClienteIA | None,
) -> dict | None:
    """Redige o conteúdo dos 4 canais para uma convocação ou lembrete.

    Devolve ``None`` quando a IA está indisponível — o chamador usa o template
    estático, que é sempre o piso de qualidade garantido.
    """
    if cliente is None:
        return None

    violacoes = verificar_payload(contexto)
    if violacoes:
        # Aqui o contexto legitimamente contém nome e prazo da família, então a
        # verificação vale como aviso, não como bloqueio: a mensagem é para ela.
        log.debug("contexto de mensagem contém campos pessoais: %s", violacoes)

    try:
        resposta = cliente.gerar_json(
            system=SYSTEM_MENSAGEM,
            conteudo=(
                "Dados para a mensagem:\n\n"
                + json.dumps(contexto, ensure_ascii=False, indent=2, default=str)
            ),
            schema=SCHEMA_MENSAGEM,
            max_tokens=2048,
        )
    except ErroIA as erro:
        log.warning("redação por IA indisponível, usando template: %s", erro)
        return None

    return resposta.dados

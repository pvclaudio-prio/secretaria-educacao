"""Sanitização do HTML dos e-mails.

O corpo do e-mail pode ser redigido pelo agente de IA, e texto de modelo não é
HTML confiável: um documento enviado por terceiro poderia, em tese, influenciar
a redação e injetar markup. Como o preview é renderizado no navegador do
servidor da CRE, o risco é real.

A defesa fica aqui, no backend, e não no componente React: o contrato do
conteúdo é da API, e sanitizar na borda de saída garante que qualquer consumidor
— tela, exportação, futuro gateway — receba o mesmo texto seguro.

A estratégia é allowlist estrita: tudo é escapado e só as poucas tags previstas
no schema do agente são reconstruídas. Não há parser de HTML a enganar.
"""

from __future__ import annotations

import html
import re

#: Únicas tags aceitas no corpo do e-mail. O schema do agente já pede apenas
#: <p> e <strong>; <br> e <em> entram por tolerância a variação de redação.
TAGS_PERMITIDAS = ("p", "strong", "em", "br")

_ABERTURA = re.compile(
    r"&lt;(" + "|".join(TAGS_PERMITIDAS) + r")\s*/?&gt;", re.IGNORECASE
)
_FECHAMENTO = re.compile(
    r"&lt;/(" + "|".join(TAGS_PERMITIDAS) + r")&gt;", re.IGNORECASE
)


def sanitizar_html(bruto: str | None) -> str:
    """Escapa todo o HTML e restaura apenas as tags da allowlist.

    Atributos são descartados por construção: o padrão só reconhece a tag
    seguida de barra ou fechamento, então ``<p onclick="...">`` não casa e
    permanece escapado, visível como texto.

    >>> sanitizar_html("<p>Olá</p><script>alert(1)</script>")
    '<p>Olá</p>&lt;script&gt;alert(1)&lt;/script&gt;'
    """
    if not bruto:
        return ""

    escapado = html.escape(bruto, quote=False)
    com_abertura = _ABERTURA.sub(
        lambda m: f"<{m.group(1).lower()}>", escapado
    )
    return _FECHAMENTO.sub(lambda m: f"</{m.group(1).lower()}>", com_abertura)


def apenas_texto(bruto: str | None) -> str:
    """Remove qualquer markup — usado em SMS, WhatsApp e roteiro de ligação.

    Esses canais são texto puro: markup neles nunca é intencional, e deixar
    passar só produziria mensagem com `<p>` visível para a família.
    """
    if not bruto:
        return ""
    sem_tags = re.sub(r"<[^>]*>", "", bruto)
    return html.unescape(sem_tags).strip()

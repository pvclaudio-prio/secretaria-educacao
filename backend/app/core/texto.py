"""Normalização de texto e validação de documentos brasileiros.

A base da SME mistura acentuação, caixa e espaçamento entre as fontes — o mesmo
bairro aparece como "SAO CRISTOVAO", "São Cristóvão" e "SÃO CRISTÓVÃO". Toda
junção por texto passa por `normalizar` antes de comparar.
"""

from __future__ import annotations

import re
import unicodedata

_ESPACOS = re.compile(r"\s+")
_NAO_DIGITO = re.compile(r"\D")


def normalizar(valor: str | None) -> str:
    """Maiúsculas, sem acento, sem espaço duplicado.

    >>> normalizar("São Cristóvão ")
    'SAO CRISTOVAO'
    """
    if not valor:
        return ""
    texto = unicodedata.normalize("NFKD", str(valor))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return _ESPACOS.sub(" ", texto).strip().upper()


def so_digitos(valor: str | None) -> str:
    """Remove tudo que não for dígito (máscaras de CPF, CEP, telefone)."""
    if not valor:
        return ""
    return _NAO_DIGITO.sub("", str(valor))


def normalizar_codigo_unidade(valor: str | None) -> str:
    """Chave canônica de código de unidade escolar.

    A base traz dois formatos: 522 unidades públicas com 7 dígitos
    (``0101601``) e 350 unidades parceiras com 5 (``04041``). O catálogo
    geolocalizado grava o mesmo código sem os zeros à esquerda. Comparar sem
    normalizar perde 40% das unidades na junção.

    >>> normalizar_codigo_unidade("0101601")
    '101601'
    >>> normalizar_codigo_unidade("04041")
    '4041'
    """
    if valor is None:
        return ""
    bruto = str(valor).strip()
    if bruto.endswith(".0"):
        bruto = bruto[:-2]
    bruto = so_digitos(bruto) or bruto.strip()
    return bruto.lstrip("0") or "0"


def validar_cpf(valor: str | None) -> bool:
    """Valida CPF pelos dois dígitos verificadores.

    Rejeita também os CPFs de dígitos repetidos (``111.111.111-11``), que
    passam no cálculo mas nunca são emitidos.
    """
    cpf = so_digitos(valor)
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    for tamanho in (9, 10):
        soma = sum(int(cpf[i]) * (tamanho + 1 - i) for i in range(tamanho))
        digito = (soma * 10) % 11 % 10
        if digito != int(cpf[tamanho]):
            return False
    return True


def formatar_cpf(valor: str | None) -> str:
    """Aplica a máscara ###.###.###-##; devolve o original se não tiver 11 dígitos."""
    cpf = so_digitos(valor)
    if len(cpf) != 11:
        return valor or ""
    return f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}"


def normalizar_bairro_ibge(valor: str | None) -> tuple[str | None, str]:
    """Separa o código do nome nos bairros do arquivo de nascidos vivos.

    O arquivo grava ``001 SAUDE``; devolve ``("001", "SAUDE")``.
    """
    texto = normalizar(valor)
    if not texto:
        return None, ""
    partes = texto.split(" ", 1)
    if len(partes) == 2 and partes[0].isdigit():
        return partes[0], partes[1].strip()
    return None, texto

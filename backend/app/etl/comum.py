"""Utilitários compartilhados pelos carregadores.

As bases do hackathon vêm de origens diferentes e cada uma tem sua armadilha:
CSV sem cabeçalho, ausência gravada como a string ``NULL``, planilhas com
cabeçalho fora da primeira linha e acentuação corrompida nos nomes de coluna.
Nada aqui adivinha formato — tudo foi verificado contra os arquivos reais.
"""

from __future__ import annotations

import csv
import gzip
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from app.core.logging_conf import get_logger
from app.core.texto import normalizar

log = get_logger(__name__)

#: As bases usam ponto e vírgula e UTF-8 com BOM.
SEPARADOR = ";"
ENCODING = "utf-8-sig"

#: Ausência vem gravada como a string literal NULL, não como campo vazio.
NULOS = {"NULL", "null", "", "None", "nan", "NaN"}


def limpar(valor: Any) -> str | None:
    """Converte o valor bruto para texto ou ``None``."""
    if valor is None:
        return None
    texto = str(valor).strip()
    return None if texto in NULOS else texto


def como_int(valor: Any) -> int | None:
    texto = limpar(valor)
    if texto is None:
        return None
    try:
        return int(float(texto))
    except (TypeError, ValueError):
        return None


def como_float(valor: Any) -> float | None:
    texto = limpar(valor)
    if texto is None:
        return None
    try:
        return float(str(texto).replace(",", "."))
    except (TypeError, ValueError):
        return None


def abrir_csv(caminho: Path) -> Iterator[str]:
    """Abre CSV comum ou .gz de forma transparente.

    O `errors="replace"` protege contra bytes isolados corrompidos no meio de
    arquivos de centenas de MB: um caractere ilegível não pode derrubar a carga
    inteira, mas precisa aparecer no log.
    """
    if caminho.suffix == ".gz":
        with gzip.open(caminho, "rt", encoding=ENCODING, errors="replace") as f:
            yield from f
    else:
        with caminho.open("r", encoding=ENCODING, errors="replace") as f:
            yield from f


def ler_csv_dict(caminho: Path) -> Iterator[dict[str, str]]:
    """Itera um CSV com cabeçalho, linha a linha, sem carregar tudo na memória."""
    linhas = abrir_csv(caminho)
    yield from csv.DictReader(linhas, delimiter=SEPARADOR)


def ler_csv_sem_cabecalho(
    caminho: Path, nomes: list[str]
) -> Iterator[dict[str, str | None]]:
    """Itera um CSV que **começa direto no dado**.

    O ``04_UnidadesEscolaresComEndereco.csv`` não tem linha de cabeçalho. Lido
    com cabeçalho automático, a primeira unidade da rede vira nome de coluna e
    some da base.
    """
    linhas = abrir_csv(caminho)
    for campos in csv.reader(linhas, delimiter=SEPARADOR):
        if not campos:
            continue
        registro: dict[str, str | None] = {}
        for indice, nome in enumerate(nomes):
            registro[nome] = limpar(campos[indice]) if indice < len(campos) else None
        yield registro


def achar_coluna(
    colunas: list[Any], *candidatos: str, obrigatoria: bool = True
) -> Any | None:
    """Localiza uma coluna de planilha tolerando acento corrompido e caixa.

    As planilhas de oferta vêm com cabeçalhos como ``Designa\\xe7\\xe3o`` e
    ``Denomina��o``. Comparar por texto normalizado e por prefixo resolve sem
    precisar adivinhar o encoding de cada arquivo.
    """
    normalizadas = {normalizar(str(c)): c for c in colunas}
    for candidato in candidatos:
        alvo = normalizar(candidato)
        if alvo in normalizadas:
            return normalizadas[alvo]
    for candidato in candidatos:
        alvo = normalizar(candidato)
        for chave, original in normalizadas.items():
            if chave.startswith(alvo[:6]) and len(alvo) >= 4:
                return original
    if obrigatoria:
        raise KeyError(
            f"coluna não encontrada: {candidatos!r} — disponíveis: {list(colunas)!r}"
        )
    return None


class Contador:
    """Acumula estatísticas de uma carga para o relatório final do seed."""

    def __init__(self, nome: str) -> None:
        self.nome = nome
        self.lidos = 0
        self.inseridos = 0
        self.atualizados = 0
        self.ignorados = 0
        self.motivos: dict[str, int] = {}

    def ignorar(self, motivo: str) -> None:
        self.ignorados += 1
        self.motivos[motivo] = self.motivos.get(motivo, 0) + 1

    def resumo(self) -> dict[str, Any]:
        return {
            "fonte": self.nome,
            "lidos": self.lidos,
            "inseridos": self.inseridos,
            "atualizados": self.atualizados,
            "ignorados": self.ignorados,
            "motivos": self.motivos,
        }

    def registrar_log(self) -> None:
        log.info(
            "%s: %d lidos, %d inseridos, %d atualizados, %d ignorados %s",
            self.nome,
            self.lidos,
            self.inseridos,
            self.atualizados,
            self.ignorados,
            self.motivos or "",
        )

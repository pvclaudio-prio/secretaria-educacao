"""Calendário de dias úteis do município do Rio de Janeiro.

O prazo de confirmação de vaga da SME é contado em **dias úteis** (Resolução
SME 542/2025). Este módulo calcula os feriados nacionais e municipais — sem
depender de biblioteca externa nem de acesso à rede, para que o cálculo seja
idêntico em desenvolvimento, no CI e em produção.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache

# Feriados fixos: (mês, dia, nome).
_FIXOS: tuple[tuple[int, int, str], ...] = (
    (1, 1, "Confraternização Universal"),
    (1, 20, "São Sebastião (padroeiro do Rio)"),
    (4, 21, "Tiradentes"),
    (4, 23, "São Jorge"),
    (5, 1, "Dia do Trabalho"),
    (9, 7, "Independência"),
    (10, 12, "Nossa Senhora Aparecida"),
    (11, 2, "Finados"),
    (11, 15, "Proclamação da República"),
    (11, 20, "Consciência Negra"),
    (12, 25, "Natal"),
)

# Feriados móveis: deslocamento em dias a partir do Domingo de Páscoa.
_MOVEIS: tuple[tuple[int, str], ...] = (
    (-48, "Carnaval (segunda)"),
    (-47, "Carnaval (terça)"),
    (-2, "Sexta-feira Santa"),
    (60, "Corpus Christi"),
)


def pascoa(ano: int) -> date:
    """Domingo de Páscoa pelo algoritmo de Meeus/Jones/Butcher."""
    a = ano % 19
    b, c = divmod(ano, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    lo = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * lo) // 451
    mes, dia = divmod(h + lo - 7 * m + 114, 31)
    return date(ano, mes, dia + 1)


@lru_cache(maxsize=64)
def feriados_do_ano(ano: int) -> dict[date, str]:
    """Mapa data -> nome de todos os feriados do ano no município do Rio."""
    mapa: dict[date, str] = {date(ano, m, d): nome for m, d, nome in _FIXOS}
    dom = pascoa(ano)
    for delta, nome in _MOVEIS:
        mapa[dom + timedelta(days=delta)] = nome
    return mapa


def _como_data(valor: date | datetime) -> date:
    return valor.date() if isinstance(valor, datetime) else valor


def eh_feriado(valor: date | datetime) -> bool:
    d = _como_data(valor)
    return d in feriados_do_ano(d.year)


def eh_dia_util(valor: date | datetime) -> bool:
    """Segunda a sexta que não seja feriado."""
    d = _como_data(valor)
    return d.weekday() < 5 and not eh_feriado(d)


def somar_dias_uteis(inicio: date | datetime, dias: int) -> date:
    """Avança `dias` dias úteis a partir de `inicio`.

    O dia de partida não é contado: sexta-feira + 3 dias úteis = quarta-feira.
    """
    if dias < 0:
        raise ValueError("dias deve ser >= 0")
    atual = _como_data(inicio)
    restantes = dias
    while restantes > 0:
        atual += timedelta(days=1)
        if eh_dia_util(atual):
            restantes -= 1
    return atual


def dias_uteis_entre(inicio: date | datetime, fim: date | datetime) -> int:
    """Quantidade de dias úteis no intervalo (inicio, fim]."""
    a, b = _como_data(inicio), _como_data(fim)
    if b <= a:
        return 0
    total = 0
    atual = a
    while atual < b:
        atual += timedelta(days=1)
        if eh_dia_util(atual):
            total += 1
    return total


def proximo_dia_util(valor: date | datetime) -> date:
    """A própria data, se for dia útil; senão o próximo dia útil."""
    atual = _como_data(valor)
    while not eh_dia_util(atual):
        atual += timedelta(days=1)
    return atual

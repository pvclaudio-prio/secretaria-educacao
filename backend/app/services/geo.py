"""Geocodificação offline e cálculo de distância.

O ponto crítico do Eixo 2 é que a família escolhe as 5 unidades "sem qualquer
critério de distância ou território, o que resulta em opções inviáveis e,
consequentemente, em futuros cancelamentos". Para ordenar as opções por
distância é preciso uma coordenada do responsável — e a base anonimizada só
expõe bairro e CEP.

A solução não depende de rede: o centroide de cada bairro é derivado das 1.941
unidades escolares geolocalizadas do catálogo da SME, e o prefixo de CEP é
mapeado para bairro a partir dos endereços conhecidos. Precisão de bairro é
suficiente para ranquear opções e é o máximo que o dado anonimizado permite.
"""

from __future__ import annotations

from math import asin, cos, radians, sin, sqrt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.texto import normalizar, so_digitos
from app.models.rede import BairroCentroide, CepBairro

#: Bounding box do município do Rio de Janeiro (WGS84).
BBOX_RIO = (-23.10, -22.70, -43.80, -43.09)

RAIO_TERRA_KM = 6371.0088


def dentro_do_rio(lat: float | None, lon: float | None) -> bool:
    """A coordenada cai dentro do bounding box do município?"""
    if lat is None or lon is None:
        return False
    lat_min, lat_max, lon_min, lon_max = BBOX_RIO
    return lat_min <= lat <= lat_max and lon_min <= lon <= lon_max


def haversine_km(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> float:
    """Distância em quilômetros entre dois pontos sobre a esfera terrestre."""
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = (
        sin(dlat / 2) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    )
    return 2 * RAIO_TERRA_KM * asin(sqrt(a))


def distancia_opcional(
    lat1: float | None,
    lon1: float | None,
    lat2: float | None,
    lon2: float | None,
) -> float | None:
    """Haversine tolerante a coordenada ausente — devolve ``None`` em vez de falhar."""
    if None in (lat1, lon1, lat2, lon2):
        return None
    return haversine_km(lat1, lon1, lat2, lon2)  # type: ignore[arg-type]


class Geocodificador:
    """Resolve bairro e coordenada a partir de CEP ou nome de bairro.

    Carrega as tabelas de referência uma vez por instância; use uma instância
    por requisição ou por lote de processamento.
    """

    def __init__(self, db: Session) -> None:
        self._db = db
        self._centroides: dict[str, BairroCentroide] | None = None
        self._ceps: dict[str, str] | None = None

    @property
    def centroides(self) -> dict[str, BairroCentroide]:
        if self._centroides is None:
            self._centroides = {
                c.bairro_norm: c
                for c in self._db.execute(select(BairroCentroide)).scalars()
            }
        return self._centroides

    @property
    def ceps(self) -> dict[str, str]:
        if self._ceps is None:
            self._ceps = {
                c.prefixo: c.bairro_norm
                for c in self._db.execute(select(CepBairro)).scalars()
            }
        return self._ceps

    def bairro_por_cep(self, cep: str | None) -> str | None:
        """Bairro normalizado a partir do CEP, do prefixo mais específico ao mais amplo.

        Testa prefixos de 8, 7, 6 e 5 dígitos — o CEP do Rio começa com ``2``
        e os primeiros 5 dígitos já delimitam uma região.
        """
        digitos = so_digitos(cep)
        if len(digitos) < 5:
            return None
        for tamanho in (8, 7, 6, 5):
            if len(digitos) >= tamanho:
                achado = self.ceps.get(digitos[:tamanho])
                if achado:
                    return achado
        return None

    def coordenada_do_bairro(
        self, bairro: str | None
    ) -> tuple[float, float] | None:
        """Centroide do bairro informado."""
        chave = normalizar(bairro)
        if not chave:
            return None
        centro = self.centroides.get(chave)
        if centro is None:
            return None
        return centro.lat, centro.lon

    def localizar(
        self, cep: str | None = None, bairro: str | None = None
    ) -> tuple[float | None, float | None, str | None, str | None]:
        """Resolve (lat, lon, bairro_norm, origem).

        Prioriza o bairro informado explicitamente; se ele não for reconhecido,
        cai para o bairro derivado do CEP. A origem registrada permite auditar
        de onde veio cada coordenada.
        """
        chave = normalizar(bairro)
        origem = "BAIRRO_INFORMADO"

        if chave not in self.centroides:
            derivado = self.bairro_por_cep(cep)
            if derivado:
                chave, origem = derivado, "CEP"

        centro = self.centroides.get(chave)
        if centro is None:
            return None, None, chave or None, None
        return centro.lat, centro.lon, chave, origem

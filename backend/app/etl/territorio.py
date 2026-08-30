"""Camadas territoriais: microáreas, centroides de bairro, CEP e nascidos vivos.

Aqui nasce a geocodificação offline. A base anonimizada só expõe bairro e CEP
do responsável — nunca logradouro. Em vez de depender de um serviço externo de
geocodificação (que quebraria o CI e pode estar bloqueado na rede corporativa),
o centroide de cada bairro é **derivado das próprias unidades escolares
geolocalizadas**: a mediana das coordenadas das escolas de um bairro é uma
aproximação suficiente para ordenar as 5 opções por distância.

Também carrega os nascidos vivos por bairro e ano, que são a variável que a SME
pede na apresentação para "antecipar o comportamento futuro da demanda".
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.logging_conf import get_logger
from app.core.texto import (
    normalizar,
    normalizar_bairro_ibge,
    so_digitos,
)
from app.etl.comum import Contador, como_int
from app.models.analitico import HistoricoInscricao
from app.models.rede import (
    BairroCentroide,
    CepBairro,
    Microarea,
    NascidosVivos,
    Unidade,
)

log = get_logger(__name__)


def carregar_microareas(db: Session, dados_dir: Path) -> Contador:
    """Converte o shapefile das microáreas da SME para GeoJSON em WGS84.

    São 233 polígonos. Servem como camada base do mapa, o que permite mostrar
    o município do Rio sem depender de tiles externos.
    """
    contador = Contador("microarea")
    pasta = dados_dir / "Microáreas_SME_revisãoIPP"
    caminho = pasta / "Microareas_SME_revisao.shp"
    if not caminho.exists():
        log.warning("shapefile de microáreas não encontrado em %s", caminho)
        return contador

    if db.execute(select(Microarea.id).limit(1)).scalar_one_or_none() is not None:
        log.info("microáreas já carregadas — pulando")
        return contador

    import shapefile  # pyshp
    from pyproj import CRS, Transformer

    prj = pasta / "Microareas_SME_revisao.prj"
    transformador = None
    if prj.exists():
        origem = CRS.from_wkt(prj.read_text(encoding="latin-1"))
        if origem.to_epsg() != 4326:
            transformador = Transformer.from_crs(origem, CRS.from_epsg(4326), always_xy=True)

    def reprojetar(coordenadas):
        if transformador is None:
            return [[round(x, 6), round(y, 6)] for x, y in coordenadas]
        return [
            [round(lon, 6), round(lat, 6)]
            for lon, lat in (transformador.transform(x, y) for x, y in coordenadas)
        ]

    leitor = shapefile.Reader(str(caminho), encoding="latin-1")
    campos = [c[0] for c in leitor.fields[1:]]

    for registro in leitor.shapeRecords():
        contador.lidos += 1
        atributos = dict(zip(campos, registro.record, strict=False))
        forma = registro.shape
        partes = list(forma.parts) + [len(forma.points)]
        aneis = [
            reprojetar(forma.points[partes[i] : partes[i + 1]])
            for i in range(len(partes) - 1)
        ]
        aneis = [anel for anel in aneis if len(anel) >= 4]
        if not aneis:
            contador.ignorar("geometria_vazia")
            continue

        geometria = (
            {"type": "Polygon", "coordinates": aneis}
            if len(aneis) == 1
            else {"type": "MultiPolygon", "coordinates": [[anel] for anel in aneis]}
        )
        db.add(
            Microarea(
                objectid=como_int(atributos.get("objectid")),
                cod_territorio=str(atributos.get("cod_territ") or "").strip() or None,
                cre_numero=como_int(atributos.get("cre")),
                geometria=geometria,
            )
        )
        contador.inseridos += 1

    db.flush()
    contador.registrar_log()
    return contador


def calcular_centroides(db: Session) -> Contador:
    """Deriva o centroide de cada bairro a partir das unidades geolocalizadas.

    Usa a mediana das coordenadas, não a média: um bairro extenso com uma
    escola isolada na ponta puxaria a média para longe do miolo, enquanto a
    mediana é robusta a esse tipo de ponto extremo.
    """
    contador = Contador("bairro_centroide")
    db.execute(delete(BairroCentroide))

    pontos: dict[str, list[tuple[float, float, str]]] = defaultdict(list)
    unidades = db.execute(
        select(Unidade).where(
            Unidade.lat.is_not(None),
            Unidade.lon.is_not(None),
            Unidade.bairro.is_not(None),
        )
    ).scalars()

    for unidade in unidades:
        contador.lidos += 1
        chave = normalizar(unidade.bairro)
        if chave:
            pontos[chave].append((unidade.lat, unidade.lon, unidade.bairro))

    def mediana(valores: list[float]) -> float:
        ordenados = sorted(valores)
        meio = len(ordenados) // 2
        if len(ordenados) % 2:
            return ordenados[meio]
        return (ordenados[meio - 1] + ordenados[meio]) / 2

    for chave, coordenadas in pontos.items():
        db.add(
            BairroCentroide(
                bairro_norm=chave,
                bairro=coordenadas[0][2],
                lat=mediana([c[0] for c in coordenadas]),
                lon=mediana([c[1] for c in coordenadas]),
                fonte="MEDIANA_UNIDADES",
                n_referencias=len(coordenadas),
            )
        )
        contador.inseridos += 1

    db.flush()
    contador.registrar_log()
    return contador


def calcular_cep_bairro(db: Session, dados_dir: Path) -> Contador:
    """Monta a tabela prefixo de CEP -> bairro.

    Combina duas fontes: o CEP das unidades escolares e o CEP do responsável na
    base histórica, que traz 837 mil pares CEP/bairro reais. Para cada prefixo
    grava o bairro **mais frequente**, o que absorve erros de digitação
    isolados sem precisar de uma base oficial de CEP.
    """
    contador = Contador("cep_bairro")
    db.execute(delete(CepBairro))

    votos: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    for unidade in db.execute(
        select(Unidade).where(Unidade.cep.is_not(None), Unidade.bairro.is_not(None))
    ).scalars():
        contador.lidos += 1
        digitos = so_digitos(unidade.cep)
        chave = normalizar(unidade.bairro)
        if len(digitos) >= 5 and chave:
            votos[digitos[:5]][chave] += 1
            if len(digitos) >= 8:
                votos[digitos[:8]][chave] += 1

    # A base histórica é a fonte mais rica: 837 mil endereços de responsáveis.
    pares = db.execute(
        select(HistoricoInscricao.cep, HistoricoInscricao.bairro_norm)
        .where(
            HistoricoInscricao.cep.is_not(None),
            HistoricoInscricao.bairro_norm.is_not(None),
        )
        .distinct()
    )
    for cep, bairro_norm in pares:
        contador.lidos += 1
        digitos = so_digitos(cep)
        if len(digitos) >= 5 and bairro_norm:
            votos[digitos[:5]][bairro_norm] += 1
            if len(digitos) >= 8:
                votos[digitos[:8]][bairro_norm] += 1

    for prefixo, contagem in votos.items():
        bairro, quantidade = max(contagem.items(), key=lambda item: item[1])
        db.add(
            CepBairro(prefixo=prefixo, bairro_norm=bairro, n_referencias=quantidade)
        )
        contador.inseridos += 1

    db.flush()
    contador.registrar_log()
    return contador


def carregar_nascidos_vivos(db: Session, dados_dir: Path) -> Contador:
    """Carrega nascimentos por bairro de residência e ano (2016-2026).

    A planilha vem do TabNet: as três primeiras linhas são cabeçalho textual, a
    quarta traz os anos e os bairros aparecem como ``001 SAUDE``. As linhas de
    total e de bairro ignorado são descartadas.
    """
    contador = Contador("nascidos_vivos")
    caminho = dados_dir / "NascidosvivosRJ.xlsx"
    if not caminho.exists():
        log.warning("nascidos vivos não encontrado em %s", caminho)
        return contador

    if db.execute(select(NascidosVivos.id).limit(1)).scalar_one_or_none() is not None:
        log.info("nascidos vivos já carregados — pulando")
        return contador

    bruto = pd.read_excel(caminho, header=None)
    linha_cabecalho = None
    for indice in range(min(12, len(bruto))):
        primeiro = str(bruto.iloc[indice, 0] or "")
        if normalizar(primeiro).startswith("BAIRRO"):
            linha_cabecalho = indice
            break
    if linha_cabecalho is None:
        log.warning("cabeçalho de nascidos vivos não localizado")
        return contador

    anos: dict[int, int] = {}
    for coluna in range(1, bruto.shape[1]):
        valor = como_int(bruto.iloc[linha_cabecalho, coluna])
        if valor and 1990 <= valor <= 2100:
            anos[coluna] = valor

    for indice in range(linha_cabecalho + 1, len(bruto)):
        rotulo = bruto.iloc[indice, 0]
        codigo, nome = normalizar_bairro_ibge(rotulo)
        if not nome or nome.startswith("TOTAL") or "IGNORADO" in nome:
            contador.ignorar("linha_nao_bairro")
            continue
        contador.lidos += 1
        for coluna, ano in anos.items():
            quantidade = como_int(bruto.iloc[indice, coluna])
            if quantidade is None:
                continue
            db.add(
                NascidosVivos(
                    codigo_bairro=codigo,
                    bairro_norm=nome,
                    bairro=nome,
                    ano=ano,
                    quantidade=quantidade,
                )
            )
            contador.inseridos += 1

    db.flush()
    contador.registrar_log()
    return contador

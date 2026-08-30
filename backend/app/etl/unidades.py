"""Carga da rede física: CREs, unidades escolares e ofertas de vaga.

Duas fontes se complementam:

* ``Unidades_Unificadas_com_Localizacao.xlsx`` — 1.941 unidades com latitude,
  longitude, CRE e microárea, sem nenhum nulo de coordenada. É a **fonte
  primária** de geolocalização e a única que permite o mapa e o cálculo de
  distância.
* ``04_UnidadesEscolaresComEndereco.csv`` — 2.188 unidades com endereço
  completo. Complementa logradouro, número, bairro e CEP. Não tem cabeçalho e
  traz 21 códigos gravados como ``NULL``.

As duas se juntam pelo código normalizado, porque a rede usa dois formatos:
7 dígitos para as 522 unidades públicas e 5 para as 350 parceiras.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging_conf import get_logger
from app.core.texto import normalizar, normalizar_codigo_unidade
from app.etl.comum import Contador, achar_coluna, como_float, como_int, ler_csv_sem_cabecalho, limpar
from app.models.enums import TipoGestao
from app.models.rede import CRE, Unidade
from app.services.geo import dentro_do_rio

log = get_logger(__name__)

#: Colunas do CSV sem cabeçalho, na ordem em que aparecem no arquivo.
COLUNAS_QUERY_D = [
    "seq",
    "esc_codigo",
    "nome",
    "tipo",
    "logradouro",
    "numero",
    "complemento",
    "bairro",
    "cep",
]

#: Nome oficial das 11 Coordenadorias Regionais de Educação.
CRES = {
    1: "1ª CRE — Centro / Zona Portuária",
    2: "2ª CRE — Zona Sul / Tijuca",
    3: "3ª CRE — Méier / Grande Tijuca",
    4: "4ª CRE — Ilha do Governador / Penha",
    5: "5ª CRE — Irajá / Vicente de Carvalho",
    6: "6ª CRE — Madureira / Pavuna",
    7: "7ª CRE — Barra / Jacarepaguá",
    8: "8ª CRE — Bangu / Realengo",
    9: "9ª CRE — Campo Grande",
    10: "10ª CRE — Santa Cruz / Guaratiba",
    11: "11ª CRE — Anchieta / Ricardo de Albuquerque",
}

#: Tipos de unidade que caracterizam gestão conveniada ou em parceria.
TIPOS_PARCERIA = {"CRECHE PARCEIRA", "CC", "CONVENIADA"}


def classificar_gestao(tipo: str | None, codigo: str) -> str:
    """Deduz o tipo de gestão a partir do tipo da unidade e do formato do código.

    As unidades parceiras usam código de 5 dígitos e aparecem no catálogo como
    "Creche Parceira" ou com o prefixo CC no nome — os dois sinais concordam na
    base, e o formato do código funciona como desempate.
    """
    marca = normalizar(tipo)
    if marca and any(chave in marca for chave in TIPOS_PARCERIA):
        return str(TipoGestao.PARCERIA)
    if len(codigo.strip()) <= 5:
        return str(TipoGestao.CONVENIADA)
    return str(TipoGestao.DIRETA)


def carregar_cres(db: Session) -> Contador:
    """Cria as 11 coordenadorias, de forma idempotente."""
    contador = Contador("cre")
    existentes = {c.numero for c in db.execute(select(CRE)).scalars()}
    for numero, nome in CRES.items():
        contador.lidos += 1
        if numero in existentes:
            contador.atualizados += 1
            continue
        db.add(CRE(numero=numero, nome=nome))
        contador.inseridos += 1
    db.flush()
    contador.registrar_log()
    return contador


def carregar_unidades(db: Session, dados_dir: Path) -> Contador:
    """Carrega as unidades, priorizando o catálogo geolocalizado."""
    contador = Contador("unidade")
    cre_por_numero = {
        c.numero: c.id for c in db.execute(select(CRE)).scalars()
    }
    existentes: dict[str, Unidade] = {
        u.codigo_norm: u for u in db.execute(select(Unidade)).scalars()
    }

    # --- Fonte primária: catálogo com latitude e longitude -------------------
    caminho_geo = (
        dados_dir / "OferecimentosEvagas" / "Unidades_Unificadas_com_Localizacao.xlsx"
    )
    if caminho_geo.exists():
        planilha = pd.read_excel(caminho_geo, sheet_name="Unidades_Unificadas")
        col_designacao = achar_coluna(planilha.columns, "DESIGNACAO", "DESIGNAÇÃO")
        col_cre = achar_coluna(planilha.columns, "CRE")
        col_micro = achar_coluna(planilha.columns, "microárea", "microarea", obrigatoria=False)
        col_nome = achar_coluna(planilha.columns, "DENOMINACAO", "DENOMINAÇÃO")
        col_rua = achar_coluna(planilha.columns, "RUA", obrigatoria=False)
        col_bairro = achar_coluna(planilha.columns, "BAIRRO")
        col_lat = achar_coluna(planilha.columns, "LATITUDE")
        col_lon = achar_coluna(planilha.columns, "LONGITUDE")
        col_tipo = achar_coluna(planilha.columns, "Tipo", obrigatoria=False)

        for _, linha in planilha.iterrows():
            contador.lidos += 1
            codigo = limpar(linha[col_designacao])
            if not codigo:
                contador.ignorar("designacao_nula")
                continue
            codigo = str(codigo).split(".")[0]
            chave = normalizar_codigo_unidade(codigo)
            if not chave or chave == "0":
                contador.ignorar("codigo_invalido")
                continue

            lat = como_float(linha[col_lat])
            lon = como_float(linha[col_lon])
            if not dentro_do_rio(lat, lon):
                # Fora do município: mantém a unidade, descarta a coordenada.
                contador.ignorar("coordenada_fora_do_rio")
                lat = lon = None

            tipo = limpar(linha[col_tipo]) if col_tipo is not None else None
            unidade = existentes.get(chave)
            if unidade is None:
                unidade = Unidade(codigo=codigo, codigo_norm=chave)
                db.add(unidade)
                existentes[chave] = unidade
                contador.inseridos += 1
            else:
                contador.atualizados += 1

            unidade.nome = str(limpar(linha[col_nome]) or unidade.nome or codigo)
            unidade.tipo = tipo
            unidade.tipo_gestao = classificar_gestao(tipo, codigo)
            numero_cre = como_int(linha[col_cre])
            unidade.cre_id = cre_por_numero.get(numero_cre) if numero_cre else None
            if col_micro is not None:
                unidade.microarea = limpar(linha[col_micro])
            if col_rua is not None:
                unidade.logradouro = limpar(linha[col_rua])
            unidade.bairro = limpar(linha[col_bairro])
            unidade.lat, unidade.lon = lat, lon
            unidade.origem_geo = "CATALOGO_SME" if lat is not None else None
        db.flush()
    else:
        log.warning("catálogo geolocalizado não encontrado em %s", caminho_geo)

    # --- Fonte complementar: endereço detalhado -----------------------------
    caminho_end = (
        dados_dir
        / "Bases IC_ ClassificadoseFila"
        / "04_UnidadesEscolaresComEndereco.csv"
    )
    if caminho_end.exists():
        for registro in ler_csv_sem_cabecalho(caminho_end, COLUNAS_QUERY_D):
            contador.lidos += 1
            codigo = registro["esc_codigo"]
            if not codigo:
                # 21 linhas do arquivo trazem o código como NULL.
                contador.ignorar("esc_codigo_nulo")
                continue
            chave = normalizar_codigo_unidade(codigo)
            unidade = existentes.get(chave)
            if unidade is None:
                unidade = Unidade(
                    codigo=codigo,
                    codigo_norm=chave,
                    nome=registro["nome"] or codigo,
                    tipo_gestao=classificar_gestao(registro["tipo"], codigo),
                )
                db.add(unidade)
                existentes[chave] = unidade
                contador.inseridos += 1
            else:
                contador.atualizados += 1

            # Só preenche o que ainda estiver vazio: o catálogo geo tem prioridade.
            unidade.logradouro = unidade.logradouro or registro["logradouro"]
            unidade.numero = unidade.numero or registro["numero"]
            unidade.complemento = unidade.complemento or registro["complemento"]
            unidade.bairro = unidade.bairro or registro["bairro"]
            unidade.cep = unidade.cep or registro["cep"]
        db.flush()
    else:
        log.warning("catálogo de endereços não encontrado em %s", caminho_end)

    contador.registrar_log()
    return contador

"""Carga da base histórica de 2021 a 2025 (Queries A e B).

Volume que exige cuidado: a Query A tem 837.179 linhas e a Query B tem
4.357.119. A Query A entra íntegra, porque é a matéria-prima de toda a análise
territorial e do diagnóstico de identidade. A Query B é **agregada por
inscrição** antes de gravar: as 4,3 milhões de linhas do formato longo viram
~343 mil registros com as respostas em JSONB e a pontuação já aplicada pela
régua daquele ano.

Duas decisões de engenharia sustentam o tempo de carga:

* ``COPY`` do psycopg em vez de ``INSERT``, o que reduz a carga da Query A de
  dezenas de minutos para poucos minutos;
* leitura em fluxo, nunca ``read_csv`` inteiro — carregar a Query B na memória
  exigiria vários gigabytes de RAM.
"""

from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.logging_conf import get_logger
from app.core.texto import normalizar, normalizar_codigo_unidade
from app.etl.comum import Contador, abrir_csv, como_int, limpar
from app.models.analitico import HistoricoInscricao, HistoricoResposta
from app.models.processo import Processo, ProcessoPergunta

log = get_logger(__name__)

LOTE_COPY = 50_000


def _copiar(db: Session, tabela: str, colunas: list[str], buffer: io.StringIO) -> None:
    """Envia um buffer CSV ao Postgres via COPY."""
    buffer.seek(0)
    conexao = db.connection().connection
    with conexao.cursor() as cursor:
        with cursor.copy(
            f"COPY {tabela} ({', '.join(colunas)}) FROM STDIN WITH (FORMAT CSV)"
        ) as copia:
            while dados := buffer.read(1 << 20):
                copia.write(dados)


def carregar_query_a(db: Session, dados_dir: Path) -> Contador:
    """Carrega as 837.179 opções de creche escolhidas."""
    contador = Contador("historico_inscricao")
    caminho = (
        dados_dir / "Bases IC_ ClassificadoseFila" / "01_QueryA_InscricoesPorAno.csv.gz"
    )
    if not caminho.exists():
        log.warning("Query A não encontrada em %s", caminho)
        return contador

    ja_carregado = db.execute(
        select(text("count(*)")).select_from(HistoricoInscricao.__table__)
    ).scalar_one()
    if ja_carregado:
        log.info("Query A já carregada (%d linhas) — pulando", ja_carregado)
        contador.atualizados = ja_carregado
        return contador

    colunas = [
        "ano",
        "prm_id",
        "plm_id",
        "ipl_id",
        "opcao",
        "unidade",
        "unidade_norm",
        "nome_unidade",
        "grupamento",
        "horario",
        "data_criacao",
        "aluno_anon",
        "sexo_crianca",
        "nascimento_anomes",
        "responsavel_anon",
        "cep",
        "bairro",
        "bairro_norm",
        "situacao",
    ]

    buffer = io.StringIO()
    escritor = csv.writer(buffer)
    pendentes = 0

    for linha in csv.DictReader(abrir_csv(caminho), delimiter=";"):
        contador.lidos += 1
        unidade = (limpar(linha.get("unidade")) or "").strip()
        if not unidade:
            contador.ignorar("unidade_nula")
            continue
        bairro = limpar(linha.get("bairro"))
        escritor.writerow(
            [
                como_int(linha.get("ano")),
                como_int(linha.get("prm_id")),
                como_int(linha.get("plm_id")),
                como_int(linha.get("ipl_id")),
                como_int(linha.get("opcao")),
                unidade,
                normalizar_codigo_unidade(unidade),
                limpar(linha.get("nome_unidade")),
                (limpar(linha.get("grupamento")) or "").strip() or None,
                limpar(linha.get("horario")),
                limpar(linha.get("data_criacao")),
                limpar(linha.get("aluno_anon")),
                limpar(linha.get("sexo_crianca")),
                limpar(linha.get("nascimento_aluno_anomes")),
                limpar(linha.get("responsavel_anon")),
                limpar(linha.get("CEP")),
                bairro,
                normalizar(bairro) or None,
                limpar(linha.get("situacao")),
            ]
        )
        contador.inseridos += 1
        pendentes += 1

        if pendentes >= LOTE_COPY:
            _copiar(db, "historico_inscricao", colunas, buffer)
            buffer = io.StringIO()
            escritor = csv.writer(buffer)
            pendentes = 0
            log.info("Query A: %d linhas carregadas", contador.inseridos)

    if pendentes:
        _copiar(db, "historico_inscricao", colunas, buffer)

    db.commit()
    contador.registrar_log()
    return contador


def _regua_por_ano(db: Session) -> dict[int, dict[int, tuple[int, str, bool]]]:
    """Mapa ano -> ich_perg_id -> (pontuação, texto, é critério de desempate).

    A chave é o ``ich_perg_id`` porque é ele que a Query B grava; o mesmo
    conceito muda de identificador a cada ano.
    """
    regua: dict[int, dict[int, tuple[int, str, bool]]] = defaultdict(dict)
    consulta = (
        select(
            Processo.ano,
            ProcessoPergunta.ich_perg_id,
            ProcessoPergunta.pontuacao,
            ProcessoPergunta.texto,
            ProcessoPergunta.is_criterio_desempate,
        )
        .join(Processo, Processo.id == ProcessoPergunta.processo_id)
    )
    for ano, ich_perg_id, pontuacao, texto, criterio in db.execute(consulta):
        regua[ano][ich_perg_id] = (pontuacao, texto, criterio)
    return regua


def carregar_query_b(db: Session, dados_dir: Path) -> Contador:
    """Agrega as 4,3 milhões de respostas em ~343 mil inscrições.

    O arquivo vem ordenado por pergunta, não por inscrição, então a agregação
    precisa de um dicionário em memória. Ele guarda apenas os contadores e o
    JSON compacto por inscrição — algumas centenas de MB no pior caso, contra
    os vários gigabytes que a leitura ingênua exigiria.
    """
    contador = Contador("historico_resposta")
    caminho = (
        dados_dir
        / "Bases IC_ ClassificadoseFila"
        / "02_QueryB_RespostasSocioEconomicas.csv.gz"
    )
    if not caminho.exists():
        log.warning("Query B não encontrada em %s", caminho)
        return contador

    ja_carregado = db.execute(
        select(text("count(*)")).select_from(HistoricoResposta.__table__)
    ).scalar_one()
    if ja_carregado:
        log.info("Query B já carregada (%d linhas) — pulando", ja_carregado)
        contador.atualizados = ja_carregado
        return contador

    regua = _regua_por_ano(db)
    agregado: dict[tuple[int, int, int, int], dict] = {}

    for linha in csv.DictReader(abrir_csv(caminho), delimiter=";"):
        contador.lidos += 1
        ano = como_int(linha.get("ano"))
        prm = como_int(linha.get("prm_id"))
        plm = como_int(linha.get("plm_id"))
        ipl = como_int(linha.get("ipl_id"))
        perg = como_int(linha.get("ich_perg_id"))
        if None in (ano, prm, plm, ipl, perg):
            contador.ignorar("chave_incompleta")
            continue

        sim = (limpar(linha.get("resposta")) or "").strip().lower() == "sim"
        confirmado = (limpar(linha.get("confirmado")) or "").strip().lower() == "sim"

        chave = (ano, prm, plm, ipl)
        registro = agregado.get(chave)
        if registro is None:
            registro = {
                "respostas": {},
                "n_sim": 0,
                "n_confirmadas": 0,
                "pontuacao": 0,
                "pontuacao_confirmada": 0,
            }
            agregado[chave] = registro

        peso, _texto, _criterio = regua.get(ano, {}).get(perg, (0, "", False))
        registro["respostas"][str(perg)] = {"s": sim, "c": confirmado, "p": peso}
        if sim:
            registro["n_sim"] += 1
            registro["pontuacao"] += peso
            if confirmado:
                registro["n_confirmadas"] += 1
                registro["pontuacao_confirmada"] += peso

        if contador.lidos % 1_000_000 == 0:
            log.info(
                "Query B: %d linhas lidas, %d inscrições agregadas",
                contador.lidos,
                len(agregado),
            )

    colunas = [
        "ano",
        "prm_id",
        "plm_id",
        "ipl_id",
        "respostas",
        "n_sim",
        "n_confirmadas",
        "pontuacao",
        "pontuacao_confirmada",
    ]
    buffer = io.StringIO()
    escritor = csv.writer(buffer)
    pendentes = 0

    for (ano, prm, plm, ipl), registro in agregado.items():
        escritor.writerow(
            [
                ano,
                prm,
                plm,
                ipl,
                json.dumps(registro["respostas"], separators=(",", ":")),
                registro["n_sim"],
                registro["n_confirmadas"],
                registro["pontuacao"],
                registro["pontuacao_confirmada"],
            ]
        )
        contador.inseridos += 1
        pendentes += 1
        if pendentes >= LOTE_COPY:
            _copiar(db, "historico_resposta", colunas, buffer)
            buffer = io.StringIO()
            escritor = csv.writer(buffer)
            pendentes = 0

    if pendentes:
        _copiar(db, "historico_resposta", colunas, buffer)

    db.commit()
    contador.registrar_log()
    return contador

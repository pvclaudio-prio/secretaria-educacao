"""Regras de negócio da inscrição.

O ponto crítico que este módulo corrige está no Eixo 2: *"o ponto crítico do
fluxo está na escolha das 5 unidades pelo responsável, feita sem qualquer
critério de distância ou território, o que resulta em opções inviáveis e,
consequentemente, em futuros cancelamentos."*

Aqui a busca de unidades só devolve o que tem vaga no grupamento e turno certos
e vem **ordenada por distância** ao endereço do responsável, com aviso quando a
opção fica longe. A medição sobre 2025 mostra que a família já escolhe perto —
mediana de 1,36 km — então ordenar por distância acompanha o comportamento real
em vez de impor uma restrição artificial.
"""

from __future__ import annotations

import math
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.texto import normalizar, so_digitos, validar_cpf
from app.models.enums import (
    DEFASAGEM_GRUPAMENTO,
    Ator,
    Grupamento,
    SituacaoOpcao,
    TipoInteracao,
    Turno,
)
from app.models.inscricao import (
    Dependente,
    Inscricao,
    InscricaoOpcao,
    InscricaoResposta,
    OpcaoEvento,
    Responsavel,
)
from app.models.processo import Processo, ProcessoPergunta
from app.models.rede import Oferta, Unidade
from app.services import eventos, pontuacao
from app.services.geo import Geocodificador, distancia_opcional
from app.services.identidade import resolver_chave

#: Data de corte da idade, como no calendário da SME.
MES_CORTE, DIA_CORTE = 3, 31


class RegraNegocio(ValueError):
    """Violação de regra de negócio, traduzida em 4xx pela API."""


def idade_em(nascimento: date, referencia: date) -> int:
    """Idade completa na data de referência."""
    anos = referencia.year - nascimento.year
    if (referencia.month, referencia.day) < (nascimento.month, nascimento.day):
        anos -= 1
    return anos


def grupamento_por_idade(nascimento: date, ano_processo: int) -> str:
    """Grupamento pela idade em 31/03 do ano do processo.

    Berçário atende quem tem 0 ano completo na data de corte, Maternal I quem
    tem 1 e Maternal II quem tem 2. Fora dessa faixa a criança não é público de
    creche — o erro é explícito, e não uma escolha silenciosa de grupamento.
    """
    corte = date(ano_processo, MES_CORTE, DIA_CORTE)
    idade = idade_em(nascimento, corte)
    faixas = {0: Grupamento.BERCARIO, 1: Grupamento.MATERNAL_I, 2: Grupamento.MATERNAL_II}
    grupamento = faixas.get(idade)
    if grupamento is None:
        raise RegraNegocio(
            f"criança com {idade} ano(s) completos em {corte:%d/%m/%Y} está fora "
            f"da faixa de creche (0 a 2 anos na data de corte)"
        )
    return str(grupamento)


def gerar_protocolo(db: Session, processo: Processo) -> str:
    """Protocolo único e legível: SME-<ano>-<sequencial>-<verificador>."""
    sequencial = (
        db.execute(
            select(func.count()).select_from(Inscricao).where(
                Inscricao.processo_id == processo.id
            )
        ).scalar_one()
        + 1
    )
    for _ in range(50):
        sufixo = secrets.randbelow(10_000)
        protocolo = f"SME-{processo.ano}-{sequencial:06d}-{sufixo:04d}"
        existe = db.execute(
            select(Inscricao.id).where(Inscricao.protocolo == protocolo)
        ).scalar_one_or_none()
        if existe is None:
            return protocolo
        sequencial += 1
    raise RuntimeError("não foi possível gerar protocolo único")


# --------------------------------------------------------------------------
# Responsável e dependente
# --------------------------------------------------------------------------


def validar_responsavel(
    *,
    cpf: str,
    nome: str,
    email: str | None,
    telefone: str | None,
    celular: str | None,
) -> None:
    """Checa CPF e a exigência de contato do formulário oficial."""
    if not validar_cpf(cpf):
        raise RegraNegocio("CPF inválido")
    if not (nome or "").strip():
        raise RegraNegocio("nome do responsável é obrigatório")
    if not (email or telefone or celular):
        # O formulário do matricula.rio marca com (**): é obrigatório preencher
        # ou telefone ou celular, e o e-mail entra como via adicional.
        raise RegraNegocio(
            "informe ao menos um contato: e-mail, telefone ou celular"
        )


def criar_ou_atualizar_responsavel(
    db: Session,
    geocodificador: Geocodificador,
    *,
    cpf: str,
    nome: str,
    email: str | None = None,
    ddd_telefone: str | None = None,
    telefone: str | None = None,
    ddd_celular: str | None = None,
    celular: str | None = None,
    cep: str | None = None,
    logradouro: str | None = None,
    numero: str | None = None,
    complemento: str | None = None,
    bairro: str | None = None,
) -> Responsavel:
    """Cria ou atualiza o responsável, resolvendo a coordenada offline."""
    validar_responsavel(
        cpf=cpf, nome=nome, email=email, telefone=telefone, celular=celular
    )
    documento = so_digitos(cpf)

    responsavel = db.execute(
        select(Responsavel).where(Responsavel.cpf == documento)
    ).scalar_one_or_none()
    if responsavel is None:
        responsavel = Responsavel(cpf=documento, token_atualizacao=secrets.token_urlsafe(24))
        db.add(responsavel)

    responsavel.nome = nome.strip()
    responsavel.email = (email or "").strip() or None
    responsavel.ddd_telefone = so_digitos(ddd_telefone) or None
    responsavel.telefone = so_digitos(telefone) or None
    responsavel.ddd_celular = so_digitos(ddd_celular) or None
    responsavel.celular = so_digitos(celular) or None
    responsavel.cep = so_digitos(cep) or None
    responsavel.logradouro = (logradouro or "").strip() or None
    responsavel.numero = (numero or "").strip() or None
    responsavel.complemento = (complemento or "").strip() or None
    responsavel.bairro = (bairro or "").strip() or None

    lat, lon, bairro_norm, origem = geocodificador.localizar(
        cep=responsavel.cep, bairro=responsavel.bairro
    )
    responsavel.lat, responsavel.lon = lat, lon
    responsavel.bairro_norm = bairro_norm
    responsavel.origem_geo = origem
    # Preencher ou corrigir contato limpa a marca de contato inválido.
    if responsavel.tem_contato:
        responsavel.contato_invalido = False
    responsavel.dt_ultima_interacao = eventos.agora()
    db.flush()
    return responsavel


def criar_dependente(
    db: Session,
    responsavel: Responsavel,
    *,
    nome: str,
    dt_nascimento: date,
    sexo: str,
    cpf: str | None = None,
    dnv: str | None = None,
    nis: str | None = None,
    filiacao1: str | None = None,
    filiacao1_consta_certidao: bool = True,
    filiacao2: str | None = None,
    filiacao2_consta_certidao: bool = True,
    origem_candidato: str | None = None,
    possui_deficiencia: bool = False,
    tipo_deficiencia: str | None = None,
) -> Dependente:
    """Cria o dependente e resolve sua chave de identidade (Gap 3).

    A cascata CPF > DNV > NIS > nome+nascimento é a mesma da base histórica.
    Registrar o nível da chave permite saber, desde a origem, quais cadastros
    estão sujeitos a colisão — em vez de descobrir isso anos depois.
    """
    if not (nome or "").strip():
        raise RegraNegocio("nome do dependente é obrigatório")
    if sexo not in {"M", "F"}:
        raise RegraNegocio("sexo deve ser M ou F")
    if dt_nascimento > date.today():
        raise RegraNegocio("data de nascimento no futuro")
    if possui_deficiencia and not (tipo_deficiencia or "").strip():
        raise RegraNegocio(
            "informe o tipo de deficiência quando a resposta for Sim"
        )

    chave = resolver_chave(
        cpf=cpf, dnv=dnv, nis=nis, nome=nome, nascimento=dt_nascimento
    )
    dependente = Dependente(
        responsavel_id=responsavel.id,
        nome=nome.strip(),
        dt_nascimento=dt_nascimento,
        sexo=sexo,
        cpf=so_digitos(cpf) or None,
        dnv=so_digitos(dnv) or None,
        nis=so_digitos(nis) or None,
        chave_identidade=chave.valor,
        nivel_chave=str(chave.nivel),
        filiacao1=(filiacao1 or "").strip() or None,
        filiacao1_consta_certidao=filiacao1_consta_certidao,
        filiacao2=(filiacao2 or "").strip() or None,
        filiacao2_consta_certidao=filiacao2_consta_certidao,
        origem_candidato=origem_candidato,
        possui_deficiencia=possui_deficiencia,
        tipo_deficiencia=(tipo_deficiencia or "").strip() or None,
    )
    db.add(dependente)
    db.flush()
    return dependente


# --------------------------------------------------------------------------
# Busca de unidades por distância
# --------------------------------------------------------------------------


@dataclass(slots=True)
class UnidadeDisponivel:
    """Uma unidade elegível, com a distância até a casa do responsável."""

    unidade_id: int
    codigo: str
    nome: str
    bairro: str | None
    cre: int | None
    tipo_gestao: str
    lat: float | None
    lon: float | None
    vagas_total: int
    vagas_livres: int
    distancia_km: float | None
    alerta_distancia: bool
    ocupacao_pct: float
    fila_atual: int
    tempo_estimado_semanas: float


#: Janela usada para medir a rotatividade (confirmações por semana) de cada
#: unidade — 12 semanas cobre variação sazonal sem arrastar dados velhos.
JANELA_ROTATIVIDADE_SEMANAS = 12


def buscar_unidades(
    db: Session,
    *,
    grupamento: str,
    turno: str,
    ano: int,
    lat: float | None = None,
    lon: float | None = None,
    bairro: str | None = None,
    cre: int | None = None,
    apenas_com_vaga: bool = True,
    limite: int = 60,
) -> list[UnidadeDisponivel]:
    """Unidades elegíveis, ordenadas por distância crescente.

    Sem coordenada do responsável, cai para ordenação por ocupação — sempre
    devolvendo primeiro quem tem mais folga, o que ainda é melhor que a ordem
    alfabética do formulário atual.
    """
    consulta = (
        select(Unidade, Oferta)
        .join(Oferta, Oferta.unidade_id == Unidade.id)
        .where(
            Unidade.ativo.is_(True),
            Oferta.ano == ano,
            Oferta.grupamento == grupamento,
            Oferta.turno == turno,
        )
    )
    if apenas_com_vaga:
        consulta = consulta.where(Oferta.vagas_ocupadas < Oferta.vagas_total)
    if cre is not None:
        consulta = consulta.where(Unidade.cre_id == cre)
    # O filtro por bairro é aplicado em Python, não em SQL: a extensão
    # `unaccent` do Postgres não é garantida em toda instalação, e a base
    # mistura "JACAREPAGUA" com "Jacarepaguá" na mesma coluna.
    alvo_bairro = normalizar(bairro) if bairro else None

    # Fila atual por unidade, restrita ao grupamento/turno pedidos — quem está
    # em "Lista de espera" hoje é quem forma a fila que o novo candidato entraria.
    fila_por_unidade = dict(
        db.execute(
            select(InscricaoOpcao.unidade_id, func.count())
            .join(Inscricao, Inscricao.id == InscricaoOpcao.inscricao_id)
            .where(
                InscricaoOpcao.situacao == str(SituacaoOpcao.LISTA_DE_ESPERA),
                Inscricao.grupamento == grupamento,
                Inscricao.turno == turno,
            )
            .group_by(InscricaoOpcao.unidade_id)
        ).all()
    )

    # Rotatividade: quantas confirmações a unidade produziu por semana nas
    # últimas `JANELA_ROTATIVIDADE_SEMANAS`. Unidade sem histórico suficiente
    # cai para a média da rede, para não estourar o tempo estimado ao infinito.
    desde = eventos.agora() - timedelta(weeks=JANELA_ROTATIVIDADE_SEMANAS)
    confirmacoes_por_unidade = dict(
        db.execute(
            select(InscricaoOpcao.unidade_id, func.count())
            .select_from(OpcaoEvento)
            .join(InscricaoOpcao, InscricaoOpcao.id == OpcaoEvento.opcao_id)
            .where(
                OpcaoEvento.situacao_para == str(SituacaoOpcao.CONFIRMADO),
                OpcaoEvento.ocorrido_em >= desde,
            )
            .group_by(InscricaoOpcao.unidade_id)
        ).all()
    )
    total_confirmacoes = sum(confirmacoes_por_unidade.values())
    unidades_com_confirmacao = len(confirmacoes_por_unidade) or 1
    rotatividade_media_rede = max(
        total_confirmacoes / unidades_com_confirmacao / JANELA_ROTATIVIDADE_SEMANAS,
        0.1,
    )

    resultados: list[UnidadeDisponivel] = []

    for unidade, oferta in db.execute(consulta):
        if alvo_bairro and normalizar(unidade.bairro) != alvo_bairro:
            continue
        distancia = distancia_opcional(lat, lon, unidade.lat, unidade.lon)
        fila_atual = fila_por_unidade.get(unidade.id, 0)
        rotatividade_semanal = (
            confirmacoes_por_unidade.get(unidade.id, 0)
            / JANELA_ROTATIVIDADE_SEMANAS
        ) or rotatividade_media_rede
        tempo_estimado_semanas = (
            0.0
            if oferta.vagas_livres > 0 or fila_atual == 0
            else float(math.ceil(fila_atual / rotatividade_semanal))
        )
        resultados.append(
            UnidadeDisponivel(
                unidade_id=unidade.id,
                codigo=unidade.codigo,
                nome=unidade.nome,
                bairro=unidade.bairro,
                cre=unidade.cre.numero if unidade.cre else None,
                tipo_gestao=unidade.tipo_gestao,
                lat=unidade.lat,
                lon=unidade.lon,
                vagas_total=oferta.vagas_total,
                vagas_livres=oferta.vagas_livres,
                distancia_km=round(distancia, 2) if distancia is not None else None,
                alerta_distancia=(
                    distancia is not None and distancia > settings.distancia_alerta_km
                ),
                ocupacao_pct=(
                    round(100 * oferta.vagas_ocupadas / oferta.vagas_total, 1)
                    if oferta.vagas_total
                    else 0.0
                ),
                fila_atual=fila_atual,
                tempo_estimado_semanas=tempo_estimado_semanas,
            )
        )

    if lat is not None and lon is not None:
        resultados.sort(
            key=lambda u: (u.distancia_km is None, u.distancia_km or 0)
        )
    else:
        resultados.sort(key=lambda u: (u.ocupacao_pct, -u.vagas_livres))
    return resultados[:limite]


# --------------------------------------------------------------------------
# Criação da inscrição
# --------------------------------------------------------------------------


def validar_opcoes(unidades: list[int]) -> None:
    """No máximo 5 unidades, sem repetição."""
    if not unidades:
        raise RegraNegocio("escolha ao menos uma unidade")
    maximo = settings.max_opcoes_por_inscricao
    if len(unidades) > maximo:
        raise RegraNegocio(f"no máximo {maximo} opções por inscrição")
    if len(set(unidades)) != len(unidades):
        raise RegraNegocio("a mesma unidade não pode ser escolhida duas vezes")


def criar_inscricao(
    db: Session,
    processo: Processo,
    dependente: Dependente,
    *,
    turno: str,
    unidades: list[int],
    respostas: dict[int, bool],
    grupamento: str | None = None,
    momento: datetime | None = None,
) -> Inscricao:
    """Cria a inscrição com suas opções, respostas e pontuação.

    Cada opção nasce com evento registrado — é o que faz o relógio do painel da
    CRE existir desde o primeiro instante, fechando o Gap 1 na origem.
    """
    agora = momento or eventos.agora()
    if turno not in {str(t) for t in Turno}:
        raise RegraNegocio(f"turno inválido: {turno}")
    validar_opcoes(unidades)

    grupo = grupamento or grupamento_por_idade(dependente.dt_nascimento, processo.ano)

    duplicada = db.execute(
        select(Inscricao).where(
            Inscricao.processo_id == processo.id,
            Inscricao.dependente_id == dependente.id,
        )
    ).scalar_one_or_none()
    if duplicada is not None:
        raise RegraNegocio(
            f"esta criança já tem inscrição neste processo "
            f"(protocolo {duplicada.protocolo})"
        )

    existentes = {
        u.id: u
        for u in db.execute(select(Unidade).where(Unidade.id.in_(unidades))).scalars()
    }
    faltando = [uid for uid in unidades if uid not in existentes]
    if faltando:
        raise RegraNegocio(f"unidade(s) inexistente(s): {faltando}")

    inscricao = Inscricao(
        protocolo=gerar_protocolo(db, processo),
        processo_id=processo.id,
        dependente_id=dependente.id,
        grupamento=grupo,
        turno=turno,
        situacao=str(SituacaoOpcao.ATIVO),
        dt_criacao=agora,
    )
    db.add(inscricao)
    db.flush()

    responsavel = dependente.responsavel
    for ordem, unidade_id in enumerate(unidades, start=1):
        unidade = existentes[unidade_id]
        opcao = InscricaoOpcao(
            inscricao_id=inscricao.id,
            unidade_id=unidade_id,
            ordem=ordem,
            distancia_km=distancia_opcional(
                responsavel.lat, responsavel.lon, unidade.lat, unidade.lon
            ),
            situacao=str(SituacaoOpcao.ATIVO),
        )
        db.add(opcao)
        db.flush()
        eventos.registrar_situacao_inicial(
            db, opcao, SituacaoOpcao.ATIVO, ator=Ator.FAMILIA, ocorrido_em=agora
        )

    regua = pontuacao.regua_do_processo(db, processo.id)
    validos = {p.id for p in regua}
    for processo_pergunta_id, respondeu in respostas.items():
        if processo_pergunta_id not in validos:
            raise RegraNegocio(
                f"pergunta {processo_pergunta_id} não pertence ao processo "
                f"{processo.ano}"
            )
        db.add(
            InscricaoResposta(
                inscricao_id=inscricao.id,
                processo_pergunta_id=processo_pergunta_id,
                resposta=bool(respondeu),
            )
        )
    db.flush()
    db.refresh(inscricao)

    pontuacao.recalcular_inscricao(db, inscricao)
    registrar_interacao(db, responsavel, TipoInteracao.INSCRICAO, inscricao.protocolo)
    db.flush()
    return inscricao


def registrar_interacao(
    db: Session,
    responsavel: Responsavel,
    tipo: TipoInteracao | str,
    detalhe: str | None = None,
    momento: datetime | None = None,
) -> None:
    """Marca contato do responsável com a plataforma e zera o contador de risco."""
    from app.models.convocacao import Interacao

    agora = momento or eventos.agora()
    db.add(
        Interacao(
            responsavel_id=responsavel.id,
            tipo=str(tipo),
            detalhe=detalhe,
            ocorrido_em=agora,
        )
    )
    responsavel.dt_ultima_interacao = agora


def perguntas_do_processo(db: Session, processo_id: int) -> list[ProcessoPergunta]:
    """Régua vigente, para renderizar o formulário de critérios."""
    return pontuacao.regua_do_processo(db, processo_id)


def processo_vigente(db: Session) -> Processo:
    processo = db.execute(
        select(Processo).where(Processo.vigente.is_(True))
    ).scalar_one_or_none()
    if processo is None:
        raise RegraNegocio("nenhum processo vigente configurado")
    return processo


def sugerir_grupamentos(nascimento: date, ano: int) -> dict:
    """Explica ao formulário qual grupamento a idade produz e por quê."""
    corte = date(ano, MES_CORTE, DIA_CORTE)
    idade = idade_em(nascimento, corte)
    try:
        grupamento = grupamento_por_idade(nascimento, ano)
        elegivel = True
        motivo = None
    except RegraNegocio as erro:
        grupamento, elegivel, motivo = None, False, str(erro)
    return {
        "data_corte": corte,
        "idade_na_data_corte": idade,
        "grupamento": grupamento,
        "elegivel": elegivel,
        "motivo": motivo,
        "defasagem_anos": DEFASAGEM_GRUPAMENTO.get(
            Grupamento(grupamento) if grupamento else None
        ),
    }

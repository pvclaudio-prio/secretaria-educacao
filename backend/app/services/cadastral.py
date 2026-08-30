"""Risco de desatualização cadastral e qualidade dos contatos.

Fecha o ciclo com o Eixo 3. O briefing registra que o ano começa com *"vagas
ociosas + convocação manual + contatos desatualizados = convocação demorada"*,
e que não localizar a família retira a criança da lista. O contato inválido
detectado pelo motor de convocação entra aqui direto como caso crítico.

A classificação de risco é por tempo desde a última interação, com uma exceção
que passa na frente de tudo: responsável sem nenhuma via de contato é crítico
independentemente de quando interagiu — não adianta o cadastro ser recente se
não há como chamar.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.convocacao import Interacao
from app.models.enums import FaixaRisco, TipoInteracao
from app.models.inscricao import Dependente, Inscricao, InscricaoOpcao, Responsavel
from app.services import eventos
from app.services.geo import Geocodificador, distancia_opcional


@dataclass(slots=True)
class RiscoResponsavel:
    """Situação cadastral de um responsável, do ponto de vista da convocação."""

    responsavel_id: int
    nome: str
    cpf: str
    email: str | None
    telefone: str | None
    celular: str | None
    bairro: str | None
    dias_sem_interacao: int | None
    ultima_interacao: datetime | None
    faixa: str
    motivo: str
    contato_invalido: bool
    tem_contato: bool
    inscricoes_ativas: int
    token: str | None


def classificar_risco(
    responsavel: Responsavel,
    *,
    referencia: datetime | None = None,
) -> tuple[str, str, int | None]:
    """Faixa de risco, motivo e dias sem interação.

    Ordem de avaliação: ausência de contato vence tudo; depois o contato
    marcado como inválido pelo motor de convocação; só então o tempo.
    """
    agora = referencia or eventos.agora()

    if not responsavel.tem_contato:
        return (
            str(FaixaRisco.CRITICO),
            "sem e-mail, telefone ou celular cadastrado",
            None,
        )
    if responsavel.contato_invalido:
        return (
            str(FaixaRisco.CRITICO),
            "contato não respondeu nas tentativas de convocação",
            None,
        )
    if responsavel.dt_ultima_interacao is None:
        return (
            str(FaixaRisco.CRITICO),
            "nenhuma interação registrada com a plataforma",
            None,
        )

    ultima = responsavel.dt_ultima_interacao
    if ultima.tzinfo is None:
        ultima = ultima.replace(tzinfo=agora.tzinfo)
    dias = (agora - ultima).days

    if dias <= settings.risco_verde_ate:
        return str(FaixaRisco.VERDE), f"interagiu há {dias} dias", dias
    if dias <= settings.risco_ambar_ate:
        return str(FaixaRisco.AMBAR), f"sem interagir há {dias} dias", dias
    return str(FaixaRisco.VERMELHO), f"sem interagir há {dias} dias", dias


def listar_riscos(
    db: Session,
    *,
    faixa: str | None = None,
    busca: str | None = None,
    referencia: datetime | None = None,
    limite: int = 200,
) -> list[RiscoResponsavel]:
    """Responsáveis classificados por risco, dos mais críticos aos mais recentes."""
    consulta = select(Responsavel)
    if busca:
        alvo = f"%{busca.strip()}%"
        consulta = consulta.where(
            func.upper(Responsavel.nome).like(alvo.upper())
            | Responsavel.cpf.like(alvo)
        )

    ativas = dict(
        db.execute(
            select(Dependente.responsavel_id, func.count(func.distinct(Inscricao.id)))
            .join(Inscricao, Inscricao.dependente_id == Dependente.id)
            .join(InscricaoOpcao, InscricaoOpcao.inscricao_id == Inscricao.id)
            .group_by(Dependente.responsavel_id)
        ).all()
    )

    itens: list[RiscoResponsavel] = []
    for responsavel in db.execute(consulta).scalars():
        cor, motivo, dias = classificar_risco(responsavel, referencia=referencia)
        if faixa and cor != faixa:
            continue
        itens.append(
            RiscoResponsavel(
                responsavel_id=responsavel.id,
                nome=responsavel.nome,
                cpf=responsavel.cpf,
                email=responsavel.email,
                telefone=responsavel.telefone,
                celular=responsavel.celular,
                bairro=responsavel.bairro,
                dias_sem_interacao=dias,
                ultima_interacao=responsavel.dt_ultima_interacao,
                faixa=cor,
                motivo=motivo,
                contato_invalido=responsavel.contato_invalido,
                tem_contato=responsavel.tem_contato,
                inscricoes_ativas=ativas.get(responsavel.id, 0),
                token=responsavel.token_atualizacao,
            )
        )

    ordem = {
        str(FaixaRisco.CRITICO): 0,
        str(FaixaRisco.VERMELHO): 1,
        str(FaixaRisco.AMBAR): 2,
        str(FaixaRisco.VERDE): 3,
    }
    itens.sort(key=lambda i: (ordem[i.faixa], -(i.dias_sem_interacao or 9999)))
    return itens[:limite]


def resumo_riscos(db: Session, referencia: datetime | None = None) -> dict:
    """Distribuição por faixa, para o painel e para o card do hub."""
    itens = listar_riscos(db, referencia=referencia, limite=100_000)
    contagem = {str(f): 0 for f in FaixaRisco}
    for item in itens:
        contagem[item.faixa] += 1
    return {
        "total": len(itens),
        "por_faixa": contagem,
        "sem_contato": sum(1 for i in itens if not i.tem_contato),
        "contato_invalido": sum(1 for i in itens if i.contato_invalido),
        "necessitam_acao": contagem[str(FaixaRisco.CRITICO)]
        + contagem[str(FaixaRisco.VERMELHO)],
    }


def atualizar_cadastro(
    db: Session,
    responsavel: Responsavel,
    geocodificador: Geocodificador,
    *,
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
    momento: datetime | None = None,
) -> dict:
    """Aplica a atualização feita pelo responsável no formulário público.

    Mudar o CEP muda o conjunto de creches próximas, então as distâncias das
    opções ativas são recalculadas na hora — senão a ordenação por distância
    passaria a mentir a partir da primeira mudança de endereço.
    """
    from app.core.texto import so_digitos

    agora = momento or eventos.agora()
    cep_anterior = responsavel.cep
    bairro_anterior = responsavel.bairro_norm

    if email is not None:
        responsavel.email = email.strip() or None
    if telefone is not None:
        responsavel.telefone = so_digitos(telefone) or None
    if ddd_telefone is not None:
        responsavel.ddd_telefone = so_digitos(ddd_telefone) or None
    if celular is not None:
        responsavel.celular = so_digitos(celular) or None
    if ddd_celular is not None:
        responsavel.ddd_celular = so_digitos(ddd_celular) or None
    if cep is not None:
        responsavel.cep = so_digitos(cep) or None
    if logradouro is not None:
        responsavel.logradouro = logradouro.strip() or None
    if numero is not None:
        responsavel.numero = numero.strip() or None
    if complemento is not None:
        responsavel.complemento = complemento.strip() or None
    if bairro is not None:
        responsavel.bairro = bairro.strip() or None

    if not responsavel.tem_contato:
        raise ValueError("mantenha ao menos um contato: e-mail, telefone ou celular")

    lat, lon, bairro_norm, origem = geocodificador.localizar(
        cep=responsavel.cep, bairro=responsavel.bairro
    )
    responsavel.lat, responsavel.lon = lat, lon
    responsavel.bairro_norm = bairro_norm
    responsavel.origem_geo = origem
    responsavel.contato_invalido = False
    responsavel.dt_ultima_interacao = agora
    responsavel.dt_ultima_atualizacao_cadastral = agora

    endereco_mudou = (
        responsavel.cep != cep_anterior or bairro_norm != bairro_anterior
    )
    recalculadas = 0
    if endereco_mudou:
        opcoes = db.execute(
            select(InscricaoOpcao)
            .join(Inscricao, Inscricao.id == InscricaoOpcao.inscricao_id)
            .join(Dependente, Dependente.id == Inscricao.dependente_id)
            .where(Dependente.responsavel_id == responsavel.id)
        ).scalars()
        for opcao in opcoes:
            unidade = opcao.unidade
            nova = distancia_opcional(lat, lon, unidade.lat, unidade.lon)
            if nova is not None:
                opcao.distancia_km = round(nova, 2)
                recalculadas += 1

    db.add(
        Interacao(
            responsavel_id=responsavel.id,
            tipo=str(TipoInteracao.ATUALIZACAO_CADASTRAL),
            detalhe="Atualização feita pelo responsável",
            ocorrido_em=agora,
        )
    )
    db.flush()

    cor, motivo, dias = classificar_risco(responsavel, referencia=agora)
    return {
        "responsavel_id": responsavel.id,
        "faixa": cor,
        "motivo": motivo,
        "dias_sem_interacao": dias,
        "endereco_mudou": endereco_mudou,
        "distancias_recalculadas": recalculadas,
    }


def por_token(db: Session, token: str) -> Responsavel | None:
    """Localiza o responsável pelo token do link de atualização."""
    if not token or len(token) < 8:
        return None
    return db.execute(
        select(Responsavel).where(Responsavel.token_atualizacao == token)
    ).scalar_one_or_none()

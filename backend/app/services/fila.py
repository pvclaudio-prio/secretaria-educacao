"""Painel da fila: relógio de SLA e detector de inconsistências.

Responde ao problema central do briefing: *"a equipe da CRE/polo acompanha
milhares de inscrições por processo sem um painel que sinalize, por unidade e
por criança, há quanto tempo uma vaga está Selecionada aguardando confirmação,
ou que aponte inconsistências entre as opções de um mesmo cadastro — hoje isso
só aparece com checagem manual, linha a linha."*

O relógio (Gap 1) se apoia em `opcao_evento`; o detector (Gap 2) roda tanto
sobre as inscrições vivas quanto sobre a base histórica, onde encontra as 668
inscrições com "Selecionado" e "Lista de espera" simultâneos e os 36 cadastros
com mais de uma opção selecionada.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import Integer, and_, func, literal, select
from sqlalchemy.orm import Session

from app.core.feriados import dias_uteis_entre
from app.models.analitico import HistoricoInscricao
from app.models.convocacao import Convocacao
from app.models.enums import (
    SITUACOES_SELECIONADAS,
    SituacaoOpcao,
    StatusConvocacao,
)
from app.models.inscricao import Inscricao, InscricaoOpcao, OpcaoEvento
from app.models.rede import Oferta, Unidade
from app.services.eventos import agora


def _como_aware(valor: datetime, referencia: datetime) -> datetime:
    """Alinha o fuso de um datetime ao da referência antes de comparar.

    O agendamento é gravado sem timezone (é horário local de atendimento) e o
    relógio do sistema é aware; comparar direto levantaria TypeError.
    """
    if valor.tzinfo is None and referencia.tzinfo is not None:
        return valor.replace(tzinfo=referencia.tzinfo)
    if valor.tzinfo is not None and referencia.tzinfo is None:
        return valor.replace(tzinfo=None)
    return valor

#: Faixas do semáforo, em dias úteis restantes até o prazo.
VERDE, AMBAR, VERMELHO = "VERDE", "AMBAR", "VERMELHO"


@dataclass(slots=True)
class ItemFila:
    """Uma vaga aguardando resposta, com o relógio correndo."""

    opcao_id: int
    inscricao_id: int
    protocolo: str
    crianca: str
    unidade_id: int
    unidade: str
    cre: int | None
    grupamento: str
    turno: str
    situacao: str
    pontuacao: int
    classificacao: int | None
    aguardando_desde: datetime | None
    horas_aguardando: float | None
    dias_uteis_aguardando: int | None
    prazo: date | None
    dias_uteis_restantes: int | None
    semaforo: str
    convocacao_id: int | None
    status_convocacao: str | None
    tentativas_feitas: int
    tentativas_previstas: int


def classificar_semaforo(dias_restantes: int | None) -> str:
    """Verde dentro do prazo, âmbar na véspera, vermelho estourado."""
    if dias_restantes is None:
        return VERDE
    if dias_restantes < 0:
        return VERMELHO
    if dias_restantes <= 1:
        return AMBAR
    return VERDE


def listar_fila(
    db: Session,
    *,
    cre: int | None = None,
    unidade_id: int | None = None,
    semaforo: str | None = None,
    referencia: datetime | None = None,
    limite: int = 200,
) -> list[ItemFila]:
    """Vagas aguardando resposta da família, ordenadas por criticidade.

    O tempo de espera vem do **último** evento de entrada na situação de
    seleção, não da data da inscrição: se a opção entrou, saiu e voltou para
    `Selecionado`, o relógio conta a partir do retorno.
    """
    momento = referencia or agora()
    situacoes = [str(s) for s in SITUACOES_SELECIONADAS]

    # Momento da última entrada em cada situação de seleção, por opção.
    marco = (
        select(
            OpcaoEvento.opcao_id.label("opcao_id"),
            func.max(OpcaoEvento.ocorrido_em).label("desde"),
        )
        .where(OpcaoEvento.situacao_para.in_(situacoes))
        .group_by(OpcaoEvento.opcao_id)
        .subquery()
    )

    consulta = (
        select(
            InscricaoOpcao,
            Inscricao,
            Unidade,
            marco.c.desde,
            Convocacao,
        )
        .join(Inscricao, Inscricao.id == InscricaoOpcao.inscricao_id)
        .join(Unidade, Unidade.id == InscricaoOpcao.unidade_id)
        .join(marco, marco.c.opcao_id == InscricaoOpcao.id, isouter=True)
        .join(Convocacao, Convocacao.opcao_id == InscricaoOpcao.id, isouter=True)
        .where(InscricaoOpcao.situacao.in_(situacoes))
    )
    if cre is not None:
        consulta = consulta.where(Unidade.cre_id == cre)
    if unidade_id is not None:
        consulta = consulta.where(InscricaoOpcao.unidade_id == unidade_id)

    itens: list[ItemFila] = []
    for opcao, inscricao, unidade, desde, convocacao in db.execute(consulta):
        horas = (
            round((momento - desde).total_seconds() / 3600, 1) if desde else None
        )
        dias_uteis = dias_uteis_entre(desde, momento) if desde else None
        prazo = (
            convocacao.prazo_validacao or convocacao.prazo_contato
            if convocacao
            else None
        )
        restantes = (
            dias_uteis_entre(momento.date(), prazo)
            if prazo and prazo >= momento.date()
            else (-dias_uteis_entre(prazo, momento.date()) if prazo else None)
        )
        cor = classificar_semaforo(restantes)
        if semaforo and cor != semaforo:
            continue

        tentativas = convocacao.tentativas if convocacao else []
        itens.append(
            ItemFila(
                opcao_id=opcao.id,
                inscricao_id=inscricao.id,
                protocolo=inscricao.protocolo,
                crianca=inscricao.dependente.nome if inscricao.dependente else "",
                unidade_id=unidade.id,
                unidade=unidade.nome,
                cre=unidade.cre.numero if unidade.cre else None,
                grupamento=inscricao.grupamento,
                turno=inscricao.turno,
                situacao=opcao.situacao,
                pontuacao=inscricao.pontuacao_total,
                classificacao=opcao.classificacao,
                aguardando_desde=desde,
                horas_aguardando=horas,
                dias_uteis_aguardando=dias_uteis,
                prazo=prazo,
                dias_uteis_restantes=restantes,
                semaforo=cor,
                convocacao_id=convocacao.id if convocacao else None,
                status_convocacao=convocacao.status if convocacao else None,
                tentativas_feitas=sum(
                    1 for t in tentativas if t.executada_em is not None
                ),
                tentativas_previstas=len(tentativas),
            )
        )

    ordem = {VERMELHO: 0, AMBAR: 1, VERDE: 2}
    itens.sort(
        key=lambda i: (
            ordem[i.semaforo],
            -(i.horas_aguardando or 0),
        )
    )
    return itens[:limite]


def resumo_fila(db: Session, referencia: datetime | None = None) -> dict:
    """Contagens do painel: quantas vagas aguardam e quantas estouraram."""
    itens = listar_fila(db, referencia=referencia, limite=10_000)
    return {
        "aguardando": len(itens),
        "verde": sum(1 for i in itens if i.semaforo == VERDE),
        "ambar": sum(1 for i in itens if i.semaforo == AMBAR),
        "vermelho": sum(1 for i in itens if i.semaforo == VERMELHO),
        "horas_media": (
            round(
                sum(i.horas_aguardando or 0 for i in itens) / len(itens), 1
            )
            if itens
            else 0.0
        ),
        "mais_antiga_horas": max(
            (i.horas_aguardando or 0 for i in itens), default=0.0
        ),
    }


# --------------------------------------------------------------------------
# Detector de inconsistências (Gap 2)
# --------------------------------------------------------------------------


@dataclass(slots=True)
class Achado:
    """Uma inconsistência encontrada, com a ação sugerida à CRE."""

    regra: str
    titulo: str
    descricao: str
    severidade: str
    referencia: dict
    acao_sugerida: str


def _selecionado_e_espera_vivo(db: Session) -> list[Achado]:
    """Opção Selecionada convivendo com Lista de espera no mesmo cadastro.

    É o padrão que o briefing quantifica em ~0,2% das inscrições. Com uma vaga
    já ofertada, manter outra opção na fila mantém a criança ocupando posição
    que poderia ser de outra família.
    """
    selecionadas = [str(s) for s in SITUACOES_SELECIONADAS]
    sel = (
        select(InscricaoOpcao.inscricao_id)
        .where(InscricaoOpcao.situacao.in_(selecionadas))
        .distinct()
        .subquery()
    )
    espera = (
        select(InscricaoOpcao.inscricao_id)
        .where(InscricaoOpcao.situacao == str(SituacaoOpcao.LISTA_DE_ESPERA))
        .distinct()
        .subquery()
    )
    consulta = (
        select(Inscricao)
        .join(sel, sel.c.inscricao_id == Inscricao.id)
        .join(espera, espera.c.inscricao_id == Inscricao.id)
    )
    return [
        Achado(
            regra="selecionado_e_espera",
            titulo="Vaga ofertada e criança ainda na fila de outra unidade",
            descricao=(
                f"O cadastro {inscricao.protocolo} tem uma opção Selecionada e "
                f"outra em Lista de espera ao mesmo tempo."
            ),
            severidade="ALTA",
            referencia={
                "inscricao_id": inscricao.id,
                "protocolo": inscricao.protocolo,
            },
            acao_sugerida=(
                "Aguardar a resposta da família e, na confirmação, cancelar as "
                "demais opções em cascata."
            ),
        )
        for inscricao in db.execute(consulta).scalars()
    ]


def _dupla_selecao_viva(db: Session) -> list[Achado]:
    """Mais de uma opção Selecionada no mesmo cadastro.

    Na aceitação diferida isso é impossível por construção; se aparecer, é
    sinal de intervenção manual ou de importação de dado legado.
    """
    selecionadas = [str(s) for s in SITUACOES_SELECIONADAS]
    consulta = (
        select(
            InscricaoOpcao.inscricao_id,
            func.count().label("n"),
        )
        .where(InscricaoOpcao.situacao.in_(selecionadas))
        .group_by(InscricaoOpcao.inscricao_id)
        .having(func.count() > 1)
    )
    achados: list[Achado] = []
    for inscricao_id, n in db.execute(consulta):
        inscricao = db.get(Inscricao, inscricao_id)
        achados.append(
            Achado(
                regra="dupla_selecao",
                titulo="Mesma criança ocupando mais de uma vaga",
                descricao=(
                    f"O cadastro {inscricao.protocolo if inscricao else inscricao_id} "
                    f"tem {n} opções Selecionadas simultaneamente — {n - 1} vaga(s) "
                    f"bloqueada(s) sem poder ser ocupada(s)."
                ),
                severidade="CRITICA",
                referencia={"inscricao_id": inscricao_id, "opcoes_selecionadas": n},
                acao_sugerida=(
                    "Manter apenas a opção de melhor preferência e liberar as demais "
                    "para o próximo da fila."
                ),
            )
        )
    return achados


def _convocacao_sem_tentativa(
    db: Session, referencia: datetime | None = None
) -> list[Achado]:
    """Vaga ofertada sem nenhuma tentativa de contato executada **no prazo**.

    Sem contato a família não tem como responder, e a vaga expira por um
    problema de processo, não por desistência.

    A regra só acusa quando o horário agendado já passou: convocação aberta
    agora, com as tentativas marcadas para as próximas horas, está em dia. Sem
    esse recorte, toda classificação recém-executada geraria um alerta por
    convocação — ruído que faria a equipe ignorar o painel inteiro.
    """
    agora_ = referencia or agora()
    consulta = select(Convocacao).where(
        Convocacao.status == str(StatusConvocacao.AGUARDANDO_CONTATO)
    )
    achados: list[Achado] = []
    for convocacao in db.execute(consulta).scalars():
        if any(t.executada_em is not None for t in convocacao.tentativas):
            continue

        vencidas = [
            t
            for t in convocacao.tentativas
            if _como_aware(t.agendada_para, agora_) < agora_
        ]
        if convocacao.tentativas and not vencidas:
            continue  # ainda dentro da janela agendada

        if not convocacao.tentativas:
            motivo = "nenhuma tentativa foi sequer agendada (contato ausente?)"
        else:
            motivo = (
                f"{len(vencidas)} tentativa(s) com horário vencido e nenhuma "
                f"executada"
            )
        achados.append(
            Achado(
                regra="convocacao_sem_tentativa",
                titulo="Convocação aberta sem contato executado",
                descricao=f"Convocação {convocacao.id}: {motivo}.",
                severidade="ALTA",
                referencia={
                    "convocacao_id": convocacao.id,
                    "inscricao_id": convocacao.inscricao_id,
                },
                acao_sugerida=(
                    "Executar as tentativas de contato ou atualizar o cadastro do "
                    "responsável antes de deixar o prazo vencer."
                ),
            )
        )
    return achados


def _vaga_livre_com_fila(db: Session, ano: int | None = None) -> list[Achado]:
    """Unidade com vaga ociosa e fila de espera não vazia.

    É a ponte com o Gap 5: *"mesmo com vagas ociosas em alguns pontos da rede,
    ainda há listas de espera expressivas"*. Quando as duas coisas convivem na
    **mesma** unidade, não é fila de preferência — é vaga que ninguém chamou.
    """
    fila = (
        select(
            InscricaoOpcao.unidade_id.label("unidade_id"),
            Inscricao.grupamento.label("grupamento"),
            Inscricao.turno.label("turno"),
            func.count().label("em_espera"),
        )
        .join(Inscricao, Inscricao.id == InscricaoOpcao.inscricao_id)
        .where(InscricaoOpcao.situacao == str(SituacaoOpcao.LISTA_DE_ESPERA))
        .group_by(InscricaoOpcao.unidade_id, Inscricao.grupamento, Inscricao.turno)
        .subquery()
    )
    consulta = (
        select(Unidade, Oferta, fila.c.em_espera)
        .join(Oferta, Oferta.unidade_id == Unidade.id)
        .join(
            fila,
            and_(
                fila.c.unidade_id == Unidade.id,
                fila.c.grupamento == Oferta.grupamento,
                fila.c.turno == Oferta.turno,
            ),
        )
        .where(Oferta.vagas_ocupadas < Oferta.vagas_total)
    )
    if ano is not None:
        consulta = consulta.where(Oferta.ano == ano)

    return [
        Achado(
            regra="vaga_livre_com_fila",
            titulo="Vaga ociosa com fila de espera na mesma unidade",
            descricao=(
                f"{unidade.nome} tem {oferta.vagas_total - oferta.vagas_ocupadas} "
                f"vaga(s) livre(s) em {oferta.grupamento}/{oferta.turno} e "
                f"{em_espera} criança(s) esperando."
            ),
            severidade="CRITICA",
            referencia={
                "unidade_id": unidade.id,
                "oferta_id": oferta.id,
                "vagas_livres": oferta.vagas_total - oferta.vagas_ocupadas,
                "em_espera": em_espera,
            },
            acao_sugerida="Convocar o próximo da fila desta unidade agora.",
        )
        for unidade, oferta, em_espera in db.execute(consulta)
    ]


def _confirmado_com_opcao_ativa(db: Session) -> list[Achado]:
    """Criança já confirmada com opção ainda viva em outra unidade."""
    vivas = [
        str(SituacaoOpcao.ATIVO),
        str(SituacaoOpcao.LISTA_DE_ESPERA),
        *[str(s) for s in SITUACOES_SELECIONADAS],
    ]
    confirmadas = (
        select(InscricaoOpcao.inscricao_id)
        .where(InscricaoOpcao.situacao == str(SituacaoOpcao.CONFIRMADO))
        .distinct()
        .subquery()
    )
    pendentes = (
        select(
            InscricaoOpcao.inscricao_id.label("inscricao_id"),
            func.count().label("n"),
        )
        .where(InscricaoOpcao.situacao.in_(vivas))
        .group_by(InscricaoOpcao.inscricao_id)
        .subquery()
    )
    consulta = (
        select(Inscricao, pendentes.c.n)
        .join(confirmadas, confirmadas.c.inscricao_id == Inscricao.id)
        .join(pendentes, pendentes.c.inscricao_id == Inscricao.id)
    )
    return [
        Achado(
            regra="confirmado_com_opcao_ativa",
            titulo="Matrícula confirmada com opções ainda abertas",
            descricao=(
                f"O cadastro {inscricao.protocolo} já confirmou matrícula, mas "
                f"mantém {n} opção(ões) ativa(s) em outras unidades."
            ),
            severidade="ALTA",
            referencia={"inscricao_id": inscricao.id, "opcoes_abertas": n},
            acao_sugerida="Executar o cancelamento em cascata das demais opções.",
        )
        for inscricao, n in db.execute(consulta)
    ]


def detectar(
    db: Session,
    *,
    ano: int | None = None,
    referencia: datetime | None = None,
) -> list[Achado]:
    """Roda todas as regras sobre as inscrições vivas."""
    return [
        *_dupla_selecao_viva(db),
        *_vaga_livre_com_fila(db, ano),
        *_selecionado_e_espera_vivo(db),
        *_confirmado_com_opcao_ativa(db),
        *_convocacao_sem_tentativa(db, referencia),
    ]


def detectar_historico(db: Session) -> dict:
    """Mede as mesmas inconsistências na base de 2021-2025.

    Serve de calibração e de evidência: o detector precisa reencontrar as 668
    inscrições e os 36 cadastros que o briefing aponta. Se os números não
    baterem, a regra está errada — não os dados.
    """
    selecionadas = [str(s) for s in SITUACOES_SELECIONADAS]
    chave = (
        HistoricoInscricao.prm_id,
        HistoricoInscricao.plm_id,
        HistoricoInscricao.ipl_id,
    )

    por_inscricao = (
        select(
            *chave,
            func.sum(
                func.cast(HistoricoInscricao.situacao.in_(selecionadas), Integer)
            ).label("n_selecionadas"),
            func.sum(
                func.cast(
                    HistoricoInscricao.situacao
                    == str(SituacaoOpcao.LISTA_DE_ESPERA),
                    Integer,
                )
            ).label("n_espera"),
            func.sum(
                func.cast(
                    HistoricoInscricao.situacao == str(SituacaoOpcao.CONFIRMADO),
                    Integer,
                )
            ).label("n_confirmadas"),
            func.count().label("n_opcoes"),
        )
        .group_by(*chave)
        .subquery()
    )

    selecionado_e_espera = db.execute(
        select(func.count())
        .select_from(por_inscricao)
        .where(por_inscricao.c.n_selecionadas > 0, por_inscricao.c.n_espera > 0)
    ).scalar_one()

    dupla_selecao = db.execute(
        select(func.count())
        .select_from(por_inscricao)
        .where(por_inscricao.c.n_selecionadas > 1)
    ).scalar_one()

    multi_confirmacao = db.execute(
        select(func.count())
        .select_from(por_inscricao)
        .where(por_inscricao.c.n_confirmadas > 1)
    ).scalar_one()

    total = db.execute(select(func.count()).select_from(por_inscricao)).scalar_one()

    return {
        "inscricoes": total,
        "selecionado_e_espera": selecionado_e_espera,
        "dupla_selecao": dupla_selecao,
        "multi_confirmacao": multi_confirmacao,
        "pct_selecionado_e_espera": (
            round(100 * selecionado_e_espera / total, 2) if total else 0.0
        ),
    }

"""Motor de convocação — automatiza o protocolo manual do Eixo 3.

O briefing descreve o fluxo real: *"Quando uma vaga se abre, a escola faz no
mínimo 1 tentativa de contato por dia, durante 3 dias consecutivos, em horários
diferentes, por telefone, e-mail, WhatsApp ou SMS. A família tem então 3 dias
úteis para comparecer. Não localizar a família ou não obter resposta a tempo
retira a criança da lista e passa a vaga adiante"* — e observa que é *"um fluxo
hoje inteiramente manual e repetitivo, que pode ser automatizado e rastreado"*.

Este módulo agenda as tentativas, registra cada desfecho, controla os dois
prazos distintos (o de localizar a família e o de comparecer) e promove o
próximo da fila quando o prazo vence. Nada é enviado de verdade: cada tentativa
gera uma pré-visualização em `Notificacao`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.feriados import proximo_dia_util, somar_dias_uteis
from app.core.logging_conf import get_logger
from app.models.convocacao import Convocacao, ConvocacaoTentativa
from app.models.enums import (
    Ator,
    Canal,
    DesfechoTentativa,
    Janela,
    SituacaoOpcao,
    StatusConvocacao,
)
from app.models.inscricao import Inscricao, InscricaoOpcao, Responsavel
from app.services import eventos

log = get_logger(__name__)

#: Horário representativo de cada janela do dia.
HORARIO_JANELA: dict[Janela, time] = {
    Janela.MANHA: time(9, 30),
    Janela.TARDE: time(14, 30),
    Janela.NOITE: time(19, 0),
}

#: Rotação de janelas: cada dia usa uma janela diferente do anterior.
ROTACAO_JANELAS: tuple[Janela, ...] = (Janela.MANHA, Janela.TARDE, Janela.NOITE)


@dataclass(slots=True)
class ContatoDisponivel:
    """Canais utilizáveis para um responsável."""

    telefone: str | None = None
    celular: str | None = None
    email: str | None = None

    def canais(self) -> list[Canal]:
        """Canais viáveis, na ordem de eficácia observada pela SME.

        Telefone e WhatsApp vêm primeiro porque exigem resposta imediata;
        e-mail entra como reforço assíncrono.
        """
        disponiveis: list[Canal] = []
        if self.celular:
            disponiveis.extend([Canal.TELEFONE, Canal.WHATSAPP, Canal.SMS])
        elif self.telefone:
            disponiveis.append(Canal.TELEFONE)
        if self.email:
            disponiveis.append(Canal.EMAIL)
        return disponiveis


def contato_de(responsavel: Responsavel) -> ContatoDisponivel:
    return ContatoDisponivel(
        telefone=responsavel.telefone,
        celular=responsavel.celular,
        email=responsavel.email,
    )


def montar_agenda(
    inicio: date,
    contato: ContatoDisponivel,
    *,
    dias: int = 3,
    tentativas_por_dia: int = 1,
) -> list[tuple[int, int, Canal, Janela, datetime]]:
    """Monta o cronograma de tentativas.

    Regras que vêm direto do protocolo da SME:

    * cobre `dias` dias **consecutivos** a partir do primeiro dia útil;
    * pelo menos `tentativas_por_dia` tentativa em cada um deles;
    * a janela do dia N é diferente da janela do dia N-1, para não bater sempre
      no mesmo horário em que a família não pode atender;
    * o canal alterna entre os disponíveis, cobrindo o máximo de vias possível.

    Devolve tuplas `(dia, sequencia, canal, janela, agendada_para)`.
    """
    canais = contato.canais()
    if not canais:
        return []

    agenda: list[tuple[int, int, Canal, Janela, datetime]] = []
    dia_corrente = proximo_dia_util(inicio)
    indice_canal = 0

    for dia in range(1, dias + 1):
        for sequencia in range(tentativas_por_dia):
            janela = ROTACAO_JANELAS[(dia - 1 + sequencia) % len(ROTACAO_JANELAS)]
            canal = canais[indice_canal % len(canais)]
            indice_canal += 1
            quando = datetime.combine(dia_corrente, HORARIO_JANELA[janela])
            agenda.append((dia, sequencia + 1, canal, janela, quando))
        dia_corrente = dia_corrente + timedelta(days=1)
    return agenda


def abrir_convocacao(
    db: Session,
    opcao: InscricaoOpcao,
    inscricao: Inscricao,
    responsavel: Responsavel,
    *,
    classificacao: int | None = None,
    da_lista_de_espera: bool = False,
    dias_tentativa: int = 3,
    prazo_validacao_dias_uteis: int = 3,
    momento: datetime | None = None,
) -> Convocacao:
    """Convoca uma criança para uma vaga e agenda as tentativas de contato.

    A opção muda para `Selecionado` (ou `Selecionado da lista`, quando vem da
    fila de espera) — sempre pelo `services.eventos`, para o relógio do painel
    da CRE começar a correr.
    """
    agora = momento or eventos.agora()
    nova_situacao = (
        SituacaoOpcao.SELECIONADO_DA_LISTA
        if da_lista_de_espera
        else SituacaoOpcao.SELECIONADO
    )
    eventos.mudar_situacao(
        db,
        opcao,
        nova_situacao,
        ator=Ator.SISTEMA,
        motivo="Vaga aberta — convocação iniciada",
        payload={"classificacao": classificacao},
        ocorrido_em=agora,
    )

    convocacao = Convocacao(
        opcao_id=opcao.id,
        inscricao_id=inscricao.id,
        unidade_id=opcao.unidade_id,
        classificacao=classificacao,
        status=str(StatusConvocacao.AGUARDANDO_CONTATO),
        dt_convocacao=agora,
        prazo_contato=proximo_dia_util(agora.date())
        + timedelta(days=max(0, dias_tentativa - 1)),
    )
    db.add(convocacao)
    db.flush()

    contato = contato_de(responsavel)
    if not contato.canais():
        # Sem nenhuma via de contato a convocação já nasce inviável. Marcar
        # explicitamente é melhor que deixar a vaga presa por 3 dias.
        responsavel.contato_invalido = True
        log.warning(
            "responsavel=%s sem canal de contato; convocacao=%s nasce inviável",
            responsavel.id,
            convocacao.id,
        )
        return convocacao

    for dia, sequencia, canal, janela, quando in montar_agenda(
        agora.date(), contato, dias=dias_tentativa
    ):
        db.add(
            ConvocacaoTentativa(
                convocacao_id=convocacao.id,
                dia=dia,
                sequencia=sequencia,
                canal=str(canal),
                janela=str(janela),
                agendada_para=quando,
                desfecho=str(DesfechoTentativa.AGENDADA),
            )
        )
    db.flush()
    return convocacao


def registrar_tentativa(
    db: Session,
    tentativa: ConvocacaoTentativa,
    desfecho: DesfechoTentativa | str,
    *,
    observacao: str | None = None,
    momento: datetime | None = None,
    prazo_validacao_dias_uteis: int = 3,
) -> Convocacao:
    """Registra o resultado de uma tentativa e avança o estado da convocação.

    Quando a família é localizada (`ATENDEU`), começa a contar o prazo de
    comparecimento em dias úteis e as tentativas restantes são canceladas.
    Quando o contato se revela inválido, o responsável é marcado para a fila de
    atualização cadastral — fechando o ciclo com o Gap de contatos
    desatualizados.
    """
    agora = momento or eventos.agora()
    tentativa.desfecho = str(desfecho)
    tentativa.executada_em = agora
    tentativa.observacao = observacao

    convocacao = tentativa.convocacao
    if str(desfecho) == str(DesfechoTentativa.ATENDEU):
        convocacao.status = str(StatusConvocacao.CONTATADO)
        convocacao.dt_contato = agora
        convocacao.prazo_validacao = somar_dias_uteis(
            agora.date(), prazo_validacao_dias_uteis
        )
        for outra in convocacao.tentativas:
            if outra.id != tentativa.id and outra.desfecho == str(
                DesfechoTentativa.AGENDADA
            ):
                outra.desfecho = str(DesfechoTentativa.AGENDADA)
                outra.observacao = "Cancelada — contato já estabelecido"
                outra.executada_em = agora
    elif str(desfecho) == str(DesfechoTentativa.CONTATO_INVALIDO):
        inscricao = db.get(Inscricao, convocacao.inscricao_id)
        if inscricao is not None:
            responsavel = inscricao.dependente.responsavel
            responsavel.contato_invalido = True
    db.flush()
    return convocacao


def tentativas_pendentes(
    db: Session, convocacao_id: int
) -> list[ConvocacaoTentativa]:
    return list(
        db.execute(
            select(ConvocacaoTentativa).where(
                ConvocacaoTentativa.convocacao_id == convocacao_id,
                ConvocacaoTentativa.desfecho == str(DesfechoTentativa.AGENDADA),
            )
        ).scalars()
    )


def validar(
    db: Session,
    convocacao: Convocacao,
    *,
    momento: datetime | None = None,
) -> None:
    """A família confirma a vaga.

    Além de fechar a convocação, cancela em cascata as demais opções do mesmo
    cadastro — a rotina que hoje o sistema faz e que precisa continuar valendo.
    """
    agora = momento or eventos.agora()
    convocacao.status = str(StatusConvocacao.VALIDADO)
    convocacao.dt_validacao = agora

    opcao = db.get(InscricaoOpcao, convocacao.opcao_id)
    if opcao is not None:
        eventos.mudar_situacao(
            db,
            opcao,
            SituacaoOpcao.CONFIRMADO,
            ator=Ator.FAMILIA,
            motivo="Matrícula confirmada pela família",
            ocorrido_em=agora,
        )
    cancelar_demais_opcoes(db, convocacao.inscricao_id, convocacao.opcao_id, agora)
    db.flush()


def recusar(
    db: Session,
    convocacao: Convocacao,
    *,
    motivo: str = "Recusada pela família",
    momento: datetime | None = None,
) -> None:
    """A família recusa a vaga, que volta a ficar disponível."""
    agora = momento or eventos.agora()
    convocacao.status = str(StatusConvocacao.RECUSADO)
    convocacao.motivo_encerramento = motivo
    opcao = db.get(InscricaoOpcao, convocacao.opcao_id)
    if opcao is not None:
        eventos.mudar_situacao(
            db,
            opcao,
            SituacaoOpcao.CANCELADO,
            ator=Ator.FAMILIA,
            motivo=motivo,
            ocorrido_em=agora,
        )
    db.flush()


def expirar(
    db: Session,
    convocacao: Convocacao,
    *,
    sem_contato: bool,
    momento: datetime | None = None,
) -> None:
    """Encerra a convocação por decurso de prazo.

    Distingue os dois motivos porque eles têm significados diferentes para a
    SME: *sem contato* aponta cadastro desatualizado (vira ação na app de
    Atualização Cadastral); *sem comparecimento* aponta desistência.
    """
    agora = momento or eventos.agora()
    if sem_contato:
        convocacao.status = str(StatusConvocacao.EXPIRADO_SEM_CONTATO)
        situacao = SituacaoOpcao.CANCELADO_PELO_SISTEMA
        motivo = "Família não localizada nas tentativas de contato"
    else:
        convocacao.status = str(StatusConvocacao.EXPIRADO_SEM_COMPARECIMENTO)
        situacao = SituacaoOpcao.CANCELADO_NA_CONFIRMACAO
        motivo = "Prazo de comparecimento vencido"

    convocacao.motivo_encerramento = motivo
    opcao = db.get(InscricaoOpcao, convocacao.opcao_id)
    if opcao is not None:
        eventos.mudar_situacao(
            db, opcao, situacao, ator=Ator.SISTEMA, motivo=motivo, ocorrido_em=agora
        )
    db.flush()


def cancelar_demais_opcoes(
    db: Session,
    inscricao_id: int,
    opcao_confirmada_id: int,
    momento: datetime | None = None,
) -> int:
    """Cancela as outras opções do cadastro quando uma vaga é confirmada.

    Devolve quantas opções foram canceladas. Situações terminais não são
    tocadas, para não sobrescrever o histórico.
    """
    agora = momento or eventos.agora()
    terminais = {
        str(SituacaoOpcao.CONFIRMADO),
        str(SituacaoOpcao.CANCELADO),
        str(SituacaoOpcao.CANCELADO_NA_CONFIRMACAO),
        str(SituacaoOpcao.CANCELADO_PELO_SISTEMA),
    }
    opcoes = db.execute(
        select(InscricaoOpcao).where(InscricaoOpcao.inscricao_id == inscricao_id)
    ).scalars()

    total = 0
    for opcao in opcoes:
        if opcao.id == opcao_confirmada_id or opcao.situacao in terminais:
            continue
        eventos.mudar_situacao(
            db,
            opcao,
            SituacaoOpcao.CANCELADO_NA_CONFIRMACAO,
            ator=Ator.SISTEMA,
            motivo="Vaga confirmada em outra unidade do mesmo cadastro",
            ocorrido_em=agora,
        )
        total += 1
    return total


def convocacoes_vencidas(
    db: Session, referencia: date | None = None
) -> list[Convocacao]:
    """Convocações cujo prazo venceu e que precisam ser encerradas.

    Cobre os dois casos: quem nunca foi localizado dentro da janela de
    tentativas e quem foi contatado mas não compareceu no prazo.
    """
    hoje = referencia or eventos.agora().date()
    abertas = db.execute(
        select(Convocacao).where(
            Convocacao.status.in_(
                [
                    str(StatusConvocacao.AGUARDANDO_CONTATO),
                    str(StatusConvocacao.CONTATADO),
                ]
            )
        )
    ).scalars()

    vencidas: list[Convocacao] = []
    for convocacao in abertas:
        if convocacao.status == str(StatusConvocacao.AGUARDANDO_CONTATO):
            if convocacao.prazo_contato and convocacao.prazo_contato < hoje:
                vencidas.append(convocacao)
        elif convocacao.prazo_validacao and convocacao.prazo_validacao < hoje:
            vencidas.append(convocacao)
    return vencidas

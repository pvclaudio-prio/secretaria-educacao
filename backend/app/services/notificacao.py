"""Geração de mensagens para pré-visualização.

Decisão explícita do MVP: **nada é enviado**. O botão gera o que seria o
e-mail, o SMS, a mensagem de WhatsApp e o roteiro da ligação, tudo persistido
em `Notificacao` como trilha de auditoria. Trocar isso por um gateway real é
acrescentar um adaptador — a interface já está no formato certo.

Há um teste (`test_nenhum_envio_real`) que faz monkeypatch em `smtplib.SMTP` e
no cliente HTTP e falha se qualquer caminho tentar enviar de fato.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.core.html_seguro import apenas_texto, sanitizar_html
from app.models.convocacao import Convocacao, Notificacao
from app.models.enums import Canal, StatusNotificacao
from app.models.inscricao import Inscricao, Responsavel

#: Limite de um SMS simples. Acima disso a operadora fatura como duas mensagens.
LIMITE_SMS = 160

TIPO_CONVOCACAO = "CONVOCACAO"
TIPO_ATUALIZACAO_CADASTRAL = "ATUALIZACAO_CADASTRAL"
TIPO_PRAZO_VENCENDO = "PRAZO_VENCENDO"


@dataclass(slots=True)
class Mensagem:
    """Uma mensagem pronta para exibição, ainda não persistida."""

    canal: Canal
    destino: str | None
    assunto: str | None
    corpo: str
    gerado_por_ia: bool = False


def _primeiro_nome(nome: str | None) -> str:
    return (nome or "responsável").strip().split(" ")[0].title()


def _data_br(valor: date | None) -> str:
    return valor.strftime("%d/%m/%Y") if valor else "a definir"


def _truncar_sms(texto: str) -> str:
    """Garante o limite de 160 caracteres sem cortar palavra no meio."""
    limpo = " ".join(texto.split())
    if len(limpo) <= LIMITE_SMS:
        return limpo
    corte = limpo[: LIMITE_SMS - 1]
    if " " in corte:
        corte = corte.rsplit(" ", 1)[0]
    return corte + "."


def montar_convocacao(
    responsavel: Responsavel,
    inscricao: Inscricao,
    convocacao: Convocacao,
    unidade_nome: str,
    *,
    corpo_ia: dict | None = None,
) -> list[Mensagem]:
    """Monta as quatro peças da convocação.

    Quando o agente de IA está disponível, `corpo_ia` traz o texto redigido por
    ele; o template estático continua como base e como fallback, para que a
    ausência da API nunca bloqueie a convocação.
    """
    nome = _primeiro_nome(responsavel.nome)
    crianca = inscricao.dependente.nome if inscricao.dependente else "sua criança"
    prazo = _data_br(convocacao.prazo_validacao or convocacao.prazo_contato)
    protocolo = inscricao.protocolo

    if corpo_ia:
        email_corpo = corpo_ia.get("email") or ""
        sms_corpo = _truncar_sms(corpo_ia.get("sms") or "")
        whats_corpo = corpo_ia.get("whatsapp") or ""
        roteiro = corpo_ia.get("telefone") or ""
        por_ia = True
    else:
        email_corpo = (
            f"<p>Olá, {nome}.</p>"
            f"<p>Temos uma <strong>vaga de creche</strong> para "
            f"<strong>{crianca}</strong> na unidade <strong>{unidade_nome}</strong>.</p>"
            f"<p>Para garantir a matrícula, compareça à unidade até "
            f"<strong>{prazo}</strong>, levando os documentos do candidato e do "
            f"responsável.</p>"
            f"<p>Protocolo da inscrição: <strong>{protocolo}</strong>.</p>"
            f"<p>Se não comparecer no prazo, a vaga será oferecida ao próximo "
            f"candidato da lista.</p>"
            f"<p>Secretaria Municipal de Educação do Rio de Janeiro</p>"
        )
        sms_corpo = _truncar_sms(
            f"SME-Rio: vaga de creche para {crianca} em {unidade_nome}. "
            f"Compareca ate {prazo}. Protocolo {protocolo}."
        )
        whats_corpo = (
            f"Olá, {nome}! 👋\n\n"
            f"Temos uma *vaga de creche* para *{crianca}*.\n\n"
            f"🏫 Unidade: {unidade_nome}\n"
            f"📅 Compareça até: {prazo}\n"
            f"🔖 Protocolo: {protocolo}\n\n"
            f"Leve os documentos do candidato e do responsável. "
            f"Se não comparecer no prazo, a vaga passa para o próximo da lista."
        )
        roteiro = (
            f"ROTEIRO DE LIGAÇÃO\n"
            f"1. Confirmar que fala com {responsavel.nome}.\n"
            f"2. Informar: vaga de creche disponível para {crianca} "
            f"na unidade {unidade_nome}.\n"
            f"3. Informar o prazo de comparecimento: {prazo}.\n"
            f"4. Listar os documentos necessários.\n"
            f"5. Confirmar o protocolo {protocolo}.\n"
            f"6. Perguntar se o telefone e o e-mail seguem atualizados.\n"
            f"7. Registrar o desfecho no painel."
        )
        por_ia = False

    telefone = responsavel.celular or responsavel.telefone
    return [
        Mensagem(Canal.EMAIL, responsavel.email, "Vaga de creche disponível — SME-Rio", email_corpo, por_ia),
        Mensagem(Canal.SMS, telefone, None, sms_corpo, por_ia),
        Mensagem(Canal.WHATSAPP, responsavel.celular, None, whats_corpo, por_ia),
        Mensagem(Canal.TELEFONE, telefone, "Roteiro de ligação", roteiro, por_ia),
    ]


def montar_atualizacao_cadastral(
    responsavel: Responsavel,
    dias_sem_interacao: int | None,
    link: str,
    *,
    corpo_ia: dict | None = None,
) -> list[Mensagem]:
    """Lembrete para o responsável conferir os dados de contato.

    Contato desatualizado é a causa direta da convocação demorada e das vagas
    ociosas no início do ano.
    """
    nome = _primeiro_nome(responsavel.nome)
    tempo = (
        f"há mais de {dias_sem_interacao} dias"
        if dias_sem_interacao
        else "há bastante tempo"
    )

    if corpo_ia:
        email_corpo = corpo_ia.get("email") or ""
        sms_corpo = _truncar_sms(corpo_ia.get("sms") or "")
        whats_corpo = corpo_ia.get("whatsapp") or ""
        roteiro = corpo_ia.get("telefone") or ""
        por_ia = True
    else:
        email_corpo = (
            f"<p>Olá, {nome}.</p>"
            f"<p>Notamos que você não acessa a plataforma de inscrição de creche "
            f"{tempo}.</p>"
            f"<p>Se uma vaga surgir para a sua criança, precisamos conseguir falar "
            f"com você rapidamente — o prazo de resposta é curto.</p>"
            # O endereço vai como texto, não como <a>: a sanitização de saída
            # não abre allowlist para âncora, e um link em texto puro é legível
            # no preview e imune a href malicioso.
            f"<p>Confira e atualize seus dados de contato em: "
            f"<strong>{link}</strong></p>"
            f"<p>Leva menos de dois minutos.</p>"
            f"<p>Secretaria Municipal de Educação do Rio de Janeiro</p>"
        )
        sms_corpo = _truncar_sms(
            f"SME-Rio: confirme seus dados de contato para nao perder a vaga de "
            f"creche. Acesse: {link}"
        )
        whats_corpo = (
            f"Olá, {nome}! 👋\n\n"
            f"Faz um tempo que não temos contato ({tempo}).\n\n"
            f"Se abrir uma vaga de creche, precisamos falar com você rápido — "
            f"o prazo de resposta é curto.\n\n"
            f"✅ Confira seus dados: {link}\n\n"
            f"Leva menos de 2 minutos."
        )
        roteiro = (
            f"ROTEIRO DE LIGAÇÃO — ATUALIZAÇÃO CADASTRAL\n"
            f"1. Confirmar que fala com {responsavel.nome}.\n"
            f"2. Explicar que é uma conferência de dados, não uma convocação.\n"
            f"3. Confirmar telefone, celular e e-mail.\n"
            f"4. Confirmar endereço e CEP (afeta as opções de creche próximas).\n"
            f"5. Registrar a atualização no painel."
        )
        por_ia = False

    telefone = responsavel.celular or responsavel.telefone
    return [
        Mensagem(Canal.EMAIL, responsavel.email, "Confirme seus dados — SME-Rio", email_corpo, por_ia),
        Mensagem(Canal.SMS, telefone, None, sms_corpo, por_ia),
        Mensagem(Canal.WHATSAPP, responsavel.celular, None, whats_corpo, por_ia),
        Mensagem(Canal.TELEFONE, telefone, "Roteiro de ligação", roteiro, por_ia),
    ]


def persistir(
    db: Session,
    mensagens: list[Mensagem],
    *,
    tipo: str,
    responsavel_id: int | None = None,
    inscricao_id: int | None = None,
    convocacao_id: int | None = None,
    metadados: dict | None = None,
) -> list[Notificacao]:
    """Grava as mensagens com status GERADA. Nenhum envio acontece aqui."""
    registros: list[Notificacao] = []
    for mensagem in mensagens:
        # Sanitiza na borda de saída: o corpo pode ter sido redigido pelo
        # agente, e texto de modelo não é HTML confiável. E-mail passa por
        # allowlist de tags; os demais canais são texto puro.
        corpo = (
            sanitizar_html(mensagem.corpo)
            if mensagem.canal == Canal.EMAIL
            else apenas_texto(mensagem.corpo)
        )
        registro = Notificacao(
            canal=str(mensagem.canal),
            tipo=tipo,
            responsavel_id=responsavel_id,
            inscricao_id=inscricao_id,
            convocacao_id=convocacao_id,
            destino=mensagem.destino,
            assunto=mensagem.assunto,
            corpo=corpo,
            status=str(StatusNotificacao.GERADA),
            gerado_por_ia=mensagem.gerado_por_ia,
            metadados=metadados,
        )
        db.add(registro)
        registros.append(registro)
    db.flush()
    return registros


def marcar_visualizada(db: Session, notificacao: Notificacao) -> Notificacao:
    """Registra que a equipe abriu a pré-visualização."""
    from app.services.eventos import agora

    notificacao.status = str(StatusNotificacao.VISUALIZADA)
    notificacao.visualizado_em = agora()
    db.flush()
    return notificacao

"""Cálculo e explicação da pontuação de vulnerabilidade.

A régua muda a cada processo — em 2024 a SME redesenhou o questionário (das 13
perguntas de 2023, só 3 sobreviveram) e em 2025 o CadÚnico virou isoladamente o
critério de maior peso, com 51 pontos. A pergunta sobre deficiência da criança
valia 100 pontos de 2021 a 2023 e passou a 25 em 2024.

Por isso nada aqui é constante: todo peso vem de `processo_pergunta`, sempre do
processo a que a inscrição pertence. Este módulo também produz a **memória de
cálculo** que fecha o Gap 4 — explicar à família de onde saiu a sua pontuação e
por que a posição mudou de um ano para outro.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.inscricao import Inscricao, InscricaoResposta
from app.models.processo import ProcessoPergunta


@dataclass(slots=True)
class LinhaMemoria:
    """Uma linha da memória de cálculo: o que foi respondido e quanto valeu."""

    processo_pergunta_id: int
    perg_id: int
    texto: str
    ordem: int
    peso: int
    is_criterio_desempate: bool
    respondeu_sim: bool
    confirmado: bool
    origem_confirmacao: str
    pontos_declarados: int
    pontos_confirmados: int


@dataclass(slots=True)
class MemoriaCalculo:
    """Conta completa da pontuação de uma inscrição."""

    inscricao_id: int
    processo_id: int
    ano: int
    linhas: list[LinhaMemoria] = field(default_factory=list)

    @property
    def total_declarado(self) -> int:
        return sum(linha.pontos_declarados for linha in self.linhas)

    @property
    def total_confirmado(self) -> int:
        return sum(linha.pontos_confirmados for linha in self.linhas)

    @property
    def criterios_desempate(self) -> list[LinhaMemoria]:
        """Critérios de desempate marcados como Sim, na ordem do formulário."""
        return [
            linha
            for linha in self.linhas
            if linha.is_criterio_desempate and linha.respondeu_sim
        ]


def regua_do_processo(db: Session, processo_id: int) -> list[ProcessoPergunta]:
    """As perguntas e pesos vigentes no processo, na ordem de exibição."""
    return list(
        db.execute(
            select(ProcessoPergunta)
            .where(ProcessoPergunta.processo_id == processo_id)
            .order_by(ProcessoPergunta.ordem, ProcessoPergunta.id)
        ).scalars()
    )


def calcular(
    respostas: dict[int, tuple[bool, bool]],
    regua: list[ProcessoPergunta],
) -> tuple[int, int]:
    """Soma os pontos declarados e os confirmados.

    `respostas` mapeia `processo_pergunta_id` para `(respondeu_sim, confirmado)`.
    Devolve `(total_declarado, total_confirmado)`. Critérios de desempate valem
    0 ponto por definição e não entram em nenhuma das somas.
    """
    declarado = confirmado = 0
    for pergunta in regua:
        sim, ok = respostas.get(pergunta.id, (False, False))
        if not sim:
            continue
        declarado += pergunta.pontuacao
        if ok:
            confirmado += pergunta.pontuacao
    return declarado, confirmado


def montar_memoria(db: Session, inscricao: Inscricao) -> MemoriaCalculo:
    """Memória de cálculo completa de uma inscrição.

    Inclui as perguntas não respondidas, com 0 ponto: a família precisa ver
    também o que deixou de pontuar, não só o que pontuou.
    """
    regua = regua_do_processo(db, inscricao.processo_id)
    dadas = {r.processo_pergunta_id: r for r in inscricao.respostas}

    memoria = MemoriaCalculo(
        inscricao_id=inscricao.id,
        processo_id=inscricao.processo_id,
        ano=inscricao.processo.ano if hasattr(inscricao, "processo") else 0,
    )
    for pergunta in regua:
        resposta: InscricaoResposta | None = dadas.get(pergunta.id)
        sim = bool(resposta and resposta.resposta)
        ok = bool(resposta and resposta.confirmado)
        memoria.linhas.append(
            LinhaMemoria(
                processo_pergunta_id=pergunta.id,
                perg_id=pergunta.pergunta.perg_id if pergunta.pergunta else 0,
                texto=pergunta.texto,
                ordem=pergunta.ordem,
                peso=pergunta.pontuacao,
                is_criterio_desempate=pergunta.is_criterio_desempate,
                respondeu_sim=sim,
                confirmado=ok,
                origem_confirmacao=(
                    resposta.origem_confirmacao if resposta else "DECLARADO"
                ),
                pontos_declarados=pergunta.pontuacao if sim else 0,
                pontos_confirmados=pergunta.pontuacao if sim and ok else 0,
            )
        )
    return memoria


def recalcular_inscricao(db: Session, inscricao: Inscricao) -> int:
    """Recalcula e grava `pontuacao_total`. Devolve o novo valor.

    Chamado sempre que uma resposta é confirmada — pelo agente de IA ou pela
    revisão manual da CRE —, porque a confirmação muda a pontuação efetiva.
    """
    regua = regua_do_processo(db, inscricao.processo_id)
    respostas = {
        r.processo_pergunta_id: (r.resposta, r.confirmado) for r in inscricao.respostas
    }
    declarado, _confirmado = calcular(respostas, regua)
    inscricao.pontuacao_total = declarado
    return declarado


def carregar_inscricao_completa(db: Session, inscricao_id: int) -> Inscricao | None:
    """Inscrição com respostas, régua e opções já carregadas."""
    return db.execute(
        select(Inscricao)
        .where(Inscricao.id == inscricao_id)
        .options(
            selectinload(Inscricao.respostas),
            selectinload(Inscricao.opcoes),
        )
    ).scalar_one_or_none()

"""Processos seletivos e a régua de pontuação versionada (Gap 4)."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.deps import get_db, obter_processo
from app.models.inscricao import InscricaoResposta
from app.models.processo import Processo, ProcessoPergunta
from app.schemas.comum import PerguntaAtualizacao, PerguntaSaida, ProcessoSaida

router = APIRouter(prefix="/processos", tags=["Processos e Régua"])


@router.get("", response_model=list[ProcessoSaida])
def listar(db: Session = Depends(get_db)) -> list[Processo]:
    return list(db.execute(select(Processo).order_by(Processo.ano)).scalars())


@router.get("/vigente", response_model=ProcessoSaida)
def vigente(db: Session = Depends(get_db)) -> Processo:
    processo = db.execute(
        select(Processo).where(Processo.vigente.is_(True))
    ).scalar_one_or_none()
    if processo is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "nenhum processo vigente configurado"
        )
    return processo


@router.get("/{processo_id}/regua", response_model=list[PerguntaSaida])
def regua(processo_id: int, db: Session = Depends(get_db)) -> list[ProcessoPergunta]:
    """A régua daquele processo, com os pesos que valiam naquele ano."""
    obter_processo(db, processo_id)
    return list(
        db.execute(
            select(ProcessoPergunta)
            .where(ProcessoPergunta.processo_id == processo_id)
            .order_by(ProcessoPergunta.ordem, ProcessoPergunta.id)
        ).scalars()
    )


@router.put("/{processo_id}/regua/{pergunta_id}", response_model=PerguntaSaida)
def atualizar_pergunta(
    processo_id: int,
    pergunta_id: int,
    dados: PerguntaAtualizacao,
    db: Session = Depends(get_db),
) -> ProcessoPergunta:
    """Ajusta peso, ordem ou texto de um critério.

    Editar régua de processo que já tem inscrição mudaria a pontuação de quem
    já se inscreveu, então isso é bloqueado: a régua de um processo em
    andamento é imutável, e a parametrização acontece antes da abertura.
    """
    obter_processo(db, processo_id)
    pergunta = db.get(ProcessoPergunta, pergunta_id)
    if pergunta is None or pergunta.processo_id != processo_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "pergunta não encontrada")

    usadas = db.execute(
        select(InscricaoResposta.id)
        .where(InscricaoResposta.processo_pergunta_id == pergunta_id)
        .limit(1)
    ).scalar_one_or_none()
    if usadas is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "este critério já foi respondido por inscrições deste processo; "
            "alterar o peso mudaria a pontuação de quem já se inscreveu",
        )

    if dados.pontuacao is not None:
        pergunta.pontuacao = dados.pontuacao
    if dados.ordem is not None:
        pergunta.ordem = dados.ordem
    if dados.texto is not None:
        pergunta.texto = dados.texto.strip()
    if dados.is_criterio_desempate is not None:
        pergunta.is_criterio_desempate = dados.is_criterio_desempate

    db.commit()
    db.refresh(pergunta)
    return pergunta


@router.get("/regua/comparar", response_model=dict)
def comparar_reguas(
    ano_a: int, ano_b: int, db: Session = Depends(get_db)
) -> dict:
    """Compara a régua de dois anos — o coração do Gap 4.

    O briefing registra que os pesos foram revisados em 2024 e de novo em 2025,
    *"dificultando explicar às famílias por que sua posição mudou de um ano
    para outro"*. Este comparativo mostra, critério a critério, o que entrou,
    o que saiu e o que mudou de peso.
    """
    processos = {
        p.ano: p
        for p in db.execute(
            select(Processo).where(Processo.ano.in_([ano_a, ano_b]))
        ).scalars()
    }
    faltando = [ano for ano in (ano_a, ano_b) if ano not in processos]
    if faltando:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"processo(s) não encontrado(s): {faltando}"
        )

    def carregar(ano: int) -> dict[int, ProcessoPergunta]:
        registros = db.execute(
            select(ProcessoPergunta).where(
                ProcessoPergunta.processo_id == processos[ano].id
            )
        ).scalars()
        return {r.pergunta.perg_id: r for r in registros}

    regua_a, regua_b = carregar(ano_a), carregar(ano_b)
    todos = sorted(set(regua_a) | set(regua_b))

    linhas = []
    for perg_id in todos:
        a, b = regua_a.get(perg_id), regua_b.get(perg_id)
        if a and b:
            mudanca = (
                "PESO_ALTERADO" if a.pontuacao != b.pontuacao else "MANTIDO"
            )
        elif b:
            mudanca = "CRIADO"
        else:
            mudanca = "REMOVIDO"
        linhas.append(
            {
                "perg_id": perg_id,
                "texto": (b or a).texto,
                "mudanca": mudanca,
                f"peso_{ano_a}": a.pontuacao if a else None,
                f"peso_{ano_b}": b.pontuacao if b else None,
                "delta": (
                    (b.pontuacao - a.pontuacao) if (a and b) else None
                ),
            }
        )

    ordem = {"PESO_ALTERADO": 0, "REMOVIDO": 1, "CRIADO": 2, "MANTIDO": 3}
    linhas.sort(key=lambda linha: (ordem[linha["mudanca"]], -abs(linha["delta"] or 0)))

    return {
        "ano_a": ano_a,
        "ano_b": ano_b,
        "soma_pesos": {
            str(ano_a): sum(p.pontuacao for p in regua_a.values()),
            str(ano_b): sum(p.pontuacao for p in regua_b.values()),
        },
        "criterios": len(todos),
        "mantidos": sum(1 for linha in linhas if linha["mudanca"] == "MANTIDO"),
        "alterados": sum(
            1 for linha in linhas if linha["mudanca"] == "PESO_ALTERADO"
        ),
        "criados": sum(1 for linha in linhas if linha["mudanca"] == "CRIADO"),
        "removidos": sum(1 for linha in linhas if linha["mudanca"] == "REMOVIDO"),
        "linhas": linhas,
        "leitura": (
            f"Entre {ano_a} e {ano_b}, "
            f"{sum(1 for linha in linhas if linha['mudanca'] == 'REMOVIDO')} critério(s) "
            f"saíram, {sum(1 for linha in linhas if linha['mudanca'] == 'CRIADO')} "
            f"entraram e "
            f"{sum(1 for linha in linhas if linha['mudanca'] == 'PESO_ALTERADO')} "
            f"mudaram de peso. Comparar a posição de uma criança entre esses dois "
            f"anos exige olhar a régua de cada um."
        ),
    }


@router.post("/{processo_id}/vigente", response_model=ProcessoSaida)
def tornar_vigente(processo_id: int, db: Session = Depends(get_db)) -> Processo:
    """Define qual processo recebe as novas inscrições."""
    processo = obter_processo(db, processo_id)
    for outro in db.execute(select(Processo)).scalars():
        outro.vigente = outro.id == processo.id
    db.commit()
    db.refresh(processo)
    return processo


@router.put("/{processo_id}/calendario", response_model=ProcessoSaida)
def atualizar_calendario(
    processo_id: int,
    dados: dict = Body(...),
    db: Session = Depends(get_db),
) -> Processo:
    """Ajusta datas e prazos do processo."""
    processo = obter_processo(db, processo_id)
    campos = (
        "dt_inscricao_ini",
        "dt_inscricao_fim",
        "dt_classificacao",
        "dt_resultado",
        "dt_confirmacao_ini",
        "dt_confirmacao_fim",
        "prazo_validacao_dias_uteis",
        "dias_tentativa_contato",
        "seed_desempate",
    )
    from datetime import date as tipo_data

    for campo in campos:
        if campo not in dados:
            continue
        valor = dados[campo]
        if campo.startswith("dt_") and isinstance(valor, str):
            valor = tipo_data.fromisoformat(valor)
        setattr(processo, campo, valor)

    db.commit()
    db.refresh(processo)
    return processo

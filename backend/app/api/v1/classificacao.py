"""Classificação e simulação comparativa de políticas — o Eixo 2."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.deps import get_db, obter_processo
from app.models.analitico import Simulacao, SimulacaoResultado
from app.models.enums import Politica
from app.services import classificacao as servico
from app.services import simulacao as servico_simulacao

router = APIRouter(prefix="/classificacao", tags=["Classificação e Simulação"])


@router.post("/processos/{processo_id}/executar", response_model=dict)
def executar(
    processo_id: int,
    politica: str = Query(default=str(Politica.DIFERIDA)),
    abrir_convocacoes: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict:
    """Roda a classificação e persiste o resultado.

    Recusa-se a gravar resultado que viole as invariantes — nenhuma criança com
    duas vagas, nenhuma unidade acima da capacidade. Num processo público é
    preferível falhar visível a persistir uma fila inválida.
    """
    processo = obter_processo(db, processo_id)
    try:
        resumo = servico.classificar(
            db, processo, politica=politica, abrir_convocacoes=abrir_convocacoes
        )
    except servico.ClassificacaoInvalida as erro:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(erro)) from erro
    except ValueError as erro:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(erro)) from erro

    db.commit()
    return resumo.como_dict()


@router.post("/simular/historico/{ano}", response_model=dict)
def simular_historico(
    ano: int,
    seed: int = Query(default=42),
    limite_criancas: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
) -> dict:
    """Compara as duas políticas sobre um ano real de 2021 a 2025.

    Esta é a evidência que responde ao Eixo 2. A política atual é implementada
    de propósito, com o defeito que ela tem hoje: sem isso a comparação seria
    autoelogio.
    """
    if ano not in (2021, 2022, 2023, 2024, 2025):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "a base histórica cobre apenas 2021 a 2025",
        )

    cenario = servico_simulacao.montar_cenario_historico(
        db, ano, limite_criancas=limite_criancas
    )
    if not cenario.candidatos:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"sem dados históricos carregados para {ano}",
        )

    comparativo = servico_simulacao.comparar(
        db, cenario, seed=seed, ano_historico=ano
    )
    comparativo["desfecho_real"] = servico_simulacao.desfecho_real(db, ano)
    db.commit()
    return comparativo


@router.post("/simular/processo/{processo_id}", response_model=dict)
def simular_processo(
    processo_id: int,
    seed: int = Query(default=42),
    db: Session = Depends(get_db),
) -> dict:
    """Compara as duas políticas sobre as inscrições vivas de um processo."""
    processo = obter_processo(db, processo_id)
    cenario = servico_simulacao.montar_cenario_processo(db, processo.id)
    if not cenario.candidatos:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "nenhuma inscrição neste processo"
        )
    comparativo = servico_simulacao.comparar(
        db, cenario, seed=seed, processo_id=processo.id
    )
    db.commit()
    return comparativo


@router.get("/simulacoes/ultima", response_model=dict)
def ultima_simulacao(
    ano_historico: int | None = Query(default=None),
    processo_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    """Devolve a última comparação salva para o escopo, sem recalcular nada.

    Permite que a tela mostre o resultado assim que abre, sem depender de o
    usuário clicar em "Rodar comparação" a cada visita.
    """
    if not ano_historico and not processo_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "informe ano_historico ou processo_id",
        )

    comparativo = servico_simulacao.buscar_ultima(
        db, ano_historico=ano_historico, processo_id=processo_id
    )
    if comparativo is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "nenhuma simulação salva para este escopo"
        )

    if ano_historico:
        comparativo["desfecho_real"] = servico_simulacao.desfecho_real(db, ano_historico)
    return comparativo


@router.get("/simulacoes", response_model=list[dict])
def listar_simulacoes(
    limite: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)
) -> list[dict]:
    """Histórico de simulações executadas."""
    registros = db.execute(
        select(Simulacao).order_by(Simulacao.criado_em.desc()).limit(limite)
    ).scalars()
    saida = []
    for simulacao in registros:
        resultados = db.execute(
            select(SimulacaoResultado).where(
                SimulacaoResultado.simulacao_id == simulacao.id
            )
        ).scalars()
        saida.append(
            {
                "id": simulacao.id,
                "escopo": simulacao.escopo,
                "ano_historico": simulacao.ano_historico,
                "processo_id": simulacao.processo_id,
                "criado_em": simulacao.criado_em,
                "duracao_s": simulacao.duracao_s,
                "parametros": simulacao.parametros,
                "resultados": {
                    r.politica: {
                        "criancas": r.criancas,
                        "vagas_ofertadas": r.vagas_ofertadas,
                        "vagas_preenchidas": r.vagas_preenchidas,
                        "vagas_fantasma": r.vagas_fantasma,
                        "criancas_multi_vaga": r.criancas_multi_vaga,
                        "cancelamentos_previstos": r.cancelamentos_previstos,
                        "sem_vaga": r.sem_vaga,
                        "ordem_media_atendida": r.ordem_media_atendida,
                        "distancia_mediana_km": r.distancia_mediana_km,
                    }
                    for r in resultados
                },
            }
        )
    return saida


@router.post("/processos/{processo_id}/vencidas", response_model=dict)
def processar_vencidas(processo_id: int, db: Session = Depends(get_db)) -> dict:
    """Encerra convocações vencidas e mantém o fluxo contínuo rodando."""
    processo = obter_processo(db, processo_id)
    resultado = servico.processar_vencidas(db, processo)
    db.commit()
    return resultado


@router.get("/politicas", response_model=list[dict])
def politicas() -> list[dict]:
    """As duas lógicas comparadas, com o que cada uma significa."""
    return [
        {
            "codigo": str(Politica.ATUAL),
            "nome": "Lógica atual (por unidade)",
            "descricao": (
                "Cada unidade classifica sua fila de forma independente. O mesmo "
                "CPF pode ser selecionado em até 5 unidades ao mesmo tempo, cada "
                "uma com sua janela de 3 dias."
            ),
            "efeito": (
                "Vagas ficam bloqueadas por quem já tem outra, e viram "
                "cancelamento semanas depois."
            ),
        },
        {
            "codigo": str(Politica.DIFERIDA),
            "nome": "Aceitação diferida por CPF",
            "descricao": (
                "Cada criança propõe às suas opções em ordem de preferência e o "
                "pool de vagas retém provisoriamente os melhores classificados, "
                "devolvendo o excedente à fila."
            ),
            "efeito": (
                "Cada criança termina com no máximo uma vaga. A vaga fantasma "
                "deixa de existir por construção, não por limpeza posterior."
            ),
        },
    ]

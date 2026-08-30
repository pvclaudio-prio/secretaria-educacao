"""Execução da classificação: leva o resultado da política para o banco.

Enquanto `alocacao` trabalha só com estruturas em memória — o que mantém os
testes rápidos e a simulação barata — este módulo é a ponte com a realidade:
persiste as atribuições, atualiza a ocupação das ofertas, registra os eventos
de transição e abre as convocações.

Atende também a exigência explícita do Eixo 2 de não *"comprometer o fluxo
contínuo de matrículas"*: `reclassificar_incremental` roda quando uma vaga se
abre no meio do ano, sem refazer o processo inteiro e sem tocar em quem já
confirmou.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.logging_conf import get_logger
from app.models.enums import Ator, Politica, SituacaoOpcao, StatusConvocacao
from app.models.inscricao import Inscricao, InscricaoOpcao
from app.models.processo import Processo
from app.models.rede import Oferta
from app.services import convocacao as servico_convocacao
from app.services import eventos
from app.services.alocacao import (
    Candidato,
    OpcaoCandidato,
    Pool,
    ResultadoAlocacao,
    alocar,
    verificar_invariantes,
)
from app.services.simulacao import chave_pool

log = get_logger(__name__)


class ClassificacaoInvalida(RuntimeError):
    """O resultado violou uma invariante e não pode ser persistido."""


@dataclass(slots=True)
class ResumoClassificacao:
    processo_id: int
    politica: str
    criancas: int
    vagas_ofertadas: int
    alocados: int
    em_espera: int
    sem_vaga: int
    convocacoes_abertas: int
    rodadas: int
    duracao_s: float

    def como_dict(self) -> dict:
        return {
            "processo_id": self.processo_id,
            "politica": self.politica,
            "criancas": self.criancas,
            "vagas_ofertadas": self.vagas_ofertadas,
            "alocados": self.alocados,
            "em_espera": self.em_espera,
            "sem_vaga": self.sem_vaga,
            "vagas_ociosas": self.vagas_ofertadas - self.alocados,
            "convocacoes_abertas": self.convocacoes_abertas,
            "rodadas": self.rodadas,
            "duracao_s": self.duracao_s,
        }


def _carregar_pools(db: Session, ano: int) -> dict[str, Pool]:
    pools: dict[str, Pool] = {}
    for oferta in db.execute(select(Oferta).where(Oferta.ano == ano)).scalars():
        chave = chave_pool(oferta.unidade_id, oferta.grupamento, oferta.turno)
        pools[chave] = Pool(
            chave=chave,
            vagas=oferta.vagas_total,
            unidade_id=oferta.unidade_id,
            grupamento=oferta.grupamento,
            turno=oferta.turno,
        )
    return pools


def _carregar_candidatos(
    db: Session, processo: Processo, *, apenas_disputaveis: bool = True
) -> list[Candidato]:
    """Monta os candidatos a partir das inscrições vivas.

    Quem já confirmou matrícula fica de fora: sua vaga não volta ao pool e sua
    criança não disputa outra. É o que garante que a reclassificação contínua
    não desfaça matrícula feita.
    """
    situacoes_disputaveis = {
        str(SituacaoOpcao.ATIVO),
        str(SituacaoOpcao.LISTA_DE_ESPERA),
    }
    inscricoes = db.execute(
        select(Inscricao)
        .where(Inscricao.processo_id == processo.id)
        .options(selectinload(Inscricao.opcoes), selectinload(Inscricao.respostas))
    ).scalars()

    candidatos: list[Candidato] = []
    for inscricao in inscricoes:
        if any(
            o.situacao == str(SituacaoOpcao.CONFIRMADO) for o in inscricao.opcoes
        ):
            continue
        opcoes = [
            OpcaoCandidato(
                ordem=o.ordem,
                pool=chave_pool(o.unidade_id, inscricao.grupamento, inscricao.turno),
                distancia_km=o.distancia_km,
                opcao_id=o.id,
            )
            for o in sorted(inscricao.opcoes, key=lambda o: o.ordem)
            if not apenas_disputaveis or o.situacao in situacoes_disputaveis
        ]
        if not opcoes:
            continue
        criterios = sum(
            1
            for r in inscricao.respostas
            if r.resposta and r.processo_pergunta.is_criterio_desempate
        )
        candidatos.append(
            Candidato(
                chave=inscricao.protocolo,
                pontuacao=inscricao.pontuacao_total,
                opcoes=opcoes,
                criterios_desempate=criterios,
                criado_em=(
                    inscricao.dt_criacao.replace(tzinfo=None)
                    if inscricao.dt_criacao
                    else None
                ),
                inscricao_id=inscricao.id,
            )
        )
    return candidatos


def _persistir(
    db: Session,
    processo: Processo,
    resultado: ResultadoAlocacao,
    pools: dict[str, Pool],
    *,
    abrir_convocacoes: bool,
    momento: datetime,
) -> int:
    """Grava atribuições e filas, e abre as convocações."""
    ocupacao: dict[str, int] = {}
    convocacoes = 0

    for atribuicao in resultado.atribuicoes:
        if atribuicao.opcao_id is None:
            continue
        opcao = db.get(InscricaoOpcao, atribuicao.opcao_id)
        if opcao is None:
            continue
        opcao.classificacao = atribuicao.classificacao
        inscricao = db.get(Inscricao, atribuicao.inscricao_id)
        if inscricao is None:
            continue

        ocupacao[atribuicao.pool] = ocupacao.get(atribuicao.pool, 0) + 1

        if abrir_convocacoes:
            servico_convocacao.abrir_convocacao(
                db,
                opcao,
                inscricao,
                inscricao.dependente.responsavel,
                classificacao=atribuicao.classificacao,
                dias_tentativa=processo.dias_tentativa_contato,
                prazo_validacao_dias_uteis=processo.prazo_validacao_dias_uteis,
                momento=momento,
            )
            convocacoes += 1
        else:
            eventos.mudar_situacao(
                db,
                opcao,
                SituacaoOpcao.SELECIONADO,
                ator=Ator.SISTEMA,
                motivo="Classificação executada",
                payload={"classificacao": atribuicao.classificacao},
                ocorrido_em=momento,
            )

    # Quem não foi alocado em nenhuma opção entra na lista de espera de todas
    # as que escolheu — é assim que a fila por unidade se forma.
    atendidos = resultado.candidatos_atendidos
    alocadas = {a.opcao_id for a in resultado.atribuicoes}
    for chave, fila in resultado.espera.items():
        posicoes = {protocolo: i + 1 for i, protocolo in enumerate(fila)}
        if not posicoes:
            continue
        for inscricao in db.execute(
            select(Inscricao)
            .where(Inscricao.protocolo.in_(list(posicoes)))
            .options(selectinload(Inscricao.opcoes))
        ).scalars():
            if inscricao.protocolo in atendidos:
                continue
            for opcao in inscricao.opcoes:
                if opcao.id in alocadas:
                    continue
                pool = chave_pool(
                    opcao.unidade_id, inscricao.grupamento, inscricao.turno
                )
                if pool != chave:
                    continue
                opcao.classificacao = posicoes[inscricao.protocolo]
                eventos.mudar_situacao(
                    db,
                    opcao,
                    SituacaoOpcao.LISTA_DE_ESPERA,
                    ator=Ator.SISTEMA,
                    motivo="Classificado em lista de espera",
                    payload={"posicao": posicoes[inscricao.protocolo]},
                    ocorrido_em=momento,
                )

    # Sincroniza a ocupação das ofertas com o que foi efetivamente alocado.
    for chave, pool in pools.items():
        if pool.unidade_id is None:
            continue
        oferta = db.execute(
            select(Oferta).where(
                Oferta.unidade_id == pool.unidade_id,
                Oferta.ano == processo.ano,
                Oferta.grupamento == pool.grupamento,
                Oferta.turno == pool.turno,
            )
        ).scalar_one_or_none()
        if oferta is not None:
            oferta.vagas_ocupadas = ocupacao.get(chave, 0)

    db.flush()
    return convocacoes


def classificar(
    db: Session,
    processo: Processo,
    *,
    politica: str = str(Politica.DIFERIDA),
    abrir_convocacoes: bool = True,
    momento: datetime | None = None,
) -> ResumoClassificacao:
    """Executa a classificação do processo e persiste o resultado.

    Recusa-se a gravar um resultado que viole as invariantes — nenhuma criança
    com duas vagas, nenhum pool acima da capacidade. Num processo público é
    preferível falhar alto e visível a persistir uma fila inválida.
    """
    import time

    inicio = time.perf_counter()
    agora = momento or eventos.agora()

    pools = _carregar_pools(db, processo.ano)
    candidatos = _carregar_candidatos(db, processo)
    if not pools:
        raise ClassificacaoInvalida(
            f"nenhuma oferta cadastrada para {processo.ano} — cadastre vagas antes"
        )

    resultado = alocar(politica, candidatos, pools, seed=processo.seed_desempate)
    problemas = verificar_invariantes(resultado, pools)
    if problemas:
        raise ClassificacaoInvalida("; ".join(problemas))

    convocacoes = _persistir(
        db,
        processo,
        resultado,
        pools,
        abrir_convocacoes=abrir_convocacoes,
        momento=agora,
    )

    resumo = ResumoClassificacao(
        processo_id=processo.id,
        politica=politica,
        criancas=len(candidatos),
        vagas_ofertadas=sum(p.vagas for p in pools.values()),
        alocados=resultado.vagas_preenchidas,
        em_espera=len(candidatos) - resultado.vagas_preenchidas,
        sem_vaga=len(candidatos) - resultado.vagas_preenchidas,
        convocacoes_abertas=convocacoes,
        rodadas=resultado.rodadas,
        duracao_s=round(time.perf_counter() - inicio, 2),
    )
    log.info("classificação concluída: %s", resumo.como_dict())
    return resumo


def promover_proximo(
    db: Session,
    opcao_liberada: InscricaoOpcao,
    processo: Processo,
    *,
    momento: datetime | None = None,
) -> InscricaoOpcao | None:
    """Chama o próximo da fila quando uma vaga se abre.

    É o fluxo contínuo do Eixo 3: a vaga não espera a próxima classificação
    geral. Escolhe entre os que estão em lista de espera daquela unidade,
    grupamento e turno, pela mesma ordem de prioridade da classificação, e
    ignora quem já conseguiu vaga em outro lugar.
    """
    agora = momento or eventos.agora()
    inscricao_origem = db.get(Inscricao, opcao_liberada.inscricao_id)
    if inscricao_origem is None:
        return None

    candidatas = db.execute(
        select(InscricaoOpcao, Inscricao)
        .join(Inscricao, Inscricao.id == InscricaoOpcao.inscricao_id)
        .where(
            InscricaoOpcao.unidade_id == opcao_liberada.unidade_id,
            InscricaoOpcao.situacao == str(SituacaoOpcao.LISTA_DE_ESPERA),
            Inscricao.grupamento == inscricao_origem.grupamento,
            Inscricao.turno == inscricao_origem.turno,
            Inscricao.processo_id == processo.id,
        )
    ).all()

    elegiveis = []
    for opcao, inscricao in candidatas:
        ja_atendida = any(
            outra.situacao
            in {
                str(SituacaoOpcao.CONFIRMADO),
                str(SituacaoOpcao.SELECIONADO),
                str(SituacaoOpcao.SELECIONADO_DA_LISTA),
            }
            for outra in inscricao.opcoes
        )
        if not ja_atendida:
            elegiveis.append((opcao, inscricao))

    if not elegiveis:
        log.info(
            "vaga liberada na unidade %s sem ninguém elegível na fila",
            opcao_liberada.unidade_id,
        )
        return None

    from app.services.alocacao import sorteio_deterministico

    def prioridade(item):
        opcao, inscricao = item
        criterios = sum(
            1
            for r in inscricao.respostas
            if r.resposta and r.processo_pergunta.is_criterio_desempate
        )
        return (
            -inscricao.pontuacao_total,
            -criterios,
            opcao.distancia_km if opcao.distancia_km is not None else 1e9,
            inscricao.dt_criacao or datetime.max,
            sorteio_deterministico(inscricao.protocolo, processo.seed_desempate),
        )

    elegiveis.sort(key=prioridade)
    opcao, inscricao = elegiveis[0]

    servico_convocacao.abrir_convocacao(
        db,
        opcao,
        inscricao,
        inscricao.dependente.responsavel,
        classificacao=opcao.classificacao,
        da_lista_de_espera=True,
        dias_tentativa=processo.dias_tentativa_contato,
        prazo_validacao_dias_uteis=processo.prazo_validacao_dias_uteis,
        momento=agora,
    )
    log.info(
        "promovido %s para a unidade %s", inscricao.protocolo, opcao.unidade_id
    )
    return opcao


def processar_vencidas(
    db: Session,
    processo: Processo,
    *,
    momento: datetime | None = None,
) -> dict:
    """Encerra convocações vencidas e promove o próximo de cada vaga liberada.

    Chamado pelo job do painel da CRE. Distingue quem nunca foi localizado
    (cadastro desatualizado) de quem foi contatado e não compareceu
    (desistência) — os dois viram ações diferentes para a equipe.
    """
    agora = momento or eventos.agora()
    vencidas = servico_convocacao.convocacoes_vencidas(db, agora.date())

    expiradas_sem_contato = 0
    expiradas_sem_comparecimento = 0
    promovidos = 0

    for convocacao in vencidas:
        sem_contato = convocacao.status == str(StatusConvocacao.AGUARDANDO_CONTATO)
        servico_convocacao.expirar(
            db, convocacao, sem_contato=sem_contato, momento=agora
        )
        if sem_contato:
            expiradas_sem_contato += 1
            inscricao = db.get(Inscricao, convocacao.inscricao_id)
            if inscricao is not None:
                # Não localizar a família aponta cadastro desatualizado; a app
                # de Atualização Cadastral usa esta marca para priorizar.
                inscricao.dependente.responsavel.contato_invalido = True
        else:
            expiradas_sem_comparecimento += 1

        opcao = db.get(InscricaoOpcao, convocacao.opcao_id)
        if opcao is not None and promover_proximo(db, opcao, processo, momento=agora):
            promovidos += 1

    db.flush()
    return {
        "vencidas": len(vencidas),
        "expiradas_sem_contato": expiradas_sem_contato,
        "expiradas_sem_comparecimento": expiradas_sem_comparecimento,
        "promovidos": promovidos,
    }

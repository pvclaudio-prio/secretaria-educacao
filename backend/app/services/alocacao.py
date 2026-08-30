"""Políticas de alocação de vagas — o núcleo do Eixo 2.

O briefing pergunta: *"é possível mudar a lógica de classificação para otimizar
o preenchimento das vagas?"*. Responder isso exige comparar, então as duas
lógicas são implementadas atrás da mesma interface:

`PoliticaAtual` reproduz o que acontece hoje — cada unidade classifica sua fila
de forma independente, e o mesmo CPF pode ser selecionado em até 5 unidades ao
mesmo tempo, cada uma com sua janela de 3 dias. Quando a família confirma numa,
as demais são canceladas; as que ninguém respondeu expiram. É a origem dos
326.316 registros `Cancelado pelo sistema` (39,0% da base).

`PoliticaDiferida` aplica aceitação diferida (Gale-Shapley) por criança: cada
uma propõe às suas opções em ordem de preferência, e cada pool de vagas retém
provisoriamente as melhores por pontuação. **Nenhuma criança termina com mais de
uma vaga** — a vaga fantasma desaparece por construção, não por regra de
limpeza posterior.

Ambas operam sobre estruturas em memória (`Candidato`, `Pool`), o que mantém a
simulação de um processo inteiro barata e torna os testes independentes de banco.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from app.models.enums import Politica


@dataclass(slots=True)
class OpcaoCandidato:
    """Uma unidade escolhida pela família, na sua ordem de preferência."""

    ordem: int
    pool: str
    distancia_km: float | None = None
    opcao_id: int | None = None


@dataclass(slots=True)
class Candidato:
    """Uma criança concorrendo a vaga, com suas opções e critérios de desempate."""

    chave: str
    pontuacao: int
    opcoes: list[OpcaoCandidato]
    criterios_desempate: int = 0
    criado_em: datetime | None = None
    inscricao_id: int | None = None

    #: Índice da próxima opção a ser proposta (uso interno da aceitação diferida).
    proxima: int = 0

    def opcao_do_pool(self, pool: str) -> OpcaoCandidato | None:
        for opcao in self.opcoes:
            if opcao.pool == pool:
                return opcao
        return None


@dataclass(slots=True)
class Pool:
    """Conjunto de vagas de uma unidade num grupamento e turno."""

    chave: str
    vagas: int
    unidade_id: int | None = None
    grupamento: str = ""
    turno: str = ""


@dataclass(slots=True)
class Atribuicao:
    """Resultado individual: quem ficou com qual vaga, e em que preferência."""

    candidato: str
    pool: str
    ordem_opcao: int
    classificacao: int
    distancia_km: float | None
    inscricao_id: int | None = None
    opcao_id: int | None = None


@dataclass(slots=True)
class ResultadoAlocacao:
    """Saída de uma política, com as métricas que o Eixo 2 pede."""

    politica: str
    atribuicoes: list[Atribuicao] = field(default_factory=list)
    espera: dict[str, list[str]] = field(default_factory=dict)
    rodadas: int = 0

    @property
    def candidatos_atendidos(self) -> set[str]:
        return {a.candidato for a in self.atribuicoes}

    @property
    def vagas_preenchidas(self) -> int:
        """Vagas efetivamente ocupadas — cada criança conta uma vez."""
        return len(self.candidatos_atendidos)

    @property
    def ofertas_emitidas(self) -> int:
        """Ofertas de vaga emitidas, incluindo as duplicadas para o mesmo CPF."""
        return len(self.atribuicoes)

    @property
    def vagas_fantasma(self) -> int:
        """Vagas presas por crianças que receberam mais de uma oferta.

        É a métrica central do Eixo 2: na política atual esse número é grande e
        vira cancelamento; na aceitação diferida é sempre zero.
        """
        return self.ofertas_emitidas - self.vagas_preenchidas

    @property
    def criancas_multi_vaga(self) -> int:
        contagem = defaultdict(int)
        for atribuicao in self.atribuicoes:
            contagem[atribuicao.candidato] += 1
        return sum(1 for n in contagem.values() if n > 1)

    def ordem_media_atendida(self) -> float | None:
        """Preferência média realizada — mede a qualidade do atendimento."""
        melhores: dict[str, int] = {}
        for atribuicao in self.atribuicoes:
            atual = melhores.get(atribuicao.candidato)
            if atual is None or atribuicao.ordem_opcao < atual:
                melhores[atribuicao.candidato] = atribuicao.ordem_opcao
        if not melhores:
            return None
        return sum(melhores.values()) / len(melhores)

    def distancia_mediana(self) -> float | None:
        valores = sorted(
            a.distancia_km for a in self.atribuicoes if a.distancia_km is not None
        )
        if not valores:
            return None
        meio = len(valores) // 2
        if len(valores) % 2:
            return valores[meio]
        return (valores[meio - 1] + valores[meio]) / 2


def sorteio_deterministico(chave: str, seed: int) -> int:
    """Desempate final reprodutível.

    Usa SHA-256 em vez de `hash()` porque o hash embutido do Python é
    randomizado por processo: sem isso, duas execuções da mesma classificação
    poderiam produzir ordens diferentes, o que é inaceitável num processo
    público que precisa ser auditável e reexecutável.
    """
    digest = hashlib.sha256(f"{chave}|{seed}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


def chave_ordenacao(candidato: Candidato, seed: int) -> tuple:
    """Ordem de prioridade na fila, do melhor para o pior.

    Critérios, nesta ordem: (1) maior pontuação; (2) mais critérios de
    desempate atendidos — irmão matriculado, responsável menor de 18; (3) menor
    distância até a unidade em disputa; (4) inscrição mais antiga; (5) sorteio
    determinístico.
    """
    return (
        -candidato.pontuacao,
        -candidato.criterios_desempate,
        candidato.criado_em or datetime.max,
        sorteio_deterministico(candidato.chave, seed),
    )


def _chave_no_pool(candidato: Candidato, pool: str, seed: int) -> tuple:
    """Ordenação dentro de um pool, com a distância daquela opção específica."""
    opcao = candidato.opcao_do_pool(pool)
    distancia = opcao.distancia_km if opcao and opcao.distancia_km is not None else 1e9
    return (
        -candidato.pontuacao,
        -candidato.criterios_desempate,
        distancia,
        candidato.criado_em or datetime.max,
        sorteio_deterministico(candidato.chave, seed),
    )


def alocar_diferida(
    candidatos: list[Candidato],
    pools: dict[str, Pool],
    *,
    seed: int = 42,
) -> ResultadoAlocacao:
    """Aceitação diferida por criança (Gale-Shapley, lado das crianças).

    Cada criança propõe à sua opção mais preferida ainda não recusada. O pool
    mantém provisoriamente os melhores classificados até o limite de vagas e
    devolve os excedentes à fila. O processo termina quando ninguém mais tem a
    quem propor.

    Garantias, todas cobertas por teste:

    * cada criança recebe no máximo uma vaga;
    * nenhum pool excede sua capacidade;
    * o resultado é estável — não existe par criança/unidade que se prefira
      mutuamente ao que foi atribuído;
    * a execução é determinística para a mesma seed.
    """
    retidos: dict[str, list[Candidato]] = {chave: [] for chave in pools}
    livres: list[Candidato] = list(candidatos)
    for candidato in livres:
        candidato.proxima = 0

    rodadas = 0
    limite = max(1, sum(len(c.opcoes) for c in candidatos) + len(candidatos))

    while livres and rodadas < limite:
        rodadas += 1
        proximos: list[Candidato] = []

        propostas: dict[str, list[Candidato]] = defaultdict(list)
        for candidato in livres:
            while candidato.proxima < len(candidato.opcoes):
                opcao = candidato.opcoes[candidato.proxima]
                candidato.proxima += 1
                if opcao.pool in pools and pools[opcao.pool].vagas > 0:
                    propostas[opcao.pool].append(candidato)
                    break
            else:
                # Esgotou as opções sem conseguir vaga.
                continue

        if not propostas:
            break

        for pool_chave, novos in propostas.items():
            pool = pools[pool_chave]
            concorrentes = retidos[pool_chave] + novos
            concorrentes.sort(key=lambda c: _chave_no_pool(c, pool_chave, seed))
            retidos[pool_chave] = concorrentes[: pool.vagas]
            proximos.extend(concorrentes[pool.vagas :])

        livres = [c for c in proximos if c.proxima < len(c.opcoes)]

    resultado = ResultadoAlocacao(politica=str(Politica.DIFERIDA), rodadas=rodadas)
    for pool_chave, aceitos in retidos.items():
        for posicao, candidato in enumerate(aceitos, start=1):
            opcao = candidato.opcao_do_pool(pool_chave)
            resultado.atribuicoes.append(
                Atribuicao(
                    candidato=candidato.chave,
                    pool=pool_chave,
                    ordem_opcao=opcao.ordem if opcao else 0,
                    classificacao=posicao,
                    distancia_km=opcao.distancia_km if opcao else None,
                    inscricao_id=candidato.inscricao_id,
                    opcao_id=opcao.opcao_id if opcao else None,
                )
            )

    atendidos = resultado.candidatos_atendidos
    for pool_chave in pools:
        fila = [
            c.chave
            for c in sorted(
                (c for c in candidatos if c.opcao_do_pool(pool_chave)),
                key=lambda c: _chave_no_pool(c, pool_chave, seed),
            )
            if c.chave not in atendidos
        ]
        resultado.espera[pool_chave] = fila
    return resultado


def alocar_atual(
    candidatos: list[Candidato],
    pools: dict[str, Pool],
    *,
    seed: int = 42,
) -> ResultadoAlocacao:
    """Reproduz a lógica em uso hoje: cada unidade classifica isoladamente.

    Não há coordenação entre unidades, então a mesma criança pode ser
    selecionada em todas as suas 5 opções ao mesmo tempo. Cada seleção ocupa
    uma vaga real, que fica bloqueada durante os 3 dias de convocação e, quando
    a família confirma noutra unidade ou simplesmente não responde, vira
    cancelamento.

    Esta política existe para ser comparada, não para ser usada — e há teste
    exigindo que ela **produza** a vaga fantasma, senão a comparação do Eixo 2
    seria autoelogio.
    """
    resultado = ResultadoAlocacao(politica=str(Politica.ATUAL), rodadas=1)

    por_pool: dict[str, list[Candidato]] = defaultdict(list)
    for candidato in candidatos:
        for opcao in candidato.opcoes:
            if opcao.pool in pools:
                por_pool[opcao.pool].append(candidato)

    for pool_chave, pool in pools.items():
        fila = sorted(
            por_pool.get(pool_chave, []),
            key=lambda c: _chave_no_pool(c, pool_chave, seed),
        )
        for posicao, candidato in enumerate(fila[: pool.vagas], start=1):
            opcao = candidato.opcao_do_pool(pool_chave)
            resultado.atribuicoes.append(
                Atribuicao(
                    candidato=candidato.chave,
                    pool=pool_chave,
                    ordem_opcao=opcao.ordem if opcao else 0,
                    classificacao=posicao,
                    distancia_km=opcao.distancia_km if opcao else None,
                    inscricao_id=candidato.inscricao_id,
                    opcao_id=opcao.opcao_id if opcao else None,
                )
            )
        resultado.espera[pool_chave] = [c.chave for c in fila[pool.vagas :]]
    return resultado


POLITICAS = {
    str(Politica.ATUAL): alocar_atual,
    str(Politica.DIFERIDA): alocar_diferida,
}


def alocar(
    politica: str,
    candidatos: list[Candidato],
    pools: dict[str, Pool],
    *,
    seed: int = 42,
) -> ResultadoAlocacao:
    """Executa a política pedida sobre os mesmos candidatos e pools."""
    funcao = POLITICAS.get(str(politica))
    if funcao is None:
        raise ValueError(f"Política desconhecida: {politica}")
    return funcao(candidatos, pools, seed=seed)


def verificar_invariantes(
    resultado: ResultadoAlocacao, pools: dict[str, Pool]
) -> list[str]:
    """Checagens que a aceitação diferida precisa satisfazer sempre.

    Devolve a lista de violações — vazia quando está tudo certo. Usada tanto
    nos testes quanto no endpoint de classificação, que se recusa a persistir
    um resultado inválido.
    """
    problemas: list[str] = []

    contagem: dict[str, int] = defaultdict(int)
    for atribuicao in resultado.atribuicoes:
        contagem[atribuicao.candidato] += 1
    multi = [chave for chave, n in contagem.items() if n > 1]
    if multi and resultado.politica == str(Politica.DIFERIDA):
        problemas.append(
            f"{len(multi)} criança(s) com mais de uma vaga na aceitação diferida"
        )

    por_pool: dict[str, int] = defaultdict(int)
    for atribuicao in resultado.atribuicoes:
        por_pool[atribuicao.pool] += 1
    for pool_chave, ocupadas in por_pool.items():
        capacidade = pools[pool_chave].vagas if pool_chave in pools else 0
        if ocupadas > capacidade:
            problemas.append(
                f"pool {pool_chave}: {ocupadas} alocados para {capacidade} vagas"
            )
    return problemas

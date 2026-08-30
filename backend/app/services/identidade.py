"""Resolução de identidade da criança — fecha o Gap 3.

O briefing descreve o problema: *"Quando a criança não tem CPF, DNV ou NIS
cadastrado, o sistema agrupa pelo nome e pela data de nascimento; em parte dos
casos multi-inscrição isso mistura crianças diferentes sob o mesmo código,
distorcendo a contagem de fila por família."*

A verificação sobre a base histórica confirma e dimensiona:

* **3.131 códigos de criança aparecem com dois sexos diferentes.** Sexo não
  muda — é prova direta de que o código agrupa mais de uma criança;
* 696 códigos aparecem com duas datas de nascimento distintas;
* 15.318 códigos aparecem com mais de um responsável (sinal fraco: troca de
  guarda e recadastro são explicações legítimas).

O módulo não funde nem separa nada automaticamente. Ele calcula um escore de
suspeita e monta uma fila para a CRE decidir, porque o custo de separar por
engano duas inscrições da mesma criança é alto demais para automatizar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.logging_conf import get_logger
from app.core.texto import normalizar, so_digitos
from app.models.analitico import HistoricoInscricao, IdentidadeCandidata
from app.models.enums import NivelChaveIdentidade, StatusRevisaoIdentidade

log = get_logger(__name__)

#: Peso de cada sinal no escore de colisão. Sexo divergente é decisivo por si
#: só; os demais são indícios que se somam.
PESO_SEXO = 0.60
PESO_NASCIMENTO = 0.25
PESO_RESPONSAVEL = 0.10
PESO_BAIRRO = 0.05


@dataclass(slots=True)
class ChaveIdentidade:
    """Resultado da cascata de resolução."""

    valor: str
    nivel: NivelChaveIdentidade

    @property
    def e_fraca(self) -> bool:
        """Chave por nome e nascimento é a única sujeita a colisão."""
        return self.nivel is NivelChaveIdentidade.NOME_NASCIMENTO


def resolver_chave(
    *,
    cpf: str | None = None,
    dnv: str | None = None,
    nis: str | None = None,
    nome: str | None = None,
    nascimento: date | str | None = None,
) -> ChaveIdentidade:
    """Aplica a cascata CPF > DNV > NIS > nome normalizado + nascimento.

    A ordem importa: cada nível é mais confiável que o seguinte, e só quando
    todos os documentos faltam é que se cai na chave textual, que é a única
    capaz de misturar crianças diferentes.
    """
    if (limpo := so_digitos(cpf)) and len(limpo) == 11:
        return ChaveIdentidade(f"CPF:{limpo}", NivelChaveIdentidade.CPF)
    if limpo := so_digitos(dnv):
        return ChaveIdentidade(f"DNV:{limpo}", NivelChaveIdentidade.DNV)
    if limpo := so_digitos(nis):
        return ChaveIdentidade(f"NIS:{limpo}", NivelChaveIdentidade.NIS)

    nome_norm = normalizar(nome)
    data = nascimento.isoformat() if isinstance(nascimento, date) else (nascimento or "")
    return ChaveIdentidade(
        f"NOME:{nome_norm}|{data}", NivelChaveIdentidade.NOME_NASCIMENTO
    )


@dataclass(slots=True)
class SinaisColisao:
    """Sinais divergentes acumulados dentro de um mesmo código de criança."""

    sexos: set[str] = field(default_factory=set)
    nascimentos: set[str] = field(default_factory=set)
    responsaveis: set[str] = field(default_factory=set)
    bairros: set[str] = field(default_factory=set)
    anos: set[int] = field(default_factory=set)
    n_inscricoes: int = 0

    @property
    def sexo_divergente(self) -> bool:
        return len(self.sexos) > 1

    @property
    def nascimento_divergente(self) -> bool:
        return len(self.nascimentos) > 1

    @property
    def responsavel_divergente(self) -> bool:
        return len(self.responsaveis) > 1

    @property
    def bairro_divergente(self) -> bool:
        return len(self.bairros) > 1

    def escore(self) -> float:
        """Escore de 0 a 1 combinando os sinais, do mais forte ao mais fraco."""
        total = 0.0
        if self.sexo_divergente:
            total += PESO_SEXO
        if self.nascimento_divergente:
            total += PESO_NASCIMENTO
        if self.responsavel_divergente:
            total += PESO_RESPONSAVEL
        if self.bairro_divergente:
            total += PESO_BAIRRO
        return round(min(total, 1.0), 4)

    def como_dict(self) -> dict:
        return {
            "sexo_divergente": self.sexo_divergente,
            "nascimento_divergente": self.nascimento_divergente,
            "responsavel_divergente": self.responsavel_divergente,
            "bairro_divergente": self.bairro_divergente,
            "sexos": sorted(self.sexos),
            "nascimentos": sorted(self.nascimentos),
            "n_responsaveis": len(self.responsaveis),
            "n_bairros": len(self.bairros),
            "anos": sorted(self.anos),
        }


def diagnosticar_historico(db: Session, *, escore_minimo: float = 0.05) -> dict:
    """Varre a base histórica e popula a fila de revisão de identidade.

    Percorre as 837 mil linhas agrupando por ``aluno_anon`` e registra apenas
    os códigos com algum sinal divergente — os limpos não precisam de revisão e
    poluiriam a fila da CRE.
    """
    db.execute(delete(IdentidadeCandidata))

    acumulado: dict[str, SinaisColisao] = {}
    consulta = select(
        HistoricoInscricao.aluno_anon,
        HistoricoInscricao.sexo_crianca,
        HistoricoInscricao.nascimento_anomes,
        HistoricoInscricao.responsavel_anon,
        HistoricoInscricao.bairro_norm,
        HistoricoInscricao.ano,
    ).execution_options(yield_per=50_000)

    linhas = 0
    for aluno, sexo, nascimento, responsavel, bairro, ano in db.execute(consulta):
        linhas += 1
        if not aluno:
            continue
        sinais = acumulado.get(aluno)
        if sinais is None:
            sinais = SinaisColisao()
            acumulado[aluno] = sinais
        sinais.n_inscricoes += 1
        if sexo:
            sinais.sexos.add(sexo.strip())
        if nascimento:
            sinais.nascimentos.add(nascimento.strip())
        if responsavel:
            sinais.responsaveis.add(responsavel.strip())
        if bairro:
            sinais.bairros.add(bairro.strip())
        if ano:
            sinais.anos.add(ano)

    suspeitos = 0
    for aluno, sinais in acumulado.items():
        escore = sinais.escore()
        if escore < escore_minimo:
            continue
        db.add(
            IdentidadeCandidata(
                aluno_anon=aluno,
                # A base histórica é anonimizada: o código já foi gerado pela
                # cascata na origem, e só o nível fraco pode colidir.
                nivel_chave=str(NivelChaveIdentidade.NOME_NASCIMENTO),
                escore_colisao=escore,
                sexo_divergente=sinais.sexo_divergente,
                nascimento_divergente=sinais.nascimento_divergente,
                responsavel_divergente=sinais.responsavel_divergente,
                bairro_divergente=sinais.bairro_divergente,
                n_inscricoes=sinais.n_inscricoes,
                n_anos=len(sinais.anos),
                sinais=sinais.como_dict(),
                status_revisao=str(StatusRevisaoIdentidade.SUSPEITA),
            )
        )
        suspeitos += 1

    db.flush()
    resumo = {
        "linhas_lidas": linhas,
        "criancas": len(acumulado),
        "suspeitos": suspeitos,
        "sexo_divergente": sum(1 for s in acumulado.values() if s.sexo_divergente),
        "nascimento_divergente": sum(
            1 for s in acumulado.values() if s.nascimento_divergente
        ),
        "responsavel_divergente": sum(
            1 for s in acumulado.values() if s.responsavel_divergente
        ),
    }
    log.info("diagnóstico de identidade: %s", resumo)
    return resumo


def estatisticas(db: Session) -> dict:
    """Indicadores da fila de qualidade cadastral, para o painel da CRE."""
    total = db.execute(
        select(func.count()).select_from(IdentidadeCandidata)
    ).scalar_one()
    por_status = dict(
        db.execute(
            select(
                IdentidadeCandidata.status_revisao, func.count()
            ).group_by(IdentidadeCandidata.status_revisao)
        ).all()
    )
    sexo = db.execute(
        select(func.count())
        .select_from(IdentidadeCandidata)
        .where(IdentidadeCandidata.sexo_divergente.is_(True))
    ).scalar_one()
    nascimento = db.execute(
        select(func.count())
        .select_from(IdentidadeCandidata)
        .where(IdentidadeCandidata.nascimento_divergente.is_(True))
    ).scalar_one()

    revisados = por_status.get(
        str(StatusRevisaoIdentidade.MESMA_CRIANCA), 0
    ) + por_status.get(str(StatusRevisaoIdentidade.CRIANCAS_DISTINTAS), 0)

    return {
        "total_suspeitos": total,
        "sexo_divergente": sexo,
        "nascimento_divergente": nascimento,
        "por_status": por_status,
        "revisados": revisados,
        "pendentes": por_status.get(str(StatusRevisaoIdentidade.SUSPEITA), 0),
        # Cada código julgado como "crianças distintas" representa pelo menos
        # uma criança a mais na contagem real da fila.
        "impacto_contagem_fila": por_status.get(
            str(StatusRevisaoIdentidade.CRIANCAS_DISTINTAS), 0
        ),
    }


def decidir(
    db: Session,
    candidato: IdentidadeCandidata,
    decisao: StatusRevisaoIdentidade | str,
    *,
    revisor: str,
    observacao: str | None = None,
) -> IdentidadeCandidata:
    """Registra a decisão humana da CRE sobre um código suspeito."""
    from app.services.eventos import agora

    valor = str(decisao)
    validos = {
        str(StatusRevisaoIdentidade.MESMA_CRIANCA),
        str(StatusRevisaoIdentidade.CRIANCAS_DISTINTAS),
        str(StatusRevisaoIdentidade.SUSPEITA),
    }
    if valor not in validos:
        raise ValueError(f"decisão inválida: {decisao}")

    candidato.status_revisao = valor
    candidato.revisado_por = revisor
    candidato.revisado_em = agora()
    candidato.observacao = observacao
    db.flush()
    return candidato


def registros_colididos(
    db: Session, aluno_anon: str, *, limite: int = 50
) -> list[HistoricoInscricao]:
    """Todas as linhas históricas sob o mesmo código de criança suspeito.

    É o material bruto que a CRE usa para decidir se o escore de colisão
    corresponde a duas crianças distintas ou a uma única criança com dados
    inconsistentes entre inscrições.
    """
    return list(
        db.execute(
            select(HistoricoInscricao)
            .where(HistoricoInscricao.aluno_anon == aluno_anon)
            .order_by(
                HistoricoInscricao.ano.desc(), HistoricoInscricao.data_criacao.desc()
            )
            .limit(limite)
        ).scalars()
    )

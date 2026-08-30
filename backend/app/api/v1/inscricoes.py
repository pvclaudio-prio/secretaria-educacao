"""Inscrição: responsáveis, dependentes, busca de unidades e criação."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.v1.deps import get_db, get_geocodificador, get_processo_vigente
from app.models.inscricao import Inscricao
from app.models.processo import Processo
from app.schemas.comum import (
    InscricaoEntrada,
    InscricaoSaida,
    LinhaMemoriaSaida,
    MemoriaCalculoSaida,
    PerguntaSaida,
    UnidadeDisponivelSaida,
)
from app.services import inscricao as servico
from app.services import pontuacao
from app.services.geo import Geocodificador
from app.services.inscricao import RegraNegocio

router = APIRouter(prefix="/inscricoes", tags=["Inscrição"])


def _erro(erro: RegraNegocio) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(erro))


@router.get("/formulario", response_model=dict)
def formulario(
    db: Session = Depends(get_db),
    processo: Processo = Depends(get_processo_vigente),
) -> dict:
    """Tudo que o wizard precisa para se montar: régua, opções e calendário.

    As listas de origem do candidato e de tipos de deficiência reproduzem os
    combos do matricula.rio.
    """
    regua = servico.perguntas_do_processo(db, processo.id)
    return {
        "processo": {
            "id": processo.id,
            "ano": processo.ano,
            "nome": processo.nome,
            "dt_inscricao_ini": processo.dt_inscricao_ini,
            "dt_inscricao_fim": processo.dt_inscricao_fim,
            "dt_classificacao": processo.dt_classificacao,
            "dt_resultado": processo.dt_resultado,
            "dt_confirmacao_ini": processo.dt_confirmacao_ini,
            "dt_confirmacao_fim": processo.dt_confirmacao_fim,
        },
        "perguntas": [
            PerguntaSaida.model_validate(p).model_dump() for p in regua
        ],
        "peso_total": sum(p.pontuacao for p in regua),
        "origens_candidato": [
            "Estuda ou sua última escola foi uma escola particular",
            "Estuda em escola municipal do Rio de Janeiro e quer transferência de escola",
            "Estuda ou sua última escola foi uma escola pública de outro estado do Brasil",
            "Estuda ou sua última escola foi uma escola pública de outro município do Estado do Rio de Janeiro",
            "Não estuda atualmente, mas sua última escola foi uma escola municipal do Rio de Janeiro",
            "Nunca estudou",
        ],
        "tipos_deficiencia": [
            "Altas habilidades/Superdotação",
            "Baixa visão",
            "Deficiência auditiva",
            "DF Deficiência Física",
            "DI Deficiência Intelectual",
            "DMU Deficiência Múltipla",
            "DV Deficiência Visual/Cegueira",
            "SC Surdocegueira",
            "SU Deficiência Auditiva/Surdez",
            "TEA Transtorno do Espectro Autista",
            "Visão monocular",
        ],
        "documentos_necessarios": [
            "Certidão de nascimento (original e cópia)",
            "Comprovante de endereço com CEP (original e cópia)",
            "Documento de identificação da filiação ou responsável legal",
            "CPF da filiação ou responsável legal",
            "NIS (Número da Inscrição Social), se possuir",
        ],
    }


@router.get("/grupamento", response_model=dict)
def grupamento_da_idade(
    dt_nascimento: date,
    processo: Processo = Depends(get_processo_vigente),
) -> dict:
    """Diz qual grupamento a idade produz e por quê, sem criar nada."""
    return servico.sugerir_grupamentos(dt_nascimento, processo.ano)


@router.get("/unidades-disponiveis", response_model=list[UnidadeDisponivelSaida])
def unidades_disponiveis(
    grupamento: str,
    turno: str,
    cep: str | None = None,
    bairro: str | None = None,
    cre: int | None = Query(default=None, ge=1, le=11),
    filtro_bairro: str | None = None,
    apenas_com_vaga: bool = True,
    limite: int = Query(default=60, ge=1, le=200),
    db: Session = Depends(get_db),
    geo: Geocodificador = Depends(get_geocodificador),
    processo: Processo = Depends(get_processo_vigente),
) -> list[UnidadeDisponivelSaida]:
    """Unidades elegíveis, **ordenadas por distância** à casa do responsável.

    É a correção do ponto crítico do Eixo 2. Sem CEP nem bairro não há como
    calcular distância, e a lista volta ordenada por folga de vaga — ainda
    assim melhor que a ordem alfabética do formulário atual.
    """
    lat, lon, _bairro_norm, _origem = geo.localizar(cep=cep, bairro=bairro)
    resultados = servico.buscar_unidades(
        db,
        grupamento=grupamento,
        turno=turno,
        ano=processo.ano,
        lat=lat,
        lon=lon,
        bairro=filtro_bairro,
        cre=cre,
        apenas_com_vaga=apenas_com_vaga,
        limite=limite,
    )
    return [UnidadeDisponivelSaida(**vars(u)) for u in resultados]


@router.post("", response_model=dict, status_code=status.HTTP_201_CREATED)
def criar(
    dados: InscricaoEntrada,
    db: Session = Depends(get_db),
    geo: Geocodificador = Depends(get_geocodificador),
    processo: Processo = Depends(get_processo_vigente),
) -> dict:
    """Cria a inscrição completa e devolve o ticket de reserva."""
    try:
        responsavel = servico.criar_ou_atualizar_responsavel(
            db, geo, **dados.responsavel.model_dump()
        )
        dependente = servico.criar_dependente(
            db, responsavel, **dados.dependente.model_dump()
        )
        registro = servico.criar_inscricao(
            db,
            processo,
            dependente,
            turno=dados.turno,
            unidades=dados.unidades,
            respostas=dados.respostas,
        )
    except RegraNegocio as erro:
        db.rollback()
        raise _erro(erro) from erro

    db.commit()
    db.refresh(registro)
    return _ticket(db, registro)


def _ticket(db: Session, registro: Inscricao) -> dict:
    """Monta o comprovante de inscrição, no formato do ticket oficial."""
    dependente = registro.dependente
    responsavel = dependente.responsavel
    memoria = pontuacao.montar_memoria(db, registro)
    return {
        "protocolo": registro.protocolo,
        "inscricao_id": registro.id,
        "candidato": {
            "nome": dependente.nome,
            "dt_nascimento": dependente.dt_nascimento,
            "sexo": dependente.sexo,
            "filiacao1": dependente.filiacao1,
            "filiacao2": dependente.filiacao2,
            "deficiente": dependente.possui_deficiencia,
            "tipo_deficiencia": dependente.tipo_deficiencia,
        },
        "escolaridade": {
            "grupamento": registro.grupamento,
            "turno": registro.turno,
        },
        "responsavel": {
            "nome": responsavel.nome,
            "email": responsavel.email,
            "telefone": responsavel.telefone,
            "celular": responsavel.celular,
            "bairro": responsavel.bairro,
        },
        "pontuacao": registro.pontuacao_total,
        "opcoes": [
            {
                "ordem": o.ordem,
                "unidade": o.unidade.nome,
                "bairro": o.unidade.bairro,
                "endereco": o.unidade.logradouro,
                "distancia_km": o.distancia_km,
            }
            for o in sorted(registro.opcoes, key=lambda o: o.ordem)
        ],
        "criterios_pontuados": [
            {"criterio": linha.texto, "peso": linha.peso}
            for linha in memoria.linhas
            if linha.respondeu_sim and linha.peso > 0
        ],
        "documentos": [
            "Certidão de nascimento (original e cópia)",
            "Comprovante de endereço com CEP (original e cópia)",
            "Documento de identificação do responsável legal",
            "CPF do responsável legal",
            "NIS, se possuir",
        ],
        "aviso": (
            "A matrícula só está garantida após a confirmação presencial na "
            "unidade, dentro do prazo informado na convocação."
        ),
    }


@router.get("/{inscricao_id}", response_model=InscricaoSaida)
def obter(inscricao_id: int, db: Session = Depends(get_db)) -> Inscricao:
    registro = db.execute(
        select(Inscricao)
        .where(Inscricao.id == inscricao_id)
        .options(selectinload(Inscricao.opcoes))
    ).scalar_one_or_none()
    if registro is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "inscrição não encontrada")
    return registro


@router.get("/{inscricao_id}/memoria", response_model=MemoriaCalculoSaida)
def memoria_de_calculo(
    inscricao_id: int, db: Session = Depends(get_db)
) -> MemoriaCalculoSaida:
    """A conta aberta da pontuação — o que fecha o Gap 4.

    Mostra também os critérios não pontuados, porque a família precisa ver o
    que deixou de somar, não só o que somou.
    """
    registro = db.get(Inscricao, inscricao_id)
    if registro is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "inscrição não encontrada")

    memoria = pontuacao.montar_memoria(db, registro)
    processo = db.get(Processo, registro.processo_id)
    return MemoriaCalculoSaida(
        inscricao_id=registro.id,
        protocolo=registro.protocolo,
        processo_ano=processo.ano if processo else 0,
        total_declarado=memoria.total_declarado,
        total_confirmado=memoria.total_confirmado,
        linhas=[
            LinhaMemoriaSaida(
                texto=linha.texto,
                ordem=linha.ordem,
                peso=linha.peso,
                is_criterio_desempate=linha.is_criterio_desempate,
                respondeu_sim=linha.respondeu_sim,
                confirmado=linha.confirmado,
                origem_confirmacao=linha.origem_confirmacao,
                pontos_declarados=linha.pontos_declarados,
                pontos_confirmados=linha.pontos_confirmados,
            )
            for linha in memoria.linhas
        ],
    )

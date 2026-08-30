"""CRUD de unidades escolares e das ofertas de vaga."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.v1.deps import get_db
from app.core.texto import normalizar, normalizar_codigo_unidade
from app.models.enums import Grupamento, TipoGestao, Turno
from app.models.inscricao import InscricaoOpcao
from app.models.rede import CRE, Oferta, Unidade
from app.schemas.comum import (
    CREResumo,
    OfertaEntrada,
    OfertaSaida,
    Pagina,
    UnidadeEntrada,
    UnidadeSaida,
)
from app.services.geo import dentro_do_rio

router = APIRouter(prefix="/unidades", tags=["Unidades e Ofertas"])


def _para_saida(unidade: Unidade) -> UnidadeSaida:
    return UnidadeSaida(
        id=unidade.id,
        codigo=unidade.codigo,
        codigo_norm=unidade.codigo_norm,
        nome=unidade.nome,
        tipo=unidade.tipo,
        tipo_gestao=unidade.tipo_gestao,
        cre_id=unidade.cre_id,
        microarea=unidade.microarea,
        logradouro=unidade.logradouro,
        numero=unidade.numero,
        bairro=unidade.bairro,
        cep=unidade.cep,
        lat=unidade.lat,
        lon=unidade.lon,
        ativo=unidade.ativo,
        ofertas=[
            OfertaSaida(
                id=o.id,
                unidade_id=o.unidade_id,
                ano=o.ano,
                grupamento=o.grupamento,
                turno=o.turno,
                vagas_total=o.vagas_total,
                vagas_ocupadas=o.vagas_ocupadas,
                vagas_livres=o.vagas_livres,
            )
            for o in sorted(unidade.ofertas, key=lambda o: (o.ano, o.grupamento, o.turno))
        ],
    )


@router.get("/cres", response_model=list[CREResumo])
def listar_cres(db: Session = Depends(get_db)) -> list[CRE]:
    """As 11 Coordenadorias Regionais de Educação."""
    return list(db.execute(select(CRE).order_by(CRE.numero)).scalars())


@router.get("/opcoes", response_model=dict)
def opcoes_de_dominio() -> dict:
    """Valores válidos para os selects do formulário."""
    return {
        "grupamentos": [str(g) for g in Grupamento],
        "turnos": [str(t) for t in Turno],
        "tipos_gestao": [str(t) for t in TipoGestao],
    }


@router.get("", response_model=Pagina[UnidadeSaida])
def listar(
    busca: str | None = Query(default=None, description="Nome ou código"),
    bairro: str | None = None,
    cre: int | None = Query(default=None, ge=1, le=11),
    tipo_gestao: str | None = None,
    ativo: bool | None = None,
    com_geo: bool | None = None,
    pagina: int = Query(default=1, ge=1),
    tamanho: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> Pagina[UnidadeSaida]:
    """Lista unidades com filtros. A busca ignora acento e caixa."""
    consulta = select(Unidade).options(selectinload(Unidade.ofertas))
    contagem = select(func.count()).select_from(Unidade)

    filtros = []
    if busca:
        alvo = f"%{busca.strip().upper()}%"
        codigo = normalizar_codigo_unidade(busca)
        filtros.append(
            or_(
                func.upper(Unidade.nome).like(alvo),
                Unidade.codigo.like(f"%{busca.strip()}%"),
                Unidade.codigo_norm == codigo,
            )
        )
    if cre is not None:
        cre_obj = db.execute(select(CRE).where(CRE.numero == cre)).scalar_one_or_none()
        filtros.append(Unidade.cre_id == (cre_obj.id if cre_obj else -1))
    if tipo_gestao:
        filtros.append(Unidade.tipo_gestao == tipo_gestao.upper())
    if ativo is not None:
        filtros.append(Unidade.ativo.is_(ativo))
    if com_geo is True:
        filtros.append(Unidade.lat.is_not(None))
    elif com_geo is False:
        filtros.append(Unidade.lat.is_(None))

    for filtro in filtros:
        consulta = consulta.where(filtro)
        contagem = contagem.where(filtro)

    # O bairro é filtrado em Python porque a base mistura grafias acentuadas
    # e não acentuadas do mesmo bairro na mesma coluna.
    alvo_bairro = normalizar(bairro) if bairro else None
    if alvo_bairro:
        todas = list(db.execute(consulta.order_by(Unidade.nome)).scalars())
        filtradas = [u for u in todas if normalizar(u.bairro) == alvo_bairro]
        inicio = (pagina - 1) * tamanho
        return Pagina(
            itens=[_para_saida(u) for u in filtradas[inicio : inicio + tamanho]],
            total=len(filtradas),
            pagina=pagina,
            tamanho=tamanho,
        )

    total = db.execute(contagem).scalar_one()
    itens = db.execute(
        consulta.order_by(Unidade.nome).offset((pagina - 1) * tamanho).limit(tamanho)
    ).scalars()
    return Pagina(
        itens=[_para_saida(u) for u in itens],
        total=total,
        pagina=pagina,
        tamanho=tamanho,
    )


@router.get("/{unidade_id}", response_model=UnidadeSaida)
def obter(unidade_id: int, db: Session = Depends(get_db)) -> UnidadeSaida:
    unidade = db.get(Unidade, unidade_id)
    if unidade is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unidade não encontrada")
    return _para_saida(unidade)


def _resolver_cre(db: Session, numero: int | None) -> int | None:
    if numero is None:
        return None
    cre = db.execute(select(CRE).where(CRE.numero == numero)).scalar_one_or_none()
    if cre is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"CRE {numero} inexistente")
    return cre.id


def _validar_coordenada(lat: float | None, lon: float | None) -> None:
    if lat is None and lon is None:
        return
    if not dentro_do_rio(lat, lon):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "coordenada fora do município do Rio de Janeiro",
        )


@router.post("", response_model=UnidadeSaida, status_code=status.HTTP_201_CREATED)
def criar(dados: UnidadeEntrada, db: Session = Depends(get_db)) -> UnidadeSaida:
    chave = normalizar_codigo_unidade(dados.codigo)
    existente = db.execute(
        select(Unidade).where(Unidade.codigo_norm == chave)
    ).scalar_one_or_none()
    if existente is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"já existe unidade com este código: {existente.nome} ({existente.codigo})",
        )
    _validar_coordenada(dados.lat, dados.lon)

    unidade = Unidade(
        codigo=dados.codigo.strip(),
        codigo_norm=chave,
        nome=dados.nome.strip(),
        tipo=dados.tipo,
        tipo_gestao=dados.tipo_gestao.upper(),
        cre_id=_resolver_cre(db, dados.cre_numero),
        microarea=dados.microarea,
        logradouro=dados.logradouro,
        numero=dados.numero,
        complemento=dados.complemento,
        bairro=dados.bairro,
        cep=dados.cep,
        lat=dados.lat,
        lon=dados.lon,
        origem_geo="MANUAL" if dados.lat is not None else None,
        ativo=dados.ativo,
    )
    db.add(unidade)
    db.commit()
    db.refresh(unidade)
    return _para_saida(unidade)


@router.put("/{unidade_id}", response_model=UnidadeSaida)
def atualizar(
    unidade_id: int, dados: UnidadeEntrada, db: Session = Depends(get_db)
) -> UnidadeSaida:
    unidade = db.get(Unidade, unidade_id)
    if unidade is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unidade não encontrada")

    chave = normalizar_codigo_unidade(dados.codigo)
    conflito = db.execute(
        select(Unidade).where(Unidade.codigo_norm == chave, Unidade.id != unidade_id)
    ).scalar_one_or_none()
    if conflito is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"código já usado por {conflito.nome}"
        )
    _validar_coordenada(dados.lat, dados.lon)

    unidade.codigo = dados.codigo.strip()
    unidade.codigo_norm = chave
    unidade.nome = dados.nome.strip()
    unidade.tipo = dados.tipo
    unidade.tipo_gestao = dados.tipo_gestao.upper()
    unidade.cre_id = _resolver_cre(db, dados.cre_numero)
    unidade.microarea = dados.microarea
    unidade.logradouro = dados.logradouro
    unidade.numero = dados.numero
    unidade.complemento = dados.complemento
    unidade.bairro = dados.bairro
    unidade.cep = dados.cep
    if (unidade.lat, unidade.lon) != (dados.lat, dados.lon):
        unidade.origem_geo = "MANUAL" if dados.lat is not None else None
    unidade.lat, unidade.lon = dados.lat, dados.lon
    unidade.ativo = dados.ativo

    db.commit()
    db.refresh(unidade)
    return _para_saida(unidade)


@router.delete("/{unidade_id}", status_code=status.HTTP_204_NO_CONTENT)
def excluir(unidade_id: int, db: Session = Depends(get_db)) -> None:
    """Exclui a unidade, ou a desativa quando houver vínculo.

    Apagar unidade com inscrição destruiria a trilha da fila. O 409 explica o
    que aconteceu e informa que ela foi desativada, que é o efeito pretendido
    na prática.
    """
    unidade = db.get(Unidade, unidade_id)
    if unidade is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unidade não encontrada")

    vinculos = db.execute(
        select(func.count())
        .select_from(InscricaoOpcao)
        .where(InscricaoOpcao.unidade_id == unidade_id)
    ).scalar_one()
    if vinculos:
        unidade.ativo = False
        db.commit()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"a unidade tem {vinculos} inscrição(ões) vinculada(s) e não pode ser "
            f"excluída; ela foi desativada e não aparecerá em novas inscrições",
        )

    db.delete(unidade)
    db.commit()


# --------------------------------------------------------------------------
# Ofertas
# --------------------------------------------------------------------------


@router.get("/{unidade_id}/ofertas", response_model=list[OfertaSaida])
def listar_ofertas(
    unidade_id: int, ano: int | None = None, db: Session = Depends(get_db)
) -> list[OfertaSaida]:
    unidade = db.get(Unidade, unidade_id)
    if unidade is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unidade não encontrada")
    consulta = select(Oferta).where(Oferta.unidade_id == unidade_id)
    if ano is not None:
        consulta = consulta.where(Oferta.ano == ano)
    return [
        OfertaSaida(
            id=o.id,
            unidade_id=o.unidade_id,
            ano=o.ano,
            grupamento=o.grupamento,
            turno=o.turno,
            vagas_total=o.vagas_total,
            vagas_ocupadas=o.vagas_ocupadas,
            vagas_livres=o.vagas_livres,
        )
        for o in db.execute(consulta.order_by(Oferta.ano, Oferta.grupamento)).scalars()
    ]


def _validar_oferta(dados: OfertaEntrada) -> None:
    if dados.grupamento not in {str(g) for g in Grupamento}:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"grupamento inválido: {dados.grupamento}",
        )
    if dados.turno not in {str(t) for t in Turno}:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, f"turno inválido: {dados.turno}"
        )
    if dados.vagas_ocupadas > dados.vagas_total:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"vagas ocupadas ({dados.vagas_ocupadas}) não pode exceder o total "
            f"({dados.vagas_total})",
        )


@router.post(
    "/{unidade_id}/ofertas",
    response_model=OfertaSaida,
    status_code=status.HTTP_201_CREATED,
)
def criar_oferta(
    unidade_id: int, dados: OfertaEntrada, db: Session = Depends(get_db)
) -> OfertaSaida:
    unidade = db.get(Unidade, unidade_id)
    if unidade is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unidade não encontrada")
    _validar_oferta(dados)

    existente = db.execute(
        select(Oferta).where(
            Oferta.unidade_id == unidade_id,
            Oferta.ano == dados.ano,
            Oferta.grupamento == dados.grupamento,
            Oferta.turno == dados.turno,
        )
    ).scalar_one_or_none()
    if existente is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "já existe oferta para este ano, grupamento e turno",
        )

    oferta = Oferta(
        unidade_id=unidade_id,
        ano=dados.ano,
        grupamento=dados.grupamento,
        turno=dados.turno,
        vagas_total=dados.vagas_total,
        vagas_ocupadas=dados.vagas_ocupadas,
    )
    db.add(oferta)
    db.commit()
    db.refresh(oferta)
    return OfertaSaida(
        id=oferta.id,
        unidade_id=oferta.unidade_id,
        ano=oferta.ano,
        grupamento=oferta.grupamento,
        turno=oferta.turno,
        vagas_total=oferta.vagas_total,
        vagas_ocupadas=oferta.vagas_ocupadas,
        vagas_livres=oferta.vagas_livres,
    )


@router.put("/{unidade_id}/ofertas/{oferta_id}", response_model=OfertaSaida)
def atualizar_oferta(
    unidade_id: int,
    oferta_id: int,
    dados: OfertaEntrada,
    db: Session = Depends(get_db),
) -> OfertaSaida:
    oferta = db.get(Oferta, oferta_id)
    if oferta is None or oferta.unidade_id != unidade_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "oferta não encontrada")
    _validar_oferta(dados)

    oferta.ano = dados.ano
    oferta.grupamento = dados.grupamento
    oferta.turno = dados.turno
    oferta.vagas_total = dados.vagas_total
    oferta.vagas_ocupadas = dados.vagas_ocupadas
    db.commit()
    db.refresh(oferta)
    return OfertaSaida(
        id=oferta.id,
        unidade_id=oferta.unidade_id,
        ano=oferta.ano,
        grupamento=oferta.grupamento,
        turno=oferta.turno,
        vagas_total=oferta.vagas_total,
        vagas_ocupadas=oferta.vagas_ocupadas,
        vagas_livres=oferta.vagas_livres,
    )


@router.delete(
    "/{unidade_id}/ofertas/{oferta_id}", status_code=status.HTTP_204_NO_CONTENT
)
def excluir_oferta(
    unidade_id: int, oferta_id: int, db: Session = Depends(get_db)
) -> None:
    oferta = db.get(Oferta, oferta_id)
    if oferta is None or oferta.unidade_id != unidade_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "oferta não encontrada")
    if oferta.vagas_ocupadas > 0:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"a oferta tem {oferta.vagas_ocupadas} vaga(s) ocupada(s) e não pode "
            f"ser excluída",
        )
    db.delete(oferta)
    db.commit()

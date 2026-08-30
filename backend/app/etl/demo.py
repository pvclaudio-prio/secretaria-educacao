"""Cenário de demonstração do processo vigente.

Cria ofertas e inscrições sintéticas para que a plataforma possa ser percorrida
de ponta a ponta sem esperar um processo real. Os dados são gerados com seed
fixa: a mesma execução produz sempre o mesmo cenário, e o que se vê na tela
pode ser conferido contra o que os testes afirmam.

Uso:

    python -m app.etl.demo --criancas 120
    python -m app.etl.demo --limpar
"""

from __future__ import annotations

import argparse
import random
from datetime import date, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.logging_conf import configurar_logging, get_logger
from app.models.convocacao import (
    Convocacao,
    ConvocacaoTentativa,
    Interacao,
    Notificacao,
)
from app.models.enums import Grupamento, Turno
from app.models.inscricao import (
    Dependente,
    Documento,
    Inscricao,
    InscricaoOpcao,
    InscricaoResposta,
    OpcaoEvento,
    Responsavel,
)
from app.models.processo import Processo
from app.models.rede import Oferta, Unidade
from app.services import inscricao as servico
from app.services.eventos import agora
from app.services.geo import Geocodificador

log = get_logger(__name__)

#: Bairros com boa cobertura de unidades geolocalizadas — garante distância real.
BAIRROS = [
    "CAMPO GRANDE",
    "BANGU",
    "SANTA CRUZ",
    "JACAREPAGUA",
    "REALENGO",
    "GUARATIBA",
    "TIJUCA",
    "MEIER",
    "PENHA",
    "IRAJA",
    "BOTAFOGO",
    "COPACABANA",
]

NOMES = [
    "ANA BEATRIZ", "PEDRO HENRIQUE", "MARIA CLARA", "JOAO MIGUEL", "SOFIA",
    "GABRIEL", "LAURA", "MATHEUS", "ISABELA", "LUCAS", "MANUELA", "RAFAEL",
    "VALENTINA", "ENZO", "HELENA", "DAVI", "ALICE", "BERNARDO", "LARISSA",
    "THIAGO", "CECILIA", "SAMUEL", "ELOA", "ARTHUR", "LIVIA",
]

SOBRENOMES = [
    "SILVA", "SANTOS", "OLIVEIRA", "SOUZA", "RODRIGUES", "FERREIRA", "ALVES",
    "PEREIRA", "LIMA", "GOMES", "COSTA", "RIBEIRO", "MARTINS", "CARVALHO",
    "ALMEIDA", "LOPES", "SOARES", "FERNANDES", "VIEIRA", "BARBOSA",
]


def gerar_cpf(rng: random.Random) -> str:
    """CPF sintético com dígitos verificadores válidos."""
    base = [rng.randint(0, 9) for _ in range(9)]
    for tamanho in (9, 10):
        soma = sum(base[i] * (tamanho + 1 - i) for i in range(tamanho))
        base.append((soma * 10) % 11 % 10)
    return "".join(map(str, base))


TIPOS_DEFICIENCIA = [
    "TEA Transtorno do Espectro Autista",
    "DI Deficiência Intelectual",
    "DF Deficiência Física",
    "Baixa visão",
    "SU Deficiência Auditiva/Surdez",
]


def _deficiencia(rng: random.Random) -> dict:
    """Sorteia deficiência e tipo juntos.

    Um único sorteio: a regra de negócio exige o tipo sempre que a resposta for
    "Sim", e dois sorteios independentes produziriam a combinação inválida.
    """
    if rng.random() >= 0.08:
        return {"possui_deficiencia": False, "tipo_deficiencia": None}
    return {
        "possui_deficiencia": True,
        "tipo_deficiencia": rng.choice(TIPOS_DEFICIENCIA),
    }


def limpar(db: Session) -> None:
    """Remove todo o cenário transacional, preservando rede e histórico."""
    for tabela in (
        ConvocacaoTentativa,
        Notificacao,
        Convocacao,
        Documento,
        OpcaoEvento,
        InscricaoResposta,
        InscricaoOpcao,
        Inscricao,
        Interacao,
        Dependente,
        Responsavel,
    ):
        db.execute(delete(tabela))
    db.execute(delete(Oferta))
    db.commit()
    log.info("cenário de demonstração removido")


def criar_ofertas(db: Session, processo: Processo, rng: random.Random) -> int:
    """Cadastra vagas nas unidades geolocalizadas dos bairros escolhidos.

    A oferta fica deliberadamente menor que a demanda: sem escassez não há fila,
    e sem fila o painel da CRE e a comparação de políticas não têm o que mostrar.
    """
    ja_existe = db.execute(
        select(func.count()).select_from(Oferta).where(Oferta.ano == processo.ano)
    ).scalar_one()
    if ja_existe:
        log.info("ofertas de %s já cadastradas (%d)", processo.ano, ja_existe)
        return ja_existe

    unidades = list(
        db.execute(
            select(Unidade)
            .where(Unidade.lat.is_not(None), Unidade.ativo.is_(True))
            .order_by(Unidade.id)
        ).scalars()
    )
    escolhidas = [
        u
        for u in unidades
        if u.bairro and u.bairro.upper().replace("Á", "A").replace("É", "E") in
        [b.replace("Á", "A") for b in BAIRROS]
    ][:60]
    if len(escolhidas) < 20:
        escolhidas = unidades[:60]

    total = 0
    for unidade in escolhidas:
        for grupamento in Grupamento:
            if rng.random() < 0.35:
                continue
            db.add(
                Oferta(
                    unidade_id=unidade.id,
                    ano=processo.ano,
                    grupamento=str(grupamento),
                    turno=str(Turno.INTEGRAL),
                    # Vagas escassas de propósito: a rede real tem fila, e um
                    # cenário com vaga sobrando não exercita nem o painel da CRE
                    # nem a comparação de políticas.
                    vagas_total=rng.randint(1, 4),
                    vagas_ocupadas=0,
                )
            )
            total += 1
    db.commit()
    log.info("ofertas criadas: %d em %d unidades", total, len(escolhidas))
    return total


def criar_inscricoes(
    db: Session, processo: Processo, quantidade: int, rng: random.Random
) -> int:
    """Cria responsáveis, dependentes e inscrições com as 5 opções."""
    geo = Geocodificador(db)
    regua = servico.perguntas_do_processo(db, processo.id)
    hoje = date.today()

    criadas = 0
    for i in range(quantidade):
        bairro = rng.choice(BAIRROS)
        cpf = gerar_cpf(rng)
        nome_resp = f"{rng.choice(NOMES)} {rng.choice(SOBRENOMES)}"

        responsavel = servico.criar_ou_atualizar_responsavel(
            db,
            geo,
            cpf=cpf,
            nome=nome_resp,
            email=f"resp{i:04d}@exemplo.test",
            ddd_celular="21",
            celular=f"9{rng.randint(10000000, 99999999)}",
            cep=None,
            bairro=bairro,
            logradouro=f"Rua {rng.choice(SOBRENOMES).title()}",
            numero=str(rng.randint(1, 900)),
        )

        # Um em cada oito tem o contato marcado como inválido — o cadastro nasce
        # completo e o telefone só se revela morto na hora da convocação, que é
        # exatamente como o problema aparece na prática.
        if i % 8 == 0:
            responsavel.contato_invalido = True

        # Idade sorteada dentro da faixa de creche (0 a 2 anos na data de corte).
        idade_meses = rng.randint(6, 40)
        nascimento = hoje - timedelta(days=int(idade_meses * 30.4))
        try:
            grupamento = servico.grupamento_por_idade(nascimento, processo.ano)
        except servico.RegraNegocio:
            continue

        dependente = servico.criar_dependente(
            db,
            responsavel,
            nome=f"{rng.choice(NOMES)} {rng.choice(SOBRENOMES)}",
            dt_nascimento=nascimento,
            sexo=rng.choice(["M", "F"]),
            # Metade sem documento: alimenta a fila de colisão de identidade.
            cpf=gerar_cpf(rng) if rng.random() < 0.5 else None,
            filiacao1=nome_resp,
            origem_candidato="Nunca estudou",
            **_deficiencia(rng),
        )

        lat, lon, _bairro_norm, _origem = geo.localizar(bairro=bairro)
        disponiveis = servico.buscar_unidades(
            db,
            grupamento=grupamento,
            turno=str(Turno.INTEGRAL),
            ano=processo.ano,
            lat=lat,
            lon=lon,
            apenas_com_vaga=False,
            limite=12,
        )
        if not disponiveis:
            continue

        # A família escolhe entre as mais próximas — o comportamento observado
        # na base real, com mediana de 1,36 km.
        candidatas = disponiveis[:8]
        escolhidas = rng.sample(candidatas, min(5, len(candidatas)))
        escolhidas.sort(key=lambda u: u.distancia_km or 999)

        respostas = {}
        for pergunta in regua:
            # Perguntas de maior peso são mais raras, como na base real, onde só
            # 9,4% das respostas são "Sim".
            prob = 0.30 if pergunta.pontuacao >= 25 else 0.16
            respostas[pergunta.id] = rng.random() < prob

        try:
            servico.criar_inscricao(
                db,
                processo,
                dependente,
                turno=str(Turno.INTEGRAL),
                unidades=[u.unidade_id for u in escolhidas],
                respostas=respostas,
                grupamento=grupamento,
            )
            criadas += 1
        except servico.RegraNegocio as erro:
            log.debug("inscrição descartada: %s", erro)
            db.rollback()
            continue

        if criadas % 40 == 0:
            db.commit()

    db.commit()
    log.info("inscrições criadas: %d", criadas)
    return criadas


def envelhecer_interacoes(db: Session, rng: random.Random) -> None:
    """Espalha a última interação no tempo para o painel de risco ter faixas.

    Sem isso, todo responsável recém-criado ficaria verde e a tela de risco
    cadastral não mostraria nada — o problema que ela existe para expor é
    justamente o contato antigo.
    """
    momento = agora()
    for indice, responsavel in enumerate(
        db.execute(select(Responsavel).order_by(Responsavel.id)).scalars()
    ):
        # Distribui entre as quatro faixas: verde, âmbar, vermelho e crítico.
        dias = [rng.randint(1, 80), rng.randint(95, 175), rng.randint(200, 900)][
            indice % 3
        ]
        responsavel.dt_ultima_interacao = momento - timedelta(days=dias)
    db.commit()


def executar(db: Session, quantidade: int, seed: int = 2026) -> dict:
    rng = random.Random(seed)
    processo = servico.processo_vigente(db)
    ofertas = criar_ofertas(db, processo, rng)
    inscricoes = criar_inscricoes(db, processo, quantidade, rng)
    envelhecer_interacoes(db, rng)

    vagas = db.execute(
        select(func.coalesce(func.sum(Oferta.vagas_total), 0)).where(
            Oferta.ano == processo.ano
        )
    ).scalar_one()
    return {
        "processo": processo.nome,
        "ofertas": ofertas,
        "vagas": int(vagas),
        "inscricoes": inscricoes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Cenário de demonstração")
    parser.add_argument("--criancas", type=int, default=150)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--limpar", action="store_true")
    args = parser.parse_args()

    configurar_logging(settings.log_level)
    with SessionLocal() as db:
        if args.limpar:
            limpar(db)
            return
        resultado = executar(db, args.criancas, args.seed)
    log.info("=== CENÁRIO PRONTO: %s ===", resultado)


if __name__ == "__main__":
    main()

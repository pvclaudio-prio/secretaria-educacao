"""Testes da camada HTTP.

Verificam os contratos que o frontend consome e, principalmente, os códigos de
erro: uma regra de negócio que devolve 500 em vez de 409 vira tela quebrada
para o servidor da CRE.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.main import app


@pytest.fixture
def cliente(db: Session):
    """TestClient amarrado à sessão isolada do teste."""

    def sessao_de_teste():
        yield db

    app.dependency_overrides[get_db] = sessao_de_teste
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


class TestInfraestrutura:
    def test_health_reporta_estado(self, cliente):
        resposta = cliente.get("/api/health")
        assert resposta.status_code == 200
        corpo = resposta.json()
        assert corpo["status"] in {"ok", "degradado"}
        assert "db" in corpo
        assert "ia_habilitada" in corpo

    def test_rota_de_api_inexistente_devolve_json(self, cliente):
        """404 de API não pode devolver a página do SPA."""
        resposta = cliente.get("/api/v1/rota-que-nao-existe")
        assert resposta.status_code == 404
        assert resposta.headers["content-type"].startswith("application/json")
        assert "não encontrada" in resposta.json()["detail"]

    def test_documentacao_disponivel(self, cliente):
        assert cliente.get("/api/openapi.json").status_code == 200


class TestHub:
    def test_aplicacoes_listam_as_seis_caixas(self, cliente):
        corpo = cliente.get("/api/v1/hub/aplicacoes").json()
        assert len(corpo) == 6
        chaves = {a["chave"] for a in corpo}
        assert chaves == {
            "unidades",
            "inscricao",
            "classificacao",
            "painel",
            "analise",
            "cadastral",
        }

    def test_cada_caixa_declara_o_problema_que_resolve(self, cliente):
        corpo = cliente.get("/api/v1/hub/aplicacoes").json()
        com_eixo = [a for a in corpo if a["eixo"]]
        assert len(com_eixo) == 5  # só "Unidades e Ofertas" é cadastro base


class TestUnidades:
    def _payload(self, codigo="8880001", nome="Creche API"):
        return {
            "codigo": codigo,
            "nome": nome,
            "tipo_gestao": "DIRETA",
            "bairro": "CENTRO",
            "lat": -22.9068,
            "lon": -43.1729,
            "ativo": True,
        }

    def test_ciclo_crud(self, cliente, db, cre):
        criada = cliente.post("/api/v1/unidades", json=self._payload())
        assert criada.status_code == 201
        unidade_id = criada.json()["id"]

        lida = cliente.get(f"/api/v1/unidades/{unidade_id}")
        assert lida.json()["nome"] == "Creche API"

        atualizada = cliente.put(
            f"/api/v1/unidades/{unidade_id}",
            json={**self._payload(nome="Creche API Renomeada")},
        )
        assert atualizada.json()["nome"] == "Creche API Renomeada"

        assert cliente.delete(f"/api/v1/unidades/{unidade_id}").status_code == 204
        assert cliente.get(f"/api/v1/unidades/{unidade_id}").status_code == 404

    def test_codigo_duplicado_devolve_409(self, cliente, db, cre):
        cliente.post("/api/v1/unidades", json=self._payload())
        repetida = cliente.post("/api/v1/unidades", json=self._payload())
        assert repetida.status_code == 409
        assert "já existe unidade" in repetida.json()["detail"]

    def test_codigo_com_zeros_a_esquerda_colide(self, cliente, db, cre):
        """0101601 e 101601 são a mesma unidade da rede."""
        cliente.post("/api/v1/unidades", json=self._payload(codigo="0101601"))
        colidente = cliente.post("/api/v1/unidades", json=self._payload(codigo="101601"))
        assert colidente.status_code == 409

    def test_coordenada_fora_do_rio_devolve_422(self, cliente, db, cre):
        fora = {**self._payload(), "lat": -23.5505, "lon": -46.6333}  # São Paulo
        resposta = cliente.post("/api/v1/unidades", json=fora)
        assert resposta.status_code == 422
        assert "fora do município" in resposta.json()["detail"]

    def test_vagas_ocupadas_maior_que_total_devolve_422(self, cliente, db, cre):
        unidade_id = cliente.post("/api/v1/unidades", json=self._payload()).json()["id"]
        resposta = cliente.post(
            f"/api/v1/unidades/{unidade_id}/ofertas",
            json={
                "ano": 2026,
                "grupamento": "Berçário",
                "turno": "Integral",
                "vagas_total": 10,
                "vagas_ocupadas": 15,
            },
        )
        assert resposta.status_code == 422
        assert "não pode exceder" in resposta.json()["detail"]

    def test_grupamento_invalido_devolve_422(self, cliente, db, cre):
        unidade_id = cliente.post("/api/v1/unidades", json=self._payload()).json()["id"]
        resposta = cliente.post(
            f"/api/v1/unidades/{unidade_id}/ofertas",
            json={
                "ano": 2026,
                "grupamento": "Ensino Médio",
                "turno": "Integral",
                "vagas_total": 10,
            },
        )
        assert resposta.status_code == 422

    def test_excluir_unidade_com_inscricao_devolve_409_e_desativa(
        self, cliente, db, processo, unidades, bairros
    ):
        """Apagar destruiria a trilha da fila; desativar é o efeito pretendido."""
        from tests.test_convocacao import montar_candidato

        montar_candidato(db, processo, unidades, 0, True)
        resposta = cliente.delete(f"/api/v1/unidades/{unidades[0].id}")

        assert resposta.status_code == 409
        assert "não pode ser excluída" in resposta.json()["detail"]
        db.refresh(unidades[0])
        assert unidades[0].ativo is False

    def test_filtro_por_cre(self, cliente, db, cre, unidades):
        resposta = cliente.get(f"/api/v1/unidades?cre={cre.numero}")
        assert resposta.status_code == 200
        assert resposta.json()["total"] >= 3

    def test_filtro_por_cre_sem_unidades_volta_vazio(self, cliente, db, unidades):
        # A 11ª CRE existe na rede mas não tem unidade nas fixtures.
        assert cliente.get("/api/v1/unidades?cre=11").json()["total"] == 0


class TestProcessosERegua:
    def test_regua_traz_os_pesos_do_processo(self, cliente, db, processo):
        corpo = cliente.get(f"/api/v1/processos/{processo.id}/regua").json()
        assert len(corpo) == 6
        cadunico = next(p for p in corpo if "CadÚnico" in p["texto"])
        assert cadunico["pontuacao"] == 51

    def test_editar_peso_com_resposta_registrada_devolve_409(
        self, cliente, db, processo, unidades, bairros
    ):
        """Mudar a régua no meio do processo alteraria pontuação já atribuída."""
        from tests.test_convocacao import montar_candidato

        montar_candidato(db, processo, unidades, 0, True)
        regua = cliente.get(f"/api/v1/processos/{processo.id}/regua").json()
        cadunico = next(p for p in regua if "CadÚnico" in p["texto"])

        resposta = cliente.put(
            f"/api/v1/processos/{processo.id}/regua/{cadunico['id']}",
            json={"pontuacao": 99},
        )
        assert resposta.status_code == 409
        assert "já foi respondido" in resposta.json()["detail"]

    def test_editar_peso_sem_inscricao_funciona(self, cliente, db, processo):
        regua = cliente.get(f"/api/v1/processos/{processo.id}/regua").json()
        alvo = regua[0]
        resposta = cliente.put(
            f"/api/v1/processos/{processo.id}/regua/{alvo['id']}",
            json={"pontuacao": 60},
        )
        assert resposta.status_code == 200
        assert resposta.json()["pontuacao"] == 60


class TestInscricaoHTTP:
    def test_formulario_traz_regua_e_combos(self, cliente, db, processo):
        corpo = cliente.get("/api/v1/inscricoes/formulario").json()
        assert len(corpo["perguntas"]) == 6
        assert corpo["peso_total"] == 84  # 51+25+4+4+0+0
        assert len(corpo["tipos_deficiencia"]) == 11
        assert len(corpo["origens_candidato"]) >= 6

    def test_grupamento_explica_inelegibilidade(self, cliente, db, processo):
        corpo = cliente.get(
            "/api/v1/inscricoes/grupamento?dt_nascimento=2015-01-01"
        ).json()
        assert corpo["elegivel"] is False
        assert "fora da faixa" in corpo["motivo"]

    def test_cpf_invalido_devolve_422(self, cliente, db, processo, unidades, bairros):
        resposta = cliente.post(
            "/api/v1/inscricoes",
            json={
                "responsavel": {
                    "cpf": "11111111111",
                    "nome": "Teste",
                    "email": "a@b.test",
                    "bairro": "CENTRO",
                },
                "dependente": {
                    "nome": "Criança",
                    "dt_nascimento": f"{processo.ano - 1}-06-15",
                    "sexo": "F",
                },
                "turno": "Integral",
                "unidades": [unidades[0].id],
                "respostas": {},
            },
        )
        assert resposta.status_code == 422
        assert "CPF inválido" in resposta.json()["detail"]

    def test_inscricao_completa_devolve_ticket(
        self, cliente, db, processo, unidades, bairros
    ):
        resposta = cliente.post(
            "/api/v1/inscricoes",
            json={
                "responsavel": {
                    "cpf": "52998224725",
                    "nome": "Responsável Ticket",
                    "email": "ticket@teste.test",
                    "ddd_celular": "21",
                    "celular": "988887777",
                    "bairro": "CENTRO",
                },
                "dependente": {
                    "nome": "Criança Ticket",
                    "dt_nascimento": f"{processo.ano - 1}-06-15",
                    "sexo": "F",
                    "filiacao1": "Responsável Ticket",
                },
                "turno": "Integral",
                "unidades": [u.id for u in unidades],
                "respostas": {},
            },
        )
        assert resposta.status_code == 201
        ticket = resposta.json()
        assert ticket["protocolo"].startswith(f"SME-{processo.ano}-")
        assert len(ticket["opcoes"]) == 3
        assert ticket["documentos"]
        # As opções vêm com a distância — a informação que hoje falta.
        assert all(o["distancia_km"] is not None for o in ticket["opcoes"])


class TestConsultaPublica:
    def test_dados_errados_devolvem_404_generico(self, cliente, db, processo):
        """A mensagem não pode confirmar se o protocolo existe."""
        resposta = cliente.post(
            "/api/v1/consulta",
            json={"protocolo": "SME-2026-999999-9999", "dt_nascimento": "2025-01-01"},
        )
        assert resposta.status_code == 404
        assert "não encontramos" in resposta.json()["detail"]

    def test_consulta_por_protocolo(
        self, cliente, db, processo, unidades, bairros
    ):
        from tests.test_convocacao import montar_candidato

        inscricao = montar_candidato(db, processo, unidades, 0, True)
        resposta = cliente.post(
            "/api/v1/consulta",
            json={
                "protocolo": inscricao.protocolo,
                "dt_nascimento": str(inscricao.dependente.dt_nascimento),
            },
        )
        assert resposta.status_code == 200
        corpo = resposta.json()
        assert corpo["protocolo"] == inscricao.protocolo
        assert corpo["memoria"]["total_declarado"] == corpo["pontuacao"]
        assert corpo["historico"], "histórico vazio quebra o Gap 1 do lado da família"

    def test_validar_convocacao_inexistente_devolve_404(self, cliente, db):
        assert (
            cliente.post("/api/v1/consulta/convocacoes/999999/validar").status_code
            == 404
        )


class TestNotificacoes:
    def test_resumo_afirma_que_nada_foi_enviado(self, cliente, db):
        corpo = cliente.get("/api/v1/notificacoes/resumo").json()
        assert corpo["enviadas_de_verdade"] == 0
        assert "não integra gateway" in corpo["aviso"]
        assert set(corpo["canais_disponiveis"]) == {
            "TELEFONE",
            "EMAIL",
            "WHATSAPP",
            "SMS",
        }


class TestClassificacaoHTTP:
    def test_politicas_descrevem_as_duas_logicas(self, cliente):
        corpo = cliente.get("/api/v1/classificacao/politicas").json()
        assert {p["codigo"] for p in corpo} == {"ATUAL", "DIFERIDA"}
        atual = next(p for p in corpo if p["codigo"] == "ATUAL")
        assert "5 unidades" in atual["descricao"]

    def test_simular_ano_fora_do_historico_devolve_422(self, cliente, db):
        resposta = cliente.post("/api/v1/classificacao/simular/historico/2019")
        assert resposta.status_code == 422
        assert "2021 a 2025" in resposta.json()["detail"]

    def test_classificar_sem_oferta_devolve_409(self, cliente, db, processo):
        resposta = cliente.post(
            f"/api/v1/classificacao/processos/{processo.id}/executar"
        )
        assert resposta.status_code == 409
        assert "nenhuma oferta" in resposta.json()["detail"]


class TestDocumentos:
    def test_limites_expostos_para_o_front(self, cliente):
        corpo = cliente.get("/api/v1/documentos/limites").json()
        assert corpo["tamanho_max_mb"] == 10
        assert "application/pdf" in corpo["tipos_aceitos"]

    def test_upload_de_tipo_invalido_devolve_415(
        self, cliente, db, processo, unidades, bairros
    ):
        from tests.test_convocacao import montar_candidato

        inscricao = montar_candidato(db, processo, unidades, 0, True)
        resposta = cliente.post(
            "/api/v1/documentos",
            data={"inscricao_id": inscricao.id},
            files={"arquivo": ("virus.exe", b"MZ", "application/x-msdownload")},
        )
        assert resposta.status_code == 415

    def test_upload_grande_demais_devolve_413(
        self, cliente, db, processo, unidades, bairros
    ):
        from tests.test_convocacao import montar_candidato

        inscricao = montar_candidato(db, processo, unidades, 0, True)
        gigante = b"%PDF-1.4" + b"0" * (11 * 1024 * 1024)
        resposta = cliente.post(
            "/api/v1/documentos",
            data={"inscricao_id": inscricao.id},
            files={"arquivo": ("grande.pdf", gigante, "application/pdf")},
        )
        assert resposta.status_code == 413


class TestCadastral:
    def test_faixas_explicam_os_criterios(self, cliente):
        corpo = cliente.get("/api/v1/cadastral/faixas").json()
        assert len(corpo) == 4
        critico = next(f for f in corpo if f["faixa"] == "CRITICO")
        assert "sem nenhuma via de contato" in critico["criterio"]

    def test_token_invalido_devolve_404(self, cliente, db):
        resposta = cliente.get("/api/v1/cadastral/atualizar/token-que-nao-existe")
        assert resposta.status_code == 404
        assert "inválido ou expirado" in resposta.json()["detail"]

    def test_registros_de_candidato_inexistente_devolve_404(self, cliente):
        resposta = cliente.get("/api/v1/cadastral/identidade/999999/registros")
        assert resposta.status_code == 404

    def test_registros_do_candidato_traz_as_linhas_do_mesmo_aluno(self, cliente, db):
        from app.models.analitico import HistoricoInscricao, IdentidadeCandidata

        db.add(
            IdentidadeCandidata(
                aluno_anon="ALU_TESTE_COLISAO",
                nivel_chave="NOME_NASCIMENTO",
                escore_colisao=0.6,
                sexo_divergente=True,
                nascimento_divergente=False,
                responsavel_divergente=False,
                bairro_divergente=False,
                n_inscricoes=2,
                n_anos=2,
                sinais={"sexos": ["M", "F"]},
                status_revisao="SUSPEITA",
            )
        )
        for ano, sexo in ((2024, "M"), (2025, "F")):
            db.add(
                HistoricoInscricao(
                    ano=ano,
                    prm_id=1,
                    plm_id=1,
                    ipl_id=ano,
                    opcao=1,
                    unidade="9900001",
                    unidade_norm="9900001",
                    aluno_anon="ALU_TESTE_COLISAO",
                    sexo_crianca=sexo,
                    situacao="ATENDIDO",
                )
            )
        # Linha de outro aluno, para confirmar que o filtro não vaza.
        db.add(
            HistoricoInscricao(
                ano=2025,
                prm_id=1,
                plm_id=1,
                ipl_id=999,
                opcao=1,
                unidade="9900001",
                unidade_norm="9900001",
                aluno_anon="ALU_OUTRO",
                sexo_crianca="M",
                situacao="ATENDIDO",
            )
        )
        db.flush()
        candidato_id = (
            db.query(IdentidadeCandidata)
            .filter_by(aluno_anon="ALU_TESTE_COLISAO")
            .one()
            .id
        )

        resposta = cliente.get(f"/api/v1/cadastral/identidade/{candidato_id}/registros")
        assert resposta.status_code == 200
        corpo = resposta.json()
        assert len(corpo) == 2
        assert {r["sexo_crianca"] for r in corpo} == {"M", "F"}
        assert corpo[0]["ano"] == 2025  # mais recente primeiro

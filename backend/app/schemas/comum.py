"""Schemas Pydantic compartilhados pela API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class Base(BaseModel):
    """Base com leitura de atributos de ORM."""

    model_config = ConfigDict(from_attributes=True)


class Pagina(BaseModel, Generic[T]):
    """Resposta paginada padrão."""

    itens: list[T]
    total: int
    pagina: int = 1
    tamanho: int = 50

    @property
    def paginas(self) -> int:
        return max(1, -(-self.total // self.tamanho))


class Mensagem(BaseModel):
    detalhe: str


class ResumoHub(BaseModel):
    """KPIs ao vivo das seis aplicações do hub."""

    unidades: int
    unidades_com_geo: int
    vagas_ofertadas: int
    vagas_livres: int
    inscricoes: int
    inscricoes_vigentes: int
    aguardando_confirmacao: int
    sla_estourado: int
    inconsistencias: int
    responsaveis_em_risco: int
    identidades_suspeitas: int
    processo_vigente: str | None
    historico_opcoes: int
    historico_criancas: int
    ia_habilitada: bool


# --------------------------------------------------------------------------
# Rede
# --------------------------------------------------------------------------


class CREResumo(Base):
    id: int
    numero: int
    nome: str


class OfertaEntrada(BaseModel):
    ano: int = Field(ge=2020, le=2100)
    grupamento: str
    turno: str
    vagas_total: int = Field(ge=0)
    vagas_ocupadas: int = Field(default=0, ge=0)


class OfertaSaida(Base):
    id: int
    unidade_id: int
    ano: int
    grupamento: str
    turno: str
    vagas_total: int
    vagas_ocupadas: int
    vagas_livres: int


class UnidadeEntrada(BaseModel):
    codigo: str = Field(min_length=1, max_length=16)
    nome: str = Field(min_length=1, max_length=200)
    tipo: str | None = None
    tipo_gestao: str = "DIRETA"
    cre_numero: int | None = Field(default=None, ge=1, le=11)
    microarea: str | None = None
    logradouro: str | None = None
    numero: str | None = None
    complemento: str | None = None
    bairro: str | None = None
    cep: str | None = None
    lat: float | None = None
    lon: float | None = None
    ativo: bool = True


class UnidadeSaida(Base):
    id: int
    codigo: str
    codigo_norm: str
    nome: str
    tipo: str | None
    tipo_gestao: str
    cre_id: int | None
    microarea: str | None
    logradouro: str | None
    numero: str | None
    bairro: str | None
    cep: str | None
    lat: float | None
    lon: float | None
    ativo: bool
    ofertas: list[OfertaSaida] = []


# --------------------------------------------------------------------------
# Processo e régua
# --------------------------------------------------------------------------


class PerguntaSaida(Base):
    id: int
    ich_perg_id: int
    ordem: int
    pontuacao: int
    is_criterio_desempate: bool
    texto: str


class PerguntaAtualizacao(BaseModel):
    pontuacao: int | None = Field(default=None, ge=0, le=1000)
    ordem: int | None = None
    texto: str | None = None
    is_criterio_desempate: bool | None = None


class ProcessoSaida(Base):
    id: int
    prm_id: int
    ano: int
    nome: str
    vigente: bool
    dt_inscricao_ini: date | None
    dt_inscricao_fim: date | None
    dt_classificacao: date | None
    dt_resultado: date | None
    dt_confirmacao_ini: date | None
    dt_confirmacao_fim: date | None
    prazo_validacao_dias_uteis: int
    dias_tentativa_contato: int


# --------------------------------------------------------------------------
# Inscrição
# --------------------------------------------------------------------------


class ResponsavelEntrada(BaseModel):
    cpf: str
    nome: str
    email: str | None = None
    ddd_telefone: str | None = None
    telefone: str | None = None
    ddd_celular: str | None = None
    celular: str | None = None
    cep: str | None = None
    logradouro: str | None = None
    numero: str | None = None
    complemento: str | None = None
    bairro: str | None = None


class ResponsavelSaida(Base):
    id: int
    cpf: str
    nome: str
    email: str | None
    telefone: str | None
    celular: str | None
    cep: str | None
    bairro: str | None
    lat: float | None
    lon: float | None
    origem_geo: str | None
    contato_invalido: bool
    dt_ultima_interacao: datetime | None


class DependenteEntrada(BaseModel):
    nome: str
    dt_nascimento: date
    sexo: str = Field(pattern="^[MF]$")
    cpf: str | None = None
    dnv: str | None = None
    nis: str | None = None
    filiacao1: str | None = None
    filiacao1_consta_certidao: bool = True
    filiacao2: str | None = None
    filiacao2_consta_certidao: bool = True
    origem_candidato: str | None = None
    possui_deficiencia: bool = False
    tipo_deficiencia: str | None = None


class DependenteSaida(Base):
    id: int
    responsavel_id: int
    nome: str
    dt_nascimento: date
    sexo: str
    possui_deficiencia: bool
    tipo_deficiencia: str | None
    nivel_chave: str | None


class UnidadeDisponivelSaida(BaseModel):
    unidade_id: int
    codigo: str
    nome: str
    bairro: str | None
    cre: int | None
    tipo_gestao: str
    lat: float | None
    lon: float | None
    vagas_total: int
    vagas_livres: int
    distancia_km: float | None
    alerta_distancia: bool
    ocupacao_pct: float
    fila_atual: int
    tempo_estimado_semanas: float


class InscricaoEntrada(BaseModel):
    responsavel: ResponsavelEntrada
    dependente: DependenteEntrada
    turno: str
    unidades: list[int] = Field(min_length=1, max_length=5)
    respostas: dict[int, bool] = {}


class OpcaoSaida(Base):
    id: int
    ordem: int
    unidade_id: int
    distancia_km: float | None
    situacao: str
    classificacao: int | None


class InscricaoSaida(Base):
    id: int
    protocolo: str
    processo_id: int
    dependente_id: int
    grupamento: str
    turno: str
    pontuacao_total: int
    situacao: str
    dt_criacao: datetime
    opcoes: list[OpcaoSaida] = []


class LinhaMemoriaSaida(BaseModel):
    texto: str
    ordem: int
    peso: int
    is_criterio_desempate: bool
    respondeu_sim: bool
    confirmado: bool
    origem_confirmacao: str
    pontos_declarados: int
    pontos_confirmados: int


class MemoriaCalculoSaida(BaseModel):
    """Memória de cálculo — a conta aberta que fecha o Gap 4."""

    inscricao_id: int
    protocolo: str
    processo_ano: int
    total_declarado: int
    total_confirmado: int
    linhas: list[LinhaMemoriaSaida]


# --------------------------------------------------------------------------
# Consulta pública
# --------------------------------------------------------------------------


class ConsultaEntrada(BaseModel):
    protocolo: str | None = None
    dt_nascimento: date
    nome_candidato: str | None = None
    nome_filiacao: str | None = None


class EventoSaida(BaseModel):
    situacao_de: str | None
    situacao_para: str
    ocorrido_em: datetime
    ator: str
    motivo: str | None


class ResultadoConsulta(BaseModel):
    protocolo: str
    crianca: str
    grupamento: str
    turno: str
    pontuacao: int
    situacao: str
    unidade_alocada: str | None
    posicao_fila: int | None
    pode_validar: bool
    prazo_validacao: date | None
    dias_uteis_restantes: int | None
    convocacao_id: int | None
    memoria: MemoriaCalculoSaida
    historico: list[EventoSaida]
    opcoes: list[dict[str, Any]]


# --------------------------------------------------------------------------
# Notificações
# --------------------------------------------------------------------------


class NotificacaoSaida(Base):
    id: int
    canal: str
    tipo: str
    destino: str | None
    assunto: str | None
    corpo: str
    status: str
    gerado_por_ia: bool
    criado_em: datetime


class PreviewSaida(BaseModel):
    """As quatro peças da mensagem, prontas para exibição. Nada é enviado."""

    contexto: dict[str, Any]
    mensagens: list[NotificacaoSaida]
    gerado_por_ia: bool
    aviso: str = (
        "Pré-visualização. Nenhuma mensagem foi enviada — o MVP não integra "
        "gateway de e-mail, SMS ou WhatsApp."
    )

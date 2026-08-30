/** Cliente HTTP da API e tipos compartilhados. */

const BASE = '/api/v1'

export class ErroApi extends Error {
  constructor(
    public status: number,
    mensagem: string,
  ) {
    super(mensagem)
    this.name = 'ErroApi'
  }
}

async function tratar<T>(resposta: Response): Promise<T> {
  if (!resposta.ok) {
    let detalhe = `Erro ${resposta.status}`
    try {
      const corpo = await resposta.json()
      // O FastAPI devolve `detail` como string nas nossas rotas e como lista
      // de objetos nos erros de validação do Pydantic.
      if (typeof corpo.detail === 'string') detalhe = corpo.detail
      else if (Array.isArray(corpo.detail))
        detalhe = corpo.detail
          .map((d: { loc?: string[]; msg?: string }) =>
            `${d.loc?.slice(1).join('.') ?? ''}: ${d.msg ?? ''}`.trim(),
          )
          .join('; ')
    } catch {
      /* resposta sem corpo JSON: mantém a mensagem genérica */
    }
    throw new ErroApi(resposta.status, detalhe)
  }
  if (resposta.status === 204) return undefined as T
  return resposta.json()
}

export const api = {
  get: <T>(caminho: string) =>
    fetch(`${BASE}${caminho}`).then((r) => tratar<T>(r)),

  post: <T>(caminho: string, corpo?: unknown) =>
    fetch(`${BASE}${caminho}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: corpo === undefined ? undefined : JSON.stringify(corpo),
    }).then((r) => tratar<T>(r)),

  put: <T>(caminho: string, corpo: unknown) =>
    fetch(`${BASE}${caminho}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(corpo),
    }).then((r) => tratar<T>(r)),

  del: (caminho: string) =>
    fetch(`${BASE}${caminho}`, { method: 'DELETE' }).then((r) =>
      tratar<void>(r),
    ),

  upload: <T>(caminho: string, dados: FormData) =>
    fetch(`${BASE}${caminho}`, { method: 'POST', body: dados }).then((r) =>
      tratar<T>(r),
    ),
}

// --------------------------------------------------------------------------
// Tipos
// --------------------------------------------------------------------------

export interface ResumoHub {
  unidades: number
  unidades_com_geo: number
  vagas_ofertadas: number
  vagas_livres: number
  inscricoes: number
  inscricoes_vigentes: number
  aguardando_confirmacao: number
  sla_estourado: number
  inconsistencias: number
  responsaveis_em_risco: number
  identidades_suspeitas: number
  processo_vigente: string | null
  historico_opcoes: number
  historico_criancas: number
  ia_habilitada: boolean
}

export interface Aplicacao {
  chave: string
  titulo: string
  descricao: string
  rota: string
  icone: string
  eixo: string | null
}

export interface Oferta {
  id: number
  unidade_id: number
  ano: number
  grupamento: string
  turno: string
  vagas_total: number
  vagas_ocupadas: number
  vagas_livres: number
}

export interface Unidade {
  id: number
  codigo: string
  codigo_norm: string
  nome: string
  tipo: string | null
  tipo_gestao: string
  cre_id: number | null
  microarea: string | null
  logradouro: string | null
  numero: string | null
  bairro: string | null
  cep: string | null
  lat: number | null
  lon: number | null
  ativo: boolean
  ofertas: Oferta[]
}

export interface Pagina<T> {
  itens: T[]
  total: number
  pagina: number
  tamanho: number
}

export interface Pergunta {
  id: number
  ich_perg_id: number
  ordem: number
  pontuacao: number
  is_criterio_desempate: boolean
  texto: string
}

export interface UnidadeDisponivel {
  unidade_id: number
  codigo: string
  nome: string
  bairro: string | null
  cre: number | null
  tipo_gestao: string
  lat: number | null
  lon: number | null
  vagas_total: number
  vagas_livres: number
  distancia_km: number | null
  alerta_distancia: boolean
  ocupacao_pct: number
  fila_atual: number
  tempo_estimado_semanas: number
}

export interface ItemFila {
  opcao_id: number
  inscricao_id: number
  protocolo: string
  crianca: string
  unidade_id: number
  unidade: string
  cre: number | null
  grupamento: string
  turno: string
  situacao: string
  pontuacao: number
  classificacao: number | null
  aguardando_desde: string | null
  horas_aguardando: number | null
  dias_uteis_aguardando: number | null
  prazo: string | null
  dias_uteis_restantes: number | null
  semaforo: 'VERDE' | 'AMBAR' | 'VERMELHO'
  convocacao_id: number | null
  status_convocacao: string | null
  tentativas_feitas: number
  tentativas_previstas: number
}

export interface Achado {
  regra: string
  titulo: string
  descricao: string
  severidade: string
  referencia: Record<string, unknown>
  acao_sugerida: string
}

export interface MetricasPolitica {
  politica: string
  criancas: number
  vagas_ofertadas: number
  ofertas_emitidas: number
  vagas_preenchidas: number
  vagas_fantasma: number
  criancas_multi_vaga: number
  cancelamentos_previstos: number
  rodadas_convocacao: number
  sem_vaga: number
  taxa_preenchimento: number
  ordem_media_atendida: number | null
  distancia_mediana_km: number | null
}

export interface Comparativo {
  cenario: string
  seed: number
  duracao_s: number
  resultados: Record<string, MetricasPolitica>
  ganho: {
    vagas_fantasma_eliminadas: number
    cancelamentos_evitados: number
    criancas_a_mais_atendidas: number
    ganho_preenchimento_pp: number
  }
  leitura: string
  simulacao_id?: number
  criado_em?: string
  desfecho_real?: {
    ano: number
    opcoes: number
    criancas: number
    cancelado_pelo_sistema: number
    pct_cancelado_pelo_sistema: number
    por_situacao: Record<string, number>
  }
}

export interface LinhaMemoria {
  texto: string
  ordem: number
  peso: number
  is_criterio_desempate: boolean
  respondeu_sim: boolean
  confirmado: boolean
  origem_confirmacao: string
  pontos_declarados: number
  pontos_confirmados: number
}

export interface ResultadoConsulta {
  protocolo: string
  crianca: string
  grupamento: string
  turno: string
  pontuacao: number
  situacao: string
  unidade_alocada: string | null
  posicao_fila: number | null
  pode_validar: boolean
  prazo_validacao: string | null
  dias_uteis_restantes: number | null
  convocacao_id: number | null
  memoria: {
    inscricao_id: number
    protocolo: string
    processo_ano: number
    total_declarado: number
    total_confirmado: number
    linhas: LinhaMemoria[]
  }
  historico: {
    situacao_de: string | null
    situacao_para: string
    ocorrido_em: string
    ator: string
    motivo: string | null
  }[]
  opcoes: {
    ordem: number
    unidade: string
    bairro: string | null
    distancia_km: number | null
    situacao: string
    classificacao: number | null
  }[]
}

export interface Notificacao {
  id: number
  canal: string
  tipo: string
  destino: string | null
  assunto: string | null
  corpo: string
  status: string
  gerado_por_ia: boolean
  criado_em: string
}

export interface Preview {
  contexto: Record<string, unknown>
  mensagens: Notificacao[]
  gerado_por_ia: boolean
  aviso: string
}

export interface RiscoCadastral {
  responsavel_id: number
  nome: string
  cpf: string
  email: string | null
  telefone: string | null
  celular: string | null
  bairro: string | null
  dias_sem_interacao: number | null
  ultima_interacao: string | null
  faixa: 'VERDE' | 'AMBAR' | 'VERMELHO' | 'CRITICO'
  motivo: string
  contato_invalido: boolean
  tem_contato: boolean
  inscricoes_ativas: number
  token: string | null
}

export interface CasoIdentidade {
  id: number
  aluno_anon: string
  escore_colisao: number
  nivel_chave: string
  sexo_divergente: boolean
  nascimento_divergente: boolean
  responsavel_divergente: boolean
  bairro_divergente: boolean
  n_inscricoes: number
  n_anos: number
  sinais: Record<string, unknown>
  status_revisao: string
  revisado_por: string | null
  revisado_em: string | null
}

export interface RegistroHistoricoIdentidade {
  id: number
  ano: number
  unidade: string
  nome_unidade: string | null
  grupamento: string | null
  horario: string | null
  data_criacao: string | null
  sexo_crianca: string | null
  nascimento_anomes: string | null
  responsavel_anon: string | null
  bairro: string | null
  situacao: string
}

export interface UnidadeMapa {
  id: number
  codigo: string
  nome: string
  bairro: string | null
  cre: number | null
  tipo_gestao: string
  lat: number
  lon: number
  procura: number
  atendidas: number
  em_espera: number
  pressao: number | null
}

export interface Fluxo {
  bairro: string
  origem: { lat: number; lon: number }
  unidade: string
  destino: { lat: number; lon: number }
  volume: number
  distancia_km: number
}

export interface NoDemandaMapa {
  bairro: string
  nome_bairro: string
  lat: number
  lon: number
  demanda: number
  deficit: number
}

export interface NoOfertaMapa {
  codigo: string
  nome: string
  lat: number
  lon: number
  capacidade: number
  usada: number
  ocupacao_pct: number
}

export interface BairroDeficit {
  bairro: string
  nome_bairro: string
  deficit: number
}

export interface InsightAlocacao {
  severidade: 'positivo' | 'atencao' | 'critico'
  titulo: string
  descricao: string
}

export interface ResultadoAlocacaoMapa {
  ano: number
  raio_km: number
  resumo: {
    demanda_total: number
    demanda_atendida: number
    capacidade_total: number
    capacidade_usada: number
    pct_atendida: number
    distancia_media_km: number
  }
  demandas: NoDemandaMapa[]
  ofertas: NoOfertaMapa[]
  bairros_com_deficit: BairroDeficit[]
  insights: InsightAlocacao[]
}

export interface Insight {
  disponivel: boolean
  motivo?: string
  cache?: boolean
  modelo?: string
  titulo?: string
  o_que_esta_acontecendo?: string[]
  por_que?: string[]
  o_que_fazer?: { acao: string; responsavel: string; impacto_esperado: string }[]
  ressalvas?: string[]
}

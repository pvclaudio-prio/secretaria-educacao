/**
 * Inscrição — o wizard que corrige o ponto crítico do Eixo 2.
 *
 * O briefing: "o ponto crítico do fluxo está na escolha das 5 unidades pelo
 * responsável, feita sem qualquer critério de distância ou território, o que
 * resulta em opções inviáveis e, consequentemente, em futuros cancelamentos."
 *
 * No passo 4, a busca só mostra unidades com vaga no grupamento e turno
 * derivados da idade, ordenadas por distância, com a quilometragem em destaque
 * e aviso acima de 5 km. A medição sobre 2025 mostra que a família já escolhe
 * perto — mediana de 1,36 km —, então a ordenação acompanha o comportamento
 * real em vez de impor uma restrição nova.
 */

import { useMemo, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { api, type Pergunta, type UnidadeDisponivel } from '../lib/api'
import {
  Aviso,
  CabecalhoPagina,
  Campo,
  Carregando,
  ErroBloco,
  Pilula,
  Vazio,
  Vidro,
} from '../components/ui'

interface Formulario {
  processo: {
    id: number
    ano: number
    nome: string
    dt_inscricao_ini: string | null
    dt_confirmacao_ini: string | null
    dt_confirmacao_fim: string | null
  }
  perguntas: Pergunta[]
  peso_total: number
  origens_candidato: string[]
  tipos_deficiencia: string[]
  documentos_necessarios: string[]
}

interface Grupamento {
  data_corte: string
  idade_na_data_corte: number
  grupamento: string | null
  elegivel: boolean
  motivo: string | null
}

const PASSOS = [
  'Responsável',
  'Dependente',
  'Critérios',
  'Unidades',
  'Ticket',
]

const vazio = {
  cpf: '',
  nome: '',
  email: '',
  ddd_telefone: '',
  telefone: '',
  ddd_celular: '',
  celular: '',
  cep: '',
  logradouro: '',
  numero: '',
  complemento: '',
  bairro: '',
}

const dependenteVazio = {
  nome: '',
  dt_nascimento: '',
  sexo: 'F',
  cpf: '',
  dnv: '',
  nis: '',
  filiacao1: '',
  filiacao1_consta_certidao: true,
  filiacao2: '',
  filiacao2_consta_certidao: true,
  origem_candidato: '',
  possui_deficiencia: false,
  tipo_deficiencia: '',
}

export function Inscricao() {
  const [passo, setPasso] = useState(0)
  const [responsavel, setResponsavel] = useState({ ...vazio })
  const [dependente, setDependente] = useState({ ...dependenteVazio })
  const [turno, setTurno] = useState('Integral')
  const [respostas, setRespostas] = useState<Record<number, boolean>>({})
  const [escolhidas, setEscolhidas] = useState<UnidadeDisponivel[]>([])
  const [ticket, setTicket] = useState<Record<string, any> | null>(null)
  const [unidadeSelecionada, setUnidadeSelecionada] =
    useState<UnidadeDisponivel | null>(null)

  const formulario = useQuery({
    queryKey: ['formulario-inscricao'],
    queryFn: () => api.get<Formulario>('/inscricoes/formulario'),
  })

  const grupamento = useQuery({
    queryKey: ['grupamento', dependente.dt_nascimento],
    queryFn: () =>
      api.get<Grupamento>(
        `/inscricoes/grupamento?dt_nascimento=${dependente.dt_nascimento}`,
      ),
    enabled: dependente.dt_nascimento.length === 10,
  })

  const disponiveis = useQuery({
    queryKey: [
      'unidades-disponiveis',
      grupamento.data?.grupamento,
      turno,
      responsavel.cep,
      responsavel.bairro,
    ],
    queryFn: () => {
      const params = new URLSearchParams({
        grupamento: grupamento.data!.grupamento!,
        turno,
      })
      if (responsavel.cep) params.set('cep', responsavel.cep)
      if (responsavel.bairro) params.set('bairro', responsavel.bairro)
      return api.get<UnidadeDisponivel[]>(
        `/inscricoes/unidades-disponiveis?${params}`,
      )
    },
    enabled: passo === 3 && !!grupamento.data?.grupamento,
  })

  const criar = useMutation({
    mutationFn: () =>
      api.post<Record<string, any>>('/inscricoes', {
        responsavel,
        dependente: {
          ...dependente,
          cpf: dependente.cpf || null,
          dnv: dependente.dnv || null,
          nis: dependente.nis || null,
          origem_candidato: dependente.origem_candidato || null,
          tipo_deficiencia: dependente.possui_deficiencia
            ? dependente.tipo_deficiencia
            : null,
        },
        turno,
        unidades: escolhidas.map((u) => u.unidade_id),
        respostas,
      }),
    onSuccess: (dados) => {
      setTicket(dados)
      setPasso(4)
    },
  })

  const pontuacaoPrevista = useMemo(() => {
    if (!formulario.data) return 0
    return formulario.data.perguntas
      .filter((p) => respostas[p.id])
      .reduce((soma, p) => soma + p.pontuacao, 0)
  }, [respostas, formulario.data])

  const temContato = !!(
    responsavel.email ||
    responsavel.telefone ||
    responsavel.celular
  )

  const formatarTempoFila = (u: UnidadeDisponivel) => {
    if (u.vagas_livres > 0 || u.tempo_estimado_semanas <= 0) {
      return 'Vaga imediata'
    }
    const semanas = Math.round(u.tempo_estimado_semanas)
    return `~${semanas} semana${semanas === 1 ? '' : 's'} de fila · ${u.fila_atual} criança${
      u.fila_atual === 1 ? '' : 's'
    } aguardando`
  }

  const sugestoesProximas = useMemo(() => {
    if (!unidadeSelecionada || !disponiveis.data) return []
    return disponiveis.data
      .filter(
        (u) =>
          u.unidade_id !== unidadeSelecionada.unidade_id &&
          u.tempo_estimado_semanas < unidadeSelecionada.tempo_estimado_semanas,
      )
      .sort(
        (a, b) =>
          a.tempo_estimado_semanas - b.tempo_estimado_semanas ||
          (a.distancia_km ?? Infinity) - (b.distancia_km ?? Infinity),
      )
      .slice(0, 3)
  }, [unidadeSelecionada, disponiveis.data])

  if (formulario.isLoading) return <div className="pagina"><Carregando linhas={5} /></div>
  if (formulario.error)
    return <div className="pagina"><ErroBloco erro={formulario.error} /></div>
  if (!formulario.data) return null

  const dados = formulario.data

  return (
    <div className="pagina">
      <CabecalhoPagina
        sobrancelha={`Eixo 2 · Escolha das unidades · ${dados.processo.nome}`}
        titulo="Inscrição de dependente"
        descricao="As cinco opções são apresentadas por distância à casa do responsável, filtradas pelo grupamento e turno que a idade da criança permite."
      />

      <div className="passos">
        {PASSOS.map((rotulo, i) => (
          <span key={rotulo} style={{ display: 'contents' }}>
            <span
              className={`passo ${i === passo ? 'passo--ativo' : ''} ${
                i < passo ? 'passo--concluido' : ''
              }`}
              style={{ cursor: i < 4 || ticket ? 'pointer' : 'default' }}
              onClick={() => (i < 4 || ticket) && setPasso(i)}
            >
              <span className="passo__num">{i < passo ? '✓' : i + 1}</span>
              {rotulo}
            </span>
            {i < PASSOS.length - 1 && <span className="passo__ligacao" />}
          </span>
        ))}
      </div>

      {/* Passo 1 — Responsável */}
      {passo === 0 && (
        <Vidro className="painel entra">
          <h2 style={{ marginBottom: 'var(--e4)' }}>Dados do responsável</h2>
          <div className="grade-form">
            <Campo rotulo="CPF" obrigatorio ajuda="Somente números ou com máscara">
              <input
                className="entrada entrada--mono"
                value={responsavel.cpf}
                maxLength={14}
                onChange={(e) =>
                  setResponsavel({ ...responsavel, cpf: e.target.value })
                }
                placeholder="000.000.000-00"
              />
            </Campo>
            <Campo rotulo="Nome completo" obrigatorio>
              <input
                className="entrada"
                value={responsavel.nome}
                onChange={(e) =>
                  setResponsavel({ ...responsavel, nome: e.target.value })
                }
              />
            </Campo>
            <Campo rotulo="E-mail">
              <input
                className="entrada"
                type="email"
                value={responsavel.email}
                onChange={(e) =>
                  setResponsavel({ ...responsavel, email: e.target.value })
                }
              />
            </Campo>
            <Campo rotulo="DDD + Telefone">
              <div className="linha" style={{ gap: 'var(--e2)' }}>
                <input
                  className="entrada"
                  style={{ width: 64 }}
                  maxLength={2}
                  value={responsavel.ddd_telefone}
                  onChange={(e) =>
                    setResponsavel({ ...responsavel, ddd_telefone: e.target.value })
                  }
                  placeholder="21"
                />
                <input
                  className="entrada"
                  value={responsavel.telefone}
                  onChange={(e) =>
                    setResponsavel({ ...responsavel, telefone: e.target.value })
                  }
                />
              </div>
            </Campo>
            <Campo rotulo="DDD + Celular">
              <div className="linha" style={{ gap: 'var(--e2)' }}>
                <input
                  className="entrada"
                  style={{ width: 64 }}
                  maxLength={2}
                  value={responsavel.ddd_celular}
                  onChange={(e) =>
                    setResponsavel({ ...responsavel, ddd_celular: e.target.value })
                  }
                  placeholder="21"
                />
                <input
                  className="entrada"
                  value={responsavel.celular}
                  onChange={(e) =>
                    setResponsavel({ ...responsavel, celular: e.target.value })
                  }
                />
              </div>
            </Campo>
            <Campo
              rotulo="CEP"
              ajuda="Define quais creches aparecem primeiro na busca"
            >
              <input
                className="entrada entrada--mono"
                value={responsavel.cep}
                maxLength={9}
                onChange={(e) =>
                  setResponsavel({ ...responsavel, cep: e.target.value })
                }
                placeholder="00000-000"
              />
            </Campo>
            <Campo rotulo="Bairro">
              <input
                className="entrada"
                value={responsavel.bairro}
                onChange={(e) =>
                  setResponsavel({ ...responsavel, bairro: e.target.value })
                }
              />
            </Campo>
            <Campo rotulo="Logradouro">
              <input
                className="entrada"
                value={responsavel.logradouro}
                onChange={(e) =>
                  setResponsavel({ ...responsavel, logradouro: e.target.value })
                }
              />
            </Campo>
            <Campo rotulo="Número">
              <input
                className="entrada"
                value={responsavel.numero}
                onChange={(e) =>
                  setResponsavel({ ...responsavel, numero: e.target.value })
                }
              />
            </Campo>
          </div>

          {!temContato && (
            <div style={{ marginTop: 'var(--e4)' }}>
              <Aviso tom="alerta">
                Informe ao menos um contato — e-mail, telefone ou celular. Sem via
                de contato, a família não pode ser convocada quando a vaga sair.
              </Aviso>
            </div>
          )}
        </Vidro>
      )}

      {/* Passo 2 — Dependente */}
      {passo === 1 && (
        <Vidro className="painel entra">
          <h2 style={{ marginBottom: 'var(--e4)' }}>Dados do candidato</h2>
          <div className="grade-form">
            <Campo rotulo="Nome completo, sem abreviação" obrigatorio>
              <input
                className="entrada"
                value={dependente.nome}
                onChange={(e) =>
                  setDependente({ ...dependente, nome: e.target.value })
                }
              />
            </Campo>
            <Campo rotulo="Data de nascimento" obrigatorio>
              <input
                className="entrada"
                type="date"
                value={dependente.dt_nascimento}
                onChange={(e) =>
                  setDependente({ ...dependente, dt_nascimento: e.target.value })
                }
              />
            </Campo>
            <Campo rotulo="Sexo" obrigatorio>
              <select
                className="selecao"
                value={dependente.sexo}
                onChange={(e) =>
                  setDependente({ ...dependente, sexo: e.target.value })
                }
              >
                <option value="F">Feminino</option>
                <option value="M">Masculino</option>
              </select>
            </Campo>
            <Campo
              rotulo="CPF do candidato"
              ajuda="Sem CPF, DNV ou NIS o cadastro fica sujeito a colisão de identidade"
            >
              <input
                className="entrada entrada--mono"
                value={dependente.cpf}
                onChange={(e) =>
                  setDependente({ ...dependente, cpf: e.target.value })
                }
              />
            </Campo>
            <Campo rotulo="DNV (Declaração de Nascido Vivo)">
              <input
                className="entrada entrada--mono"
                value={dependente.dnv}
                onChange={(e) =>
                  setDependente({ ...dependente, dnv: e.target.value })
                }
              />
            </Campo>
            <Campo rotulo="NIS">
              <input
                className="entrada entrada--mono"
                value={dependente.nis}
                onChange={(e) =>
                  setDependente({ ...dependente, nis: e.target.value })
                }
              />
            </Campo>
            <Campo rotulo="Filiação 1" obrigatorio>
              <input
                className="entrada"
                value={dependente.filiacao1}
                onChange={(e) =>
                  setDependente({ ...dependente, filiacao1: e.target.value })
                }
              />
            </Campo>
            <Campo rotulo="Filiação 2">
              <input
                className="entrada"
                value={dependente.filiacao2}
                onChange={(e) =>
                  setDependente({ ...dependente, filiacao2: e.target.value })
                }
              />
            </Campo>
            <Campo rotulo="Origem do candidato">
              <select
                className="selecao"
                value={dependente.origem_candidato}
                onChange={(e) =>
                  setDependente({
                    ...dependente,
                    origem_candidato: e.target.value,
                  })
                }
              >
                <option value="">Selecione uma origem</option>
                {dados.origens_candidato.map((o) => (
                  <option key={o} value={o}>
                    {o}
                  </option>
                ))}
              </select>
            </Campo>
            <Campo rotulo="Turno pretendido" obrigatorio>
              <select
                className="selecao"
                value={turno}
                onChange={(e) => setTurno(e.target.value)}
              >
                <option value="Integral">Integral</option>
                <option value="Parcial">Parcial</option>
              </select>
            </Campo>
          </div>

          <div style={{ marginTop: 'var(--e4)' }}>
            <Campo rotulo="Possui deficiência, transtornos globais do desenvolvimento ou altas habilidades / superdotação?">
              <div className="linha">
                <label className="linha" style={{ gap: 'var(--e2)' }}>
                  <input
                    type="radio"
                    checked={dependente.possui_deficiencia}
                    onChange={() =>
                      setDependente({ ...dependente, possui_deficiencia: true })
                    }
                  />
                  Sim
                </label>
                <label className="linha" style={{ gap: 'var(--e2)' }}>
                  <input
                    type="radio"
                    checked={!dependente.possui_deficiencia}
                    onChange={() =>
                      setDependente({
                        ...dependente,
                        possui_deficiencia: false,
                        tipo_deficiencia: '',
                      })
                    }
                  />
                  Não
                </label>
              </div>
            </Campo>
          </div>

          {dependente.possui_deficiencia && (
            <div style={{ marginTop: 'var(--e4)' }}>
              <Campo rotulo="Escolha uma das opções" obrigatorio>
                <select
                  className="selecao"
                  value={dependente.tipo_deficiencia}
                  onChange={(e) =>
                    setDependente({
                      ...dependente,
                      tipo_deficiencia: e.target.value,
                    })
                  }
                >
                  <option value="">Selecione</option>
                  {dados.tipos_deficiencia.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </Campo>
            </div>
          )}

          {grupamento.data && (
            <div style={{ marginTop: 'var(--e4)' }}>
              {grupamento.data.elegivel ? (
                <Aviso tom="sucesso" titulo={`Grupamento: ${grupamento.data.grupamento}`}>
                  A criança terá {grupamento.data.idade_na_data_corte} ano(s)
                  completo(s) em{' '}
                  {new Date(grupamento.data.data_corte).toLocaleDateString('pt-BR')},
                  a data de corte do processo.
                </Aviso>
              ) : (
                <Aviso tom="erro" titulo="Fora da faixa de creche">
                  {grupamento.data.motivo}
                </Aviso>
              )}
            </div>
          )}
        </Vidro>
      )}

      {/* Passo 3 — Critérios */}
      {passo === 2 && (
        <Vidro className="painel entra">
          <div className="linha linha--entre" style={{ marginBottom: 'var(--e4)' }}>
            <div>
              <h2>Critérios de vulnerabilidade</h2>
              <p className="texto-pequeno texto-medio">
                Os pesos abaixo são os do processo {dados.processo.ano}. Eles mudam
                a cada ano — em 2024 a régua foi redesenhada e em 2025 o CadÚnico
                passou a valer 51 pontos sozinho.
              </p>
            </div>
            <div className="estatistica estatistica--destaque">
              <div className="estatistica__rotulo">Pontuação declarada</div>
              <div className="estatistica__valor">{pontuacaoPrevista}</div>
              <div className="estatistica__detalhe">
                de {dados.peso_total} possíveis
              </div>
            </div>
          </div>

          <div className="pilha pilha--apertada">
            {dados.perguntas.map((p) => (
              <label
                key={p.id}
                className="opcao-escolhida"
                style={{ cursor: 'pointer' }}
              >
                <input
                  type="checkbox"
                  checked={!!respostas[p.id]}
                  onChange={(e) =>
                    setRespostas({ ...respostas, [p.id]: e.target.checked })
                  }
                />
                <div className="opcao-escolhida__corpo">
                  <div style={{ fontSize: 'var(--texto-sm)' }}>{p.texto}</div>
                </div>
                {p.is_criterio_desempate ? (
                  <Pilula tom="neutra">desempate</Pilula>
                ) : (
                  <Pilula tom="acento">{p.pontuacao} pts</Pilula>
                )}
              </label>
            ))}
          </div>

          <div style={{ marginTop: 'var(--e4)' }}>
            <Aviso tom="info" titulo="Comprovação">
              Você poderá enviar os documentos pela plataforma depois de concluir a
              inscrição. O agente de IA confere o comprovante e confirma o critério
              — hoje isso exige ir presencialmente a uma das creches escolhidas.
            </Aviso>
          </div>
        </Vidro>
      )}

      {/* Passo 4 — As 5 unidades, por distância */}
      {passo === 3 && (
        <div className="duas-colunas">
          <Vidro className="painel entra">
            <h2 style={{ marginBottom: 'var(--e2)' }}>Unidades disponíveis</h2>
            <p
              className="texto-pequeno texto-medio"
              style={{ marginBottom: 'var(--e4)' }}
            >
              Apenas unidades com vaga em{' '}
              <strong>{grupamento.data?.grupamento}</strong> · <strong>{turno}</strong>
              {responsavel.cep || responsavel.bairro
                ? ', ordenadas da mais próxima à mais distante do seu endereço.'
                : '. Informe CEP ou bairro no passo 1 para ordenar por distância.'}
            </p>

            {disponiveis.isLoading && <Carregando />}
            {disponiveis.data?.length === 0 && (
              <Vazio titulo="Nenhuma unidade com vaga">
                Não há oferta cadastrada para este grupamento e turno no processo
                vigente.
              </Vazio>
            )}

            <div className="pilha pilha--apertada">
              {disponiveis.data?.map((u) => {
                const jaEscolhida = escolhidas.some(
                  (e) => e.unidade_id === u.unidade_id,
                )
                const selecionada =
                  unidadeSelecionada?.unidade_id === u.unidade_id
                return (
                  <div
                    key={u.unidade_id}
                    className="opcao-escolhida"
                    style={{
                      cursor: 'pointer',
                      boxShadow: selecionada ? 'var(--brilho-acento)' : undefined,
                    }}
                    onClick={() => setUnidadeSelecionada(u)}
                  >
                    <div className="opcao-escolhida__corpo">
                      <div className="opcao-escolhida__nome">{u.nome}</div>
                      <div className="opcao-escolhida__meta">
                        {u.bairro} · {u.cre ? `${u.cre}ª CRE` : 'sem CRE'} ·{' '}
                        {u.vagas_livres} vaga(s) livre(s)
                      </div>
                      <div className="opcao-escolhida__meta">
                        {formatarTempoFila(u)}
                      </div>
                    </div>
                    {u.distancia_km !== null && (
                      <span
                        className={`distancia ${u.alerta_distancia ? 'distancia--longe' : ''}`}
                      >
                        {u.distancia_km.toFixed(1)} km
                      </span>
                    )}
                    <button
                      className={`btn btn--pequeno ${
                        jaEscolhida ? 'btn--fantasma' : 'btn--acento'
                      }`}
                      onClick={(e) => {
                        e.stopPropagation()
                        setEscolhidas(
                          jaEscolhida
                            ? escolhidas.filter(
                                (e) => e.unidade_id !== u.unidade_id,
                              )
                            : [...escolhidas, u],
                        )
                      }}
                    >
                      {jaEscolhida ? 'Remover' : 'Reservar'}
                    </button>
                  </div>
                )
              })}
            </div>
          </Vidro>

          <Vidro className="painel entra">
            {unidadeSelecionada && (
              <div style={{ marginBottom: 'var(--e4)' }}>
                <Aviso
                  tom={
                    unidadeSelecionada.vagas_livres > 0 ||
                    unidadeSelecionada.tempo_estimado_semanas <= 0
                      ? 'sucesso'
                      : 'info'
                  }
                  titulo={unidadeSelecionada.nome}
                >
                  {formatarTempoFila(unidadeSelecionada)}
                </Aviso>
                {sugestoesProximas.length > 0 && (
                  <div style={{ marginTop: 'var(--e3)' }}>
                    <p className="texto-pequeno texto-medio">
                      Unidades próximas com fila menor:
                    </p>
                    <div className="pilha pilha--apertada">
                      {sugestoesProximas.map((u) => (
                        <div key={u.unidade_id} className="opcao-escolhida">
                          <div className="opcao-escolhida__corpo">
                            <div className="opcao-escolhida__nome">{u.nome}</div>
                            <div className="opcao-escolhida__meta">
                              {u.bairro}
                              {u.distancia_km !== null &&
                                ` · ${u.distancia_km.toFixed(1)} km`}
                              {' · '}
                              {formatarTempoFila(u)}
                            </div>
                          </div>
                          <button
                            className="btn btn--fantasma btn--pequeno"
                            disabled={
                              escolhidas.length >= 5 ||
                              escolhidas.some((e) => e.unidade_id === u.unidade_id)
                            }
                            onClick={() => {
                              setEscolhidas([...escolhidas, u])
                              setUnidadeSelecionada(u)
                            }}
                          >
                            Reservar
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}

            <h3 style={{ marginBottom: 'var(--e3)' }}>
              Suas opções ({escolhidas.length}/5)
            </h3>
            {escolhidas.length === 0 ? (
              <Vazio titulo="Nenhuma unidade escolhida">
                Escolha até cinco unidades, na ordem de preferência.
              </Vazio>
            ) : (
              <div className="pilha pilha--apertada">
                {escolhidas.map((u, i) => (
                  <div key={u.unidade_id} className="opcao-escolhida">
                    <span className="opcao-escolhida__ordem">{i + 1}</span>
                    <div className="opcao-escolhida__corpo">
                      <div className="opcao-escolhida__nome">{u.nome}</div>
                      <div className="opcao-escolhida__meta">
                        {u.bairro}
                        {u.distancia_km !== null &&
                          ` · ${u.distancia_km.toFixed(1)} km`}
                      </div>
                    </div>
                    <button
                      className="btn btn--fantasma btn--pequeno"
                      onClick={() =>
                        setEscolhidas(
                          escolhidas.filter((e) => e.unidade_id !== u.unidade_id),
                        )
                      }
                    >
                      ×
                    </button>
                  </div>
                ))}
              </div>
            )}

            {escolhidas.some((u) => u.alerta_distancia) && (
              <div style={{ marginTop: 'var(--e4)' }}>
                <Aviso tom="alerta" titulo="Opção distante">
                  Uma ou mais unidades escolhidas ficam a mais de 5 km da sua casa.
                  Opções distantes costumam virar cancelamento quando a vaga sai.
                </Aviso>
              </div>
            )}
          </Vidro>
        </div>
      )}

      {/* Passo 5 — Ticket */}
      {passo === 4 && ticket && (
        <Vidro className="painel entra">
          <div className="centro" style={{ marginBottom: 'var(--e5)' }}>
            <div className="sobrancelha" style={{ justifyContent: 'center' }}>
              Ticket de reserva de vaga
            </div>
            <h2 className="mono" style={{ fontSize: 'var(--texto-xl)' }}>
              {ticket.protocolo}
            </h2>
          </div>

          <div className="grade-form">
            <div>
              <h3 style={{ marginBottom: 'var(--e2)' }}>Candidato</h3>
              <p className="texto-pequeno">
                <strong>{ticket.candidato.nome}</strong>
                <br />
                Nascimento:{' '}
                {new Date(ticket.candidato.dt_nascimento).toLocaleDateString(
                  'pt-BR',
                )}
                <br />
                {ticket.escolaridade.grupamento} · {ticket.escolaridade.turno}
                <br />
                Pontuação: <strong>{ticket.pontuacao}</strong>
              </p>
            </div>
            <div>
              <h3 style={{ marginBottom: 'var(--e2)' }}>Responsável</h3>
              <p className="texto-pequeno">
                <strong>{ticket.responsavel.nome}</strong>
                <br />
                {ticket.responsavel.email}
                <br />
                {ticket.responsavel.celular || ticket.responsavel.telefone}
                <br />
                {ticket.responsavel.bairro}
              </p>
            </div>
          </div>

          <h3 style={{ margin: 'var(--e5) 0 var(--e2)' }}>Unidades escolhidas</h3>
          <div className="pilha pilha--apertada">
            {ticket.opcoes.map((o: any) => (
              <div key={o.ordem} className="opcao-escolhida">
                <span className="opcao-escolhida__ordem">{o.ordem}</span>
                <div className="opcao-escolhida__corpo">
                  <div className="opcao-escolhida__nome">{o.unidade}</div>
                  <div className="opcao-escolhida__meta">{o.bairro}</div>
                </div>
                {o.distancia_km !== null && (
                  <span className="distancia">{o.distancia_km.toFixed(1)} km</span>
                )}
              </div>
            ))}
          </div>

          <h3 style={{ margin: 'var(--e5) 0 var(--e2)' }}>Documentos a apresentar</h3>
          <ul className="texto-pequeno texto-medio">
            {ticket.documentos.map((d: string) => (
              <li key={d}>{d}</li>
            ))}
          </ul>

          <div style={{ marginTop: 'var(--e5)' }}>
            <Aviso tom="alerta">{ticket.aviso}</Aviso>
          </div>

          <div className="linha linha--fim" style={{ marginTop: 'var(--e5)' }}>
            <button
              className="btn btn--fantasma"
              onClick={() => {
                setPasso(0)
                setResponsavel({ ...vazio })
                setDependente({ ...dependenteVazio })
                setRespostas({})
                setEscolhidas([])
                setTicket(null)
              }}
            >
              Nova inscrição
            </button>
          </div>
        </Vidro>
      )}

      {criar.error && (
        <div style={{ marginTop: 'var(--e4)' }}>
          <ErroBloco erro={criar.error} />
        </div>
      )}

      {passo < 4 && (
        <div className="linha linha--entre" style={{ marginTop: 'var(--e5)' }}>
          <button
            className="btn btn--fantasma"
            disabled={passo === 0}
            onClick={() => setPasso(passo - 1)}
          >
            Voltar
          </button>
          {passo < 3 ? (
            <button
              className="btn btn--primario"
              onClick={() => setPasso(passo + 1)}
            >
              Continuar
            </button>
          ) : (
            <button
              className="btn btn--primario"
              disabled={criar.isPending}
              onClick={() => criar.mutate()}
            >
              {criar.isPending ? 'Enviando…' : 'Finalizar inscrição'}
            </button>
          )}
        </div>
      )}
    </div>
  )
}

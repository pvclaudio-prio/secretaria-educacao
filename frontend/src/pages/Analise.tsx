/**
 * Análise e Planejamento — Eixo 1 e Gap 5.
 *
 * O mapa usa as 233 microáreas da SME como camada base, servidas pelo próprio
 * backend em GeoJSON. Não depende de tiles externos, que podem estar bloqueados
 * na rede corporativa: o Rio aparece igual com ou sem internet.
 *
 * A camada de fluxo é a que sustenta o storytelling — cada linha liga o bairro
 * do responsável à unidade que ele escolheu, e a espessura é o volume. Ela
 * mostra por que certas unidades saturam enquanto vizinhas ficam ociosas.
 */

import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import {
  CircleMarker,
  GeoJSON,
  MapContainer,
  Polyline,
  Popup,
} from 'react-leaflet'
import {
  api,
  type Fluxo,
  type Insight,
  type ResultadoAlocacaoMapa,
  type UnidadeMapa,
} from '../lib/api'
import {
  Abas,
  Aviso,
  CabecalhoPagina,
  Carregando,
  ErroBloco,
  Estatistica,
  Pilula,
  Vazio,
  Vidro,
} from '../components/ui'

const CENTRO_RIO: [number, number] = [-22.92, -43.45]

const PALETA = {
  petroleo: '#0e4557',
  interativo: '#16697f',
  acento: '#2fa8c4',
  agua: '#9bd9e6',
  verde: '#2e8b6e',
  ambar: '#c98a16',
  vermelho: '#c24a3e',
}

interface Resumo {
  opcoes: number
  criancas: number
  unidades: number
  cancelado_pelo_sistema: number
  pct_cancelado_pelo_sistema: number
  pct_integral: number
  aviso: string
}

interface Series {
  inscricoes: { ano: number; opcoes: number; criancas: number }[]
  desfechos: {
    ano: number
    total: number
    situacoes: Record<string, number>
    percentuais: Record<string, number>
  }[]
  nascidos_vivos: { ano: number; nascidos: number }[]
}

interface Descompasso {
  ano: number
  raio_km: number
  criancas_em_espera: number
  criancas_com_alternativa_proxima: number
  pct_fila_de_preferencia: number
  leitura: string
  pares: {
    saturada: {
      nome: string
      bairro: string | null
      cre: number | null
      em_espera: number
      pressao: number | null
    }
    alternativas: {
      nome: string
      bairro: string | null
      atendidas: number
      distancia_km: number
    }[]
  }[]
}

interface Backtest {
  ano_alvo: number
  anos_base: number[]
  celulas_avaliadas: number
  mape_geral: number | null
  wmape_geral: number | null
  vies_geral: number | null
  demanda_prevista_total: number
  demanda_observada_total: number
  por_cre: {
    cre: number | null
    celulas: number
    mape: number | null
    wmape: number | null
    vies: number | null
    demanda_prevista: number
    demanda_observada: number
    confianca: string
  }[]
}

interface DistanciaEscolhas {
  ano: number
  amostra: number
  mediana_km: number
  p25_km: number
  p75_km: number
  p90_km: number
  ate_2km_pct: number
  acima_5km_pct: number
}

/** Cor da unidade no mapa pela pressão entre procura e vagas ocupadas. */
function corPressao(pressao: number | null): string {
  if (pressao === null) return PALETA.agua
  if (pressao >= 8) return PALETA.vermelho
  if (pressao >= 4) return PALETA.ambar
  return PALETA.verde
}

/** Cor da unidade na simulação de alocação pela % de capacidade estimada usada. */
function corOcupacao(pct: number): string {
  if (pct >= 90) return PALETA.vermelho
  if (pct >= 50) return PALETA.ambar
  return PALETA.verde
}

const TOM_INSIGHT: Record<string, 'sucesso' | 'alerta' | 'erro'> = {
  positivo: 'sucesso',
  atencao: 'alerta',
  critico: 'erro',
}

export function Analise() {
  const [aba, setAba] = useState('mapa')
  const [camada, setCamada] = useState<'unidades' | 'fluxo' | 'alocacao'>('unidades')
  const [insight, setInsight] = useState<Insight | null>(null)
  const [raioKmInput, setRaioKmInput] = useState(3)
  const [raioKm, setRaioKm] = useState(3)

  useEffect(() => {
    const id = setTimeout(() => setRaioKm(raioKmInput), 350)
    return () => clearTimeout(id)
  }, [raioKmInput])

  const resumo = useQuery({
    queryKey: ['analise-resumo'],
    queryFn: () => api.get<Resumo>('/analise/resumo'),
  })
  const series = useQuery({
    queryKey: ['analise-series'],
    queryFn: () => api.get<Series>('/analise/series'),
  })
  const microareas = useQuery({
    queryKey: ['microareas'],
    queryFn: () => api.get<any>('/analise/mapa/microareas'),
    staleTime: Infinity,
  })
  const unidades = useQuery({
    queryKey: ['mapa-unidades'],
    queryFn: () => api.get<UnidadeMapa[]>('/analise/mapa/unidades?ano=2025'),
  })
  const fluxo = useQuery({
    queryKey: ['mapa-fluxo'],
    queryFn: () => api.get<Fluxo[]>('/analise/mapa/fluxo?ano=2025&limite=220'),
    enabled: camada === 'fluxo',
  })
  const distancia = useQuery({
    queryKey: ['distancia-escolhas'],
    queryFn: () => api.get<DistanciaEscolhas>('/analise/distancia-escolhas?ano=2025'),
  })
  const alocacao = useQuery({
    queryKey: ['mapa-alocacao', raioKm],
    queryFn: () =>
      api.get<ResultadoAlocacaoMapa>(
        `/analise/mapa/alocacao?ano=2025&raio_km=${raioKm}`,
      ),
    enabled: camada === 'alocacao',
  })
  const descompasso = useQuery({
    queryKey: ['descompasso'],
    queryFn: () => api.get<Descompasso>('/analise/descompasso?ano=2025'),
    enabled: aba === 'descompasso',
  })
  const backtest = useQuery({
    queryKey: ['backtest'],
    queryFn: () => api.get<Backtest>('/analise/backtest?ano_alvo=2025'),
    enabled: aba === 'planejamento',
  })

  const gerarInsight = useMutation({
    mutationFn: () => api.post<Insight>('/analise/insights?ano=2025'),
    onSuccess: setInsight,
  })

  const dadosDesfecho = useMemo(() => {
    if (!series.data) return []
    return series.data.desfechos.map((d) => ({
      ano: d.ano,
      'Cancelado pelo sistema': d.percentuais['Cancelado pelo sistema'] ?? 0,
      Confirmado: d.percentuais['Confirmado'] ?? 0,
      'Lista de espera': d.percentuais['Lista de espera'] ?? 0,
      'Cancelado na confirmacao': d.percentuais['Cancelado na confirmacao'] ?? 0,
    }))
  }, [series.data])

  const maxVolume = useMemo(
    () => Math.max(1, ...(fluxo.data ?? []).map((f) => f.volume)),
    [fluxo.data],
  )

  return (
    <div className="pagina">
      <CabecalhoPagina
        sobrancelha="Eixo 1 · Planejamento · Gap 5"
        titulo="Análise e Planejamento"
        descricao="Como a demanda se distribui pelo território, para onde ela vai crescer e onde a fila é de preferência e não de falta de vaga."
        acoes={
          <button
            className="btn btn--acento"
            onClick={() => gerarInsight.mutate()}
            disabled={gerarInsight.isPending}
          >
            {gerarInsight.isPending ? 'Analisando…' : 'Gerar leitura com IA'}
          </button>
        }
      />

      {resumo.data && (
        <Vidro className="painel entra">
          <div className="grade-stats">
            <Estatistica rotulo="Opções escolhidas" valor={resumo.data.opcoes} detalhe="2021–2025" />
            <Estatistica rotulo="Crianças distintas" valor={resumo.data.criancas} />
            <Estatistica rotulo="Unidades" valor={resumo.data.unidades} />
            <Estatistica
              rotulo="Cancelado pelo sistema"
              valor={resumo.data.pct_cancelado_pelo_sistema}
              sufixo="%"
              destaque
              detalhe={`${resumo.data.cancelado_pelo_sistema.toLocaleString('pt-BR')} opções`}
            />
            <Estatistica
              rotulo="Turno integral"
              valor={resumo.data.pct_integral}
              sufixo="%"
              detalhe="das opções escolhidas"
            />
          </div>
        </Vidro>
      )}

      {insight && (
        <div className="insight entra" style={{ marginTop: 'var(--e5)' }}>
          {insight.disponivel ? (
            <>
              <div className="linha linha--entre" style={{ marginBottom: 'var(--e3)' }}>
                <h3>{insight.titulo}</h3>
                <div className="linha">
                  {insight.cache && <Pilula tom="neutra">do cache</Pilula>}
                  <Pilula tom="acento">{insight.modelo}</Pilula>
                </div>
              </div>
              <div className="insight__secao">
                <div className="insight__titulo-secao">O que está acontecendo</div>
                <ul>
                  {insight.o_que_esta_acontecendo?.map((t, i) => <li key={i}>{t}</li>)}
                </ul>
              </div>
              <div className="insight__secao">
                <div className="insight__titulo-secao">Por quê</div>
                <ul>{insight.por_que?.map((t, i) => <li key={i}>{t}</li>)}</ul>
              </div>
              <div className="insight__secao">
                <div className="insight__titulo-secao">O que fazer</div>
                {insight.o_que_fazer?.map((a, i) => (
                  <div key={i} className="acao-ia">
                    <div className="acao-ia__acao">{a.acao}</div>
                    <div className="acao-ia__meta">
                      {a.responsavel} · {a.impacto_esperado}
                    </div>
                  </div>
                ))}
              </div>
              {insight.ressalvas && insight.ressalvas.length > 0 && (
                <div className="insight__secao">
                  <div className="insight__titulo-secao">Ressalvas</div>
                  <ul>{insight.ressalvas.map((t, i) => <li key={i}>{t}</li>)}</ul>
                </div>
              )}
            </>
          ) : (
            <Aviso tom="alerta" titulo="Leitura por IA indisponível">
              {insight.motivo} Os gráficos e o mapa continuam funcionando
              normalmente.
            </Aviso>
          )}
        </div>
      )}

      <div style={{ margin: 'var(--e5) 0 var(--e4)' }}>
        <Abas
          ativa={aba}
          aoTrocar={setAba}
          abas={[
            { chave: 'mapa', rotulo: 'Mapa do Rio' },
            { chave: 'series', rotulo: 'Séries históricas' },
            { chave: 'descompasso', rotulo: 'Descompasso' },
            { chave: 'planejamento', rotulo: 'Projeção de demanda' },
          ]}
        />
      </div>

      {aba === 'mapa' && (
        <Vidro className="painel entra">
          <div className="linha linha--entre" style={{ marginBottom: 'var(--e4)' }}>
            <div className="linha">
              <button
                className={`btn btn--pequeno ${camada === 'unidades' ? 'btn--primario' : 'btn--fantasma'}`}
                onClick={() => setCamada('unidades')}
              >
                Unidades e pressão
              </button>
              <button
                className={`btn btn--pequeno ${camada === 'fluxo' ? 'btn--primario' : 'btn--fantasma'}`}
                onClick={() => setCamada('fluxo')}
              >
                Fluxo casa → creche
              </button>
              <button
                className={`btn btn--pequeno ${camada === 'alocacao' ? 'btn--primario' : 'btn--fantasma'}`}
                onClick={() => setCamada('alocacao')}
              >
                Simular alocação
              </button>
            </div>
            {camada === 'alocacao' ? (
              <div className="linha" style={{ gap: 'var(--e2)' }}>
                <label htmlFor="raio-alocacao" className="texto-pequeno texto-fraco">
                  Raio de alocação: <strong>{raioKmInput} km</strong>
                </label>
                <input
                  id="raio-alocacao"
                  type="range"
                  min={1}
                  max={10}
                  step={0.5}
                  value={raioKmInput}
                  onChange={(e) => setRaioKmInput(Number(e.target.value))}
                />
              </div>
            ) : (
              distancia.data && (
                <Pilula tom="acento">
                  mediana das escolhas: {distancia.data.mediana_km} km
                </Pilula>
              )
            )}
          </div>

          <div className="mapa-envolucro">
            <MapContainer center={CENTRO_RIO} zoom={11} scrollWheelZoom>
              {microareas.data && (
                <GeoJSON
                  data={microareas.data}
                  style={{
                    color: PALETA.petroleo,
                    weight: 0.6,
                    opacity: 0.5,
                    fillColor: PALETA.agua,
                    fillOpacity: 0.16,
                  }}
                />
              )}

              {camada === 'unidades' &&
                unidades.data?.map((u) => (
                  <CircleMarker
                    key={u.id}
                    center={[u.lat, u.lon]}
                    radius={Math.max(3, Math.min(16, Math.sqrt(u.procura) / 2.2))}
                    pathOptions={{
                      color: corPressao(u.pressao),
                      fillColor: corPressao(u.pressao),
                      fillOpacity: 0.55,
                      weight: 1,
                    }}
                  >
                    <Popup>
                      <strong>{u.nome}</strong>
                      <br />
                      {u.bairro} · {u.cre ? `${u.cre}ª CRE` : ''}
                      <br />
                      Procura: {u.procura.toLocaleString('pt-BR')}
                      <br />
                      Atendidas: {u.atendidas.toLocaleString('pt-BR')}
                      <br />
                      Em espera: {u.em_espera.toLocaleString('pt-BR')}
                      <br />
                      {u.pressao !== null && <>Pressão: {u.pressao}×</>}
                    </Popup>
                  </CircleMarker>
                ))}

              {camada === 'alocacao' &&
                alocacao.data?.demandas.map((d) => (
                  <CircleMarker
                    key={`d-${d.bairro}`}
                    center={[d.lat, d.lon]}
                    radius={Math.max(3, Math.min(16, Math.sqrt(d.demanda) / 2.2))}
                    pathOptions={{
                      color: d.deficit > 0 ? PALETA.vermelho : PALETA.acento,
                      fillColor: d.deficit > 0 ? PALETA.vermelho : PALETA.acento,
                      fillOpacity: 0.45,
                      weight: 1,
                    }}
                  >
                    <Popup>
                      <strong>{d.nome_bairro}</strong>
                      <br />
                      Demanda: {d.demanda.toLocaleString('pt-BR')}
                      <br />
                      Sem opção dentro do raio: {d.deficit.toLocaleString('pt-BR')}
                    </Popup>
                  </CircleMarker>
                ))}

              {camada === 'alocacao' &&
                alocacao.data?.ofertas.map((o) => (
                  <CircleMarker
                    key={`o-${o.codigo}`}
                    center={[o.lat, o.lon]}
                    radius={Math.max(3, Math.min(16, Math.sqrt(o.capacidade) / 2.2))}
                    pathOptions={{
                      color: corOcupacao(o.ocupacao_pct),
                      fillColor: corOcupacao(o.ocupacao_pct),
                      fillOpacity: 0.65,
                      weight: 1,
                    }}
                  >
                    <Popup>
                      <strong>{o.nome}</strong>
                      <br />
                      Capacidade estimada: {o.capacidade.toLocaleString('pt-BR')}
                      <br />
                      Usada na simulação: {o.usada.toLocaleString('pt-BR')}
                      <br />
                      Ocupação: {o.ocupacao_pct}%
                    </Popup>
                  </CircleMarker>
                ))}

              {camada === 'fluxo' &&
                fluxo.data?.map((f, i) => (
                  <Polyline
                    key={i}
                    positions={[
                      [f.origem.lat, f.origem.lon],
                      [f.destino.lat, f.destino.lon],
                    ]}
                    pathOptions={{
                      color: PALETA.interativo,
                      weight: Math.max(0.5, (f.volume / maxVolume) * 5),
                      opacity: 0.42,
                    }}
                  >
                    <Popup>
                      <strong>{f.bairro}</strong> → {f.unidade}
                      <br />
                      {f.volume.toLocaleString('pt-BR')} crianças ·{' '}
                      {f.distancia_km} km
                    </Popup>
                  </Polyline>
                ))}
            </MapContainer>

            <div className="mapa-legenda">
              {camada === 'alocacao' ? (
                <>
                  <strong>Simulação: bairro → unidade mais próxima com vaga</strong>
                  <div className="mapa-legenda__item">
                    <span
                      className="mapa-legenda__cor"
                      style={{ background: PALETA.vermelho }}
                    />
                    bairro sem opção no raio
                  </div>
                  <div className="mapa-legenda__item">
                    <span
                      className="mapa-legenda__cor"
                      style={{ background: PALETA.acento }}
                    />
                    bairro com opção no raio
                  </div>
                  <div style={{ marginTop: 6, color: 'var(--tinta-fraca)' }}>
                    Unidades: verde (ociosa) a vermelho (saturada na simulação). O
                    tamanho do círculo é a demanda ou a capacidade estimada.
                  </div>
                </>
              ) : camada === 'unidades' ? (
                <>
                  <strong>Pressão (procura ÷ vagas ocupadas)</strong>
                  <div className="mapa-legenda__item">
                    <span
                      className="mapa-legenda__cor"
                      style={{ background: PALETA.verde }}
                    />
                    até 4×
                  </div>
                  <div className="mapa-legenda__item">
                    <span
                      className="mapa-legenda__cor"
                      style={{ background: PALETA.ambar }}
                    />
                    4× a 8×
                  </div>
                  <div className="mapa-legenda__item">
                    <span
                      className="mapa-legenda__cor"
                      style={{ background: PALETA.vermelho }}
                    />
                    acima de 8×
                  </div>
                  <div style={{ marginTop: 6, color: 'var(--tinta-fraca)' }}>
                    O tamanho do círculo é a procura.
                  </div>
                </>
              ) : (
                <>
                  <strong>Fluxo casa → creche</strong>
                  <div style={{ marginTop: 4, color: 'var(--tinta-fraca)' }}>
                    Cada linha liga o bairro do responsável à unidade escolhida. A
                    espessura é o volume de crianças.
                  </div>
                </>
              )}
            </div>
          </div>

          {camada !== 'alocacao' && distancia.data && (
            <div style={{ marginTop: 'var(--e4)' }}>
              <Aviso tom="info" titulo="A escolha já é territorial">
                Em {distancia.data.ano}, metade das escolhas ficou a até{' '}
                <strong>{distancia.data.mediana_km} km</strong> de casa e{' '}
                <strong>{distancia.data.ate_2km_pct}%</strong> a até 2 km. Só{' '}
                {distancia.data.acima_5km_pct}% passaram de 5 km. Ordenar as
                opções por distância acompanha o que a família já faz — e é o que
                falta hoje no momento da escolha.
              </Aviso>
            </div>
          )}

          {camada === 'alocacao' && (
            <div style={{ marginTop: 'var(--e4)' }}>
              {alocacao.isLoading && <Carregando linhas={3} />}
              {alocacao.error && <ErroBloco erro={alocacao.error} />}
              {alocacao.data && (
                <div className="pilha">
                  <div className="grade-stats">
                    <Estatistica
                      rotulo="Demanda atendida no raio"
                      valor={alocacao.data.resumo.pct_atendida}
                      sufixo="%"
                      destaque
                    />
                    <Estatistica
                      rotulo="Distância média ponderada"
                      valor={alocacao.data.resumo.distancia_media_km}
                      sufixo=" km"
                    />
                    <Estatistica
                      rotulo="Capacidade estimada ociosa"
                      valor={
                        alocacao.data.resumo.capacidade_total -
                        alocacao.data.resumo.capacidade_usada
                      }
                    />
                    <Estatistica
                      rotulo="Bairros sem opção no raio"
                      valor={alocacao.data.bairros_com_deficit.length}
                    />
                  </div>

                  {alocacao.data.insights.map((insight, i) => (
                    <Aviso
                      key={i}
                      tom={TOM_INSIGHT[insight.severidade] ?? 'info'}
                      titulo={insight.titulo}
                    >
                      {insight.descricao}
                    </Aviso>
                  ))}

                  {alocacao.data.bairros_com_deficit.length > 0 && (
                    <div className="tabela-envolucro">
                      <table className="tabela">
                        <thead>
                          <tr>
                            <th>Bairro sem opção dentro do raio</th>
                            <th className="direita">Déficit</th>
                          </tr>
                        </thead>
                        <tbody>
                          {alocacao.data.bairros_com_deficit.map((b) => (
                            <tr key={b.bairro}>
                              <td>{b.nome_bairro}</td>
                              <td className="direita num">{b.deficit}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  <Aviso tom="info" titulo="Como funciona esta simulação">
                    Cada bairro é alocado na unidade mais próxima que ainda tem
                    capacidade estimada dentro do raio escolhido — do par mais
                    perto para o mais longe, até esgotar demanda ou capacidade.
                    A capacidade é uma proxy (crianças efetivamente atendidas na
                    base histórica, não o parâmetro oficial de vagas) e a
                    distância é em linha reta entre o centroide do bairro e a
                    unidade. Aumentar o raio mostra o quanto do problema é
                    desalocação geográfica, e não falta agregada de vaga.
                  </Aviso>
                </div>
              )}
            </div>
          )}
        </Vidro>
      )}

      {aba === 'series' && series.data && (
        <div className="pilha">
          <Vidro className="painel entra">
            <h3 style={{ marginBottom: 'var(--e4)' }}>
              Composição dos desfechos por ano
            </h3>
            <p
              className="texto-pequeno texto-medio"
              style={{ marginBottom: 'var(--e4)' }}
            >
              A maior fatia de todos os anos é a de opções que o próprio sistema
              cancelou.
            </p>
            <div style={{ height: 320 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={dadosDesfecho} stackOffset="expand">
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(14,69,87,0.1)" vertical={false} />
                  <XAxis dataKey="ano" tick={{ fontSize: 12, fill: '#3f5c68' }} axisLine={false} tickLine={false} />
                  <YAxis
                    tickFormatter={(v) => `${Math.round(v * 100)}%`}
                    tick={{ fontSize: 11, fill: '#6d8794' }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    formatter={(v: number) => `${v.toFixed(1)}%`}
                    contentStyle={{ borderRadius: 10, fontSize: 13 }}
                  />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Bar dataKey="Cancelado pelo sistema" stackId="a" fill={PALETA.vermelho} />
                  <Bar dataKey="Cancelado na confirmacao" stackId="a" fill={PALETA.ambar} />
                  <Bar dataKey="Lista de espera" stackId="a" fill={PALETA.acento} />
                  <Bar dataKey="Confirmado" stackId="a" fill={PALETA.verde} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Vidro>

          <div className="duas-colunas">
            <Vidro className="painel entra">
              <h3 style={{ marginBottom: 'var(--e4)' }}>Demanda por ano</h3>
              <div style={{ height: 260 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={series.data.inscricoes}>
                    <defs>
                      <linearGradient id="grad-criancas" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stopColor={PALETA.acento} stopOpacity={0.5} />
                        <stop offset="100%" stopColor={PALETA.acento} stopOpacity={0.03} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(14,69,87,0.1)" vertical={false} />
                    <XAxis dataKey="ano" tick={{ fontSize: 12, fill: '#3f5c68' }} axisLine={false} tickLine={false} />
                    <YAxis tick={{ fontSize: 11, fill: '#6d8794' }} axisLine={false} tickLine={false} />
                    <Tooltip formatter={(v: number) => v.toLocaleString('pt-BR')} contentStyle={{ borderRadius: 10, fontSize: 13 }} />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    <Area
                      type="monotone"
                      dataKey="criancas"
                      name="Crianças distintas"
                      stroke={PALETA.interativo}
                      strokeWidth={2}
                      fill="url(#grad-criancas)"
                    />
                    <Line type="monotone" dataKey="opcoes" name="Opções escolhidas" stroke={PALETA.petroleo} strokeWidth={1.5} dot={false} />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </Vidro>

            <Vidro className="painel entra">
              <h3 style={{ marginBottom: 'var(--e2)' }}>Nascidos vivos no município</h3>
              <p className="texto-pequeno texto-medio" style={{ marginBottom: 'var(--e4)' }}>
                A demanda potencial que a SME pede para antecipar: quem nasce hoje
                procura Berçário em um ano e Maternal II em três.
              </p>
              <div style={{ height: 220 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={series.data.nascidos_vivos}>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(14,69,87,0.1)" vertical={false} />
                    <XAxis dataKey="ano" tick={{ fontSize: 12, fill: '#3f5c68' }} axisLine={false} tickLine={false} />
                    <YAxis tick={{ fontSize: 11, fill: '#6d8794' }} axisLine={false} tickLine={false} />
                    <Tooltip formatter={(v: number) => v.toLocaleString('pt-BR')} contentStyle={{ borderRadius: 10, fontSize: 13 }} />
                    <Line type="monotone" dataKey="nascidos" name="Nascidos vivos" stroke={PALETA.acento} strokeWidth={2.5} dot={{ r: 3 }} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </Vidro>
          </div>
        </div>
      )}

      {aba === 'descompasso' && (
        <div className="pilha">
          {descompasso.isLoading && <Carregando linhas={5} />}
          {descompasso.error && <ErroBloco erro={descompasso.error} />}
          {descompasso.data && (
            <>
              <Vidro className="painel entra">
                <h3 style={{ marginBottom: 'var(--e3)' }}>
                  A fila é de preferência ou de falta de vaga?
                </h3>
                <div className="grade-stats" style={{ marginBottom: 'var(--e4)' }}>
                  <Estatistica
                    rotulo="Crianças em espera"
                    valor={descompasso.data.criancas_em_espera}
                  />
                  <Estatistica
                    rotulo="Com vaga a menos de 3 km"
                    valor={descompasso.data.criancas_com_alternativa_proxima}
                    destaque
                  />
                  <Estatistica
                    rotulo="Fila de preferência"
                    valor={descompasso.data.pct_fila_de_preferencia}
                    sufixo="%"
                  />
                </div>
                <Aviso tom="info">{descompasso.data.leitura}</Aviso>
              </Vidro>

              <Vidro className="painel entra">
                <h3 style={{ marginBottom: 'var(--e4)' }}>
                  Unidade saturada e a alternativa mais próxima
                </h3>
                <div className="tabela-envolucro">
                  <table className="tabela">
                    <thead>
                      <tr>
                        <th>Unidade saturada</th>
                        <th className="direita">Em espera</th>
                        <th className="direita">Pressão</th>
                        <th>Alternativa com vaga</th>
                        <th className="direita">Distância</th>
                      </tr>
                    </thead>
                    <tbody>
                      {descompasso.data.pares.map((par, i) => (
                        <tr key={i}>
                          <td>
                            {par.saturada.nome}
                            <div className="texto-pequeno texto-fraco">
                              {par.saturada.bairro}
                            </div>
                          </td>
                          <td className="direita num">{par.saturada.em_espera}</td>
                          <td className="direita num">{par.saturada.pressao}×</td>
                          <td>
                            {par.alternativas[0]?.nome ?? '—'}
                            <div className="texto-pequeno texto-fraco">
                              {par.alternativas[0]?.bairro}
                            </div>
                          </td>
                          <td className="direita">
                            {par.alternativas[0] && (
                              <span className="distancia">
                                {par.alternativas[0].distancia_km} km
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Vidro>
            </>
          )}
        </div>
      )}

      {aba === 'planejamento' && (
        <div className="pilha">
          {backtest.isLoading && <Carregando linhas={5} />}
          {backtest.error && <ErroBloco erro={backtest.error} />}
          {backtest.data && (
            <>
              <Vidro className="painel entra">
                <h3 style={{ marginBottom: 'var(--e2)' }}>
                  Quanto a projeção erra — medido, não presumido
                </h3>
                <p
                  className="texto-pequeno texto-medio"
                  style={{ marginBottom: 'var(--e4)' }}
                >
                  A demanda de {backtest.data.ano_alvo} foi projetada usando apenas{' '}
                  {backtest.data.anos_base.join(', ')} e comparada com o que de
                  fato aconteceu. O wMAPE pondera o erro pelo volume: errar 3
                  crianças num bairro de 400 não é o mesmo que errar 3 num bairro
                  de 4.
                </p>
                <div className="grade-stats">
                  <Estatistica
                    rotulo="Erro ponderado (wMAPE)"
                    valor={backtest.data.wmape_geral ?? 0}
                    sufixo="%"
                    destaque
                  />
                  <Estatistica
                    rotulo="Viés"
                    valor={backtest.data.vies_geral ?? 0}
                    sufixo="%"
                    detalhe={
                      (backtest.data.vies_geral ?? 0) < 0
                        ? 'subestima a demanda'
                        : 'superestima a demanda'
                    }
                  />
                  <Estatistica
                    rotulo="Demanda prevista"
                    valor={backtest.data.demanda_prevista_total}
                  />
                  <Estatistica
                    rotulo="Demanda observada"
                    valor={backtest.data.demanda_observada_total}
                  />
                </div>
              </Vidro>

              <Vidro className="painel entra">
                <h3 style={{ marginBottom: 'var(--e4)' }}>Erro por CRE</h3>
                <div className="tabela-envolucro">
                  <table className="tabela">
                    <thead>
                      <tr>
                        <th>CRE</th>
                        <th className="direita">Prevista</th>
                        <th className="direita">Observada</th>
                        <th className="direita">wMAPE</th>
                        <th className="direita">Viés</th>
                        <th>Confiança</th>
                      </tr>
                    </thead>
                    <tbody>
                      {backtest.data.por_cre.map((c) => (
                        <tr key={String(c.cre)}>
                          <td>{c.cre ? `${c.cre}ª CRE` : 'Sem CRE mapeada'}</td>
                          <td className="direita num">
                            {c.demanda_prevista.toLocaleString('pt-BR')}
                          </td>
                          <td className="direita num">
                            {c.demanda_observada.toLocaleString('pt-BR')}
                          </td>
                          <td className="direita num">{c.wmape}%</td>
                          <td className="direita num">{c.vies}%</td>
                          <td>
                            <Pilula
                              tom={c.confianca === 'BAIXA' ? 'ambar' : 'verde'}
                            >
                              {c.confianca}
                            </Pilula>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div style={{ marginTop: 'var(--e4)' }}>
                  <Aviso tom="alerta" titulo="Onde a projeção ainda não substitui o olhar humano">
                    Territórios marcados como confiança baixa servem para ordenar
                    prioridade, não para dimensionar vaga. Esconder esse limite
                    tornaria a projeção indefensável na primeira contestação.
                  </Aviso>
                </div>
              </Vidro>
            </>
          )}
        </div>
      )}

      {resumo.data && (
        <p
          className="texto-pequeno texto-fraco"
          style={{ marginTop: 'var(--e6)', maxWidth: '80ch' }}
        >
          {resumo.data.aviso}
        </p>
      )}
    </div>
  )
}

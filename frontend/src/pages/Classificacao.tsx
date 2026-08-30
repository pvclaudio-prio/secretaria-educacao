/**
 * Classificação e Simulação — a resposta ao Eixo 2.
 *
 * O briefing pergunta se "a lógica de classificação de hoje precisa ser
 * reavaliada". Responder isso com opinião não serve, então a tela roda as duas
 * lógicas sobre os mesmos dados e mostra a diferença lado a lado.
 *
 * A política atual é implementada com o defeito que ela tem — o mesmo CPF
 * classificado em até 5 unidades ao mesmo tempo. Sem isso a comparação seria
 * autoelogio.
 */

import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { api, type Comparativo, type MetricasPolitica } from '../lib/api'
import {
  Aviso,
  CabecalhoPagina,
  Carregando,
  ErroBloco,
  Estatistica,
  Pilula,
  Vazio,
  Vidro,
} from '../components/ui'

const ANOS = [2021, 2022, 2023, 2024, 2025]

const CORES = {
  atual: '#c24a3e',
  proposta: '#2e8b6e',
  neutro: '#16697f',
}

interface Politica {
  codigo: string
  nome: string
  descricao: string
  efeito: string
}

function LinhaComparativa({
  rotulo,
  valor,
  tom,
  sufixo = '',
}: {
  rotulo: string
  valor: number | string | null
  tom?: 'bom' | 'ruim'
  sufixo?: string
}) {
  return (
    <div className="comparativo__linha">
      <span className="texto-medio">{rotulo}</span>
      <span
        className={`comparativo__valor ${tom ? `comparativo__valor--${tom}` : ''}`}
      >
        {valor === null
          ? '—'
          : typeof valor === 'number'
            ? valor.toLocaleString('pt-BR', { maximumFractionDigits: 2 })
            : valor}
        {sufixo}
      </span>
    </div>
  )
}

function Lado({
  metricas,
  variante,
  titulo,
  subtitulo,
}: {
  metricas: MetricasPolitica
  variante: 'atual' | 'proposta'
  titulo: string
  subtitulo: string
}) {
  const fantasmaRuim = variante === 'atual' && metricas.vagas_fantasma > 0
  return (
    <div className={`comparativo__lado comparativo__lado--${variante}`}>
      <div className="comparativo__titulo">{titulo}</div>
      <p className="texto-pequeno texto-fraco" style={{ marginBottom: 'var(--e3)' }}>
        {subtitulo}
      </p>
      <LinhaComparativa
        rotulo="Ofertas de vaga emitidas"
        valor={metricas.ofertas_emitidas}
      />
      <LinhaComparativa
        rotulo="Crianças que ficaram com vaga"
        valor={metricas.vagas_preenchidas}
        tom={variante === 'proposta' ? 'bom' : undefined}
      />
      <LinhaComparativa
        rotulo="Vagas fantasma"
        valor={metricas.vagas_fantasma}
        tom={fantasmaRuim ? 'ruim' : 'bom'}
      />
      <LinhaComparativa
        rotulo="Crianças com mais de uma vaga"
        valor={metricas.criancas_multi_vaga}
        tom={metricas.criancas_multi_vaga > 0 ? 'ruim' : 'bom'}
      />
      <LinhaComparativa
        rotulo="Cancelamentos previstos"
        valor={metricas.cancelamentos_previstos}
        tom={metricas.cancelamentos_previstos > 0 ? 'ruim' : 'bom'}
      />
      <LinhaComparativa
        rotulo="Taxa de preenchimento"
        valor={metricas.taxa_preenchimento}
        sufixo="%"
        tom={variante === 'proposta' ? 'bom' : 'ruim'}
      />
      <LinhaComparativa
        rotulo="Preferência média atendida"
        valor={
          metricas.ordem_media_atendida
            ? Number(metricas.ordem_media_atendida.toFixed(2))
            : null
        }
      />
      <LinhaComparativa rotulo="Crianças sem vaga" valor={metricas.sem_vaga} />
    </div>
  )
}

export function Classificacao() {
  const [ano, setAno] = useState(2025)
  const [resultado, setResultado] = useState<Comparativo | null>(null)
  const queryClient = useQueryClient()

  const politicas = useQuery({
    queryKey: ['politicas'],
    queryFn: () => api.get<Politica[]>('/classificacao/politicas'),
  })

  // Carrega a última comparação já salva para este ano, para a tela mostrar
  // algo assim que abre — sem depender de o usuário rodar de novo.
  const ultima = useQuery({
    queryKey: ['classificacao-ultima', ano],
    queryFn: () =>
      api.get<Comparativo>(`/classificacao/simulacoes/ultima?ano_historico=${ano}`),
    retry: false,
  })

  useEffect(() => {
    setResultado(null)
  }, [ano])

  const simular = useMutation({
    mutationFn: (anoAlvo: number) =>
      api.post<Comparativo>(`/classificacao/simular/historico/${anoAlvo}`),
    onSuccess: (dados, anoAlvo) => {
      setResultado(dados)
      queryClient.setQueryData(['classificacao-ultima', anoAlvo], dados)
    },
  })

  const exibido = resultado ?? ultima.data ?? null
  const atual = exibido?.resultados.ATUAL
  const diferida = exibido?.resultados.DIFERIDA

  const dadosGrafico =
    atual && diferida
      ? [
          {
            metrica: 'Crianças atendidas',
            Atual: atual.vagas_preenchidas,
            Diferida: diferida.vagas_preenchidas,
          },
          {
            metrica: 'Vagas fantasma',
            Atual: atual.vagas_fantasma,
            Diferida: diferida.vagas_fantasma,
          },
          {
            metrica: 'Sem vaga',
            Atual: atual.sem_vaga,
            Diferida: diferida.sem_vaga,
          },
        ]
      : []

  return (
    <div className="pagina">
      <CabecalhoPagina
        sobrancelha="Eixo 2 · Classificação"
        titulo="A lógica de hoje precisa ser reavaliada?"
        descricao="Roda as duas políticas de alocação sobre exatamente os mesmos dados de um processo real e mede a diferença. A lógica atual é reproduzida com o comportamento que ela tem hoje — o mesmo CPF classificado em até cinco unidades ao mesmo tempo."
      />

      <Vidro className="painel entra">
        <div className="linha linha--entre">
          <div className="linha">
            <label className="campo" style={{ minWidth: 180 }}>
              <span className="campo__rotulo">Processo a simular</span>
              <select
                className="selecao"
                value={ano}
                onChange={(e) => setAno(Number(e.target.value))}
              >
                {ANOS.map((a) => (
                  <option key={a} value={a}>
                    Inscrição Creche {a}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <button
            className="btn btn--primario"
            onClick={() => simular.mutate(ano)}
            disabled={simular.isPending}
          >
            {simular.isPending ? 'Simulando…' : 'Rodar comparação'}
          </button>
        </div>

        {simular.isPending && (
          <div style={{ marginTop: 'var(--e5)' }}>
            <Carregando linhas={3} />
            <p className="texto-pequeno texto-fraco" style={{ marginTop: 'var(--e3)' }}>
              Reconstruindo a fila de {ano} e executando as duas políticas. Um ano
              completo leva cerca de 40 segundos.
            </p>
          </div>
        )}
        {simular.error && (
          <div style={{ marginTop: 'var(--e4)' }}>
            <ErroBloco erro={simular.error} />
          </div>
        )}
      </Vidro>

      {!exibido && !simular.isPending && ultima.isLoading && (
        <Vidro className="painel entra">
          <Carregando linhas={3} />
        </Vidro>
      )}

      {!exibido && !simular.isPending && !ultima.isLoading && (
        <Vidro className="painel entra">
          <Vazio titulo="Nenhuma simulação executada ainda">
            Escolha um processo e rode a comparação para ver, em números, o que
            muda entre a lógica atual e a aceitação diferida.
          </Vazio>
        </Vidro>
      )}

      {exibido && atual && diferida && (
        <>
          <Vidro className="painel entra" style={{ marginTop: 'var(--e5)' }}>
            <div className="linha linha--entre" style={{ marginBottom: 'var(--e4)' }}>
              <h2>Resultado da comparação</h2>
              <div className="linha">
                {!resultado && (
                  <Pilula tom="neutra">resultado salvo</Pilula>
                )}
                <Pilula tom="neutra">{exibido.cenario}</Pilula>
                <Pilula tom="neutra">seed {exibido.seed}</Pilula>
                <Pilula tom="neutra">{exibido.duracao_s}s</Pilula>
              </div>
            </div>

            <div className="comparativo">
              <Lado
                metricas={atual}
                variante="atual"
                titulo="Lógica atual"
                subtitulo="Cada unidade classifica sua fila isoladamente. O mesmo CPF pode ocupar até 5 vagas ao mesmo tempo."
              />
              <div className="comparativo__seta" aria-hidden="true">
                →
              </div>
              <Lado
                metricas={diferida}
                variante="proposta"
                titulo="Aceitação diferida por CPF"
                subtitulo="Cada criança propõe às suas opções em ordem; o pool retém os melhores e devolve o excedente à fila."
              />
            </div>

            <div className="aviso aviso--sucesso" style={{ marginTop: 'var(--e5)' }}>
              <span className="aviso__icone" aria-hidden="true">
                ✓
              </span>
              <div>
                <strong>O que muda</strong>
                <div>{exibido.leitura}</div>
              </div>
            </div>
          </Vidro>

          <div className="duas-colunas" style={{ marginTop: 'var(--e5)' }}>
            <Vidro className="painel entra">
              <h3 style={{ marginBottom: 'var(--e4)' }}>Comparação visual</h3>
              <div style={{ height: 300 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={dadosGrafico} barGap={6}>
                    <CartesianGrid
                      strokeDasharray="3 3"
                      stroke="rgba(14,69,87,0.1)"
                      vertical={false}
                    />
                    <XAxis
                      dataKey="metrica"
                      tick={{ fontSize: 12, fill: '#3f5c68' }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <YAxis
                      tick={{ fontSize: 11, fill: '#6d8794' }}
                      axisLine={false}
                      tickLine={false}
                      tickFormatter={(v) => v.toLocaleString('pt-BR')}
                    />
                    <Tooltip
                      formatter={(v: number) => v.toLocaleString('pt-BR')}
                      contentStyle={{
                        borderRadius: 10,
                        border: '1px solid rgba(14,69,87,0.14)',
                        fontSize: 13,
                      }}
                    />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    <Bar dataKey="Atual" fill={CORES.atual} radius={[4, 4, 0, 0]} />
                    <Bar
                      dataKey="Diferida"
                      fill={CORES.proposta}
                      radius={[4, 4, 0, 0]}
                    />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Vidro>

            <div className="pilha">
              <Vidro className="painel entra">
                <h3 style={{ marginBottom: 'var(--e4)' }}>Ganho medido</h3>
                <div className="pilha">
                  <Estatistica
                    rotulo="Vagas fantasma eliminadas"
                    valor={exibido.ganho.vagas_fantasma_eliminadas}
                    destaque
                  />
                  <Estatistica
                    rotulo="Crianças a mais atendidas"
                    valor={exibido.ganho.criancas_a_mais_atendidas}
                  />
                  <Estatistica
                    rotulo="Cancelamentos evitados"
                    valor={exibido.ganho.cancelamentos_evitados}
                  />
                  <Estatistica
                    rotulo="Ganho de preenchimento"
                    valor={`+${exibido.ganho.ganho_preenchimento_pp}`}
                    sufixo=" p.p."
                    animar={false}
                  />
                </div>
              </Vidro>

              {exibido.desfecho_real && (
                <Vidro className="painel entra">
                  <h3 style={{ marginBottom: 'var(--e3)' }}>
                    O que aconteceu de verdade em {exibido.desfecho_real.ano}
                  </h3>
                  <p
                    className="texto-pequeno texto-medio"
                    style={{ marginBottom: 'var(--e3)' }}
                  >
                    A âncora da simulação: o volume de cancelamento que a lógica
                    atual produz no modelo tem contraparte medida na base real.
                  </p>
                  <Estatistica
                    rotulo="Cancelado pelo sistema"
                    valor={exibido.desfecho_real.cancelado_pelo_sistema}
                    detalhe={`${exibido.desfecho_real.pct_cancelado_pelo_sistema}% das ${exibido.desfecho_real.opcoes.toLocaleString('pt-BR')} opções`}
                  />
                </Vidro>
              )}
            </div>
          </div>
        </>
      )}

      {politicas.data && (
        <Vidro className="painel entra" style={{ marginTop: 'var(--e5)' }}>
          <h3 style={{ marginBottom: 'var(--e4)' }}>As duas lógicas</h3>
          <div className="grade-form">
            {politicas.data.map((p) => (
              <div key={p.codigo}>
                <div className="linha" style={{ marginBottom: 'var(--e2)' }}>
                  <Pilula tom={p.codigo === 'ATUAL' ? 'vermelho' : 'verde'}>
                    {p.codigo}
                  </Pilula>
                  <strong>{p.nome}</strong>
                </div>
                <p className="texto-pequeno texto-medio">{p.descricao}</p>
                <p
                  className="texto-pequeno"
                  style={{ marginTop: 'var(--e2)', color: 'var(--tinta-fraca)' }}
                >
                  <strong>Efeito:</strong> {p.efeito}
                </p>
              </div>
            ))}
          </div>
        </Vidro>
      )}

      <div style={{ marginTop: 'var(--e5)' }}>
        <Aviso tom="info" titulo="Como ler estes números">
          A capacidade de cada unidade é reconstruída pelo que foi efetivamente
          ocupado naquele ano, porque a base extraída traz a demanda e o desfecho,
          não o parâmetro de vagas. O mecanismo medido — ofertas duplicadas para o
          mesmo CPF — é real e independe dessa reconstrução.
        </Aviso>
      </div>
    </div>
  )
}

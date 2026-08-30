/**
 * Hub — a porta de entrada.
 *
 * Abre com a evidência do problema, não com a saudação da plataforma: 39,0%
 * das opções de creche de 2021 a 2025 terminaram como "Cancelado pelo
 * sistema". Esse número é a razão de existir de tudo que vem depois, e a
 * secretaria precisa vê-lo antes de qualquer menu.
 *
 * Os seis cards são rotulados pelo eixo ou gap que endereçam. A numeração real
 * do problema já existe no briefing da SME; inventar 01/02/03 por cima dela
 * seria decoração.
 */

import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, type Aplicacao, type ResumoHub } from '../lib/api'
import {
  Carregando,
  Contador,
  ErroBloco,
  Estatistica,
  Pilula,
  Vidro,
} from '../components/ui'

/** KPI que cada card mostra no rodapé, ligado ao problema que ele resolve. */
function kpiDoCard(chave: string, resumo: ResumoHub) {
  switch (chave) {
    case 'unidades':
      return { valor: resumo.unidades, rotulo: 'unidades ativas' }
    case 'inscricao':
      return { valor: resumo.inscricoes_vigentes, rotulo: 'inscrições no processo' }
    case 'classificacao':
      return { valor: resumo.vagas_livres, rotulo: 'vagas disponíveis' }
    case 'painel':
      return { valor: resumo.aguardando_confirmacao, rotulo: 'vagas aguardando' }
    case 'analise':
      return { valor: resumo.historico_criancas, rotulo: 'crianças no histórico' }
    case 'cadastral':
      return { valor: resumo.responsaveis_em_risco, rotulo: 'contatos a revisar' }
    default:
      return { valor: 0, rotulo: '' }
  }
}

/** Alerta que aparece no card quando há algo exigindo ação agora. */
function alertaDoCard(chave: string, resumo: ResumoHub) {
  if (chave === 'painel' && resumo.sla_estourado > 0)
    return { texto: `${resumo.sla_estourado} com prazo vencido`, tom: 'vermelho' as const }
  if (chave === 'painel' && resumo.inconsistencias > 0)
    return { texto: `${resumo.inconsistencias} inconsistências`, tom: 'ambar' as const }
  if (chave === 'cadastral' && resumo.identidades_suspeitas > 0)
    return {
      texto: `${resumo.identidades_suspeitas.toLocaleString('pt-BR')} colisões`,
      tom: 'ambar' as const,
    }
  return null
}

export function Hub() {
  const resumo = useQuery({
    queryKey: ['hub-resumo'],
    queryFn: () => api.get<ResumoHub>('/hub/resumo'),
  })
  const apps = useQuery({
    queryKey: ['hub-apps'],
    queryFn: () => api.get<Aplicacao[]>('/hub/aplicacoes'),
  })

  if (resumo.isLoading || apps.isLoading)
    return (
      <div className="pagina">
        <Carregando linhas={6} />
      </div>
    )
  if (resumo.error) return <div className="pagina"><ErroBloco erro={resumo.error} /></div>
  if (!resumo.data || !apps.data) return null

  const dados = resumo.data
  const pctCancelado =
    dados.historico_opcoes > 0
      ? (326316 / dados.historico_opcoes) * 100
      : 0

  return (
    <div className="pagina">
      {/* Herói: a tese da plataforma em um número. */}
      <Vidro className="hub-heroi entra">
        <div>
          <div className="sobrancelha">Secretaria Municipal de Educação · Rio de Janeiro</div>
          <h1 className="hub-heroi__titulo">
            A vaga existia.
            <br />
            <span className="hub-heroi__enfase">A criança não chegou nela.</span>
          </h1>
          <p className="hub-heroi__texto">
            Entre 2021 e 2025, quatro em cada dez opções de creche terminaram
            canceladas pelo próprio sistema — não por falta de vaga, mas porque a
            mesma criança ocupava até cinco lugares ao mesmo tempo enquanto outra
            esperava na fila. Esta plataforma torna esse processo visível e o
            corrige onde ele quebra.
          </p>
          <div className="linha" style={{ marginTop: 'var(--e5)' }}>
            <Pilula tom="acento">Eixo 1 · Planejamento</Pilula>
            <Pilula tom="acento">Eixo 2 · Classificação</Pilula>
            <Pilula tom="acento">Eixo 3 · Convocação</Pilula>
          </div>
        </div>

        <div className="evidencia">
          <div className="evidencia__rotulo">Cancelado pelo sistema · 2021–2025</div>
          <div className="evidencia__numero">
            <Contador valor={Math.round(pctCancelado * 10) / 10} duracao={1400} />%
          </div>
          <p className="evidencia__descricao">
            326.316 das {dados.historico_opcoes.toLocaleString('pt-BR')} opções
            escolhidas expiraram sem que ninguém as ocupasse. É o maior desfecho
            de todos os cinco processos analisados.
          </p>
          <div className="evidencia__linha">
            <span>Crianças distintas</span>
            <strong>{dados.historico_criancas.toLocaleString('pt-BR')}</strong>
          </div>
          <div className="evidencia__linha">
            <span>Unidades na rede</span>
            <strong>872</strong>
          </div>
          <div className="evidencia__linha">
            <span>Processo vigente</span>
            <strong>{dados.processo_vigente ?? '—'}</strong>
          </div>
        </div>
      </Vidro>

      {/* Estado atual da operação. */}
      <Vidro className="painel entra">
        <div className="grade-stats">
          <Estatistica
            rotulo="Unidades ativas"
            valor={dados.unidades}
            detalhe={`${dados.unidades_com_geo.toLocaleString('pt-BR')} geolocalizadas`}
          />
          <Estatistica
            rotulo="Vagas ofertadas"
            valor={dados.vagas_ofertadas}
            detalhe={`${dados.vagas_livres.toLocaleString('pt-BR')} livres`}
          />
          <Estatistica
            rotulo="Inscrições"
            valor={dados.inscricoes_vigentes}
            detalhe="no processo vigente"
          />
          <Estatistica
            rotulo="Aguardando confirmação"
            valor={dados.aguardando_confirmacao}
            detalhe={
              dados.sla_estourado > 0
                ? `${dados.sla_estourado} com prazo vencido`
                : 'nenhum prazo vencido'
            }
            destaque={dados.sla_estourado > 0}
          />
          <Estatistica
            rotulo="Inconsistências"
            valor={dados.inconsistencias}
            detalhe="detectadas na fila"
          />
          <Estatistica
            rotulo="Agente de IA"
            valor={dados.ia_habilitada ? 'Ativo' : 'Inativo'}
            animar={false}
            detalhe={dados.ia_habilitada ? 'claude-sonnet-5' : 'sem chave configurada'}
          />
        </div>
      </Vidro>

      <h2 style={{ margin: 'var(--e6) 0 var(--e4)' }}>Aplicações</h2>

      <div className="grade-hub">
        {apps.data.map((app) => {
          const kpi = kpiDoCard(app.chave, dados)
          const alerta = alertaDoCard(app.chave, dados)
          return (
            <Link key={app.chave} to={app.rota} className="card-app entra">
              <div className="linha linha--entre">
                <span className="card-app__eixo">
                  {app.eixo ?? 'Cadastro base'}
                </span>
                {alerta && <Pilula tom={alerta.tom}>{alerta.texto}</Pilula>}
              </div>
              <div className="card-app__titulo">{app.titulo}</div>
              <p className="card-app__descricao">{app.descricao}</p>
              <div className="card-app__rodape">
                <span className="card-app__kpi">
                  <span className="card-app__kpi-valor">
                    {kpi.valor.toLocaleString('pt-BR')}
                  </span>
                  <span className="card-app__kpi-rotulo">{kpi.rotulo}</span>
                </span>
                <span className="card-app__seta" aria-hidden="true">
                  →
                </span>
              </div>
            </Link>
          )
        })}
      </div>

      <p
        className="texto-pequeno texto-fraco"
        style={{ marginTop: 'var(--e6)', maxWidth: '80ch' }}
      >
        Os dados de 2021 a 2025 são anonimizados por técnicas de aleatorização,
        generalização e supressão. Os indicadores ilustram as dinâmicas do
        processo de Inscrição Creche e não representam valores absolutos reais.
      </p>
    </div>
  )
}

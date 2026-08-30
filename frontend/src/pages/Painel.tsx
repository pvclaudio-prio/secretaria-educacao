/**
 * Painel da CRE — a aplicação que hoje não existe.
 *
 * O briefing descreve o problema central: "a equipe da CRE/polo acompanha
 * milhares de inscrições por processo sem um painel que sinalize, por unidade e
 * por criança, há quanto tempo uma vaga está 'Selecionada' aguardando
 * confirmação, ou que aponte inconsistências entre as opções de um mesmo
 * cadastro — hoje isso só aparece com checagem manual, linha a linha."
 *
 * Três abas: a fila com o relógio correndo (Gap 1), o detector de
 * inconsistências (Gap 2) e o motor de convocação (Eixo 3).
 */

import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, type Achado, type ItemFila, type Preview } from '../lib/api'
import { RelogioVaga } from '../components/RelogioVaga'
import {
  Abas,
  Aviso,
  CabecalhoPagina,
  Carregando,
  ErroBloco,
  Estatistica,
  Modal,
  Pilula,
  PilulaSituacao,
  Vazio,
  Vidro,
} from '../components/ui'
import { PreviewMensagens } from '../components/PreviewMensagens'

interface ResumoFila {
  aguardando: number
  verde: number
  ambar: number
  vermelho: number
  horas_media: number
  mais_antiga_horas: number
}

interface Tentativa {
  id: number
  dia: number
  sequencia: number
  canal: string
  janela: string
  agendada_para: string
  executada_em: string | null
  desfecho: string
  observacao: string | null
  notificacao_id: number | null
}

interface DetalheConvocacao {
  id: number
  status: string
  protocolo: string | null
  crianca: string | null
  unidade: string | null
  classificacao: number | null
  dt_convocacao: string
  dt_contato: string | null
  prazo_contato: string | null
  prazo_validacao: string | null
  motivo_encerramento: string | null
  tentativas: Tentativa[]
}

const JANELA_ROTULO: Record<string, string> = {
  MANHA: 'manhã',
  TARDE: 'tarde',
  NOITE: 'noite',
}

const DESFECHO_TOM: Record<string, 'verde' | 'ambar' | 'vermelho' | 'neutra'> = {
  ATENDEU: 'verde',
  NAO_ATENDEU: 'ambar',
  CONTATO_INVALIDO: 'vermelho',
  AGENDADA: 'neutra',
}

function dataHora(iso: string | null) {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('pt-BR', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function Painel() {
  const [aba, setAba] = useState('fila')
  const [semaforo, setSemaforo] = useState<string>('')
  const [convocacaoAberta, setConvocacaoAberta] = useState<number | null>(null)
  const [preview, setPreview] = useState<Preview | null>(null)
  const qc = useQueryClient()

  const resumo = useQuery({
    queryKey: ['painel-resumo'],
    queryFn: () => api.get<ResumoFila>('/painel/resumo'),
    refetchInterval: 60_000,
  })

  const fila = useQuery({
    queryKey: ['painel-fila', semaforo],
    queryFn: () =>
      api.get<ItemFila[]>(
        `/painel/fila?limite=300${semaforo ? `&semaforo=${semaforo}` : ''}`,
      ),
    refetchInterval: 60_000,
  })

  const inconsistencias = useQuery({
    queryKey: ['painel-inconsistencias'],
    queryFn: () =>
      api.get<{ total: number; por_regra: Record<string, number>; achados: Achado[] }>(
        '/painel/inconsistencias?base=viva',
      ),
  })

  const historico = useQuery({
    queryKey: ['painel-inconsistencias-historicas'],
    queryFn: () =>
      api.get<{
        medido: {
          inscricoes: number
          selecionado_e_espera: number
          dupla_selecao: number
          pct_selecionado_e_espera: number
        }
        confere: boolean
      }>('/painel/inconsistencias?base=historica'),
    enabled: aba === 'inconsistencias',
  })

  const detalhe = useQuery({
    queryKey: ['convocacao', convocacaoAberta],
    queryFn: () =>
      api.get<DetalheConvocacao>(`/painel/convocacoes/${convocacaoAberta}`),
    enabled: convocacaoAberta !== null,
  })

  const registrar = useMutation({
    mutationFn: (dados: { tentativa: number; desfecho: string }) =>
      api.post(
        `/painel/convocacoes/${convocacaoAberta}/tentativas/${dados.tentativa}`,
        { desfecho: dados.desfecho },
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['convocacao', convocacaoAberta] })
      qc.invalidateQueries({ queryKey: ['painel-fila'] })
      qc.invalidateQueries({ queryKey: ['painel-resumo'] })
    },
  })

  const gerarPreview = useMutation({
    mutationFn: (dados: { convocacao: number; tentativa?: number }) =>
      api.post<Preview>(
        `/painel/convocacoes/${dados.convocacao}/preview${
          dados.tentativa ? `?tentativa_id=${dados.tentativa}` : ''
        }`,
      ),
    onSuccess: setPreview,
  })

  const processarVencidas = useMutation({
    mutationFn: () => api.post<Record<string, number>>('/painel/processar-vencidas'),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['painel-fila'] })
      qc.invalidateQueries({ queryKey: ['painel-resumo'] })
      qc.invalidateQueries({ queryKey: ['painel-inconsistencias'] })
    },
  })

  return (
    <div className="pagina">
      <CabecalhoPagina
        sobrancelha="Problema central · Eixo 3 · Gaps 1 e 2"
        titulo="Painel da CRE"
        descricao="A fila com o relógio de cada vaga correndo, as inconsistências entre opções de um mesmo cadastro e o motor que automatiza as tentativas de contato."
        acoes={
          <button
            className="btn btn--fantasma"
            onClick={() => processarVencidas.mutate()}
            disabled={processarVencidas.isPending}
          >
            {processarVencidas.isPending
              ? 'Processando…'
              : 'Processar prazos vencidos'}
          </button>
        }
      />

      {processarVencidas.data && (
        <div style={{ marginBottom: 'var(--e4)' }}>
          <Aviso tom="sucesso" titulo="Prazos processados">
            {processarVencidas.data.vencidas} convocação(ões) encerrada(s) —{' '}
            {processarVencidas.data.expiradas_sem_contato} por família não
            localizada e {processarVencidas.data.expiradas_sem_comparecimento} por
            não comparecimento. {processarVencidas.data.promovidos} criança(s)
            promovida(s) da lista de espera.
          </Aviso>
        </div>
      )}

      {resumo.data && (
        <Vidro className="painel entra">
          <div className="grade-stats">
            <Estatistica
              rotulo="Vagas aguardando resposta"
              valor={resumo.data.aguardando}
              destaque
            />
            <Estatistica
              rotulo="Dentro do prazo"
              valor={resumo.data.verde}
              detalhe="semáforo verde"
            />
            <Estatistica
              rotulo="Vencendo"
              valor={resumo.data.ambar}
              detalhe="último dia útil"
            />
            <Estatistica
              rotulo="Prazo vencido"
              valor={resumo.data.vermelho}
              detalhe="ação imediata"
            />
            <Estatistica
              rotulo="Espera média"
              valor={`${resumo.data.horas_media}h`}
              animar={false}
              detalhe={`mais antiga: ${Math.round(resumo.data.mais_antiga_horas)}h`}
            />
          </div>
        </Vidro>
      )}

      <div style={{ margin: 'var(--e5) 0 var(--e4)' }}>
        <Abas
          ativa={aba}
          aoTrocar={setAba}
          abas={[
            { chave: 'fila', rotulo: 'Fila com prazo', contagem: fila.data?.length },
            {
              chave: 'inconsistencias',
              rotulo: 'Inconsistências',
              contagem: inconsistencias.data?.total,
            },
          ]}
        />
      </div>

      {aba === 'fila' && (
        <Vidro className="painel entra">
          <div className="linha" style={{ marginBottom: 'var(--e4)' }}>
            <span className="campo__rotulo">Filtrar por prazo:</span>
            {[
              { valor: '', rotulo: 'Todos' },
              { valor: 'VERMELHO', rotulo: 'Vencido' },
              { valor: 'AMBAR', rotulo: 'Vencendo' },
              { valor: 'VERDE', rotulo: 'No prazo' },
            ].map((opcao) => (
              <button
                key={opcao.valor}
                className={`btn btn--pequeno ${
                  semaforo === opcao.valor ? 'btn--primario' : 'btn--fantasma'
                }`}
                onClick={() => setSemaforo(opcao.valor)}
              >
                {opcao.rotulo}
              </button>
            ))}
          </div>

          {fila.isLoading && <Carregando />}
          {fila.error && <ErroBloco erro={fila.error} />}
          {fila.data?.length === 0 && (
            <Vazio titulo="Nenhuma vaga aguardando resposta">
              Quando a classificação convocar famílias, cada vaga aparece aqui com
              o tempo de espera correndo.
            </Vazio>
          )}

          {fila.data && fila.data.length > 0 && (
            <div className="tabela-envolucro">
              <table className="tabela">
                <thead>
                  <tr>
                    <th>Aguardando</th>
                    <th>Criança</th>
                    <th>Protocolo</th>
                    <th>Unidade</th>
                    <th>Grupamento</th>
                    <th className="direita">Pontuação</th>
                    <th>Situação</th>
                    <th className="direita">Contatos</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {fila.data.map((item) => (
                    <tr key={item.opcao_id}>
                      <td>
                        <RelogioVaga
                          desde={item.aguardando_desde}
                          prazo={item.prazo}
                          diasRestantes={item.dias_uteis_restantes}
                          semaforo={item.semaforo}
                        />
                      </td>
                      <td>{item.crianca}</td>
                      <td className="mono texto-pequeno">{item.protocolo}</td>
                      <td>
                        {item.unidade}
                        {item.cre && (
                          <div className="texto-pequeno texto-fraco">
                            {item.cre}ª CRE
                          </div>
                        )}
                      </td>
                      <td className="texto-pequeno">
                        {item.grupamento}
                        <div className="texto-fraco">{item.turno}</div>
                      </td>
                      <td className="direita num">{item.pontuacao}</td>
                      <td>
                        <PilulaSituacao situacao={item.situacao} />
                      </td>
                      <td className="direita num texto-pequeno">
                        {item.tentativas_feitas}/{item.tentativas_previstas}
                      </td>
                      <td>
                        {item.convocacao_id && (
                          <button
                            className="btn btn--fantasma btn--pequeno"
                            onClick={() => setConvocacaoAberta(item.convocacao_id)}
                          >
                            Abrir
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Vidro>
      )}

      {aba === 'inconsistencias' && (
        <div className="pilha">
          {historico.data && (
            <Vidro className="painel entra">
              <h3 style={{ marginBottom: 'var(--e2)' }}>
                Calibração contra a base histórica
              </h3>
              <p
                className="texto-pequeno texto-medio"
                style={{ marginBottom: 'var(--e4)' }}
              >
                As mesmas regras rodadas sobre os cinco processos de 2021 a 2025.
                Se os números não baterem com o que a SME apontou, a regra está
                errada — não os dados.
              </p>
              <div className="grade-stats">
                <Estatistica
                  rotulo="Inscrições analisadas"
                  valor={historico.data.medido.inscricoes}
                />
                <Estatistica
                  rotulo="Selecionado + Lista de espera"
                  valor={historico.data.medido.selecionado_e_espera}
                  detalhe={`${historico.data.medido.pct_selecionado_e_espera}% — o briefing aponta ~0,2%`}
                  destaque
                />
                <Estatistica
                  rotulo="Mais de uma opção selecionada"
                  valor={historico.data.medido.dupla_selecao}
                  detalhe="vagas bloqueadas pelo mesmo cadastro"
                />
              </div>
              {historico.data.confere && (
                <div style={{ marginTop: 'var(--e4)' }}>
                  <Aviso tom="sucesso" titulo="O detector confere">
                    O percentual medido reproduz o que a SME identificou no
                    processo atual.
                  </Aviso>
                </div>
              )}
            </Vidro>
          )}

          <Vidro className="painel entra">
            <h3 style={{ marginBottom: 'var(--e4)' }}>Achados no processo vigente</h3>
            {inconsistencias.isLoading && <Carregando />}
            {inconsistencias.data?.total === 0 && (
              <Vazio titulo="Nenhuma inconsistência na fila viva">
                As cinco regras foram aplicadas e não encontraram cadastro com
                estado contraditório.
              </Vazio>
            )}
            {inconsistencias.data && inconsistencias.data.total > 0 && (
              <div className="pilha">
                {inconsistencias.data.achados.map((achado, i) => (
                  <div key={i} className="opcao-escolhida">
                    <Pilula
                      tom={achado.severidade === 'CRITICA' ? 'vermelho' : 'ambar'}
                    >
                      {achado.severidade}
                    </Pilula>
                    <div className="opcao-escolhida__corpo">
                      <div className="opcao-escolhida__nome">{achado.titulo}</div>
                      <div className="texto-pequeno texto-medio">
                        {achado.descricao}
                      </div>
                      <div
                        className="texto-pequeno"
                        style={{ color: 'var(--petroleo-500)', marginTop: 2 }}
                      >
                        Ação sugerida: {achado.acao_sugerida}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Vidro>
        </div>
      )}

      {/* Detalhe da convocação: o protocolo de contato do Eixo 3. */}
      <Modal
        aberto={convocacaoAberta !== null}
        titulo="Convocação e tentativas de contato"
        aoFechar={() => setConvocacaoAberta(null)}
        largura={820}
      >
        {detalhe.isLoading && <Carregando />}
        {detalhe.data && (
          <div className="pilha">
            <div className="grade-stats">
              <Estatistica
                rotulo="Criança"
                valor={detalhe.data.crianca ?? '—'}
                animar={false}
              />
              <Estatistica
                rotulo="Unidade"
                valor={detalhe.data.unidade ?? '—'}
                animar={false}
              />
              <Estatistica
                rotulo="Status"
                valor={detalhe.data.status.replaceAll('_', ' ')}
                animar={false}
              />
            </div>

            <Aviso tom="info" titulo="Protocolo automatizado">
              Ao menos uma tentativa por dia, em três dias consecutivos, em
              janelas diferentes. Estabelecido o contato, começa o prazo de três
              dias úteis para comparecer. Nenhuma mensagem é enviada de verdade —
              o botão gera a pré-visualização.
            </Aviso>

            <div className="tabela-envolucro">
              <table className="tabela">
                <thead>
                  <tr>
                    <th>Dia</th>
                    <th>Janela</th>
                    <th>Canal</th>
                    <th>Agendada</th>
                    <th>Desfecho</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {detalhe.data.tentativas.map((t) => (
                    <tr key={t.id}>
                      <td className="num">{t.dia}º</td>
                      <td>{JANELA_ROTULO[t.janela] ?? t.janela}</td>
                      <td className="texto-pequeno">{t.canal}</td>
                      <td className="texto-pequeno mono">
                        {dataHora(t.agendada_para)}
                      </td>
                      <td>
                        <Pilula tom={DESFECHO_TOM[t.desfecho] ?? 'neutra'}>
                          {t.desfecho.replaceAll('_', ' ')}
                        </Pilula>
                      </td>
                      <td>
                        <div className="linha">
                          <button
                            className="btn btn--fantasma btn--pequeno"
                            onClick={() =>
                              gerarPreview.mutate({
                                convocacao: detalhe.data!.id,
                                tentativa: t.id,
                              })
                            }
                          >
                            Ver mensagem
                          </button>
                          {t.desfecho === 'AGENDADA' && (
                            <>
                              <button
                                className="btn btn--acento btn--pequeno"
                                onClick={() =>
                                  registrar.mutate({
                                    tentativa: t.id,
                                    desfecho: 'ATENDEU',
                                  })
                                }
                              >
                                Atendeu
                              </button>
                              <button
                                className="btn btn--fantasma btn--pequeno"
                                onClick={() =>
                                  registrar.mutate({
                                    tentativa: t.id,
                                    desfecho: 'NAO_ATENDEU',
                                  })
                                }
                              >
                                Não atendeu
                              </button>
                              <button
                                className="btn btn--perigo btn--pequeno"
                                onClick={() =>
                                  registrar.mutate({
                                    tentativa: t.id,
                                    desfecho: 'CONTATO_INVALIDO',
                                  })
                                }
                              >
                                Contato inválido
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {detalhe.data.prazo_validacao && (
              <Aviso tom="alerta">
                Contato estabelecido em {dataHora(detalhe.data.dt_contato)}. A
                família tem até{' '}
                <strong>
                  {new Date(
                    detalhe.data.prazo_validacao,
                  ).toLocaleDateString('pt-BR')}
                </strong>{' '}
                para comparecer.
              </Aviso>
            )}
          </div>
        )}
      </Modal>

      <Modal
        aberto={preview !== null}
        titulo="Pré-visualização da mensagem"
        aoFechar={() => setPreview(null)}
        largura={760}
      >
        {preview && <PreviewMensagens preview={preview} />}
      </Modal>
    </div>
  )
}

/**
 * Atualização e Qualidade Cadastral — Gap 3 e apoio ao Eixo 3.
 *
 * Duas frentes que se alimentam. A primeira classifica os responsáveis por
 * risco de desatualização: contato inválido detectado pelo motor de convocação
 * cai aqui direto como crítico, fechando o ciclo com a causa raiz da
 * "convocação demorada por contatos desatualizados".
 *
 * A segunda é a fila de revisão de identidade. A base histórica tem 3.131
 * códigos de criança que aparecem com dois sexos diferentes — sexo não muda, é
 * prova direta de que o código agrupa mais de uma criança. Nada é fundido nem
 * separado automaticamente: o custo de separar por engano duas inscrições da
 * mesma criança é alto demais para automatizar.
 */

import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, type CasoIdentidade, type Preview, type RiscoCadastral } from '../lib/api'
import { PreviewMensagens } from '../components/PreviewMensagens'
import {
  Abas,
  Aviso,
  CabecalhoPagina,
  Carregando,
  ErroBloco,
  Estatistica,
  Modal,
  Pilula,
  Vazio,
  Vidro,
} from '../components/ui'

interface ResumoRiscos {
  total: number
  por_faixa: Record<string, number>
  sem_contato: number
  contato_invalido: number
  necessitam_acao: number
}

interface ResumoIdentidade {
  total_suspeitos: number
  sexo_divergente: number
  nascimento_divergente: number
  pendentes: number
  revisados: number
  impacto_contagem_fila: number
  explicacao: string
}

const TOM_FAIXA: Record<string, 'verde' | 'ambar' | 'vermelho' | 'critico'> = {
  VERDE: 'verde',
  AMBAR: 'ambar',
  VERMELHO: 'vermelho',
  CRITICO: 'critico',
}

export function Cadastral() {
  const [aba, setAba] = useState('contatos')
  const [faixa, setFaixa] = useState('')
  const [selecionados, setSelecionados] = useState<number[]>([])
  const [previews, setPreviews] = useState<Preview[] | null>(null)
  const [apenasSexo, setApenasSexo] = useState(true)
  const qc = useQueryClient()

  const resumo = useQuery({
    queryKey: ['riscos-resumo'],
    queryFn: () => api.get<ResumoRiscos>('/cadastral/riscos/resumo'),
  })
  const riscos = useQuery({
    queryKey: ['riscos', faixa],
    queryFn: () =>
      api.get<RiscoCadastral[]>(
        `/cadastral/riscos?limite=300${faixa ? `&faixa=${faixa}` : ''}`,
      ),
  })
  const resumoIdentidade = useQuery({
    queryKey: ['identidade-resumo'],
    queryFn: () => api.get<ResumoIdentidade>('/cadastral/identidade/resumo'),
    enabled: aba === 'identidade',
  })
  const filaIdentidade = useQuery({
    queryKey: ['identidade-fila', apenasSexo],
    queryFn: () =>
      api.get<CasoIdentidade[]>(
        `/cadastral/identidade/fila?limite=80&apenas_sexo_divergente=${apenasSexo}`,
      ),
    enabled: aba === 'identidade',
  })

  const gerarLembretes = useMutation({
    mutationFn: () =>
      api.post<Preview[]>('/cadastral/lembretes', {
        responsaveis: selecionados,
        usar_ia: true,
      }),
    onSuccess: (dados) => {
      setPreviews(dados)
      setSelecionados([])
    },
  })

  const decidir = useMutation({
    mutationFn: (dados: { id: number; decisao: string }) =>
      api.post(`/cadastral/identidade/${dados.id}/decidir`, {
        decisao: dados.decisao,
        revisor: 'CRE',
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['identidade-fila'] })
      qc.invalidateQueries({ queryKey: ['identidade-resumo'] })
    },
  })

  return (
    <div className="pagina">
      <CabecalhoPagina
        sobrancelha="Gap 3 · Qualidade do cadastro"
        titulo="Atualização e Qualidade Cadastral"
        descricao="Quem a SME não vai conseguir localizar quando a vaga sair, e quais códigos de criança agrupam mais de uma pessoa."
      />

      <div style={{ marginBottom: 'var(--e4)' }}>
        <Abas
          ativa={aba}
          aoTrocar={setAba}
          abas={[
            {
              chave: 'contatos',
              rotulo: 'Risco de contato',
              contagem: resumo.data?.necessitam_acao,
            },
            {
              chave: 'identidade',
              rotulo: 'Colisão de identidade',
              contagem: resumoIdentidade.data?.pendentes,
            },
          ]}
        />
      </div>

      {aba === 'contatos' && (
        <div className="pilha">
          {resumo.data && (
            <Vidro className="painel entra">
              <div className="grade-stats">
                <Estatistica
                  rotulo="Responsáveis cadastrados"
                  valor={resumo.data.total}
                />
                <Estatistica
                  rotulo="Precisam de ação"
                  valor={resumo.data.necessitam_acao}
                  destaque
                />
                <Estatistica
                  rotulo="Sem via de contato"
                  valor={resumo.data.sem_contato}
                  detalhe="não podem ser convocados"
                />
                <Estatistica
                  rotulo="Contato não respondeu"
                  valor={resumo.data.contato_invalido}
                  detalhe="detectado na convocação"
                />
              </div>
            </Vidro>
          )}

          <Vidro className="painel entra">
            <div className="linha linha--entre" style={{ marginBottom: 'var(--e4)' }}>
              <div className="linha">
                <span className="campo__rotulo">Faixa:</span>
                {[
                  { valor: '', rotulo: 'Todas' },
                  { valor: 'CRITICO', rotulo: 'Crítico' },
                  { valor: 'VERMELHO', rotulo: 'Vermelho' },
                  { valor: 'AMBAR', rotulo: 'Âmbar' },
                  { valor: 'VERDE', rotulo: 'Verde' },
                ].map((o) => (
                  <button
                    key={o.valor}
                    className={`btn btn--pequeno ${faixa === o.valor ? 'btn--primario' : 'btn--fantasma'}`}
                    onClick={() => setFaixa(o.valor)}
                  >
                    {o.rotulo}
                  </button>
                ))}
              </div>
              <button
                className="btn btn--acento"
                disabled={selecionados.length === 0 || gerarLembretes.isPending}
                onClick={() => gerarLembretes.mutate()}
              >
                {gerarLembretes.isPending
                  ? 'Gerando…'
                  : `Gerar lembrete (${selecionados.length})`}
              </button>
            </div>

            {riscos.isLoading && <Carregando />}
            {riscos.error && <ErroBloco erro={riscos.error} />}
            {riscos.data?.length === 0 && (
              <Vazio titulo="Nenhum responsável nesta faixa">
                Conforme famílias se inscrevem e interagem, elas aparecem aqui
                classificadas por tempo sem contato.
              </Vazio>
            )}

            {riscos.data && riscos.data.length > 0 && (
              <div className="tabela-envolucro">
                <table className="tabela">
                  <thead>
                    <tr>
                      <th style={{ width: 36 }}>
                        <input
                          type="checkbox"
                          aria-label="Selecionar todos"
                          checked={
                            selecionados.length === riscos.data.length &&
                            riscos.data.length > 0
                          }
                          onChange={(e) =>
                            setSelecionados(
                              e.target.checked
                                ? riscos.data!.map((r) => r.responsavel_id)
                                : [],
                            )
                          }
                        />
                      </th>
                      <th>Faixa</th>
                      <th>Responsável</th>
                      <th>Contato</th>
                      <th>Motivo</th>
                      <th className="direita">Inscrições</th>
                    </tr>
                  </thead>
                  <tbody>
                    {riscos.data.map((r) => (
                      <tr key={r.responsavel_id}>
                        <td>
                          <input
                            type="checkbox"
                            aria-label={`Selecionar ${r.nome}`}
                            checked={selecionados.includes(r.responsavel_id)}
                            onChange={(e) =>
                              setSelecionados(
                                e.target.checked
                                  ? [...selecionados, r.responsavel_id]
                                  : selecionados.filter(
                                      (id) => id !== r.responsavel_id,
                                    ),
                              )
                            }
                          />
                        </td>
                        <td>
                          <Pilula tom={TOM_FAIXA[r.faixa]}>{r.faixa}</Pilula>
                        </td>
                        <td>
                          {r.nome}
                          <div className="texto-pequeno texto-fraco mono">
                            {r.cpf}
                          </div>
                        </td>
                        <td className="texto-pequeno">
                          {r.email ?? '—'}
                          <div className="texto-fraco">
                            {r.celular ?? r.telefone ?? 'sem telefone'}
                          </div>
                        </td>
                        <td className="texto-pequeno texto-medio">{r.motivo}</td>
                        <td className="direita num">{r.inscricoes_ativas}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Vidro>
        </div>
      )}

      {aba === 'identidade' && (
        <div className="pilha">
          {resumoIdentidade.data && (
            <Vidro className="painel entra">
              <div className="grade-stats" style={{ marginBottom: 'var(--e4)' }}>
                <Estatistica
                  rotulo="Códigos suspeitos"
                  valor={resumoIdentidade.data.total_suspeitos}
                />
                <Estatistica
                  rotulo="Com dois sexos"
                  valor={resumoIdentidade.data.sexo_divergente}
                  destaque
                  detalhe="prova direta de colisão"
                />
                <Estatistica
                  rotulo="Com duas datas de nascimento"
                  valor={resumoIdentidade.data.nascimento_divergente}
                />
                <Estatistica
                  rotulo="Já revisados"
                  valor={resumoIdentidade.data.revisados}
                />
                <Estatistica
                  rotulo="Impacto na contagem"
                  valor={resumoIdentidade.data.impacto_contagem_fila}
                  detalhe="crianças a mais na fila"
                />
              </div>
              <Aviso tom="info" titulo="Por que isso acontece">
                {resumoIdentidade.data.explicacao}
              </Aviso>
            </Vidro>
          )}

          <Vidro className="painel entra">
            <div className="linha linha--entre" style={{ marginBottom: 'var(--e4)' }}>
              <h3>Fila de revisão</h3>
              <label className="linha" style={{ gap: 'var(--e2)' }}>
                <input
                  type="checkbox"
                  checked={apenasSexo}
                  onChange={(e) => setApenasSexo(e.target.checked)}
                />
                <span className="texto-pequeno">
                  Apenas casos com sexo divergente
                </span>
              </label>
            </div>

            {filaIdentidade.isLoading && <Carregando />}
            {filaIdentidade.data?.length === 0 && (
              <Vazio titulo="Fila vazia">
                Nenhum caso pendente com o filtro atual.
              </Vazio>
            )}

            {filaIdentidade.data && filaIdentidade.data.length > 0 && (
              <div className="tabela-envolucro">
                <table className="tabela">
                  <thead>
                    <tr>
                      <th className="direita">Escore</th>
                      <th>Código</th>
                      <th>Sinais divergentes</th>
                      <th className="direita">Inscrições</th>
                      <th className="direita">Anos</th>
                      <th>Decisão da CRE</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filaIdentidade.data.map((c) => (
                      <tr key={c.id}>
                        <td className="direita num">
                          <strong>{(c.escore_colisao * 100).toFixed(0)}%</strong>
                        </td>
                        <td className="mono texto-pequeno">{c.aluno_anon}</td>
                        <td>
                          <div className="linha" style={{ gap: 'var(--e1)' }}>
                            {c.sexo_divergente && (
                              <Pilula tom="vermelho">
                                sexo:{' '}
                                {(c.sinais.sexos as string[])?.join(' e ')}
                              </Pilula>
                            )}
                            {c.nascimento_divergente && (
                              <Pilula tom="ambar">nascimento</Pilula>
                            )}
                            {c.responsavel_divergente && (
                              <Pilula tom="neutra">responsável</Pilula>
                            )}
                            {c.bairro_divergente && (
                              <Pilula tom="neutra">bairro</Pilula>
                            )}
                          </div>
                        </td>
                        <td className="direita num">{c.n_inscricoes}</td>
                        <td className="direita num">{c.n_anos}</td>
                        <td>
                          <div className="linha" style={{ gap: 'var(--e2)' }}>
                            <button
                              className="btn btn--perigo btn--pequeno"
                              onClick={() =>
                                decidir.mutate({
                                  id: c.id,
                                  decisao: 'CRIANCAS_DISTINTAS',
                                })
                              }
                            >
                              Crianças distintas
                            </button>
                            <button
                              className="btn btn--fantasma btn--pequeno"
                              onClick={() =>
                                decidir.mutate({
                                  id: c.id,
                                  decisao: 'MESMA_CRIANCA',
                                })
                              }
                            >
                              Mesma criança
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Vidro>
        </div>
      )}

      <Modal
        aberto={previews !== null}
        titulo={`Lembretes gerados (${previews?.length ?? 0})`}
        aoFechar={() => setPreviews(null)}
        largura={780}
      >
        {previews && previews.length > 0 && (
          <div className="pilha">
            <Aviso tom="alerta" titulo="Nada foi enviado">
              {previews.length} lembrete(s) gerado(s) e registrado(s) como trilha
              de auditoria. Abaixo, a primeira mensagem do lote.
            </Aviso>
            <PreviewMensagens preview={previews[0]} />
          </div>
        )}
      </Modal>
    </div>
  )
}

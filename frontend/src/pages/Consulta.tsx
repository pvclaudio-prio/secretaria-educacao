/**
 * Consulta pública e validação da vaga.
 *
 * Espelha a tela "Consulta Resultado Creche" do matricula.rio: número de
 * inscrição e data de nascimento, ou nome do candidato, data de nascimento e
 * nome da filiação.
 *
 * O que ela acrescenta é o que hoje não existe: a família vê o mesmo relógio
 * que a CRE e a conta aberta da própria pontuação. O briefing registra que os
 * pesos mudaram em 2024 e de novo em 2025, "dificultando explicar às famílias
 * por que sua posição mudou de um ano para outro" — a memória de cálculo é a
 * resposta a isso.
 */

import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { api, type Preview, type ResultadoConsulta } from '../lib/api'
import { RelogioVaga } from '../components/RelogioVaga'
import { PreviewMensagens } from '../components/PreviewMensagens'
import {
  Aviso,
  CabecalhoPagina,
  Campo,
  ErroBloco,
  Estatistica,
  Modal,
  Pilula,
  PilulaSituacao,
  Vidro,
} from '../components/ui'

export function Consulta() {
  const [modo, setModo] = useState<'protocolo' | 'nome'>('protocolo')
  const [protocolo, setProtocolo] = useState('')
  const [nascimento, setNascimento] = useState('')
  const [nomeCandidato, setNomeCandidato] = useState('')
  const [nomeFiliacao, setNomeFiliacao] = useState('')
  const [resultado, setResultado] = useState<ResultadoConsulta | null>(null)
  const [preview, setPreview] = useState<Preview | null>(null)

  const consultar = useMutation({
    mutationFn: () =>
      api.post<ResultadoConsulta>('/consulta', {
        protocolo: modo === 'protocolo' ? protocolo : null,
        dt_nascimento: nascimento,
        nome_candidato: modo === 'nome' ? nomeCandidato : null,
        nome_filiacao: modo === 'nome' ? nomeFiliacao : null,
      }),
    onSuccess: setResultado,
  })

  const validar = useMutation({
    mutationFn: (id: number) =>
      api.post<{ mensagem: string }>(`/consulta/convocacoes/${id}/validar`),
    onSuccess: () => consultar.mutate(),
  })

  const recusar = useMutation({
    mutationFn: (id: number) =>
      api.post(`/consulta/convocacoes/${id}/recusar`, {
        motivo: 'Recusada pela família na consulta pública',
      }),
    onSuccess: () => consultar.mutate(),
  })

  const verMensagem = useMutation({
    mutationFn: (inscricaoId: number) =>
      api.post<Preview>(`/consulta/inscricoes/${inscricaoId}/preview`),
    onSuccess: setPreview,
  })

  const podeConsultar =
    nascimento.length === 10 &&
    (modo === 'protocolo'
      ? protocolo.trim().length > 4
      : nomeCandidato.trim().length > 3 && nomeFiliacao.trim().length > 3)

  return (
    <div className="pagina">
      <CabecalhoPagina
        sobrancelha="Consulta pública"
        titulo="Consultar resultado da inscrição"
        descricao="Veja a situação da inscrição, a pontuação detalhada critério a critério e, se houver vaga, confirme a matrícula dentro do prazo."
      />

      <div className="duas-colunas--invertida">
        <Vidro className="painel entra">
          <div className="linha" style={{ marginBottom: 'var(--e4)' }}>
            <button
              className={`btn btn--pequeno ${modo === 'protocolo' ? 'btn--primario' : 'btn--fantasma'}`}
              onClick={() => setModo('protocolo')}
            >
              Por protocolo
            </button>
            <button
              className={`btn btn--pequeno ${modo === 'nome' ? 'btn--primario' : 'btn--fantasma'}`}
              onClick={() => setModo('nome')}
            >
              Por nome
            </button>
          </div>

          <div className="pilha">
            {modo === 'protocolo' ? (
              <Campo rotulo="Número de inscrição" obrigatorio>
                <input
                  className="entrada entrada--mono"
                  value={protocolo}
                  onChange={(e) => setProtocolo(e.target.value.toUpperCase())}
                  placeholder="SME-2026-000001-0000"
                />
              </Campo>
            ) : (
              <>
                <Campo rotulo="Nome completo do candidato" obrigatorio>
                  <input
                    className="entrada"
                    value={nomeCandidato}
                    onChange={(e) => setNomeCandidato(e.target.value)}
                  />
                </Campo>
                <Campo
                  rotulo="Nome completo da filiação"
                  obrigatorio
                  ajuda="Como consta na certidão de nascimento"
                >
                  <input
                    className="entrada"
                    value={nomeFiliacao}
                    onChange={(e) => setNomeFiliacao(e.target.value)}
                  />
                </Campo>
              </>
            )}

            <Campo rotulo="Data de nascimento" obrigatorio>
              <input
                className="entrada"
                type="date"
                value={nascimento}
                onChange={(e) => setNascimento(e.target.value)}
              />
            </Campo>

            <button
              className="btn btn--primario"
              disabled={!podeConsultar || consultar.isPending}
              onClick={() => consultar.mutate()}
            >
              {consultar.isPending ? 'Consultando…' : 'Pesquisar'}
            </button>
          </div>

          {consultar.error && (
            <div style={{ marginTop: 'var(--e4)' }}>
              <ErroBloco erro={consultar.error} />
            </div>
          )}
        </Vidro>

        <div className="pilha">
          {!resultado && (
            <Vidro className="painel entra">
              <Aviso tom="info" titulo="O que você vai encontrar aqui">
                A situação da sua inscrição em cada unidade escolhida, a conta
                completa da sua pontuação e o histórico de cada mudança de status
                com data e hora — a mesma informação que a Coordenadoria vê.
              </Aviso>
            </Vidro>
          )}

          {resultado && (
            <>
              <Vidro className="painel entra">
                <div className="linha linha--entre" style={{ marginBottom: 'var(--e4)' }}>
                  <div>
                    <div className="sobrancelha">{resultado.protocolo}</div>
                    <h2>{resultado.crianca}</h2>
                    <p className="texto-pequeno texto-medio">
                      {resultado.grupamento} · {resultado.turno}
                    </p>
                  </div>
                  <PilulaSituacao situacao={resultado.situacao} />
                </div>

                <div className="grade-stats">
                  <Estatistica
                    rotulo="Pontuação"
                    valor={resultado.pontuacao}
                    detalhe={`régua de ${resultado.memoria.processo_ano}`}
                    destaque
                  />
                  {resultado.unidade_alocada && (
                    <Estatistica
                      rotulo="Unidade"
                      valor={resultado.unidade_alocada}
                      animar={false}
                    />
                  )}
                  {resultado.posicao_fila !== null && (
                    <Estatistica
                      rotulo="Posição na fila"
                      valor={resultado.posicao_fila}
                      detalhe="melhor colocação entre suas opções"
                    />
                  )}
                </div>

                {resultado.pode_validar && (
                  <div
                    className="aviso aviso--sucesso"
                    style={{ marginTop: 'var(--e5)', alignItems: 'center' }}
                  >
                    <span className="aviso__icone" aria-hidden="true">
                      ✓
                    </span>
                    <div className="cresce">
                      <strong>Você foi selecionado</strong>
                      <div className="texto-pequeno">
                        Confirme a matrícula em {resultado.unidade_alocada} dentro
                        do prazo. Sem confirmação, a vaga passa para o próximo
                        candidato da lista.
                      </div>
                      <div className="linha" style={{ marginTop: 'var(--e3)' }}>
                        <RelogioVaga
                          desde={resultado.historico.at(-1)?.ocorrido_em ?? null}
                          prazo={resultado.prazo_validacao}
                          diasRestantes={resultado.dias_uteis_restantes}
                          semaforo={
                            (resultado.dias_uteis_restantes ?? 3) <= 1
                              ? 'AMBAR'
                              : 'VERDE'
                          }
                        />
                        <button
                          className="btn btn--primario"
                          disabled={validar.isPending}
                          onClick={() => validar.mutate(resultado.convocacao_id!)}
                        >
                          {validar.isPending ? 'Confirmando…' : 'Validar inscrição'}
                        </button>
                        <button
                          className="btn btn--fantasma"
                          disabled={recusar.isPending}
                          onClick={() => recusar.mutate(resultado.convocacao_id!)}
                        >
                          Recusar a vaga
                        </button>
                        <button
                          className="btn btn--fantasma"
                          onClick={() =>
                            verMensagem.mutate(resultado.memoria.inscricao_id)
                          }
                        >
                          Ver a mensagem de convocação
                        </button>
                      </div>
                    </div>
                  </div>
                )}

                {validar.data && (
                  <div style={{ marginTop: 'var(--e4)' }}>
                    <Aviso tom="sucesso" titulo="Matrícula confirmada">
                      {validar.data.mensagem}
                    </Aviso>
                  </div>
                )}
                {validar.error && (
                  <div style={{ marginTop: 'var(--e4)' }}>
                    <ErroBloco erro={validar.error} />
                  </div>
                )}
              </Vidro>

              {/* Memória de cálculo — o Gap 4 do lado da família. */}
              <Vidro className="painel entra">
                <h3 style={{ marginBottom: 'var(--e2)' }}>
                  Como a sua pontuação foi calculada
                </h3>
                <p
                  className="texto-pequeno texto-medio"
                  style={{ marginBottom: 'var(--e4)' }}
                >
                  Os pesos abaixo são os do processo de {resultado.memoria.processo_ano}.
                  Eles são revistos a cada ano, então a mesma resposta pode valer
                  pontuações diferentes entre um processo e outro.
                </p>
                <div className="tabela-envolucro">
                  <table className="tabela">
                    <thead>
                      <tr>
                        <th>Critério</th>
                        <th>Sua resposta</th>
                        <th className="direita">Peso</th>
                        <th className="direita">Pontos</th>
                        <th>Comprovação</th>
                      </tr>
                    </thead>
                    <tbody>
                      {resultado.memoria.linhas.map((l) => (
                        <tr key={l.ordem}>
                          <td className="texto-pequeno">{l.texto}</td>
                          <td>
                            <Pilula tom={l.respondeu_sim ? 'acento' : 'neutra'}>
                              {l.respondeu_sim ? 'Sim' : 'Não'}
                            </Pilula>
                          </td>
                          <td className="direita num">
                            {l.is_criterio_desempate ? 'desempate' : l.peso}
                          </td>
                          <td className="direita num">
                            <strong>{l.pontos_declarados}</strong>
                          </td>
                          <td>
                            {l.respondeu_sim &&
                              (l.confirmado ? (
                                <Pilula tom="verde">
                                  {l.origem_confirmacao === 'IA'
                                    ? 'confirmado por IA'
                                    : 'confirmado'}
                                </Pilula>
                              ) : (
                                <Pilula tom="ambar">aguarda comprovação</Pilula>
                              ))}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                    <tfoot>
                      <tr>
                        <td colSpan={3}>
                          <strong>Total</strong>
                        </td>
                        <td className="direita num">
                          <strong>{resultado.memoria.total_declarado}</strong>
                        </td>
                        <td />
                      </tr>
                    </tfoot>
                  </table>
                </div>
              </Vidro>

              {/* Suas opções e o histórico — o Gap 1 do lado da família. */}
              <div className="duas-colunas">
                <Vidro className="painel entra">
                  <h3 style={{ marginBottom: 'var(--e4)' }}>Suas opções</h3>
                  <div className="pilha pilha--apertada">
                    {resultado.opcoes.map((o) => (
                      <div key={o.ordem} className="opcao-escolhida">
                        <span className="opcao-escolhida__ordem">{o.ordem}</span>
                        <div className="opcao-escolhida__corpo">
                          <div className="opcao-escolhida__nome">{o.unidade}</div>
                          <div className="opcao-escolhida__meta">
                            {o.bairro}
                            {o.classificacao && ` · classificação ${o.classificacao}`}
                          </div>
                        </div>
                        {o.distancia_km !== null && (
                          <span className="distancia">
                            {o.distancia_km.toFixed(1)} km
                          </span>
                        )}
                        <PilulaSituacao situacao={o.situacao} />
                      </div>
                    ))}
                  </div>
                </Vidro>

                <Vidro className="painel entra">
                  <h3 style={{ marginBottom: 'var(--e2)' }}>Histórico da inscrição</h3>
                  <p
                    className="texto-pequeno texto-medio"
                    style={{ marginBottom: 'var(--e4)' }}
                  >
                    Cada mudança de situação, com data e hora.
                  </p>
                  <div className="pilha pilha--apertada">
                    {resultado.historico.map((e, i) => (
                      <div key={i} className="linha" style={{ gap: 'var(--e3)' }}>
                        <span className="mono texto-pequeno texto-fraco">
                          {new Date(e.ocorrido_em).toLocaleString('pt-BR', {
                            day: '2-digit',
                            month: '2-digit',
                            hour: '2-digit',
                            minute: '2-digit',
                          })}
                        </span>
                        <PilulaSituacao situacao={e.situacao_para} />
                        {e.motivo && (
                          <span className="texto-pequeno texto-fraco">
                            {e.motivo}
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                </Vidro>
              </div>
            </>
          )}
        </div>
      </div>

      <Modal
        aberto={preview !== null}
        titulo="Mensagem de convocação"
        aoFechar={() => setPreview(null)}
      >
        {preview && <PreviewMensagens preview={preview} />}
      </Modal>
    </div>
  )
}

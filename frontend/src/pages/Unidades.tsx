/**
 * Unidades e Ofertas — o cadastro que sustenta todo o resto.
 *
 * Sem oferta cadastrada por ano, grupamento e turno não há classificação, e a
 * busca das cinco opções não tem o que mostrar. É o passo de "parametrização"
 * que o documento da SME descreve como anterior à abertura do processo.
 */

import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  api,
  ErroApi,
  type Oferta,
  type Pagina,
  type Unidade,
} from '../lib/api'
import {
  Aviso,
  Barra,
  CabecalhoPagina,
  Campo,
  Carregando,
  ErroBloco,
  Estatistica,
  Modal,
  Pilula,
  Vazio,
  Vidro,
} from '../components/ui'

interface CRE {
  id: number
  numero: number
  nome: string
}

interface Opcoes {
  grupamentos: string[]
  turnos: string[]
  tipos_gestao: string[]
}

const unidadeVazia = {
  codigo: '',
  nome: '',
  tipo: '',
  tipo_gestao: 'DIRETA',
  cre_numero: null as number | null,
  microarea: '',
  logradouro: '',
  numero: '',
  complemento: '',
  bairro: '',
  cep: '',
  lat: null as number | null,
  lon: null as number | null,
  ativo: true,
}

const ANO_PADRAO = new Date().getFullYear() + 1

export function Unidades() {
  const [busca, setBusca] = useState('')
  const [cre, setCre] = useState('')
  const [tipoGestao, setTipoGestao] = useState('')
  const [pagina, setPagina] = useState(1)
  const [editando, setEditando] = useState<typeof unidadeVazia | null>(null)
  const [editandoId, setEditandoId] = useState<number | null>(null)
  const [ofertasDe, setOfertasDe] = useState<Unidade | null>(null)
  const [novaOferta, setNovaOferta] = useState({
    ano: ANO_PADRAO,
    grupamento: 'Berçário',
    turno: 'Integral',
    vagas_total: 20,
    vagas_ocupadas: 0,
  })
  const [mensagem, setMensagem] = useState<{ tom: 'sucesso' | 'erro'; texto: string } | null>(null)
  const qc = useQueryClient()

  const cres = useQuery({
    queryKey: ['cres'],
    queryFn: () => api.get<CRE[]>('/unidades/cres'),
    staleTime: Infinity,
  })
  const opcoes = useQuery({
    queryKey: ['opcoes-dominio'],
    queryFn: () => api.get<Opcoes>('/unidades/opcoes'),
    staleTime: Infinity,
  })

  const lista = useQuery({
    queryKey: ['unidades', busca, cre, tipoGestao, pagina],
    queryFn: () => {
      const p = new URLSearchParams({ pagina: String(pagina), tamanho: '25' })
      if (busca) p.set('busca', busca)
      if (cre) p.set('cre', cre)
      if (tipoGestao) p.set('tipo_gestao', tipoGestao)
      return api.get<Pagina<Unidade>>(`/unidades?${p}`)
    },
  })

  const invalidar = () => {
    qc.invalidateQueries({ queryKey: ['unidades'] })
    qc.invalidateQueries({ queryKey: ['hub-resumo'] })
  }

  const salvar = useMutation({
    mutationFn: (dados: typeof unidadeVazia) =>
      editandoId
        ? api.put<Unidade>(`/unidades/${editandoId}`, dados)
        : api.post<Unidade>('/unidades', dados),
    onSuccess: () => {
      setEditando(null)
      setEditandoId(null)
      setMensagem({ tom: 'sucesso', texto: 'Unidade salva.' })
      invalidar()
    },
    onError: (e) =>
      setMensagem({
        tom: 'erro',
        texto: e instanceof Error ? e.message : 'Falha ao salvar.',
      }),
  })

  const excluir = useMutation({
    mutationFn: (id: number) => api.del(`/unidades/${id}`),
    onSuccess: () => {
      setMensagem({ tom: 'sucesso', texto: 'Unidade excluída.' })
      invalidar()
    },
    onError: (e) =>
      setMensagem({
        tom: 'erro',
        texto:
          e instanceof ErroApi && e.status === 409
            ? e.message
            : 'Falha ao excluir.',
      }),
  })

  const criarOferta = useMutation({
    mutationFn: () =>
      api.post<Oferta>(`/unidades/${ofertasDe!.id}/ofertas`, novaOferta),
    onSuccess: () => {
      setMensagem({ tom: 'sucesso', texto: 'Oferta cadastrada.' })
      invalidar()
      qc.invalidateQueries({ queryKey: ['unidades'] })
      setOfertasDe(null)
    },
    onError: (e) =>
      setMensagem({
        tom: 'erro',
        texto: e instanceof Error ? e.message : 'Falha ao cadastrar oferta.',
      }),
  })

  const excluirOferta = useMutation({
    mutationFn: (dados: { unidade: number; oferta: number }) =>
      api.del(`/unidades/${dados.unidade}/ofertas/${dados.oferta}`),
    onSuccess: () => {
      invalidar()
      setOfertasDe(null)
    },
    onError: (e) =>
      setMensagem({
        tom: 'erro',
        texto: e instanceof Error ? e.message : 'Falha ao excluir oferta.',
      }),
  })

  const abrirEdicao = (u?: Unidade) => {
    if (u) {
      setEditandoId(u.id)
      setEditando({
        codigo: u.codigo,
        nome: u.nome,
        tipo: u.tipo ?? '',
        tipo_gestao: u.tipo_gestao,
        cre_numero:
          cres.data?.find((c) => c.id === u.cre_id)?.numero ?? null,
        microarea: u.microarea ?? '',
        logradouro: u.logradouro ?? '',
        numero: u.numero ?? '',
        complemento: '',
        bairro: u.bairro ?? '',
        cep: u.cep ?? '',
        lat: u.lat,
        lon: u.lon,
        ativo: u.ativo,
      })
    } else {
      setEditandoId(null)
      setEditando({ ...unidadeVazia })
    }
  }

  return (
    <div className="pagina">
      <CabecalhoPagina
        sobrancelha="Cadastro base"
        titulo="Unidades e Ofertas"
        descricao="A rede de creche e as vagas parametrizadas por ano, grupamento e turno. Sem oferta cadastrada, não há o que classificar."
        acoes={
          <button className="btn btn--primario" onClick={() => abrirEdicao()}>
            Nova unidade
          </button>
        }
      />

      {mensagem && (
        <div style={{ marginBottom: 'var(--e4)' }}>
          <Aviso tom={mensagem.tom}>{mensagem.texto}</Aviso>
        </div>
      )}

      <Vidro className="painel entra">
        <div className="grade-form" style={{ marginBottom: 'var(--e4)' }}>
          <Campo rotulo="Buscar" ajuda="Nome ou código da unidade">
            <input
              className="entrada"
              value={busca}
              onChange={(e) => {
                setBusca(e.target.value)
                setPagina(1)
              }}
              placeholder="Creche Municipal…"
            />
          </Campo>
          <Campo rotulo="Coordenadoria">
            <select
              className="selecao"
              value={cre}
              onChange={(e) => {
                setCre(e.target.value)
                setPagina(1)
              }}
            >
              <option value="">Todas as CREs</option>
              {cres.data?.map((c) => (
                <option key={c.id} value={c.numero}>
                  {c.nome}
                </option>
              ))}
            </select>
          </Campo>
          <Campo rotulo="Tipo de gestão">
            <select
              className="selecao"
              value={tipoGestao}
              onChange={(e) => {
                setTipoGestao(e.target.value)
                setPagina(1)
              }}
            >
              <option value="">Todos</option>
              {opcoes.data?.tipos_gestao.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </Campo>
        </div>

        {lista.isLoading && <Carregando />}
        {lista.error && <ErroBloco erro={lista.error} />}
        {lista.data?.itens.length === 0 && (
          <Vazio titulo="Nenhuma unidade encontrada">
            Ajuste os filtros ou cadastre uma nova unidade.
          </Vazio>
        )}

        {lista.data && lista.data.itens.length > 0 && (
          <>
            <div className="linha linha--entre" style={{ marginBottom: 'var(--e3)' }}>
              <span className="texto-pequeno texto-fraco">
                {lista.data.total.toLocaleString('pt-BR')} unidade(s)
              </span>
              <div className="linha">
                <button
                  className="btn btn--fantasma btn--pequeno"
                  disabled={pagina === 1}
                  onClick={() => setPagina(pagina - 1)}
                >
                  Anterior
                </button>
                <span className="texto-pequeno num">
                  {pagina} / {Math.max(1, Math.ceil(lista.data.total / 25))}
                </span>
                <button
                  className="btn btn--fantasma btn--pequeno"
                  disabled={pagina * 25 >= lista.data.total}
                  onClick={() => setPagina(pagina + 1)}
                >
                  Próxima
                </button>
              </div>
            </div>

            <div className="tabela-envolucro">
              <table className="tabela">
                <thead>
                  <tr>
                    <th>Código</th>
                    <th>Unidade</th>
                    <th>Bairro</th>
                    <th>Gestão</th>
                    <th>Geo</th>
                    <th>Ofertas</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {lista.data.itens.map((u) => {
                    const total = u.ofertas.reduce((s, o) => s + o.vagas_total, 0)
                    const ocupadas = u.ofertas.reduce(
                      (s, o) => s + o.vagas_ocupadas,
                      0,
                    )
                    return (
                      <tr key={u.id}>
                        <td className="mono texto-pequeno">{u.codigo}</td>
                        <td>
                          {u.nome}
                          {!u.ativo && (
                            <>
                              {' '}
                              <Pilula tom="neutra">inativa</Pilula>
                            </>
                          )}
                        </td>
                        <td className="texto-pequeno">{u.bairro ?? '—'}</td>
                        <td>
                          <Pilula tom="neutra">{u.tipo_gestao}</Pilula>
                        </td>
                        <td>
                          {u.lat !== null ? (
                            <Pilula tom="verde">sim</Pilula>
                          ) : (
                            <Pilula tom="ambar">sem</Pilula>
                          )}
                        </td>
                        <td style={{ minWidth: 140 }}>
                          {total > 0 ? (
                            <>
                              <div className="texto-pequeno num">
                                {ocupadas}/{total} vagas
                              </div>
                              <Barra
                                valor={ocupadas}
                                total={total}
                                tom={
                                  ocupadas >= total
                                    ? 'vermelho'
                                    : ocupadas / total > 0.8
                                      ? 'ambar'
                                      : 'acento'
                                }
                              />
                            </>
                          ) : (
                            <span className="texto-pequeno texto-fraco">
                              sem oferta
                            </span>
                          )}
                        </td>
                        <td>
                          <div className="linha" style={{ gap: 'var(--e2)' }}>
                            <button
                              className="btn btn--fantasma btn--pequeno"
                              onClick={() => setOfertasDe(u)}
                            >
                              Vagas
                            </button>
                            <button
                              className="btn btn--fantasma btn--pequeno"
                              onClick={() => abrirEdicao(u)}
                            >
                              Editar
                            </button>
                            <button
                              className="btn btn--perigo btn--pequeno"
                              onClick={() => excluir.mutate(u.id)}
                            >
                              Excluir
                            </button>
                          </div>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}
      </Vidro>

      {/* Formulário da unidade */}
      <Modal
        aberto={editando !== null}
        titulo={editandoId ? 'Editar unidade' : 'Nova unidade'}
        aoFechar={() => setEditando(null)}
      >
        {editando && (
          <div className="pilha">
            <div className="grade-form">
              <Campo rotulo="Código" obrigatorio ajuda="7 dígitos (pública) ou 5 (parceira)">
                <input
                  className="entrada entrada--mono"
                  value={editando.codigo}
                  onChange={(e) =>
                    setEditando({ ...editando, codigo: e.target.value })
                  }
                />
              </Campo>
              <Campo rotulo="Nome" obrigatorio>
                <input
                  className="entrada"
                  value={editando.nome}
                  onChange={(e) =>
                    setEditando({ ...editando, nome: e.target.value })
                  }
                />
              </Campo>
              <Campo rotulo="Tipo de gestão">
                <select
                  className="selecao"
                  value={editando.tipo_gestao}
                  onChange={(e) =>
                    setEditando({ ...editando, tipo_gestao: e.target.value })
                  }
                >
                  {opcoes.data?.tipos_gestao.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </Campo>
              <Campo rotulo="Coordenadoria">
                <select
                  className="selecao"
                  value={editando.cre_numero ?? ''}
                  onChange={(e) =>
                    setEditando({
                      ...editando,
                      cre_numero: e.target.value ? Number(e.target.value) : null,
                    })
                  }
                >
                  <option value="">Sem CRE</option>
                  {cres.data?.map((c) => (
                    <option key={c.id} value={c.numero}>
                      {c.nome}
                    </option>
                  ))}
                </select>
              </Campo>
              <Campo rotulo="Bairro">
                <input
                  className="entrada"
                  value={editando.bairro}
                  onChange={(e) =>
                    setEditando({ ...editando, bairro: e.target.value })
                  }
                />
              </Campo>
              <Campo rotulo="Logradouro">
                <input
                  className="entrada"
                  value={editando.logradouro}
                  onChange={(e) =>
                    setEditando({ ...editando, logradouro: e.target.value })
                  }
                />
              </Campo>
              <Campo rotulo="CEP">
                <input
                  className="entrada entrada--mono"
                  value={editando.cep}
                  onChange={(e) =>
                    setEditando({ ...editando, cep: e.target.value })
                  }
                />
              </Campo>
              <Campo rotulo="Latitude" ajuda="Entre -23,10 e -22,70">
                <input
                  className="entrada entrada--mono"
                  type="number"
                  step="0.000001"
                  value={editando.lat ?? ''}
                  onChange={(e) =>
                    setEditando({
                      ...editando,
                      lat: e.target.value ? Number(e.target.value) : null,
                    })
                  }
                />
              </Campo>
              <Campo rotulo="Longitude" ajuda="Entre -43,80 e -43,09">
                <input
                  className="entrada entrada--mono"
                  type="number"
                  step="0.000001"
                  value={editando.lon ?? ''}
                  onChange={(e) =>
                    setEditando({
                      ...editando,
                      lon: e.target.value ? Number(e.target.value) : null,
                    })
                  }
                />
              </Campo>
            </div>

            <label className="linha" style={{ gap: 'var(--e2)' }}>
              <input
                type="checkbox"
                checked={editando.ativo}
                onChange={(e) =>
                  setEditando({ ...editando, ativo: e.target.checked })
                }
              />
              <span className="texto-pequeno">
                Unidade ativa — inativas não aparecem em novas inscrições
              </span>
            </label>

            <div className="linha linha--fim">
              <button
                className="btn btn--fantasma"
                onClick={() => setEditando(null)}
              >
                Cancelar
              </button>
              <button
                className="btn btn--primario"
                disabled={
                  !editando.codigo.trim() ||
                  !editando.nome.trim() ||
                  salvar.isPending
                }
                onClick={() => salvar.mutate(editando)}
              >
                {salvar.isPending ? 'Salvando…' : 'Salvar'}
              </button>
            </div>
          </div>
        )}
      </Modal>

      {/* Ofertas da unidade */}
      <Modal
        aberto={ofertasDe !== null}
        titulo={`Vagas — ${ofertasDe?.nome ?? ''}`}
        aoFechar={() => setOfertasDe(null)}
      >
        {ofertasDe && (
          <div className="pilha">
            {ofertasDe.ofertas.length > 0 ? (
              <div className="tabela-envolucro">
                <table className="tabela" style={{ minWidth: 0 }}>
                  <thead>
                    <tr>
                      <th>Ano</th>
                      <th>Grupamento</th>
                      <th>Turno</th>
                      <th className="direita">Total</th>
                      <th className="direita">Ocupadas</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {ofertasDe.ofertas.map((o) => (
                      <tr key={o.id}>
                        <td className="num">{o.ano}</td>
                        <td>{o.grupamento}</td>
                        <td>{o.turno}</td>
                        <td className="direita num">{o.vagas_total}</td>
                        <td className="direita num">{o.vagas_ocupadas}</td>
                        <td>
                          <button
                            className="btn btn--perigo btn--pequeno"
                            onClick={() =>
                              excluirOferta.mutate({
                                unidade: ofertasDe.id,
                                oferta: o.id,
                              })
                            }
                          >
                            Excluir
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Vazio titulo="Sem oferta cadastrada">
                Cadastre as vagas por grupamento e turno para esta unidade entrar
                na classificação.
              </Vazio>
            )}

            <h3>Nova oferta</h3>
            <div className="grade-form">
              <Campo rotulo="Ano">
                <input
                  className="entrada"
                  type="number"
                  value={novaOferta.ano}
                  onChange={(e) =>
                    setNovaOferta({ ...novaOferta, ano: Number(e.target.value) })
                  }
                />
              </Campo>
              <Campo rotulo="Grupamento">
                <select
                  className="selecao"
                  value={novaOferta.grupamento}
                  onChange={(e) =>
                    setNovaOferta({ ...novaOferta, grupamento: e.target.value })
                  }
                >
                  {opcoes.data?.grupamentos.map((g) => (
                    <option key={g} value={g}>
                      {g}
                    </option>
                  ))}
                </select>
              </Campo>
              <Campo rotulo="Turno">
                <select
                  className="selecao"
                  value={novaOferta.turno}
                  onChange={(e) =>
                    setNovaOferta({ ...novaOferta, turno: e.target.value })
                  }
                >
                  {opcoes.data?.turnos.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </Campo>
              <Campo rotulo="Vagas totais">
                <input
                  className="entrada"
                  type="number"
                  min={0}
                  value={novaOferta.vagas_total}
                  onChange={(e) =>
                    setNovaOferta({
                      ...novaOferta,
                      vagas_total: Number(e.target.value),
                    })
                  }
                />
              </Campo>
            </div>
            <div className="linha linha--fim">
              <button
                className="btn btn--primario"
                disabled={criarOferta.isPending}
                onClick={() => criarOferta.mutate()}
              >
                {criarOferta.isPending ? 'Salvando…' : 'Cadastrar oferta'}
              </button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  )
}

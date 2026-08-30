/**
 * Formulário público de atualização cadastral.
 *
 * Chega aqui quem recebeu o lembrete. É a ponta do ciclo que começa no motor de
 * convocação: contato que não responde vira caso crítico, o caso crítico gera o
 * lembrete, e o lembrete traz a família a esta tela.
 *
 * Mudar o CEP recalcula a distância das opções ativas na hora — senão a
 * ordenação por distância passaria a mentir a partir da primeira mudança de
 * endereço.
 */

import { useEffect, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { api } from '../lib/api'
import {
  Aviso,
  CabecalhoPagina,
  Campo,
  Carregando,
  ErroBloco,
  Pilula,
  Vidro,
} from '../components/ui'

interface DadosAtualizacao {
  nome: string
  email: string | null
  ddd_telefone: string | null
  telefone: string | null
  ddd_celular: string | null
  celular: string | null
  cep: string | null
  logradouro: string | null
  numero: string | null
  complemento: string | null
  bairro: string | null
  faixa: string
  motivo: string
  dias_sem_interacao: number | null
}

interface Resultado {
  faixa: string
  motivo: string
  endereco_mudou: boolean
  distancias_recalculadas: number
  mensagem: string
}

export function Atualizar() {
  const { token = '' } = useParams()
  const [form, setForm] = useState<Partial<DadosAtualizacao>>({})

  const dados = useQuery({
    queryKey: ['atualizar', token],
    queryFn: () => api.get<DadosAtualizacao>(`/cadastral/atualizar/${token}`),
    enabled: token.length > 8,
    retry: false,
  })

  useEffect(() => {
    if (dados.data) setForm(dados.data)
  }, [dados.data])

  const salvar = useMutation({
    mutationFn: () =>
      api.put<Resultado>(`/cadastral/atualizar/${token}`, {
        email: form.email ?? '',
        ddd_telefone: form.ddd_telefone ?? '',
        telefone: form.telefone ?? '',
        ddd_celular: form.ddd_celular ?? '',
        celular: form.celular ?? '',
        cep: form.cep ?? '',
        logradouro: form.logradouro ?? '',
        numero: form.numero ?? '',
        complemento: form.complemento ?? '',
        bairro: form.bairro ?? '',
      }),
  })

  const temContato = !!(form.email || form.telefone || form.celular)

  if (dados.isLoading)
    return (
      <div className="pagina">
        <Carregando linhas={5} />
      </div>
    )

  if (dados.error)
    return (
      <div className="pagina">
        <Vidro className="painel">
          <Aviso tom="erro" titulo="Link inválido ou expirado">
            Não conseguimos abrir este link de atualização. Se você recebeu um
            lembrete, use o endereço mais recente ou procure a Coordenadoria
            Regional de Educação do seu território.
          </Aviso>
        </Vidro>
      </div>
    )

  return (
    <div className="pagina" style={{ maxWidth: 760 }}>
      <CabecalhoPagina
        sobrancelha="Atualização cadastral"
        titulo="Confirme seus dados de contato"
        descricao="Se uma vaga de creche surgir, o prazo de resposta é curto. Ter telefone e e-mail em dia é o que garante que a gente consiga falar com você a tempo."
      />

      {dados.data && (
        <div style={{ marginBottom: 'var(--e4)' }}>
          <Aviso tom={dados.data.faixa === 'VERDE' ? 'sucesso' : 'alerta'}>
            <strong>{dados.data.nome}</strong> — {dados.data.motivo}.
          </Aviso>
        </div>
      )}

      {salvar.data ? (
        <Vidro className="painel entra">
          <Aviso tom="sucesso" titulo="Dados atualizados">
            {salvar.data.mensagem}
            {salvar.data.endereco_mudou && (
              <>
                {' '}
                Como o endereço mudou, recalculamos a distância de{' '}
                {salvar.data.distancias_recalculadas} opção(ões) da sua inscrição.
              </>
            )}
          </Aviso>
          <div className="linha" style={{ marginTop: 'var(--e4)' }}>
            <span className="texto-pequeno texto-fraco">Situação do cadastro:</span>
            <Pilula tom="verde">{salvar.data.faixa}</Pilula>
          </div>
        </Vidro>
      ) : (
        <Vidro className="painel entra">
          <h3 style={{ marginBottom: 'var(--e4)' }}>Contato</h3>
          <div className="grade-form">
            <Campo rotulo="E-mail">
              <input
                className="entrada"
                type="email"
                value={form.email ?? ''}
                onChange={(e) => setForm({ ...form, email: e.target.value })}
              />
            </Campo>
            <Campo rotulo="DDD + Celular">
              <div className="linha" style={{ gap: 'var(--e2)' }}>
                <input
                  className="entrada"
                  style={{ width: 64 }}
                  maxLength={2}
                  value={form.ddd_celular ?? ''}
                  onChange={(e) =>
                    setForm({ ...form, ddd_celular: e.target.value })
                  }
                />
                <input
                  className="entrada"
                  value={form.celular ?? ''}
                  onChange={(e) => setForm({ ...form, celular: e.target.value })}
                />
              </div>
            </Campo>
            <Campo rotulo="DDD + Telefone">
              <div className="linha" style={{ gap: 'var(--e2)' }}>
                <input
                  className="entrada"
                  style={{ width: 64 }}
                  maxLength={2}
                  value={form.ddd_telefone ?? ''}
                  onChange={(e) =>
                    setForm({ ...form, ddd_telefone: e.target.value })
                  }
                />
                <input
                  className="entrada"
                  value={form.telefone ?? ''}
                  onChange={(e) => setForm({ ...form, telefone: e.target.value })}
                />
              </div>
            </Campo>
          </div>

          <h3 style={{ margin: 'var(--e5) 0 var(--e4)' }}>Endereço</h3>
          <p className="texto-pequeno texto-medio" style={{ marginBottom: 'var(--e3)' }}>
            O endereço define quais creches ficam perto de você e em que ordem
            elas aparecem na inscrição.
          </p>
          <div className="grade-form">
            <Campo rotulo="CEP">
              <input
                className="entrada entrada--mono"
                maxLength={9}
                value={form.cep ?? ''}
                onChange={(e) => setForm({ ...form, cep: e.target.value })}
              />
            </Campo>
            <Campo rotulo="Bairro">
              <input
                className="entrada"
                value={form.bairro ?? ''}
                onChange={(e) => setForm({ ...form, bairro: e.target.value })}
              />
            </Campo>
            <Campo rotulo="Logradouro">
              <input
                className="entrada"
                value={form.logradouro ?? ''}
                onChange={(e) => setForm({ ...form, logradouro: e.target.value })}
              />
            </Campo>
            <Campo rotulo="Número">
              <input
                className="entrada"
                value={form.numero ?? ''}
                onChange={(e) => setForm({ ...form, numero: e.target.value })}
              />
            </Campo>
          </div>

          {!temContato && (
            <div style={{ marginTop: 'var(--e4)' }}>
              <Aviso tom="erro">
                Mantenha ao menos um contato — e-mail, telefone ou celular. Sem
                nenhum deles, não temos como avisar quando a vaga sair.
              </Aviso>
            </div>
          )}

          {salvar.error && (
            <div style={{ marginTop: 'var(--e4)' }}>
              <ErroBloco erro={salvar.error} />
            </div>
          )}

          <div className="linha linha--fim" style={{ marginTop: 'var(--e5)' }}>
            <button
              className="btn btn--primario"
              disabled={!temContato || salvar.isPending}
              onClick={() => salvar.mutate()}
            >
              {salvar.isPending ? 'Salvando…' : 'Salvar meus dados'}
            </button>
          </div>
        </Vidro>
      )}
    </div>
  )
}

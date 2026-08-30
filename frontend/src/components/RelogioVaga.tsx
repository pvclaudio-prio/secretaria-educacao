/**
 * Relógio da Vaga — o elemento-assinatura da plataforma.
 *
 * O briefing aponta que hoje "não há registro de quando uma opção mudou de
 * status; famílias e equipe não sabem há quanto tempo uma vaga 'Selecionada'
 * está aguardando confirmação". Este componente é a materialização desse
 * registro: uma cápsula que mostra o tempo decorrido e uma trilha que drena
 * até o prazo.
 *
 * Aparece nos três lugares onde a pergunta importa — no card do hub, em cada
 * linha do painel da CRE e na consulta da família — porque é a mesma pergunta
 * vista de três lados.
 */

import { useEffect, useState } from 'react'
import './RelogioVaga.css'

export type Semaforo = 'VERDE' | 'AMBAR' | 'VERMELHO'

interface Props {
  /** Instante em que a vaga passou a aguardar resposta. */
  desde: string | null
  /** Prazo final, em data ISO. */
  prazo?: string | null
  /** Dias úteis restantes; negativo significa prazo vencido. */
  diasRestantes?: number | null
  semaforo?: Semaforo
  compacto?: boolean
}

function formatarDecorrido(horas: number): string {
  if (horas < 1) return `${Math.max(1, Math.round(horas * 60))} min`
  if (horas < 48) return `${Math.floor(horas)}h`
  return `${Math.floor(horas / 24)} dias`
}

export function RelogioVaga({
  desde,
  prazo,
  diasRestantes,
  semaforo = 'VERDE',
  compacto = false,
}: Props) {
  // O relógio precisa continuar andando com a tela aberta: a equipe deixa o
  // painel visível durante o expediente inteiro.
  const [agora, setAgora] = useState(() => Date.now())
  useEffect(() => {
    const id = window.setInterval(() => setAgora(Date.now()), 30_000)
    return () => window.clearInterval(id)
  }, [])

  if (!desde) {
    return (
      <span className="relogio relogio--vazio" title="Sem registro de espera">
        <span className="relogio__traco" />
        sem registro
      </span>
    )
  }

  const inicio = new Date(desde).getTime()
  const horas = Math.max(0, (agora - inicio) / 3_600_000)

  // A trilha drena do início da espera até o prazo. Sem prazo definido, usa
  // três dias úteis como referência — o prazo padrão da SME.
  const totalHoras = prazo
    ? Math.max(1, (new Date(prazo).getTime() - inicio) / 3_600_000)
    : 72
  const consumido = Math.min(100, (horas / totalHoras) * 100)
  const vencido = typeof diasRestantes === 'number' && diasRestantes < 0

  const rotuloPrazo = vencido
    ? `vencido há ${Math.abs(diasRestantes!)} ${
        Math.abs(diasRestantes!) === 1 ? 'dia útil' : 'dias úteis'
      }`
    : typeof diasRestantes === 'number'
      ? `${diasRestantes} ${diasRestantes === 1 ? 'dia útil' : 'dias úteis'} restantes`
      : 'sem prazo definido'

  return (
    <span
      className={`relogio relogio--${semaforo.toLowerCase()} ${
        compacto ? 'relogio--compacto' : ''
      }`}
      title={`Aguardando desde ${new Date(desde).toLocaleString('pt-BR')} — ${rotuloPrazo}`}
    >
      <span className="relogio__pulso" aria-hidden="true" />
      <span className="relogio__tempo num">{formatarDecorrido(horas)}</span>
      {!compacto && <span className="relogio__prazo">{rotuloPrazo}</span>}
      <span className="relogio__trilha" aria-hidden="true">
        <span
          className="relogio__preenchido"
          style={{ width: `${consumido}%` }}
        />
      </span>
      <span className="relogio__leitor">
        Aguardando há {formatarDecorrido(horas)}. {rotuloPrazo}.
      </span>
    </span>
  )
}

/** Componentes compartilhados da interface. */

import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from 'react'

export function Vidro({
  children,
  className = '',
  forte = false,
  style,
}: {
  children: ReactNode
  className?: string
  forte?: boolean
  style?: CSSProperties
}) {
  return (
    <div
      className={`vidro ${forte ? 'vidro-forte' : ''} ${className}`}
      style={style}
    >
      {children}
    </div>
  )
}

export function CabecalhoPagina({
  sobrancelha,
  titulo,
  descricao,
  acoes,
}: {
  sobrancelha?: string
  titulo: string
  descricao?: string
  acoes?: ReactNode
}) {
  return (
    <header className="pagina__cabecalho">
      <div>
        {sobrancelha && <div className="sobrancelha">{sobrancelha}</div>}
        <h1>{titulo}</h1>
        {descricao && <p className="pagina__descricao">{descricao}</p>}
      </div>
      {acoes && <div className="linha">{acoes}</div>}
    </header>
  )
}

/**
 * Contador que anima até o valor. A animação existe para dar peso ao número
 * na primeira leitura; ela não se repete a cada re-render.
 */
export function Contador({
  valor,
  duracao = 900,
  sufixo = '',
}: {
  valor: number
  duracao?: number
  sufixo?: string
}) {
  const [exibido, setExibido] = useState(0)
  const anterior = useRef(0)

  useEffect(() => {
    const prefereEstatico = window.matchMedia(
      '(prefers-reduced-motion: reduce)',
    ).matches
    if (prefereEstatico) {
      setExibido(valor)
      anterior.current = valor
      return
    }

    const inicio = performance.now()
    const de = anterior.current
    let quadro = 0
    const passo = (agora: number) => {
      const t = Math.min(1, (agora - inicio) / duracao)
      // Ease-out cúbico: o número desacelera ao chegar, como um contador
      // mecânico assentando.
      const suave = 1 - Math.pow(1 - t, 3)
      setExibido(Math.round(de + (valor - de) * suave))
      if (t < 1) quadro = requestAnimationFrame(passo)
      else anterior.current = valor
    }
    quadro = requestAnimationFrame(passo)
    return () => cancelAnimationFrame(quadro)
  }, [valor, duracao])

  return (
    <span className="num">
      {exibido.toLocaleString('pt-BR')}
      {sufixo}
    </span>
  )
}

export function Estatistica({
  rotulo,
  valor,
  detalhe,
  destaque = false,
  animar = true,
  sufixo = '',
}: {
  rotulo: string
  valor: number | string
  detalhe?: string
  destaque?: boolean
  animar?: boolean
  sufixo?: string
}) {
  return (
    <div className={`estatistica ${destaque ? 'estatistica--destaque' : ''}`}>
      <div className="estatistica__rotulo">{rotulo}</div>
      <div className="estatistica__valor">
        {typeof valor === 'number' && animar ? (
          <Contador valor={valor} sufixo={sufixo} />
        ) : (
          <span className="num">
            {valor}
            {sufixo}
          </span>
        )}
      </div>
      {detalhe && <div className="estatistica__detalhe">{detalhe}</div>}
    </div>
  )
}

export function Pilula({
  children,
  tom = 'neutra',
}: {
  children: ReactNode
  tom?: 'verde' | 'ambar' | 'vermelho' | 'critico' | 'neutra' | 'acento'
}) {
  return <span className={`pilula pilula--${tom}`}>{children}</span>
}

/** Traduz a situação da opção na cor certa. */
export function PilulaSituacao({ situacao }: { situacao: string }) {
  const mapa: Record<string, 'verde' | 'ambar' | 'vermelho' | 'neutra' | 'acento'> =
    {
      Confirmado: 'verde',
      Selecionado: 'acento',
      'Selecionado da lista': 'acento',
      'Lista de espera': 'ambar',
      Ativo: 'neutra',
      Cancelado: 'vermelho',
      'Cancelado na confirmacao': 'vermelho',
      'Cancelado pelo sistema': 'vermelho',
    }
  return <Pilula tom={mapa[situacao] ?? 'neutra'}>{situacao}</Pilula>
}

export function Aviso({
  tom = 'info',
  titulo,
  children,
}: {
  tom?: 'info' | 'alerta' | 'erro' | 'sucesso'
  titulo?: string
  children: ReactNode
}) {
  const icones = { info: 'i', alerta: '!', erro: '×', sucesso: '✓' }
  return (
    <div className={`aviso aviso--${tom}`} role={tom === 'erro' ? 'alert' : undefined}>
      <span className="aviso__icone" aria-hidden="true">
        {icones[tom]}
      </span>
      <div>
        {titulo && <strong>{titulo}</strong>}
        <div>{children}</div>
      </div>
    </div>
  )
}

export function Vazio({
  titulo,
  children,
  acao,
}: {
  titulo: string
  children?: ReactNode
  acao?: ReactNode
}) {
  return (
    <div className="vazio">
      <div className="vazio__titulo">{titulo}</div>
      {children && <p className="texto-pequeno">{children}</p>}
      {acao}
    </div>
  )
}

export function Carregando({ linhas = 4 }: { linhas?: number }) {
  return (
    <div className="pilha" aria-busy="true" aria-live="polite">
      {Array.from({ length: linhas }).map((_, i) => (
        <div
          key={i}
          className="esqueleto"
          style={{ height: i === 0 ? 34 : 20, width: i === 0 ? '42%' : '100%' }}
        />
      ))}
      <span className="relogio__leitor">Carregando dados…</span>
    </div>
  )
}

export function ErroBloco({ erro }: { erro: unknown }) {
  const mensagem =
    erro instanceof Error ? erro.message : 'Não foi possível carregar os dados.'
  return (
    <Aviso tom="erro" titulo="Não deu para carregar">
      {mensagem}
    </Aviso>
  )
}

export function Campo({
  rotulo,
  obrigatorio,
  ajuda,
  erro,
  children,
}: {
  rotulo: string
  obrigatorio?: boolean
  ajuda?: string
  erro?: string
  children: ReactNode
}) {
  return (
    <label className="campo">
      <span className="campo__rotulo">
        {rotulo}
        {obrigatorio && <span className="campo__obrigatorio">*</span>}
      </span>
      {children}
      {erro ? (
        <span className="campo__erro">{erro}</span>
      ) : ajuda ? (
        <span className="campo__ajuda">{ajuda}</span>
      ) : null}
    </label>
  )
}

export function Modal({
  aberto,
  titulo,
  aoFechar,
  children,
  largura = 720,
}: {
  aberto: boolean
  titulo: string
  aoFechar: () => void
  children: ReactNode
  largura?: number
}) {
  useEffect(() => {
    if (!aberto) return
    const aoTeclar = (e: KeyboardEvent) => {
      if (e.key === 'Escape') aoFechar()
    }
    document.addEventListener('keydown', aoTeclar)
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', aoTeclar)
      document.body.style.overflow = ''
    }
  }, [aberto, aoFechar])

  if (!aberto) return null
  return (
    <div className="modal-fundo" onClick={aoFechar} role="presentation">
      <div
        className="modal vidro vidro-forte"
        style={{ maxWidth: largura }}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label={titulo}
      >
        <div className="modal__cabecalho">
          <h3>{titulo}</h3>
          <button
            className="btn btn--fantasma btn--pequeno"
            onClick={aoFechar}
            aria-label="Fechar"
          >
            Fechar
          </button>
        </div>
        <div className="modal__corpo">{children}</div>
      </div>
    </div>
  )
}

export function Abas({
  abas,
  ativa,
  aoTrocar,
}: {
  abas: { chave: string; rotulo: string; contagem?: number }[]
  ativa: string
  aoTrocar: (chave: string) => void
}) {
  return (
    <div className="abas" role="tablist">
      {abas.map((aba) => (
        <button
          key={aba.chave}
          role="tab"
          aria-selected={ativa === aba.chave}
          className={`aba ${ativa === aba.chave ? 'aba--ativa' : ''}`}
          onClick={() => aoTrocar(aba.chave)}
        >
          {aba.rotulo}
          {aba.contagem !== undefined && (
            <span className="aba__contagem num">{aba.contagem}</span>
          )}
        </button>
      ))}
    </div>
  )
}

export function Barra({
  valor,
  total,
  tom = 'acento',
}: {
  valor: number
  total: number
  tom?: 'acento' | 'verde' | 'ambar' | 'vermelho'
}) {
  const pct = total > 0 ? Math.min(100, (valor / total) * 100) : 0
  return (
    <div
      className="barra"
      role="progressbar"
      aria-valuenow={valor}
      aria-valuemax={total}
      aria-label={`${valor} de ${total}`}
    >
      <div className={`barra__preenchida barra__preenchida--${tom}`} style={{ width: `${pct}%` }} />
    </div>
  )
}

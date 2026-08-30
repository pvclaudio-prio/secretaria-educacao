import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { NavLink, Route, Routes } from 'react-router-dom'
import { Hub } from './pages/Hub'
import { Unidades } from './pages/Unidades'
import { Inscricao } from './pages/Inscricao'
import { Classificacao } from './pages/Classificacao'
import { Painel } from './pages/Painel'
import { Analise } from './pages/Analise'
import { Cadastral } from './pages/Cadastral'
import { Consulta } from './pages/Consulta'
import { Atualizar } from './pages/Atualizar'

const cliente = new QueryClient({
  defaultOptions: {
    queries: {
      // Os painéis operacionais são consultados o dia inteiro; 30 s de frescor
      // evita refazer consultas pesadas a cada troca de aba.
      staleTime: 30_000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
})

const NAVEGACAO = [
  { rota: '/', rotulo: 'Hub', exato: true },
  { rota: '/unidades', rotulo: 'Unidades' },
  { rota: '/inscricao', rotulo: 'Inscrição' },
  { rota: '/classificacao', rotulo: 'Classificação' },
  { rota: '/painel', rotulo: 'Painel da CRE' },
  { rota: '/analise', rotulo: 'Análise' },
  { rota: '/cadastral', rotulo: 'Cadastral' },
  { rota: '/consulta', rotulo: 'Consulta' },
]

function Cabecalho() {
  return (
    <header className="cabecalho">
      <span className="cabecalho__placa">
        <img
          src="/logo-rj-header.png"
          alt="Prefeitura do Rio de Janeiro — Educação"
          className="cabecalho__logo"
        />
      </span>
      <div className="cabecalho__divisor" aria-hidden="true" />
      <div>
        <div className="cabecalho__titulo">Inscrição Creche</div>
        <div className="cabecalho__subtitulo">Retaguarda SME</div>
      </div>
      <nav className="cabecalho__nav" aria-label="Aplicações">
        {NAVEGACAO.map((item) => (
          <NavLink
            key={item.rota}
            to={item.rota}
            end={item.exato}
            className={({ isActive }) =>
              `cabecalho__link ${isActive ? 'cabecalho__link--ativo' : ''}`
            }
          >
            {item.rotulo}
          </NavLink>
        ))}
      </nav>
    </header>
  )
}

export default function App() {
  return (
    <QueryClientProvider client={cliente}>
      <div className="atmosfera" aria-hidden="true">
        <div className="malha" />
      </div>
      <Cabecalho />
      <main>
        <Routes>
          <Route path="/" element={<Hub />} />
          <Route path="/unidades" element={<Unidades />} />
          <Route path="/inscricao" element={<Inscricao />} />
          <Route path="/classificacao" element={<Classificacao />} />
          <Route path="/painel" element={<Painel />} />
          <Route path="/analise" element={<Analise />} />
          <Route path="/cadastral" element={<Cadastral />} />
          <Route path="/consulta" element={<Consulta />} />
          <Route path="/atualizar/:token" element={<Atualizar />} />
        </Routes>
      </main>
    </QueryClientProvider>
  )
}

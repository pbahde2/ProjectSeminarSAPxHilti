import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api, type Case, type Config, type DatasetInfo, type Tool } from './api'
import { RoleTag } from './components/ui'
import RunView from './views/RunView'
import CompareView from './views/CompareView'
import ExperimentsView from './views/ExperimentsView'
import MockSystemView from './views/MockSystemView'

export type ViewKey = 'run' | 'compare' | 'experiments' | 'mock'

const VIEWS: { key: ViewKey; label: string; hint: string }[] = [
  { key: 'run', label: 'Run a case', hint: 'One case, one knowledge configuration, step by step' },
  { key: 'compare', label: 'Compare knowledge', hint: 'The same case under the four configurations' },
  { key: 'experiments', label: 'Experiments & logs', hint: 'Batch runs, recorded traces and event log export' },
  { key: 'mock', label: 'Mock system & tools', hint: 'Tool documentation and manual calls' },
]

interface Route {
  view: ViewKey
  args: string[]
}

function parseHash(): Route {
  const [view, ...args] = window.location.hash.replace(/^#\/?/, '').split('/').map(decodeURIComponent)
  return VIEWS.some((v) => v.key === view) ? { view: view as ViewKey, args } : { view: 'run', args: [] }
}

interface AppData {
  config: Config | null
  tools: Tool[]
  cases: Case[]
  datasets: DatasetInfo[]
  refreshDatasets: () => void
  go: (view: ViewKey, ...args: string[]) => void
}

const AppContext = createContext<AppData | null>(null)

export function useApp(): AppData {
  const value = useContext(AppContext)
  if (!value) throw new Error('useApp outside App')
  return value
}

export default function App() {
  const [route, setRoute] = useState<Route>(parseHash)
  const [config, setConfig] = useState<Config | null>(null)
  const [tools, setTools] = useState<Tool[]>([])
  const [cases, setCases] = useState<Case[]>([])
  const [datasets, setDatasets] = useState<DatasetInfo[]>([])
  const [error, setError] = useState<string | null>(null)

  const refreshDatasets = useCallback(() => {
    api.get<DatasetInfo[]>('/api/datasets').then(setDatasets).catch(() => {})
  }, [])

  useEffect(() => {
    Promise.all([
      api.get<Config>('/api/config'),
      api.get<Tool[]>('/api/tools'),
      api.get<Case[]>('/api/cases'),
    ])
      .then(([c, t, cs]) => {
        setConfig(c)
        setTools(t)
        setCases(cs)
      })
      .catch((e: Error) =>
        setError(`Cannot reach the backend: ${e.message}. Start it with python -m repair_agent.server`),
      )
    refreshDatasets()
  }, [refreshDatasets])

  useEffect(() => {
    const sync = () => setRoute(parseHash())
    window.addEventListener('hashchange', sync)
    return () => window.removeEventListener('hashchange', sync)
  }, [])

  const go = useCallback((view: ViewKey, ...args: string[]) => {
    window.location.hash = '/' + [view, ...args].map(encodeURIComponent).join('/')
  }, [])

  return (
    <AppContext.Provider value={{ config, tools, cases, datasets, refreshDatasets, go }}>
      <header className="app-header">
        <div className="brand">
          <span className="logo">RO</span>
          <div>
            <h1>Repair Order Agent Lab</h1>
            <p>Single LLM agent · mocked SAP S/4HANA · process knowledge experiments</p>
          </div>
        </div>
        <nav className="tabs">
          {VIEWS.map((v) => (
            <a key={v.key} href={`#/${v.key}`} className={route.view === v.key ? 'active' : ''} title={v.hint}>
              {v.label}
            </a>
          ))}
        </nav>
      </header>
      <div className="principle">
        <span>
          <RoleTag role="can" /> Tools define what the agent can do
        </span>
        <span>
          <RoleTag role="should" /> Process knowledge defines what it should do
        </span>
        <span>
          <RoleTag role="will" /> The agent decides what it will do
        </span>
        <span>
          <RoleTag role="actually" /> Event logs record what it actually did
        </span>
      </div>
      <main className="app-main">
        {error && <div className="note note-bad">{error}</div>}
        {route.view === 'run' && <RunView />}
        {route.view === 'compare' && <CompareView />}
        {route.view === 'experiments' && (
          <ExperimentsView experimentId={route.args[0]} runId={route.args[1]} />
        )}
        {route.view === 'mock' && <MockSystemView />}
      </main>
    </AppContext.Provider>
  )
}

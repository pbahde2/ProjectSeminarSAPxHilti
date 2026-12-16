import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import {
  ShellBar,
  ShellBarItem,
  SideNavigation,
  SideNavigationGroup,
  SideNavigationItem,
  Tag,
} from '@ui5/webcomponents-react'
import { api, type DatasetInfo, type Filters } from './api'
import FilterPanel from './components/FilterPanel'
import Overview from './views/Overview'
import ProcessExplorer from './views/ProcessExplorer'
import VariantExplorer from './views/VariantExplorer'
import Conformance from './views/Conformance'
import Compare from './views/Compare'
import Traces from './views/Traces'
import Runner from './views/Runner'
import MockSap from './views/MockSap'

export type ViewKey =
  | 'overview'
  | 'explorer'
  | 'variants'
  | 'conformance'
  | 'compare'
  | 'traces'
  | 'runner'
  | 'sap'

interface DatasetState {
  datasets: DatasetInfo[]
  dataset: DatasetInfo | null
  datasetId: string
  setDatasetId: (id: string) => void
  options: Record<string, string[]>
  filters: Filters
  setFilters: (filters: Filters) => void
  refresh: () => void
  version: number
  navigate: (view: ViewKey, extra?: { runId?: string; filters?: Filters }) => void
  focusRun: string | null
}

const DatasetContext = createContext<DatasetState | null>(null)

export function useDataset(): DatasetState {
  const value = useContext(DatasetContext)
  if (!value) throw new Error('DatasetContext missing')
  return value
}

const MINING_VIEWS: ViewKey[] = ['overview', 'explorer', 'variants', 'conformance', 'compare', 'traces']
const ALL_VIEWS: ViewKey[] = [...MINING_VIEWS, 'runner', 'sap']

function viewFromHash(): ViewKey {
  const key = window.location.hash.replace(/^#\/?/, '') as ViewKey
  return ALL_VIEWS.includes(key) ? key : 'overview'
}

export default function App() {
  const [view, setView] = useState<ViewKey>(viewFromHash)
  const [datasets, setDatasets] = useState<DatasetInfo[]>([])
  const [datasetId, setDatasetId] = useState<string>('')
  const [options, setOptions] = useState<Record<string, string[]>>({})
  const [filters, setFilters] = useState<Filters>({})
  const [version, setVersion] = useState(0)
  const [focusRun, setFocusRun] = useState<string | null>(null)

  const refresh = useCallback(() => {
    api.get<DatasetInfo[]>('/api/datasets').then((list) => {
      setDatasets(list)
      setVersion((v) => v + 1)
      setDatasetId((current) => {
        const wanted = current || new URLSearchParams(window.location.search).get('dataset') || ''
        return list.some((d) => d.id === wanted) ? wanted : list[0]?.id || ''
      })
    })
  }, [])

  useEffect(refresh, [refresh])

  useEffect(() => {
    const sync = () => setView(viewFromHash())
    window.addEventListener('hashchange', sync)
    return () => window.removeEventListener('hashchange', sync)
  }, [])

  useEffect(() => {
    if (!datasetId) return
    setFilters({})
    api
      .get<{ options: Record<string, string[]> }>(`/api/datasets/${encodeURIComponent(datasetId)}`)
      .then((d) => setOptions(d.options))
  }, [datasetId, version])

  const navigate = useCallback((next: ViewKey, extra?: { runId?: string; filters?: Filters }) => {
    if (extra?.filters) setFilters(extra.filters)
    setFocusRun(extra?.runId ?? null)
    setView(next)
    if (window.location.hash !== '#/' + next) window.history.pushState(null, '', '#/' + next)
  }, [])

  const dataset = datasets.find((d) => d.id === datasetId) || null
  const state = useMemo<DatasetState>(
    () => ({
      datasets,
      dataset,
      datasetId,
      setDatasetId,
      options,
      filters,
      setFilters,
      refresh,
      version,
      navigate,
      focusRun,
    }),
    [datasets, dataset, datasetId, options, filters, refresh, version, navigate, focusRun],
  )

  return (
    <DatasetContext.Provider value={state}>
      <div className="app">
        <ShellBar
          primaryTitle="Repair Order Lab"
          secondaryTitle="Mock SAP S/4HANA · Agentic Process Intelligence"
          logo={<span className="logo-mark">RO</span>}
        >
          <ShellBarItem icon="refresh" text="Reload datasets" onClick={refresh} />
        </ShellBar>
        <div className="body">
          <SideNavigation
            className="nav"
            onSelectionChange={(e) => {
              const key = (e.detail.item as HTMLElement).dataset.key as ViewKey
              if (key) navigate(key)
            }}
          >
            <SideNavigationGroup text="Process Intelligence" expanded>
              <SideNavigationItem text="Dashboard" icon="kpi-corporate-performance" data-key="overview" selected={view === 'overview'} />
              <SideNavigationItem text="Process Explorer" icon="add-process" data-key="explorer" selected={view === 'explorer'} />
              <SideNavigationItem text="Variant Explorer" icon="list" data-key="variants" selected={view === 'variants'} />
              <SideNavigationItem text="Conformance" icon="decision" data-key="conformance" selected={view === 'conformance'} />
              <SideNavigationItem text="Compare Segments" icon="compare" data-key="compare" selected={view === 'compare'} />
              <SideNavigationItem text="Agent Traces" icon="history" data-key="traces" selected={view === 'traces'} />
            </SideNavigationGroup>
            <SideNavigationGroup text="Experiment" expanded>
              <SideNavigationItem text="Experiment Runner" icon="lab" data-key="runner" selected={view === 'runner'} />
              <SideNavigationItem text="Mock S/4HANA" icon="it-system" data-key="sap" selected={view === 'sap'} />
            </SideNavigationGroup>
          </SideNavigation>
          <main className="content">
            {MINING_VIEWS.includes(view) && <FilterPanel />}
            {MINING_VIEWS.includes(view) && !datasetId && (
              <div className="empty">
                No dataset yet. Run an experiment in the <b>Experiment Runner</b>.
              </div>
            )}
            {MINING_VIEWS.includes(view) && dataset?.synthetic && (
              <div className="banner warn">
                <Tag design="Critical">synthetic</Tag> This dataset was produced by a scripted test model,
                not by a language model. Use it to test the pipeline only.
              </div>
            )}
            {datasetId && view === 'overview' && <Overview />}
            {datasetId && view === 'explorer' && <ProcessExplorer />}
            {datasetId && view === 'variants' && <VariantExplorer />}
            {datasetId && view === 'conformance' && <Conformance />}
            {datasetId && view === 'compare' && <Compare />}
            {datasetId && view === 'traces' && <Traces />}
            {view === 'runner' && <Runner />}
            {view === 'sap' && <MockSap />}
          </main>
        </div>
      </div>
    </DatasetContext.Provider>
  )
}

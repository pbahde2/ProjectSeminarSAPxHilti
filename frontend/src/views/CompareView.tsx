import { Fragment, useEffect, useMemo, useState } from 'react'
import { api, caseSummary, knowledgeLabel, type RunRow } from '../api'
import { useApp } from '../App'
import { CasePicker, defaultModel, ModelPicker, ToolSetPicker } from '../components/Pickers'
import { Badge, Empty, ErrorNote, ExportMenu, Field, Panel, Segmented, Spinner, StatusBadge } from '../components/ui'
import { useJob, type LiveRun } from '../useJob'

/** One execution reduced to what the comparison needs. */
interface Execution {
  run_id: string | null
  knowledge: string
  repetition: number
  status: string | null
  /** Successful activities in order (business labels). */
  activities: string[]
  /** All tool attempts in order, including failed ones. */
  attempts: { label: string; tool: string; ok: boolean; error?: string | null }[]
}

function fromLive(run: LiveRun): Execution {
  const attempts = run.steps
    .filter((s) => s.span === 'TOOL')
    .map((s) => ({ label: s.activity ?? s.name, tool: s.name, ok: s.status === 'ok', error: s.error }))
  return {
    run_id: run.run_id,
    knowledge: run.knowledge,
    repetition: run.repetition,
    status: run.finished?.status ?? null,
    activities: attempts.filter((a) => a.ok).map((a) => a.label),
    attempts,
  }
}

function fromRow(row: RunRow): Execution {
  return {
    run_id: row.run_id,
    knowledge: row.knowledge,
    repetition: row.repetition,
    status: row.status,
    activities: row.activities,
    attempts: row.activities.map((label) => ({ label, tool: '', ok: true })),
  }
}

/** Activity × configuration matrix: in which position each configuration executed an activity. */
function SelectionMatrix({ columns, executions }: { columns: string[]; executions: Execution[] }) {
  const activities: string[] = []
  for (const e of executions) for (const a of e.activities) if (!activities.includes(a)) activities.push(a)
  if (!activities.length) return <Empty>No activity was executed yet.</Empty>
  const byColumn = (k: string) => executions.filter((e) => e.knowledge === k)
  return (
    <table className="table matrix">
      <thead>
        <tr>
          <th>Activity</th>
          {columns.map((k) => (
            <th key={k}>{knowledgeLabel(k)}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {activities.map((activity) => {
          const cells = columns.map((k) => {
            const runs = byColumn(k)
            const positions = runs.map((e) =>
              e.activities.flatMap((a, i) => (a === activity ? [i + 1] : [])),
            )
            const executed = positions.filter((p) => p.length).length
            return { k, runs: runs.length, executed, positions }
          })
          const counts = new Set(cells.map((c) => (c.runs ? c.executed / c.runs : -1)))
          return (
            <tr key={activity} className={counts.size > 1 ? 'row-differs' : ''}>
              <td>{activity}</td>
              {cells.map((c) => (
                <td key={c.k} className={c.executed ? 'cell-yes' : 'cell-no'}>
                  {c.runs === 0 ? (
                    ''
                  ) : c.executed === 0 ? (
                    '–'
                  ) : (
                    <>
                      <span title="Position in the executed sequence">
                        {c.positions.map((p) => (p.length ? p.join('+') : '–')).join(' · ')}
                      </span>
                      {c.runs > 1 && (
                        <span className="muted small">
                          {' '}
                          ({c.executed}/{c.runs})
                        </span>
                      )}
                    </>
                  )}
                </td>
              ))}
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

function SequenceColumn({
  knowledge,
  executions,
  live,
  onOpen,
}: {
  knowledge: string
  executions: Execution[]
  live: boolean
  onOpen?: (runId: string) => void
}) {
  return (
    <div className="seq-col">
      <h3>{knowledgeLabel(knowledge)}</h3>
      {!executions.length && (live ? <Spinner label="waiting…" /> : <p className="muted small">No run.</p>)}
      {executions.map((e) => (
        <div key={`${e.run_id}-${e.repetition}`} className="seq-run">
          <div className="row gap-s small">
            <span className="muted">Run {e.repetition}</span>
            {e.status ? <StatusBadge status={e.status} /> : <Spinner />}
            <span className="spacer" />
            {e.run_id && e.status && onOpen && (
              <a href="#" onClick={(ev) => (ev.preventDefault(), onOpen(e.run_id!))}>
                trace
              </a>
            )}
          </div>
          <ol className="seq">
            {e.attempts.map((a, i) => (
              <li key={i} className={a.ok ? '' : 'seq-error'} title={a.error ?? a.tool}>
                {a.label}
              </li>
            ))}
            {!e.attempts.length && e.status && <li className="seq-empty">no tool called</li>}
          </ol>
        </div>
      ))}
    </div>
  )
}

export default function CompareView() {
  const { config, cases, datasets, refreshDatasets, go } = useApp()
  const [source, setSource] = useState<'new' | 'existing'>('new')
  const [caseId, setCaseId] = useState('')
  const [model, setModel] = useState('')
  const [repeat, setRepeat] = useState(1)
  const [toolSet, setToolSet] = useState('')
  const [selected, setSelected] = useState<string[]>([])
  const [datasetId, setDatasetId] = useState('')
  const [rows, setRows] = useState<RunRow[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const job = useJob(() => refreshDatasets())

  useEffect(() => {
    if (!caseId && cases.length) setCaseId(cases[0].case_id)
  }, [cases, caseId])
  useEffect(() => {
    if (config && !model) {
      setModel(defaultModel(config))
      setSelected(config.main_knowledge)
      setToolSet(config.default_tool_set)
    }
  }, [config, model])

  const usable = datasets.filter((d) => d.root === 'runs' || d.schema === 'v2')
  useEffect(() => {
    if (source === 'existing' && !datasetId && usable.length) setDatasetId(usable[0].id)
  }, [source, datasetId, usable])

  useEffect(() => {
    if (source !== 'existing' || !datasetId || !caseId) return
    setRows(null)
    setError(null)
    api
      .post<RunRow[]>(`/api/datasets/${encodeURIComponent(datasetId)}/runs`, { filters: { case_id: [caseId] } })
      .then(setRows)
      .catch((e: Error) => setError(e.message))
  }, [source, datasetId, caseId])

  const running = job.state.status === 'running' || job.state.status === 'starting'
  const executions: Execution[] = useMemo(
    () => (source === 'new' ? job.state.runs.map(fromLive) : (rows ?? []).map(fromRow)),
    [source, job.state.runs, rows],
  )
  const columns =
    source === 'new'
      ? selected
      : Array.from(new Set((rows ?? []).map((r) => r.knowledge))).sort(
          (a, b) => (config?.knowledge.indexOf(a) ?? 0) - (config?.knowledge.indexOf(b) ?? 0),
        )
  const models = Array.from(new Set((rows ?? []).map((r) => r.model)))
  const currentCase = cases.find((c) => c.case_id === caseId)
  const exportId = source === 'new' ? job.state.experimentId : datasetId

  const toggle = (k: string) =>
    setSelected((s) => (s.includes(k) ? s.filter((x) => x !== k) : config!.knowledge.filter((x) => x === k || s.includes(x))))

  return (
    <div className="view">
      <div className="toolbar panel">
        <Field label="Source">
          <Segmented
            value={source}
            onChange={setSource}
            options={[
              { value: 'new', label: 'Run now' },
              { value: 'existing', label: 'From an experiment' },
            ]}
          />
        </Field>
        <CasePicker cases={cases} value={caseId} onChange={setCaseId} />
        {source === 'new' ? (
          <>
            <ModelPicker config={config} value={model} onChange={setModel} />
            <ToolSetPicker config={config} value={toolSet} onChange={setToolSet} />
            <Field label="Repetitions">
              <input type="number" min={1} max={10} value={repeat} onChange={(e) => setRepeat(Math.max(1, +e.target.value))} />
            </Field>
            <Field label="Knowledge configurations">
              <div className="row gap-s wrap">
                {config?.knowledge.map((k) => (
                  <label key={k} className="check">
                    <input type="checkbox" checked={selected.includes(k)} onChange={() => toggle(k)} />
                    {knowledgeLabel(k)}
                  </label>
                ))}
              </div>
            </Field>
            <div className="toolbar-actions">
              {running ? (
                <button className="btn" onClick={job.stop}>
                  Stop
                </button>
              ) : (
                <button
                  className="btn btn-primary"
                  disabled={!selected.length || !model}
                  onClick={() =>
                    job.start({
                      cases: [caseId],
                      knowledge: selected,
                      models: [model],
                      repeat,
                      tool_set: toolSet,
                      name: `compare-${caseId}`,
                    })
                  }
                >
                  ▶ Run {selected.length * repeat} executions
                </button>
              )}
            </div>
          </>
        ) : (
          <Field label="Experiment">
            <select value={datasetId} onChange={(e) => setDatasetId(e.target.value)}>
              {usable.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.id} {d.synthetic ? '(synthetic)' : ''}
                </option>
              ))}
            </select>
          </Field>
        )}
      </div>

      {(job.state.error || error) && <ErrorNote>{job.state.error ?? error}</ErrorNote>}
      {source === 'existing' && models.length > 1 && (
        <div className="note">This experiment contains several models ({models.join(', ')}). Runs of all models are shown together.</div>
      )}

      <Panel
        role="actually"
        title="Which activities each configuration executed"
        subtitle={
          <>
            {currentCase && `${caseId} · ${caseSummary(currentCase)}. `}
            Numbers are positions in the executed sequence (one per run). Highlighted rows differ between
            configurations. No reference model is applied here.
          </>
        }
        actions={exportId && executions.some((e) => e.status) ? <ExportMenu datasetId={exportId} filters={{ case_id: [caseId] }} label="Export" /> : null}
      >
        {source === 'existing' && rows === null && !error ? (
          <Spinner label="Loading runs…" />
        ) : (
          <SelectionMatrix columns={columns} executions={executions} />
        )}
      </Panel>

      <Panel role="will" title="Sequences side by side" subtitle="Every tool attempt in the order the agent made it. Red attempts were rejected by the mock system.">
        {!columns.length ? (
          <Empty>Select at least one knowledge configuration.</Empty>
        ) : (
          <div className="seq-grid" style={{ gridTemplateColumns: `repeat(${columns.length}, minmax(180px, 1fr))` }}>
            {columns.map((k) => (
              <Fragment key={k}>
                <SequenceColumn
                  knowledge={k}
                  executions={executions.filter((e) => e.knowledge === k)}
                  live={running}
                  onOpen={exportId ? (runId) => go('experiments', exportId, runId) : undefined}
                />
              </Fragment>
            ))}
          </div>
        )}
        {source === 'existing' && rows && !rows.length && <Badge tone="warn">This experiment has no run for {caseId}.</Badge>}
      </Panel>
    </div>
  )
}

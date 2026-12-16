import { useEffect, useMemo, useState } from 'react'
import {
  api,
  caseSummary,
  fmtMs,
  knowledgeLabel,
  toolSetLabel,
  toolsOf,
  type DatasetInfo,
  type RunDetail,
  type RunRow,
} from '../api'
import { useApp } from '../App'
import { AgentInputs, inputsFromMessages } from '../components/AgentInputs'
import { defaultModel, ModelPicker, ToolSetPicker } from '../components/Pickers'
import { DocumentFlow, EventLogTable, type LogRow } from '../components/Results'
import { Timeline } from '../components/Timeline'
import {
  Badge,
  Code,
  Disclosure,
  Empty,
  ErrorNote,
  ExportMenu,
  Field,
  Panel,
  Spinner,
  StatusBadge,
} from '../components/ui'
import { useJob } from '../useJob'

interface DatasetDetail {
  meta: Record<string, unknown> & {
    task?: string
    instructions?: string
    cases?: string[]
    repeat?: number
    max_turns?: number
    synthetic?: boolean
    synthetic_timestamps?: boolean
    description?: string
  }
  options: Record<string, string[]>
  runs: number
}

const date = (iso?: string | null) => (iso ? new Date(iso).toLocaleString() : '')

// --- Batch experiment form ------------------------------------------------------------------

function NewExperiment({ onDone }: { onDone: (id: string) => void }) {
  const { config, cases, refreshDatasets } = useApp()
  const [caseIds, setCaseIds] = useState<string[]>([])
  const [knowledge, setKnowledge] = useState<string[]>([])
  const [models, setModels] = useState<string[]>([])
  const [draft, setDraft] = useState('')
  const [repeat, setRepeat] = useState(3)
  const [maxTurns, setMaxTurns] = useState(20)
  const [toolSet, setToolSet] = useState('')
  const [name, setName] = useState('')
  const job = useJob(() => refreshDatasets())

  useEffect(() => {
    if (config && !draft) {
      setDraft(defaultModel(config))
      setKnowledge(config.main_knowledge)
      setToolSet(config.default_tool_set)
    }
  }, [config, draft])
  useEffect(() => {
    if (cases.length && !caseIds.length) setCaseIds(cases.map((c) => c.case_id))
  }, [cases, caseIds.length])

  const modelList = models.length ? models : draft ? [draft] : []
  const total = caseIds.length * knowledge.length * modelList.length * repeat
  const running = job.state.status === 'running' || job.state.status === 'starting'
  const toggle = (list: string[], set: (v: string[]) => void, value: string, order: string[]) =>
    set(list.includes(value) ? list.filter((v) => v !== value) : order.filter((v) => v === value || list.includes(v)))

  return (
    <div className="stack">
      <Panel title="New batch experiment" subtitle="Every combination of case × knowledge × model × repetition runs in a fresh context. Results are appended to runs/.">
        <div className="form-grid">
          <Field label={`Cases (${caseIds.length}/${cases.length})`}>
            <div className="case-grid">
              {cases.map((c) => (
                <label key={c.case_id} className="check" title={caseSummary(c)}>
                  <input
                    type="checkbox"
                    checked={caseIds.includes(c.case_id)}
                    onChange={() => toggle(caseIds, setCaseIds, c.case_id, cases.map((x) => x.case_id))}
                  />
                  {c.case_id.replace('REPAIR-', '')}
                  <span className="muted small">
                    {c.order_type === 'component' ? 'C' : 'S'}
                    {c.packaging_required ? '+P' : ''}
                  </span>
                </label>
              ))}
            </div>
            <span className="field-hint">S = standard, C = component order, +P = packaging required</span>
          </Field>
          <Field label="Knowledge configurations">
            <div className="stack-s">
              {config?.knowledge.map((k) => (
                <label key={k} className="check">
                  <input
                    type="checkbox"
                    checked={knowledge.includes(k)}
                    onChange={() => toggle(knowledge, setKnowledge, k, config.knowledge)}
                  />
                  {knowledgeLabel(k)}
                </label>
              ))}
            </div>
          </Field>
          <div className="stack-s">
            <ToolSetPicker config={config} value={toolSet} onChange={setToolSet} />
            <ModelPicker config={config} value={draft} onChange={setDraft} />
            <button
              className="btn btn-ghost"
              disabled={!draft || models.includes(draft)}
              onClick={() => setModels((m) => [...m, draft])}
            >
              + Add another model
            </button>
            {models.length > 0 && (
              <div className="row gap-s wrap">
                {models.map((m) => (
                  <Badge key={m}>
                    {m}{' '}
                    <button className="link" onClick={() => setModels((list) => list.filter((x) => x !== m))}>
                      ×
                    </button>
                  </Badge>
                ))}
              </div>
            )}
            <div className="row gap-s">
              <Field label="Repetitions">
                <input type="number" min={1} max={50} value={repeat} onChange={(e) => setRepeat(Math.max(1, +e.target.value))} />
              </Field>
              <Field label="Max. LLM turns">
                <input type="number" min={1} max={60} value={maxTurns} onChange={(e) => setMaxTurns(Math.max(1, +e.target.value))} />
              </Field>
            </div>
            <Field label="Name (optional)">
              <input value={name} placeholder="e.g. haiku-all-cases" onChange={(e) => setName(e.target.value)} />
            </Field>
          </div>
        </div>
        <div className="row gap-s">
          {running ? (
            <button className="btn" onClick={job.stop}>
              Stop after the current run
            </button>
          ) : (
            <button
              className="btn btn-primary"
              disabled={!total}
              onClick={() =>
                job.start({
                  cases: caseIds,
                  knowledge,
                  models: modelList,
                  repeat,
                  max_turns: maxTurns,
                  tool_set: toolSet,
                  name: name || undefined,
                })
              }
            >
              ▶ Start {total} executions
            </button>
          )}
          {job.state.experimentId && !running && (
            <button className="btn btn-ghost" onClick={() => onDone(job.state.experimentId!)}>
              Open experiment →
            </button>
          )}
        </div>
        {job.state.error && <ErrorNote>{job.state.error}</ErrorNote>}
      </Panel>

      {job.state.status !== 'idle' && (
        <Panel
          role="will"
          title="Progress"
          subtitle={`${job.state.done} of ${job.state.total} executions · ${job.state.status}`}
        >
          <progress value={job.state.done} max={job.state.total || 1} />
          <table className="table">
            <tbody>
              {[...job.state.runs].reverse().map((r) => (
                <tr key={r.key}>
                  <td>{r.case_id}</td>
                  <td>{knowledgeLabel(r.knowledge)}</td>
                  <td className="small">{r.model}</td>
                  <td>#{r.repetition}</td>
                  <td>{r.finished ? <StatusBadge status={r.finished.status} /> : <Spinner />}</td>
                  <td className="small">
                    {r.steps
                      .filter((s) => s.span === 'TOOL')
                      .map((s) => s.activity)
                      .join(' → ')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      )}
    </div>
  )
}

// --- Experiment detail ----------------------------------------------------------------------

function ExperimentDetail({ info }: { info: DatasetInfo }) {
  const { go } = useApp()
  const [detail, setDetail] = useState<DatasetDetail | null>(null)
  const [rows, setRows] = useState<RunRow[] | null>(null)
  const [filters, setFilters] = useState<Record<string, string>>({})
  const [error, setError] = useState<string | null>(null)
  const id = encodeURIComponent(info.id)

  useEffect(() => {
    setDetail(null)
    setFilters({})
    api.get<DatasetDetail>(`/api/datasets/${id}`).then(setDetail).catch((e: Error) => setError(e.message))
  }, [id])

  const active = useMemo(
    () => Object.fromEntries(Object.entries(filters).filter(([, v]) => v).map(([k, v]) => [k, [v]])),
    [filters],
  )
  useEffect(() => {
    setRows(null)
    api
      .post<RunRow[]>(`/api/datasets/${id}/runs`, { filters: active })
      .then(setRows)
      .catch((e: Error) => setError(e.message))
  }, [id, active])

  const meta = detail?.meta
  const filterKeys: [string, string][] = [
    ['knowledge', 'Knowledge'],
    ['case_id', 'Case'],
    ['model', 'Model'],
    ['status', 'Status'],
  ]

  return (
    <div className="stack">
      <Panel
        title={info.name || info.id}
        subtitle={
          <>
            <code>{info.root}/{info.id}</code> · {date(info.created_at)} · {info.runs_finished ?? detail?.runs ?? '?'}
            {info.runs_planned ? ` of ${info.runs_planned}` : ''} runs
          </>
        }
        actions={<ExportMenu datasetId={info.id} filters={active} label={Object.keys(active).length ? 'Export filtered' : 'Export all'} />}
      >
        <div className="row gap-s wrap">
          {info.synthetic && <Badge tone="warn">synthetic: scripted test model</Badge>}
          {info.synthetic_timestamps && <Badge tone="warn">imported v1 results: order only, no timestamps or traces</Badge>}
          <StatusBadge status={info.status} />
          {info.models.map((m) => (
            <Badge key={`${m.model}${m.effort}`}>
              {m.model}
              {m.effort ? `@${m.effort}` : ''}
            </Badge>
          ))}
          {info.knowledge.map((k) => (
            <Badge key={k} tone="info">
              {knowledgeLabel(k)}
            </Badge>
          ))}
          <Badge tone={info.tool_set === 'core' ? undefined : 'info'}>{toolSetLabel(info.tool_set)}</Badge>
          {meta?.repeat && <Badge>{meta.repeat}× repeated</Badge>}
        </div>
        {meta?.description && <p className="small muted">{meta.description}</p>}
        {(meta?.instructions !== undefined || meta?.task) && (
          <Disclosure summary="Prompts used in this experiment">
            <h4>Generic instructions</h4>
            <Code max={160}>{meta?.instructions || '(none)'}</Code>
            <h4>Task</h4>
            <Code max={200}>{meta?.task ?? ''}</Code>
          </Disclosure>
        )}
      </Panel>

      <Panel
        role="actually"
        title="Runs"
        subtitle="One row per execution. Click a run to replay its trace."
        actions={
          detail && (
            <div className="row gap-s wrap">
              {filterKeys.map(([key, label]) =>
                (detail.options[key]?.length ?? 0) > 1 ? (
                  <select
                    key={key}
                    value={filters[key] ?? ''}
                    onChange={(e) => setFilters((f) => ({ ...f, [key]: e.target.value }))}
                    aria-label={label}
                  >
                    <option value="">{label}: all</option>
                    {detail.options[key].map((v) => (
                      <option key={v} value={v}>
                        {key === 'knowledge' ? knowledgeLabel(v) : v}
                      </option>
                    ))}
                  </select>
                ) : null,
              )}
            </div>
          )
        }
      >
        {error && <ErrorNote>{error}</ErrorNote>}
        {!rows ? (
          <Spinner label="Loading runs…" />
        ) : !rows.length ? (
          <Empty>No runs.</Empty>
        ) : (
          <div className="table-scroll">
            <table className="table runs">
              <thead>
                <tr>
                  <th>Case</th>
                  <th>Knowledge</th>
                  <th>Model</th>
                  <th>#</th>
                  <th>Status</th>
                  <th>Executed activities</th>
                  <th>Turns</th>
                  <th>Tokens</th>
                  <th>Tool errors</th>
                  <th>Duration</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.run_id} className="clickable" onClick={() => go('experiments', info.id, r.run_id)}>
                    <td>{r.case_id}</td>
                    <td>{knowledgeLabel(r.knowledge)}</td>
                    <td className="small">
                      {r.model}
                      {r.effort && r.effort !== 'default' ? `@${r.effort}` : ''}
                    </td>
                    <td>{r.repetition}</td>
                    <td>
                      <StatusBadge status={r.status} />
                    </td>
                    <td className="small">{r.activities.join(' → ') || <span className="muted">none</span>}</td>
                    <td>{r.llm_turns ?? '–'}</td>
                    <td>{r.tokens ? r.tokens.toLocaleString() : '–'}</td>
                    <td>{r.tool_errors ?? '–'}</td>
                    <td className="small">{fmtMs(r.duration_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  )
}

// --- Run replay -----------------------------------------------------------------------------

function RunReplay({ info, runId }: { info: DatasetInfo; runId: string }) {
  const { config, tools, go } = useApp()
  const [detail, setDetail] = useState<RunDetail | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setDetail(null)
    api
      .get<RunDetail>(`/api/datasets/${encodeURIComponent(info.id)}/runs/${encodeURIComponent(runId)}`)
      .then(setDetail)
      .catch((e: Error) => setError(e.message))
  }, [info.id, runId])

  if (error) return <ErrorNote>{error}</ErrorNote>
  if (!detail) return <Spinner label="Loading trace…" />
  const run = detail.run
  const rows: LogRow[] = detail.events.map((e) => ({
    index: +e.event_index,
    activity: e.activity,
    tool: e.tool,
    status: e.status,
    started_at: e.started_at,
    duration_ms: e.duration_ms ? +e.duration_ms : null,
    error: e.error,
  }))
  const hasTrace = detail.messages.length > 0

  return (
    <div className="stack">
      <div className="row gap-s wrap">
        <button className="btn btn-ghost" onClick={() => go('experiments', info.id)}>
          ← {info.name || info.id}
        </button>
        <strong>
          {run.case_id} · {knowledgeLabel(run.knowledge)} · {run.model} · run {run.repetition}
        </strong>
        <StatusBadge status={run.status} />
        <span className="muted small">
          <code>{run.run_id}</code>
        </span>
        {detail.mlflow_trace_id && <Badge title="MLflow trace ID">MLflow {detail.mlflow_trace_id}</Badge>}
        <span className="spacer" />
        <ExportMenu datasetId={info.id} filters={{ run_id: [run.run_id] }} label="Export this run" />
      </div>
      {!hasTrace && (
        <div className="note">
          No trace was recorded for this run (imported v1 result). Only the executed activities are available.
        </div>
      )}
      <div className="grid-run">
        <Panel title="What the agent received" subtitle="Reconstructed from the recorded messages">
          {hasTrace ? (
            <AgentInputs
              input={inputsFromMessages(detail.messages)}
              knowledgeKey={run.knowledge}
              tools={toolsOf(tools, config, info.tool_set)}
              config={config}
              note="Tool documentation is shown as it is now in repair_agent/tools.py."
            />
          ) : (
            <Empty>Not recorded.</Empty>
          )}
        </Panel>
        <Panel role="will" title="Agent execution" subtitle={`${run.llm_turns ?? '?'} LLM turns · ${fmtMs(run.duration_ms)}`}>
          {hasTrace ? (
            <Timeline steps={detail.steps} status={run.status} answer={detail.answer} error={detail.error} />
          ) : (
            <Empty>Not recorded.</Empty>
          )}
        </Panel>
        <div className="stack">
          <Panel role="actually" title="Event log" subtitle="Business activities as recorded">
            <EventLogTable rows={rows} />
          </Panel>
          <Panel role="actually" title="Mock system documents">
            {hasTrace ? <DocumentFlow documents={detail.documents} /> : <Empty>Not recorded.</Empty>}
          </Panel>
        </div>
      </div>
    </div>
  )
}

// --- Page -----------------------------------------------------------------------------------

export default function ExperimentsView({ experimentId, runId }: { experimentId?: string; runId?: string }) {
  const { datasets, go } = useApp()
  const creating = experimentId === 'new'
  const selected = datasets.find((d) => d.id === experimentId)

  return (
    <div className="grid-experiments">
      <aside className="panel experiment-list">
        <button className={`btn ${creating ? 'btn-primary' : ''}`} onClick={() => go('experiments', 'new')}>
          + New batch experiment
        </button>
        <h3>Recorded experiments</h3>
        {!datasets.length && <p className="muted small">None yet.</p>}
        <ul>
          {datasets.map((d) => (
            <li key={d.id}>
              <a href={`#/experiments/${encodeURIComponent(d.id)}`} className={d.id === experimentId ? 'active' : ''}>
                <span className="exp-name">{d.name || d.id}</span>
                <span className="exp-meta">
                  {date(d.created_at)} · {d.runs_finished ?? '?'} runs
                  {d.synthetic && ' · synthetic'}
                  {d.synthetic_timestamps && ' · v1 import'}
                </span>
              </a>
            </li>
          ))}
        </ul>
      </aside>
      <section>
        {creating ? (
          <NewExperiment onDone={(id) => go('experiments', id)} />
        ) : selected && runId ? (
          <RunReplay info={selected} runId={runId} />
        ) : selected ? (
          <ExperimentDetail info={selected} />
        ) : experimentId ? (
          <Spinner label="Loading…" />
        ) : (
          <Empty>Select an experiment on the left, or start a new batch experiment.</Empty>
        )}
      </section>
    </div>
  )
}

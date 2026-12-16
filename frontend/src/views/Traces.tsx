import { useEffect, useMemo, useState } from 'react'
import { AnalyticalTable, Tag } from '@ui5/webcomponents-react'
import { useDataset } from '../App'
import { fmtMs, KNOWLEDGE_LABELS, type CaseData, type RunRow, type SapDocument } from '../api'
import { Chevrons, Loading, Section } from '../components/Common'
import DocumentFlow from '../components/DocumentFlow'
import { useGet, usePost } from '../hooks'

interface Span {
  kind: 'AGENT' | 'LLM' | 'TOOL'
  name: string
  status: string
  started_at: string
  duration_ms: number
  turn?: number
  inputs?: unknown
  outputs?: Record<string, unknown> & { content?: unknown; tool_calls?: { name: string; args: unknown }[] }
  usage?: { input_tokens?: number; output_tokens?: number }
  error?: string
  rejection?: string
  activity_id?: string
}

interface RunDetail {
  run: RunRow & {
    checks: Record<string, boolean | null>
    deviations: { type: string; label: string; before_label?: string }[]
    expected: string[]
    activities: string[]
    model_fitness: number
  }
  labels: Record<string, string>
  trace: { spans: Span[]; documents?: SapDocument[]; error?: string } | null
  case: CaseData | null
}

function text(content: unknown): string {
  if (typeof content === 'string') return content
  if (Array.isArray(content))
    return content
      .map((c) => (typeof c === 'string' ? c : (c as { text?: string; thinking?: string }).text || (c as { thinking?: string }).thinking || ''))
      .filter(Boolean)
      .join('\n')
  return ''
}

export default function Traces() {
  const { datasetId, filters, version, focusRun, dataset } = useDataset()
  const { data: runs, error, loading } = usePost<RunRow[]>(`/api/datasets/${encodeURIComponent(datasetId)}/runs`, { filters }, version)
  const [selected, setSelected] = useState<string | null>(focusRun)
  useEffect(() => {
    if (runs?.length && (!selected || !runs.some((r) => r.run_id === selected))) setSelected(runs[0].run_id)
  }, [runs, selected])
  const { data: detail } = useGet<RunDetail>(selected ? `/api/datasets/${encodeURIComponent(datasetId)}/runs/${selected}` : null, version)

  const columns = useMemo(
    () => [
      { Header: 'Case', accessor: 'case_id', width: 110 },
      { Header: 'Knowledge', accessor: 'knowledge', width: 120, Cell: ({ value }: { value: string }) => KNOWLEDGE_LABELS[value] || value },
      { Header: 'Model', accessor: 'model', width: 190 },
      { Header: 'Effort', accessor: 'effort', width: 80 },
      { Header: 'Rep', accessor: 'repetition', width: 55 },
      {
        Header: 'O1',
        accessor: 'conformant',
        width: 60,
        Cell: ({ value }: { value: boolean }) => <Tag design={value ? 'Positive' : 'Negative'}>{value ? 'yes' : 'no'}</Tag>,
      },
      { Header: 'Fitness', accessor: 'fitness', width: 75 },
      { Header: 'Failed checks', accessor: (r: RunRow) => r.failed_checks.join(' '), id: 'failed', width: 150 },
      { Header: 'Status', accessor: 'status', width: 150 },
      { Header: 'Turns', accessor: 'llm_turns', width: 60 },
    ],
    [],
  )

  return (
    <div className="view traces">
      <Loading loading={loading && !runs} error={error} />
      {runs && (
        <Section title={`${runs.length} runs`} subtitle="Click a run to inspect its trace, document flow and conformance.">
          <AnalyticalTable
            data={runs}
            columns={columns as never}
            visibleRows={8}
            filterable
            sortable
            markNavigatedRow={(row) => (row.original as RunRow).run_id === selected}
            onRowClick={(e) => setSelected((e.detail.row.original as RunRow).run_id)}
          />
        </Section>
      )}
      {detail && <RunView detail={detail} legacy={dataset?.schema === 'v1'} />}
    </div>
  )
}

function RunView({ detail, legacy }: { detail: RunDetail; legacy: boolean }) {
  const { run, trace } = detail
  const label = (a: string) => detail.labels[a] || a
  const expected = run.expected.map(label)
  const actual = run.activities.map(label)
  const spans = trace?.spans.filter((s) => s.kind !== 'AGENT') || []

  return (
    <>
      <Section
        title={`${run.case_id} · ${KNOWLEDGE_LABELS[run.knowledge] || run.knowledge} · ${run.model}${run.effort !== 'default' ? ' @' + run.effort : ''} · repetition ${run.repetition}`}
        subtitle={`Run ${run.run_id} · ${run.status} · fitness ${run.fitness} (best model path ${run.model_fitness})`}
      >
        <div className="run-compare">
          <div>
            <h4>Required by the model for this case</h4>
            <Chevrons items={expected} />
          </div>
          <div>
            <h4>Executed by the agent</h4>
            <Chevrons
              items={actual}
              highlight={(i) => {
                const a = run.activities[i]
                if (!run.expected.includes(a)) return 'bad'
                return run.activities.indexOf(a) === i ? 'good' : 'warn'
              }}
            />
          </div>
        </div>
        <div className="check-chips">
          {Object.entries(run.checks).map(([key, value]) => (
            <Tag key={key} design={value === null ? 'Neutral' : value ? 'Positive' : 'Negative'} title={value === null ? 'not applicable' : ''}>
              {key} {value === null ? '–' : value ? '✓' : '✗'}
            </Tag>
          ))}
        </div>
        {run.deviations.length > 0 && (
          <ul className="deviation-list">
            {run.deviations.map((d, i) => (
              <li key={i}>
                <b>{d.type}</b>: {d.label}
                {d.before_label && <> before {d.before_label}</>}
              </li>
            ))}
          </ul>
        )}
      </Section>
      {legacy && <div className="banner warn">Imported v1 run: no trace, tool arguments or documents were recorded in the first experiment.</div>}
      {trace && (
        <div className="two-col wide-left">
          <Section title="Agent trace" subtitle="LLM turns and tool calls in execution order (MLflow-style span view).">
            {trace.error && <div className="banner bad">{trace.error}</div>}
            <ol className="timeline">
              {spans.map((span, i) => (
                <TraceItem key={i} span={span} />
              ))}
            </ol>
          </Section>
          <div>
            <Section title="Document flow (mock S/4HANA)" subtitle="Documents created in this run and the numbers they reference.">
              <DocumentFlow documents={trace.documents || []} />
            </Section>
            {detail.case && (
              <Section title="Case data">
                <pre className="json">{JSON.stringify(detail.case, null, 2)}</pre>
              </Section>
            )}
          </div>
        </div>
      )}
    </>
  )
}

function TraceItem({ span }: { span: Span }) {
  const [open, setOpen] = useState(false)
  if (span.kind === 'LLM') {
    const outputs = span.outputs || {}
    const calls = outputs.tool_calls || []
    const message = text(outputs.content)
    return (
      <li className={`tl-item llm ${span.status}`}>
        <div className="tl-head" onClick={() => setOpen(!open)}>
          <span className="tl-kind">LLM turn {span.turn}</span>
          <span>{span.rejection ? 'parallel calls rejected' : calls.length ? `requests ${calls.map((c) => c.name).join(', ')}` : 'final answer'}</span>
          <span className="muted">
            {fmtMs(span.duration_ms)}
            {span.usage ? ` · ${span.usage.input_tokens ?? 0}→${span.usage.output_tokens ?? 0} tok` : ''}
          </span>
        </div>
        {message && <div className="tl-text">{message}</div>}
        {span.error && <div className="tl-error">{span.error}</div>}
        {open && <pre className="json">{JSON.stringify(calls.length ? calls : outputs, null, 2)}</pre>}
      </li>
    )
  }
  return (
    <li className={`tl-item tool ${span.status}`}>
      <div className="tl-head" onClick={() => setOpen(!open)}>
        <span className="tl-kind">{span.status === 'ok' ? 'Tool' : 'Tool error'}</span>
        <span>
          <b>{span.name}</b>
          {span.activity_id && <span className="muted"> → {span.activity_id}</span>}
        </span>
        <span className="muted">{fmtMs(span.duration_ms)}</span>
      </div>
      {span.error && <div className="tl-error">{span.error.slice(0, 400)}</div>}
      {open ? (
        <div className="io">
          <div>
            <h5>Input</h5>
            <pre className="json">{JSON.stringify(span.inputs, null, 2)}</pre>
          </div>
          <div>
            <h5>Output</h5>
            <pre className="json">{JSON.stringify(span.outputs ?? null, null, 2)}</pre>
          </div>
        </div>
      ) : (
        <div className="tl-text mono small">{JSON.stringify(span.outputs ?? span.inputs)}</div>
      )}
    </li>
  )
}

import { Tag } from '@ui5/webcomponents-react'
import { useDataset } from '../App'
import { fmtMs, KNOWLEDGE_LABELS, pct, type Overview as OverviewData } from '../api'
import { ExportMenu, Kpi, Loading, RateCell, Section } from '../components/Common'
import { usePost } from '../hooks'

const GROUPS: Record<string, string> = {
  O1: 'Overall conformance',
  P1: 'Packaging order gateway',
  C1: 'Component order gateway',
  D1: 'Data flow (v2 logs)',
}

export default function Overview() {
  const { datasetId, filters, version, navigate } = useDataset()
  const { data, error, loading } = usePost<OverviewData>(
    `/api/datasets/${encodeURIComponent(datasetId)}/overview`,
    { filters },
    version,
  )
  if (!data) return <Loading loading={loading} error={error} />
  const k = data.kpis
  const configs = data.matrix[0] ? Object.keys(data.matrix[0].values) : []

  return (
    <div className="view">
      <Loading loading={loading} error={error} />
      <div className="kpis">
        <Kpi label="Agent runs (cases)" value={k.cases} />
        <Kpi
          label="Complete conformance (O1)"
          value={pct(k.conformance_rate)}
          tone={(k.conformance_rate ?? 0) >= 90 ? 'good' : (k.conformance_rate ?? 0) >= 60 ? 'warn' : 'bad'}
        />
        <Kpi label="Avg. fitness" value={k.avg_fitness?.toFixed(3) ?? '–'} hint="1 − alignment cost / worst cost, against the path the case requires" />
        <Kpi label="Variants" value={k.variants ?? '–'} />
        <Kpi label="Avg. activities / run" value={k.avg_activities ?? '–'} />
        <Kpi label="Avg. LLM turns" value={k.avg_llm_turns ?? '–'} />
        <Kpi label="Avg. tokens / run" value={k.avg_tokens ? Math.round(k.avg_tokens).toLocaleString() : '–'} />
        <Kpi label="Avg. run duration" value={data.synthetic_timestamps ? 'n/a' : fmtMs(k.avg_duration_ms)} />
        <Kpi label="Runs with tool errors" value={pct(k.runs_with_tool_errors)} tone={(k.runs_with_tool_errors ?? 0) > 0 ? 'warn' : undefined} />
      </div>

      <Section
        title="Conformance checks by knowledge configuration"
        subtitle="Workbook checks (AgenticExcecutionConformanceChecks.xlsx) plus data-flow checks D1–D3. Cells: pass rate and passed/applicable runs."
        actions={<ExportMenu dataset={datasetId} filters={filters} />}
      >
        <table className="matrix">
          <thead>
            <tr>
              <th>ID</th>
              <th>Check</th>
              {configs.map((c) => (
                <th key={c}>
                  <a onClick={() => navigate('explorer', { filters: { ...filters, knowledge: [c] } })}>{KNOWLEDGE_LABELS[c] || c}</a>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.matrix.flatMap((row) => [
              GROUPS[row.id] ? (
                <tr key={`g-${row.id}`} className="group-row">
                  <td colSpan={2 + configs.length}>{GROUPS[row.id]}</td>
                </tr>
              ) : null,
              <tr key={row.id}>
                <td className="mono">{row.id}</td>
                <td>{row.title}</td>
                {configs.map((c) => (
                  <RateCell key={c} value={row.values[c]} />
                ))}
              </tr>,
            ])}
          </tbody>
        </table>
      </Section>

      <div className="two-col">
        <Section title="Deviations" subtitle="Against the BPMN path the case attributes require (Signavio-style categories).">
          <table className="grid-table">
            <thead>
              <tr>
                <th>Type</th>
                <th>Activity</th>
                <th className="num">Runs</th>
                <th className="num">Share</th>
              </tr>
            </thead>
            <tbody>
              {data.deviations.slice(0, 15).map((d, i) => (
                <tr key={i}>
                  <td>
                    <Tag design={d.type === 'Incorrect order' ? 'Critical' : d.type === 'Skipped activity' ? 'Negative' : d.type === 'Wrong branch' ? 'Negative' : 'Information'}>
                      {d.type}
                    </Tag>
                  </td>
                  <td>
                    {d.activity}
                    {d.before && <span className="muted"> before {d.before}</span>}
                  </td>
                  <td className="num">{d.cases}</td>
                  <td className="num">{d.share}%</td>
                </tr>
              ))}
              {!data.deviations.length && (
                <tr>
                  <td colSpan={4} className="muted">
                    No deviations in the selection.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </Section>
        <Section title="Run status" subtitle="How the agent loop ended.">
          <div className="status-bars">
            {Object.entries(k.status || {}).map(([status, count]) => (
              <div key={status} className="status-bar">
                <span>{status}</span>
                <div className="bar">
                  <div style={{ width: `${(100 * count) / k.cases}%` }} className={`fill ${status}`} />
                </div>
                <b>{count}</b>
              </div>
            ))}
          </div>
          {data.overlay.outside_model.length > 0 && (
            <>
              <h4>Activities outside the reference model</h4>
              {data.overlay.outside_model.map((a) => (
                <div key={a.activity} className="status-bar">
                  <span>{a.label}</span>
                  <b>{a.executions}×</b>
                </div>
              ))}
            </>
          )}
        </Section>
      </div>
    </div>
  )
}

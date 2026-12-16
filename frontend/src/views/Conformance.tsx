import { Tag } from '@ui5/webcomponents-react'
import { useDataset } from '../App'
import { pct, type Overview } from '../api'
import BpmnOverlay from '../components/BpmnOverlay'
import { ExportMenu, Kpi, Loading, Section } from '../components/Common'
import { useGet, usePost } from '../hooks'

const DEVIATION_HELP: Record<string, string> = {
  'Skipped activity': 'A required activity was not executed.',
  'Wrong branch': 'An activity of the other gateway branch was executed (wrong decision).',
  'Undesired activity': 'An activity outside the reference model was executed (extra tool).',
  'Repeated activity': 'A required activity was executed more than once.',
  'Incorrect order': 'Two required activities were executed in the wrong order.',
}

export default function Conformance() {
  const { datasetId, filters, version } = useDataset()
  const { data, error, loading } = usePost<Overview>(`/api/datasets/${encodeURIComponent(datasetId)}/overview`, { filters }, version)
  const { data: xml } = useGet<string>('/api/bpmn')
  if (!data) return <Loading loading={loading} error={error} />
  const k = data.kpis
  const conformant = Math.round(((k.conformance_rate ?? 0) * k.cases) / 100)
  const byType = data.deviations.reduce<Record<string, number>>((acc, d) => ({ ...acc, [d.type]: (acc[d.type] || 0) + d.cases }), {})

  return (
    <div className="view">
      <div className="kpis">
        <Kpi label="Conformant runs" value={`${conformant} / ${k.cases}`} tone={conformant === k.cases ? 'good' : 'warn'} />
        <Kpi label="Conformance rate" value={pct(k.conformance_rate)} />
        <Kpi label="Avg. fitness" value={k.avg_fitness?.toFixed(3) ?? '–'} hint="Alignment-based, against the case's required path" />
        {Object.entries(byType).map(([type, count]) => (
          <Kpi key={type} label={type} value={count} hint={DEVIATION_HELP[type]} tone="bad" />
        ))}
      </div>
      <Section
        title="Reference model with conformance overlay"
        subtitle="knowledge/model.bpmn (Signavio export). Per task: executions, runs executed / runs requiring it, skipped and wrong-branch counts. Per gateway: decision checks."
        actions={<ExportMenu dataset={datasetId} filters={filters} />}
      >
        {xml && <BpmnOverlay xml={xml} overlay={data.overlay} cases={k.cases} />}
        <div className="legend">
          <span className="lg ok" /> no deviations <span className="lg warn" /> some deviations <span className="lg bad" /> more than 20% of the required runs deviate
        </div>
      </Section>
      <Section title="Deviation details" subtitle="Each run is aligned with the path that its case attributes (packaging required, component order) select in the model.">
        <table className="grid-table">
          <thead>
            <tr>
              <th>Deviation</th>
              <th>Activity</th>
              <th className="num">Runs</th>
              <th className="num">Occurrences</th>
              <th className="num">Share of runs</th>
            </tr>
          </thead>
          <tbody>
            {data.deviations.map((d, i) => (
              <tr key={i}>
                <td>
                  <Tag design={d.type === 'Incorrect order' || d.type === 'Repeated activity' ? 'Critical' : 'Negative'}>{d.type}</Tag>
                </td>
                <td>
                  {d.activity}
                  {d.before && <span className="muted"> executed before {d.before}</span>}
                </td>
                <td className="num">{d.cases}</td>
                <td className="num">{d.occurrences}</td>
                <td className="num">{d.share}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>
    </div>
  )
}

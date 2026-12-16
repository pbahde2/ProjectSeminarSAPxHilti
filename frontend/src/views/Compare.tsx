import { useEffect, useState } from 'react'
import { Label, MultiComboBox, MultiComboBoxItem, Option, Select } from '@ui5/webcomponents-react'
import { useDataset } from '../App'
import { fmtMs, KNOWLEDGE_LABELS, pct, type Deviation, type Kpis, type Variant } from '../api'
import { Chevrons, Loading, rateColor, Section } from '../components/Common'
import { usePost } from '../hooks'

interface Segment {
  name: string
  kpis: Kpis
  variants: Variant[]
  deviations: Deviation[]
}

const DIMENSIONS: Record<string, string> = {
  knowledge: 'Knowledge configuration',
  model: 'Model',
  effort: 'Effort',
  packaging_required: 'Packaging required',
  component_order: 'Component order',
}

const ROWS: { key: keyof Kpis; label: string; format: (v: never) => string }[] = [
  { key: 'cases', label: 'Runs', format: (v: number) => String(v) },
  { key: 'conformance_rate', label: 'Complete conformance (O1)', format: (v: number) => pct(v) },
  { key: 'avg_fitness', label: 'Avg. fitness', format: (v: number) => (v ?? 0).toFixed(3) },
  { key: 'variants', label: 'Variants', format: (v: number) => String(v) },
  { key: 'avg_activities', label: 'Avg. activities', format: (v: number) => String(v) },
  { key: 'avg_llm_turns', label: 'Avg. LLM turns', format: (v: number) => (v === null ? '–' : String(v)) },
  { key: 'avg_tokens', label: 'Avg. tokens', format: (v: number) => (v ? Math.round(v).toLocaleString() : '–') },
  { key: 'median_duration_ms', label: 'Median run duration', format: (v: number) => fmtMs(v) },
  { key: 'runs_with_tool_errors', label: 'Runs with tool errors', format: (v: number) => pct(v) },
]

export default function Compare() {
  const { datasetId, filters, options, version } = useDataset()
  const [dimension, setDimension] = useState('knowledge')
  const [values, setValues] = useState<string[]>([])

  useEffect(() => {
    setValues((options[dimension] || []).slice(0, 4))
  }, [dimension, options])

  const segments = values.map((value) => ({
    name: dimension === 'knowledge' ? KNOWLEDGE_LABELS[value] || value : `${DIMENSIONS[dimension]}: ${value}`,
    filters: { ...filters, [dimension]: [value] },
  }))
  const { data, error, loading } = usePost<Segment[]>(
    segments.length ? `/api/datasets/${encodeURIComponent(datasetId)}/compare` : null,
    segments,
    version,
  )
  const checkKeys = data?.[0]?.kpis.checks ? Object.keys(data[0].kpis.checks) : []

  return (
    <div className="view">
      <div className="toolbar">
        <div className="tool-group">
          <Label>Compare by</Label>
          <Select onChange={(e) => setDimension(e.detail.selectedOption?.getAttribute('data-key') || 'knowledge')}>
            {Object.entries(DIMENSIONS)
              .filter(([key]) => (options[key] || []).length > 1)
              .map(([key, label]) => (
                <Option key={key} data-key={key} selected={key === dimension}>
                  {label}
                </Option>
              ))}
          </Select>
        </div>
        <div className="tool-group wide">
          <Label>Segments</Label>
          <MultiComboBox
            onSelectionChange={(e) => setValues(e.detail.items.map((i) => (i as HTMLElement).dataset.value || ''))}
          >
            {(options[dimension] || []).map((v) => (
              <MultiComboBoxItem key={v} data-value={v} text={dimension === 'knowledge' ? KNOWLEDGE_LABELS[v] || v : v} selected={values.includes(v)} />
            ))}
          </MultiComboBox>
        </div>
      </div>
      <Loading loading={loading && !data} error={error} />
      {data && (
        <>
          <Section title="Key figures" subtitle="Same filters for every segment, only the compared dimension differs.">
            <table className="matrix compare">
              <thead>
                <tr>
                  <th>Metric</th>
                  {data.map((s) => (
                    <th key={s.name}>{s.name}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {ROWS.map((row) => (
                  <tr key={row.key}>
                    <td>{row.label}</td>
                    {data.map((s) => (
                      <td key={s.name} className="num">
                        {row.format(s.kpis[row.key] as never)}
                      </td>
                    ))}
                  </tr>
                ))}
                {checkKeys.map((key) => (
                  <tr key={key}>
                    <td>
                      <span className="mono">{key}</span> {data[0].kpis.checks![key].title}
                    </td>
                    {data.map((s) => {
                      const c = s.kpis.checks?.[key]
                      return (
                        <td key={s.name} className="rate" style={{ background: rateColor(c?.rate ?? null) }}>
                          {c && c.rate !== null ? (
                            <>
                              <b>{c.rate}%</b>
                              <small>
                                {c.passed}/{c.applicable}
                              </small>
                            </>
                          ) : (
                            '–'
                          )}
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
          <div className="segment-cols" style={{ gridTemplateColumns: `repeat(${data.length}, minmax(0, 1fr))` }}>
            {data.map((s) => (
              <Section key={s.name} title={s.name} subtitle="Top variants and deviations">
                {s.variants.slice(0, 5).map((v) => (
                  <div key={v.id} className="segment-variant">
                    <div className="share-bar">
                      <div style={{ width: `${v.share}%` }} className={v.conformant === v.count ? 'good' : 'bad'} />
                      <span>
                        {v.count} runs ({v.share}%)
                      </span>
                    </div>
                    <Chevrons items={v.activities} />
                  </div>
                ))}
                <ul className="deviation-list">
                  {s.deviations.slice(0, 6).map((d, i) => (
                    <li key={i}>
                      <b>{d.type}</b> {d.activity} <span className="muted">({d.share}%)</span>
                    </li>
                  ))}
                  {!s.deviations.length && <li className="muted">No deviations</li>}
                </ul>
              </Section>
            ))}
          </div>
        </>
      )}
    </div>
  )
}

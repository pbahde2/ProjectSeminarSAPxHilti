import { Fragment, useState } from 'react'
import { Button, Tag } from '@ui5/webcomponents-react'
import { useDataset } from '../App'
import { fmtMs, KNOWLEDGE_LABELS, type Variant } from '../api'
import { Chevrons, ExportMenu, Loading, Section } from '../components/Common'
import { usePost } from '../hooks'

export default function VariantExplorer() {
  const { datasetId, filters, version, navigate } = useDataset()
  const { data, error, loading } = usePost<Variant[]>(`/api/datasets/${encodeURIComponent(datasetId)}/variants`, { filters }, version)
  const [open, setOpen] = useState<string | null>(null)
  if (!data) return <Loading loading={loading} error={error} />
  const total = data.reduce((sum, v) => sum + v.count, 0)
  let cumulative = 0

  return (
    <div className="view">
      <Section
        title={`${data.length} variants in ${total} runs`}
        subtitle="A variant is a distinct sequence of executed business activities. Green: every run of the variant conforms for its case type."
        actions={<ExportMenu dataset={datasetId} filters={filters} />}
      >
        <table className="grid-table variants">
          <thead>
            <tr>
              <th>#</th>
              <th>Runs</th>
              <th>Cum.</th>
              <th>Conformance</th>
              <th>Activity sequence</th>
              <th>Knowledge</th>
              <th>Avg. duration</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.map((v, i) => {
              cumulative += v.share
              const state = v.conformant === v.count ? 'good' : v.conformant === 0 ? 'bad' : 'warn'
              return (
                <Fragment key={v.id}>
                  <tr className={`variant-row ${open === v.id ? 'open' : ''}`} onClick={() => setOpen(open === v.id ? null : v.id)}>
                    <td className="mono">{i + 1}</td>
                    <td>
                      <div className="share-bar">
                        <div style={{ width: `${v.share}%` }} />
                        <span>
                          {v.count} ({v.share}%)
                        </span>
                      </div>
                    </td>
                    <td className="num muted">{cumulative.toFixed(0)}%</td>
                    <td>
                      <Tag design={state === 'good' ? 'Positive' : state === 'bad' ? 'Negative' : 'Critical'}>
                        {v.conformant}/{v.count}
                      </Tag>
                    </td>
                    <td>
                      <Chevrons items={v.activities} />
                    </td>
                    <td>
                      {Object.entries(v.knowledge).map(([k, c]) => (
                        <Tag key={k} className="mini-tag">
                          {KNOWLEDGE_LABELS[k] || k}: {c}
                        </Tag>
                      ))}
                    </td>
                    <td className="num">{fmtMs(v.avg_duration_ms)}</td>
                    <td>
                      <Button
                        design="Transparent"
                        icon="filter"
                        tooltip="Show runs of this variant"
                        onClick={(e) => {
                          e.stopPropagation()
                          navigate('traces', { filters: { ...filters, variant: [v.id] } })
                        }}
                      />
                    </td>
                  </tr>
                  {open === v.id && (
                    <tr key={`${v.id}-detail`} className="variant-detail">
                      <td colSpan={8}>
                        <b>Case types:</b>{' '}
                        {Object.entries(v.case_types).map(([t, c]) => (
                          <Tag key={t} className="mini-tag">
                            {t}: {c}
                          </Tag>
                        ))}{' '}
                        <b>Avg. fitness:</b> {v.avg_fitness}
                        <ol className="sequence-list">
                          {v.activities.map((a, j) => (
                            <li key={j}>{a}</li>
                          ))}
                        </ol>
                      </td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      </Section>
    </div>
  )
}

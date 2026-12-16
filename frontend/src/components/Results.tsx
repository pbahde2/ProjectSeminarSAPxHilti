import { fmtMs, type Json, type MockDocument, type Step } from '../api'
import { Badge, Disclosure, Empty, KeyValues, StatusBadge } from './ui'

const REFERENCE_LABELS: Record<string, string> = {
  notification_id: 'AMS notification',
  repair_order_id: 'repair order',
  packaging_order_id: 'packaging order',
  delivery_note_id: 'delivery note',
}

/** Documents the mock system created in this run, with the references between them. */
export function DocumentFlow({ documents }: { documents: MockDocument[] }) {
  if (!documents.length) return <Empty>No documents created.</Empty>
  return (
    <ol className="docflow">
      {documents.map((doc) => {
        const refFields = new Set(doc.references.map((r) => r.field))
        const details = Object.fromEntries(Object.entries(doc.inputs).filter(([k]) => !refFields.has(k)))
        return (
          <li key={doc.number} className="doc">
            <div className="doc-head">
              <strong>{doc.label}</strong>
              <code>{doc.number}</code>
            </div>
            {doc.references.map((ref) => (
              <div key={ref.field} className="doc-ref">
                ↳ {REFERENCE_LABELS[ref.field] ?? ref.field} <code>{ref.number}</code>{' '}
                {!ref.exists ? (
                  <Badge tone="bad" title="No document with this number was created in this run">
                    unknown number
                  </Badge>
                ) : !ref.type_matches ? (
                  <Badge tone="warn" title="The number belongs to a different document type">
                    is a {REFERENCE_LABELS[ref.target_type ?? ''] ?? ref.target_type}
                  </Badge>
                ) : (
                  <Badge tone="ok">exists</Badge>
                )}
              </div>
            ))}
            <Disclosure summary="Data">
              <KeyValues value={details as Json} />
            </Disclosure>
          </li>
        )
      })}
    </ol>
  )
}

export interface LogRow {
  index: number
  activity: string
  tool: string
  status: string
  started_at?: string
  duration_ms: number | null
  inputs?: Json | string
  error?: string | null
}

export function rowsFromSteps(steps: Step[]): LogRow[] {
  return steps
    .filter((s) => s.span === 'TOOL')
    .map((s, i) => ({
      index: i + 1,
      activity: s.activity ?? s.name,
      tool: s.name,
      status: s.status ?? '',
      started_at: s.started_at,
      duration_ms: s.duration_ms,
      inputs: s.inputs,
      error: s.error,
    }))
}

const time = (iso?: string) => (iso ? iso.slice(11, 23) : '')

/** Business-level event log of one run: what the agent actually executed. */
export function EventLogTable({ rows }: { rows: LogRow[] }) {
  if (!rows.length) return <Empty>No tool was called.</Empty>
  return (
    <div className="table-scroll">
      <table className="table eventlog">
        <thead>
          <tr>
            <th>#</th>
            <th>Activity · tool called</th>
            <th>Status</th>
            <th>Duration</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={r.index}
              className={r.status === 'ok' ? '' : 'row-error'}
              title={[r.started_at && `Started ${time(r.started_at)} UTC`, r.error].filter(Boolean).join('\n')}
            >
              <td>{r.index}</td>
              <td>
                <div>{r.activity}</div>
                <code className="muted small">{r.tool}</code>
              </td>
              <td>
                <StatusBadge status={r.status} />
              </td>
              <td className="small">{fmtMs(r.duration_ms)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

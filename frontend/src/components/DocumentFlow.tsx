import { Tag } from '@ui5/webcomponents-react'
import type { SapDocument } from '../api'

const TYPE: Record<string, string> = {
  notification_id: 'AMS notification',
  packaging_order_id: 'Packaging order',
  repair_order_id: 'Repair order',
  delivery_note_id: 'Delivery note',
  confirmation_id: 'Confirmation',
  revision_id: 'Notification revision',
}

/** SAP-like document flow: documents in creation order and the numbers they reference. */
export default function DocumentFlow({ documents }: { documents: SapDocument[] }) {
  if (!documents.length) return <div className="muted">No documents created.</div>
  return (
    <ol className="docflow">
      {documents.map((doc, i) => (
        <li key={`${doc.number}-${i}`} className="doc">
          <div className="doc-head">
            <span className="doc-type">{doc.label}</span>
            <span className="doc-number mono">{doc.number}</span>
          </div>
          <div className="doc-body">
            {doc.references.map((ref) => (
              <div key={ref.field} className={`doc-ref ${ref.exists && ref.type_matches ? 'ok' : 'bad'}`}>
                ↳ {TYPE[ref.field] || ref.field} <span className="mono">{ref.number}</span>{' '}
                {ref.exists && ref.type_matches && <Tag design="Positive">valid</Tag>}
                {!ref.exists && <Tag design="Negative">unknown number</Tag>}
                {ref.exists && !ref.type_matches && <Tag design="Negative">is a {TYPE[ref.target_type || ''] || ref.target_type}</Tag>}
              </div>
            ))}
            <div className="doc-data muted small">
              {Object.entries(doc.inputs)
                .filter(([k]) => !k.endsWith('_id'))
                .map(([k, v]) => `${k}: ${Array.isArray(v) ? (typeof v[0] === 'object' ? `${v.length} items` : v.join(', ')) : String(v)}`)
                .join(' · ')}
            </div>
          </div>
        </li>
      ))}
    </ol>
  )
}

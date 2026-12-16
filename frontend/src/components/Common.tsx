import type { ReactNode } from 'react'
import { BusyIndicator, Button, Menu, MenuItem, MessageStrip } from '@ui5/webcomponents-react'
import { useRef, useState } from 'react'
import { exportUrl, type CheckRate, type Filters } from '../api'

export function Kpi({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: string; tone?: 'good' | 'bad' | 'warn' }) {
  return (
    <div className={`kpi ${tone || ''}`} title={hint}>
      <div className="kpi-value">{value}</div>
      <div className="kpi-label">{label}</div>
    </div>
  )
}

export function Section({ title, actions, children, subtitle }: { title: string; subtitle?: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="section">
      <header className="section-head">
        <div>
          <h3>{title}</h3>
          {subtitle && <div className="section-sub">{subtitle}</div>}
        </div>
        <div className="section-actions">{actions}</div>
      </header>
      {children}
    </section>
  )
}

export function Loading({ loading, error }: { loading: boolean; error: string | null }) {
  if (error) return <MessageStrip design="Negative" hideCloseButton>{error}</MessageStrip>
  if (loading) return <div className="loading"><BusyIndicator active size="M" /></div>
  return null
}

export function rateColor(rate: number | null): string {
  if (rate === null) return 'var(--sapNeutralBackground)'
  // Red (0) -> amber (50) -> green (100), soft tones like a Signavio heat map.
  const hue = Math.round((rate / 100) * 130)
  return `hsl(${hue} 65% 88%)`
}

export function RateCell({ value }: { value: CheckRate | undefined }) {
  if (!value || value.rate === null) return <td className="rate na">–</td>
  return (
    <td className="rate" style={{ background: rateColor(value.rate) }}>
      <b>{value.rate}%</b>
      <small>
        {value.passed}/{value.applicable}
      </small>
    </td>
  )
}

export function ExportMenu({ dataset, filters }: { dataset: string; filters: Filters }) {
  const [open, setOpen] = useState(false)
  const button = useRef<HTMLElement | null>(null)
  const go = (kind: string, level = 'business') => {
    window.location.href = exportUrl(dataset, kind, filters, level)
  }
  return (
    <>
      <Button ref={button as never} icon="download" design="Transparent" onClick={() => setOpen(!open)}>
        Export
      </Button>
      <Menu
        open={open}
        opener={button.current as HTMLElement}
        onClose={() => setOpen(false)}
        onItemClick={(e) => {
          const key = (e.detail.item as HTMLElement).dataset.key || ''
          const [kind, level] = key.split(':')
          go(kind, level)
        }}
      >
        <MenuItem data-key="signavio" text="SAP Signavio PI upload (events + cases CSV)" icon="database" />
        <MenuItem data-key="xes:business" text="XES – business level" icon="document" />
        <MenuItem data-key="xes:agent" text="XES – agent level (LLM + tools)" icon="document" />
        <MenuItem data-key="conformance" text="Conformance per run (CSV)" icon="decision" />
      </Menu>
    </>
  )
}

export function Chevrons({ items, highlight }: { items: string[]; highlight?: (index: number) => string | undefined }) {
  if (!items.length) return <span className="muted">no activities</span>
  return (
    <div className="chevrons">
      {items.map((item, i) => (
        <span key={i} className={`chevron ${highlight?.(i) || ''}`} title={item}>
          {short(item)}
        </span>
      ))}
    </div>
  )
}

const SHORT: Record<string, string> = {
  'Create AMS Notification': 'AMS Notification',
  'Create Packaging Order': 'Packaging Order',
  'Create Repair Order': 'Repair Order',
  'Create Inbound Delivery Note': 'Inbound Delivery',
  'Create Consolidated Inbound Delivery (Note)': 'Consol. Inbound Delivery',
  'Send Repair Order Confirmation (AMS1 Email)': 'RO Confirmation',
  'Send Consolidated Repair Order Confirmation (AMS1 Email)': 'Consol. RO Confirmation',
  'Update AMS Notification': 'Update AMS Notif.',
  'Send Packaging Order Confirmation': 'Packaging Confirm.',
  'Create Outbound Delivery Note': 'Outbound Delivery',
}

export function short(label: string): string {
  return SHORT[label] || label
}

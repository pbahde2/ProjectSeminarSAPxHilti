import { useEffect, useRef, useState, type ReactNode } from 'react'
import { EXPORTS, exportUrl, type Json } from '../api'

/** The four roles of the architecture. Used as accent colours throughout the UI. */
export type Role = 'can' | 'should' | 'will' | 'actually' | 'input'

export const ROLE_TEXT: Record<Role, string> = {
  input: 'Input',
  can: 'CAN',
  should: 'SHOULD',
  will: 'WILL',
  actually: 'ACTUALLY',
}

export function RoleTag({ role }: { role: Role }) {
  return <span className={`role-tag role-${role}`}>{ROLE_TEXT[role]}</span>
}

export function Panel({
  title,
  role,
  subtitle,
  actions,
  children,
  className = '',
}: {
  title: ReactNode
  role?: Role
  subtitle?: ReactNode
  actions?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <section className={`panel ${role ? `panel-${role}` : ''} ${className}`}>
      <header className="panel-head">
        <div>
          <h2>
            {role && <RoleTag role={role} />}
            {title}
          </h2>
          {subtitle && <p className="panel-sub">{subtitle}</p>}
        </div>
        {actions && <div className="panel-actions">{actions}</div>}
      </header>
      <div className="panel-body">{children}</div>
    </section>
  )
}

export function Badge({
  tone = 'neutral',
  children,
  title,
}: {
  tone?: 'neutral' | 'ok' | 'warn' | 'bad' | 'info'
  children: ReactNode
  title?: string
}) {
  return (
    <span className={`badge badge-${tone}`} title={title}>
      {children}
    </span>
  )
}

export function StatusBadge({ status }: { status: string | null | undefined }) {
  const tone =
    status === 'completed' || status === 'ok' || status === 'finished'
      ? 'ok'
      : status === 'completed_with_errors' || status === 'stopped' || status === 'interrupted'
        ? 'warn'
        : status === 'running'
          ? 'info'
          : 'bad'
  return <Badge tone={tone}>{(status ?? 'unknown').replaceAll('_', ' ')}</Badge>
}

export function Segmented<T extends string>({
  options,
  value,
  onChange,
}: {
  options: { value: T; label: ReactNode; title?: string }[]
  value: T
  onChange: (value: T) => void
}) {
  return (
    <div className="segmented" role="tablist">
      {options.map((o) => (
        <button
          key={o.value}
          role="tab"
          aria-selected={o.value === value}
          className={o.value === value ? 'active' : ''}
          title={o.title}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  )
}

export function Disclosure({
  summary,
  children,
  open = false,
}: {
  summary: ReactNode
  children: ReactNode
  open?: boolean
}) {
  return (
    <details className="disclosure" open={open}>
      <summary>{summary}</summary>
      <div className="disclosure-body">{children}</div>
    </details>
  )
}

export function Code({ children, max }: { children: string; max?: number }) {
  return (
    <pre className="code" style={max ? { maxHeight: max } : undefined}>
      {children}
    </pre>
  )
}

export function JsonBlock({ value, max }: { value: Json | unknown; max?: number }) {
  return <Code max={max}>{typeof value === 'string' ? value : JSON.stringify(value, null, 2)}</Code>
}

/** Compact key = value rendering of tool arguments or results. */
export function KeyValues({ value }: { value: Json | unknown }) {
  if (value == null || typeof value !== 'object' || Array.isArray(value)) {
    return <code className="inline-json">{JSON.stringify(value)}</code>
  }
  return (
    <dl className="kv">
      {Object.entries(value as Record<string, unknown>).map(([key, v]) => (
        <div key={key}>
          <dt>{key}</dt>
          <dd>{typeof v === 'string' ? v : JSON.stringify(v)}</dd>
        </div>
      ))}
    </dl>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="spinner-wrap">
      <span className="spinner" aria-hidden />
      {label}
    </span>
  )
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return <div className="note note-bad">{children}</div>
}

/** Download links for event logs of an experiment, optionally limited by filters. */
export function ExportMenu({
  datasetId,
  filters,
  label = 'Export event log',
}: {
  datasetId: string
  filters?: Record<string, unknown>
  label?: string
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])
  return (
    <div className="menu" ref={ref}>
      <button className="btn btn-ghost" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        ↓ {label}
      </button>
      {open && (
        <div className="menu-pop">
          {EXPORTS.map((e) => (
            <a
              key={e.kind}
              href={exportUrl(datasetId, e.kind, filters)}
              onClick={() => setOpen(false)}
              download
            >
              <strong>{e.label}</strong>
              <span>{e.hint}</span>
            </a>
          ))}
        </div>
      )}
    </div>
  )
}

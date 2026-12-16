import { useState } from 'react'
import { type Case, caseSummary, type Config, knowledgeLabel, toolSetLabel } from '../api'
import { Badge, Field } from './ui'

export function providerOf(model: string) {
  return model.split(':')[0]
}

/** Configured models from .env, the offline test doubles and a free entry. */
export function ModelPicker({
  config,
  value,
  onChange,
}: {
  config: Config | null
  value: string
  onChange: (value: string) => void
}) {
  const options = [...(config?.models ?? []), ...(config?.scripted_models ?? [])]
  const [custom, setCustom] = useState(!options.includes(value) && value !== '')
  const provider = providerOf(value)
  const keyKnown = config && provider in config.keys
  const scripted = provider === 'scripted'
  return (
    <Field
      label="Model"
      hint={
        scripted ? (
          <Badge tone="warn" title="Scripted models are test doubles, not language models">
            offline test double · synthetic
          </Badge>
        ) : keyKnown ? (
          config.keys[provider] ? (
            <Badge tone="ok">{provider} key found in .env</Badge>
          ) : (
            <Badge tone="bad">no {provider} key in .env</Badge>
          )
        ) : undefined
      }
    >
      {custom ? (
        <div className="row gap-s">
          <input
            value={value}
            placeholder="provider:model[@effort]"
            onChange={(e) => onChange(e.target.value.trim())}
          />
          <button className="btn btn-ghost" onClick={() => setCustom(false)}>
            List
          </button>
        </div>
      ) : (
        <select
          value={value}
          onChange={(e) => {
            if (e.target.value === '__custom') {
              setCustom(true)
              onChange('')
            } else onChange(e.target.value)
          }}
        >
          {config?.models.length ? (
            <optgroup label="Configured in .env (REPAIR_MODELS)">
              {config.models.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </optgroup>
          ) : null}
          <optgroup label="Offline test doubles (no API key)">
            {config?.scripted_models.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </optgroup>
          <option value="__custom">Other model…</option>
        </select>
      )}
    </Field>
  )
}

export function CasePicker({
  cases,
  value,
  onChange,
}: {
  cases: Case[]
  value: string
  onChange: (value: string) => void
}) {
  const selected = cases.find((c) => c.case_id === value)
  return (
    <Field label="Case" hint={selected ? caseSummary(selected) : undefined}>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {cases.map((c) => (
          <option key={c.case_id} value={c.case_id}>
            {c.case_id} · {c.order_type}, {c.items.length} item{c.items.length > 1 ? 's' : ''},{' '}
            {c.packaging === 'none' ? 'no packaging' : c.packaging}
          </option>
        ))}
      </select>
    </Field>
  )
}

export function KnowledgePicker({
  config,
  value,
  onChange,
}: {
  config: Config | null
  value: string
  onChange: (value: string) => void
}) {
  return (
    <Field label="Process knowledge">
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {(config?.knowledge ?? ['baseline']).map((k) => (
          <option key={k} value={k}>
            {knowledgeLabel(k)}
          </option>
        ))}
      </select>
    </Field>
  )
}

export function ToolSetPicker({
  config,
  value,
  onChange,
}: {
  config: Config | null
  value: string
  onChange: (value: string) => void
}) {
  return (
    <Field label="Tools">
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {Object.keys(config?.tool_sets ?? { core: [] }).map((k) => (
          <option key={k} value={k}>
            {toolSetLabel(k)}
          </option>
        ))}
      </select>
    </Field>
  )
}

export function defaultModel(config: Config | null) {
  return config?.models[0] ?? config?.scripted_models[0] ?? 'scripted:reference'
}

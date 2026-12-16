import { useEffect, useState } from 'react'
import { Button, Input, Label, List, ListItemStandard, MessageStrip, Option, Select, Tag, TextArea } from '@ui5/webcomponents-react'
import { api, type CaseData, type JsonSchema, type SapDocument, type ToolInfo } from '../api'
import { Section } from '../components/Common'
import DocumentFlow from '../components/DocumentFlow'
import { useGet } from '../hooks'

interface Session {
  id: string
  documents: SapDocument[]
  calls: { tool: string; args: unknown; result?: unknown; error?: string; at: string }[]
}

const ID_FIELDS = ['notification_id', 'repair_order_id', 'packaging_order_id', 'delivery_note_id']

function resolve(schema: JsonSchema, root: JsonSchema): JsonSchema {
  if (schema.$ref) return root.$defs?.[schema.$ref.split('/').pop() || ''] || schema
  return schema
}

function prefill(field: string, schema: JsonSchema, c: CaseData | undefined, docs: SapDocument[]): string {
  if (ID_FIELDS.includes(field)) return [...docs].reverse().find((d) => d.number_field === field)?.number || ''
  if (!c) return ''
  const values: Record<string, unknown> = {
    customer_number: c.customer.customer_number,
    email: c.customer.email,
    ship_to: c.customer.ship_to,
    packaging: c.packaging,
    serial_number: c.items[0].serial_number,
    fault: c.items[0].fault,
    serial_numbers: c.items.map((i) => i.serial_number).join(', '),
    items: JSON.stringify(c.items, null, 2),
  }
  return values[field] !== undefined ? String(values[field]) : schema.type === 'array' ? '' : ''
}

export default function MockSap() {
  const { data: tools } = useGet<ToolInfo[]>('/api/tools')
  const { data: cases } = useGet<CaseData[]>('/api/cases')
  const [session, setSession] = useState<Session | null>(null)
  const [tool, setTool] = useState<ToolInfo | null>(null)
  const [caseId, setCaseId] = useState<string>('')
  const [values, setValues] = useState<Record<string, string>>({})
  const [response, setResponse] = useState<{ ok: boolean; result?: unknown; error?: string } | null>(null)

  async function newSession() {
    const { id } = await api.post<{ id: string }>('/api/sap/sessions')
    setSession(await api.get<Session>(`/api/sap/sessions/${id}`))
    setResponse(null)
  }
  useEffect(() => {
    newSession()
  }, [])
  useEffect(() => {
    if (cases && !caseId) setCaseId(cases[0]?.case_id || '')
  }, [cases, caseId])

  const currentCase = cases?.find((c) => c.case_id === caseId)
  const fill = (t: ToolInfo, docs: SapDocument[]) => {
    const props = t.parameters.properties || {}
    setValues(Object.fromEntries(Object.entries(props).map(([k, s]) => [k, prefill(k, resolve(s, t.parameters), currentCase, docs)])))
  }

  function select(t: ToolInfo) {
    setTool(t)
    setResponse(null)
    fill(t, session?.documents || [])
  }

  async function execute() {
    if (!tool || !session) return
    const args: Record<string, unknown> = {}
    for (const [field, raw] of Object.entries(values)) {
      const schema = resolve((tool.parameters.properties || {})[field], tool.parameters)
      if (schema.type === 'array') {
        const items = resolve(schema.items || {}, tool.parameters)
        if (items.type === 'object' || items.properties) {
          try {
            args[field] = JSON.parse(raw || '[]')
          } catch {
            setResponse({ ok: false, error: `${field}: not valid JSON` })
            return
          }
        } else {
          args[field] = raw.split(',').map((s) => s.trim()).filter(Boolean)
        }
      } else if (raw !== '') {
        args[field] = raw
      }
    }
    const result = await api.post<{ ok: boolean; result?: unknown; error?: string }>(`/api/sap/sessions/${session.id}/call`, { tool: tool.name, args })
    setResponse(result)
    const updated = await api.get<Session>(`/api/sap/sessions/${session.id}`)
    setSession(updated)
  }

  return (
    <div className="view">
      <MessageStrip hideCloseButton design="Information">
        The same mock functions the agent uses, as a manual transaction screen. The system validates only formats: it accepts any
        order of calls and unknown document numbers, exactly as in the experiments. Invalid references are only <i>flagged</i> in the
        document flow.
      </MessageStrip>
      <div className="sap-layout">
        <Section title="Transactions" subtitle="Public tool names (as the agent sees them)">
          <List onItemClick={(e) => select(tools!.find((t) => t.name === (e.detail.item as HTMLElement).dataset.name)!)}>
            {(tools || []).map((t) => (
              <ListItemStandard key={t.name} data-name={t.name} description={t.activity} selected={tool?.name === t.name}>
                {t.name}
              </ListItemStandard>
            ))}
          </List>
        </Section>
        <Section
          title={tool ? tool.name : 'Select a transaction'}
          subtitle={tool ? `${tool.activity} · ${tool.activity_id}` : undefined}
          actions={
            <div className="inline">
              <Select onChange={(e) => setCaseId(e.detail.selectedOption?.getAttribute('data-id') || '')}>
                {(cases || []).map((c) => (
                  <Option key={c.case_id} data-id={c.case_id} selected={c.case_id === caseId}>
                    {c.case_id} ({c.order_type}, {c.packaging})
                  </Option>
                ))}
              </Select>
              {tool && (
                <Button icon="synchronize" onClick={() => fill(tool, session?.documents || [])}>
                  Prefill from case
                </Button>
              )}
            </div>
          }
        >
          {tool && (
            <div className="form">
              <p className="tool-doc">{tool.description}</p>
              {Object.entries(tool.parameters.properties || {}).map(([field, raw]) => {
                const schema = resolve(raw, tool.parameters)
                const objects = schema.type === 'array' && (resolve(schema.items || {}, tool.parameters).type === 'object' || resolve(schema.items || {}, tool.parameters).properties)
                return (
                  <div key={field} className="form-row">
                    <Label required={(tool.parameters.required || []).includes(field)} showColon>
                      {field}
                    </Label>
                    {objects ? (
                      <TextArea rows={6} value={values[field] || ''} onInput={(e) => setValues({ ...values, [field]: (e.target as unknown as { value: string }).value })} />
                    ) : (
                      <Input
                        value={values[field] || ''}
                        placeholder={schema.type === 'array' ? 'comma separated' : schema.description}
                        onInput={(e) => setValues({ ...values, [field]: (e.target as unknown as { value: string }).value })}
                      />
                    )}
                    <span className="muted small">{schema.description}</span>
                  </div>
                )
              })}
              <div className="inline">
                <Button design="Emphasized" icon="accept" onClick={execute}>
                  Execute
                </Button>
              </div>
              {response && (
                <MessageStrip design={response.ok ? 'Positive' : 'Negative'} hideCloseButton>
                  <pre className="json inline-json">{response.ok ? JSON.stringify(response.result, null, 2) : response.error}</pre>
                </MessageStrip>
              )}
            </div>
          )}
        </Section>
        <Section
          title="Document flow"
          subtitle={session ? `Session ${session.id} · ${session.documents.length} documents` : ''}
          actions={
            <Button icon="refresh" design="Transparent" onClick={newSession}>
              New session
            </Button>
          }
        >
          <DocumentFlow documents={session?.documents || []} />
          {session && session.calls.length > 0 && (
            <>
              <h4>Call log</h4>
              <ol className="call-log">
                {session.calls.map((c, i) => (
                  <li key={i}>
                    <Tag design={c.error ? 'Negative' : 'Positive'}>{c.error ? 'error' : 'ok'}</Tag> {c.tool}
                  </li>
                ))}
              </ol>
            </>
          )}
        </Section>
      </div>
    </div>
  )
}

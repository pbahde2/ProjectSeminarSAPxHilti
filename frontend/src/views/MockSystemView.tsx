import { useCallback, useEffect, useState } from 'react'
import { api, type Json, type JsonSchema, type MockDocument, type Tool } from '../api'
import { useApp } from '../App'
import { ToolDoc } from '../components/AgentInputs'
import { CasePicker } from '../components/Pickers'
import { DocumentFlow } from '../components/Results'
import { Badge, ErrorNote, Field, JsonBlock, KeyValues, Panel, StatusBadge } from '../components/ui'

interface Session {
  id: string
  documents: MockDocument[]
  calls: { tool: string; args: Json; result?: Json; error?: string; at: string }[]
}

type Values = Record<string, string>

function kindOf(schema: JsonSchema): 'text' | 'list' | 'json' {
  if (schema.type === 'array') return schema.items?.type === 'string' ? 'list' : 'json'
  return 'text'
}

function toArgs(tool: Tool, values: Values): Record<string, Json> {
  const args: Record<string, Json> = {}
  for (const [name, schema] of Object.entries(tool.parameters.properties ?? {})) {
    const raw = values[name] ?? ''
    const kind = kindOf(schema)
    if (kind === 'list')
      args[name] = raw
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
    else if (kind === 'json') args[name] = raw ? JSON.parse(raw) : []
    else args[name] = raw
  }
  return args
}

export default function MockSystemView() {
  const { tools, cases } = useApp()
  const [session, setSession] = useState<Session | null>(null)
  const [toolName, setToolName] = useState('')
  const [caseId, setCaseId] = useState('')
  const [values, setValues] = useState<Values>({})
  const [last, setLast] = useState<{ ok: boolean; result?: Json; error?: string } | null>(null)
  const [error, setError] = useState<string | null>(null)

  const newSession = useCallback(async () => {
    const { id } = await api.post<{ id: string }>('/api/sap/sessions', {})
    setSession(await api.get<Session>(`/api/sap/sessions/${id}`))
    setLast(null)
  }, [])

  useEffect(() => {
    newSession().catch((e: Error) => setError(e.message))
  }, [newSession])
  useEffect(() => {
    if (!toolName && tools.length) setToolName(tools.find((t) => t.name === 'register_ams_notification')?.name ?? tools[0].name)
  }, [tools, toolName])
  useEffect(() => {
    if (!caseId && cases.length) setCaseId(cases[0].case_id)
  }, [cases, caseId])

  const tool = tools.find((t) => t.name === toolName)
  const documents = session?.documents ?? []

  /** Fill parameters from the case and the latest documents of this session. */
  const prefill = () => {
    const c = cases.find((x) => x.case_id === caseId)
    if (!tool || !c) return
    const latest = (field: string) => [...documents].reverse().find((d) => d.number_field === field)?.number ?? ''
    const source: Record<string, string> = {
      customer_number: c.customer.customer_number,
      email: c.customer.email,
      ship_to: c.customer.ship_to,
      packaging: c.packaging,
      serial_number: c.items[0].serial_number,
      serial_numbers: c.items.map((i) => i.serial_number).join(', '),
      fault: c.items[0].fault,
      items: JSON.stringify(c.items, null, 2),
      notification_id: latest('notification_id'),
      repair_order_id: latest('repair_order_id'),
      packaging_order_id: latest('packaging_order_id'),
    }
    setValues(Object.fromEntries(Object.keys(tool.parameters.properties ?? {}).map((k) => [k, source[k] ?? ''])))
  }

  const execute = async () => {
    if (!tool || !session) return
    let args: Record<string, Json>
    try {
      args = toArgs(tool, values)
    } catch {
      setLast({ ok: false, error: 'items must be valid JSON' })
      return
    }
    const response = await api.post<{ ok: boolean; result?: Json; error?: string }>(
      `/api/sap/sessions/${session.id}/call`,
      { tool: tool.name, args },
    )
    setLast(response)
    setSession(await api.get<Session>(`/api/sap/sessions/${session.id}`))
  }

  return (
    <div className="view">
      <div className="note">
        The same Python functions the agent calls. They validate formats only: any order of calls and unknown
        document numbers are accepted and only flagged in the document flow, exactly as in the experiments.
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="grid-mock">
        <Panel role="can" title="Tool documentation" subtitle="As the agent sees it. The ≙ mapping to business activities is for analysis only.">
          <div className="tool-catalog">
            {tools.map((t) => (
              <button
                key={t.name}
                className={`tool-pick ${t.name === toolName ? 'active' : ''}`}
                onClick={() => {
                  setToolName(t.name)
                  setValues({})
                  setLast(null)
                }}
              >
                <code>{t.name}</code>
                <span className="muted small">
                  {t.activity}
                  {!t.core && <> · <Badge>distractor · extended set only</Badge></>}
                </span>
              </button>
            ))}
          </div>
        </Panel>

        <Panel
          title={tool ? <code>{tool.name}</code> : 'Call a tool'}
          subtitle="Fill the parameters and execute the call against this session"
          actions={<CasePicker cases={cases} value={caseId} onChange={setCaseId} />}
        >
          {tool && (
            <>
              <ToolDoc tool={tool} />
              <div className="stack-s">
                {Object.entries(tool.parameters.properties ?? {}).map(([name, schema]) => {
                  const kind = kindOf(schema)
                  const isRef = name.endsWith('_id')
                  return (
                    <Field
                      key={name}
                      label={name}
                      hint={kind === 'list' ? 'comma-separated' : kind === 'json' ? 'JSON array' : schema.description}
                    >
                      {kind === 'json' ? (
                        <textarea
                          rows={6}
                          value={values[name] ?? ''}
                          onChange={(e) => setValues((v) => ({ ...v, [name]: e.target.value }))}
                        />
                      ) : (
                        <input
                          list={isRef ? 'doc-numbers' : undefined}
                          value={values[name] ?? ''}
                          onChange={(e) => setValues((v) => ({ ...v, [name]: e.target.value }))}
                        />
                      )}
                    </Field>
                  )
                })}
                <datalist id="doc-numbers">
                  {documents.map((d) => (
                    <option key={d.number} value={d.number}>
                      {d.label}
                    </option>
                  ))}
                </datalist>
              </div>
              <div className="row gap-s">
                <button className="btn" onClick={prefill}>
                  Fill from case
                </button>
                <button className="btn btn-primary" onClick={execute}>
                  Execute
                </button>
              </div>
              {last && (
                <div className={`note ${last.ok ? 'note-ok' : 'note-bad'}`}>
                  {last.ok ? <KeyValues value={last.result} /> : <JsonBlock value={last.error} max={200} />}
                </div>
              )}
            </>
          )}
        </Panel>

        <div className="stack">
          <Panel
            role="actually"
            title="Document flow"
            subtitle={session ? `Session ${session.id}` : undefined}
            actions={
              <button className="btn btn-ghost" onClick={newSession}>
                New session
              </button>
            }
          >
            <DocumentFlow documents={documents} />
          </Panel>
          <Panel role="actually" title="Call log">
            {session?.calls.length ? (
              <ol className="call-log">
                {session.calls.map((c, i) => (
                  <li key={i}>
                    <StatusBadge status={c.error ? 'error' : 'ok'} /> <code>{c.tool}</code>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="muted small">No calls yet.</p>
            )}
            <Badge>Manual calls are not part of any experiment.</Badge>
          </Panel>
        </div>
      </div>
    </div>
  )
}

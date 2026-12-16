// Types and helpers for the FastAPI backend (repair_agent/api.py).

export type Json = null | boolean | number | string | Json[] | { [key: string]: Json }

export interface Config {
  knowledge: string[]
  main_knowledge: string[]
  models: string[]
  scripted_models: string[]
  keys: Record<string, boolean>
  task: string
  instructions: string
  tool_sets: Record<string, string[]>
  default_tool_set: string
  files: {
    instructions: string
    task: string
    cases: string
    tools: string
    knowledge: Record<string, string | null>
  }
}

export interface Item {
  material: string
  serial_number: string
  fault: string
}

export interface Case {
  case_id: string
  customer: { customer_number: string; name: string; email: string; ship_to: string }
  packaging: string
  order_type: string
  items: Item[]
  packaging_required: boolean
  component_order: boolean
}

export interface Tool {
  name: string
  activity_id: string
  activity: string
  description: string
  parameters: JsonSchema
  returns: JsonSchema
  /** One of the seven activities of the subprocess; false for the three distractors. */
  core: boolean
}

export interface JsonSchema {
  type?: string
  description?: string
  properties?: Record<string, JsonSchema>
  required?: string[]
  items?: JsonSchema
  $ref?: string
  $defs?: Record<string, JsonSchema>
  enum?: string[]
  format?: string
  anyOf?: JsonSchema[]
  title?: string
}

export interface Message {
  role: string
  content: string
}

export interface Preview {
  instructions: string
  knowledge: string | null
  task: string
  case: Omit<Case, 'packaging_required' | 'component_order'>
  messages: Message[]
}

/** One LLM turn or one tool attempt (same shape live and in replays). */
export interface Step {
  run_id: string
  span: 'LLM' | 'TOOL'
  name: string
  status: string | null
  duration_ms: number | null
  started_at?: string
  turn: number | null
  // LLM
  text?: string
  thinking?: string
  calls?: { name: string; args: Json; id?: string }[]
  usage?: { input_tokens?: number; output_tokens?: number } | null
  rejection?: string | null
  // TOOL
  activity?: string
  tool_call_id?: string
  inputs?: Json
  outputs?: Json
  error?: string | null
}

export interface DocReference {
  field: string
  number: string
  exists: boolean
  target_type: string | null
  type_matches: boolean
}

export interface MockDocument {
  number: string
  number_field: string
  activity: string
  label: string
  created_at: string
  inputs: Record<string, Json>
  result: Record<string, Json>
  references: DocReference[]
}

export interface DatasetInfo {
  id: string
  name: string
  root: string
  schema: string
  status: string | null
  created_at: string | null
  runs_finished: number | null
  runs_planned: number | null
  knowledge: string[]
  models: { model: string; effort: string | null }[]
  tool_set: string
  synthetic: boolean
  synthetic_timestamps: boolean
  description: string
}

export interface RunRow {
  run_id: string
  case_id: string
  knowledge: string
  model: string
  effort: string
  repetition: number
  status: string
  activities: string[]
  llm_turns: number | null
  tokens: number
  tool_attempts: number | null
  tool_errors: number | null
  duration_ms: number | null
  [key: string]: unknown
}

export interface EventRow {
  event_index: string
  activity: string
  activity_id: string
  tool: string
  status: string
  started_at: string
  finished_at: string
  duration_ms: string
  turn: string
  inputs: string
  outputs: string
  error: string
}

export interface RunDetail {
  run: RunRow & { expected: string[] }
  steps: Step[]
  messages: Message[]
  answer: string | null
  documents: MockDocument[]
  mlflow_trace_id: string | null
  error: string | null
  events: EventRow[]
  case: Omit<Case, 'packaging_required' | 'component_order'> | null
  labels: Record<string, string>
}

export interface StreamEvent {
  seq: number
  kind: 'job_started' | 'run_started' | 'span' | 'run_finished' | 'job_failed' | 'job_finished'
  [key: string]: unknown
}

export interface RunFinished {
  run_id: string
  case_id: string
  knowledge: string
  model: string
  repetition: number
  status: string
  error: string | null
  answer: string | null
  activities: string[]
  tools: string[]
  documents: MockDocument[]
  duration_ms: number | null
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init)
  if (!response.ok) {
    let detail = response.statusText
    try {
      const body = await response.json()
      detail = body.detail ?? detail
    } catch {
      /* not JSON */
    }
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
  }
  const type = response.headers.get('content-type') ?? ''
  return (type.includes('json') ? response.json() : response.text()) as Promise<T>
}

export const api = {
  get: <T>(url: string) => request<T>(url),
  post: <T>(url: string, body: unknown) =>
    request<T>(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
}

export type ExportKind = 'events' | 'abm' | 'xes'

export const EXPORTS: { kind: ExportKind; label: string; hint: string }[] = [
  { kind: 'events', label: 'Business event log (CSV)', hint: 'One row per tool attempt: activity, timestamps, parameters, results' },
  { kind: 'abm', label: 'Agent event log (ABM CSV)', hint: 'Prompt, LLM calls and tool calls in the Agent Behavior Mining data model' },
  { kind: 'xes', label: 'XES', hint: 'IEEE XES for ProM, pm4py and other process mining tools' },
]

export function exportUrl(datasetId: string, kind: ExportKind, filters: Record<string, unknown> = {}) {
  const query = new URLSearchParams({ filters: JSON.stringify(filters) })
  return `/api/datasets/${encodeURIComponent(datasetId)}/export/${kind}?${query}`
}

export const KNOWLEDGE_LABELS: Record<string, string> = {
  baseline: 'No process knowledge',
  document: 'Process document',
  bpmn: 'BPMN model',
  atoms: 'Process Atoms',
  bpmn_raw: 'BPMN (raw export)',
}

export const knowledgeLabel = (key: string) => KNOWLEDGE_LABELS[key] ?? key

export function fmtMs(ms: number | null | undefined): string {
  if (ms == null || Number.isNaN(ms)) return '–'
  if (ms < 1) return `${ms.toFixed(2)} ms`
  if (ms < 1000) return `${Math.round(ms)} ms`
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`
  return `${Math.floor(ms / 60_000)} min ${Math.round((ms % 60_000) / 1000)} s`
}

export function caseSummary(c: { order_type: string; packaging: string; items: unknown[] }) {
  const items = `${c.items.length} item${c.items.length === 1 ? '' : 's'}`
  const packaging = c.packaging === 'none' ? 'no packaging' : c.packaging.replace('_', ' ')
  return `${c.order_type} order · ${items} · ${packaging}`
}

export const TOOL_SET_LABELS: Record<string, string> = {
  core: '7 tools · subprocess activities',
  extended: '10 tools · incl. 3 distractors',
}
export const toolSetLabel = (key: string) => TOOL_SET_LABELS[key] ?? key

/** The tools the agent is offered under one tool set. */
export function toolsOf(tools: Tool[], config: Config | null, toolSet: string): Tool[] {
  const names = config?.tool_sets[toolSet]
  return names ? tools.filter((t) => names.includes(t.name)) : tools
}

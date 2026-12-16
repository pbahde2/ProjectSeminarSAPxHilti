// Thin client for the Python API (repair_agent/api.py).

export type Filters = Record<string, string[]>

export interface DatasetInfo {
  id: string
  name: string
  root: string
  schema: string
  status: string
  created_at: string
  runs_finished: number
  runs_planned: number
  knowledge: string[]
  models: { model: string; effort: string | null }[]
  synthetic: boolean
  synthetic_timestamps: boolean
  description: string
}

export interface CheckRate {
  title: string
  passed: number
  applicable: number
  rate: number | null
}

export interface Kpis {
  cases: number
  conformance_rate?: number
  avg_fitness?: number
  avg_activities?: number
  variants?: number
  avg_duration_ms?: number | null
  median_duration_ms?: number | null
  avg_llm_turns?: number | null
  avg_tokens?: number | null
  runs_with_tool_errors?: number
  status?: Record<string, number>
  checks?: Record<string, CheckRate>
}

export interface DfgNode {
  id: string
  count: number
  cases: number
  mean_ms: number | null
  median_ms: number | null
  in_model: boolean
  kind: 'event' | 'activity'
}

export interface DfgEdge {
  source: string
  target: string
  count: number
  cases: number
  mean_ms: number | null
  median_ms: number | null
  in_model: boolean | null
}

export interface Dfg {
  level: string
  timed: boolean
  cases: number
  nodes: DfgNode[]
  edges: DfgEdge[]
}

export interface Variant {
  id: string
  activity_ids: string[]
  activities: string[]
  count: number
  share: number
  conformant: number
  avg_fitness: number
  avg_duration_ms: number | null
  knowledge: Record<string, number>
  case_types: Record<string, number>
}

export interface Deviation {
  type: string
  activity: string
  before: string | null
  occurrences: number
  cases: number
  share: number
}

export interface RunRow {
  run_id: string
  case_id: string
  knowledge: string
  model: string
  effort: string
  repetition: number
  status: string
  packaging_required: boolean
  component_order: boolean
  item_count: number | null
  duration_ms: number | null
  llm_turns: number | null
  tokens: number | null
  tool_errors: number | null
  fitness: number
  conformant: boolean
  failed_checks: string[]
  variant: string
  synthetic: boolean
  activities: string[]
}

export interface Overview {
  synthetic_timestamps: boolean
  kpis: Kpis
  matrix: { id: string; title: string; values: Record<string, CheckRate> }[]
  deviations: Deviation[]
  overlay: {
    tasks: Record<
      string,
      {
        activity: string
        label: string
        executions: number
        cases: number
        required: number
        skipped: number
        wrong_branch: number
        repeated: number
      }
    >
    gateways: Record<string, { label: string; checks: Record<string, CheckRate> }>
    outside_model: { activity: string; label: string; executions: number }[]
  }
}

export interface ToolInfo {
  name: string
  activity_id: string
  activity: string
  description: string
  parameters: JsonSchema
  returns: JsonSchema
}

export interface JsonSchema {
  type?: string
  properties?: Record<string, JsonSchema>
  required?: string[]
  items?: JsonSchema
  description?: string
  $defs?: Record<string, JsonSchema>
  $ref?: string
  [key: string]: unknown
}

export interface CaseData {
  case_id: string
  customer: { customer_number: string; name: string; email: string; ship_to: string }
  packaging: string
  order_type: string
  items: { material: string; serial_number: string; fault: string }[]
  packaging_required: boolean
  component_order: boolean
  item_count: number
}

export interface SapDocument {
  number: string
  number_field: string
  activity: string
  label: string
  created_at: string
  inputs: Record<string, unknown>
  result: Record<string, unknown>
  references: { field: string; number: string; exists: boolean; target_type: string | null; type_matches: boolean }[]
}

async function request<T>(method: string, url: string, body?: unknown): Promise<T> {
  const response = await fetch(url, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!response.ok) {
    let detail = response.statusText
    try {
      const data = await response.json()
      detail = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)
    } catch {
      /* keep status text */
    }
    throw new Error(detail)
  }
  const type = response.headers.get('content-type') || ''
  return (type.includes('json') ? response.json() : response.text()) as Promise<T>
}

export const api = {
  get: <T>(url: string) => request<T>('GET', url),
  post: <T>(url: string, body: unknown = {}) => request<T>('POST', url, body),
}

export function exportUrl(dataset: string, kind: string, filters: Filters, level = 'business') {
  const query = new URLSearchParams({ filters: JSON.stringify(filters), level })
  return `/api/datasets/${encodeURIComponent(dataset)}/export/${kind}?${query}`
}

export const KNOWLEDGE_LABELS: Record<string, string> = {
  baseline: 'No process knowledge',
  document: 'Document',
  bpmn: 'BPMN',
  atoms: 'Process Atoms',
  bpmn_raw: 'BPMN (raw export)',
}

export function fmtMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '–'
  if (ms < 1000) return `${ms.toFixed(ms < 10 ? 1 : 0)} ms`
  if (ms < 60000) return `${(ms / 1000).toFixed(1)} s`
  return `${(ms / 60000).toFixed(1)} min`
}

export function pct(value: number | null | undefined): string {
  return value === null || value === undefined ? '–' : `${value.toFixed(value % 1 ? 1 : 0)}%`
}

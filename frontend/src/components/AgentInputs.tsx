import { lazy, Suspense, useState } from 'react'
import { knowledgeLabel, type Config, type JsonSchema, type Message, type Tool } from '../api'
import { Badge, Code, Disclosure, JsonBlock, Panel, RoleTag, Segmented, Spinner } from './ui'

const BpmnDiagram = lazy(() => import('./BpmnDiagram'))

export interface AgentInput {
  instructions: string
  knowledge: string | null
  task: string
  case: unknown
  messages: Message[]
}

/** Recover the separate inputs from the two recorded messages of a run. */
export function inputsFromMessages(messages: Message[]): AgentInput {
  const system = messages.find((m) => m.role === 'system')?.content ?? ''
  const user = messages.find((m) => m.role === 'user')?.content ?? '{}'
  const marker = 'Process knowledge:\n'
  const at = system.indexOf(marker)
  const instructions = (at >= 0 ? system.slice(0, at) : system).trim()
  const knowledge = at >= 0 ? system.slice(at + marker.length) : null
  let parsed: { task?: string; case?: unknown } = {}
  try {
    parsed = JSON.parse(user)
  } catch {
    /* keep empty */
  }
  return { instructions, knowledge, task: parsed.task ?? '', case: parsed.case ?? null, messages }
}

const approxTokens = (text: string | null) => (text ? Math.round(text.length / 4) : 0)

function typeOf(schema: JsonSchema, defs?: Record<string, JsonSchema>): string {
  if (schema.$ref) return schema.$ref.split('/').pop() ?? 'object'
  if (schema.type === 'array' && schema.items) return `${typeOf(schema.items, defs)}[]`
  if (schema.anyOf) return schema.anyOf.map((s) => typeOf(s, defs)).join(' | ')
  return schema.format ?? schema.type ?? 'any'
}

export function ToolDoc({ tool, showMapping = true }: { tool: Tool; showMapping?: boolean }) {
  const properties = tool.parameters.properties ?? {}
  return (
    <div className="tool-doc">
      <div className="tool-doc-head">
        <code className="tool-name">{tool.name}</code>
        {showMapping && (
          <span className="tool-mapping" title="Shown here for analysis only. The agent does not see this mapping.">
            ≙ {tool.activity}
          </span>
        )}
      </div>
      <p className="tool-desc">{tool.description}</p>
      <ul className="tool-params">
        {Object.entries(properties).map(([name, schema]) => (
          <li key={name}>
            <code>{name}</code>
            <span className="param-type">{typeOf(schema, tool.parameters.$defs)}</span>
            <span className="param-desc">{schema.description}</span>
          </li>
        ))}
      </ul>
      <Disclosure summary="JSON schema sent to the model">
        <JsonBlock value={tool.parameters} max={260} />
      </Disclosure>
    </div>
  )
}

export function AgentInputs({
  input,
  knowledgeKey,
  tools,
  config,
  note,
}: {
  input: AgentInput | null
  knowledgeKey: string
  tools: Tool[]
  config: Config | null
  note?: string
}) {
  const [bpmnView, setBpmnView] = useState<'xml' | 'diagram'>('xml')
  if (!input) return <Spinner label="Loading inputs…" />
  const knowledgeFile = config?.files.knowledge[knowledgeKey]
  const isBpmn = knowledgeKey === 'bpmn' || knowledgeKey === 'bpmn_raw'
  return (
    <div className="inputs">
      {note && <p className="muted small">{note}</p>}

      <div className="input-card">
        <h3>
          <RoleTag role="input" /> Generic instructions
          <span className="file">{config?.files.instructions}</span>
        </h3>
        {input.instructions ? (
          <Code max={150}>{input.instructions}</Code>
        ) : (
          <p className="muted small">Disabled for this run.</p>
        )}
      </div>

      <div className="input-card input-should">
        <h3>
          <RoleTag role="should" /> Process knowledge · {knowledgeLabel(knowledgeKey)}
          {knowledgeFile && <span className="file">{knowledgeFile}</span>}
        </h3>
        {input.knowledge == null ? (
          <p className="muted small">
            Baseline: the agent gets no process knowledge. Everything else stays identical.
          </p>
        ) : (
          <>
            <div className="row gap-s wrap small muted">
              <span>{input.knowledge.length.toLocaleString()} characters</span>
              <span>≈ {approxTokens(input.knowledge).toLocaleString()} tokens</span>
              {knowledgeKey === 'bpmn' && <Badge>layout and vendor metadata removed</Badge>}
              {isBpmn && (
                <Segmented
                  value={bpmnView}
                  onChange={setBpmnView}
                  options={[
                    { value: 'xml', label: 'Text sent to the agent' },
                    { value: 'diagram', label: 'Diagram (for you)' },
                  ]}
                />
              )}
            </div>
            {isBpmn && bpmnView === 'diagram' ? (
              <Suspense fallback={<Spinner label="Loading diagram…" />}>
                <BpmnDiagram />
              </Suspense>
            ) : (
              <Code max={320}>{input.knowledge}</Code>
            )}
          </>
        )}
      </div>

      <div className="input-card input-can">
        <h3>
          <RoleTag role="can" /> Tool documentation · {tools.length} tools
          <span className="file">{config?.files.tools}</span>
        </h3>
        <p className="muted small">
          What each tool does and which parameters it takes, never when to use it. Same tools in every
          configuration.
        </p>
        <div className="tool-list">
          {tools.map((tool) => (
            <Disclosure
              key={tool.name}
              summary={
                <>
                  <code className="tool-name">{tool.name}</code>
                  <span className="muted small"> ({Object.keys(tool.parameters.properties ?? {}).join(', ')})</span>
                </>
              }
            >
              <ToolDoc tool={tool} />
            </Disclosure>
          ))}
        </div>
      </div>

      <div className="input-card">
        <h3>
          <RoleTag role="input" /> Case data and task
          <span className="file">{config?.files.cases}</span>
        </h3>
        <JsonBlock value={input.case} max={260} />
        <Disclosure summary={<>Task <span className="file">{config?.files.task}</span></>}>
          <Code>{input.task}</Code>
        </Disclosure>
      </div>

      <Disclosure summary="Exact messages sent to the model">
        {input.messages.map((m, i) => (
          <div key={i} className="message">
            <Badge tone="info">{m.role}</Badge>
            <Code max={240}>{m.content}</Code>
          </div>
        ))}
      </Disclosure>
    </div>
  )
}

export function InputsPanel(props: Parameters<typeof AgentInputs>[0]) {
  return (
    <Panel title="What the agent receives" subtitle="Fresh context for every run. Only the process knowledge varies between configurations.">
      <AgentInputs {...props} />
    </Panel>
  )
}

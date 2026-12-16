import { fmtMs, type Step } from '../api'
import { Badge, Disclosure, Empty, KeyValues, Spinner, StatusBadge } from './ui'

interface Turn {
  turn: number
  llm?: Step
  tools: Step[]
}

function groupTurns(steps: Step[]): Turn[] {
  const turns: Turn[] = []
  for (const step of steps) {
    const number = step.turn ?? turns.length + 1
    let turn = turns.find((t) => t.turn === number)
    if (!turn) {
      turn = { turn: number, tools: [] }
      turns.push(turn)
    }
    if (step.span === 'LLM') turn.llm = step
    else turn.tools.push(step)
  }
  return turns
}

function ToolResult({ step }: { step: Step }) {
  const ok = step.status === 'ok'
  return (
    <div className={`tl-tool ${ok ? '' : 'tl-tool-error'}`}>
      <div className="tl-line">
        <span className="tl-actor">Mock system</span>
        <code>{step.name}</code>
        {step.activity && step.activity !== step.name && <span className="muted small">≙ {step.activity}</span>}
        <span className="spacer" />
        <StatusBadge status={ok ? 'ok' : 'error'} />
        <span className="muted small">{fmtMs(step.duration_ms)}</span>
      </div>
      {ok ? <KeyValues value={step.outputs} /> : <p className="tl-error">{step.error}</p>}
    </div>
  )
}

function TurnCard({ turn }: { turn: Turn }) {
  const llm = turn.llm
  const calls = llm?.calls ?? []
  const tokens = llm?.usage ? (llm.usage.input_tokens ?? 0) + (llm.usage.output_tokens ?? 0) : null
  return (
    <li className="tl-turn">
      <div className="tl-marker">{turn.turn}</div>
      <div className="tl-content">
        {llm && (
          <div className="tl-llm">
            <div className="tl-line">
              <span className="tl-actor">Agent</span>
              <span className="muted small">LLM turn {turn.turn}</span>
              <span className="spacer" />
              {tokens != null && <span className="muted small">{tokens.toLocaleString()} tokens</span>}
              <span className="muted small">{fmtMs(llm.duration_ms)}</span>
            </div>
            {llm.thinking && (
              <Disclosure summary="Reasoning">
                <p className="tl-text">{llm.thinking}</p>
              </Disclosure>
            )}
            {llm.text && <p className="tl-text">{llm.text}</p>}
            {llm.error && <p className="tl-error">{llm.error}</p>}
            {calls.map((call, i) => (
              <div key={call.id ?? i} className="tl-call">
                <span className="tl-arrow">→</span> calls <code>{call.name}</code>
                <KeyValues value={call.args} />
              </div>
            ))}
            {llm.rejection && <Badge tone="warn">{llm.rejection}</Badge>}
            {!calls.length && !llm.error && <Badge tone="info">No tool call: the agent ends the run</Badge>}
          </div>
        )}
        {turn.tools.map((step, i) => (
          <ToolResult key={step.tool_call_id ?? i} step={step} />
        ))}
      </div>
    </li>
  )
}

export function Timeline({
  steps,
  live,
  status,
  answer,
  error,
}: {
  steps: Step[]
  live?: boolean
  status?: string | null
  answer?: string | null
  error?: string | null
}) {
  const turns = groupTurns(steps)
  if (!turns.length && !live && !status) return <Empty>Start a run to watch the agent work.</Empty>
  return (
    <div className="timeline">
      <ol>
        {turns.map((turn) => (
          <TurnCard key={turn.turn} turn={turn} />
        ))}
      </ol>
      {live && <Spinner label="Agent is working…" />}
      {status && !live && (
        <div className="tl-end">
          <StatusBadge status={status} />
          {answer && <p className="tl-text">{answer}</p>}
          {error && <p className="tl-error">{error}</p>}
        </div>
      )}
    </div>
  )
}

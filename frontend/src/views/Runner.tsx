import { useEffect, useRef, useState } from 'react'
import {
  Button,
  CheckBox,
  Dialog,
  Input,
  Label,
  MessageStrip,
  MultiComboBox,
  MultiComboBoxItem,
  ProgressIndicator,
  StepInput,
  Switch,
  Tag,
} from '@ui5/webcomponents-react'
import { useDataset } from '../App'
import { api, KNOWLEDGE_LABELS, type CaseData } from '../api'
import { Section, short } from '../components/Common'
import { useGet } from '../hooks'

interface Config {
  knowledge: string[]
  main_knowledge: string[]
  models: string[]
  scripted_models: string[]
  keys: Record<string, boolean>
  task: string
  instructions: string
}

interface LiveRun {
  key: number
  case_id: string
  knowledge: string
  model: string
  effort: string | null
  repetition: number
  steps: { label: string; ok: boolean; llm?: boolean }[]
  status?: string
  error?: string
}

type JobEvent = Record<string, unknown> & { kind: string; seq: number }

export default function Runner() {
  const { refresh, setDatasetId, navigate } = useDataset()
  const { data: config } = useGet<Config>('/api/config')
  const { data: cases } = useGet<CaseData[]>('/api/cases')
  const [selectedCases, setSelectedCases] = useState<string[]>([])
  const [knowledge, setKnowledge] = useState<string[]>(['baseline', 'document', 'bpmn', 'atoms'])
  const [models, setModels] = useState<string[]>([])
  const [customModel, setCustomModel] = useState('')
  const [repeat, setRepeat] = useState(1)
  const [maxTurns, setMaxTurns] = useState(20)
  const [instructions, setInstructions] = useState(true)
  const [name, setName] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [job, setJob] = useState<{ id: string; experiment: string; total: number } | null>(null)
  const [done, setDone] = useState(0)
  const [status, setStatus] = useState<string>('idle')
  const [live, setLive] = useState<LiveRun[]>([])
  const [preview, setPreview] = useState<{ role: string; content: string }[] | null>(null)
  const source = useRef<EventSource | null>(null)

  useEffect(() => {
    if (cases && !selectedCases.length) setSelectedCases(cases.map((c) => c.case_id))
  }, [cases, selectedCases.length])
  useEffect(() => {
    if (config && !models.length) setModels(config.models.length ? config.models : ['scripted:noisy'])
  }, [config, models.length])
  useEffect(() => () => source.current?.close(), [])

  const allModels = Array.from(new Set([...(config?.models || []), ...(config?.scripted_models || []), ...models]))
  const runs = selectedCases.length * knowledge.length * models.length * repeat
  const needsKey = models.filter((m) => !m.startsWith('scripted:')).map((m) => m.split(':')[0])
  const missing = Array.from(new Set(needsKey.filter((p) => config && config.keys[p] === false)))

  function handle(event: JobEvent) {
    if (event.kind === 'run_started') {
      setLive((runs) => [
        {
          key: event.seq,
          case_id: String(event.case_id),
          knowledge: String(event.knowledge),
          model: String(event.model),
          effort: (event.effort as string) || null,
          repetition: Number(event.repetition),
          steps: [],
        },
        ...runs.slice(0, 59),
      ])
    } else if (event.kind === 'span') {
      setLive((runs) => {
        if (!runs.length) return runs
        const [first, ...rest] = runs
        const step =
          event.span === 'TOOL'
            ? { label: String(event.activity || event.name), ok: event.status === 'ok' }
            : { label: (event.tool_calls as string[] | null)?.length ? 'LLM' : 'LLM ✓', ok: event.status === 'ok', llm: true }
        return [{ ...first, steps: [...first.steps, step] }, ...rest]
      })
    } else if (event.kind === 'run_finished') {
      setDone(Number(event.done))
      setLive((runs) => (runs.length ? [{ ...runs[0], status: String(event.status), error: (event.error as string) || undefined }, ...runs.slice(1)] : runs))
    } else if (event.kind === 'job_finished') {
      setStatus(String(event.status))
      source.current?.close()
      refresh()
    } else if (event.kind === 'job_failed') {
      setError(String(event.error))
    }
  }

  async function start() {
    setError(null)
    try {
      const result = await api.post<{ job_id: string; experiment_id: string; total: number }>('/api/experiments', {
        cases: selectedCases,
        knowledge,
        models,
        repeat,
        max_turns: maxTurns,
        instructions,
        name: name || undefined,
      })
      setJob({ id: result.job_id, experiment: result.experiment_id, total: result.total })
      setDone(0)
      setLive([])
      setStatus('running')
      source.current?.close()
      const stream = new EventSource(`/api/jobs/${result.job_id}/stream`)
      stream.onmessage = (message) => handle(JSON.parse(message.data))
      stream.onerror = () => stream.close()
      source.current = stream
    } catch (e) {
      setError((e as Error).message)
    }
  }

  async function showPreview() {
    if (!selectedCases.length || !knowledge.length) return
    const result = await api.post<{ messages: { role: string; content: string }[] }>('/api/preview', {
      case_id: selectedCases[0],
      knowledge: knowledge[knowledge.length - 1],
      instructions,
    })
    setPreview(result.messages)
  }

  return (
    <div className="view">
      <MessageStrip hideCloseButton design="Information">
        Every run starts with a fresh conversation and a fresh mock system. Only the process knowledge differs between
        configurations; tools, case data, instructions and model stay identical. <b>scripted:*</b> models are offline test doubles
        that produce synthetic runs (no API key needed).
      </MessageStrip>
      <div className="two-col">
        <Section title="Experiment design">
          <div className="form">
            <Label>Cases ({selectedCases.length})</Label>
            <MultiComboBox showSelectAll onSelectionChange={(e) => setSelectedCases(e.detail.items.map((i) => (i as HTMLElement).dataset.value || ''))}>
              {(cases || []).map((c) => (
                <MultiComboBoxItem
                  key={c.case_id}
                  data-value={c.case_id}
                  text={`${c.case_id} · ${c.order_type} · ${c.packaging_required ? 'packaging' : 'no packaging'} · ${c.item_count} item(s)`}
                  selected={selectedCases.includes(c.case_id)}
                />
              ))}
            </MultiComboBox>
            <Label>Knowledge configurations</Label>
            <div className="checks">
              {(config?.knowledge || []).map((k) => (
                <CheckBox
                  key={k}
                  text={KNOWLEDGE_LABELS[k] || k}
                  checked={knowledge.includes(k)}
                  onChange={(e) => {
                    const checked = (e.target as unknown as { checked: boolean }).checked
                    setKnowledge(checked ? [...knowledge, k] : knowledge.filter((x) => x !== k))
                  }}
                />
              ))}
            </div>
            <Label>Models (provider:model[@effort])</Label>
            <MultiComboBox onSelectionChange={(e) => setModels(e.detail.items.map((i) => (i as HTMLElement).dataset.value || ''))}>
              {allModels.map((m) => (
                <MultiComboBoxItem key={m} data-value={m} text={m} selected={models.includes(m)} />
              ))}
            </MultiComboBox>
            <div className="inline">
              <Input placeholder="e.g. openai:gpt-4.1 or anthropic:claude-haiku-5-5@low" value={customModel} onInput={(e) => setCustomModel((e.target as unknown as { value: string }).value)} />
              <Button
                disabled={!customModel.includes(':')}
                onClick={() => {
                  setModels(Array.from(new Set([...models, customModel.trim()])))
                  setCustomModel('')
                }}
              >
                Add model
              </Button>
            </div>
            <div className="inline">
              <div>
                <Label>Repetitions</Label>
                <StepInput min={1} max={50} value={repeat} onChange={(e) => setRepeat(Number((e.target as unknown as { value: number }).value))} />
              </div>
              <div>
                <Label>Max. LLM turns</Label>
                <StepInput min={1} max={60} value={maxTurns} onChange={(e) => setMaxTurns(Number((e.target as unknown as { value: number }).value))} />
              </div>
              <div>
                <Label>Generic instructions</Label>
                <Switch checked={instructions} onChange={(e) => setInstructions((e.target as unknown as { checked: boolean }).checked)} />
              </div>
            </div>
            <Label>Experiment name (optional)</Label>
            <Input value={name} placeholder="e.g. haiku-vs-gpt41" onInput={(e) => setName((e.target as unknown as { value: string }).value)} />
            <div className="keys">
              {Object.entries(config?.keys || {}).map(([provider, ok]) => (
                <Tag key={provider} design={ok ? 'Positive' : 'Neutral'}>
                  {provider} key {ok ? 'configured' : 'missing'}
                </Tag>
              ))}
            </div>
            {missing.length > 0 && (
              <MessageStrip design="Critical" hideCloseButton>
                No API key for {missing.join(', ')}. Add it to the local <code>.env</code> file and restart the server, or select a scripted model.
              </MessageStrip>
            )}
            {error && (
              <MessageStrip design="Negative" hideCloseButton>
                {error}
              </MessageStrip>
            )}
            <div className="inline">
              <Button design="Emphasized" icon="play" disabled={!runs || status === 'running' || missing.length > 0} onClick={start}>
                Run {runs} execution{runs === 1 ? '' : 's'}
              </Button>
              <Button icon="detail-view" onClick={showPreview}>
                Preview prompt
              </Button>
              {status === 'running' && job && (
                <Button icon="stop" design="Negative" onClick={() => api.post(`/api/jobs/${job.id}/stop`)}>
                  Stop after current run
                </Button>
              )}
            </div>
          </div>
        </Section>
        <Section
          title="Live execution"
          subtitle={job ? `Experiment ${job.experiment} · ${status}` : 'Start an experiment to watch the agent work.'}
          actions={
            job && status !== 'running' ? (
              <Button
                design="Emphasized"
                icon="navigation-right-arrow"
                onClick={() => {
                  setDatasetId(job.experiment)
                  navigate('overview')
                }}
              >
                Analyse in Process Intelligence
              </Button>
            ) : null
          }
        >
          {job && <ProgressIndicator value={Math.round((100 * done) / job.total)} displayValue={`${done} / ${job.total} runs`} />}
          <div className="live-runs">
            {live.map((run) => (
              <div key={run.key} className={`live-run ${run.status || 'running'}`}>
                <div className="live-head">
                  <b>{run.case_id}</b>
                  <Tag>{KNOWLEDGE_LABELS[run.knowledge] || run.knowledge}</Tag>
                  <span className="muted">
                    {run.model}
                    {run.effort ? '@' + run.effort : ''} · rep {run.repetition}
                  </span>
                  {run.status && <Tag design={run.status === 'completed' ? 'Positive' : run.status === 'failed' ? 'Negative' : 'Critical'}>{run.status}</Tag>}
                </div>
                <div className="live-steps">
                  {run.steps.map((step, i) => (
                    <span key={i} className={`step ${step.llm ? 'llm' : ''} ${step.ok ? '' : 'bad'}`}>
                      {step.llm ? step.label : short(step.label)}
                    </span>
                  ))}
                </div>
                {run.error && <div className="tl-error">{run.error}</div>}
              </div>
            ))}
          </div>
        </Section>
      </div>
      <Dialog open={!!preview} headerText="Initial messages (first selected case, last selected knowledge)" onClose={() => setPreview(null)} style={{ width: '70vw' }}
        footer={<Button onClick={() => setPreview(null)}>Close</Button>}>
        {preview?.map((m, i) => (
          <div key={i}>
            <h4>{m.role}</h4>
            <pre className="json prompt">{m.content || '(empty)'}</pre>
          </div>
        ))}
      </Dialog>
    </div>
  )
}

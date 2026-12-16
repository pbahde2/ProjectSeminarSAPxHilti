import { useCallback, useEffect, useRef, useState } from 'react'
import { api, type RunFinished, type Step, type StreamEvent } from './api'

export interface ExperimentRequest {
  cases: string[]
  knowledge: string[]
  models: string[]
  repeat?: number
  max_turns?: number
  instructions?: boolean
  tool_set?: string
  name?: string
}

export interface LiveRun {
  key: string
  run_id: string | null
  case_id: string
  knowledge: string
  model: string
  repetition: number
  steps: Step[]
  finished: RunFinished | null
}

export interface JobState {
  jobId: string | null
  experimentId: string | null
  status: 'idle' | 'starting' | 'running' | 'finished' | 'stopped' | 'failed'
  error: string | null
  done: number
  total: number
  runs: LiveRun[]
}

const IDLE: JobState = {
  jobId: null,
  experimentId: null,
  status: 'idle',
  error: null,
  done: 0,
  total: 0,
  runs: [],
}

/** Start an experiment on the backend and follow its server-sent events. */
export function useJob(onFinished?: (experimentId: string) => void) {
  const [state, setState] = useState<JobState>(IDLE)
  const source = useRef<EventSource | null>(null)
  const finished = useRef(onFinished)
  finished.current = onFinished

  useEffect(() => () => source.current?.close(), [])

  const handle = useCallback((event: StreamEvent) => {
    setState((s) => {
      const runs = [...s.runs]
      const current = runs[runs.length - 1]
      switch (event.kind) {
        case 'run_started':
          runs.push({
            key: `${event.seq}`,
            run_id: null,
            case_id: event.case_id as string,
            knowledge: event.knowledge as string,
            model: event.model as string,
            repetition: event.repetition as number,
            steps: [],
            finished: null,
          })
          return { ...s, runs }
        case 'span':
          if (current) {
            runs[runs.length - 1] = {
              ...current,
              run_id: current.run_id ?? (event.run_id as string),
              steps: [...current.steps, event as unknown as Step],
            }
          }
          return { ...s, runs }
        case 'run_finished':
          if (current) {
            const info = event as unknown as RunFinished
            runs[runs.length - 1] = { ...current, run_id: info.run_id, finished: info }
          }
          return { ...s, runs, done: event.done as number }
        case 'job_failed':
          return { ...s, error: event.error as string }
        case 'job_finished':
          return { ...s, status: event.status as JobState['status'] }
        default:
          return s
      }
    })
  }, [])

  const start = useCallback(
    async (request: ExperimentRequest) => {
      source.current?.close()
      setState({ ...IDLE, status: 'starting' })
      try {
        const job = await api.post<{ job_id: string; experiment_id: string; total: number }>(
          '/api/experiments',
          request,
        )
        setState({ ...IDLE, status: 'running', jobId: job.job_id, experimentId: job.experiment_id, total: job.total })
        const es = new EventSource(`/api/jobs/${job.job_id}/stream`)
        source.current = es
        es.onmessage = (message) => {
          const event = JSON.parse(message.data) as StreamEvent
          handle(event)
          if (event.kind === 'job_finished') {
            es.close()
            finished.current?.(job.experiment_id)
          }
        }
        es.onerror = () => {
          es.close()
          setState((s) => (s.status === 'running' ? { ...s, status: 'failed', error: 'Lost connection to the server' } : s))
        }
      } catch (e) {
        setState({ ...IDLE, status: 'failed', error: (e as Error).message })
      }
    },
    [handle],
  )

  const stop = useCallback(async () => {
    if (state.jobId) await api.post(`/api/jobs/${state.jobId}/stop`, {})
  }, [state.jobId])

  const reset = useCallback(() => {
    source.current?.close()
    setState(IDLE)
  }, [])

  return { state, start, stop, reset }
}

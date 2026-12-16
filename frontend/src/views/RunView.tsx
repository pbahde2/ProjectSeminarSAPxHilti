import { useEffect, useState } from 'react'
import { api, fmtMs, knowledgeLabel, toolsOf, type Preview } from '../api'
import { useApp } from '../App'
import { AgentInputs, type AgentInput } from '../components/AgentInputs'
import { CasePicker, defaultModel, KnowledgePicker, ModelPicker, ToolSetPicker } from '../components/Pickers'
import { DocumentFlow, EventLogTable, rowsFromSteps } from '../components/Results'
import { Timeline } from '../components/Timeline'
import { ErrorNote, ExportMenu, Panel, StatusBadge } from '../components/ui'
import { useJob } from '../useJob'

export default function RunView() {
  const { config, tools, cases, refreshDatasets, go } = useApp()
  const [caseId, setCaseId] = useState('')
  const [knowledge, setKnowledge] = useState('atoms')
  const [model, setModel] = useState('')
  const [instructions, setInstructions] = useState(true)
  const [toolSet, setToolSet] = useState('')
  const [preview, setPreview] = useState<AgentInput | null>(null)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const job = useJob(() => refreshDatasets())

  useEffect(() => {
    if (!caseId && cases.length) setCaseId(cases[0].case_id)
  }, [cases, caseId])
  useEffect(() => {
    if (!model && config) setModel(defaultModel(config))
    if (!toolSet && config) setToolSet(config.default_tool_set)
  }, [config, model, toolSet])

  useEffect(() => {
    if (!caseId) return
    setPreviewError(null)
    api
      .post<Preview>('/api/preview', { case_id: caseId, knowledge, instructions })
      .then((p) => setPreview({ ...p, case: p.case }))
      .catch((e: Error) => setPreviewError(e.message))
  }, [caseId, knowledge, instructions])

  const run = job.state.runs[0]
  const running = job.state.status === 'running' || job.state.status === 'starting'
  const finished = run?.finished

  const start = () =>
    job.start({
      cases: [caseId],
      knowledge: [knowledge],
      models: [model],
      instructions,
      tool_set: toolSet,
      name: `run-${caseId}-${knowledge}`,
    })

  return (
    <div className="view">
      <div className="toolbar panel">
        <CasePicker cases={cases} value={caseId} onChange={setCaseId} />
        <KnowledgePicker config={config} value={knowledge} onChange={setKnowledge} />
        <ModelPicker config={config} value={model} onChange={setModel} />
        <ToolSetPicker config={config} value={toolSet} onChange={setToolSet} />
        <label className="check">
          <input type="checkbox" checked={instructions} onChange={(e) => setInstructions(e.target.checked)} />
          Generic instructions
        </label>
        <div className="toolbar-actions">
          {running ? (
            <button className="btn" onClick={job.stop}>
              Stop
            </button>
          ) : (
            <button className="btn btn-primary" onClick={start} disabled={!caseId || !model}>
              ▶ Run agent
            </button>
          )}
        </div>
      </div>

      {job.state.error && <ErrorNote>{job.state.error}</ErrorNote>}
      {previewError && <ErrorNote>{previewError}</ErrorNote>}

      <div className="grid-run">
        <Panel title="What the agent receives" subtitle="Assembled for a fresh conversation. Only the process knowledge changes between configurations.">
          <AgentInputs input={preview} knowledgeKey={knowledge} tools={toolsOf(tools, config, toolSet)} config={config} />
        </Panel>

        <Panel
          role="will"
          title="Agent execution"
          subtitle={
            run
              ? `${run.case_id} · ${knowledgeLabel(run.knowledge)} · ${run.model}`
              : 'Each LLM turn, the tool it requests and the response of the mock system'
          }
          actions={
            finished && (
              <>
                <StatusBadge status={finished.status} />
                <span className="muted small">{fmtMs(finished.duration_ms)}</span>
              </>
            )
          }
        >
          <Timeline
            steps={run?.steps ?? []}
            live={running}
            status={finished?.status}
            answer={finished?.answer}
            error={finished?.error}
          />
        </Panel>

        <div className="stack">
          <Panel
            role="actually"
            title="Event log"
            subtitle="Business activities as recorded, in execution order"
            actions={
              finished &&
              job.state.experimentId && (
                <ExportMenu datasetId={job.state.experimentId} filters={{ run_id: [finished.run_id] }} label="Export" />
              )
            }
          >
            <EventLogTable rows={rowsFromSteps(run?.steps ?? [])} />
            {finished && job.state.experimentId && (
              <p className="small muted">
                Saved in <code>runs/{job.state.experimentId}</code> ·{' '}
                <a href="#" onClick={(e) => (e.preventDefault(), go('experiments', job.state.experimentId!, finished.run_id))}>
                  open recorded trace
                </a>
              </p>
            )}
          </Panel>
          <Panel role="actually" title="Mock system documents" subtitle="Created in this run. References are recorded, never enforced.">
            <DocumentFlow documents={finished?.documents ?? []} />
          </Panel>
        </div>
      </div>
    </div>
  )
}

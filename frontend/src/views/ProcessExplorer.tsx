import { useState } from 'react'
import { Label, SegmentedButton, SegmentedButtonItem, Slider, Switch, Tag } from '@ui5/webcomponents-react'
import { useDataset } from '../App'
import { fmtMs, type Dfg } from '../api'
import DfgGraph, { edgeKey, type Metric } from '../components/DfgGraph'
import { ExportMenu, Loading } from '../components/Common'
import { usePost } from '../hooks'

export default function ProcessExplorer() {
  const { datasetId, filters, version, dataset } = useDataset()
  const [level, setLevel] = useState<'business' | 'agent'>('business')
  const [metric, setMetric] = useState<Metric>('frequency')
  const [activityShare, setActivityShare] = useState(100)
  const [pathShare, setPathShare] = useState(40)
  const [colors, setColors] = useState(true)
  const [errors, setErrors] = useState(false)
  const [selected, setSelected] = useState<string | null>(null)
  const { data, error, loading } = usePost<Dfg>(
    `/api/datasets/${encodeURIComponent(datasetId)}/dfg`,
    { filters, level, include_errors: errors },
    version,
  )
  const agentAvailable = dataset?.schema !== 'v1'

  const node = data?.nodes.find((n) => n.id === selected)
  const edge = data?.edges.find((e) => edgeKey(e) === selected)

  return (
    <div className="view explorer">
      <div className="toolbar">
        <div className="tool-group">
          <Label>Level</Label>
          <SegmentedButton onSelectionChange={(e) => setLevel(e.detail.selectedItems[0].dataset.key as 'business' | 'agent')}>
            <SegmentedButtonItem data-key="business" selected={level === 'business'}>
              Business activities
            </SegmentedButtonItem>
            <SegmentedButtonItem data-key="agent" selected={level === 'agent'} disabled={!agentAvailable}>
              Agent behaviour
            </SegmentedButtonItem>
          </SegmentedButton>
        </div>
        <div className="tool-group">
          <Label>Metric</Label>
          <SegmentedButton onSelectionChange={(e) => setMetric(e.detail.selectedItems[0].dataset.key as Metric)}>
            <SegmentedButtonItem data-key="frequency" selected={metric === 'frequency'}>
              Frequency
            </SegmentedButtonItem>
            <SegmentedButtonItem data-key="cases" selected={metric === 'cases'}>
              Cases
            </SegmentedButtonItem>
            <SegmentedButtonItem data-key="performance" selected={metric === 'performance'} disabled={data ? !data.timed : false}>
              Median time
            </SegmentedButtonItem>
          </SegmentedButton>
        </div>
        <div className="tool-group slider">
          <Label>Activities {activityShare}%</Label>
          <Slider min={10} max={100} step={5} value={activityShare} onInput={(e) => setActivityShare(Number((e.target as unknown as { value: number }).value))} />
        </div>
        <div className="tool-group slider">
          <Label>Paths {pathShare}%</Label>
          <Slider min={10} max={100} step={5} value={pathShare} onInput={(e) => setPathShare(Number((e.target as unknown as { value: number }).value))} />
        </div>
        <div className="tool-group">
          <Label>Conformance colours</Label>
          <Switch checked={colors} onChange={(e) => setColors((e.target as unknown as { checked: boolean }).checked)} />
        </div>
        <div className="tool-group">
          <Label>Failed attempts</Label>
          <Switch checked={errors} disabled={level === 'agent'} onChange={(e) => setErrors((e.target as unknown as { checked: boolean }).checked)} />
        </div>
        <ExportMenu dataset={datasetId} filters={filters} />
      </div>
      <Loading loading={loading && !data} error={error} />
      {data && (
        <div className="explorer-body">
          <div className="canvas">
            <DfgGraph
              dfg={data}
              metric={metric}
              activityShare={activityShare}
              pathShare={pathShare}
              conformanceColors={colors}
              selected={selected}
              onSelect={setSelected}
            />
          </div>
          <aside className="inspector">
            <h4>{data.cases} runs</h4>
            <p className="muted">
              {level === 'business'
                ? 'Directly-follows graph of the business activities the agent executed. Red dashed paths do not exist in the BPMN reference model.'
                : 'Agent-level log from the traces: every LLM turn (purple) and tool attempt, including failed calls. Shows how the agent reached its result.'}
            </p>
            {node && (
              <div className="detail">
                <Tag design={node.in_model || data.level === 'agent' ? 'Information' : 'Negative'}>{node.kind}</Tag>
                <h4>{node.id}</h4>
                <dl>
                  <dt>Occurrences</dt>
                  <dd>{node.count}</dd>
                  <dt>Runs</dt>
                  <dd>
                    {node.cases} ({((100 * node.cases) / data.cases).toFixed(1)}%)
                  </dd>
                  <dt>Median duration</dt>
                  <dd>{fmtMs(node.median_ms)}</dd>
                  <dt>In reference model</dt>
                  <dd>{data.level === 'agent' ? 'n/a' : node.in_model ? 'yes' : 'no'}</dd>
                </dl>
              </div>
            )}
            {edge && (
              <div className="detail">
                <Tag design={edge.in_model === false ? 'Negative' : 'Information'}>path</Tag>
                <h4>
                  {edge.source} → {edge.target}
                </h4>
                <dl>
                  <dt>Occurrences</dt>
                  <dd>{edge.count}</dd>
                  <dt>Runs</dt>
                  <dd>{edge.cases}</dd>
                  <dt>Median waiting time</dt>
                  <dd>{fmtMs(edge.median_ms)}</dd>
                  <dt>Mean waiting time</dt>
                  <dd>{fmtMs(edge.mean_ms)}</dd>
                  <dt>Allowed by model</dt>
                  <dd>{edge.in_model === null ? 'n/a' : edge.in_model ? 'yes' : 'no'}</dd>
                </dl>
                {level === 'business' && <p className="muted">Waiting time between two tool calls is the time the language model needed to decide on the next step.</p>}
              </div>
            )}
            {!node && !edge && <p className="muted">Click an activity or a path for details.</p>}
          </aside>
        </div>
      )}
    </div>
  )
}

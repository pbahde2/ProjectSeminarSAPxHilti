import { useEffect, useMemo, useRef, useState } from 'react'
import dagre from '@dagrejs/dagre'
import { fmtMs, type Dfg, type DfgEdge, type DfgNode } from '../api'
import { short } from './Common'

export type Metric = 'frequency' | 'cases' | 'performance'

interface Props {
  dfg: Dfg
  metric: Metric
  activityShare: number // 0-100, keep the most frequent activities
  pathShare: number // 0-100, keep the most frequent paths among kept activities
  conformanceColors: boolean
  selected: string | null
  onSelect: (key: string | null) => void
}

const NODE_H = 46

export function edgeKey(e: DfgEdge) {
  return `${e.source}→${e.target}`
}

function nodeValue(n: DfgNode, metric: Metric) {
  if (metric === 'performance') return n.median_ms
  return metric === 'cases' ? n.cases : n.count
}

function edgeValue(e: DfgEdge, metric: Metric) {
  if (metric === 'performance') return e.median_ms
  return metric === 'cases' ? e.cases : e.count
}

function format(value: number | null, metric: Metric) {
  if (metric === 'performance') return fmtMs(value)
  return value === null ? '–' : value.toLocaleString()
}

export default function DfgGraph({ dfg, metric, activityShare, pathShare, conformanceColors, selected, onSelect }: Props) {
  const [zoom, setZoom] = useState(1)
  const [fit, setFit] = useState(1)
  const scroller = useRef<HTMLDivElement>(null)

  const layout = useMemo(() => {
    const activities = dfg.nodes.filter((n) => n.kind === 'activity').sort((a, b) => b.count - a.count)
    const keepCount = Math.max(1, Math.ceil((activities.length * activityShare) / 100))
    const kept = new Set([...activities.slice(0, keepCount).map((n) => n.id), ...dfg.nodes.filter((n) => n.kind === 'event').map((n) => n.id)])
    const candidates = dfg.edges.filter((e) => kept.has(e.source) && kept.has(e.target)).sort((a, b) => b.count - a.count)
    const edgeCount = Math.max(1, Math.ceil((candidates.length * pathShare) / 100))
    const edges = candidates.slice(0, edgeCount)
    const connected = new Set(edges.flatMap((e) => [e.source, e.target]))
    const nodes = dfg.nodes.filter((n) => kept.has(n.id) && (connected.has(n.id) || n.kind === 'event'))

    const g = new dagre.graphlib.Graph({ multigraph: false })
    g.setGraph({ rankdir: 'TB', nodesep: 36, ranksep: 54, marginx: 20, marginy: 20 })
    g.setDefaultEdgeLabel(() => ({}))
    for (const n of nodes) {
      const width = n.kind === 'event' ? 90 : Math.max(150, Math.min(240, short(n.id).length * 7.5 + 40))
      g.setNode(n.id, { width, height: n.kind === 'event' ? 34 : NODE_H })
    }
    for (const e of edges) g.setEdge(e.source, e.target, { width: 46, height: 18, labelpos: 'c' })
    dagre.layout(g)
    const graph = g.graph()
    return { g, nodes, edges, width: (graph.width || 400) + 40, height: (graph.height || 300) + 40 }
  }, [dfg, activityShare, pathShare])

  // Fit the whole graph into the canvas whenever the layout changes.
  useEffect(() => {
    const box = scroller.current
    if (!box) return
    const scale = Math.min(1, (box.clientWidth - 24) / layout.width, (box.clientHeight - 24) / layout.height)
    setFit(Math.max(0.2, scale))
    setZoom(Math.max(0.2, scale))
  }, [layout])

  const maxNode = Math.max(1, ...layout.nodes.map((n) => n.count))
  const values = layout.edges.map((e) => edgeValue(e, metric) || 0)
  const maxEdge = Math.max(1, ...values)

  return (
    <div className="dfg-wrap">
      <div className="zoom-controls">
        <button onClick={() => setZoom((z) => Math.min(2.5, z + 0.1))}>+</button>
        <button onClick={() => setZoom(fit)} title="Fit to screen">fit</button>
        <button onClick={() => setZoom(1)}>1:1</button>
        <button onClick={() => setZoom((z) => Math.max(0.15, z - 0.1))}>−</button>
      </div>
      <div className="dfg-scroll" ref={scroller} onClick={() => onSelect(null)}>
        <svg style={{ margin: '0 auto', display: 'block' }} width={layout.width * zoom} height={layout.height * zoom} viewBox={`0 0 ${layout.width} ${layout.height}`}>
          <defs>
            <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="#5b738b" />
            </marker>
            <marker id="arrow-bad" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="#d0021b" />
            </marker>
          </defs>
          {layout.edges.map((e) => {
            const data = layout.g.edge(e.source, e.target) as { points: { x: number; y: number }[]; x: number; y: number }
            if (!data?.points) return null
            const points = data.points
            const d = points.reduce((path, p, i) => {
              if (i === 0) return `M ${p.x} ${p.y}`
              const prev = points[i - 1]
              const mx = (prev.x + p.x) / 2
              const my = (prev.y + p.y) / 2
              return i === points.length - 1 ? `${path} Q ${prev.x} ${prev.y} ${p.x} ${p.y}` : `${path} Q ${prev.x} ${prev.y} ${mx} ${my}`
            }, '')
            const value = edgeValue(e, metric) || 0
            const width = 1.2 + 7 * (value / maxEdge)
            const bad = conformanceColors && e.in_model === false
            const key = edgeKey(e)
            const isSelected = selected === key
            return (
              <g
                key={key}
                className="dfg-edge"
                onClick={(ev) => {
                  ev.stopPropagation()
                  onSelect(key)
                }}
              >
                <path d={d} fill="none" stroke="transparent" strokeWidth={14} />
                <path
                  d={d}
                  fill="none"
                  stroke={bad ? '#d0021b' : isSelected ? '#0a6ed1' : '#7b91a8'}
                  strokeWidth={width}
                  strokeDasharray={bad ? '6 4' : undefined}
                  markerEnd={bad ? 'url(#arrow-bad)' : 'url(#arrow)'}
                  opacity={isSelected ? 1 : 0.85}
                />
                <rect x={data.x - 23} y={data.y - 9} width={46} height={18} rx={9} className={`edge-label ${bad ? 'bad' : ''}`} />
                <text x={data.x} y={data.y + 4} textAnchor="middle" className="edge-text">
                  {format(edgeValue(e, metric), metric)}
                </text>
              </g>
            )
          })}
          {layout.nodes.map((n) => {
            const pos = layout.g.node(n.id) as { x: number; y: number; width: number; height: number }
            const isSelected = selected === n.id
            if (n.kind === 'event') {
              return (
                <g key={n.id} transform={`translate(${pos.x}, ${pos.y})`} className="dfg-node event">
                  <rect x={-pos.width / 2} y={-pos.height / 2} width={pos.width} height={pos.height} rx={pos.height / 2} />
                  <text textAnchor="middle" y={4}>
                    {n.id}
                  </text>
                </g>
              )
            }
            const intensity = n.count / maxNode
            const bad = conformanceColors && !n.in_model && dfg.level === 'business'
            const llm = n.id.startsWith('LLM')
            const error = n.id.startsWith('Tool error') || n.id.endsWith('(failed)') || n.id === 'LLM: error'
            const fill = error ? '#ffe5e5' : llm ? `rgba(122, 76, 196, ${0.12 + 0.45 * intensity})` : `rgba(10, 110, 209, ${0.1 + 0.55 * intensity})`
            return (
              <g
                key={n.id}
                transform={`translate(${pos.x}, ${pos.y})`}
                className={`dfg-node ${isSelected ? 'selected' : ''} ${bad ? 'bad' : ''}`}
                onClick={(ev) => {
                  ev.stopPropagation()
                  onSelect(n.id)
                }}
              >
                <title>{n.id}</title>
                <rect x={-pos.width / 2} y={-pos.height / 2} width={pos.width} height={pos.height} rx={8} fill={fill} />
                <text textAnchor="middle" y={-3} className="node-title">
                  {short(n.id)}
                </text>
                <text textAnchor="middle" y={14} className="node-value">
                  {format(nodeValue(n, metric), metric)}
                </text>
              </g>
            )
          })}
        </svg>
      </div>
    </div>
  )
}

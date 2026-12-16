import { useEffect, useRef } from 'react'
import NavigatedViewer from 'bpmn-js/lib/NavigatedViewer'
import type { Overview } from '../api'

interface Props {
  xml: string
  overlay: Overview['overlay']
  cases: number
}

type Element = { id: string; type: string; businessObject: { name?: string } }

const norm = (s: string | undefined) => (s || '').replace(/\s+/g, ' ').trim().toLowerCase()

/** Reference model with per-task and per-gateway statistics, like a Signavio model overlay. */
export default function BpmnOverlay({ xml, overlay, cases }: Props) {
  const container = useRef<HTMLDivElement>(null)
  const viewer = useRef<NavigatedViewer | null>(null)

  useEffect(() => {
    if (!container.current) return
    const instance = new NavigatedViewer({ container: container.current })
    viewer.current = instance
    return () => instance.destroy()
  }, [])

  useEffect(() => {
    const instance = viewer.current
    if (!instance || !xml) return
    let cancelled = false
    instance
      .importXML(xml)
      .catch((err: Error) => console.error('BPMN import failed', err))
      .then(() => {
      if (cancelled) return
      const canvas = instance.get('canvas') as {
        zoom: (z: string, center?: string) => void
        resized: () => void
        addMarker: (id: string, cls: string) => void
      }
      const overlays = instance.get('overlays') as {
        clear: () => void
        add: (id: string, o: { position: Record<string, number>; html: string }) => void
      }
      const registry = instance.get('elementRegistry') as { getAll: () => Element[] }
      overlays.clear()
      // Fit after the browser has laid out the container, otherwise the viewbox is off-screen.
      const fit = () => {
        canvas.resized()
        canvas.zoom('fit-viewport', 'auto')
      }
      requestAnimationFrame(fit)
      setTimeout(fit, 200)
      for (const [id, s] of Object.entries(overlay.tasks)) {
        const problems = s.skipped + s.wrong_branch
        canvas.addMarker(id, problems === 0 ? 'conf-ok' : problems / Math.max(1, s.required) > 0.2 ? 'conf-bad' : 'conf-warn')
        overlays.add(id, {
          position: { bottom: -6, left: -4 },
          html: `<div class="bpmn-badge">
            <span title="executions">▶ ${s.executions}</span>
            <span title="required for / executed in runs">${s.cases}/${s.required}</span>
            ${s.skipped ? `<span class="b-bad" title="required but skipped">skip ${s.skipped}</span>` : ''}
            ${s.wrong_branch ? `<span class="b-bad" title="executed although the case does not require it">wrong ${s.wrong_branch}</span>` : ''}
            ${s.repeated ? `<span class="b-warn" title="runs with repetitions">rep ${s.repeated}</span>` : ''}
          </div>`,
        })
      }
      for (const element of registry.getAll()) {
        if (!element.type.endsWith('Gateway')) continue
        const gateway = Object.values(overlay.gateways).find((g) => norm(g.label) === norm(element.businessObject.name))
        if (!gateway) continue
        const parts = Object.entries(gateway.checks)
          .filter(([, c]) => c.rate !== null)
          .map(([k, c]) => `<span class="${(c.rate ?? 0) < 95 ? 'b-bad' : ''}" title="${c.title}">${k} ${c.rate}%</span>`)
        overlays.add(element.id, {
          position: { top: -30, left: -20 },
          html: `<div class="bpmn-badge gateway">${parts.join('')}</div>`,
        })
      }
    })
    return () => {
      cancelled = true
    }
  }, [xml, overlay, cases])

  return <div className="bpmn-canvas" ref={container} />
}

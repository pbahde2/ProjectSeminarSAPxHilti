import { useEffect, useRef, useState } from 'react'
import NavigatedViewer from 'bpmn-js/lib/NavigatedViewer'
import 'bpmn-js/dist/assets/diagram-js.css'
import 'bpmn-js/dist/assets/bpmn-js.css'
import { api } from '../api'

/** Read-only view of knowledge/model.bpmn. Loaded on demand to keep the main bundle small. */
export default function BpmnDiagram() {
  const container = useRef<HTMLDivElement>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!container.current) return
    const viewer = new NavigatedViewer({ container: container.current })
    let cancelled = false
    api
      .get<string>('/api/bpmn')
      .then((xml) => viewer.importXML(xml))
      .then(() => {
        if (cancelled) return
        const canvas = viewer.get('canvas') as { resized: () => void; zoom: (z: string, c?: string) => void }
        const fit = () => {
          canvas.resized()
          canvas.zoom('fit-viewport', 'auto')
        }
        requestAnimationFrame(fit)
        setTimeout(fit, 200)
      })
      .catch((e: Error) => !cancelled && setError(e.message))
    return () => {
      cancelled = true
      viewer.destroy()
    }
  }, [])

  return (
    <>
      {error && <p className="note note-bad">{error}</p>}
      <div className="bpmn-canvas" ref={container} />
    </>
  )
}

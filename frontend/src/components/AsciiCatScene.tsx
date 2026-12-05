import { useEffect, useRef } from 'react'
import { CatScene } from '../features/landing/catScene'
export default function AsciiCatScene({ paused }: { paused: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null),
    scene = useRef<CatScene | null>(null)
  useEffect(() => {
    if (!canvas.current) return
    const engine = new CatScene(canvas.current)
    scene.current = engine
    return () => {
      engine.destroy()
      scene.current = null
    }
  }, [])
  useEffect(() => {
    scene.current?.setPaused(paused)
  }, [paused])
  return <canvas ref={canvas} className="ascii-cat-canvas" aria-hidden="true" />
}

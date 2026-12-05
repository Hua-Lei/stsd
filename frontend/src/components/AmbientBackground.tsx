import AsciiCatScene from './AsciiCatScene'
export default function AmbientBackground({
  scene,
  cats = false,
  paused = false,
}: {
  scene: string
  cats?: boolean
  paused?: boolean
}) {
  return (
    <div className="ambient-scene" aria-hidden="true">
      <div key={scene} className="ambient-motion">
        <div className="ambient-orb orb-a" />
        <div className="ambient-orb orb-b" />
        <div className="ambient-orb orb-c" />
        <div className="ambient-orb orb-d" />
      </div>
      {cats && <AsciiCatScene paused={paused} />}
    </div>
  )
}

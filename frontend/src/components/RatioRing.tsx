interface RatioRingProps {
  percent: number
}

const RADIUS = 42
const CIRCUMFERENCE = 2 * Math.PI * RADIUS

/**
 * 测试通过比例环：红色整环作底，绿色从顶部出发沿逆时针方向覆盖。
 * Ant Design 的 Progress 只支持顺时针，因此这里直接画 SVG。
 */
export default function RatioRing({ percent }: RatioRingProps) {
  const value = Math.max(0, Math.min(100, percent))
  const greenLength = (CIRCUMFERENCE * value) / 100

  return (
    <svg
      className="ratio-ring"
      viewBox="0 0 100 100"
      role="img"
      aria-label={`测试通过 ${Math.round(value)}%`}
    >
      <circle
        cx="50"
        cy="50"
        r={RADIUS}
        fill="none"
        stroke="#de8a9c"
        strokeWidth="9"
      />
      {value > 0 && (
        <g transform="translate(50 50) scale(-1 1) rotate(-90)">
          <circle
            className="ratio-ring-value"
            cx="0"
            cy="0"
            r={RADIUS}
            fill="none"
            stroke="#69b9b0"
            strokeWidth="9"
            strokeLinecap="round"
            strokeDasharray={`${greenLength} ${CIRCUMFERENCE}`}
          />
        </g>
      )}
      <text x="50" y="50" textAnchor="middle" dominantBaseline="central">
        {Math.round(value)}%
      </text>
    </svg>
  )
}

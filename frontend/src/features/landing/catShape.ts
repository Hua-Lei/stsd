export const CAT_WIDTH = 300
export const CAT_HEIGHT = 210
export const PAW_GROUND = 166
export const STRIDE = 30
export const WALK_FRAMES = 32
export const SIT_FRAMES = 12
export const STRETCH_FRAMES = 17
export const RISE_FRAMES = 8

export type CatPose = 'walk' | 'sit' | 'stretch' | 'rise'

export interface CatMask {
  shade: Uint8Array
  alpha: Uint8Array
}

type Point = [number, number]

const TAU = Math.PI * 2
const STANCE = 0.68
const smooth = (t: number) => t * t * (3 - 2 * t)
const lerp = (a: number, b: number, t: number) => a + (b - a) * t
const mix = (a: Point, b: Point, t: number): Point => [lerp(a[0], b[0], t), lerp(a[1], b[1], t)]

/** 站姿、坐姿与伸懒腰时的躯干轮廓；三者点数一致，便于连续插值。 */
const STAND_BODY: Point[] = [
  [112, 76],
  [142, 63],
  [176, 60],
  [208, 66],
  [225, 80],
  [229, 100],
  [216, 113],
  [184, 118],
  [150, 120],
  [122, 113],
]
const SIT_BODY: Point[] = [
  [104, 138],
  [112, 108],
  [140, 88],
  [176, 74],
  [206, 73],
  [224, 90],
  [228, 112],
  [212, 136],
  [180, 154],
  [142, 158],
]
const STRETCH_BODY: Point[] = [
  [112, 76],
  [142, 63],
  [176, 61],
  [206, 72],
  [234, 92],
  [252, 112],
  [244, 126],
  [208, 128],
  [166, 124],
  [124, 113],
]

/** 尾巴始终留一个松散的 S 弯：站立时下垂后回勾，坐下时贴地绕到身前。 */
const STAND_TAIL: Point[] = [
  [108, 84],
  [97, 94],
  [86, 108],
  [70, 117],
  [56, 116],
  [46, 108],
  [42, 96],
  [47, 87],
]
const SIT_TAIL: Point[] = [
  [106, 132],
  [94, 140],
  [82, 148],
  [70, 154],
  [72, 159],
  [86, 161],
  [106, 161],
  [128, 158],
]
const STRETCH_TAIL: Point[] = [
  [108, 82],
  [94, 86],
  [80, 92],
  [66, 94],
  [54, 90],
  [44, 82],
  [38, 72],
  [41, 63],
]

const HEAD_STAND: Point = [252, 50]
const HEAD_SIT: Point = [246, 52]
const HEAD_STRETCH: Point = [264, 78]
const NECK_STAND: Point = [214, 82]
const NECK_SIT: Point = [213, 90]
const NECK_STRETCH: Point = [236, 100]

const catmull = (p0: Point, p1: Point, p2: Point, p3: Point, t: number): Point => {
  const t2 = t * t
  const t3 = t2 * t
  return [
    0.5 *
      (2 * p1[0] +
        (-p0[0] + p2[0]) * t +
        (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
        (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3),
    0.5 *
      (2 * p1[1] +
        (-p0[1] + p2[1]) * t +
        (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
        (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3),
  ]
}

const sampleCurve = (points: Point[], steps = 7): Point[] => {
  const sampled: Point[] = []
  for (let i = 0; i < points.length - 1; i++) {
    const p0 = points[Math.max(0, i - 1)]
    const p1 = points[i]
    const p2 = points[i + 1]
    const p3 = points[Math.min(points.length - 1, i + 2)]
    for (let step = 0; step < steps; step++) sampled.push(catmull(p0, p1, p2, p3, step / steps))
  }
  sampled.push(points[points.length - 1])
  return sampled
}

const closedCurve = (points: Point[]): Path2D => {
  const path = new Path2D()
  const count = points.length
  path.moveTo(...points[0])
  for (let i = 0; i < count; i++) {
    const p0 = points[(i - 1 + count) % count]
    const p1 = points[i]
    const p2 = points[(i + 1) % count]
    const p3 = points[(i + 2) % count]
    path.bezierCurveTo(
      p1[0] + (p2[0] - p0[0]) / 6,
      p1[1] + (p2[1] - p0[1]) / 6,
      p2[0] - (p3[0] - p1[0]) / 6,
      p2[1] - (p3[1] - p1[1]) / 6,
      p2[0],
      p2[1],
    )
  }
  return path
}

/** 侧面猫形。walk、sit、stretch、rise 共用一套骨架，端点姿态一致，切换时不跳变。 */
export class CatShapes {
  private canvas = document.createElement('canvas')
  private context: CanvasRenderingContext2D
  private cache = new Map<string, CatMask>()
  constructor() {
    this.canvas.width = CAT_WIDTH
    this.canvas.height = CAT_HEIGHT
    this.context = this.canvas.getContext('2d', { willReadFrequently: true })!
  }
  get(pose: CatPose, frame: number, coat: number): CatMask {
    const key = `${pose}:${frame}:${coat}`
    const cached = this.cache.get(key)
    if (cached) return cached
    this.paint(pose, frame, coat)
    const pixels = this.context.getImageData(0, 0, CAT_WIDTH, CAT_HEIGHT).data
    const shade = new Uint8Array(CAT_WIDTH * CAT_HEIGHT)
    const alpha = new Uint8Array(shade.length)
    for (let i = 0; i < shade.length; i++) {
      shade[i] = pixels[i * 4]
      alpha[i] = pixels[i * 4 + 3]
    }
    const result = { shade, alpha }
    this.cache.set(key, result)
    return result
  }
  private paint(pose: CatPose, frame: number, coat: number) {
    const ctx = this.context
    ctx.clearRect(0, 0, CAT_WIDTH, CAT_HEIGHT)
    ctx.lineCap = 'round'
    ctx.lineJoin = 'round'

    let u = 0
    let phase: number | null = null
    let stretch = 0
    let idle = 0
    if (pose === 'walk') phase = frame / WALK_FRAMES
    else if (pose === 'sit') {
      u = 1
      idle = frame / SIT_FRAMES
    } else if (pose === 'rise') {
      u = 1 - frame / (RISE_FRAMES - 1)
      phase = 0
    } else {
      const half = (STRETCH_FRAMES - 1) / 2
      const t = frame <= half ? frame / half : (STRETCH_FRAMES - 1 - frame) / half
      stretch = smooth(t)
      phase = 0
    }
    const bob = phase !== null ? Math.sin(phase * TAU * 2) * 1.2 : 0
    const breath = Math.sin(idle * TAU) * 0.9

    const body = STAND_BODY.map((point, index) => {
      const upright = mix(point, SIT_BODY[index], u)
      const bow = mix(upright, STRETCH_BODY[index], stretch)
      return [bow[0], bow[1] + bob + breath] as Point
    })
    const tailBase = STAND_TAIL.map((point, index) => {
      const upright = mix(point, SIT_TAIL[index], u)
      const bow = mix(upright, STRETCH_TAIL[index], stretch)
      const weight = Math.pow(index / (STAND_TAIL.length - 1), 1.4)
      const wave = phase !== null ? phase : idle
      return [
        bow[0] - Math.sin(wave * TAU) * 2.6 * weight,
        bow[1] + Math.cos(wave * TAU) * 1.1 * weight + bob * 0.3,
      ] as Point
    })
    const head = mix(mix(HEAD_STAND, HEAD_SIT, u), HEAD_STRETCH, stretch)
    head[1] += bob * 0.6 + breath
    const neck = mix(mix(NECK_STAND, NECK_SIT, u), NECK_STRETCH, stretch)
    neck[1] += bob * 0.4

    const swingAt = (offset: number) => {
      if (phase === null) return { reach: 0, lift: 0 }
      const cycle = (phase + offset) % 1
      const swing =
        cycle < STANCE ? 1 - (cycle / STANCE) * 2 : -1 + smooth((cycle - STANCE) / (1 - STANCE)) * 2
      const lift = cycle < STANCE ? 0 : Math.sin(((cycle - STANCE) / (1 - STANCE)) * Math.PI) * 14
      return {
        reach: ((swing * STRIDE * STANCE) / 2) * (1 - u),
        lift: lift * (1 - u),
      }
    }

    const stroke = (points: Point[], width: number, shade: number) => {
      ctx.beginPath()
      ctx.moveTo(...points[0])
      for (const point of points.slice(1)) ctx.lineTo(...point)
      ctx.lineWidth = width
      ctx.strokeStyle = `rgb(${shade},${shade},${shade})`
      ctx.stroke()
    }
    const ellipse = (x: number, y: number, rx: number, ry: number, shade: number) => {
      ctx.beginPath()
      ctx.ellipse(x, y, rx, ry, 0, 0, TAU)
      ctx.fillStyle = `rgb(${shade},${shade},${shade})`
      ctx.fill()
    }
    const taperedTail = (points: Point[]) => {
      const sampled = sampleCurve(points, 7)
      for (let i = 0; i < sampled.length - 1; i++) {
        const t = i / (sampled.length - 1)
        ctx.beginPath()
        ctx.moveTo(...sampled[i])
        ctx.lineTo(...sampled[i + 1])
        ctx.lineWidth = lerp(5, 1.5, t)
        const shade = Math.round(lerp(116, 168, t))
        ctx.strokeStyle = `rgb(${shade},${shade},${shade})`
        ctx.stroke()
      }
    }
    const frontLeg = (far: boolean) => {
      const { reach, lift } = swingAt(far ? 0.5 : 0)
      const topX = lerp(lerp(218, 223, u), 238, stretch) + (far ? -7 : 0)
      const topY = lerp(lerp(90, 112, u), 120, stretch)
      const baseFoot = lerp(lerp(226, 230, u), 262, stretch) + (far ? -4 : 0)
      const footX = baseFoot + reach
      const footY = PAW_GROUND - lift - (far ? 5 : 0)
      const kneeX = footX - 5 - stretch * 3
      const kneeY = lerp(topY, footY, 0.55)
      const shade = far ? 90 : 132
      stroke(
        [
          [topX, topY],
          [kneeX, kneeY],
          [footX - 2, footY - 9 - lift * 0.2],
          [footX, footY],
        ],
        far ? 4.6 : 6.2,
        shade,
      )
      ellipse(footX + 3, footY - 1.5, far ? 4.4 : 5.4, 2.8, shade)
    }
    const rearLeg = (far: boolean) => {
      const { reach, lift } = swingAt(far ? 0.75 : 0.25)
      const hip = mix(mix([130, 96], [128, 122], u), [124, 90], stretch)
      const hock = mix(mix([152, 126], [154, 146], u), [150, 120], stretch)
      const ankle = mix(mix([136, 150], [158, 158], u), [140, 148], stretch)
      const baseFoot = lerp(lerp(138, 164, u), 150, stretch) + (far ? -5 : 0)
      const footX = baseFoot + reach
      const footY = PAW_GROUND - lift - (far ? 5 : 0)
      const shade = far ? 86 : 128
      stroke(
        [
          [hip[0] + (far ? -7 : 0), hip[1]],
          [hock[0] + (far ? -7 : 0), hock[1]],
          [ankle[0] + (far ? -5 : 0), ankle[1] - lift * 0.4],
          [footX, footY],
        ],
        far ? 5.8 : 7.6,
        shade,
      )
      ellipse(footX + 3, footY - 1.5, far ? 4.8 : 5.8, 2.9, shade)
    }

    rearLeg(true)
    frontLeg(true)
    taperedTail(tailBase)

    const bodyPath = closedCurve(body)
    const minY = Math.min(...body.map((point) => point[1]))
    const maxY = Math.max(...body.map((point) => point[1]))
    const fur = ctx.createLinearGradient(0, minY, 0, maxY)
    fur.addColorStop(0, '#d9d9d9')
    fur.addColorStop(0.32, '#b9b9b9')
    fur.addColorStop(0.7, '#909090')
    fur.addColorStop(1, '#656565')
    ctx.fillStyle = fur
    ctx.fill(bodyPath)
    ctx.save()
    ctx.clip(bodyPath)
    const haunch = mix(mix([126, 86], [132, 126], u), [126, 82], stretch)
    const hipLight = ctx.createRadialGradient(haunch[0], haunch[1], 2, haunch[0], haunch[1], 30)
    hipLight.addColorStop(0, '#cfcfcf')
    hipLight.addColorStop(1, '#858585')
    ctx.fillStyle = hipLight
    ctx.beginPath()
    ctx.ellipse(haunch[0], haunch[1], 24, 29, 0, 0, TAU)
    ctx.fill()
    if (coat) {
      const top = lerp(lerp(62, 78, u), 66, stretch) + bob + breath
      const left = lerp(lerp(148, 150, u), 156, stretch)
      for (let i = 0; i < 5; i++)
        stroke(
          [
            [left + i * 11, top + 2],
            [left + i * 11 + 6, top + 14],
            [left + i * 11 + 3, top + 26],
          ],
          2.3,
          139,
        )
    }
    ctx.restore()

    const haunchCenter = mix(mix([132, 106], [134, 130], u), [129, 104], stretch)
    const haunchSize = mix(mix([16, 22] as Point, [30, 27] as Point, u), [15, 21], stretch)
    ellipse(haunchCenter[0], haunchCenter[1], haunchSize[0], haunchSize[1], 150)

    // 脖子用锥形笔画连接肩部和头部，伸懒腰时随身体一起向前探。
    const neckRows = sampleCurve([neck, mix(neck, head, 0.7)], 6)
    for (let i = 0; i < neckRows.length - 1; i++) {
      const t = i / (neckRows.length - 1)
      ctx.beginPath()
      ctx.moveTo(...neckRows[i])
      ctx.lineTo(...neckRows[i + 1])
      ctx.lineWidth = lerp(30, 21, t)
      const shade = Math.round(lerp(138, 166, t))
      ctx.strokeStyle = `rgb(${shade},${shade},${shade})`
      ctx.stroke()
    }

    frontLeg(false)
    rearLeg(false)

    ctx.save()
    ctx.translate(head[0], head[1])
    ctx.rotate(-stretch * 0.34)
    const cx = 0
    const cy = 0
    const face = new Path2D()
    face.moveTo(cx - 19, cy + 6)
    face.bezierCurveTo(cx - 25, cy - 2, cx - 21, cy - 16, cx - 10, cy - 20)
    face.lineTo(cx - 13, cy - 36)
    face.lineTo(cx - 1, cy - 24)
    face.lineTo(cx + 8, cy - 36)
    face.lineTo(cx + 14, cy - 21)
    face.bezierCurveTo(cx + 22, cy - 20, cx + 27, cy - 8, cx + 24, cy + 1)
    face.lineTo(cx + 28, cy + 4)
    face.bezierCurveTo(cx + 23, cy + 13, cx + 12, cy + 15, cx + 1, cy + 13)
    face.bezierCurveTo(cx - 9, cy + 15, cx - 17, cy + 13, cx - 19, cy + 6)
    face.closePath()
    const mask = ctx.createLinearGradient(cx, cy - 30, cx, cy + 16)
    mask.addColorStop(0, '#d8d8d8')
    mask.addColorStop(0.45, '#b6b6b6')
    mask.addColorStop(1, '#8f8f8f')
    ctx.fillStyle = mask
    ctx.fill(face)
    stroke(
      [
        [cx - 4, cy - 22],
        [cx - 9, cy - 32],
        [cx - 12, cy - 33],
      ],
      2,
      112,
    )
    stroke(
      [
        [cx + 8, cy - 22],
        [cx + 11, cy - 31],
      ],
      1.6,
      118,
    )
    ellipse(cx + 8, cy - 3, 1.9, 2.2, 24)
    ellipse(cx + 26, cy + 4, 1.2, 1.5, 30)
    stroke(
      [
        [cx + 23, cy + 8],
        [cx + 36, cy + 4],
      ],
      1,
      126,
    )
    stroke(
      [
        [cx + 23, cy + 9],
        [cx + 37, cy + 9],
      ],
      1,
      126,
    )
    stroke(
      [
        [cx + 23, cy + 10],
        [cx + 35, cy + 14],
      ],
      1,
      132,
    )
    stroke(
      [
        [cx + 24, cy + 6],
        [cx + 22, cy + 11],
      ],
      1,
      120,
    )
    ctx.restore()
  }
}

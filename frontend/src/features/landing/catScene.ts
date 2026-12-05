import {
  CAT_HEIGHT,
  CAT_WIDTH,
  CatPose,
  CatShapes,
  PAW_GROUND,
  RISE_FRAMES,
  SIT_FRAMES,
  STRETCH_FRAMES,
  STRIDE,
  WALK_FRAMES,
} from './catShape'

type CatState = 'walk' | 'sit-down' | 'sit' | 'stand-up' | 'stretch' | 'stand'

type Cat = {
  x: number
  ground: number
  size: number
  depth: number
  direction: 1 | -1
  speed: number
  phase: number
  coat: number
  state: CatState
  timer: number
  idleTime: number
  stretchTime: number
  actionSeq: number
  wantPause: boolean
  seed: number
}

const SIT_TRANSITION = 0.45
const STRETCH_DURATION = 1.8
const STAND_HOLD = 0.6
const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value))
const noise = (x: number, y: number) => {
  const n = Math.sin(x * 127.1 + y * 311.7) * 43758.5453
  return n - Math.floor(n)
}
const LETTERS = ['.', ':;', 'ilt', 'tf', 'sx', 'SX', 'X8%', '#@']

/**
 * 五只猫分居不同景深：越远的猫越小、越淡、走得越慢，近处的猫可以从画面边缘走进走出。
 * 猫在画面外用换边代替折返，行走、停下、起身之间用同一套骨架姿态衔接，因此循环播放不跳变。
 */
export class CatScene {
  private context: CanvasRenderingContext2D
  private shapes = new CatShapes()
  private cats: Cat[] = [
    {
      x: 0.14,
      ground: 0.27,
      size: 0.87,
      depth: 0.5,
      direction: 1,
      speed: 14,
      phase: 0.18,
      coat: 1,
      state: 'walk',
      timer: 7,
      idleTime: 0,
      stretchTime: 0,
      actionSeq: 0,
      wantPause: false,
      seed: 1,
    },
    {
      x: 0.63,
      ground: 0.4,
      size: 1.02,
      depth: 0.62,
      direction: -1,
      speed: 16,
      phase: 0.42,
      coat: 0,
      state: 'sit',
      timer: 6,
      idleTime: 0,
      stretchTime: 0,
      actionSeq: 1,
      wantPause: false,
      seed: 2,
    },
    {
      x: -0.12,
      ground: 0.56,
      size: 1.2,
      depth: 0.74,
      direction: 1,
      speed: 18,
      phase: 0.08,
      coat: 1,
      state: 'walk',
      timer: 9,
      idleTime: 0,
      stretchTime: 0,
      actionSeq: 2,
      wantPause: false,
      seed: 3,
    },
    {
      x: 0.46,
      ground: 0.74,
      size: 1.42,
      depth: 0.88,
      direction: -1,
      speed: 20,
      phase: 0.66,
      coat: 0,
      state: 'stretch',
      timer: STRETCH_DURATION,
      idleTime: 0,
      stretchTime: 0,
      actionSeq: 0,
      wantPause: false,
      seed: 4,
    },
    {
      x: 0.74,
      ground: 0.95,
      size: 1.68,
      depth: 1,
      direction: 1,
      speed: 22,
      phase: 0.31,
      coat: 0,
      state: 'walk',
      timer: 11,
      idleTime: 0,
      stretchTime: 0,
      actionSeq: 1,
      wantPause: false,
      seed: 5,
    },
  ]
  private width = 0
  private height = 0
  private scale = 1
  private cellWidth = 14
  private cellHeight = 20
  private raf = 0
  private previous = 0
  private time = 0
  private paused = false
  private observer: ResizeObserver
  private motion = window.matchMedia('(prefers-reduced-motion: reduce)')
  private disposed = false
  constructor(private canvas: HTMLCanvasElement) {
    this.context = canvas.getContext('2d')!
    this.observer = new ResizeObserver(this.resize)
    this.observer.observe(canvas)
    this.motion.addEventListener('change', this.schedule)
    document.addEventListener('visibilitychange', this.schedule)
    this.resize()
  }
  private resize = () => {
    const bounds = this.canvas.getBoundingClientRect()
    this.width = Math.round(bounds.width)
    this.height = Math.round(bounds.height)
    if (!this.width || !this.height) return
    const ratio = Math.min(devicePixelRatio || 1, 2)
    this.canvas.width = Math.round(this.width * ratio)
    this.canvas.height = Math.round(this.height * ratio)
    this.context.setTransform(ratio, 0, 0, ratio, 0, 0)
    this.scale = clamp(this.width / 1440, 0.72, 1.3)
    this.cellWidth = this.width < 600 ? 11 : 14
    this.cellHeight = this.width < 600 ? 16 : 20
    this.draw()
    this.schedule()
  }
  setPaused(value: boolean) {
    this.paused = value
    this.schedule()
  }
  private schedule = () => {
    cancelAnimationFrame(this.raf)
    this.previous = 0
    if (this.disposed) return
    if (this.paused || this.motion.matches || document.hidden) {
      this.draw()
      return
    }
    this.raf = requestAnimationFrame(this.tick)
  }
  private tick = (stamp: number) => {
    if (this.disposed) return
    if (!this.previous) this.previous = stamp
    const delta = (stamp - this.previous) / 1000
    if (delta >= 1 / 24) {
      this.previous = stamp
      this.step(Math.min(delta, 0.08))
      this.draw()
    }
    this.raf = requestAnimationFrame(this.tick)
  }
  private step(delta: number) {
    this.time += delta
    for (const cat of this.cats) {
      cat.timer -= delta
      switch (cat.state) {
        case 'walk': {
          const travel = delta * cat.speed
          const before = cat.phase
          cat.phase = (cat.phase + travel / STRIDE) % 1
          cat.x += (cat.direction * travel * cat.size * this.scale) / this.width
          this.wrap(cat)
          if (cat.timer <= 0) cat.wantPause = true
          if (cat.wantPause && cat.phase < before) {
            cat.phase = 0
            cat.wantPause = false
            cat.actionSeq++
            if (cat.actionSeq % 3 === 0) {
              cat.state = 'stretch'
              cat.timer = STRETCH_DURATION
              cat.stretchTime = 0
            } else {
              cat.state = 'sit-down'
              cat.timer = SIT_TRANSITION
            }
          }
          break
        }
        case 'sit-down':
          if (cat.timer <= 0) {
            cat.state = 'sit'
            cat.timer = 3.5 + noise(cat.seed, this.time) * 3
            cat.idleTime = 0
          }
          break
        case 'sit':
          cat.idleTime += delta
          if (cat.timer <= 0) {
            cat.state = 'stand-up'
            cat.timer = SIT_TRANSITION
          }
          break
        case 'stand-up':
          if (cat.timer <= 0) {
            cat.state = 'stand'
            cat.timer = STAND_HOLD
          }
          break
        case 'stretch':
          cat.stretchTime += delta
          if (cat.timer <= 0) {
            cat.state = 'walk'
            cat.phase = 0
            cat.timer = 6 + noise(cat.seed, this.time) * 6
          }
          break
        case 'stand':
          if (cat.timer <= 0) {
            cat.state = 'walk'
            cat.phase = 0
            cat.timer = 6 + noise(cat.seed, this.time) * 7
          }
          break
      }
    }
  }
  private wrap(cat: Cat) {
    if (!this.width) return
    const sprite = (CAT_WIDTH * cat.size * this.scale) / this.width
    if (cat.direction === 1 && cat.x > 1.04) cat.x = -sprite - 0.04
    else if (cat.direction === -1 && cat.x + sprite < -0.04) cat.x = 1.04
  }
  private pose(cat: Cat): { pose: CatPose; frame: number } {
    switch (cat.state) {
      case 'walk':
        return {
          pose: 'walk',
          frame: Math.min(WALK_FRAMES - 1, Math.floor(cat.phase * WALK_FRAMES)),
        }
      case 'sit-down': {
        const progress = clamp(1 - cat.timer / SIT_TRANSITION, 0, 1)
        return { pose: 'rise', frame: Math.round((1 - progress) * (RISE_FRAMES - 1)) }
      }
      case 'sit':
        return { pose: 'sit', frame: Math.floor((cat.idleTime * 8) % SIT_FRAMES) }
      case 'stand-up': {
        const progress = clamp(1 - cat.timer / SIT_TRANSITION, 0, 1)
        return { pose: 'rise', frame: Math.round(progress * (RISE_FRAMES - 1)) }
      }
      case 'stretch': {
        const progress = clamp(cat.stretchTime / STRETCH_DURATION, 0, 1)
        return {
          pose: 'stretch',
          frame: Math.min(STRETCH_FRAMES - 1, Math.floor(progress * STRETCH_FRAMES)),
        }
      }
      case 'stand':
        return { pose: 'walk', frame: 0 }
    }
  }
  private draw() {
    if (!this.width || !this.height) return
    const ctx = this.context
    const cw = this.cellWidth
    const ch = this.cellHeight
    ctx.clearRect(0, 0, this.width, this.height)
    ctx.strokeStyle = 'rgba(94,108,127,.095)'
    ctx.lineWidth = 0.6
    ctx.beginPath()
    for (let x = 0; x < this.width; x += cw) {
      ctx.moveTo(x + 0.5, 0)
      ctx.lineTo(x + 0.5, this.height)
    }
    for (let y = 0; y < this.height; y += ch) {
      ctx.moveTo(0, y + 0.5)
      ctx.lineTo(this.width, y + 0.5)
    }
    ctx.stroke()
    ctx.font = `${this.width < 600 ? 11 : 13}px "Cascadia Code",Consolas,monospace`
    ctx.textBaseline = 'middle'
    ctx.textAlign = 'center'
    for (let row = 0; row < this.height / ch; row++)
      for (let col = 0; col < this.width / cw; col++) {
        if (noise(col, row) > 0.973) {
          ctx.fillStyle = 'rgba(79,96,116,.17)'
          ctx.fillText('.', col * cw + cw / 2, row * ch + ch / 2)
        }
      }
    const ordered = [...this.cats].sort((a, b) => a.ground - b.ground)
    for (const cat of ordered) {
      const size = cat.size * this.scale
      const left = cat.x * this.width
      const ground = this.height * cat.ground
      const top = ground - PAW_GROUND * size
      const { pose, frame } = this.pose(cat)
      const mask = this.shapes.get(pose, frame, cat.coat)
      const firstCol = Math.max(0, Math.floor(left / cw))
      const lastCol = Math.min(
        Math.ceil(this.width / cw),
        Math.ceil((left + CAT_WIDTH * size) / cw),
      )
      const firstRow = Math.max(0, Math.floor(top / ch))
      const lastRow = Math.min(
        Math.ceil(this.height / ch),
        Math.ceil((top + CAT_HEIGHT * size) / ch),
      )
      // 接触阴影与脚掌共用地面基准，近侧腿更长，远侧腿向后上方收。
      for (
        let row = Math.max(0, Math.floor((ground - 3) / ch));
        row < Math.ceil((ground + 13) / ch);
        row++
      )
        for (let col = firstCol; col < lastCol; col++) {
          const x = (col * cw + cw / 2 - left) / size
          const y = row * ch + ch / 2 - ground
          const shade =
            (Math.exp(-Math.pow((x - 136) / 13, 2)) + Math.exp(-Math.pow((x - 228) / 13, 2))) *
            Math.exp(-Math.pow(y / 7, 2)) *
            0.1 *
            cat.depth
          if (shade > 0.015) {
            ctx.fillStyle = `rgba(43,50,60,${shade})`
            ctx.fillRect(col * cw + 0.7, row * ch + 0.7, cw - 1.4, ch - 1.4)
          }
        }
      for (let row = firstRow; row < lastRow; row++)
        for (let col = firstCol; col < lastCol; col++) {
          let coverage = 0
          let luminance = 0
          const modelX = (col * cw + cw / 2 - left) / size
          const modelY = (row * ch + ch / 2 - top) / size
          for (const [dx, dy] of [
            [-0.28, -0.26],
            [0.28, -0.26],
            [-0.28, 0.26],
            [0.28, 0.26],
            [0, 0],
          ]) {
            let x = Math.floor(modelX + (dx * cw) / size)
            const y = Math.floor(modelY + (dy * ch) / size)
            if (cat.direction === -1) x = CAT_WIDTH - 1 - x
            if (x < 0 || x >= CAT_WIDTH || y < 0 || y >= CAT_HEIGHT) continue
            const k = y * CAT_WIDTH + x
            const a = mask.alpha[k] / 255
            coverage += a
            luminance += mask.shade[k] * a
          }
          if (coverage < 0.4) continue
          luminance /= coverage
          coverage /= 5
          const darkness = clamp((234 - luminance) / 175, 0.05, 1)
          // 浅色格子沿用原来的冷灰，越深的格子越接近炭灰。
          const opacity = (0.14 + darkness * 0.46) * coverage * cat.depth
          const red = Math.round(60 + (42 - 60) * darkness)
          const green = Math.round(77 + (46 - 77) * darkness)
          const blue = Math.round(97 + (52 - 97) * darkness)
          ctx.fillStyle = `rgba(${red},${green},${blue},${opacity})`
          ctx.fillRect(col * cw + 0.7, row * ch + 0.7, cw - 1.4, ch - 1.4)
          const ramp = LETTERS[clamp(Math.floor(darkness * 8), 0, 7)]
          const character =
            ramp[Math.floor(noise(Math.floor(modelX / 4), Math.floor(modelY / 5)) * ramp.length)]
          ctx.fillStyle =
            darkness > 0.32
              ? `rgba(255,255,255,${(0.53 + darkness * 0.4) * coverage * cat.depth})`
              : `rgba(73,91,111,${0.55 * coverage * cat.depth})`
          ctx.fillText(character, col * cw + cw / 2, row * ch + ch / 2 + 0.3)
        }
    }
    this.canvas.dataset.ready = 'true'
  }
  destroy() {
    this.disposed = true
    cancelAnimationFrame(this.raf)
    this.observer.disconnect()
    this.motion.removeEventListener('change', this.schedule)
    document.removeEventListener('visibilitychange', this.schedule)
  }
}

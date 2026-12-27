import type { PerfDiffView, PerformanceMetricsView } from '../features/task/types'

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function formatPct(rate: number): string {
  return `${(rate * 100).toFixed(2)}%`
}

function DeltaPill({
  deltaPct,
  higherIsBetter,
}: {
  deltaPct: number | null
  higherIsBetter: boolean
}) {
  if (deltaPct === null) return <span className="perf-status-pill is-neutral">—</span>
  const sign = deltaPct > 0 ? '+' : ''
  const improved = higherIsBetter ? deltaPct > 0 : deltaPct < 0
  const degraded = higherIsBetter ? deltaPct < 0 : deltaPct > 0
  const tone = improved ? 'is-ok' : degraded ? 'is-bad' : 'is-neutral'
  return (
    <span className={`perf-status-pill ${tone}`}>
      {sign}
      {deltaPct.toFixed(1)}%
    </span>
  )
}

export function PerfMetricsPanel({ metrics }: { metrics: PerformanceMetricsView }) {
  const passedThresholds = metrics.thresholds_total - metrics.thresholds_failed
  const thresholdTone =
    metrics.thresholds_total === 0
      ? 'is-neutral'
      : metrics.thresholds_failed > 0
        ? 'is-bad'
        : 'is-ok'

  return (
    <section className="perf-metrics-card" aria-label="性能指标摘要">
      <div className="perf-metrics-header">
        <h4 className="perf-metrics-title">
          <span>性能指标摘要</span>
          <span className="perf-tool-badge">{metrics.tool.toUpperCase()}</span>
        </h4>
        <span className={`perf-status-pill ${thresholdTone}`}>
          {metrics.thresholds_total > 0
            ? `阈值 ${passedThresholds}/${metrics.thresholds_total} 通过`
            : '未配置阈值'}
        </span>
      </div>
      <div className="perf-kpi-grid">
        <div className="perf-kpi-tile">
          <span className="perf-kpi-label">吞吐量 (RPS)</span>
          <span className="perf-kpi-value">{metrics.rps.toFixed(2)} req/s</span>
          <span className="perf-kpi-sub">总请求 {metrics.requests_total}</span>
        </div>
        <div className="perf-kpi-tile">
          <span className="perf-kpi-label">错误率</span>
          <span
            className={`perf-kpi-value ${metrics.error_rate > 0 ? 'is-bad' : 'is-ok'}`}
          >
            {formatPct(metrics.error_rate)}
          </span>
          <span className="perf-kpi-sub">失败 {metrics.failed_requests} 次</span>
        </div>
        <div className="perf-kpi-tile">
          <span className="perf-kpi-label">P95 / P99 耗时</span>
          <span className="perf-kpi-value">
            {metrics.p95_ms.toFixed(1)} / {metrics.p99_ms.toFixed(1)} ms
          </span>
          <span className="perf-kpi-sub">P90 {metrics.p90_ms.toFixed(1)} ms</span>
        </div>
        <div className="perf-kpi-tile">
          <span className="perf-kpi-label">平均 / 中位耗时</span>
          <span className="perf-kpi-value">{metrics.avg_ms.toFixed(1)} ms</span>
          <span className="perf-kpi-sub">
            Med {metrics.med_ms.toFixed(1)} · Max {metrics.max_ms.toFixed(1)} ms
          </span>
        </div>
        <div className="perf-kpi-tile">
          <span className="perf-kpi-label">并发 / 迭代</span>
          <span className="perf-kpi-value">{metrics.vus_max} VUs</span>
          <span className="perf-kpi-sub">迭代 {metrics.iterations} 次</span>
        </div>
        <div className="perf-kpi-tile">
          <span className="perf-kpi-label">网络流量 (收 / 发)</span>
          <span className="perf-kpi-value">{formatBytes(metrics.data_received_bytes)}</span>
          <span className="perf-kpi-sub">
            发 {formatBytes(metrics.data_sent_bytes)} · Min {metrics.min_ms.toFixed(1)} ms
          </span>
        </div>
      </div>
    </section>
  )
}

export function PerfDiffPanel({ diff }: { diff: PerfDiffView }) {
  const errTone =
    diff.error_rate_delta < 0 ? 'is-ok' : diff.error_rate_delta > 0 ? 'is-bad' : 'is-neutral'

  return (
    <section className="perf-metrics-card" aria-label="性能回归对比">
      <div className="perf-metrics-header">
        <h4 className="perf-metrics-title">
          <span>性能回归对比</span>
          <span className="perf-tool-badge">基准 → 回归</span>
        </h4>
      </div>
      <div className="perf-diff-grid">
        <div className="perf-kpi-tile">
          <span className="perf-kpi-label">吞吐量 (RPS)</span>
          <span className="perf-kpi-value">
            <span>
              {diff.base_rps.toFixed(1)} → {diff.target_rps.toFixed(1)}
            </span>
            <DeltaPill deltaPct={diff.rps_delta_pct} higherIsBetter />
          </span>
        </div>
        <div className="perf-kpi-tile">
          <span className="perf-kpi-label">平均耗时 (Avg)</span>
          <span className="perf-kpi-value">
            <span>
              {diff.base_avg_ms.toFixed(1)} → {diff.target_avg_ms.toFixed(1)} ms
            </span>
            <DeltaPill deltaPct={diff.avg_ms_delta_pct} higherIsBetter={false} />
          </span>
        </div>
        <div className="perf-kpi-tile">
          <span className="perf-kpi-label">P95 耗时</span>
          <span className="perf-kpi-value">
            <span>
              {diff.base_p95_ms.toFixed(1)} → {diff.target_p95_ms.toFixed(1)} ms
            </span>
            <DeltaPill deltaPct={diff.p95_ms_delta_pct} higherIsBetter={false} />
          </span>
        </div>
        <div className="perf-kpi-tile">
          <span className="perf-kpi-label">P99 耗时</span>
          <span className="perf-kpi-value">
            <span>
              {diff.base_p99_ms.toFixed(1)} → {diff.target_p99_ms.toFixed(1)} ms
            </span>
            <DeltaPill deltaPct={diff.p99_ms_delta_pct} higherIsBetter={false} />
          </span>
        </div>
        <div className="perf-kpi-tile">
          <span className="perf-kpi-label">错误率</span>
          <span className="perf-kpi-value">
            <span>
              {formatPct(diff.base_error_rate)} → {formatPct(diff.target_error_rate)}
            </span>
            <span className={`perf-status-pill ${errTone}`}>
              {diff.error_rate_delta > 0 ? '+' : ''}
              {formatPct(diff.error_rate_delta)}
            </span>
          </span>
        </div>
      </div>
    </section>
  )
}

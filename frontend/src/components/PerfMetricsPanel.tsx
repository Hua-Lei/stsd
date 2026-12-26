import { Descriptions, Tag } from 'antd'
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

function DeltaTag({
  deltaPct,
  higherIsBetter,
}: {
  deltaPct: number | null
  higherIsBetter: boolean
}) {
  if (deltaPct === null) return <Tag>—</Tag>
  const sign = deltaPct > 0 ? '+' : ''
  const improved = higherIsBetter ? deltaPct > 0 : deltaPct < 0
  const degraded = higherIsBetter ? deltaPct < 0 : deltaPct > 0
  const color = improved ? 'success' : degraded ? 'error' : 'default'
  return (
    <Tag color={color}>
      {sign}
      {deltaPct.toFixed(1)}%
    </Tag>
  )
}

export function PerfMetricsPanel({ metrics }: { metrics: PerformanceMetricsView }) {
  const thresholdColor = metrics.thresholds_failed > 0 ? 'error' : 'success'
  return (
    <div style={{ margin: '10px 0' }}>
      <div className="section-title" style={{ marginBottom: 6 }}>
        <h4>性能指标摘要（{metrics.tool.toUpperCase()}）</h4>
        <Tag color={thresholdColor}>
          阈值 {metrics.thresholds_total - metrics.thresholds_failed}/{metrics.thresholds_total} 通过
        </Tag>
      </div>
      <Descriptions
        bordered
        size="small"
        column={{ xs: 2, sm: 3, md: 4 }}
        items={[
          { key: 'rps', label: 'RPS', children: `${metrics.rps.toFixed(2)} req/s` },
          { key: 'reqs', label: '总请求数', children: String(metrics.requests_total) },
          {
            key: 'err',
            label: '错误率',
            children: (
              <Tag color={metrics.error_rate > 0 ? 'error' : 'success'}>
                {formatPct(metrics.error_rate)} ({metrics.failed_requests})
              </Tag>
            ),
          },
          { key: 'vus', label: '最大并发 (VUs)', children: String(metrics.vus_max) },
          { key: 'avg', label: 'Avg 耗时', children: `${metrics.avg_ms.toFixed(2)} ms` },
          { key: 'p90', label: 'P90 耗时', children: `${metrics.p90_ms.toFixed(2)} ms` },
          { key: 'p95', label: 'P95 耗时', children: `${metrics.p95_ms.toFixed(2)} ms` },
          { key: 'p99', label: 'P99 耗时', children: `${metrics.p99_ms.toFixed(2)} ms` },
          { key: 'min', label: 'Min / Med', children: `${metrics.min_ms.toFixed(2)} / ${metrics.med_ms.toFixed(2)} ms` },
          { key: 'max', label: 'Max 耗时', children: `${metrics.max_ms.toFixed(2)} ms` },
          { key: 'iters', label: '迭代次数', children: String(metrics.iterations) },
          {
            key: 'io',
            label: '流量 (收 / 发)',
            children: `${formatBytes(metrics.data_received_bytes)} / ${formatBytes(metrics.data_sent_bytes)}`,
          },
        ]}
      />
    </div>
  )
}

export function PerfDiffPanel({ diff }: { diff: PerfDiffView }) {
  const errColor =
    diff.error_rate_delta < 0 ? 'success' : diff.error_rate_delta > 0 ? 'error' : 'default'
  return (
    <div style={{ margin: '10px 0' }}>
      <div className="section-title" style={{ marginBottom: 6 }}>
        <h4>性能回归对比（基准 → 回归）</h4>
      </div>
      <Descriptions
        bordered
        size="small"
        column={{ xs: 1, sm: 2, md: 3 }}
        items={[
          {
            key: 'rps',
            label: 'RPS',
            children: (
              <>
                {diff.base_rps.toFixed(2)} → {diff.target_rps.toFixed(2)}{' '}
                <DeltaTag deltaPct={diff.rps_delta_pct} higherIsBetter />
              </>
            ),
          },
          {
            key: 'avg',
            label: 'Avg 耗时',
            children: (
              <>
                {diff.base_avg_ms.toFixed(2)} → {diff.target_avg_ms.toFixed(2)} ms{' '}
                <DeltaTag deltaPct={diff.avg_ms_delta_pct} higherIsBetter={false} />
              </>
            ),
          },
          {
            key: 'p95',
            label: 'P95 耗时',
            children: (
              <>
                {diff.base_p95_ms.toFixed(2)} → {diff.target_p95_ms.toFixed(2)} ms{' '}
                <DeltaTag deltaPct={diff.p95_ms_delta_pct} higherIsBetter={false} />
              </>
            ),
          },
          {
            key: 'p99',
            label: 'P99 耗时',
            children: (
              <>
                {diff.base_p99_ms.toFixed(2)} → {diff.target_p99_ms.toFixed(2)} ms{' '}
                <DeltaTag deltaPct={diff.p99_ms_delta_pct} higherIsBetter={false} />
              </>
            ),
          },
          {
            key: 'err',
            label: '错误率',
            children: (
              <>
                {formatPct(diff.base_error_rate)} → {formatPct(diff.target_error_rate)}{' '}
                <Tag color={errColor}>
                  {diff.error_rate_delta > 0 ? '+' : ''}
                  {formatPct(diff.error_rate_delta)}
                </Tag>
              </>
            ),
          },
        ]}
      />
    </div>
  )
}

import { useEffect, useRef, useState } from 'react'
import { Alert, Button, Select, Spin } from 'antd'
import { listTestPointRevisions } from '../features/library/api'
import type { TestPointRevision } from '../features/library/types'

export interface RevisionPinTarget {
  id: string
  name: string
}

interface Props {
  testpoints: RevisionPinTarget[]
  value: Record<string, number>
  onChange: (pins: Record<string, number>) => void
  disabled?: boolean
}

type LoadState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'ready' }
  | { status: 'error'; message: string }

/** 为加入任务的测试点选择修订；默认取每条用例最新的已冻结修订。 */
export default function RevisionPinPicker({
  testpoints,
  value,
  onChange,
  disabled = false,
}: Props) {
  const valueRef = useRef(value)
  const changeRef = useRef(onChange)
  const [revisions, setRevisions] = useState<Record<string, TestPointRevision[]>>({})
  const [load, setLoad] = useState<LoadState>({ status: 'idle' })
  const [reload, setReload] = useState(0)

  useEffect(() => {
    valueRef.current = value
    changeRef.current = onChange
  }, [value, onChange])
  useEffect(() => {
    if (!testpoints.length) {
      setRevisions({})
      setLoad({ status: 'idle' })
      return
    }
    const controller = new AbortController()
    setLoad({ status: 'loading' })
    Promise.all(
      testpoints.map(async (point) => {
        const items = await listTestPointRevisions(point.id, {
          signal: controller.signal,
        })
        return [point.id, items] as const
      }),
    )
      .then((entries) => {
        if (controller.signal.aborted) return
        const loaded: Record<string, TestPointRevision[]> = {}
        const next = { ...valueRef.current }
        const ids = new Set(testpoints.map((point) => point.id))
        for (const id of Object.keys(next)) if (!ids.has(id)) delete next[id]
        for (const [id, items] of entries) {
          loaded[id] = items
          const latestFrozen = items.find((item) => item.status === 'frozen')
          const current = next[id]
          const available = items.some(
            (item) => item.revision_ver === current && item.status === 'frozen',
          )
          if (!available) {
            if (latestFrozen) next[id] = latestFrozen.revision_ver
            else delete next[id]
          }
        }
        setRevisions(loaded)
        setLoad({ status: 'ready' })
        changeRef.current(next)
      })
      .catch((reason: unknown) => {
        if (controller.signal.aborted) return
        setLoad({
          status: 'error',
          message: reason instanceof Error ? reason.message : '读取修订失败',
        })
      })
    return () => controller.abort()
  }, [testpoints, reload])

  if (load.status === 'idle') return null
  return (
    <section className="pin-list" aria-label="选择加入任务的修订">
      <h4>加入的修订</h4>
      {load.status === 'loading' && <Spin aria-label="读取修订" />}
      {load.status === 'error' && (
        <Alert
          type="error"
          showIcon
          title="读取修订失败"
          description={load.message}
          action={
            <Button
              size="small"
              disabled={disabled}
              onClick={() => setReload((value) => value + 1)}
            >
              重试
            </Button>
          }
        />
      )}
      {load.status === 'ready' &&
        testpoints.map((point) => {
          const items = revisions[point.id] ?? []
          const frozen = items.filter((item) => item.status === 'frozen')
          return (
            <div className="pin-row" key={point.id}>
              <span className="pin-name" title={point.name}>
                {point.name || point.id}
              </span>
              <Select
                aria-label={`${point.name || point.id} 的修订`}
                className="pin-select"
                value={value[point.id]}
                disabled={disabled || !frozen.length}
                placeholder={frozen.length ? '选择修订' : '没有已冻结修订'}
                options={items.map((item) => ({
                  value: item.revision_ver,
                  disabled: item.status !== 'frozen',
                  label: `r${item.revision_ver} · ${item.name || '未命名'} · ${
                    item.status === 'frozen' ? '已冻结' : '草稿'
                  } · ${item.proj_ver}`,
                }))}
                onChange={(revisionVer) => onChange({ ...value, [point.id]: revisionVer })}
              />
            </div>
          )
        })}
    </section>
  )
}

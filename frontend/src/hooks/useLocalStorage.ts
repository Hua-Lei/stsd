import { useEffect, useState } from 'react'

export function useLocalStorage<T>(
  key: string,
  initial: () => T,
  validate: (value: unknown) => value is T,
  serialize?: (value: T) => unknown,
) {
  const [storageError, setStorageError] = useState(false)
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = localStorage.getItem(key)
      if (raw) {
        const parsed: unknown = JSON.parse(raw)
        if (validate(parsed)) return parsed
      }
    } catch {
      /* 存储不可用或内容损坏时，仍能使用初始演示数据。 */
    }
    return initial()
  })
  useEffect(() => {
    try {
      localStorage.setItem(key, JSON.stringify(serialize ? serialize(value) : value))
      // 存储错误是浏览器外部状态，只在恢复可写时同步提示。
      // oxlint-disable-next-line react/set-state-in-effect
      if (storageError) setStorageError(false)
    } catch {
      // oxlint-disable-next-line react/set-state-in-effect
      if (!storageError) setStorageError(true)
    }
  }, [key, value, storageError, serialize])
  return [value, setValue, storageError] as const
}

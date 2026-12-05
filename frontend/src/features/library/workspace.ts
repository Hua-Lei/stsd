import seed from '../../mock/library.json'
import type { JsonObject, LibraryData, TestPoint, RevisionStatus } from '../../types/library'

export const LIBRARY_KEY = 'stsd.glass-library.v2'
export const now = () => new Date().toLocaleString('sv-SE', { hour12: false })
export const pretty = (value: unknown) => JSON.stringify(value, null, 2)
export function initialLibrary(): LibraryData {
  return structuredClone(seed) as LibraryData
}
export function isLibrary(value: unknown): value is LibraryData {
  if (!value || typeof value !== 'object') return false
  const data = value as Partial<LibraryData>
  return (
    data.schemaVersion === 2 &&
    Array.isArray(data.tree) &&
    !!data.project &&
    Array.isArray(data.project.versions) &&
    Array.isArray(data.tasks) &&
    !!data.testPoints &&
    Object.values(data.testPoints).every(
      (point) =>
        typeof point.id === 'string' &&
        typeof point.name === 'string' &&
        (point.status === 'draft' || point.status === 'frozen') &&
        !!point.json &&
        typeof point.json === 'object' &&
        Array.isArray(point.revisions) &&
        Number.isInteger(point.revision),
    )
  )
}
export function parseDocument(text: string): JsonObject {
  const value: unknown = JSON.parse(text)
  if (!value || typeof value !== 'object' || Array.isArray(value))
    throw new Error('用例 JSON 的最外层需要是一个对象。')
  return value as JsonObject
}
export function savePoint(point: TestPoint, json: JsonObject, summary = '保存用例内容'): TestPoint {
  const at = now()
  const request =
    json.request && typeof json.request === 'object'
      ? (json.request as Record<string, unknown>)
      : {}
  return {
    ...point,
    json,
    runStatus: pretty(json) === pretty(point.json) ? point.runStatus : 'idle',
    method: typeof request.method === 'string' ? request.method : point.method,
    path: typeof request.path === 'string' ? request.path : point.path,
    updatedAt: at,
    revisions: point.revisions.map((revision) =>
      revision.version === point.revision
        ? { ...revision, json: structuredClone(json), at, summary }
        : revision,
    ),
  }
}
export function setPointStatus(point: TestPoint, status: RevisionStatus): TestPoint {
  return {
    ...point,
    status,
    updatedAt: now(),
    revisions: point.revisions.map((revision) =>
      revision.version === point.revision ? { ...revision, status } : revision,
    ),
  }
}
export function newRevision(point: TestPoint): TestPoint {
  const version = point.revision + 1,
    at = now()
  return {
    ...point,
    revision: version,
    status: 'draft',
    unread: false,
    update: undefined,
    runStatus: 'idle',
    updatedAt: at,
    revisions: [
      {
        version,
        status: 'draft',
        at,
        summary: `基于 r${point.revision} 新建修订`,
        json: structuredClone(point.json),
      },
      ...point.revisions,
    ],
  }
}
export function createPoint(name: string, description = ''): TestPoint {
  const id = crypto.randomUUID(),
    at = now()
  const json = {
    name,
    request: { method: 'GET', path: '/api/example' },
    assertions: [{ field: 'status', equals: 200 }],
  }
  return {
    id,
    name,
    description,
    method: 'GET',
    path: '/api/example',
    json,
    status: 'draft',
    revision: 1,
    runStatus: 'idle',
    mockOutcome: 'passed',
    unread: false,
    updatedAt: at,
    revisions: [
      { version: 1, status: 'draft', at, summary: '创建用例', json: structuredClone(json) },
    ],
  }
}
export function downloadJson(name: string, value: unknown) {
  const url = URL.createObjectURL(new Blob([pretty(value)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `${name}.json`
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

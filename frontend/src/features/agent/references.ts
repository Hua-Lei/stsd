import type { ContextReference } from './types'

export type ReferenceKind = ContextReference['kind']

export const referenceKindNames: Record<ReferenceKind, string> = {
  project_version: '项目版本',
  section: '目录',
  testpoint: '用例',
  testpoint_revision: '用例修订',
  task_run: '执行记录',
}

interface ReferenceBase {
  targetId: string
  /** 仅用于界面显示，不进入请求体。 */
  label: string
  detail?: string
}

/** 页面上的引用选择；发送前由 toContextReference 转成协议字段。 */
export type PickedReference =
  | (ReferenceBase & { kind: Exclude<ReferenceKind, 'testpoint_revision'> })
  | (ReferenceBase & { kind: 'testpoint_revision'; revisionVer: number })

export function pickedReferenceKey(reference: PickedReference): string {
  return reference.kind === 'testpoint_revision'
    ? `${reference.kind}:${reference.targetId}:v${reference.revisionVer}`
    : `${reference.kind}:${reference.targetId}`
}

export function contextReferenceKey(reference: ContextReference): string {
  return reference.kind === 'testpoint_revision'
    ? `${reference.kind}:${reference.target_id}:v${reference.revision_ver}`
    : `${reference.kind}:${reference.target_id}`
}

export function toContextReference(reference: PickedReference): ContextReference {
  return reference.kind === 'testpoint_revision'
    ? {
        kind: reference.kind,
        target_id: reference.targetId,
        revision_ver: reference.revisionVer,
      }
    : { kind: reference.kind, target_id: reference.targetId }
}

export function pickedReferenceTitle(reference: PickedReference): string {
  const title = `${referenceKindNames[reference.kind]} · ${reference.label}`
  return reference.kind === 'testpoint_revision' ? `${title} · r${reference.revisionVer}` : title
}

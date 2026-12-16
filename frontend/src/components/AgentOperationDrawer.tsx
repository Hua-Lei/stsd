import { Alert, Button, Drawer, Spin, Tag } from 'antd'
import type { OperationDecisionItem } from '../features/agent/api'
import type { AgentOperation } from '../features/agent/types'
import { operationNames, operationStatus } from '../features/agent/presentation'
import type { RequirementRef, TestCaseSpec } from '../features/library/types'
import { CaseSpecCard } from './CaseSpecFields'

export default function AgentOperationDrawer({
  operation,
  onClose,
  busy,
  canDecide,
  requestError,
  onResolve,
}: {
  operation?: AgentOperation
  onClose: () => void
  busy: boolean
  canDecide: boolean
  requestError: string
  onResolve: (decisions: OperationDecisionItem[]) => void
}) {
  const files = operation?.payload.files
  const codeFiles =
    files && typeof files === 'object' && !Array.isArray(files)
      ? Object.entries(files).filter(
          (entry): entry is [string, string] => typeof entry[1] === 'string',
        )
      : []
  const isTestPointOp =
    operation?.kind === 'add_testpoint' || operation?.kind === 'revise_testpoint'
  const payloadRequirements =
    isTestPointOp && Array.isArray(operation?.payload.requirements)
      ? (operation.payload.requirements as RequirementRef[])
      : undefined
  const payloadSpec =
    isTestPointOp &&
    operation?.payload.spec &&
    typeof operation.payload.spec === 'object' &&
    !Array.isArray(operation.payload.spec)
      ? (operation.payload.spec as TestCaseSpec)
      : undefined
  return (
    <Drawer
      title={operation ? (operationNames[operation.kind] ?? operation.kind) : '操作详情'}
      size={500}
      open={!!operation}
      onClose={onClose}
      footer={
        operation && (
          <div className="approval-actions">
            <Button
              type="primary"
              disabled={!canDecide}
              onClick={() =>
                onResolve([
                  {
                    operation_id: operation.operation_id,
                    action: 'approve',
                  },
                ])
              }
            >
              批准
            </Button>
            <Button
              danger
              disabled={!canDecide}
              onClick={() =>
                onResolve([
                  {
                    operation_id: operation.operation_id,
                    action: 'discard',
                  },
                ])
              }
            >
              拒绝
            </Button>
            {busy && <Spin size="small" aria-label="正在处理会话" />}
          </div>
        )
      }
    >
      {operation && (
        <>
          <Tag
            color={
              operation.error_code || operation.error_message
                ? 'error'
                : operation.status === 'approved'
                  ? 'success'
                  : operation.status === 'pending'
                    ? 'warning'
                    : 'default'
            }
          >
            {operationStatus(operation)}
          </Tag>
          {operation.status === 'pending' && (
            <Alert showIcon type="info" title="批准后将执行以下写入；拒绝后不执行该写入。" />
          )}
          {operation.status === 'approved' && (
            <Alert showIcon type="success" title="后端已确认操作执行成功。" />
          )}
          {operation.status === 'discarded' &&
            !operation.error_code &&
            !operation.error_message && (
              <Alert showIcon type="info" title="后端已确认拒绝此操作，未执行该写入。" />
            )}
          {requestError && (
            <Alert
              type="error"
              showIcon
              title={
                operation.status === 'approved' ? '写入已确认，后续请求未完成' : '请求未完整完成'
              }
              description={requestError}
            />
          )}
          {(payloadRequirements?.length || payloadSpec) && (
            <>
              <h3>用例要素预览</h3>
              <CaseSpecCard requirements={payloadRequirements} spec={payloadSpec} compact />
            </>
          )}
          <h3>操作内容</h3>
          <pre className="approval-code">
            {JSON.stringify(
              codeFiles.length
                ? {
                    ...operation.payload,
                    files: Object.fromEntries(codeFiles.map(([path]) => [path, '见下方文件内容'])),
                  }
                : operation.payload,
              null,
              2,
            )}
          </pre>
          {codeFiles.map(([path, content]) => (
            <div key={path}>
              <h3>{path}</h3>
              <pre className="approval-code">{content}</pre>
            </div>
          ))}
          {operation.result && (
            <>
              <h3>处理结果</h3>
              <pre className="approval-code">{JSON.stringify(operation.result, null, 2)}</pre>
            </>
          )}
          {(operation.error_message || operation.error_code) && (
            <Alert
              showIcon
              type="error"
              title="操作执行失败"
              description={`${operation.error_message ?? '写入未成功'}（${operation.error_code ?? ''}）`}
            />
          )}
        </>
      )}
    </Drawer>
  )
}

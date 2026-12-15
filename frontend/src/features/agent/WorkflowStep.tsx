import { memo } from 'react'
import { Popover } from 'antd'

const toolNames: Record<string, string> = {
  list_project_versions: '读取项目版本',
  list_project_environments: '读取环境配置',
  get_version_docs: '读取项目文档',
  list_version_docs: '查看文档目录',
  get_version_doc: '读取版本文档',
  list_openapi_endpoints: '浏览接口目录',
  get_openapi_endpoint: '读取接口详情',
  get_section_tree: '读取用例目录',
  get_testpoint_detail: '读取用例详情',
  get_implementation_files: '读取实现文件',
  get_run_detail: '读取执行记录',
  run_trial: '试跑用例',
  create_section: '准备创建目录',
  add_testpoint: '准备新增用例',
  revise_testpoint: '准备修订用例',
  set_implementation: '准备保存实现',
  create_task: '准备创建任务',
  add_task_items: '准备添加任务用例',
}

function prettyJson(text: string) {
  try {
    return JSON.stringify(JSON.parse(text), null, 2)
  } catch {
    return text
  }
}

function toolLabel(name: string, rawArguments: string) {
  if (name === 'get_version_docs') {
    try {
      const kind = JSON.parse(rawArguments)?.kind
      if (kind === 'openapi') return '读取接口文档'
      if (kind === 'requirements') return '读取需求文档'
    } catch {
      // 参数不是 JSON 时使用通用名称。
    }
  }
  return toolNames[name] ?? name
}

/** 工具调用压缩成一行文字；悬停查看参数与返回内容。 */
export default memo(function WorkflowStep({
  name,
  arguments: rawArguments,
  result,
}: {
  name: string
  arguments: string
  result?: string
}) {
  return (
    <Popover
      arrow={false}
      placement="topLeft"
      mouseEnterDelay={0.15}
      mouseLeaveDelay={0.1}
      content={
        <div className="workflow-popover">
          <strong>参数</strong>
          <pre className="approval-code">{prettyJson(rawArguments)}</pre>
          {result !== undefined && (
            <>
              <strong>返回内容</strong>
              <pre className="approval-code">{prettyJson(result)}</pre>
            </>
          )}
        </div>
      }
    >
      <span className="ai-workflow-step">{toolLabel(name, rawArguments)}</span>
    </Popover>
  )
})

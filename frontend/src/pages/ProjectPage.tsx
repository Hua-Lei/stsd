import { useState } from 'react'
import {
  App,
  Avatar,
  Button,
  Collapse,
  Empty,
  Form,
  Input,
  Modal,
  Progress,
  Segmented,
  Select,
  Tag,
} from 'antd'
import {
  ApiOutlined,
  DownOutlined,
  EditOutlined,
  FileTextOutlined,
  PlusOutlined,
  SearchOutlined,
  TeamOutlined,
  UpOutlined,
  UploadOutlined,
} from '@ant-design/icons'
import DocumentReader from '../components/DocumentReader'
import type { ProjectWorkspace } from '../types/platform'
import type { JsonObject } from '../types/library'
import { now, pretty } from '../features/library/workspace'
function apiEntries(document: JsonObject) {
  const paths = (document.paths ?? {}) as Record<string, Record<string, JsonObject>>
  return Object.entries(paths).flatMap(([path, methods]) =>
    Object.entries(methods)
      .filter(([method]) =>
        ['get', 'post', 'put', 'patch', 'delete', 'head', 'options'].includes(method),
      )
      .map(([method, operation]) => ({ path, method: method.toUpperCase(), operation })),
  )
}
interface Props {
  project: ProjectWorkspace
  onChange: (project: ProjectWorkspace) => void
  onUpload: () => void
}
export default function ProjectPage({ project, onChange, onUpload }: Props) {
  const [collapsed, setCollapsed] = useState(false),
    [version, setVersion] = useState(project.versions[0].id),
    [reqVersion, setReqVersion] = useState(version),
    [apiVersion, setApiVersion] = useState(version),
    [view, setView] = useState('接口列表'),
    [query, setQuery] = useState(''),
    [method, setMethod] = useState('全部方法'),
    [edit, setEdit] = useState(false),
    [newVersion, setNewVersion] = useState(false),
    [documentId, setDocumentId] = useState(''),
    [form] = Form.useForm(),
    [versionForm] = Form.useForm(),
    { message } = App.useApp()
  const versions = project.versions.map((v) => ({ value: v.id, label: v.id })),
    req = project.versions.find((v) => v.id === reqVersion) ?? project.versions[0],
    api = project.versions.find((v) => v.id === apiVersion) ?? project.versions[0],
    document = req.requirements.find((d) => d.id === documentId) ?? req.requirements[0]
  const entries = apiEntries(api.openapi).filter(
    (e) =>
      (method === '全部方法' || method === e.method) &&
      `${e.path} ${e.operation.summary ?? ''}`.toLowerCase().includes(query.toLowerCase()),
  )
  const latest = project.runs[0],
    passed =
      latest?.counts?.passed ??
      latest?.results.filter((r) => r.status === 'passed').length ??
      0,
    total = latest?.counts?.total ?? latest?.results.length ?? 0,
    percent = total ? Math.round((passed / total) * 100) : 0
  return (
    <div className="project-page">
      <section className="glass-card project-overview">
        <div className="overview-header">
          <div>
            <span className="eyebrow">PROJECT OVERVIEW</span>
            <h1>{project.name}</h1>
            <span className="muted service-address">被测服务：{project.baseUrl}</span>
          </div>
          <div className="overview-actions">
            <Select
              aria-label="项目版本"
              value={version}
              options={versions}
              onChange={(id) => {
                setVersion(id)
                setReqVersion(id)
                setApiVersion(id)
              }}
            />
            <Button
              icon={
                collapsed ? <DownOutlined aria-hidden="true" /> : <UpOutlined aria-hidden="true" />
              }
              onClick={() => setCollapsed(!collapsed)}
            >
              {collapsed ? '展开概览' : '收起概览'}
            </Button>
            <Button
              icon={<EditOutlined aria-hidden="true" />}
              onClick={() => {
                form.setFieldsValue({ name: project.name, baseUrl: project.baseUrl })
                setEdit(true)
              }}
            >
              编辑项目
            </Button>
            <Button
              icon={<PlusOutlined aria-hidden="true" />}
              onClick={() => {
                versionForm.resetFields()
                setNewVersion(true)
              }}
            >
              新建版本
            </Button>
          </div>
        </div>
        {!collapsed && (
          <div className="overview-cards">
            <div className="overview-tile">
              <h3>
                <TeamOutlined aria-hidden="true" />
                项目成员 <span>{project.members.length} 人</span>
              </h3>
              <div className="member-list">
                {project.members.length ? (
                  project.members.map((m) => (
                    <div key={m.email}>
                      <Avatar size={27}>{m.name.slice(0, 1)}</Avatar>
                      <strong>{m.name}</strong>
                      <span>{m.email}</span>
                    </div>
                  ))
                ) : (
                  <span className="muted">暂无成员</span>
                )}
              </div>
            </div>
            <div className="overview-tile">
              <h3>
                <FileTextOutlined aria-hidden="true" />
                项目资产统计
              </h3>
              <div className="asset-stats">
                <span>
                  需求文档
                  <strong>
                    {req.requirements.length}
                    <small>份</small>
                  </strong>
                </span>
                <span>
                  接口资产
                  <strong>
                    {apiEntries(api.openapi).length}
                    <small>项</small>
                  </strong>
                </span>
                <span>
                  测试点
                  <strong>
                    {Object.keys(project.library.testPoints).length}
                    <small>个</small>
                  </strong>
                </span>
                <span>
                  任务
                  <strong>
                    {project.library.tasks.length}
                    <small>个</small>
                  </strong>
                </span>
              </div>
              <p className="muted">已保留 {project.versions.length} 个项目版本</p>
            </div>
            <div className="overview-tile">
              <h3>
                最新测试结果 <span>{latest?.id.toUpperCase() ?? '暂无执行'}</span>
              </h3>
              <div className="test-summary">
                <Progress
                  type="circle"
                  percent={percent}
                  size={96}
                  strokeColor="#69b9b0"
                  trailColor="#f6d9df"
                  format={() => `${percent}%`}
                />
                <div>
                  <p>
                    <i className="legend-dot passed" />
                    通过 <strong>{passed}</strong>
                  </p>
                  <p>
                    <i className="legend-dot failed" />
                    其他 <strong>{total - passed}</strong>
                  </p>
                  <span className="muted">共 {total} 条用例</span>
                </div>
              </div>
            </div>
          </div>
        )}
      </section>
      <div className="project-assets">
        <section className="glass-card asset-panel">
          <header className="asset-heading">
            <h2>
              <FileTextOutlined aria-hidden="true" />
              需求文档资产
            </h2>
            <div>
              <Button icon={<UploadOutlined aria-hidden="true" />} onClick={onUpload}>
                上传
              </Button>
              <Select
                aria-label="需求文档版本"
                value={reqVersion}
                options={versions}
                onChange={setReqVersion}
              />
            </div>
          </header>
          {req.requirements.length > 1 && (
            <Select
              aria-label="选择需求文档"
              value={document?.id}
              options={req.requirements.map((d) => ({ value: d.id, label: d.name }))}
              onChange={setDocumentId}
            />
          )}
          <DocumentReader text={document?.text ?? ''} />
        </section>
        <section className="glass-card asset-panel">
          <header className="asset-heading">
            <h2>
              <ApiOutlined aria-hidden="true" />
              接口文档资产
            </h2>
            <div>
              <Select
                aria-label="接口文档版本"
                value={apiVersion}
                options={versions}
                onChange={setApiVersion}
              />
            </div>
          </header>
          <div className="asset-toolbar">
            <Segmented
              size="small"
              value={view}
              onChange={setView}
              options={['接口列表', '文档原文']}
            />
            <Button type="text" icon={<UploadOutlined aria-hidden="true" />} onClick={onUpload}>
              上传
            </Button>
          </div>
          <div className="api-filters">
            <Input
              aria-label="搜索接口"
              prefix={<SearchOutlined aria-hidden="true" />}
              placeholder="搜索接口路径或说明"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              allowClear
            />
            <Select
              aria-label="筛选请求方法"
              value={method}
              onChange={setMethod}
              options={['全部方法', 'GET', 'POST', 'PATCH', 'PUT', 'DELETE'].map((value) => ({
                value,
                label: value,
              }))}
            />
          </div>
          {view === '文档原文' ? (
            <DocumentReader
              text={`# ${String((api.openapi.info as JsonObject)?.title ?? '接口文档')}\n\n${apiEntries(
                api.openapi,
              )
                .map(
                  (e) =>
                    `## ${e.method} ${e.path}\n\n${String(e.operation.summary ?? '')}\n\n${pretty(e.operation)}`,
                )
                .join('\n\n')}`}
            />
          ) : (
            <div className="api-list">
              {entries.length ? (
                <Collapse
                  ghost
                  items={entries.map((e) => ({
                    key: `${e.method}${e.path}`,
                    label: (
                      <div className="api-row">
                        <Tag color={e.method === 'GET' ? 'blue' : 'cyan'}>{e.method}</Tag>
                        <code>{e.path}</code>
                        <span>{String(e.operation.summary ?? '')}</span>
                      </div>
                    ),
                    children: (
                      <div className="api-operation">
                        {[
                          ['请求参数', e.operation.parameters],
                          ['请求体', e.operation.requestBody],
                          ['响应示例', e.operation.responses],
                        ].map(([label, value]) => (
                          <div key={String(label)}>
                            <h4>{String(label)}</h4>
                            <pre>{value ? pretty(value) : '无'}</pre>
                          </div>
                        ))}
                      </div>
                    ),
                  }))}
                />
              ) : (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配的接口" />
              )}
            </div>
          )}
        </section>
      </div>
      <Modal
        title="编辑项目"
        open={edit}
        onCancel={() => setEdit(false)}
        onOk={() => form.submit()}
      >
        <Form
          name="edit-project"
          form={form}
          layout="vertical"
          onFinish={({ name, baseUrl }: { name: string; baseUrl: string }) => {
            onChange({
              ...project,
              name: name.trim(),
              baseUrl,
              library: {
                ...project.library,
                project: { ...project.library.project, name: name.trim() },
              },
            })
            setEdit(false)
            void message.success('项目基本信息已保存')
          }}
        >
          <Form.Item
            name="name"
            label="项目名称"
            rules={[{ required: true, whitespace: true, message: '请输入项目名称' }]}
          >
            <Input maxLength={60} />
          </Form.Item>
          <Form.Item
            name="baseUrl"
            label="被测服务地址"
            rules={[
              { required: true, message: '请输入地址' },
              { type: 'url', message: '请输入完整的 http 或 https 地址' },
            ]}
          >
            <Input />
          </Form.Item>
        </Form>
      </Modal>
      <Modal
        title="新建项目版本"
        open={newVersion}
        onCancel={() => setNewVersion(false)}
        onOk={() => versionForm.submit()}
      >
        <p className="muted">复制当前查看版本的文档资产，旧版本保持独立。</p>
        <Form
          name="create-project-version"
          form={versionForm}
          layout="vertical"
          onFinish={({ name }: { name: string }) => {
            if (project.versions.some((v) => v.id === name.trim())) {
              void message.error('版本名称已存在')
              return
            }
            const source = project.versions.find((v) => v.id === version)!
            const next = { ...structuredClone(source), id: name.trim(), createdAt: now() }
            onChange({
              ...project,
              versions: [next, ...project.versions],
              library: {
                ...project.library,
                project: {
                  ...project.library.project,
                  versions: [
                    { value: next.id, label: next.id },
                    ...project.library.project.versions,
                  ],
                },
              },
            })
            setVersion(next.id)
            setReqVersion(next.id)
            setApiVersion(next.id)
            setNewVersion(false)
            void message.success('已创建新的文档版本')
          }}
        >
          <Form.Item
            name="name"
            label="版本名称"
            rules={[{ required: true, whitespace: true, message: '请输入版本名称' }]}
          >
            <Input maxLength={24} placeholder="例如 v1.3" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  )
}

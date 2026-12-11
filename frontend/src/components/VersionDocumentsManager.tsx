import { useState } from 'react'
import { App, Button, Divider, Empty, Input, Popconfirm, Select, Tag } from 'antd'
import {
  DeleteOutlined,
  EditOutlined,
  PlusOutlined,
} from '@ant-design/icons'
import {
  addBackendVersionDocument,
  removeBackendVersionDocument,
  updateBackendVersionDocument,
} from '../features/access/projects'
import {
  documentKindNames,
  REQUIREMENTS_MAX_CHARS,
} from '../features/access/documents'
import type {
  ProjectVersion,
  ProjectWorkspace,
  VersionDocument,
  VersionDocumentKind,
} from '../types/platform'

interface Draft {
  docId?: string
  kind: VersionDocumentKind
  name: string
  text: string
}

const EMPTY_DRAFT: Draft = { kind: 'requirements', name: '', text: '' }

const kindOptions = (
  Object.keys(documentKindNames) as VersionDocumentKind[]
).map((kind) => ({ value: kind, label: documentKindNames[kind] }))

export default function VersionDocumentsManager({
  project,
  version,
  actorId,
  onChange,
}: {
  project: ProjectWorkspace
  version: ProjectVersion
  actorId: string
  onChange: (project: ProjectWorkspace) => void
}) {
  const { message } = App.useApp()
  const [draft, setDraft] = useState<Draft | null>(null)
  const [busy, setBusy] = useState(false)
  const documents = version.documents ?? []

  async function save() {
    if (!draft || busy) return
    const text = draft.text.trim()
    const name = draft.name.trim()
    if (!text) {
      void message.error('文档内容不能为空')
      return
    }
    if (draft.kind === 'requirements' && text.length > REQUIREMENTS_MAX_CHARS) {
      void message.error(
        `需求文档不能超过 ${REQUIREMENTS_MAX_CHARS} 字（当前 ${text.length} 字）`,
      )
      return
    }
    setBusy(true)
    try {
      const saved = draft.docId
        ? await updateBackendVersionDocument(
            project,
            version.id,
            draft.docId,
            { text, ...(name ? { name } : {}) },
            actorId,
          )
        : await addBackendVersionDocument(
            project,
            version.id,
            { kind: draft.kind, name, text },
            actorId,
          )
      onChange(saved)
      setDraft(null)
      void message.success(draft.docId ? '文档已更新' : '文档已新增')
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '保存文档失败')
    } finally {
      setBusy(false)
    }
  }

  async function remove(document: VersionDocument) {
    if (busy) return
    setBusy(true)
    try {
      onChange(
        await removeBackendVersionDocument(
          project,
          version.id,
          document.docId,
          actorId,
        ),
      )
      if (draft?.docId === document.docId) setDraft(null)
      void message.success('文档已删除')
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '删除文档失败')
    } finally {
      setBusy(false)
    }
  }

  function beginEdit(document: VersionDocument) {
    setDraft({
      docId: document.docId,
      kind: document.kind,
      name: document.name,
      text: document.text,
    })
  }

  return (
    <div className="document-manage">
      <h4>文档管理（当前版本 {version.id}）</h4>
      <p className="muted">
        需求文档上限{' '}
        {REQUIREMENTS_MAX_CHARS} 字，接口文档经过 OpenAPI 校验。
      </p>
      {documents.length ? (
        <div className="version-documents">
          {documents.map((document) => (
            <div className="version-document-item" key={document.docId}>
              <Tag color={document.kind === 'openapi' ? 'cyan' : 'blue'}>
                {documentKindNames[document.kind]}
              </Tag>
              <span className="version-document-name">{document.name}</span>
              <span className="muted">{document.text.length} 字</span>
              <div className="version-document-actions">
                <Button
                  size="small"
                  type="text"
                  icon={<EditOutlined aria-hidden="true" />}
                  disabled={busy}
                  onClick={() => beginEdit(document)}
                >
                  编辑
                </Button>
                <Popconfirm
                  title="删除这份文档？"
                  okText="删除"
                  cancelText="取消"
                  onConfirm={() => void remove(document)}
                >
                  <Button
                    size="small"
                    type="text"
                    danger
                    icon={<DeleteOutlined aria-hidden="true" />}
                    disabled={busy}
                  >
                    删除
                  </Button>
                </Popconfirm>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="该版本还没有文档"
        />
      )}
      <Divider className="document-divider" />
      {draft ? (
        <div className="document-draft">
          <h5>{draft.docId ? '编辑文档' : '新增文档'}</h5>
          <div className="document-manage-row">
            <Select<VersionDocumentKind>
              aria-label="文档类型"
              value={draft.kind}
              disabled={!!draft.docId}
              options={kindOptions}
              onChange={(kind) => setDraft({ ...draft, kind })}
            />
            <Input
              aria-label="文档名称"
              placeholder="文档名称（可选，缺省用文档类型）"
              maxLength={80}
              value={draft.name}
              onChange={(event) =>
                setDraft({ ...draft, name: event.target.value })
              }
            />
          </div>
          <Input.TextArea
            aria-label="文档内容"
            rows={5}
            value={draft.text}
            showCount={draft.kind === 'requirements'}
            maxLength={
              draft.kind === 'requirements' ? REQUIREMENTS_MAX_CHARS : undefined
            }
            placeholder={
              draft.kind === 'requirements'
                ? '粘贴 Markdown 或文本，单份最多 20,000 字'
                : '粘贴 OpenAPI JSON 或 YAML 文本，保存时由后端校验'
            }
            onChange={(event) =>
              setDraft({ ...draft, text: event.target.value })
            }
          />
          <div className="document-manage-row">
            <Button type="primary" loading={busy} onClick={() => void save()}>
              {draft.docId ? '保存修改' : '新增文档'}
            </Button>
            <Button disabled={busy} onClick={() => setDraft(null)}>
              取消
            </Button>
          </div>
        </div>
      ) : (
        <Button
          icon={<PlusOutlined aria-hidden="true" />}
          disabled={busy}
          onClick={() => setDraft({ ...EMPTY_DRAFT })}
        >
          新增文档
        </Button>
      )}
    </div>
  )
}

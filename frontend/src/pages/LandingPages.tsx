import { useState } from 'react'
import { Alert, App, Button, Form, Input, Segmented, Select } from 'antd'
import {
  AppstoreOutlined,
  ArrowRightOutlined,
  BookOutlined,
  ExperimentOutlined,
  PlusOutlined,
} from '@ant-design/icons'
import type { Account, PageId } from '../types/platform'
import {
  loginUser,
  registerUser,
} from '../features/access/api'
import { ApiError } from '../api/http'

/** 居中的项目字标；小玻璃块只占很小面积，背景里的猫仍能大面积露出。 */
function LandingLogo({ heading = false }: { heading?: boolean }) {
  const word = heading ? (
    <h1 className="landing-wordmark">STSD</h1>
  ) : (
    <strong className="landing-wordmark">STSD</strong>
  )
  return (
    <div className="landing-logo" aria-label="STSD">
      <span className="landing-logo-mark" aria-hidden="true">
        <AppstoreOutlined />
      </span>
      {word}
    </div>
  )
}

export function WelcomePage({ onNavigate }: { onNavigate: (page: PageId) => void }) {
  const [language, setLanguage] = useState('中文'),
    en = language === 'English'
  return (
    <div className="welcome-page">
      <span className="landing-corner-label">STSD / WORKSPACE</span>
      <Select
        className="welcome-language"
        aria-label="语言"
        value={language}
        onChange={setLanguage}
        options={['中文', 'English'].map((value) => ({ value, label: value }))}
      />
      <section className="landing-hero">
        <LandingLogo heading />
        <p className="landing-tagline">
          {en ? 'From an idea to a test you can trust.' : '让每一个想法，都有可靠的验证。'}
        </p>
        <div className="landing-actions">
          <Button
            size="large"
            icon={<BookOutlined aria-hidden="true" />}
            onClick={() => onNavigate('help')}
          >
            {en ? 'Guide' : '帮助文档'}
          </Button>
          <Button
            size="large"
            type="primary"
            icon={<ArrowRightOutlined aria-hidden="true" />}
            onClick={() => onNavigate('start')}
          >
            {en ? 'Quick start' : '快速开始'}
          </Button>
          <Button size="large" onClick={() => onNavigate('auth')}>
            {en ? 'Sign in' : '登录'}
          </Button>
        </div>
      </section>
    </div>
  )
}
export function StartPage({
  hasProject,
  guest,
  onExample,
  onCreate,
  onContinue,
}: {
  hasProject: boolean
  guest: boolean
  onExample: () => void
  onCreate: () => void
  onContinue: () => void
}) {
  return (
    <div className="start-page">
      <section className="landing-hero landing-hero--start">
        <LandingLogo />
        <h1 className="start-heading">{hasProject ? '欢迎回到工作空间' : '当前还没有项目'}</h1>
        <p className="start-lead">
          {hasProject
            ? '继续上次的工作，或从一个新的项目开始。'
            : guest
              ? '先用一个示例探索，也可以直接创建自己的项目。'
              : '创建一个自己的项目开始测试。'}
        </p>
        <div className="landing-actions">
          {hasProject && (
            <Button
              size="large"
              type="primary"
              icon={<ArrowRightOutlined aria-hidden="true" />}
              onClick={onContinue}
            >
              进入工作区
            </Button>
          )}
          {guest && (
            <Button
              size="large"
              type={hasProject ? 'default' : 'primary'}
              icon={<ExperimentOutlined aria-hidden="true" />}
              onClick={onExample}
            >
              使用示例项目
            </Button>
          )}
          <Button
            size="large"
            type={!hasProject && !guest ? 'primary' : 'default'}
            icon={<PlusOutlined aria-hidden="true" />}
            onClick={onCreate}
          >
            创建我的项目
          </Button>
        </div>
        <span className="landing-note">
          {guest
            ? '游客模式 · 无需配置服务即可体验 · 数据保存在当前浏览器'
            : '账户项目保存在当前浏览器'}
        </span>
      </section>
    </div>
  )
}
export function AuthPage({
  onLogin,
  onNavigate,
}: {
  onLogin: (account: Account) => void
  onNavigate: (page: PageId) => void
}) {
  const [tab, setTab] = useState('登录'),
    [busy, setBusy] = useState(false),
    [form] = Form.useForm(),
    { modal } = App.useApp()
  function errorText(error: unknown) {
    if (error instanceof ApiError) {
      if (error.code === 'DUPLICATE_USER_EMAIL')
        return '该邮箱已被注册，请直接登录。'
      if (error.code === 'INVALID_CREDENTIALS')
        return '邮箱或密码不正确。'
      if (error.code === 'NETWORK_ERROR')
        return '无法连接后端服务，请确认服务已启动。'
      return error.message
    }
    return error instanceof Error ? error.message : '请求失败'
  }
  return (
    <div className="auth-page">
      <div className="auth-intro">
        <span className="eyebrow">WELCOME TO STSD</span>
        <h1>
          有条不紊，
          <br />
          一起向前。
        </h1>
        <p>
          从项目文档到每一次执行，
          <br />
          为团队保留清晰的工作脉络。
        </p>
        <Button type="text" onClick={() => onNavigate('welcome')}>
          返回欢迎页 <ArrowRightOutlined aria-hidden="true" />
        </Button>
      </div>
      <section className="glass-card auth-card">
        <Segmented
          block
          value={tab}
          options={['注册新账号', '登录']}
          onChange={(v) => {
            setTab(v)
            form.resetFields()
          }}
        />
        <h2>{tab === '登录' ? '欢迎回来' : '创建你的账号'}</h2>
        <Alert
          type="info"
          showIcon
          title="账户服务"
          description="注册与登录会请求后端 Access 服务，密码由服务端保存为哈希。"
        />
        <Form
          name="local-account"
          form={form}
          layout="vertical"
          onFinish={async (values: {
            name?: string
            email: string
            password: string
          }) => {
            setBusy(true)
            try {
              if (tab === '注册新账号') {
                const user = await registerUser(
                  values.name!.trim(),
                  values.email.trim(),
                  values.password,
                )
                modal.success({
                  okText: '确定',
                  title: '注册成功',
                  content: '当前游客项目将在登录后归入该账户。点击确定继续登录。',
                  onOk: () => {
                    setTab('登录')
                    form.resetFields()
                    form.setFieldsValue({ email: user.email ?? values.email })
                  },
                })
              } else {
                const user = await loginUser(
                  values.email.trim(),
                  values.password,
                )
                onLogin({
                  id: user.user_id,
                  name: user.name,
                  email: user.email ?? values.email.trim(),
                })
              }
            } catch (error) {
              modal.error({
                title: tab === '登录' ? '登录失败' : '注册失败',
                content: errorText(error),
              })
            } finally {
              setBusy(false)
            }
          }}
        >
          {tab === '注册新账号' && (
            <Form.Item
              name="name"
              label="用户名"
              rules={[{ required: true, whitespace: true, message: '请输入用户名' }]}
            >
              <Input maxLength={32} />
            </Form.Item>
          )}
          <Form.Item
            name="email"
            label="邮箱"
            rules={[
              { required: true, message: '请输入邮箱' },
              { type: 'email', message: '请输入有效邮箱' },
            ]}
          >
            <Input autoComplete="email" />
          </Form.Item>
          <Form.Item
            name="password"
            label="密码"
            rules={[
              { required: true, message: '请输入密码' },
              { min: 6, message: '至少填写 6 个字符' },
            ]}
          >
            <Input.Password autoComplete={tab === '登录' ? 'current-password' : 'new-password'} />
          </Form.Item>
          {tab === '注册新账号' && (
            <Form.Item
              name="confirm"
              label="再次输入密码"
              dependencies={['password']}
              rules={[
                { required: true, message: '请再次输入密码' },
                ({ getFieldValue }) => ({
                  validator: (_, value) =>
                    !value || value === getFieldValue('password')
                      ? Promise.resolve()
                      : Promise.reject(new Error('两次密码不一致')),
                }),
              ]}
            >
              <Input.Password autoComplete="new-password" />
            </Form.Item>
          )}
          <Button
            block
            type="primary"
            htmlType="submit"
            size="large"
            loading={busy}
          >
            {tab === '登录' ? '登录' : '完成注册'}
          </Button>
        </Form>
        {tab !== '登录' && (
          <Button
            type="link"
            onClick={() => {
              setTab('登录')
              form.resetFields()
            }}
          >
            已有账号去登录
          </Button>
        )}
      </section>
    </div>
  )
}

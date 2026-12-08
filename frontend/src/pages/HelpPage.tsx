import { Button } from 'antd'
import { ArrowLeftOutlined, ArrowRightOutlined } from '@ant-design/icons'
import DocumentReader from '../components/DocumentReader'
const help = `# STSD 使用指南

## 1. 开始使用
STSD 将项目文档、接口用例、任务执行与 AI 会话放在同一个工作空间。
从欢迎页选择“快速开始”，游客可用示例项目体验完整流程，登录后可创建服务端项目。
游客模式使用浏览器中的演示数据；登录后的项目读写后端。刷新会清空 AI 会话、编辑器草稿和试跑结果。

## 2. 项目与文档
在左侧导航顶部切换项目。进入项目管理后可以编辑名称和被测服务地址，查看成员、资产数量和最新执行结果。
需求文档和接口文档分别占据左右两栏。上方项目版本同步两个面板，面板内也可以单独选择历史版本。
顶栏“添加”可以创建项目、任务、用例或上传文档。需求文档支持 Markdown 和文本；接口文档使用 OpenAPI JSON。新建版本会复制当前版本的文档，后续修改互不影响。

## 3. 用例与修订
点击名称在右侧查看详情，勾选框用于批量操作。可按名称、请求路径、修订状态和运行结果筛选，也可以右键条目查看操作。
编辑 JSON 后保存，冻结当前修订后内容只读。新建修订会保留历史内容，再生成一个可编辑的草稿。
有写入更新的用例会出现小点，点击更新提示可以查看前后差异。查看后可以标记为已读。

## 4. 任务与执行
先创建任务，添加已有的冻结用例修订，再锁定任务清单。锁定后可以运行，任务引用的修订保持固定。
“任务”和“执行记录”选项卡分别展示清单与历史结果。点击列表条目可展开详情，右上角可收起详情。
每次模拟执行生成独立记录，可查看通过、失败、错误和未运行数量，以及每个用例的原始输出和解析数据。下载入口可导出原始报告和已有 AI 报告。

## 5. AI 会话与助手
AI工具页面展示当前项目的会话列表、消息和工作流。可以搜索记录、新建空会话、选择提示词和引用内容。会话只保留在当前页面，刷新后清空。
当前本地模型服务尚未连接，完整会话页不发送请求。示例会话提供审批抽屉以展示查看、批准与丢弃操作。
其他工作区页面右下角的小猫可打开用例助手。加号新建会话，标题栏可停靠或最小化，拖动浮窗标题与右下角可调整位置和大小。助手回复为本地预置建议，需要确认后才会写入。

## 6. 通知与设置
顶栏通知中心展示未读更新，悬停可查看详细内容并跳转，也可以清空未读。
账户资料由后端账号提供；设置页可调整通知偏好、提示词和模型连接草稿。游客只能使用本地示例项目。
左侧导航支持拖动边缘调整宽度，窄时仅显示图标；收起后将鼠标移到最左边可再次展开。系统启用减少动态效果时，背景过渡也会停用。`
export default function HelpPage({
  onWorkspace,
  onWelcome,
}: {
  onWorkspace: () => void
  onWelcome: () => void
}) {
  return (
    <section className="help-page glass-card">
      <DocumentReader text={help} />
      <footer>
        <Button icon={<ArrowRightOutlined aria-hidden="true" />} onClick={onWorkspace}>
          到工作区
        </Button>
        <Button type="text" icon={<ArrowLeftOutlined aria-hidden="true" />} onClick={onWelcome}>
          到欢迎
        </Button>
      </footer>
    </section>
  )
}

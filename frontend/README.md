# 前端开发文档

## 选型、依赖与运行说明

当前前端使用 TypeScript、React 和 Vite。Ant Design 提供树、表单、菜单、弹窗等控件，CodeMirror 提供 JSON 编辑、语法高亮、折叠与语法检查。页面的磨砂材质由自定义 CSS 实现：接近白色的半透明面板配合 backdrop-filter 与底层细颗粒纹理，淡彩渐变位于页面背景，内容区采用深色文字和弱阴影。TypeScript 使用严格模式检查类型，Oxlint 检查代码，Prettier 统一代码格式，Playwright 验证浏览器中的主要交互。依赖版本以 package-lock.json 为准。

在 frontend 目录打开终端。首次获取代码或依赖发生变化后安装依赖：

```powershell
npm.cmd ci
npm.cmd run dev
```

打开终端打印的地址。此页面使用本地数据，不需要启动后端、Docker 或模型服务。停止开发服务器时按 Ctrl+C。

| 命令                     | 用途                         |
| ------------------------ | ---------------------------- |
| npm.cmd run typecheck    | 检查 TypeScript 类型。       |
| npm.cmd run lint         | 检查代码。                   |
| npm.cmd run format       | 统一源代码、配置和文档格式。 |
| npm.cmd run format:check | 检查格式，不修改文件。       |
| npm.cmd run build        | 先检查类型，再生成 dist。    |
| npm.cmd run preview      | 预览已有的构建产物。         |
| npm.cmd test             | 运行浏览器交互检查。         |

浏览器检查在 Windows 上优先使用已安装的 Chrome 或 Edge。没有系统浏览器时，可执行 `npx.cmd playwright install chromium` 安装测试浏览器；也可以通过 PLAYWRIGHT_CHROMIUM_EXECUTABLE 指定 Chromium 可执行文件。检查会自行启动开发服务器，或复用 5173 端口上正在运行的本项目服务。

node_modules 保存安装依赖，dist 保存构建结果，test-results 保存检查失败时的记录；这些目录不提交到 Git。

## 目录结构与职责

```text
frontend/
├─ index.html
├─ public/
├─ package.json
├─ package-lock.json
├─ vite.config.ts
├─ tsconfig.json
├─ playwright.config.ts
├─ .oxlintrc.json
├─ .prettierrc.json
├─ tests/
│  └─ library.spec.ts
└─ src/
   ├─ main.tsx
   ├─ App.tsx
   ├─ pages/
   │  └─ LibraryPage.tsx
   ├─ components/
   │  ├─ AppLayout.tsx
   │  ├─ TopBar.tsx
   │  ├─ Sidebar.tsx
   │  ├─ CaseTree.tsx
   │  ├─ CaseDetails.tsx
   │  ├─ JsonEditor.tsx
   │  ├─ Assistant.tsx
   │  ├─ StatusMark.tsx
   │  └─ Icons.tsx
   ├─ mock/
   │  ├─ library.json
   │  └─ assistant.json
   ├─ features/
   │  └─ library/
   │     ├─ api.ts
   │     ├─ tree.ts
   │     └─ workspace.ts
   ├─ api/
   │  └─ http.ts
   ├─ hooks/
   │  └─ useLocalStorage.ts
   ├─ types/
   │  ├─ library.ts
   │  └─ assistant.ts
   └─ styles/
      ├─ index.css
      └─ App.css
```

| 路径                | 职责                                                                                                               |
| ------------------- | ------------------------------------------------------------------------------------------------------------------ |
| index.html、public/ | 提供页面容器、入口引用和静态资源。                                                                                 |
| main.tsx            | 启动 React，配置中文控件及全局主题。                                                                               |
| App.tsx             | 组合页面与公共布局，保存共享数据，协调助手写入和更新查看。                                                         |
| pages/              | 组合页面组件，协调用例操作及相应表单。                                                                             |
| components/         | 集中存放公共和业务界面组件。JSON 编辑器按需加载。                                                                  |
| mock/               | 保存首次打开页面时的中文示例数据与提示词配置。                                                                     |
| features/           | 按业务模块放置数据访问和处理规则。tree.ts 处理目录，workspace.ts 处理本地修订与数据，api.ts 保留真实后端读取入口。 |
| api/                | 保存业务共用的 HTTP 请求工具。                                                                                     |
| hooks/              | 保存可复用的 React 状态处理，目前包含本地存储。                                                                    |
| types/              | 定义本地用例、修订、任务、会话和写入建议的数据类型。                                                               |
| styles/             | 定义基础样式、布局、磨砂材质和不同窗口尺寸的调整。                                                                 |
| tests/              | 验证保存与冻结、右键操作、助手写入、会话管理和布局等用户操作。                                                     |

## 当前实现进度

当前交付为单个用例库页面。桌面布局包含窄顶栏、导航、约占屏幕三分之一的用例树和 JSON 编辑区；较窄窗口将内容上下排列。助手可保持为小猫入口、浮窗或右侧停靠栏。宽度不足时停靠栏覆盖显示，保留编辑区的可用宽度。

用例支持搜索、修订状态与运行结果筛选、排序、展开折叠、勾选、创建、复制、修改信息、移动、删除及导出 JSON。草稿可编辑和保存，冻结后只读；新建修订保留历史快照。修改 JSON 后，当前运行结果恢复为未运行。试运行使用预设的成功或失败结果；加入任务仅修改本地任务。

助手支持新建会话、按首条消息生成标题、重命名、切换、删除和自动保存。提示词配置来自 assistant.json，也可以直接输入。回复和建议使用本地预设逻辑生成，没有调用模型。用户确认写入后，用例出现未读更新点，可查看写入前后内容并标记已读。冻结用例的写入会先确认新建修订；过期建议和存在未保存草稿时的写入会被阻止。

页面数据保存在当前浏览器的 localStorage，包括用例、任务、编辑草稿与会话。刷新后恢复；切换浏览器、主机名或端口时使用不同存储。初始数据文件修改后，需要在“设置”中恢复演示数据才能重新载入。恢复操作会清除本机已保存的演示更改。

真实请求工具与只读接口入口仍保留，但此页面没有调用真实后端。演示数据模型不等同于后端响应契约；修订、运行结果、会话管理及提示词等交互是当前原型约定，正式接入时需要分别映射到实际接口。后端运行方式见[项目说明](../README.md)，公共接口约定见[接口说明](../docs/api.md)。

## 面向操作者的使用指南草稿（与实现同步更新，方便最后整合到页面中作为用户帮助文档）

点击用例名称查看详情。勾选用于批量加入任务，当前查看与勾选互不影响。顶部和目录中的搜索框同步；筛选、待查看更新标签和更多目录操作用于缩小范围或调整显示顺序。

在用例名称上单击右键可打开操作菜单；“编辑信息”和“移动至”打开相应表单。“新建”菜单可创建用例或目录。目录可折叠，底部选择菜单可以选择可见用例或清空选择。

在 JSON 编辑器修改草稿，确认没有格式错误后点击“保存”。“冻结”将当前修订变为只读，“新建修订”创建新的可编辑草稿。“修订历史”可以查看旧内容；历史版本不能直接修改。格式化、复制和导出操作分别位于编辑器工具区和用例更多菜单中。

右下角小猫打开或最小化助手，加号新建对话。选择提示词配置会填入预设文本，也可自由输入；Enter 发送，Shift + Enter 换行。通过“会话记录”切换、重命名或删除对话。浮窗标题可拖动，右下角可调节长宽，图钉按钮切换浮窗与右侧停靠。

助手建议经“写入当前用例”确认后生效。橙色小点表示有未读写入更新；通过更新提示或助手消息查看差异，“标记为已读”清除小点。用例被修改或新增修订后，旧建议需要重新生成。所有试运行与助手回复均为本地模拟。

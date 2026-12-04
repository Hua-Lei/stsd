# 前端开发文档

## 选型、依赖与运行说明

前端使用 TypeScript、React 和 Vite。React 负责组织组件和管理界面状态，Vite 提供本地开发服务器及构建功能，Oxlint 提供代码检查，TypeScript 提供静态类型检查。依赖及版本记录在 [package.json](package.json) 和 [package-lock.json](package-lock.json) 中。

在本目录打开 PowerShell 终端。首次获取代码后，按现有锁文件安装依赖：

```powershell
npm.cmd ci
```

安装完成后，启动开发服务器：

```powershell
npm.cmd run dev
```

在浏览器中打开终端打印的本地访问地址。停止开发服务器时按 Ctrl+C。执行 `npm.cmd run typecheck` 只做 TypeScript 类型检查，`npm.cmd run build` 会先做类型检查再把构建结果写入 dist，执行 `npm.cmd run preview` 可以在本机预览已有的构建结果。node_modules 保存安装的依赖，dist 保存构建生成的文件。

## 目录结构与职责

```text
frontend/
├─ index.html
├─ public/
├─ package.json
├─ package-lock.json
├─ vite.config.js
├─ tsconfig.json
├─ .oxlintrc.json
├─ .gitignore
├─ README.md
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
   │  ├─ StatusMark.tsx
   │  └─ Icons.tsx
   ├─ mock/
   │  └─ library.json
   ├─ features/
   │  └─ library/
   │     ├─ api.ts
   │     ├─ tree.ts
   │     └─ types.ts
   ├─ api/
   │  └─ http.ts
   └─ styles/
      ├─ index.css
      └─ App.css
```

| 路径                            | 职责                                                                                                       |
| ------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| index.html                      | 提供 React 的显示容器，并加载前端入口文件。                                                                |
| public/                         | 保存按原文件名提供的静态资源，目前包含标签页图标。                                                         |
| package.json、package-lock.json | 声明项目依赖和运行命令，并记录具体依赖版本。                                                               |
| vite.config.js                  | 配置 React 插件及开发服务器的请求代理，后端转发地址记录在 server.proxy 中。                                |
| .oxlintrc.json、.gitignore      | 分别配置代码检查规则和 Git 忽略规则。                                                                      |
| src/main.tsx                    | 启动 React，将应用连接到 HTML 容器，并加载基础样式。                                                       |
| src/App.tsx                     | 组合应用布局和当前页面，保存多个组件共同使用的状态。                                                       |
| src/pages/                      | 存放页面组件，负责整页内容的组合和页面交互状态。                                                           |
| src/components/                 | 集中存放界面组件，包括公共布局（例如导侧边栏、顶部栏）、通用组件（例如按钮）和业务相关组件（例如用例树）。 |
| src/mock/                       | 集中保存本地示例数据，通过文件名区分业务内容。                                                             |
| src/features/                   | 按业务模块保存数据访问和业务处理代码，目前包含用例库模块；类型模型在 `features/library/types.ts`。         |
| src/api/                        | 保存**各业务共用**的请求工具，目前由 http.ts 处理请求发送、错误信息及操作者标识请求头。                |
| src/styles/                     | 集中保存样式，index.css 设置基础规则，App.css 设置页面布局和外观。                                         |

业务模块中的 api.ts 保存**该业务的数据读取和接口调用**，其他处理文件保存业务所需的计算或转换函数。目前用例库模块的 tree.ts 提供目录遍历与搜索处理，展示模型与后端读模型类型集中在 types.ts，示例数据保存在 src/mock/library.json。

main.tsx 加载 App.tsx，App.tsx 组合 AppLayout.tsx 和 LibraryPage.tsx。布局组件和页面组件使用 components 中的界面组件，通过组件参数传递数据和操作函数；组件 props 和回调均有显式类型。

## 当前实现进度

当前页面展示用例库，支持目录展开收起、搜索、勾选和测试点详情查看，但还没有由草图进行具体的页面实现。页面通过[用例库数据入口](src/features/library/api.ts)读取[本地示例数据](src/mock/library.json)，运行页面不需要启动后端。其他页面导航、写操作及人工智能对话入口提供本地演示反馈。刷新页面会恢复初始交互状态。

公共请求工具和用例库只读接口函数已经建立，页面尚未调用真实后端接口。开发服务器中的请求代理配置见 [vite.config.js](vite.config.js)。后端启动方法见[后端运行说明](../README.md)，接口约定见[后端接口约定](../docs/api.md)，具体请求和响应字段由对应后端版本生成的接口文档说明。本地示例数据用于展示界面，尚未作为后端响应格式使用。

## 面向操作者的使用指南草稿（与实现同步更新，方便最后整合到页面中作为用户帮助文档）

打开用例库后，可以点击目录名称或右侧折叠符号展开、收起目录，也可以使用 Fold All 收起所有目录。点击测试点名称后，右侧会显示它的描述、JSON 和修订历史。

勾选复选框可以选择测试点，勾选目录会选择它下面的测试点。Select... 菜单提供批量选择方式；在顶部搜索框输入文字，可以筛选测试点或目录。点击清空按钮可以恢复完整列表。

当前的实现范围见[当前实现进度](#当前实现进度)。创建、修订、冻结、执行及结果查看的完整使用步骤尚未记录。

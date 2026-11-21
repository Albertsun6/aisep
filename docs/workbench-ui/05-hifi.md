# 阶段 5 · 高保真

状态：快速版原型，2026-11-21。验收清单、启发式评估、Albert 走任务都未做，见未决项。

本阶段只回答：照着线框做出来的页面，是否符合项目的设计规范、用起来顺不顺。
本阶段不谈：导航结构和页面布局该不该换。

## 做了什么

代码在工作台仓库的分支 `claude/aisep-ui-shell`（从 `origin/aisep-main` 拉出，本地一个提交 `aef127b56f`，未推送，未开 PR）：

- `frontend/src/renderer/aisep/ui/AisepShell.tsx`：AISEP 区域的外壳（内层导航 + 各页面）。
- `frontend/src/renderer/aisep/ui/demo-data.ts`：示例数据。
- `frontend/src/renderer/aisep/AisepRoot.tsx`：`/aisep/*` 改由外壳分发；原来的三区首页挪到 `/aisep/legacy`，关口页 `/aisep/gate/<分支>` 不变。

怎么打开：在该分支的检出里 `cd frontend && AO_DEV_API_TARGET=http://127.0.0.1:9 node scripts/dev-web.mjs --port 15191 --strictPort`，浏览器开 `http://localhost:15191/#/aisep/`。

| 页面 | 路径（`#/aisep/` 之后） | 数据 |
|---|---|---|
| 总览 | （空） | 示例 + 采购示例模型的元素数 |
| 待我处理 | `inbox` | 示例 |
| 全部变更、新建变更 | `changes`、`changes/new` | 示例；新建只做表单与缺项提示，不落盘 |
| 某次变更：阶段引导、进度、关口、AI 任务 | `changes/<id>/guide｜progress｜gate｜tasks` | 示例 |
| 架构全景 | `landscape` | 采购示例模型的元素，按类型归到分层 |
| 某个模型：视图、元素、健康度、相关变更 | `models/<slug>/view｜elements｜health｜changes` | 元素与校验来自示例模型；视图未做 |
| 健康度汇总、追溯与影响、查询、搜索 | `health`、`trace`、`queries`、`search` | 校验与元素来自示例模型；查询不能运行 |
| 批准记录 | `approvals` | 示例 |
| 元素详情（七项） | `element/<slug>/<名>/…` | 概览、影响（只有「报价单」有）、校验来自示例模型；追溯是示意；关系、批准历史未接 |
| 问 AI | 任何页面右上 | 只显示当前所在位置，未接对话 |

## 组件映射

| 区块 | 用的现有组件 |
|---|---|
| 页面顶栏 | `PageTopbar`、`PageTopbarTitle` |
| 列表与矩阵 | `ui/table` |
| 状态、类型标记 | `ui/badge`（neutral / outline / accent / success / warning / error） |
| 按钮与筛选 | `ui/button`（primary / accent / secondary / quiet / outline / destructive-ghost） |
| 输入 | `ui/input` |
| 内层导航、页内分项、面板 | 没有直接用现成组件，用设计令牌的类名写的（见缺口） |

缺口（未经 Albert 同意，原型里先用令牌类名顶着）：
- 内层导航：现有 `ui/sidebar` 是整个应用的侧栏，AISEP 区域里再放一层需要一个二级导航，原型里是手写的链接列表。
- 页内分项：现有 `ui/tabs` 是受控的面板切换，这里每一项要有自己的地址，原型里用链接写。
- 面板：`ui/card` 可以替换原型里的 `Panel`，没来得及换。

## 自测（不是验收）

- 类型检查：`aisep/` 目录下无错误。全仓另有 57 条错误都在 `packages/product-ui`，是这个检出没装仓库根依赖造成的，和本次改动无关，未处理。
- 现有测试：`npx vitest run src/renderer/aisep`，133 通过、19 跳过。新外壳没有写测试。
- 在浏览器里实际打开看过：总览、待我处理、关口、阶段引导、架构全景、元素详情的影响。控制台只有编排器接口的 502（网页版没有连编排器，预期内）。

## 未决项

- **验收清单未做**：深色主题、窗口变窄、长文字、加载 / 出错 / 无数据三态、纯键盘走任务，都没有逐项截图。
- **启发式评估与子代理预筛未做；Albert 没有走任务。**
- **文案没进国际化目录**：现在是写死的中文，仓库要求九种语言的目录齐全。
- 高保真先于完整线框：没画线框的页面（总览、全部变更、新建变更、AI 任务、架构全景、模型四项、健康度汇总、追溯与影响、查询、批准记录、搜索）是直接做的。
- 「变更」「领域」「需复核」「可疑链接」在元模型里未定，相关内容全是示例数据。
- 关口页的批准、驳回、要求修改不写入；真正的批准仍在原关口页 `/aisep/gate/<分支>`。
- 模型的「视图」（树、画布、属性）未做。

## 留待阶段 6

- 页面 → 组件 → MCP 工具映射表；带截图的开发文档与操作文档。

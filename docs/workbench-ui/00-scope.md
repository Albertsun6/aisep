# 阶段 0 · 阶段裁剪表

状态：Albert 2026-11-21 确认。

本阶段只回答：这次界面设计走哪些阶段、每阶段交什么、放哪。
本阶段不谈：任何页面、导航、布局。

## 项目现状（查到的）

- 工作台仓库 `aisep-workbench`（本机 `~/Desktop/AISEP/workbench/`）已有设计规范 `DESIGN.md`、设计令牌 `frontend/src/styles/tokens.css`、组件目录 `frontend/src/renderer/components/ui/`（约 30 个组件）。技术栈：Electron + React 19 + Tailwind 4 + Radix + lucide + TanStack Router。
- 现有导航：侧栏一个 AISEP 入口。`origin/aisep-main` 上已有首页三区（架构全景、待批准关口、AI 进行中）、关口页、批准进度。
- 画布：Figma 可用（pro 计划，Full 席位，MCP 可写）。
- 已有需求材料：`docs/history/workbench-reference.md` 的采访结论、`docs/methodology.md` §3 与 §10、`docs/decisions.md`（ADR-006、008、009、013）、`docs/mcp-interface.md` §2 与 §4。
- 早期草稿（混合线框原型、信息架构草稿、流程说明）留在分支 `claude/frontend-pages-dev-docs-66a56a`，只取材，不作为评审对象，不进 `main`。

## 裁剪表

| 阶段 | 裁剪 | 理由 | 交付物 |
|---|---|---|---|
| 1 发现 | 沿用 | 采访结论、方法论、ADR 已有，只整理成任务清单 | `01-tasks.md` |
| 2 信息架构 | 做 | 导航从一个入口变成以组织为容器的双轴结构，是一棵新树 | `02-ia.md`，树测试答案单放 `02-tree-test-answers.md` |
| 3 用户流程 | 做 | 批准、派 AI、关口不通过等分支多 | Figma（FigJam）+ `03-flows.md` |
| 4 线框 | 做 | 页面多，布局返工最贵；只用灰阶 | Figma + `04-wireframes.md` |
| 5 高保真 | 做，分批 | 已有规范与组件，直接在工作台仓库用现有组件写代码，不在 Figma 画高保真 | 工作台仓库 `frontend/src/renderer/aisep/` + `05-hifi.md` |
| 6 收尾 | 做 | 页面 → 组件 → MCP 工具映射表，带图的开发文档与操作文档，交接说明 | `06-handover.md` 及文档 |

借鉴记录放 `references.md`，是设计者的输入，不是评审对象。

## 已决定的取舍

- 结构：组织为最外层容器，下分资产轴（领域 → 模型 → 元素）和变更轴（一次裁剪后的 ADM 周期 → 关口 → AI 任务）；一次变更可横跨多个模型。
- 领域层界面先预留，模型少时折叠；本次不动 `modules/`。
- TOGAF 的 G 实施治理、H 变更管理不单设阶段，并入关口与进度（方法论 §3；Albert 2026-11-21 再次确认）。
- 完成度是加权合成（应产出元素覆盖率、必需追溯覆盖率、关口是否通过），向下取整；权重 4:4:2 暂定。
- 工作台只有只读工具和批准工具，界面不直接改模型，要改就派给 AI。
- 不新建设计系统；视觉以工作台仓库的 `DESIGN.md` 和 `tokens.css` 为准。
- 阶段 2–5 的关口：子代理预筛，Albert 拍板。
- 借鉴只看国外成熟软件，没有完整对标时拆开组合。

## 未决项（涉及元模型，本次只画界面，不擅自加）

- 「变更」在仓库里怎么存（现在关口按 Git 分支列，一次变更可能对应多个分支）。
- 领域层怎么存。
- 「需复核」标记（批准后又被改动）与「可疑链接」（上游改了、下游追溯链接存疑）。

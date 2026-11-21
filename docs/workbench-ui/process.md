# 工作台界面：设计流程与工具

状态：草案，2026-11-21。依据 UK Design Council 的 Double Diamond、GOV.UK Service Manual 的阶段关口、NN/g 关于保真度与评审方法的文章（出处见文末）。

## 1. 为什么分阶段

- 每个阶段只交付一种东西、只评一类问题。树测试故意只给纯文本结构，去掉位置、颜色、图片，专门评导航；这就是「隔离问题」的典型做法。
- 低保真阶段不混视觉与实现细节：精美的稿子让人过早拍板、让设计者不愿推翻；评审者会去评颜色和像素，结构问题被掩盖。
- 每个阶段结束设一个关口，过了才进下一阶段（GOV.UK 的 discovery → alpha → beta → live 就是这样）。

## 2. 阶段表

| 阶段 | 交付物 | 评审什么 | 评审方法 |
|---|---|---|---|
| 1 发现 | 用户与关键任务清单、问题陈述 | 任务全不全、优先级对不对 | 访谈、任务分析 |
| 2 信息架构 | 对象清单、站点地图（纯文本树）、导航模型 | 分组和命名能不能让人找到东西 | 树测试：给几条任务，看能否只凭文字树找到位置 |
| 3 用户流程 | 关键任务的流程图（含异常分支） | 步数、断点、回退 | 认知走查：新用户每一步知不知道该点什么 |
| 4 低保真线框 | 灰度布局，占位内容，无颜色无数据来源 | 每屏信息优先级、布局能否支撑任务 | 启发式评估（NN/g 十条） |
| 5 设计系统 | 令牌、组件库（沿用工作台 DESIGN.md） | 一致性、对比度、密度 | 组件走查 |
| 6 高保真与原型 | 视觉稿、可点击原型 | 交互细节、组件、可读性 | 可用性测试 |
| 7 交付 | 标注、令牌映射、组件对照、数据接口映射 | 实现与稿子是否一致 | 设计走查 |

本项目的对应关系：阶段 1 的输入已经有（采访结论、方法论 §10、ADR）；阶段 2 对应「以组织为容器的双轴结构」；之前做的线框原型降级为阶段 2–4 的草稿输入，不再作为评审对象。

### 本项目的裁剪（2026-11-21 定）

工作台是企业级系统，不追求花哨，**复用 Agent Orchestrator 已有的标准前端栈**：shadcn/ui（new-york 风格、neutral 色）+ Radix + Tailwind v4 + lucide 图标 + cmdk 命令面板 + TanStack Router，`frontend/src/renderer/components/ui/` 已有 30 多个组件（table、tabs、breadcrumb、card、badge、sidebar、sheet、resizable、command 等），视觉规则以 `DESIGN.md` 和 `tokens.css` 为准。由此：

| 阶段 | 裁剪后的做法 | 在哪里做 |
|---|---|---|
| 1 发现 | 用已有材料，不重做 | `docs/`、ADR |
| 2 信息架构 | 纯文本站点地图 + 对象清单 + 树测试 | 仓库 `docs/workbench-ui/ia.md`（树测试本来就只看文字） |
| 3 用户流程 | 关键任务流程图 | Figma / FigJam，评论钉在图上 |
| 4 低保真线框 | 灰框，只画布局与信息优先级 | Figma，用 shadcn/ui 的 Figma 组件包画灰框 |
| 5 设计系统 | **不新建**，继承 AO 的令牌与组件；只在缺组件时补 | 工作台仓库 |
| 6 高保真与原型 | **不在 Figma 画**，直接用 AO 组件在代码里做，开发实例就是可点原型 | 工作台仓库 `aisep/` |
| 7 交付 | 页面 → 组件 → MCP 工具的映射表、操作文档 | 本仓库 `docs/workbench-ui/` |

理由：设计系统已经存在且被上游持续维护，再在 Figma 里复刻一遍只会产生两份事实；有了固定组件库，低保真线框加组件对照表就足够开发，高保真稿不增加信息。Figma 只承担第 3、4 阶段的「可批注画布」角色。

## 3. 可用 AI 的设计工具（只看国外）

| 工具 | 覆盖阶段 | 评审 | 套已有令牌 | 代码 / MCP | 价格 | 密集桌面界面 |
|---|---|---|---|---|---|---|
| Figma（含 FigJam、Dev Mode、Make） | 2–7 全程 | 评论钉在元素上，代理可读评论 | 变量可导入 DTCG；`use_figma` 能用团队组件与变量 | 官方远程 MCP 可写画布（beta）；读设计出 React + Tailwind | Starter 免费但 MCP 额度极低；Professional 约 $16/月 | 高 |
| Penpot（开源） | 2–7 | 评论 | MCP 能读写组件、样式、令牌 | 官方 MCP，可自托管 | 免费 | 中高；MCP 只作用于当前页、需开着浏览器 |
| Google Stitch | 6 多方案发散 | 未查到 | 有 DESIGN.md 规范 | 可导出 Figma | 免费 | 未查到 |
| UX Pilot / Uizard / Visily | 4、6 | 未查 | 弱或忽略已有令牌 | 组件级导出 | $12–29/月 | 中低 |
| Relume / Framer AI | 网站 | 未查 | 自带 | 导出 React | — | 低（面向营销网站） |
| v0 | 直接出代码 | 未查 | 未查 | React | 免费 / $30 | 跳过设计评审阶段 |

## 4. 推荐组合

**方案 A：Figma + 官方 MCP，Claude Code 执行，人在 Figma 里批注。**
阶段 2–3 在 FigJam 画站点地图与流程；阶段 4 只用灰框；阶段 5 把 DESIGN.md 令牌导成 Figma 变量；阶段 6 套变量出稿；阶段 7 用 MCP 读回设计生成 React。风险：`use_figma` 仍是 beta、将来按量计费；免费档额度不够用，要 Professional 席位；字体要先上传；数据在云端。

**方案 B：Penpot 自托管 + 官方 MCP。** 分工同上，零授权费，生态与成熟度弱于 Figma。

**方案 C：前三个阶段留在仓库里。** 站点地图用纯文本树、流程用 Mermaid、线框用灰框 HTML，评审走 PR 评论；到阶段 6 再上 Figma 或 Penpot。成本最低，但评论不能钉在图上。

## 5. 出处

- https://designcouncil.org.uk/our-resources/framework-for-innovation
- https://www.gov.uk/service-manual/phases/discovery ，https://www.gov.uk/service-manual/phases/alpha
- https://www.nngroup.com/articles/ux-prototype-hi-lo-fidelity/
- https://nngroup.com/articles/card-sorting-tree-testing-differences
- https://www.nngroup.com/articles/how-to-conduct-a-heuristic-evaluation/
- https://www.nngroup.com/articles/cognitive-walkthroughs/
- https://developers.figma.com/docs/figma-mcp-server/write-to-canvas ，https://developers.figma.com/docs/figma-mcp-server/tools-and-prompts ，https://www.figma.com/pricing/
- https://help.penpot.app/mcp/
- https://blog.google/innovation-and-ai/models-and-research/google-labs/stitch-design-md/

查不到或未核实：Stitch 的额度与协作；各工具评论与版本功能多数未逐个核实；Relume、Uizard、Visily 价格来自第三方。

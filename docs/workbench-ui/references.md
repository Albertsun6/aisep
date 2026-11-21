# 工作台界面：借鉴来源

先看别人怎么做，再做取舍。本文记录每个页面参考了什么、借鉴哪一点、出处在哪。调研日期 2026-11-21，资料来自各产品的官方文档和产品页；查不到的地方单独列出，不凭印象补。

## 页面 → 参考对象

| 页面 | 参考对象 | 借鉴点 |
|---|---|---|
| 驾驶舱 | Jama Trace Score、LeanIX | 总分卡片加缺口数；「需复核」的数量 |
| ADM 引导 | Visual Paradigm Guide-Through | 三层下钻：阶段图 → 活动流程图 → 步骤页（说明 / 示例 / 执行 / 标记完成）；泳道末端是交付物 |
| 项目进度 | LeanIX 完成度、VP | 完成度 = 加权和 ÷ 权重和，向下取整；活动流程图上打勾 |
| 关口列表 | GitHub Pull requests、Bizzdesign | 状态与评审人；有条件批准 |
| 关口页 | Ardoq Visual diff、GitHub PR 评审 | 主干 / 分支 / 差异三视点切换，节点位置不动，绿新增、蓝修改、红删除、灰未变；逐项勾「已看」；Approve / Request changes |
| 校验问题 | Polarion 覆盖率报告 | 按角色生成待办 |
| 模型浏览 | Sparx EA 基线比较树、Backstage | 差异树可复用为导航；关系带类型 |
| 元素详情 | LeanIX Fact Sheet、Backstage Relations | 头部放完成度与质量印章；关系标类型、可下钻、「看全图」可调深度 / 方向 / 类型 |
| 追溯与影响 | Jama Live Trace Explorer、Coverage Explorer、DOORS Next | 分层瓦片 + 覆盖率连线；单元素影响分析；可疑链接 |
| AI 对话抽屉 | Lovable、v0、Figma Make | 点选界面元素作为引用带进对话；先暂存、再应用，出新版本 |

## 各主题的借鉴点

### ADM 引导与完成度

- **Visual Paradigm** 是唯一查到有「按 ADM 一步步引导」界面的工具：双击阶段进入活动流程图，双击活动进入步骤页。步骤页左列是步骤清单，当前步骤加粗；每步有说明、示例、执行动作和「Complete Step」。做完的活动在流程图上打勾，另有「当前位置 / 下一步」指示。每条泳道末端是交付物，泳道里的活动都完成后，可以一键生成文档。没有公开的百分比算法。
- **LeanIX** 的完成度：各子项分数的加权和 ÷ 权重和，向下取整；官方提醒成熟客户一般也只在 75–85%。
- **Sparx EA** 用 Model Wizard 按 TOGAF 生成 ADM 包结构，新版本里没查到逐步引导。**Orbus** 只有按 ADM 阶段映射工件的预置仓库。**Bizzdesign、ABACUS、Archi** 没查到 ADM 引导界面的公开文档。

### 元素详情与质量印章

- **LeanIX Fact Sheet**：头部放名称、类型、完成度、质量印章、订阅。名称、描述、必填字段或关系一改，印章就破，状态变成「Check needed」，负责人复核后重新盖章。对应我们的「批准后又被 AI 改了 → 需复核」。是否能从现有批准记录推导，待定。
- **Backstage**：实体页由多个标签路由组成。Relations 区块里每条关系标出类型，点关联实体可以继续下钻；「View graph」可以调深度、实体种类、关系类型、方向，还能合并双向关系。

### 模型差异与审批

- **Ardoq Scenarios**：同一张图在 Mainline / Scenario / Diff 三个视点之间切换，元素位置不变。合并向导按删除 / 新增 / 修改分组；修改项列出原值、主干值、场景值三列，并用状态点标出冲突。
- **Sparx EA**：基线比较按包结构以树形列出 Changed / Baseline only / Model only / Moved，可逐项合并。另有正式的 Review 元素：评审人对元素发表评论，评论显示在图上。
- **Bizzdesign**：审批流程用 BPMN 配置，支持「有条件批准」，之后再交委员会终批。
- **GitHub**：每个文件可以勾「Viewed」，勾了就折叠，头部有已看进度；提交评审时三选一：Comment / Approve / Request changes。

### 追溯与影响分析

- **Jama Live Trace Explorer**：每类规格是一块瓦片，纵向排列，测试类挂在旁边。瓦片之间的连线标出有效（绿）与可疑（红）的占比，另有总的 Trace Score。
- **Jama 三种工具分工**：Trace View 看上下两层，可以直接补关系；Coverage Explorer 对一组元素看下游缺口；Impact Analysis 只针对单个元素。
- **可疑链接**：上游改了，下游链接就标为可疑（Jama 叫 suspect，DOORS Next 叫 Link Validity）。我们的元模型目前没有这个概念，要做的话需另行设计。

### 人与 AI 共建原型

- **Lovable** 的选择模式：按 S 进入，选中的元素作为引用挂到输入框，还可以把评论线程钉在元素上。**Bolt** 的 Select、**Figma Make** 的 Point and edit 是同一个思路。
- **v0 Design Mode**：样式改动先暂存，点 Apply 才发给对话，并生成一个新版本。
- **Figma Make / Bolt / Claude Artifacts**：每次修改都留一个版本，可以预览和恢复。
- 本原型的做法：每块区域带编号（如 `G3`），对话里直接说「改 G3」；每轮改动是一次 Git 提交，可以对比、可以回退。

### 以组织为容器统一各页面（第二轮调研，只看国外产品，组合借鉴）

没有一个产品能完整对标，拆成四块分别找参考：

| 块 | 最强参考 | 借鉴点 |
|---|---|---|
| 架构仓库与企业地图 | TOGAF Architecture Repository、Ardoq、LeanIX | 仓库分区（Landscape 三级、治理日志、需求库、标准库）；Ardoq 每个组织一个 workspace |
| 架构变更与关口治理 | TOGAF 架构项目与 Governance Log、Ardoq Scenario、GitHub PR | 变更 = 对主线的分支，带差异着色与合并视图；关口结论进组织级治理日志 |
| 研发交付与 AI 任务 | Linear | Workspace → Team → Project / Initiative（可跨团队）→ Issue；Issue 可委派给代理；Inbox、My Issues、Cmd+K |
| 对象目录与统一详情页 | Backstage、Port、Cortex、Compass | Domain → System → Component；每个对象一个详情页；Scorecard 汇总健康度，Initiative 给带截止期的达标目标 |

推荐的组合层级：

| 层级 | TOGAF 概念 | 参考产品概念 | 可放的页面 |
|---|---|---|---|
| 组织 | 企业、架构仓库、治理日志 | GitHub Organization、Linear Workspace、Ardoq Organization | 驾驶舱、企业地图、治理日志、收件箱 |
| 领域（可选） | Landscape 的 Segment 级 | Backstage Domain、Notion Teamspace | 领域总览与健康度 |
| 模型（一个目录） | Capability 级 | Backstage System、Sparx 根包 | 模型浏览、校验记分卡、查询台 |
| 变更（一次 ADM 周期，可跨模型） | 架构项目、架构工作说明书 | Ardoq Scenario、LeanIX Initiative、Linear Project、Git 分支 + PR | ADM 引导、项目进度、关口、差异与影响 |
| AI 任务 | 工作包 | Linear Issue（可委派代理）、Port Action Run | AI 对话、任务队列、我的工作 |
| 元素 | 构建块 | LeanIX Fact Sheet、Backstage Component | 元素详情、追溯与影响 |

把页面串起来的手段：作用域切换器，全页按同一作用域过滤（GitHub、Azure DevOps）；对象中心的详情页，处处可链（Backstage、LeanIX）；变更即分支，关口和 PR 都挂在变更上（Ardoq、GitHub）；记分卡汇总健康度（Compass、Cortex）；收件箱、我的工作与自助动作（Linear、Port）。

取证限制：TOGAF 官方站 pubs.opengroup.org 现在要登录，只用到搜索摘要与页面地址，原文措辞待登录核对；Bizzdesign、ABACUS 的层级没查实；Visual Paradigm 是香港公司，是否算「国内软件」待定。

出处（第二轮）：
- TOGAF：https://pubs.opengroup.org/architecture/togaf91-doc/arch/chap41.html ，https://pubs.opengroup.org/architecture/togaf91-doc/arch/chap19.html ，https://pubs.opengroup.org/togaf-standard/architecture-content/index.html
- LeanIX：https://docs-eam.leanix.net/docs/configure-workspace-with-meta-model-v4 ，https://docs-eam.leanix.net/docs/initiative-modeling-guidelines
- Ardoq：https://help.ardoq.com/en/articles/43941-organizational-modeling-metamodel
- Sparx EA：https://sparxsystems.com/enterprise_architect_user_guide/17.1/the_browser_window.html
- GitHub：https://docs.github.com/en/enterprise-cloud@latest/admin/concepts/enterprise-fundamentals/enterprise-accounts ，https://github.blog/changelog/2026-06-18-repository-switcher-generally-available-in-global-navigation
- Linear：https://linear.app/docs/conceptual-model ，https://linear.app/docs/my-issues
- Azure DevOps：https://learn.microsoft.com/en-us/azure/devops/organizations/settings/about-areas-iterations
- Backstage：https://backstage.io/docs/features/software-catalog/system-model
- Compass：https://support.atlassian.com/compass/docs/what-are-scorecards/
- Port：https://docs.port.io/scorecards/scorecards-as-blueprints
- Cortex：https://docs.cortex.io/scorecards/initiatives
- Notion：https://www.notion.com/help/intro-to-teamspaces

## 查不到或证据弱的地方

- Bizzdesign、ABACUS、Archi 都没查到 ADM 引导界面。
- LeanIX 完成度页已迁到 help.sap.com，正文没抓到，相关内容来自搜索摘要；Polarion 矩阵视图的官方页面也没抓到。
- Backstage 默认实体页的标签名没查到官方来源。
- VP、Orbus 的资料多为厂商营销页。
- 模型树、查询台、路线图三处还没有专门调研，原型上标着「参考待细查」。

## 出处

- Visual Paradigm：https://www.visual-paradigm.com/tutorials/togaf-adm-tool-for-enterprise-architecture.jsp ，https://www.visual-paradigm.com/solution/togaf-guide-through-process/
- LeanIX：https://docs-eam.leanix.net/docs/fact-sheet-completeness ，https://learning.sap.com/courses/adding-first-data-to-your-sap-leanix-workspace/data-quality-with-sap-leanix
- Sparx EA：https://sparxsystems.com/enterprise_architect_user_guide/16.0/togaf_model_patterns.htm ，https://sparxsystems.com/enterprise_architect_user_guide/16.0/differences.htm ，https://www.sparxsystems.com/enterprise_architect_user_guide/17.1/formal_review_elements.html
- Orbus：https://www.orbussoftware.com/resources/downloads/togaf-92-accelerator
- Backstage：https://backstage.io/docs/getting-started/viewing-entity-relationships ，https://backstage.io/docs/next/plugins/integrating-plugin-into-software-catalog
- Ardoq：https://help.ardoq.com/en/articles/44038-getting-started-with-scenarios ，https://help.ardoq.com/en/articles/44026-how-to-merge-your-scenarios-and-mainline-data ，https://help.ardoq.com/en/articles/44110-gremlin-graph-search
- Bizzdesign：https://bizzdesign.com/blog/organizing-architecture-governance-with-workflow-and-forms
- GitHub：https://docs.github.com/en/pull-requests/how-tos/review-pull-requests/reviewing-proposed-changes-in-a-pull-request
- Jama：https://help.jamasoftware.com/ah/en/manage-content/coverage-and-traceability/live-trace-explorer/understanding-the-diagram.html ，https://help.jamasoftware.com/en/manage-content/coverage-and-traceability/coverage-explorer.html
- IBM DOORS Next：https://www.ibm.com/docs/SSYMRC_7.2/com.ibm.jazz.vvc.doc/topics/c_node_link_validity.html
- Polarion：https://blogs.sw.siemens.com/polarion/how-to-incorporate-the-correct-traceability-model-into-your-processes/
- Lovable：https://docs.lovable.dev/features/preview-toolbar
- v0：https://v0.app/docs/design-mode
- Figma Make：https://help.figma.com/hc/en-us/articles/31304485164695
- Bolt：https://support.bolt.new/building/using-bolt/rollback-backup ，https://support.bolt.new/building/visual-edits
- Claude Artifacts：https://support.claude.com/en/articles/9487310-what-are-artifacts

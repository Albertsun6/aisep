# 需求：关口页批准或驳回发布，批准的发布打 release 标签

> 按 `docs/adm/requirements/template.md` 填写。模型是唯一事实来源：需求与验收标准的正文以 `am4.ttl`、`verification.ttl` 为准，这里只记叙述、访谈结论和 IRI。
> 前缀 `:` = `https://aisep.example/model/workbench/`。

## 0. 基本信息

- 模型：`https://aisep.example/model/workbench/`
- 需求范围：对 aisep main 最新提交做发布批准或驳回，以及批准后打 release 标签
- 业务负责人：`:projectLead`（项目负责人，Albert）。它是 `arch:Stakeholder`，连不到驱动因素，原因同 `requirements-approver-scope.md` 第 8 节（aisep #83）。
- 关联阶段：需求管理；业务架构（流程细化 `:bpmnReleaseApproval`，aisep #88）；实现（aisep #89 会话脚本 `aisep/release.py`，aisep-workbench #27 关口页）

## 1. 访谈记录（2026-11-25）

- 使用者：在工作台关口页做批准的人，目前只有项目负责人；批准人规则同其他关口（只列被批模型的人类干系人）。→ `:approverRole`（复用）
- 目的：发布关口的规则已写进接口规范 §5.9 和合并校验，但从没走过一次：仓库里没有发布批准记录，也没有 release 标签；工作台关口页不提供发布关口。→ `:drvReleaseNeverExercised`、`:goalIdentifiableRelease`、`:outReleaseTagged`
- 主流程：会话从 origin/main（模型服务所读仓库最近一次 fetch 时）的最新提交 R 拉出发布批准分支 → 首页关口区列出它 → 关口页只提供发布关口，批准对象是被批模型的一个发布版本（2026-11-30 起，见第 9 节）→ Albert 批准或驳回 → 结论是批准时，会话打 `release/{yyyymmdd}-{R 前 7 位}` 标签 → 会话推送分支与标签、开批准专用 PR，按 AGENTS.md 三步合并；结论是驳回时不打标签，只推送分支、开 PR。→ `:gateApprovalFlow`（复用已有流程）
- 分工：工作台前端只调 MCP，不做 git 写操作。拉分支、打标签、推送、开 PR 由会话做；这一点和规范 §5.9 第 5 步「由工作台做」不同，在设计 PR 的 ADR 里记录。
- 边界条件：只能发布 origin/main 最新提交；标签只用日期加短提交号；同名标签已指向 R 时复用。
- 异常情况：分支准备好后 origin/main 又前进了 → 既不能批准也不能驳回，提示重新准备分支；gate 不通过 → 不能批准（驳回属于 Should 的 `:reqRejectRelease`）；同名标签指向别的提交 → 停下由人处理，不移动标签。
- 发布前提：元素是「待批准」（Proposed）也允许发布，照现行规则，服务端不要求先过前面的关口。照现状，不新增需求，只在 `:reqApproveRelease` 正文里写明。
- 不做什么：版本号标签；批准 PR 关闭未合并时自动删标签；发布后自动部署；给 workbench 仓库打标签；发布关口页显示自上次发布以来的改动。五条都写成 Won't 需求。
- 评审后补充（aisep #87 复评 n2，Albert 2026-11-25 确认）：origin/main 前进后关口页既不能批准也不能驳回；驳回时不打标签，但仍推送分支、开批准专用 PR，把驳回记录合入 main。
- 尚未回答的问题：无。

## 2. 业务语言复述 + 业务流程

- 复述：Albert 在工作台关口页，对 aisep main 的最新提交做「发布」批准或驳回。会话先从该提交拉好发布批准分支 `approval/release-{短号}-{时间}`；关口页认出这类分支后只提供「发布」关口，批准人仍只列被批模型的人类干系人，gate 不通过只能驳回。只有记录是「批准」时，会话才打 `release/{日期}-{短号}` 标签，再推送、开批准专用 PR，三步合并；驳回只合记录，不打标签。
- 流程：BPMN 细化见设计 PR（`:bpmnReleaseApproval`，经 `arch:Refines` 指向 `:gateApprovalFlow`）；分工见 ADR `:adrReleaseStepsBySessionScript`。
- 用户确认：2026-11-25，Albert。

## 3. 本阶段产出的模型元素

| 内容 | IRI | 优先级 |
|---|---|---|
| 驱动因素 | `:drvReleaseNeverExercised` | |
| 目标 | `:goalIdentifiableRelease` | |
| 成果 | `:outReleaseTagged` | |
| 需求 | `:reqApproveRelease`、`:reqTagOnlyApprovedRelease` | Must |
| 需求 | `:reqRejectRelease` | Should |
| 需求（不做） | `:reqReleaseVersionTag`、`:reqAutoDeleteReleaseTag`、`:reqDeployOnRelease`、`:reqTagWorkbenchRepo`、`:reqReleaseChangeSummary` | Won't |
| 验收标准 | `:acReleaseBranchListed`、`:acReleaseOnlyReleaseGate`、`:acReleaseStaleBlocks`、`:acReleaseGateFailBlocksApprove`、`:acReleaseApproveRecorded`、`:acTagOnApprovedRelease`、`:acNoTagOnRejectedRelease`、`:acReleaseTagReused`、`:acReleaseTagConflictStops`、`:acApprovedReleasePushed` | Must |
| 验收标准 | `:acRejectReleaseRecorded`、`:acRejectedReleasePushed` | Should |

全部经 aisep 写工具（`model_add_element`、`model_add_relationship`、`model_set_labels`、`model_remove`）写入。

## 4. 必需的追溯

- 驱动因素 Influence 目标；成果 Realization 目标；三条需求 Realization 成果。
- `:gateApprovalFlow` Realization 三条需求；`:approverRole` Assignment `:gateApprovalFlow` 已有。
- 需求 Aggregation 各自的验收标准。
- 缺：干系人 Association 驱动因素，原因同上（aisep #83）。

## 6. 出口条件

- 第 1 节没有未回答的问题，第 2 节已有用户确认。
- 每条 Must 需求都聚合了验收标准，验收标准都是一条 Given/When/Then。
- 全仓库 gate 结果为 PASS（见第 7 节）。
- 需求确认关口：照前段链路的做法，是否批准由 Albert 在合入前决定。

## 7. 关口评审输入

- gate 摘要行（全仓库）：`SUMMARY gate files=17 violations=0 warnings=13 infos=8 ... result=PASS`。
- 遗留 Warning 共 13 条：
  - 12 条是 Must 追溯缺口：两条 Must 需求和它们的 10 条验收标准还没有测试用例。按承载者分两类，代码合并关口前都要清零：
    - 关口页的 5 条（`:acReleaseBranchListed`、`:acReleaseOnlyReleaseGate`、`:acReleaseStaleBlocks`、`:acReleaseGateFailBlocksApprove`、`:acReleaseApproveRecorded`）由工作台代码承载，工作台单元测试验证。
    - 打标签、推送、开 PR 的 5 条（`:acTagOnApprovedRelease`、`:acNoTagOnRejectedRelease`、`:acReleaseTagReused`、`:acReleaseTagConflictStops`、`:acApprovedReleasePushed`）是会话执行的步骤，工作台代码里没有可测对象。设计阶段把这几步做成会话调用的脚本，由脚本的测试在 CI 里验证；ADR `:adrReleaseStepsBySessionScript` 定为 aisep 仓库的 `aisep/release.py`。
  - 2026-11-25 更新（追溯 PR）：15 个测试用例与 CI 测试结果已补——脚本 8 个（aisep main 1b84c74，运行 45471079546），关口页与首页 7 个（aisep-workbench aisep-main 9494224，运行 45472332687）；`:releaseScriptCode` 与 `:gatePageCode` 经 `aisep:Implementation` 实现 `:bpmnReleaseApproval`。12 条 Must 追溯缺口全部清零，全仓库 gate 只剩采购模型原有的 1 条 Warning。
  - 1 条是采购模型原有的 Warning，与本需求无关。
- Info：5 条新的 Won't 需求是孤立元素，按设计不连（另 3 条是前段链路的 Won't）。
- 两条 Verification 直连需求、不经验收标准：`:tcReleaseMergeCheckFirst` → `:reqTagOnlyApprovedRelease`（打标签前先跑合并时校验，是需求整体的约束，不对应某一条 Given/When/Then）；`:tcReleaseGateMainUnknown` → `:reqApproveRelease`（读不到 origin/main 时不能决定，是需求的前置条件，第 3 节的验收标准没有单列）。
- 批准范围（若过需求确认关口）：第 3 节的全部元素。限定关系不能被批准（规范 §6.6）。

## 8. 残余风险（aisep #89 评审）

- 远端规则集 `release-tags-immutable` 只禁删除和移动 `release/*` 标签、不禁创建；会话脚本不是防恶意会话的安全边界，有推送权限的会话可以绕过脚本直接打标签。
- 形状与内容都合法、但不是 Albert 本人做出的伪造发布批准记录，任何机械核对（脚本的 `merge_check`、CI）都分不出；据此打出的标签删不掉，而批准专用 PR 尚可 revert。挡住它的仍是「AI 不得新增批准记录」的硬规则（AGENTS.md）。两条都已写进 ADR `:adrReleaseStepsBySessionScript` 的代价。

## 9. 后续：已批准模型的整模型重批（aisep #95，2026-11-25）

- 问题：发布批准的是整个模型。按 §5.9 检查项 6 与「对象的比较范围」，此后改动该模型的任何成员，都须新增一条覆盖模型 IRI 的 Approved 记录。关口页原来只能逐个勾选元素，这类 PR（第一个是 #94）无法放行。
- Albert 选方向 2：规则不变，工作台加功能（aisep-workbench #30）。新增 `:reqReapproveChangedApprovedModel`（Must），聚合 `:acWholeModelOffered` 和 `:acApprovedModelsUnknownBlocks`；由 `:gateApprovalFlow` 实现，并实现 `:outReleaseTagged`，因为发布之后模型还能继续改、再发布。
- 测试用例 4 个（`:tcWholeModelOffered`、`:tcWholeModelRelationshipOnly`、`:tcApprovedModelsPending`、`:tcApprovedModelsFailed`），测试结果取自 aisep-workbench aisep-main 上合并 #30 的 CI。
- 2026-11-30 起发布只批一个版本（Albert 题 4=A，aisep-workbench #50），新的发布不再造成整模型重批；2026-11-24 那条整模型发布批准仍有效，改 workbench 模型仍须整模型再批。没有发布版本的模型（workbench 目前没有）须先登记版本才能发布。内容关口按关口预选：`:reqGateScopePreselect`（Must），聚合 `:acGateScopePreselect`、`:acFactsVersionsNoCheckbox`、`:acGateScopeUnknownBlocks`、`:acPendingListsGate`，由 `:gateApprovalFlow` 实现。

## ADR-035 · 2026-11-29 · 项目状态可写，存在项目系统里，不进模型

- **状态**：提案（方向由 Albert 2026-11-29 选定：项目状态可写、写进 GitHub Projects、限定 ADR-013 的范围；条文待他过目）。限定 ADR-013 的适用范围，补充 ADR-024 第 7 款所引硬规则 7 的措辞；两者原文不改，以本条为准。
- **背景**：ADR-013 决定的是工作台「AI 进行中」区域的数据来源。硬规则 7 把它写成「不存在任何『上报进行中状态』的写入」，字面上连项目管理的日期、风险、受阻原因也禁止了。这些内容靠人判断，从 Git、PR、CI 推导不出来，不写就丢。
- **决策**：
  1. **ADR-013 的范围。** 只管 AI 会话的运行态，以及能从 Git 分支差异算出的改动。这两类照旧不另存。它不限制项目管理状态。
  2. **按内容分四类。**

     | 内容 | 权威来源 | 怎么更新 |
     |---|---|---|
     | AI 会话在做什么、改了多少元素 | 编排器、Git 差异 | 自动读取，不写（ADR-013） |
     | 任务完成到哪 | issue、PR、CI、批准记录 | 推导，不另存 |
     | 项目的日期、风险、受阻原因、预测、暂停决定 | GitHub Projects | 人和 AI 都可写 |
     | 工作包、依赖、交付物、负责角色 | 模型（路线图阶段） | 经 PR 与批准 |

  3. **关联。** GitHub Projects 的条目用一个文本字段写 `am4:WorkPackage` 的 IRI。模型不反向引用条目。
  4. **不进模型。** 第三类内容不写成模型元素或属性，MCP 不为它提供写工具（接口文档 P2 不变）。
  5. **不作判据。** 项目状态不参与 `gate`、`mergecheck`、`approvalState` 推导，也不代替批准记录。
  6. **显示。** 看板把模型里的工作包与 Projects 的条目合起来显示，只读，不另存一份。
- **理由**：
  - 工作包批准后，改它的内容要重新批准（`mergecheck` 的 `unapproved-change-to-approved`）。进度若是它的属性，每次更新都要重批。
  - 模型图同时是 `gate`、推导和批准的输入，频繁变动的运行信息不应混进去（ADR-031 同样的取舍）。
  - **参考对象与差别**：
    - [GitHub Projects](https://docs.github.com/en/issues/planning-and-tracking-with-projects/sharing-project-updates)：项目状态更新可写「On track」「At risk」和起止日期，[自定义字段](https://docs.github.com/en/issues/planning-and-tracking-with-projects/understanding-fields)可放日期与文本，[GraphQL 可写状态更新](https://github.blog/changelog/2024-06-27-github-issues-projects-graphql-and-webhook-support-for-project-status-updates-and-more/)。直接采用；其[最佳实践](https://docs.github.com/en/issues/planning-and-tracking-with-projects/learning-about-projects/best-practices-for-projects)建议目标日期只留一个权威来源，第 2 款照此划分。
    - [Jira plans](https://support.atlassian.com/jira-software-cloud/docs/roll-up-values-in-advanced-roadmaps/)：父项日期可由子项汇总，人填的优先。借「可写加汇总」；差别是第二类任务完成情况只推导，不许手填。
- **未采纳的方案**：
  - 进度写成模型属性：触发重批，且污染判定输入。
  - 在仓库里放状态文件：每次更新要走 PR，且与 GitHub Projects 重复。
  - 全部推导、不许写：日期、风险和受阻原因推导不出来。
- **后果**：
  - `AGENTS.md` 硬规则 7 收窄为「模型仓库与 MCP 里不存在」，ADR-013 文末加补记。
  - 不铸 IRI，不改元模型、MCP 接口和 `mergecheck`。
  - 已知限制：模型里的工作包没有日期属性，第一版不做「计划日期对实际日期」的基线比较，只能对照范围与依赖；Projects 的编辑不经评审；项目信息的可见范围由 Projects 的可见性设置决定，需在建立时由 Albert 选定。
  - 未做：建立 GitHub Projects、给 AI 使用的 `gh` 令牌加项目权限（由 Albert 本人授权）、看板接入。

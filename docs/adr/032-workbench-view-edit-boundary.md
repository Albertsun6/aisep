## ADR-032 · 2026-11-27 · 工作台视图的查看与编辑边界

- **状态**：已采纳（Albert 2026-11-27 拍板，第 22 条）。第三批拍板第 16 条定了 Q1、Q3、Q4，均按推荐；按第 17 条在草案阶段做过一轮跨模型评审（ADR-021 第 2 款，Albert 已同意），评审意见已处理。修订 ADR-028 第 4 款的适用范围与其后果末条，原文不改，以本条为准；ADR-016 R4-5、ADR-017 R3 不变。按 ADR-019 第 5 款，规范、接口文档与 `AGENTS.md` 的条文在对应阶段的实现合入 `main` 前保持原口径，改写随实现 PR 一起做（见后果「文档同步」）。依据的设计提案是协调会话的「工作台视图的查看与编辑：最终设计提案」（2026-11-27，综合 model-first、diagram-first、risk-first 三份提案与一份评审意见）。
- **背景**：
  - `models/` 下现在没有一张声明视图（`arch:Diagram`）；视图只能经 CLI `tools/aisep.py diagram` 出图，工作台看不到。
  - 视图写工具不在本版（接口文档 §1）。通用写工具按名拒绝 `arch:inView`（`aisep/write_tools.py` 的不接受谓词表；接口文档 §5.2、§5.12），拒绝理由是「视图成员关系归视图，视图写工具不在本版」。ADR-028 后果末条同样写明「视图成员关系仍没有写工具，不由本条放开」。
  - 写工具的 `file` 参数只接受 `models/<slug>/<名>.ttl`，不接受子目录（`aisep/write_tools.py` 的 `file` 校验；`aisep-mcp/tests/test_actions_invariants.py` 把 `models/workbench/sub/x.ttl` 列为动作必须拒绝的落点）。加载端不受限：`aisep/gitio.py` 的 `model_files` 已含 `models/` 下的子目录。
  - 出图只在模型成员里找视图：`aisep/diagram.py` 的 `select` 遇到不带本模型 `arch:inModel` 的视图直接报错。`mergecheck` 的 `_scope` 按 `arch:inModel` 把视图计入模型的比较范围，`aisep/diff.py` 把 `arch:inView` 归到宾语视图名下（接口文档 §5.8 第 6 步「成员谓词归宾语」）。视图不带 `arch:inModel` 时 gate 已经拒绝：`modules/aisep-core/shapes.ttl` 的 `MembershipShape` 报 L1 与 L3 Violation，结果 FAIL（PR #179 实跑探针；`aisep-mcp/tests/test_set_attributes.py` 的 `test_adr032_view_facts_today` 钉住 L1 这一条）。真正没有检查的是跨模型成员：视图属 A 模型、成员属 B 模型时实跑 gate PASS，只在成员类型不在视点里时出一条 L3 视点 Warning。
  - 视点符合性已部分检查：`modules/am4/metamodel.ttl` 已加载 `archimate4_viewpoints.ttl` 与 `core-shapes.ttl`，ArchiMate 视图的成员类型不在视点 `arch:includesConcept` 里时 L3 给 Warning（同一测试钉住）。`modules/c4/metamodel.ttl` 没有加载 `c4_viewpoints.ttl`，C4 视图没有这项检查；实跑中一张以 `c4vp:SystemContext` 为视点的视图收进 ArchiMate 元素也没有视点 Warning，反而因 C4 视点 IRI 不是图里的 `arch:Viewpoint`，被 `core-shapes.ttl` 报一条 L3 Warning「必须声明恰好一个视点」。
  - 现有写工具已能改视图的一部分：`model_set_attributes` 接受视图作主语（`test_view_as_target`），`arch:viewConformsToViewpoint` 不在不接受谓词表（`RESERVED`）里，现在就能改视点（`test_adr032_view_facts_today` 实跑）；`model_remove` 能删视图并摘除以它为宾语的 `arch:inView`（接口文档 §5.5）。现在没有入口的只有 `arch:inView` 的增删与新建视图；`model_add_element` 建不出规范 §3 形状的视图：`slug` 须匹配 `SLUG_RE`（`^[A-Za-z][A-Za-z0-9]*$`，不允许 `view-{slug}` 里的 `-`），`file` 经 `_check_file` 拒收子目录。
  - 规范 §4 视图条已写「布局坐标存放在 `views/<视图>.layout.json`，不进语义模型」，但没有任何实现，§13 把「图形布局」列在第一批范围之外；`aisep/diagram.py`、`aisep/diagram_c4.py` 文件头写「no coordinates are stored anywhere」。
- **决策**：
  1. **分三阶段放开，先读后写。**
     - **P1 只读**，不需要本条放开任何写入面：**P1a 能看**（列视图、出图、点选元素联动详情与「所在视图」、切换 ref：main、分支、批准记录的 headCommit）；**P1b 能比**（关口页把视图类改动单列一组，注明「视图不可单独批准，随所属模型一起看」，可跳到视图页看两个 ref 的成员差异）。只读工具的契约随实现 PR 写进接口文档（ADR-019 第 5 款），现由 PR #174 提出 `model_list_views`、`model_render_view`；按第 17 条不做跨模型评审。P1b 不改关口页「批准候选」对视图的排除：视图不能被预填进 `approves`（R4-5）。
     - **P2 视图语义写**（新建视图、增删成员），只进 `agent` 画像；改视点、删视图现已可经 `model_set_attributes`、`model_remove` 做（见背景），P2 不另开工具，只把它们纳入第 4 款的约束并补契约。
     - **P3 布局写**：唯一的工具 `view_set_layout`，进 `agent` 与 `workbench` 两个画像。
     - 接口文档 §1「视图与布局的写工具不在本版」改为分阶段放开：P2 实现合入时改为「视图语义写工具只在 `agent` 画像（见对应小节）；布局写工具不在本版」，P3 实现合入时删去该项。
  2. **工作台的写边界。** 工作台最终是「只读 + 2 个写操作」：`governance_record_approval` 与 `view_set_layout`。工作台**永远不写模型语义**：除 `governance_record_approval` 新增批准记录文件（`models/<slug>/governance/*.ttl`，`aisep/approval.py`）外不写任何 `.ttl`，不写元素、关系、视图及其成员；新建视图、增删成员、改视点、删视图只给编码代理。接口文档 §2「工作台：只读 + 1 个写操作」与 §8 `client.ts` 草图「工作台不写模型」随 P3 实现 PR 改写；P3 之前两处原文不变。
  3. **视图文件与成员落点（修订 ADR-028 第 4 款适用范围）。** 每张视图一个文件 `models/<slug>/views/<视图 slug>.ttl`，内含视图主语块（`a arch:Diagram`、恰好一个 `arch:viewConformsToViewpoint`、恰好一个 `arch:inModel`、标签），以及全部成员三元组 `<成员> arch:inView <视图>`。成员三元组的主语仍是元素或关系（规范 §4 不变），只是**物理上落在视图文件里**，每个成员一个主语块。视图实例 IRI 按规范 §3 的 `{model}view-{slug}` 照常铸，不新铸元模型术语。
     - ADR-028 第 4 款（落点由已有三元组决定；原来没有值时写进 `rdf:type` 所在文件）**不适用于 `arch:inView`**：新增的 `arch:inView` 写进宾语视图所在的视图文件；移除时在三元组所在的文件里摘除（兼容手写在别处的旧三元组）。落点是写工具的行为约定，gate 不检查文件落点，与 ADR-028 第 4 款同一口径；手写 ttl 也按此放。
     - ADR-028 后果末条「视图成员关系仍没有写工具」：自 P2 实现合入起由 P2 的视图写工具放开。`model_add_element`、`model_set_attributes` 仍按名拒绝 `arch:inView`，拒绝理由改为指向 P2 的成员工具。
     - 写工具的落点白名单只为 P2 的视图写工具多放开 `models/<slug>/views/<视图 slug>.ttl` 这一种形状；通用写工具与动作的 `file` 参数仍只接受 `models/<slug>/<名>.ttl`，`models/<slug>/governance/` 照旧拒写（`aisep/writer.py` 的 `check_paths`）。
  4. **视图必须带 `arch:inModel`，成员只限本模型。** 自 P2 实现合入起，所有能改视图的写入口（P2 的新工具，以及现有的 `model_set_attributes` 改视点）都拒绝（`WRITE_REJECTED`）三种情形：视图没有恰好一个 `arch:inModel`（gate 已报 Violation，入口拒绝只是提前给出同一结论）；成员与视图不属同一个模型（元素与关系都按其 `arch:inModel` 判）；成员的记法与视点的记法不符（C4 视点只配 C4 元素，ArchiMate 视点只配 ArchiMate 元素；改视点时按改后的视点核对现有成员）。P2 之前现有路径不受第二、三种情形约束，这是现状，P2 的出口③覆盖现有路径。类型不在视点 `arch:includesConcept` 里不拒绝，只给 Warning：ArchiMate 视图现已由 L3（`core-shapes.ttl`）给出，不另加；C4 没有这项检查，由 P2 加载 `c4_viewpoints.ttl`（或等效的视点定义）补上，同时消掉 C4 视图「必须声明恰好一个视点」的误报。规范 §10.1 把「视点不符」列在 L4，与现状的 L3 不一致，随 P2 文档同步按现状改写。理由见「理由」第 3 条。手写 ttl 的跨模型成员与记法不符 gate 不拒，P2 也不为它们加 gate 检查，由 P1b 关口页的视图分组让人看见；升为检查的触发条件见后果「推迟项」。
  5. **批准口径不变。** 视图仍不可批准，`approves` 仍拒绝视图（R4-5）；`arch:inView` 计入视图、不计入元素（ADR-017 R3）；视图属于已批准模型时，改它的成员算改该模型，要重批该模型（R4-5 下视图改动计入所属模型；`mergecheck` 报 `unapproved-change-to-approved`）。这是现状，本条不改；P2 入口的探针只用来确认现状。布局文件不在任何 RDF 图里，不进批准对象与 `mergecheck` 的比较范围（第 6 款）。
  6. **布局是表示层文件（P3）。** 路径 `models/<slug>/views/<视图 slug>.layout.json`，可选，缺省不存在（无布局即全自动布局）。格式 `aisep-layout/1`：`{"format","view","nodes":{"<元素 IRI>":{"x","y","w","h"}}}`，整数坐标，规范化写出（键排序、每节点一行、末尾换行，读进再写出逐字节相同）；不存颜色、z 序、隐藏标志。**唯一不变式：成员只取自 RDF，布局只能改位置，不能增删或隐藏成员**——布局里多出的 IRI 忽略并给 Warning，RDF 有而布局没有的成员照样画出（由自动布局放置），`w`、`h` 低于下限时钳到下限。布局不进任何图区（领域区、工具区都不进，ADR-030 之外的第三类文件），`model_query` 读不到，只由 gate 的布局校验与出图的专门解析器读。「出图是模型的纯函数」改述为「出图是（模型，可选布局文件）的纯函数」，仍然确定。gate 布局校验：JSON 不合法、`format` 不认识、`view` 与文件名不对应 → Violation；孤儿键、未规范化 → Warning（两条分支一删成员一改布局，合并后不应让 `main` 变红）。
  7. **`view_set_layout` 的写入约束（P3）。** 入参 `{view, branch, layout|null, ifMatch}`；`ifMatch` 必填，是布局文件当前内容的 sha256，新建传 `"absent"`，不一致返回 `CONFLICT`，磁盘一个字节不改（参照 HTTP `If-Match`，RFC 9110 §13.1.1）；`layout: null` 删除文件，回到自动布局。一律拒绝三种情形：① 写默认分支；② 目标 worktree 有未提交改动（含代理的）；③ 该分支 merge-base 之后已有批准提交（新增了 `models/<slug>/governance/*.ttl`），避免让已有批准在合并时失效。复用 `aisep/approval.py` 已有的 worktree 定位、仓库锁与提交和并发撤回路径（先 `git commit --only`，发现并发提交时再撤回），提交信息用固定模板；**干净检查不能直接复用** `approval.py` 的 `_dirty`：它只比对 `models/` 下的 `.ttl` 与 `models/` 下的暂存，看不见 `.layout.json`，也看不见 `models/` 以外的改动（`aisep-mcp/tests/test_record_approval.py` 的 `test_adr032_dirty_check_ignores_non_ttl` 钉住），照搬会让②对布局文件不生效，代理未提交的布局被覆盖并提交；②按整个 worktree 的 `git status --porcelain --untracked-files=all`（含暂存与未跟踪）判，非空即拒；服务端先做格式校验与规范化再写。工作台未保存的拖动只在客户端，服务端不持有草稿（ADR-013）。
  8. **审计与分区。** P2 的视图写工具（若复用现有写工具则已在集合内）与 `view_set_layout` 进 ADR-031 第 2 款的被审计集合，成功与被拒都记，随各自实现 PR 扩充；只读的 `model_list_views`、`model_render_view` 不记。视图定义、成员、视点属于领域区（ADR-030）；只读出图工具只读领域区，ADR-030 的「查询面 → 读哪一区」表随 P1 实现 PR 加一行；布局文件按第 6 款不进任何区。
  9. **待定项（P3 入口时由 Albert 定）。** ① 布局文件的评审分级：现行 ADR-019 第 1 款、ADR-024 第 1 款下 `models/` 下不是 `.ttl` 的文件一律合并前评审，即每次拖动保存都要合并前评审；推荐「通过 gate 布局校验即走合并后评审」，定了就修订这两款与 `AGENTS.md`。② 已存坐标如何与 ELK 结合：先查 ELK 官方文档确认「有坐标节点原样保留、只放置缺坐标节点」能用哪种机制实现（layered 的 interactive 策略只用已有坐标推断分层与顺序，最终坐标会重算），查不到可行机制就改为「有坐标节点原样使用、缺坐标节点按 ELK 结果放置并对重叠给 Warning」，据此写定 P3 出口③。
  10. **评审路径与新铸 IRI。** 本条在草案阶段做过一轮跨模型评审（第 17 条）；P1 只读工具不做（第 17 条）。P2、P3 的实现 PR 走合并前独立评审；其接口契约以本条为准，不另做跨模型评审，除非实现中出现与本条不符的新证据，届时先问 Albert（ADR-021 第 2 款）。本条新铸 IRI：0 个。
- **理由**：
  1. **先读后写**：P1 只增不改、可撤回，能让 Albert 尽快在工作台看到视图；写入面会扩大批准绕过面、引入并发与审计问题，放到 P2、P3 按入口条件逐个放开。
  2. **工作台不写 RDF**：语义写入的校验、事务、审计都已集中在编码代理的写工具上，工作台再开一条 RDF 写入路径就要复制这一整套；布局只改观感、不进语义模型，是唯一值得给工作台的写操作。参照 Archi：「从视图移除」与「从模型删除」分两档——移除成员走成员工具，删元素走已有 `model_remove`。
  3. **成员落在视图文件**：调视图不碰元素文件（尤其已批准元素所在的 `am4.ttl` 等），「PR 即锁」细到单张视图，并发改不同视图不在同一文件上冲突；语义不变（主语仍是元素），图差异与 `mergecheck` 按图判，不受文件落点影响。**`inModel` 强制**：不带时 gate 已报 Violation、出图报错，入口拒绝与之同口径。**成员限本模型**：跨模型成员现在 gate PASS，是真正没有检查的缺口；跨模型成员会让 `model_remove` 删 A 模型元素时被别的模型的视图挡住（接口文档 §5.5 跨模型引用一律拒绝），出图时又被 `diagram.py` 按本模型成员静默丢掉；也关闭了 ADR-017 后果所述「未批准模型的视图收进已批准元素、没有检查项能看到」在写工具上的路径。
  4. **布局与模型分开**：参照 Structurizr（布局与模型分开、没有坐标的节点走自动布局，差别是按 IRI 而不是按名称匹配，IRI 一经创建不改，避开「改名丢布局」）、Eclipse Sirius 的 `.aird`（语义模型不知道表示层，表示层单独存、单独 diff）、JSON Canvas（节点 `{id,x,y,w,h}`，纯文本、Git 友好）。差别：不存颜色、z 序、隐藏标志，因为它们都是「布局改变观感进而改变含义」的入口。
  5. **布局写入的三条拒绝**：参照 tldraw 把 document 与 session 分开（未保存的拖动只在客户端）；条件写参照 HTTP `If-Match`。「merge-base 之后已有批准提交即拒绝」是因为批准后再写入会让 ADR-019 第 3 款的批准提交豁免不再成立，已批准的分支要重评。
  6. **不做布局合并**：coArchi 的教训是不能靠 Git 逐行合并模型；语义部分照旧由 `mergecheck` 按图判，布局冲突只给「载入对方版本」「基于对方版本重新编辑」，不提供合并。
- **未采纳的方案**：
  - 前端图库（如 `@xyflow/react`）在前端重画 ArchiMate/C4：违反接口文档的前提 P10（工作台上游接触面固定；接口文档 §8 已以 P10 为由不引入 `@modelcontextprotocol/sdk`），要改前端依赖，且与 `diagram.py` 两套渲染迟早不一致。
  - 「每次拖动保存即提交」：批准后再拖一下就让批准在合并时失效。
  - 另建 `views/*` 草稿分支体系：草稿就是 Git 分支，改动就是 `model_diff` 与关口页，合并把关是 `mergecheck`，不另建机制（参照 IcePanel Drafts 的思路，不照搬其存储）。
  - 工作台也能改成员或视点：会让工作台成为第二条 RDF 写入路径；推迟，触发条件见后果。
  - 纯动态视图（Ardoq）与不绑定模型的形状（LeanIX）：评审要稳定的图，且破坏「视图是模型的投影」。
  - 签入锁（Sparx EA、BiZZdesign）：与 Git 作为真相源冲突。
  - 视图可批准或「视图随模型批准快照」：R4-5 已决不批视图；快照推迟，触发条件见后果。
- **与已有 ADR 的关系**：
  - ADR-003：三原语不变，视图仍是 `arch:View` 的实例。
  - ADR-009、ADR-013：工作台不保存状态；未保存的布局只在客户端，布局写入是一次落到 Git 的提交，不是「进行中状态」。
  - ADR-016 R4-5、ADR-017 R3：原文不改，口径见决策第 5 款。ADR-017 后果中「视图在未批准模型里时，没有检查项能看到已批准元素的视图从属变化」：P2 的写入口按第 4 款关闭这条路径，手写 ttl 仍可能出现，残余风险照旧登记规范附录 C。
  - ADR-019：第 1 款的评审分级见第 9 款待定项①；第 2 款冻结范围内的 `mergecheck` 判据本条不改；第 3 款批准提交豁免由第 7 款③保护；第 5 款决定了文档改写的时机。
  - ADR-021 第 2 款：本条草案阶段一轮跨模型评审，见第 10 款。
  - ADR-024 第 1 款：布局文件的分级见第 9 款待定项①；新增 IRI 的视图 `.ttl`（不在 `governance/` 下）照旧属于 MVP 放宽类，走合并后评审。
  - ADR-028：第 4 款适用范围与后果末条按第 3 款修订；第 1–3、5、6 款不变，`model_set_attributes` 继续拒绝 `arch:inView`。
  - ADR-030（PR #172，已合入）：视图属于领域区，布局不进任何区，见第 8 款。
  - ADR-031（PR #171，已合入）：被审计集合随 P2、P3 扩充，见第 8 款。
- **后果**：
  - **实施的入口与出口**（出口的期望值来自独立来源：评审人写的查询或探针，不用实现者自写测试自证）：
    - **P0（本条）**。入口：Albert 第 16、17 条拍板。出口：一轮跨模型评审的意见逐条处理并写进 PR；本条合入并改为「已采纳」。
    - **P1a 能看**。入口：procurement 先手写并合入 1 张 ArchiMate 4 声明视图、1 张 C4 声明视图（按第 3 款放在 `models/procurement/views/`，带 `arch:inModel`，其中一张故意含一个视点外类型），gate PASS；工作台专用检出装好 `tools/elk`。出口：① 出图结果里的成员 IRI 集合等于评审人按 `diagram.select` 同一口径写的独立 SPARQL 结果；② 取视图改动前后两个提交为 `ref`，成员分别等于各自提交上的独立查询结果；③ 出图后工作台其它 SVG 图标的计算样式不变，系统深色、应用浅色时图背景是浅色调色板值；④ 含 `<script>`、`on*`、`foreignObject`、`javascript:` 链接的 SVG 进不了页面的可执行上下文；⑤ `workbench` 画像只多出只读工具，前端 `package.json` 与锁文件没有改动；⑥ PATH 去掉 node 时出图工具返回明确错误码，`model_query` 照常；⑦ 在工作台里给 Albert 打开 procurement 的两张视图，点选节点后右栏 IRI 与图上标识一致。
    - **P1b 能比**。入口：P1a 出口。出口：① 一个只改 `arch:inView` 的分支在关口页视图分组里出现，跳转后新增 / 移除成员等于两个 ref 的独立查询求差；② 两张图并排时箭头标记各自解析正确（DOM 检查 + 截图）；③ 带视图类条目的差异上，批准候选不含任何视图 IRI（负例）。
    - **P2 视图语义写**。入口：P0、P1a 出口；跑完三个探针并记进 PR：① 已批准模型里只加一条 `arch:inView`，`mergecheck` 报 `unapproved-change-to-approved`（确认第 5 款现状）；② 已定为不能：`model_add_element` 的 `SLUG_RE` 不允许 `-`，铸不出 `view-{slug}`，`_check_file` 拒收子目录，所以新建视图要新增工具（或为它单独放开 `slug` 与落点），P2 入口不再探；③ 确认 `model_remove` 删视图连带摘除以它为宾语的 `arch:inView`（接口文档 §5.5 所述现状）。改视点沿用 `model_set_attributes`（现已接受视图主语，接口文档 §5.12 现写「元素或关系」，随 P2 补写），只补第 4 款的记法拒绝，不另立工具。出口：① `model_add_element`、`model_set_attributes` 写 `arch:inView` 仍被拒（负例）；② 一次成员增删后 `git diff --stat` 只涉及该视图文件，元素文件 sha256 不变；③ 第 4 款的三种情形被拒，含经 `model_set_attributes` 改视点造成记法不符；④ 删视图后没有残留以它为宾语的 `arch:inView`；⑤ 通用写工具与动作写 `models/<slug>/views/x.ttl` 仍被拒（`test_actions_invariants.py` 的子目录负例照常通过）；⑥ 被拒调用在调用日志里有对应行（ADR-031 实现已合入时）；⑦ `test_merge_check_inview.py` 照常通过。
    - **P3 布局写**。入口：P2 出口；第 9 款两项已定。出口：① 两个写入方用同一个 `ifMatch` 写，后到者得 `CONFLICT`、文件不变；② 第 7 款三种情形都被拒，其中②含两条负例：worktree 里有未提交（含未跟踪）的 `views/*.layout.json` 时被拒、只有 `models/` 以外的未提交改动时也被拒，两例磁盘与分支均不变；③ 布局缺某成员时该成员照样画出，`w` 设 0 不能隐藏节点；④ 布局读进再写出逐字节相同；⑤ 加布局文件后 `model_query` 查 `?s ?p ?o` 计数不变；⑥ 已批准模型只改布局时，`mergecheck` 的 `problems` 为空；⑦ 工作台画像只多出 `view_set_layout` 一个写工具。
  - **文档同步**（随实现 PR，ADR-019 第 5 款）：P1 改接口文档 §1 注明只读工具、§2 工作台读表、§4 工具总表与画像、§5 新增小节、§8 `client.ts`，以及 ADR-030 查询面表；P2 改接口文档 §1、§5.2 与 §5.12 中「视图写工具不在本版」的拒绝理由、§5.12 `iri` 照现状写明含视图主语并补改视点的记法约束、新增视图写工具小节，规范 §4 视图条补「成员落在视图文件、`arch:inModel` 必填、成员限本模型」、§10.1「视点不符」按现状改写（ArchiMate 由 L3 `core-shapes.ttl` 给 Warning，C4 由 P2 补上）、附录 C 更新 ADR-017 残余风险的说法；P3 改接口文档 §1、§2「只读 + 2 个写操作」、§5.5 第 5 点「布局」、§8 `client.ts`，规范 §4「布局」条补「可选覆盖层」与不变式、§13 把「图形布局」改为部分在范围内、附录 C 中「布局文件出现前，删除不处理布局」，`aisep/diagram.py`、`aisep/diagram_c4.py` 文件头的「no coordinates are stored anywhere」改述；第 9 款①定为放宽时同步 `AGENTS.md`。
  - **推迟项与触发条件**（任一出现即启动）：
    - 跨模型成员（全景视图）：现在拒绝；出现真实跨模型全景需求时另立 ADR。
    - 工作台写成员或视点：不做；动作成为唯一写入途径（ADR-031 B 层触发条件①），或出现第二个使用者。
    - 视图随模型批准的快照：不做，用 `ref` 回看 headCommit 时的视图；ADR、关口模板或批准记录开始引用某张视图作证据时。
    - 手写 ttl 的跨模型成员、记法不符升为 gate 或 `mergecheck` 检查（缺 `arch:inModel` 已是 Violation，不在此列）：不做，关口页可见；出现第二个批准人（ADR-024 恢复条件②），或发现一次未被注意的此类改动进了主线。
    - `model_diff` 加布局类计数：不做（要改负例清单里的 `aisep/diff.py`）；评审者反映关口页看不出布局改动时。
    - ELK 增量布局、连线折点持久化：不做；自动放置的新节点与已存布局重叠被报告两次以上，或某视图边数超过约 30 条且走线不稳定被反馈时。
    - 布局合并工具：不做，冲突二选一；同一布局文件冲突两次以上时。
    - 前端图库：不引入；P3 的 SVG 拖动不够用（框选、连线编辑）时，届时过依赖评审。
    - 「视点不符」升为 Violation：保持 Warning；真实模型出现误导性视图时。
    - BPMN、UML、DDD、ext-* 视图与 Catalog、Matrix、规则式视图的编辑：不在本条；有模型实际需要且对应视点已接入时另议（只读出图另由各自 PR 处理）。
  - **残余风险**：布局文件不在 RDF 图里，`mergecheck` 看不到它的变化，安全性只靠第 6 款的不变式与 gate 布局校验；不变式被实现破坏（例如出图按布局隐藏了成员）时，批准人看到的图与模型不符。P3 出口③是这条的守门测试。
- **补记（2026-11-29，拍板第 32 条 Q1、Q4）：视图文件名口径与 P1a 出口⑤的范围。** Albert 2026-11-29 对 P2 设计稿的 Q1、Q4 均选推荐项，经协调会话转达。上文原文不改，与本补记不一致处以本补记为准。
  1. **视图文件名不带 `view-` 前缀。** 第 3 款的 `models/<slug>/views/<视图 slug>.ttl` 与第 6 款布局文件路径里的 `<视图 slug>`，指元模型规范（`docs/metamodel-spec.md`）§3 视图 IRI 模式 `{model}view-{slug}` 中的 `{slug}`，不含 `view-` 前缀。例：视图 `…/procurement/view-quote` 的文件是 `models/procurement/views/quote.ttl`，布局文件用同一主干。文件名与 IRI 本地名差一个 `view-`，校验「视图与文件名对应」时按 `view-` + 文件主干比对（出处：P2 设计稿 Q1 推荐理由，Albert 选的即该推荐项）。规范 §3 允许现有手写 IRI 不按命名表重命名，本地名不是 `view-{slug}` 形式的手写视图怎样对应文件名，本补记不定，留给 P3 布局校验落地时补记。P1a 手写的两张视图与 P2 视图写工具都按这个口径落点。
  2. **出口⑤只约束为重画 ArchiMate/C4 引入的前端依赖。** P1a 出口⑤「前端 `package.json` 与锁文件没有改动」防的是「未采纳的方案」里用前端图库重画 ArchiMate/C4 视图，只约束视图查看功能为此引入的依赖。`Albertsun6/aisep-workbench#34`（工作台仓库的 PR，不是本仓库 #34）为显示 BPMN XML 引入的 bpmn-js（BPMN 2.0 的标准查看器）算另一次选型，不计入出口⑤；核对出口⑤时，把 `Albertsun6/aisep-workbench#34` 对 `package.json` 与锁文件的改动从比较里排除；除此之外，为视图查看功能引入的前端依赖改动仍算不满足，与视图查看无关的依赖改动不在出口⑤范围内。
- **补记（2026-11-29，拍板第 33 条）：P3 入口的两项待定、契约加法与布局 PR 的评审分级。** Albert 2026-11-29 对 P3 设计稿（协调会话的「ADR-032 P3『布局写』最终设计稿」，经两路评审修订）的 Q1、Q2、Q4、Q6 选推荐项，Q3、Q5、Q7 是纯技术取舍、按推荐执行，经协调会话转达。上文原文不改，与本补记不一致处以本补记为准。各项随 P3 对应的实现 PR 合入 `main` 生效；规范与接口文档的条文由实现 PR 同步（ADR-019 第 5 款），本补记不代替它们。
  1. **第 9 款②定为回退口径，并收紧为「让开已有框摆放」（Q2 A）。** 按第 9 款②先查了 ELK 官方文档并用项目钉死的 elkjs 0.12.1 实跑：
     - layered 把四个策略设为 `INTERACTIVE` 时坐标仍被重算，缺坐标的节点被当成 (0,0)；`semiInteractive` 的结果与不带坐标时相同；`fixed` 算法保留坐标，但缺坐标的节点落在 (0,0)、连线没有走线；libavoid（不动节点、只走线）不在 elkjs 里，维护者答复仍不计划收入（kieler/elkjs#210）。
     - 唯一能「钉住已存节点、只放置缺坐标节点」的机制是 stress 算法的 `org.eclipse.elk.stress.fixed` 配合 `elk.interactive=true`：钉住的节点整体平移、相对位置不变，缺坐标的节点放在邻居之间（不设 `interactive` 时 `fixed` 不生效）。**判定不可行**，Albert 确认：① 不支持边界嵌套：stress 的「Supported Options」只有 Desired Edge Length、Fixed Position、Inline Edge Labels、Interactive、Iteration Limit、Layout Dimension、节点标签与尺寸几项、Port Label Placement、Stress Epsilon，没有 Hierarchy Handling，C4 出图依赖 `INCLUDE_CHILDREN`；② 不防重叠：同一列表没有间距或去重叠选项，实测新节点压住了钉住的节点，等于藏住成员，正是第 6 款要防的事；③ 只走直线：列表没有 Edge Routing，现有 ArchiMate 与 C4 出图都是正交走线；④ 它是力导向算法（文档 Category: Force），拖一个节点就让缺坐标的部分从分层风格变成弹簧风格。整体平移可以减回去，不作否决理由。出处：https://eclipse.dev/elk/reference/algorithms/org-eclipse-elk-stress.html 、https://eclipse.dev/elk/reference/options/org-eclipse-elk-stress-fixed.html 、https://eclipse.dev/elk/reference/algorithms/org-eclipse-elk-fixed.html 。
     - 据此写定 P3 出口③：有坐标的节点原样使用 `x`、`y`，`w`、`h` 取存值与出图器按标签算出的自然尺寸中较大者（只能放大，`w` 设 0 不能隐藏）；缺坐标的节点保留 ELK layered 给出的相对排布，按组（ArchiMate 按层、C4 按所属边界）整组平移到不压住任何已有叶子框、也不进入非祖先外框的位置。与第 9 款②原文「按 ELK 结果放置并对重叠给 Warning」的差别：原文的放法实测会直接压住已存节点，所以收紧；放置仍以 ELK 的结果为基础。外框（C4 边界、部署节点）的几何一律从子节点推出，布局里给外框存的键忽略并给 Warning；外框长大后罩住别的叶子、ArchiMate 层带纵向交叠，只给 Warning。
     - 有布局时连线由服务端按最终坐标画直角折线、不避障，穿过无关叶子框时给 Warning（Q3 A），不再用 ELK 的走线；没有布局文件时出图输出逐字节不变。
  2. **成员含关系。** 第 6 款的唯一不变式所说的「成员」按第 3 款与规范 §4 包括关系：布局不能让关系看不见（两框贴紧使连线长度为零、两框重叠使连线整段落在重叠区里、连线整段被第三个框盖住）。出图、gate 与写工具用同一个「可见长度」判据。
  3. **第 6 款 gate 布局校验的 Violation 集合（解释与扩展）。** 第 6 款列举的「JSON 不合法、`format` 不认识、`view` 与文件名不对应」解释为下面四条 Violation：`layout-json`（不是 UTF-8、带 BOM、JSON 不合法、含 `NaN`/`Infinity`、有重复键）；`layout-format`（`format` 不是 `aisep-layout/1`，或违反 schema：坐标不是整数、是 bool、越出取值域、有多余的键、键不是绝对 IRI）；`layout-view`（`view` 不等于 `{模型基址}view-{文件主干}`，或本地名不是 `view-*`）；`layout-file-mode`（不是 100644 的普通文件，如符号链接）。它们都会让读取方的行为不确定，与「JSON 不合法」同一性质。其余一律只给 Warning：孤儿键、外框键、未规范化、视图已不存在（孤儿文件）、有叶子成员没有已存坐标（`layout-incomplete`），以及全部几何问题（部分重叠、盖住一半以上、关系不可见、稀释、连线穿框、ArchiMate 层带交叠、C4 叶子或外框跨边界）。「视图已不存在」与几何问题只给 Warning，理由同第 6 款末句：两条分支各改一处，合并后不应让 `main` 变红；拦截靠写工具的拒绝（本补记第 4 项）与评审分级（第 6 项）。schema 只允许绝对 IRI 与整数，颜色、z 序、隐藏标志与自由文本都存不进来。
  4. **第 7 款的契约加法。** 第 7 款的三种拒绝不变，入参只加一个可选的 `repo`（见下面「路径与入参收紧」），其余是加法或加严，不改变条文意图：
     - **三种「藏东西」的情形写入时拒绝（Q4 A）**，均为 `WRITE_REJECTED`：叶子被另一个叶子盖住一半以上（`layout-occludes-member`）、关系的可见长度不足（`layout-hides-relationship`）、图面被稀释（`layout-too-sparse`）。其余几何问题只放进出参 `warnings`，不拒。判据的阈值先用初值，开工前用现有两张 procurement 视图的自动布局标定。
     - **路径与入参收紧**：目标路径是符号链接（从 `models` 起逐级 `lstat`）、被 Git 忽略或越出 `models/` 时拒绝（`INVALID_ARGUMENT` / `unsafe-path`）；视图本地名不是 `view-*`、记法不是 ArchiMate 或 C4、`layout.view` 不等于 `view` 时拒绝；可选的 `repo` 必须与服务器 `--repo` 是同一个仓库（`repo-outside-server`），只对本工具收紧。
     - **②干净检查加严**：在第 7 款的 `git status --porcelain --untracked-files=all` 之外（关掉 fsmonitor 与 untracked cache），任何条目带 skip-worktree 或 assume-unchanged 标志也拒绝，并逐字节核对目标文件与分支顶端相同。评审实测这两个标志下改过的文件 `git status` 输出为空。
     - **③批准检查加严**：merge-base 之后新增的 governance 文件按树比（`git diff`，能看见经合并提交带进来的）与按提交比（`git log -m`）取并集，并关掉改名识别。
     - **`ifMatch` 先比、再判 `unchanged`**：`ifMatch` 不符一律 `CONFLICT`（附 `currentEtag`，不回对方内容）；相符且内容与磁盘相同才返回 `unchanged`、不提交。成功后用旧 `ifMatch` 重放得到 `CONFLICT`，客户端在 `currentEtag` 等于本次内容的哈希时当作已保存。
     - **etag 由只读出图给出**：布局文件读不进 `model_query`（第 6 款），所以 `model_render_view` 输出 `layout.etag`（文件不存在时为 `"absent"`；布局文件是符号链接时为特殊值 `"unsafe"`，写工具对它一律拒绝 `unsafe-path`）与图坐标原点 `origin`，这是只读工具的加法式契约。
     - **坐标系与保留区平移**：布局存图坐标，不存 SVG 里 `hits` 的坐标，客户端按「布局坐标 = hit 坐标 − `origin`」换算。内容压进保留区时（ArchiMate 叶子压住层带标签列、C4 外框压住标题），整张图平移，平移量由 `origin` 吸收，`hits − origin` 仍等于存值，存的坐标不用改。
     - **「复用提交和并发撤回路径」按写法复用**：`approval.py` 的 `_adds_only`、`_landed`、`_misplaced` 都假定「恰好新增一个 governance 文件」，不能字面复用；布局写另写布局版，沿用「只读 `refs/heads/<分支>` 判是否落对、落错分支用 CAS 撤回」的原则，不改 `approval.py`。
     - **审计**：`view_set_layout` 进被审计集合（第 8 款），同时从 `DRY_RUN_TOOLS` 减掉，免得日志给它记 `dryRun`。
  5. **补记 1 留给 P3 的非 `view-*` 视图：暂不支持（Q5 A）。** 本地名不是 `view-{slug}` 形式的手写视图不能存布局：写工具拒绝（`view-name-unsupported`），gate 对这样的布局文件报 `layout-view` Violation。布局文件主干只允许小写 `[a-z][a-z0-9-]*`，与视图 `.ttl` 主干相同。现有视图都满足；出现这类视图时再补规则。
  6. **第 9 款①定为放宽（Q1 A），修订 ADR-019 第 1 款与 ADR-024 第 1 款的适用范围（两条原文不改）。** ADR-019 第 1 款的白名单增加第④类「布局文件」：PR 改到的**每一个**路径（新增、修改、删除，改名的两端都算）同时满足下面四条时，PR 走合并后评审，做法同白名单（必需检查通过即可合并，合并后派独立评审人并跟踪到结论贴出）：
     - ① 路径匹配 `models/<slug>/views/<主干>.layout.json`（slug 为 `[A-Za-z0-9][A-Za-z0-9_-]*`，主干为 `[a-z][a-z0-9-]*`，按区分大小写比较）；
     - ② 模式 100644，按 `git diff --raw` 判，口径同第 1 款（新增看新侧，删除看旧侧，修改与改名两侧都看）；
     - ③ PR 头上同一目录存在 `<主干>.ttl`；
     - ④ PR 头上 gate 的布局校验零 Violation、零 Warning（规则以 `layout-` 开头的，以及 `edge-crosses-node`、`layer-band-overlap`）。PR 头上的 gate 还没有布局校验（P3 的 gate 实现未合入），或问题无法按规则名区分时，④不成立。
     - 任一条不满足，或 PR 还改了别的路径，就按 PR 中最严的那类路径评审；这时布局文件仍算「`models/` 下不是 `.ttl` 的文件」，走合并前评审。ADR-024 第 1 款「这一类或上面的白名单」的组合口径不含第④类：与新增 IRI 的 `.ttl` 混在同一个 PR 里的布局文件也按合并前评审。三步合并照 ADR-024 第 2 款对 `models/**` 执行。
     - 理由：布局不进 RDF、不进批准对象与 `mergecheck` 的比较范围（第 5、6 款），schema 不承载自由文本，不会被执行或被代理当指令加载；拖动位置本身会带语义（拖进别的层带、别的边界，盖住、拉远），这些情形都是 gate Warning，任何一条都让④不成立，所以能免合并前评审的只剩「看起来没有误导」的布局，且④成立时 gate 算的几何就是出图的几何（全部成员都有已存坐标）。每拖一次都合并前评审，工作台的写操作就失去意义。
     - 协调会话在合并前机械核对四条（核对命令写进巡检提示词），拿不准按合并前评审；`AGENTS.md`「分支与合并」第 2 条随本补记同步。本项是治理规则改动，按 ADR-033 第 3 款经两个独立 agent 评审后合入，合并后汇总告知 Albert。
  7. **不做的两项。** 不给出图工具加「草稿预览」参数（Q6 A）：拖动时只看客户端的框，保存后才看到新连线；Albert 反馈「保存前看不到连线」影响使用，或同一张图经常保存后马上又改时再加。不给布局文件加 `.gitattributes merge=binary`（Q7 A）：Git 行级合并出的布局仍受第 6 款不变式约束、藏不住成员，合坏的 JSON 由 gate 拦下，几何问题只给 Warning，记为残余风险；发现一次合并后布局明显错乱时再加。
  8. **新铸 IRI：0 个。**
- **补记（2026-11-29，P3 实现回填）：标定结果、新增规则与实现差别。** 上一条补记合入时 P3 的代码还没合，本条按已合入的 #212（S0+S1：格式与 gate 校验）、#216（S2：出图）、#222（S3：`view_set_layout`）回填，只记事实，不新增拍板。上文原文不改，与本补记不一致处以本补记为准；字段与错误的完整口径仍看规范 §4「布局」与接口文档 §5.16、§5.20。
  1. **阈值标定结果**（上一条补记第 4 项「阈值先用初值，开工前标定」）。用两张 procurement 声明视图的自动布局标定，要求离每个阈值至少 3 倍；最终值在 `aisep/layout.py`：
     - `MIN_EDGE_VISIBLE = 15`，设计稿初值 16。#210 给「报价审批的应用使用」加了角色与两条关系之后，自动布局里最短的连线是两层之间的一条直线，可见 46 个图单位（ELK 层距）：46/16 约 2.9 倍，不到 3 倍；46/15 约 3.07 倍。余量很小：层距低于 45 就又不到 3 倍，届时要重新标定。
     - `SPARSE_GAP = 1200`、`SPARSE_RATIO = 40`、遮挡比例 `OCCLUDED_RATIO = 0.5` 都沿用初值。两张图中离阈值最近的：框到最近邻框的最大距离 199（约 6 倍），外接框与叶子面积之比 4.02（约 10 倍），没有遮挡。
  2. **新增一条 Warning 规则 `layout-notation-unsupported`**（补进上一条补记第 3 项的 Warning 清单）：视图存在，但不是出图器能排的 ArchiMate 或 C4 声明视图（如 UML 视图），它的布局文件不会被使用；gate 仍 PASS。规则名以 `layout-` 开头，所以自动落在第 6 项条件④的「零 Warning」里。
     - 另有几处对 Violation 判据的落实：`layout-view` 也管路径里的名字：直接放在 `models/<slug>/views/` 下的 `*.layout.json`，主干不是 `[a-z][a-z0-9-]*`（如有大写、下划线）或 slug 不是 `[A-Za-z0-9][A-Za-z0-9_-]*` 时报它，其它位置的 `*.layout.json` 不算布局文件、不检查；嵌套过深、解析器放弃的 JSON 报 `layout-json`；绝对 IRI 的字符集比设计稿多排除孤立代理字符。键写成视图里的关系 IRI 仍是 `layout-orphan`（Warning），说明改为关系没有自己的框。CLI gate 只在不带文件参数、且在 Git 检出里时查布局（CI 与 pre-commit 都是这种调用）。
  3. **出口⑥的对照组（T6b）改了**。设计稿的对照是「布局提交再加一条 `arch:inView`」，预期报 `unapproved-change-to-approved`。按 ADR-017 R3，`arch:inView` 计入视图、不计入元素，视图又不在已批准的模型里，这样的 PR 报不出问题（回填时另行实测：对已批准元素加一条 `arch:inView`，`problems` 为空）。对照组因此改成「布局提交 + 改已批准元素的标签」，报 `unapproved-change-to-approved`，证明探针能证伪。R3 的口径不变。
  4. **影响契约的实现差别**（全部清单在 #222、#216 的 PR 正文）。
     - **干净检查（第 7 款②）**：`git status` 再加 `--ignore-submodules=none`、`--no-renames`；目标文件与分支顶端用逐级不跟随符号链接的读取直接比字节，不用会跟随符号链接目录的 `git hash-object`。写盘前再核对一次 HEAD，工作区这时被切走或有了新提交，就在写盘前拒绝（`worktree-switched` / `concurrent-commit`），不靠事后撤回。
     - **批准检查（第 7 款③）**：按提交比用 `git log --diff-merges=separate` 代替上一条补记写的 `git log -m`，后者受 `log.diffMerges` 配置影响，可能被设成不看合并提交。同一理由，提交与读取 trailer 时固定 `trailer.*` 的相关配置。
     - **撤回的范围**：找落错的提交时，排除调用前任何分支已能到达的提交，也不看别的 worktree 检出的分支顶端，免得把以前同内容的保存当成本次的来撤回。钩子改了布局内容或提交信息时报 `commit-not-found`，提交留给人看，不自动撤回。回滚另有 `file-kept`、`taken-by-other-commit`、`rollback-stuck` 三种出口，原来的原因在 `details.cause`。
     - **审计（第 8 款）**：调用日志不加 `commit` 字段（行格式是对外契约），成功时提交号就是 `measured.target.head`；删除布局时 `files[].after` 为 `null`。
     - **拒绝的 `details.iris`**：遮挡给 [被盖住的, 盖住它的]；关系看不见给 [起点, 终点]，关系 IRI 在 `problems[].relationships`；稀释给 [离得远的节点]，整图外接框过大时为空数组。成功出参的 `warnings` 是字符串数组，与 `model_render_view` 同形。
     - **`etag` 为 `"unsafe"` 的范围**：凡不是模式 100644 的普通文件都是（含 100755），不只上一条补记写的符号链接；`source` 为 `"invalid"`。被 Git 忽略的布局文件在出图与 gate 里当作不存在，写工具则拒绝（`unsafe-path`）。本地名不是 `view-<小写主干>` 的声明视图，出图不给 `layout` 字段。
     - **出图**：ArchiMate 某层没有任何已存节点时，缺坐标的一组放在已存内容下方并左对齐；C4 新建外框放置时把内边距、标题高与最小尺寸计入占位；保留区平移取整单位，`hits − origin` 与存的整数精确相等。出图的几何 warning 按全部成员的最终位置算，gate 只算已存的框。同一对端点的多条连线会重合，没有 warning（C4 的标签已错开）；是否错开或加 warning 留作后续。
  5. **已知后果：自动布局原样存下也达不到「零 Warning」（Q1 A 与 Q3 A 叠加）。** 回填时在 `16cfcc8` 上复测：把 procurement「报价审批的应用使用」（`quote-approval-app-usage`，7 个元素、7 条关系）自动布局的坐标原样写成布局文件，工作区 `model_gate` 与 CLI gate 都是 PASS，但各报 4 条 `edge-crosses-node` Warning，别的布局规则没有报：

     | 连线（关系） | 穿过的框 |
     |---|---|
     | `rel-procurementSystem-realizes-quoteManagementService` | `procurementManager` |
     | `rel-procurementSystem-realizes-quoteManagementService` | `quoteApproval` |
     | `rel-quoteApproval-accesses-quotation` | `procurementManager` |
     | `rel-quoteApproval-realizes-reqTwoLevelApproval` | `procurementManager` |

     - 原因：没有布局文件时连线由 ELK 避障走线；有布局文件时改由服务端画不避障的直角折线（Q3 A），同样的框位就穿框了。第 6 项条件④要求零 Warning（Q1 A），所以这张图保存自动位置的 PR 走不了免合并前评审的通道。对照：同样做法下 C4 的 `procurement-platform-containers` 是零 Warning。
     - 范围：现有声明视图只有这两张，别的 ArchiMate 视图没有测。也不是任何摆法都不行：把这张图的层距和框距拉开，实测能摆出零 Warning 的布局；达不到的是「保留自动排布、原样存下」。
     - 这是 Q1 与 Q3 两个拍板叠加的结果，定的时候没有看到这组数。怎么处理**待 Albert 定**，本补记不替他定；定之前第 6 项四条照旧，这类 PR 走合并前评审。
  6. **新铸 IRI：0 个。**
- **补记（2026-11-29，连线穿框只提醒）：布局文件类的条件④放过 `edge-crosses-node` Warning（Albert 2026-11-29 定）。** 了结上一条补记第 5 项「待 Albert 定」，修订 2026-11-29（拍板第 33 条）补记第 6 项条件④；上文原文不改，不一致处以本补记为准。
  1. **条件④改为**：PR 头上 gate 的布局校验零 Violation，且除 `edge-crosses-node` 以外零 Warning。布局校验的规则范围不变（以 `layout-` 开头的，以及 `edge-crosses-node`、`layer-band-overlap`），「PR 头上的 gate 还没有布局校验，或问题无法按规则名区分时，④不成立」不变；①②③、混了别的路径就从严、三步合并都不变。只放过这一条规则的 Warning：`edge-crosses-node` 若报 Violation 照挡，以后新增的以 `layout-` 开头的规则默认照挡；新增不带该前缀的布局规则时，要同时补进条件④的规则范围与巡检核对命令。
  2. **`edge-crosses-node` 照常报出**：gate 的判据、级别（Warning）、出图与 `view_set_layout` 的 `warnings` 都不改，只是不再让 PR 落到合并前评审。
  3. **其余 Warning 仍挡**：成员被盖住（`layout-overlap`、`layout-occluded`）、关系看不见（`layout-relationship-hidden`）、稀释（`layout-sparse`）、归属误导（`layout-foreign-in-container`）、层带交叠（`layer-band-overlap`）、有成员缺坐标（`layout-incomplete`），以及孤儿键与孤儿文件、外框键、未规范化、记法不支持。
  4. **理由**：有布局时连线是服务端画的、不避障的直角折线（Q3 A），不是保存的人选的；连自动布局的位置原样存下都会穿框（上一条补记第 5 项：`quote-approval-app-usage` 4 条），按原条件这张图保存自动位置走不了这条通道，条件拦下的是画线方式，不是摆放方式。
  5. **代价（接受的残余风险）**：第 6 项理由里「只剩看起来没有误导的布局」不再完全成立。框盖在连线上面，穿框的关系可能被看成以中间那个框为端点的两段；关系可见长度不足 15 个图单位时仍由 `layout-relationship-hidden` 挡住，框的位置与归属由第 3 项各条挡住。穿框由合并后的独立评审人看，gate 照样列出每一条。
  6. **纯流程规则，没有代码按它判断**：仓库里没有代码、CI 或脚本按布局 Warning 决定是否免评审（gate 只看 Violation，`mergecheck` 不看布局）；条件④由协调会话在合并前机械核对，核对命令在巡检提示词里，随本补记同步。ADR-019、ADR-024 原文没有「零 Warning」的说法，不受影响；规范 §4「布局」与接口文档 §5.16、§5.20 只写规则与级别、不写评审条件，不改。
  7. **留后续**：工作台保存布局后的提示「这次保存有提示，有提示的布局会走合并前评审」对只有 `edge-crosses-node` 的保存不再准确，由工作台另改。重新评估的入口条件：合并后评审发现穿框让人读错关系，或出图改为避障走线（届时可收回本补记）。
  8. **新铸 IRI：0 个。**

# AISEP MCP Server 接口设计

> 已移至 [`docs/history/mcp-interface-records.md`](history/mcp-interface-records.md) 的「文首状态与事实表」，原文未改。正文里的 F1–F19 指那张表。

---

## 1. 范围与已决前提

**范围**
- 一期交付物 MCP Server（ADR-008）的全部工具接口。
- 定稿 ADR-013 留下的三处：`model.diff`、`governance.record_approval` 的活动参数、`aisep:AgentActivity`。
- 工作台 `client.ts` 的正式接口，以及 `FixtureClient` 的替换路径。

**已决前提（本文不推翻；P1 由 ADR-031 修订）**

| # | 前提 | 出处 |
|---|---|---|
| P1 | MCP 不保存任何文件外状态；写操作 = 改 Turtle 文件，进 Git。唯一例外是服务端调用日志（§3.6）：本机运维记录，不是模型或治理状态，不参与任何判定 | §8.3、ADR-008、ADR-031 |
| P2 | 不提供上报"进行中"状态的写工具；运行态读编排器；改动元素由 `model.diff` 算 | ADR-013、§8.3 |
| P3 | `model.diff` base 缺省取 merge-base；前提是模型与代码同仓、同分支。~~v1 只比较已提交内容~~：设计会话 2026-11-20 拍板 Q6 时撤销这条限制（条件一），改为 head 也可以是某分支检出的工作区（§5.8）；规范 §8.3、附录 C 与 ADR-013 的对应文字见 §9 | §8.3、附录 C、ADR-013 |
| P4 | approvalState 只由合法批准记录推导，手填是 L1 违规 | §6.6、R3、G1 |
| P5 | 批准记录在模型仓库，工作台只展示和触发 | ADR-009 |
| P6 | 提交和 CI 只认 `gate` | G10、§10.1 |
| P7 | 模型有 L0–L2 违规时 impact 拒绝输出，除非显式 `allowInvalid` | G9、§9 |
| P8 | 作者只写限定关系；IRI 由写入层生成；slug 一经创建不改 | §8.1、§3 |
| P9 | 原型 `aisep.py` 是语义基准：MCP 的判定必须与 `aisep.py gate` 一致 | 交接块 |
| P10 | 工作台的上游接触面固定（`Sidebar.tsx` 3 行、路由壳、`routeTree.gen.ts`、AO sessions 接口） | 交接块、`UPSTREAM.md` |

**一条隐含前提，写明**：MCP 写工具**不是唯一写入途径**。人和代理照样可以直接编辑 `.ttl`，最后都由 pre-commit 和 CI 的 `gate` 兜底。写工具的价值只有三点：生成 IRI、拒绝不合法的写入、级联删除。所以服务器不能假设文件只被自己改过。

**不在本版**：视图语义写工具只在 `agent` 画像（§5.18、§5.19，ADR-032 P2）；布局写工具 `view_set_layout` 见 §5.20（ADR-032 P3），看视图的两个只读工具 `model_list_views`、`model_render_view` 见 §5.15、§5.16；改元素类型；diff 比较任意目录或 index（暂存区）内容（worktree 模式只按分支名定位工作区，见 §5.8）；跨仓库的模型差异；多仓库 AO 项目（`kind=workspace`）。

---

## 2. 两类客户端的操作清单

| 操作 | 工作台 | 编码代理 | 工具 | §8.3 行 |
|---|---|---|---|---|
| 架构全景：列元素和推导出的批准状态 | ✔ 读主分支 | 可选 | `model_query`（固定查询 `ELEMENTS_QUERY`） | `model.query` |
| 待批准关口：Proposed 元素、已有批准记录 | ✔ | — | `model_query` | `model.query` |
| AI 进行中：每个会话按分支算改动元素数（含未提交改动） | ✔ `head:{worktree: branch}`、`detail:"summary"` | — | `model_diff`（worktree 模式） | `model.diff` |
| 关口页：差异图 | ✔ `head:<commit>`、`detail:"items"`（只认已提交） | — | `model_diff`（Git 引用模式） | `model.diff` |
| 关口页：校验结论 | ✔ `ref=headCommit` | — | `model_gate` | `model.gate`（**新增**，G10） |
| 关口页：影响面 | ✔ `ref=headCommit` | ✔ 改之前评估 | `model_impact` | `model.impact` |
| 触发批准（写操作之一） | ✔ | ✘ 不列出（D1） | `governance_record_approval` | `governance.record_approval` |
| 新增元素、关系 | 一期不做 | ✔ | `model_add_element`、`model_add_relationship` | 同名 |
| 删除 | 一期不做 | ✔（先 `dryRun`） | `model_remove` | `model.remove` |
| 改名称、英文名、定义（IRI 不变） | 一期不做 | ✔ | `model_set_labels`（§5.10） | `model.set_labels`（**新增**，§3"改名只改标签"的写入口） |
| 改其他属性（IRI、类型、端点不变；含改视图的视点） | 一期不做 | ✔ | `model_set_attributes`（§5.12） | `model.set_attributes`（**新增**） |
| 看视图：列声明视图与可出图的投影 | ✔ 只读 | ✔ | `model_list_views`（§5.15） | 无（规范外） |
| 看视图：画一张视图 | ✔ 只读 | ✔ | `model_render_view`（§5.16） | 无（规范外） |
| 新建视图 | ✘ | ✔ | `model_add_view`（§5.18） | 无（规范外，ADR-032 P2） |
| 增删视图成员 | ✘ | ✔ | `model_update_view_members`（§5.19） | 无（规范外，ADR-032 P2） |
| 保存、删除视图布局（不进语义模型） | ✔ 非默认分支 | ✔ | `view_set_layout`（§5.20） | 无（规范外，ADR-032 P3） |
| 写完快速自查 | — | ✔ | `model_check`（L0–L2） | `model.check` |
| L3、L4 单层诊断 | — | ✔ | `model_validate`、`model_findings` | `model.validate`、`model.findings` |
| 遗留违规清单（写前判定放过的旧违规） | ✔ "架构全景"违规计数徽标 | ✔ | `model_findings` 的 `openViolations`（§5.4） | `model.findings` |
| 提交前统一结论 | — | ✔ | `model_gate` | `model.gate`（**新增**） |
| 调用日志：被审计的写调用与动作调用（诊断用、不防篡改） | ✔ | ✘ 不列出 | `model_call_log`（§5.17） | 无（规范外，ADR-031） |
| 看自己分支改了什么（含未提交） | — | ✔ | `model_diff`（worktree 模式） | `model.diff` |
| 查看动作目录（参数 schema、步骤、前置检查提示） | ✔ 只读 | ✔ | `model_list_actions`（§5.13） | `model.list_actions`（**新增**，ADR-026） |
| 执行动作 | ✘ 不列出 | ✔ | `model_apply_action`（§5.14） | `model.apply_action`（**新增**，ADR-026） |

**工作台：只读 + 2 个写操作（批准、保存视图布局）。编码代理：读写模型，不碰治理。**

工作台三个区域的调用：

| 区域 | 调用 | 读哪份内容 | 刷新时机 |
|---|---|---|---|
| 架构全景 | `model_query(ELEMENTS_QUERY)`；违规计数徽标：`model_findings` 的 `openViolations`（§5.4） | `repo`、`ref` 都不传，取服务器启动参数 `--repo`、`--main-branch`（§3.3） | 打开页面 |
| 待批准关口 | `model_query`（Proposed 元素 + 批准记录） | 同上：主分支 | 同上 |
| 待批准关口的"已在分支批准、待合并"标记 | 对"AI 进行中"里有 `branch` 的行，`model_query(ref=branch)` 读该分支上推导出的 `arch:approvalState`，与主分支比较（见下文"怎么查已有批准记录"） | 会话分支（Q2=A） | 同"AI 进行中" |
| AI 进行中 | 每个有 `branch` 的行：`model_diff({head: {worktree: branch}, detail:"summary"})`（缺省 worktree 模式，含未提交改动） | 该分支检出的工作区：merge-base 的 Git 对象 vs 工作区磁盘文件 | 行的分支头变化或定时轮询（工作区改动不改分支头） |
| 关口页（新路由，在 `aisep/` 内） | `model_diff({head: <commit>, detail:"items"})`、`model_gate(ref=head.commit)`、按需 `model_impact(ref=head.commit)` | 固定 `head.commit`（只认已提交） | 进入页面一次 |

批准提交写在会话分支上（Q2=A），合并前主分支推导出的状态仍是 Proposed。工作台**不**用 `record_approval` 的返回值改写主分支那一行，只按上表第三行从分支上推导出的状态得出"已批准、待合并"标记。这样显示的每个状态都来自所读那份内容里的批准记录（P4、ADR-009）。

**怎么查已有批准记录**（"待批准关口"用；口径与推导函数 `aisep/core.py` 的 `derive_approval_state`、`approval_problems` 一致）：

- **查询条件**：`model_query` 在所读那份内容上（主分支：`ref` 不传；分支标记：`ref=branch`）选 `?rec a/rdfs:subClassOf* aisep:ApprovalRecord`；按模型筛时按**被批准的对象**筛，即 `?rec aisep:approves ?x` 且 `?x arch:inModel <模型 IRI>` 或 `?x` 就是该模型本身，与推导一致（推导不看记录自己的 `arch:inModel`；按 `?rec arch:inModel` 筛会漏掉 inModel 指向别的模型、或没写 inModel 的记录，它们照样参与推导）。其余属性 `aisep:gate`、`aisep:decision`、`aisep:approvedBy`、`aisep:evidence`、`prov:generatedAtTime`、`aisep:activity` **全部用 `OPTIONAL`**，缺了某个属性的记录（多半不合法）照样列出；不按模型筛时 `aisep:approves` 也用 `OPTIONAL`。`aisep:approves`、`aisep:approvedBy` 都可多值，结果行是它们的组合，调用方按 `?rec` 聚合。记录可能在 `governance.ttl` 里，也可能在 `models/<slug>/governance/` 下一条一个文件（U2）；统一文件集合（§3.3，`aisep/gitio.py` 的 `model_files`）含子目录，查询不按文件区分。
- **分支上的"已批准、待合并"**：**不**用记录查询判定。用 `model_query(ref=branch)` 读该分支上推导出的 `arch:approvalState`（与 `ELEMENTS_QUERY` 同一选法，**另加 `arch:Model` 实例本身**：模型没有 `arch:inModel`，`ELEMENTS_QUERY` 选不到它，整模型批准会漏标），在分支上为 `arch:Approved`、在主分支上不是 `arch:Approved` 的对象，就标"已批准、待合并"。这个标记**只是提示**：批准之后分支上可能又有新提交，能不能合并以合并时校验（§5.9"合并时校验"）的结果为准。这样记录是否合法、decision 是否为 Approved、是不是该对象生效的最晚一条，都由推导函数决定，客户端不重算（分支上新增的 Rejected 记录、不合法记录、已被更晚记录覆盖的旧批准都不会被误标）。要列出分支新增了哪些记录，按 `?rec` 的 IRI 减去主分支上已有的记录，只作列表展示。
- **口径**：这样查出的是**全部**记录。哪条不合法以 `approval_problems` 的结果为准（记录 → 未通过的检查），它同时用于两处：推导忽略这些记录（并给 build Warning），L1 把它们报成 Violation（工作台经 `model_findings` 的 `openViolations` 可读到，§5.4）。`model_query` 本身不返回这个结果。推导只用合法记录：对象的状态取各关口合法记录中 `prov:generatedAtTime`（时区归一，无时区按 UTC）最晚的一条，**不分关口**（§6.6），把它的 `aisep:decision` 映射成状态（`aisep:DecisionApproved` → `arch:Approved`，`aisep:DecisionRejected` → `aisep:Rejected`，`aisep/core.py` 的 `DECISION_STATE`），不是 decision 本身；同一最晚时刻有决定不同的合法记录 → 歧义，状态留在 `arch:Proposed`；有合法的 `dcterms:isReplacedBy` → `aisep:Superseded`。批准记录、AI 活动、`arch:Stakeholder` 自身不推导 approvalState（口径 A，PR #29）。
- **用法**：工作台显示的状态只读推导出的 `arch:approvalState`（`ELEMENTS_QUERY`、`PENDING_QUERY`，§8），不用记录查询的结果自己重算；记录查询只用来列出"已有批准记录"（谁、哪个关口、批了什么、基于哪个提交）。

---

## 3. 服务器形态

### 3.1 实现语言与复用原型

已移至 [`docs/history/mcp-interface-mirrors.md`](history/mcp-interface-mirrors.md) 的「§3.1」，原文未改。

### 3.2 传输

| 客户端 | 传输 | 谁起进程 |
|---|---|---|
| 编码代理（Claude Code 等） | stdio | 代理按 `.mcp.json` 起，每个会话一个；cwd = 当前 worktree |
| 工作台 | **Streamable HTTP**（Q1=B，已拍板） | 开发期由开发脚本起一个常驻进程（与 AO daemon 同级），监听 `127.0.0.1` |

- 同一个程序：`aisep-mcp --transport stdio|http`。
- 选 HTTP 的唯一理由是 P10：stdio 要在 Electron 主进程起子进程，再经 preload 暴露给 renderer，要改上游的 `main.ts`、`preload.ts`。HTTP 由 renderer 直接 `fetch`，代码全部留在 `aisep/data/`。renderer 已经在用 `http://127.0.0.1` 访问 AO（`lib/api-client.ts`），注释说明 CSP 的 `connect-src` 放行了 http 127.0.0.1。
- **协议没有会话**（2026-07-28）：没有 `initialize`，没有 `Mcp-Session-Id`；每个 POST 自带 `_meta` 里的协议版本和客户端能力（客户端还可以带 clientInfo，键为 MCP Python SDK 的 `CLIENT_INFO_META_KEY`，即 `io.modelcontextprotocol/clientInfo`；调用日志把它记为调用方声明，§3.6），独立处理，返回 `application/json`。这就是 P1 在传输层的落实。调用日志不构成会话：写入只追加；唯一读它的是只读工具 `model_call_log`（§5.17），它不保存游标，结果也不参与任何判定。对 2025-11-25 客户端（如部分代理），SDK 的 `stateless_http` 模式照常服务。
- **安全面**：

| 项 | 做法 | 出处 |
|---|---|---|
| 绑定 | 只绑 `127.0.0.1` | MCP 规范 |
| Origin | 请求带 `Origin` 且不在白名单 → 403 | MCP 规范要求的只有这一条 |
| Host | 非 loopback → 拒绝 | SDK 的 DNS 重绑定防护，不是规范要求 |
| CORS | 精确白名单：`app://renderer`（打包后的 renderer）+ 开发期 Vite dev server 源；**永不**放 `*`、`null`（每个 `file://` 页和沙箱 iframe 都是 `null`）。应答 `OPTIONS` 预检，`Access-Control-Allow-Headers` 含 `Content-Type, Accept, MCP-Protocol-Version, Mcp-Method, Mcp-Name`。同 AO 的 `backend/internal/httpd/cors.go` | 不处理预检，renderer 的 `fetch` 会被浏览器拦下 |
| 白名单来源 | `--allow-origin`（可重复），同一份列表同时喂 CORS 中间件和 SDK 的 `transport_security.allowed_origins` | 两处不分叉 |
| 不带 Origin 的本机进程 | 放行（`curl` 等）。开发期不加令牌是**接受的风险**，与 AO daemon 同级；打包前必须定令牌（Q1=B 的附带条款） | 规范只说 SHOULD 认证 |

### 3.3 仓库与 worktree 的定位

- **每个工具都收可选参数 `repo`**：仓库内任意路径（主 checkout 或某个 worktree）。服务器用 `git -C <repo> rev-parse --show-toplevel` 规范化。
- `repo` 必须落在启动参数 `--allow-root`（可重复）之下，否则 `PATH_OUTSIDE_ROOT`。不依赖 MCP roots（客户端是否声明 roots 未核实，靠启动参数更可验证）。
- 不传 `repo`：取服务器的 `--repo`，再缺省取 cwd 所在仓库。编码代理一般不传；**工作台也不传**：v1 只支持单仓库项目（§1"不在本版"），工作台的服务器进程由开发脚本带 `--repo` 起。这样工作台不依赖 AO 的 `GET /api/v1/projects`，P10 的上游接触面不扩大。
- **调用日志写到哪里**（§3.6）只看启动参数，不看调用方传的 `repo`：第一个 `--allow-root` 在某个 Git 仓库里时取该仓库的 common dir，否则取 `--repo` 的 common dir；都取不到就不写、在 stderr 报警告。所以还没定位到仓库就被拒的调用（如 `PATH_OUTSIDE_ROOT`）也有地方记。
- 主分支：每次调用可传 `mainRef`；不传取启动参数 `--main-branch`，再缺省 `main`。不引入配置文件。
- **主分支解析顺序**：给的是短名 `<b>` 时，先找 `refs/remotes/<upstream>/<b>`（`upstream` 取 `<b>` 的跟踪远端，没有就 `origin`），有就用；没有才退回 `refs/heads/<b>`。理由：会话分支通常从 `origin/main` 切出，本地 `main` 落后时 merge-base 会落在更老的提交上，diff 会把队友已合入的改动算进本会话（评审实测复现）。AO 读 base 用的也是远端跟踪引用（`workspace.ts` 的 `baseRef`，如 `"origin/main"`）。输出的 `base.mainRef` 给出实际用的完整 ref 名。
- **读哪份内容**：

| 输入 | 读的内容 | 谁用 |
|---|---|---|
| 不传 `ref` | `repo` 这个 worktree 的磁盘文件（含未提交改动）。缺 `modules/` 或 `vendor/` 目录 → `MODULES_NOT_IN_REF`（目录在但内容不全仍可能报 `INTERNAL`） | 编码代理 |
| `ref: "<分支/标签/sha>"` | 该 commit 的快照：先 `git ls-tree <commit> -- models modules vendor` 查哪些路径存在，再把存在的那些按 blob 原样落到系统临时目录（不受检出、导出属性影响；缺对象报 `INTERNAL` 并指出文件），调用结束删除。缺 `modules/` 或 `vendor/`（附录 C 的独立模型仓库）→ `MODULES_NOT_IN_REF`，不静默改用服务器自带模块。`models/` 下的符号链接不保留目标（快照里写成指向自己的链接，谁也不能跟随），读到时与工作区一样记 `symlink`；其余成员照 tar 的 data 过滤器，`modules/`、`vendor/` 里指向快照外的链接让整次读取被拒，回 `PATH_OUTSIDE_ROOT`（`details: {file, reason: "link-outside-snapshot"}`，`file` 是被拒的那个链接）；这一拒绝不靠 data 过滤器自己怎么解析（按运行的 tarfile 实际落盘处指向快照外的链接，CPython 3.12.13 与 3.12.16 上实测都拒；3.12.14、3.12.15 没测）：data 过滤器之后，每个链接再按落盘写的文本（规范化即 `normpath` 后的链接文本），从它实际写到的目录起算一遍，落点在快照外的同样这样拒绝。起点是 data 过滤器给这个成员的名字（CPython 3.12.16 把含 `..` 段的名字规范化后落盘，3.12.13 照原名落盘）所在目录在磁盘上的真实位置（`realpath`，按已落盘的成员）；在 3.12.16 上，起点与文本就是它 tarfile 的 `_get_filtered_attrs` 用的 `link_dir`（取自规范化后的名字）与 `normalized`，家族探针与刻意构造树探针里结果与报文都与不加这一道时相同（实测）；文本里经过的链接不跟随，它们各自落盘时另查。起点取磁盘上的位置、不按成员名逐段推算（本格下文凡说刻意构造的树，即树项名带 `/` 或名为 `.`、`..` 的树，照常读取、两版结果不同或回 `PATH_OUTSIDE_ROOT` 的，说的是落盘这一层自身；自本格后文的树形检查起，这些树在落盘之前就整次拒绝，回 `PARSE_FAILED`（`reason: "malformed-tree"`），两版都拒，测试里关掉树形检查守着落盘这一层），因为刻意构造的树（树项名带 `/`，或名为 `.`、`..`，旁边有指向 `.` 的链接）里成员名经过链接，链接实际落在别处（CPython 3.12.13 的 data 过滤器按链接原文、经已落盘的链接解析，曾放过 `a0` → `sub/deep` 之后的 `b` → `a0/../../../x`，落盘为 `../../x`、在快照外）。data 过滤器因路径成环解析不了的链接没有落盘，起点取 data 过滤器把这个成员当作普通文件时给的名字，落盘文本从那里指向快照外的按指向快照外报，否则按成环报；这个名字本身也要经过成环的链接时，它没有可落之处，不再查、按成环报。哪些链接被拒仍可能随版本不同：3.12.13 按原文经已落盘的链接解析，`a0` → `..` 之后的 `b` → `a0/../y`（落盘为 `y`）被拒，3.12.16 照常读取（实测）；名字在链接之后含 `..` 段的刻意构造树，链接按 git 树顺序排在这棵树之前时，两版落盘处本身就不同（3.12.16 按规范化后的名字，3.12.13 经那个链接），同一提交可能一版读、一版拒，两个方向都有（实测，改前就这样；树排在链接之前时，这棵树落盘时名字里的 `zd` 还不是链接，下面两例两版分别都读、都拒）：`vendor/zd` → `.` 加树 `vendor/zd/..` 里的 `zq/zb` → `../../x`，3.12.16 写在 `vendor/zq/zb`、指向快照根下的 `x`，照常读取，3.12.13 按原名经 `zd` 算在快照根下的 `zq/zb`、指向快照外，被拒；`vendor/zs/zd` → `s/t/u`（`vendor/zs/s/t/u` 是真目录）加树 `vendor/zs/zd/..` 里的 `zp/zb` → `../../../../x`，3.12.13 写在 `vendor/zs/s/t/zp/zb`、指向 `vendor/x`，照常读取，3.12.16 写在 `vendor/zs/zp/zb`、指向快照外，被拒；这两处的链接若要经过 `models/` 里的链接才到目标（快照里它们都指向自己），也一样；若要经过成环的链接（指向自己的链接，或几个互相指向的链接）才到目标、并且按 git 树顺序排在这些成环链接之后，也一样（都不管这个文件是否被加载；`file` 是这个排在后面的链接，通常不是环里的链接：刻意构造的反例是 `a0` 指向自己、`b1` → `a0/../c2`、`c2` → `b1`，被拒的 `b1` 也在 `b1`、`c2` 的环里，只是它的路径要先经过排在前面的自指链接 `a0`；这个反例取决于 Python 的 tarfile：CPython 3.12.13 实测被拒，3.12.16 实测不拒，3.12.14 起 data 过滤器按规范化后的链接文本解析（`a0/../c2` 当作 `c2`），`b1`、`c2` 成了只由成环链接组成的环、照常读取）。只由成环链接组成的环本身，以及排在环前面或环中间的链接，不被拒，读取照常（data 过滤器按成员顺序逐个落盘，解析时允许路径缺失）；它的路径还要经过排在它前面的另一个成环链接时除外，按上一句拒绝（如上面反例里的 `b1`，同样取决于 Python 版本）。mergecheck 与 `record_approval` 的快照不做这一改写：这三个目录里任何指向快照外的链接都拒绝（不靠 data 过滤器自己怎么解析，同上），同样回 `PATH_OUTSIDE_ROOT`（mergecheck 对目标或合并结果里的记为 `check-error` 问题；目标与合并结果里都没有、只在某条 Approved 批准记录的 evidence 提交快照里读到的，记为 `evidence-gate-failed`；都不放行）；上面那种要经过排在它前面的成环链接才到目标的链接，这两处同样拒绝、回 `PATH_OUTSIDE_ROOT`（`details` 同上，mergecheck 的记法同上一句，命令行退出码 1、不打回溯），哪些拒、哪些不拒也同上；不同在于这两处 `models/` 里的链接保留目标，所以环和指进环的链接也可能都在 `models/` 里（`file` 可以是 `models/` 下的链接；读工具的快照里它指向自己，不因它被拒）；要经过 `models/` 里链接的那种，在这两处按那个链接的真实目标解析（它指向快照内的目录时读取照常）。提交里这三个目录下有两条路径（含目录）只差大小写或 Unicode 规范化（NFC 与 NFD），或完全同名（重复的树项，`git fsck` 报 `duplicateEntries`），即按 Unicode 的规范大小写不敏感比较（`NFD(casefold(NFD(路径)))`）相同时，两种快照都在读任何 blob、落任何文件之前整次拒绝，回 `PARSE_FAILED`（`details: {file, reason: "path-collision", collidesWith}`：`file` 是按 git 树顺序排在后面的那条，`collidesWith` 是排在前面、与它冲突的那条；报文点名这两条，补救是把其中一条改名或删掉）；mergecheck 的记法同上（命令行退出码 1、不打回溯），mergecheck 不读 PR 头本身的快照，它用 `git merge` 写出的合并结果不含重复的树项，所以完全同名的重复项只出现在 PR 头里、合并结果里没有时，mergecheck 不按本条报（含重复项的提交是某条 Approved 批准记录的 evidence 提交时除外，记 `evidence-gate-failed`）；自 ADR-019 2026-12-07 畸形树补记起，这类 PR 头由 §5.9 检查项 12 记 `malformed-tree`（`problem: "duplicate-name"`，见下文），本条 `path-collision` 的口径不变。这一比较用运行服务的 Python 自带的 Unicode 数据（`unicodedata.unidata_version`，Python 3.12 是 15.0.0），它不认得更新版本才加的字符，文件系统却可能认得：本机 macOS 的 APFS 把 Unicode 16 新增的 Garay 大小写字母 U+10D50 与 U+10D70、老字符 U+0264 与新增的 U+A7CB 都当作同一个文件，15.0 的比较却当作两条。所以路径（含目录）里有这份数据判为未分配（类别 `Cn`）的字符时，两种快照也在读任何 blob、落任何文件之前整次拒绝，回 `PARSE_FAILED`（`details: {file, reason: "path-unassigned-code-point", codePoint}`：`file` 是按 git 树顺序第一条含这种字符的路径，可以是目录；`codePoint` 是其中第一个这种字符，如 `"U+10D50"`；补救是改名去掉它；它若是更新版本 Unicode 才分配的字符，也可以换用 Unicode 数据里已有它的 Python 运行服务），mergecheck 的记法同上；同一提交里两种问题都有时，按 git 树顺序先遇到哪条报哪条。这一条不看有没有孪生路径：只有一条路径含这种字符（如 Unicode 15.1 新增的 CJK 扩展 I 汉字 U+2EBF0）也被拒，换用认得它的 Python（如 3.14、3.15）后照常读取；Unicode 的非字符（如 U+FDD0）在任何版本都未分配，总是被拒。实测范围（本机 macOS 27.2.1 的 APFS，大小写不敏感）：对 0–3 号与 14 号平面的 325630 个码点（除代理码点、NUL 与 `/`）各建一个单码点文件名，建文件撞上已有文件 2534 次，其中 2479 次两者的 `NFD(casefold(NFD(…)))` 相同，其余 55 次都至少有一个码点在 15.0 里未分配；APFS 拒绝建文件（EILSEQ）的 159366 个码点在 15.0 里也都未分配；多码点序列与别的文件系统没测。按 Unicode 的大小写配对稳定性政策，以后版本新增的大小写对至少有一个字符是那一版新增的，这一条据此也覆盖以后的版本，但这一推论没有在比本机更新的 APFS 上实测。这两种检查都只看树、不看文件系统：在区分大小写和规范化的文件系统（如 Linux）上，含这类路径的提交同样被拒；运行服务的 Python 的 Unicode 数据版本相同时各平台判定一致（版本不同时未分配的字符不同，判定可能不同），这是有意的保守口径；比较按全量大小写折叠，`straße.ttl` 与 `strasse.ttl` 也算冲突（macOS 默认的大小写不敏感 APFS 实测也把这两个当作同一个文件）。提交里有下面所列、git 正常提交写不出的树（下称畸形树）时，两种快照也在读任何 blob、落任何文件之前整次拒绝，回 `PARSE_FAILED`（`details: {file, reason: "malformed-tree", problem}`；报文点名路径和问题，补救是用 git 正常提交重建这棵树）。口径照 `git fsck` 读原始树对象（`fsck.c` 的 `fsck_tree`、`verify_ordered`；`aisep/gitio.py` 的 `check_tree_shape`，只读树对象、不读 blob）：这三个目录里的树中，树项名为空（`problem: "empty-name"`，fsck 的 `hasEmptyName`）、名为 `.` 或 `..`（`"dot-name"`，`hasDot`、`hasDotdot`）、名里带 `/`（`"slash-in-name"`，`fullPathname`）、与同一棵树里前面一项同名（`"duplicate-name"`，`duplicateEntries`；相邻与否都算）；这些树和根树中，树项没按 git 的顺序排在前一项之后（`"unsorted"`，`treeNotSorted`；树的名字按末尾带 `/` 比）。`file` 是按 git 树顺序（深度优先、按存储顺序，即 `git ls-tree -r` 的顺序）第一个有问题的树项，写法同 `git ls-tree` 打印的路径（名字为空的写成上级目录加 `/`，如 `vendor/`；根树里的写名字本身）。上级不是树（是链接、普通文件或 gitlink）的路径只能由名字带 `/` 的树项造出，归 `slash-in-name`。完全同名的重复项在快照里先被上面的 `path-collision` 拒（报 `path-collision`），`duplicate-name` 只在 mergecheck 直接对 PR 头与新头跑这一检查时报出（§5.9 检查项 12）：git 的索引对同一路径只留一项（后一项），`git merge` 写出的合并结果与检出读到的是后一项，`git show <提交>:<路径>` 读到的是前一项，改前 mergecheck 与合并后核验对这类 PR 头都放行（实测：`models/procurement` 里先坏后好两个 `uml.ttl`、根树里两个 `models`）。上面两种检查先查、都没有问题才查树形，所以一个提交同时有两类问题时报 `path-collision` 或 `path-unassigned-code-point`，与它们在树里的先后无关；这三个目录里（任何深度）有名字为空的树项、`git ls-tree -r` 因此列不出这棵树时，直接按树形报（改前回 `INTERNAL`）；根树里名字为空的树项不归本检查，快照的第一条 `git ls-tree` 就失败，回 `REF_NOT_FOUND`，mergecheck 记 `git-error`（都与改前相同）。树对象本身读不出（缺失、不是树，或不合 git 的树格式，即 fsck 的 `badTree`，`git hash-object --literally` 写得出）也不是畸形树：这三个目录里的回 `INTERNAL`，根树的回 `REF_NOT_FOUND`（都与改前相同）；mergecheck 记 `git-error`，合并后核验也是（改前：父提交等于 [T, H] 时直接放行；不是 [T, H]（squash 或 T 已移动）时，读不出的树对象只在 `modules/`、`vendor/` 里时记 `check-error`，`models/` 里或根树里有时（不论别的目录有没有）记 `git-error`）。根树只查顺序与 `models`、`modules`、`vendor` 三个名字是否重复：根树里这三个目录之外的树项名字不查（重名也不查）（`git ls-tree` 按路径过滤不会列出它们，不落进快照），树项名为 `.git` 也不拒（git 正常提交同样写不出：`git update-index`、`git read-tree` 拒这种路径，`git add` 不收；fsck 报 `hasDotgit`；但快照里不跑 git）。根树要查顺序，是因为根树没排好序时 `git ls-tree` 的路径过滤会提前停下：`vendor` 排在 `models` 之前时，`git ls-tree -r -- models/` 什么也不列，gate 看到零个模型文件、判 PASS（改前实测，已提交的模型文件不能解析）。改前这类树还能让一个树项落到快照里别的路径：`modules/w` → `../models/procurement` 的链接加名为 `w/uml.ttl` 的树项（`vendor/` 下同样；或 `modules/zb` → `za` → `../models` 的链接链），或不用链接、名为 `../models/procurement/uml.ttl` 的树项、名为 `..` 的子树，把已提交、不能解析的 `models/procurement/uml.ttl` 换成好字节，`model_gate(ref)`、读工具与 `record_approval` 第 3 步都判 PASS（实测）；另一些形状（上级是指向自己的链接、普通文件，未排序树里名为 `p/zb` 的链接排在指向自己的 `p` 之前，链接排在它指向的链接之前）让落盘抛原始 `OSError`、`NotADirectoryError`、`RecursionError`、`FileNotFoundError`，读工具回 `INTERNAL`（实测）。这一检查只看树、不看文件系统，各平台判定一致。mergecheck 另对 PR 头 H 的树（合并后核验时对 H 与新的主线头）跑同一检查（§5.9 检查项 12）；目标分支或合并结果的快照遇到这种树记 `check-error`，只在某条 Approved 批准记录的 evidence 提交快照里遇到的记 `evidence-gate-failed`（同上），命令行退出码 1、不打回溯；报文里的路径含非 UTF-8 字节时，命令行输出的 JSON 把它写成转义（如 `\udcff`，`json.loads` 读回原样），按 UTF-8 读这份输出不出错（改前打回溯，或写出原始字节）。不带 `ref` 时读的是磁盘，不做这几项检查 | 工作台、`record_approval` 的 gate |

- 快照里的 `modules/`、`vendor/` 也取自同一个 commit，所以"某 commit 上的 gate"可复现（vendor 8.4 MB，modules 0.9 MB；耗时在验收 T10 里量）。
- `model_diff` 不物化快照：Git 引用模式只读 Git 对象；worktree 模式 base 侧读 Git 对象，head 侧读**按分支名定位到的那个工作区**的 `models/**/*.ttl`（§5.8）。它不用上表"不传 `ref` 读 `repo` 磁盘文件"的规则：读谁的工作区由 `head.worktree` 的分支名决定，与调用方从哪个 worktree 调用无关。
- ref 安全：一律 `git rev-parse --verify --end-of-options <ref>^{commit}`；以 `-` 开头的 ref 直接 `INVALID_ARGUMENT`。
- **`repo` 指向检出里伪造的仓库目录**（SEC-3）：形似 git 目录的普通目录（有 `HEAD`、`objects/`、`refs/`、`config`）不会被当成仓库（每次 git 调用都带 `-c safe.bareRepository=explicit`）：只读工具 → `NOT_A_GIT_REPO`，写工具 → `NOT_A_WORKTREE`。启动带 `--allow-root` 时，定位出的工作区顶层还必须是它所在仓库**登记过的工作区**：主工作区，或 `git worktree list` 列出的某个 linked worktree（realpath 比较）；主工作区又不能落在 `--allow-root` 之下另一个仓库的工作区里。否则 `NOT_A_GIT_REPO`（`details.reason`：`unregistered-worktree` 或 `nested-repository`）。这样挡住的有：检出里伪造的 `.git` 目录（嵌套仓库）、指回伪仓库的 `gitdir:` 文件（多层嵌套）、伪造的 linked worktree 管理目录（`commondir` 指向真 `.git`）、子模块。被拒之前，服务器在它里面只跑过 `rev-parse` 和 `worktree list`，这两条命令不执行任何配置里的命令。放在主检出里、登记过的 linked worktree（如 `.claude/worktrees/*`）照常可用。`--allow-root` 设成更大的外层仓库时，里面的仓库都会被当成嵌套仓库拒绝，应把它收窄到要用的仓库。不带 `--allow-root` 时不做这项检查（同根目录校验）。另外每次 git 调用都带 `-c core.fsmonitor=false`，作第二道防线。被接受的仓库自己配置的过滤器、钩子照常生效（`model_diff` 的 `git status`、`governance_record_approval` 的提交）。
- 多 worktree 不需要额外机制：同一仓库的 worktree 共享对象库和 refs，从哪个 worktree 调 `model_diff`（两种模式）、带 `ref` 的读取，结果都一样。
- **按分支名定位出的 worktree 也要过根目录校验**（第二轮评审 R2-2、R2-19）：Git 允许 linked worktree 放在 `--allow-root` 之外，有仓库写权限的进程还能改 `.git/worktrees/<n>/gitdir` 让登记路径指向任意目录。所以 `model_diff` 的 worktree 模式（§5.8 第 0 步）和 `record_approval`（§5.9 第 7 步）定位出 W 后再做两项校验：`realpath(W)` 必须落在某个 `--allow-root` 之下，否则 `PATH_OUTSIDE_ROOT`；`git -C W rev-parse --git-common-dir` 的真实路径必须等于 `repo` 的 common dir，否则 `WORKTREE_NOT_FOUND`。
- **工作区文件集合只有一个口径**（R2-16）：凡读工作区模型文件的地方（`model_check`/`validate`/`findings`/`gate` 不带 `ref` 时、写工具的基线、`model_diff` 的 worktree 模式、§5.9 的脏检查、仓库 pre-commit 钩子），文件集合一律 = `git ls-files -z -- models/`（已跟踪）∪ `git ls-files -z --others --exclude-standard -- models/`（未跟踪且未被忽略），只留 `.ttl`，含子目录里的文件（如每条批准记录一个文件的 `models/<slug>/governance/*.ttl`，§5.9 第 5 步，U2）；被忽略的文件和嵌套仓库里的文件不进入。服务器、`tools/aisep.py`（不带文件参数时）和钩子共用同一函数 `aisep/gitio.py` 的 `model_files`，否则 gate 校验的是一份不会被提交的内容；只有不在 Git 检出里（如导出的压缩包）时，CLI 才退回 `glob(models/**/*.ttl, recursive=True)`，它会读进被忽略文件、嵌套仓库，还会跟随目录链接，服务器不用它。index 只用来确定文件集合，内容一律以磁盘为准。**列不全就整次拒绝**：`models/` 下有 git 打不开的目录（没有搜索（x）权限，或有搜索权限、没有读（r）权限，以及打开目录时的其他错误，如打开的文件过多（`EMFILE`），目录在 git 读到它之后才被换成普通文件（`ENOTDIR`）或删除（`ENOENT`）；被 `.gitignore` 忽略的目录、嵌套仓库与子模块里的目录 git 不进，不算），或 git 读不了决定哪些文件被忽略的忽略规则文件（见下），或列出的路径判断不了在不在（`lstat` 报 `ENOENT`、`ENOTDIR` 以外的错，如上级目录有读权限、没有搜索权限、里面只有已跟踪的文件与符号链接（或 git 不进这个目录）时的 `EACCES`，以及 `ELOOP`、`EIO`），读工作区文件集合的入口（上面列的，加上不带 `ref` 的 `model_query`、`model_impact`、`model_list_views`、`model_render_view`，七个写工具与 `model_apply_action`，`view_set_layout`（写前核对工作区，§5.20 第 4 步），§5.9 第 7 步，`tools/aisep.py` 不带文件参数的各命令，`tools/lifecycle.py check` 不带 `--at` 时）都回 `PARSE_FAILED`，`details: {file, reason: "unlistable", error, source}`：`file` 是打不开的目录（带结尾 `/`，如 `models/a/`）、读不了的忽略规则文件或判断不了的路径，`error` 是 errno 名（如 `EACCES`），`source` 标明是哪一种拒绝，三选一：`"directory"`（git 打 `could not open directory`，`file` 为目录，带结尾 `/`）、`"rule-file"`（git 打 `unable to access`，`file` 照 git 打出的原样，见下，含 `.git/info/sparse-checkout`）、`"path"`（git 没有打这两种 warning，列出的路径 `lstat` 判断不了，`file` 为该路径）；`source` 按 stderr 里第一条拒绝行的前缀取（两种 warning 混在一起时取第一条的前缀），与报文前半句（「这份规则文件读不了」或「列不出来或判断不了在不在」）同一判据，不看 `file` 的形状：下面所说认不出原文、截断、跨行的情形里，`file` 照下面的取法，可能不带结尾 `/`、可能以 `/.gitignore` 结尾（目录名含换行、截在换行前），也可能跨到之后一行，`source` 仍取第一条拒绝行的前缀对应的值；git 的 warning 里跟在目录后面的错误说明不是本进程 `os.strerror` 给出的原文时（git 与 Python 所用 C 库的措辞不同，本进程改过语言环境、`os.strerror` 成了译文，或这一行太长、被 git 截在 4096 字节处），照样整次拒绝，除下面所说跨到之后一行的情形外，`error` 为 `"unknown"`，`file` 取这一行里最后一个 `': ` 之前的部分，这一行里没有 `': ` 就取这一行余下的全部（目录路径含换行或这一行被截断时，它只是路径的开头一段）；找已知原文时不跨过之后以 `warning: `、`error: `、`hint: `、`fatal: ` 开头的行（git 自己的其他消息，如同一次遍历里的另一条 warning），已知原文只出现在这种行里时也按认不出处理；例外：认不出原文（含被截断）的那一行之后、下一条以这四个前缀开头的行之前，若有一行以 `': ` 加已知原文结尾（路径按原样打印、可以含换行，这种行与路径的后续行分不开），`file` 会一直跨到这种行里的第一行，`error` 取那一行的 errno 名，仍整次拒绝；反过来，路径含换行、换行后恰以这四个前缀之一开头时，`file` 截在换行前，即使这一行以已知原文结尾，`error` 也为 `"unknown"`，仍整次拒绝；命令行在 stderr 写明原因、退出码 1，不打回溯。不把已跟踪的文件当作已删除，不静默漏掉未跟踪的新文件，也不给部分结果；报文按 `error` 给补救（见本条末尾的表）。视图布局文件（`models/*/views/*.layout.json`，`gate` 与 `model_render_view` 读，`view_set_layout` 写前也列）按同一口径列出，同样拒绝；`.ttl` 集合完整、只有布局文件判断不了在不在时（如目录有读权限、没有搜索权限，里面只有已跟踪的布局文件），只有读布局文件的入口与 `view_set_layout` 拒绝。`ENOENT`、`ENOTDIR`（文件或某级上级目录已删除，或上级目录换成了普通文件）照旧当作已删除。git 只对打不开的目录打一行 warning（`warning: could not open directory '<目录>': <错误说明>`，git 2.17.0 起；更早的 git 不打，列不全时察觉不到）、退出码仍为 0。**忽略规则文件读不了**时 git 也只打一行 warning（`warning: unable to access '<文件>': <错误说明>`，`ENOENT`、`ENOTDIR` 不打；目录里的 `.gitignore` 从 git 2.14.0 起才打）、退出码仍为 0，并且不用这份规则：本该被忽略的文件被列进来，规则里用 `!` 取回的文件被漏掉。`file` 照 git 打出的原样，有这几种：git 遍历到的目录（`models/` 下的目录、`models/` 本身与仓库根）里的 `.gitignore`（相对仓库顶层，如 `models/a/.gitignore`、`.gitignore`）；`.git/info/exclude`（linked worktree 里是公共 git 目录下 `info/exclude` 的绝对路径）；`core.excludesFile`，照配置值打出（`~` 展开，相对路径原样），没设时默认 `$XDG_CONFIG_HOME/git/ignore`（`XDG_CONFIG_HOME` 没设时为 `~/.config/git/ignore`），通常是仓库外的绝对路径；另外，开了 sparse checkout 的 cone 模式且 `index.sparse` 为 true 时，git 读 `.git/info/sparse-checkout`，读不了也打这种 warning（`file` 为 `.git/info/sparse-checkout`），这时列出的文件并不少，照样整次拒绝（多拒，限度）；已跟踪、标了 skip-worktree 的 `.gitignore` 读不了时，git 也打这种 warning，但改从 index 读这份规则：磁盘上的内容与 index 里的相同时列出的文件并不少（被它忽略的不列，用 `!` 取回的照列；多拒，限度），不同时按 index 里的规则列（磁盘上多写的规则不生效）；都整次拒绝。git 只在拿目录里磁盘上的某个条目对照忽略规则时才读这个目录的 `.gitignore`：目录里有未跟踪的条目（含被忽略的），或有子目录（已跟踪的、被忽略的、嵌套仓库与子模块都算）；目录里只有已跟踪的文件与符号链接时（含指向目录的符号链接；只在 index 里、磁盘上已删除的子目录不算子目录）不读，它的 `.gitignore` 读不了也不打、不拒绝。目录里的 `.gitignore` git 2.32.0 起不跟随符号链接读，它是符号链接时打 `ELOOP`，同样拒绝（更早的 git 跟随链接读，不打）；有读权限、没有搜索权限的目录里有上面这种未跟踪的条目或子目录时，git 列得出名字，但不论里面有没有 `.gitignore` 都打 `EACCES`（`file` 为 `<目录>/.gitignore`；有子目录时 git 随后还打一行打不开该子目录的 warning，排在它后面），按这一条整次拒绝，`.ttl` 集合与布局文件集合都拒绝；里面只有已跟踪的文件与符号链接时 git 不找它的 `.gitignore`，仍按上面 `lstat` 的规则；被忽略的目录 git 不进、不读其中的 `.gitignore`，不算。全局配置文件（`~/.gitconfig`、`$XDG_CONFIG_HOME/git/config`）没有读权限时 git 不打 warning、跳过（其中设的 `core.excludesFile` 随之不生效，察觉不到，见下面的限度），`HOME` 不存在也不打；默认的全局忽略文件所在的某级目录没有搜索权限时（`XDG_CONFIG_HOME` 设了时为它或其下的 `git/`，没设时为 `HOME`、`~/.config`、`~/.config/git`；如 000、0600，0311 有搜索权限、不打），git 打 `EACCES`，`file` 为 `<XDG_CONFIG_HOME>/git/ignore` 或 `<HOME>/.config/git/ignore`，这个文件可能并不存在，照样整次拒绝（`core.excludesFile` 设在仓库配置或 `GIT_CONFIG_GLOBAL` 指向的文件里时，git 不读默认值，改读所设的路径，所设路径也读不了时照样打，`file` 为它）；配置里 `include.path` 指向读不了的文件时 git 打 `fatal: unable to access …` 并以非 0 退出，回 `NOT_A_GIT_REPO`。这两种 warning 都会随语言环境翻译，所以列未跟踪文件的那次调用固定 `LC_ALL=C`、去掉 `LANGUAGE`；stderr 里凡是以 `warning: could not open directory '` 或 `warning: unable to access '` 开头的行都整次拒绝，不论错误说明是什么；有几条时取 stderr 里的第一条（两种混在一起也一样）；先后：`.git/info/sparse-checkout` 最先（载入 index 时读），其次全局忽略文件、`.git/info/exclude`，其余（目录里的 `.gitignore` 与打不开的目录）按 git 遍历的顺序：目录的 `.gitignore` 在它的子目录之前，同一目录里的条目按读目录时的先后，不按名字排序；别的 warning 不拒绝。限度：目录里的 `.gitignore` 超过 100 MiB 时 git 打 `warning: ignoring excessively large pattern file: <文件>`、不用这份规则，打开了却读不出内容时（如读时 I/O 错误；`.gitignore` 是个目录时也走这条路）git 什么也不打、也不用它；这两种与上面全局配置文件读不了的情形都不拒绝。列出之后、读之前才读不了或消失的，按各入口自己的读时规则（§5.1 第 2 步、§5.8 第 4 步、§5.9 第 7 步、§5.20 第 4 步）。

  拒绝的报文以 `file` 开头、含 `error` 原值，`details` 的形状与取值不随报文变。前半句按拒绝这次调用的那条 warning 分两种：git 读不了规则文件（`unable to access`）时写「这份规则文件读不了（`error`；也可能是它所在的某级目录进不去，它本身不一定存在），判断不了哪些文件该列」（上面列的规则文件都走这一句，含 `.git/info/sparse-checkout` 与有读权限、没有搜索权限的目录里并不存在的 `.gitignore`）；git 打不开目录（`could not open directory`）或 `lstat` 判断不了时写「列不出来或判断不了在不在（`error`）」。分这两种看的是 warning 的前缀，不看 `file` 是否以 `/` 结尾（目录路径含换行、这一行被截断，或按上面所说 `file` 跨到之后一行时，打不开的目录的 `file` 不带结尾 `/`）。后半句的补救只按 `error` 定，客户端拿 `details.error` 就能给出同样的补救：

  | `error` | 什么时候出现 | 补救（报文原文） |
  |---|---|---|
  | `EACCES` | 目录没有读或搜索权限、上级目录没有搜索权限、规则文件没有读权限，或去它的某级目录没有搜索权限 | 恢复权限后重试 |
  | `EPERM` | 操作不被允许（git 的 warning 或 `lstat` 给出这个 errno 时） | 恢复权限后重试 |
  | `ELOOP` | 列出的路径上的符号链接绕成了环，或一串符号链接超过系统的层数上限（没有环也报）（`lstat`）；`core.excludesFile`、`.git/info/exclude` 本身或所在路径上的符号链接绕成了环或超过层数上限（git 跟随符号链接读这两种规则文件；开了 cone 模式与 `index.sparse` 时的 `.git/info/sparse-checkout` 是指向自己的链接也报）；目录里的 `.gitignore` 本身是符号链接（git 2.32.0 起不跟随符号链接读）。补救只看 `error`、不分这几种，其中「这个 .gitignore 本身是符号链接」只对最后一种贴切，「绕成了环」「去掉环」对超过层数上限的不贴切 | 路径上的符号链接绕成了环，或这个 .gitignore 本身是符号链接（git 不跟随），去掉环或换成普通文件后重试 |
  | `EMFILE` | git 打开的文件数到了它的上限（如 `ulimit -n` 很低、目录层数很深；git 2.54.0 先报某层的 `.gitignore`，`file` 为它） | 打开的文件数到了上限，调高打开文件数上限（如 ulimit -n）后重试 |
  | `ENFILE` | 整机打开的文件数到了上限 | 整机打开的文件数到了上限，关掉别的程序或调高系统上限后重试 |
  | `ENOENT`、`ENOTDIR` | git 读到目录之后、打开之前，目录被删除或换成了普通文件（两种 warning 里 git 只在打不开目录时对这两种 errno 打；规则文件的这两种 git 不打 warning，`lstat` 的这两种当作已删除，都不拒绝）；另见表下路径含换行的情形 | 列的过程中它被删掉或换成了别的，等改动停下后重试 |
  | 其余 errno 名、`"unknown"`、异常类名 | 如 `EIO`；认不出 git 的错误说明（见上）；`lstat` 抛出的异常没有 errno（取异常类名，如 `OSError`） | 检查这个路径后重试 |

  表里「什么时候出现」不含路径含换行的情形：git 按原样打印路径，`error` 可能取自路径本身的文字（换行前那一段恰以 `': ` 加已知原文结尾时，解析到那里为止，`file` 只是路径的开头一段），也可能按上面所说跨到之后一行、取自那一行；这时任何 errno 名都可能出现，与真实原因无关，补救未必对（如目录名含 `': No such file or directory` 加换行、目录没有权限时，`error` 为 `ENOENT`，补救说「被删掉或换成了别的」）。
- **安全打开**（R2-10、R2-12）：工作区里的每个模型文件都从 `realpath` 后的 worktree 根目录描述符出发，逐级 `openat(…, O_NOFOLLOW)` 打开（Python：`os.open(name, flags | os.O_NOFOLLOW, dir_fd=…)`），**任何一级**是符号链接都不跟随；打开后 `fstat` 必须是普通文件。读侧不满足 → 该文件记入解析失败（`error: "symlink"` 或 `"not-regular"`，FIFO、设备文件不会把读阻塞住）；写侧（写工具、`record_approval` 新建 `governance/` 下的记录文件）不满足 → `PATH_OUTSIDE_ROOT`。只检查最后一级不够：把 `models/<slug>` 目录换成指向外部的链接，`ls-files` 照样从 index 列出其中的路径，普通 `open()` 会顺着上级目录读写到工作区外（评审实测）。

### 3.4 并发

- 只读调用可并行，不加锁。读 Git 对象的调用（带 `ref`、`model_diff` 的 Git 引用模式）内容不可变，不受并发影响；读工作区的调用没有快照：`model_diff` 的 worktree 模式按 §5.8 第 4 步做前后核对；`model_check` 等诊断类读取不核对，读到保存中途的内容只会让这一次诊断不准，提交时的 gate 才是结论（G10）。
- 写调用（工作台进程、各代理进程是不同服务器进程，所以必须跨进程）：
  1. `flock` 锁**被写入的那个 worktree** 的 `$(git -C <worktree> rev-parse --git-dir)/aisep-write.lock`。`model_*` 写工具的目标就是 `repo`；`record_approval` 与 `view_set_layout` 的目标是 `branch` 检出所在的 worktree（§5.9 第 7 步、§5.20），**不是**调用方传的 `repo`。这样工作台对 worktree A 批准时，与 A 里代理的写入抢的是同一把锁。拿不到立即返回 `LOCKED`（可重试），不排队。不同 worktree 互不阻塞。进程死了锁自动释放。
  2. 写前哈希核对：读入时记下目标文件 sha256；rename 前再算一次，不等就 `CONFLICT`（可重试）。**这不是真正的比较并交换**（R2-3）：外部编辑器、普通 `git` 命令不遵守 `aisep-write.lock`，在"核对哈希"与 `rename` 之间写入的内容会被静默覆盖。这个窗口只有毫秒级，v1 接受，列为已知限制（§9 附录 C）；不采用原子交换（Linux `renameat2(RENAME_EXCHANGE)`、macOS `renamex_np(RENAME_SWAP)`）再核对换出旧文件的做法：平台相关，换回时还有同样的窗口。T13 加一例：在核对之后、rename 之前注入外部写入，断言结果如上所述（被覆盖），证明文档如实。
  3. 替换：写临时文件 → `fsync` → `rename`。多个文件先全部写成临时文件，再依次 rename；进程内中途失败用内存里的原字节恢复，恢复前先比对文件仍等于本次写入后的哈希，不等就跳过（保留现场），其余文件照常回滚完，最后报 `CONFLICT`，**不可重试**，`details.kept: true`，`details.keptFiles` 列出所有因此未回滚、停在半写入状态的文件，`details.file` 为其中第一个（PR #34；`aisep/writer.py` 回滚处）。
  4. **不是崩溃原子的**：进程在两次 rename 之间被杀（SIGKILL、宿主断开时杀子进程、断电），工作区会停在部分写入。服务器无状态，不做恢复日志（调用日志 §3.6 不用于恢复）；兜底是 pre-commit 的 gate（部分写入通常留下悬空引用，L1 报错）和 `git diff` 人工恢复。验收 T13 注入 SIGKILL 证明 gate 能拦住。
- 调用日志（§3.6）用仓库级锁 `<git-common-dir>/aisep/calls.lock`，与上面按 worktree 加的写锁分开：各 worktree 的服务器进程写同一个文件，拿锁后串行追加，阻塞等待而不报 `LOCKED`。
- `record_approval` 的提交另受 Git 自己的 `index.lock` 保护，拿不到报 `COMMIT_FAILED`；只在回滚完成、且输出含 `index.lock` 时可重试，回滚未完成（`orphanApproval`）不可重试（§7.2）。`git add --intent-to-add` 失败时记录若已被别的提交带走（taken），不报 `COMMIT_FAILED`，报 `CONFLICT`（`taken-by-other-commit`），不可重试。

### 3.5 无状态的落实

| 服务器进程里的东西 | 是不是"状态" |
|---|---|
| 每次调用重新解析文件或 Git 对象，构建 `Ctx` | 不是 |
| 快照临时目录 | 不是：调用结束即删 |
| 写锁文件 | 不是：只在一次写调用期间存在，在 `.git` 内，不进版本库 |
| 调用日志 `<git-common-dir>/aisep/calls.jsonl`（§3.6） | 是跨调用存在的本机文件，但不是模型或治理状态：在 `.git` 内，不进版本库，不参与任何判定；只有只读工具 `model_call_log`（§5.17）读它，读取时不保存任何游标（ADR-031） |
| 会话、游标、草稿、订阅、"进行中"标记 | **不存在** |

- v1 **不做跨调用缓存**。L0–L2 只要 0.07 秒（F1）；gate 要 5 秒（F2），关口页每次进入等一次，可接受。以后要加缓存，键只能是不可变的 Git 对象 ID，不改接口。
- 列表结果有硬上限，超了截断并返回 `truncated: true`：`model_query` 用 `limit`；`model_impact` 的 `items` 最多 500 条；`model_diff` 的 `items` 最多 2000 条（计数 `counts` 永远完整）。v1 不做续页，唯一例外是 `model_call_log`（§5.17，按 Albert 2026-11-27 第 14 条带无状态游标）。续页令牌可以把 commit 和偏移编码进去而保持无状态，等真有大仓库再加，不改现有字段。
- 输出体量参照 Claude Code 的阈值：结果文本超过 50,000 字符会被落盘，错误文本超过约 11,000 字符会被截成首尾各 5,000。`content` 摘要里的发现项行最多 200 行，其余只在 `structuredContent` 里。
- 可证伪断言：两次调用之间杀掉重启服务器，所有只读工具的结果**规范化后**相同（T4）：去掉 `summary.seconds` 等耗时字段；无序集合先排序；`model_query` 只在 SPARQL 带 `ORDER BY` 时承诺行序。

### 3.6 调用日志（ADR-031，A 层）

服务器对**被审计的调用**各追加一行 JSON 到本机文件，供事后排查诚实代理的误调用与被拒情况。它是 P1 的唯一例外（ADR-031），只是本机运维记录。

- **挂钩点**：`aisep/server.py` 的 `on_call_tool`。被审计的工具：五个 `model_*` 写工具、两个视图写工具 `model_add_view`、`model_update_view_members`（§5.18、§5.19）、`model_apply_action`（`dryRun` 也记）、`view_set_layout`（§5.20，`unchanged` 也记）、`governance_record_approval`。成功与被拒都记：参数校验（`INVALID_ARGUMENT`）、guard（`PRECONDITION_FAILED`）、删除两段式（`PLAN_REQUIRED`、`PLAN_STALE`）、`PATH_OUTSIDE_ROOT` 等，结果值即 §7.2 的错误码。调用名属于审计集合、但当前画像没有列出的（如 `agent` 画像调用 `governance_record_approval`），`on_call_tool` 仍以 JSON-RPC「Unknown tool」拒绝，日志结果记 `UNKNOWN_TOOL`：这是日志专用值，不是错误码，不进 §7.2。只读工具不记，既不在审计集合、也不在画像里的未知工具名也不记，所以 T4 照样成立。
- **位置**：`<git-common-dir>/aisep/calls.jsonl`，按 §3.3 所述只由启动参数决定（第一个 `--allow-root` 所在仓库 → `--repo` → 都没有则不写、启动时与每次被审计调用时在 stderr 警告）；不用 cwd 兜底。不进工作区、不进模型图（`model_query` 查不到）、不推远端，不做轮转。
- **并发**：追加前拿仓库级 `flock`（`<git-common-dir>/aisep/calls.lock`），再用 `O_APPEND` 一次写入一整行。
- **字段**：每行 `{"v": 1, "measured": {…}, "declared": {…}}`。行格式是对外契约（`model_call_log` 原样返回日志行）：改格式就升 `v`，读工具同时认新旧版本。
  - `measured`（服务端测得或收到）：
    - `time`（UTC，RFC 3339，毫秒，带 `Z`）、`durationMs`、`server`（`pid`、`profile`、`transport`、`allowRoots`、`repo`，即启动参数）、`tool`、`outcome`（`ok`、§7.2 的错误码或 `UNKNOWN_TOOL`）。
    - `request`：服务端**收到**的结构性参数（Albert 2026-11-27 第 14 条：结构性参数放这里，不算调用方声明）。`argsSha256`（参数按键排序的紧凑 UTF-8 JSON 的 sha256，`sha256:` 前缀）；`model`（参数 `model`：slug 或 IRI，没有为 `null`）；`iris`（参数 `iri`、`source`、`target`、`approvedBy`、`view` 的值与数组参数 `approves`、`members`、`add`、`remove` 的各项，`model_apply_action` 再加动作 `iriParams` 列出的参数值，`model_update_view_members` 再加级联摘掉的关系成员（`cascaded`），新增元素、关系、视图成功时再加生成的 IRI；数组参数从入参直接收，所以在参数校验阶段就被拒的调用也记得到视图与成员 IRI；**只记前 50 项**，另有 `irisCount`（总项数）与 `irisSha256`（整个列表按键排序的紧凑 UTF-8 JSON 的 sha256，同 `argsSha256` 的算法），所以 `approves` 等列表再长，一行的长度也有上限）；`actionId`、`actionVersion`、`definitionDigest`（该动作的 `owl:versionInfo` 与单个动作的 `definitionDigest`，§5.13；找到定义后才有，不记整份 `catalog.ttl` 的哈希）；`dryRun`、`planDigestGiven`（只记有没有带 `planDigest`）——工具没有这个参数时为 `null`；`repoArg`（调用方传的 `repo`，供排查 `PATH_OUTSIDE_ROOT`）。这些都是调用方给的值，被拒的调用也照记，所以**只有通过形状校验且不超长的才记原值**，否则只记 `{"sha256": "sha256:<该字符串 UTF-8 的哈希>"}`（拍板第 14 条「只返回哈希与标识符」）：IRI（含 `iris` 每一项、`model` 的 IRI 形式）须是不含空白的 ASCII IRI 或 CURIE（`scheme:` 开头），不超过 512 字符；`model` 的 slug 形式按模型 slug 规则；`actionId` 按动作 id 规则（`[a-z][a-z0-9-]{0,63}`）；`repoArg` 须是只含 `A–Z a–z 0–9 . _ ~ @ + / -` 的绝对路径，不超过 1024 字符。值不是字符串时记 `null`。各字符串在算哈希前按 UTF-8 编码，孤立代理项按 `surrogatepass` 原样编码（`argsSha256`、`irisSha256` 与 `{"sha256": …}` 同一口径）。`slug` 参数不记。标签、定义、gherkin 这类正文一律不记。**注意**：`model_add_element` 不给 `slug` 时，服务端用 `altLabel` 的 camelCase 生成 IRI（§5.2），这个 IRI 通过 IRI 校验、会作为生成的 IRI 原样进 `iris`，于是英文名的字母数字部分会以 camelCase 形式出现在日志里；不希望如此时显式给 `slug`。结果为 `UNKNOWN_TOOL` 的行不解读参数：只有 `argsSha256`，其余为 `null`（含 `irisCount`、`irisSha256`），`iris` 为 `[]`。
    - `outcome` 只记错误码，不记错误的 `message`、`details`、`hint`（拒绝原因写在 `details` 里，可能带调用方原值）。
    - `target`：目标工作区 `{worktree, branch, head}`，还没定位到工作区就被拒时为 `null`。`worktree` 按 `repoArg` 的规则校验，不合规只记 `{"sha256": …}`。
    - `files`：每个被写文件 `{path, before, after}`（相对工作区的路径，改前、改后的 `sha256:` 哈希；新建文件的 `before` 为 `null`，`view_set_layout` 删掉文件时 `after` 为 `null`）。`path` 可能来自调用方的 `file` 参数，所以按 `repoArg` 的字符规则校验（相对路径，只含 `A–Z a–z 0–9 . _ ~ @ + / -`，不超过 1024 字符），不合规（如中文文件名）只记 `{"sha256": …}`。**统一口径**：列出本次调用写下、调用结束时仍留在磁盘上的文件，`after` 一律是本次写下的内容的哈希（不是调用结束时的现状）。成功时是全部写入；回滚时，已恢复或删掉（或已被别人删掉）的不列，因别人改过而保留在磁盘上的照列——写工具是 `details.keptFiles` 里的文件，`governance_record_approval` 是 `details.fileKept` 的记录文件，或被别的提交带走的记录文件。没写文件时为空。
    - `approval`：`{commit, activity}`，只出现在成功的 `governance_record_approval` 行里，只用来关联。
  - `declared`（调用方声明）：`clientInfo`（stdio 取 `initialize` 的；HTTP 取每次请求 `params._meta` 的，§3.2），只保留字符串字段 `name`、`version`、`title`，各截到 128 字符，其余字段与非字符串值丢弃；`governance_record_approval` 行另有 `activity`（`{agent, sessionRef}`；`UNKNOWN_TOOL` 行不记）。`activity` 是调用方给的值，被拒的调用也照记，所以与 `request` 同样**只有通过形状校验的才记原值**，否则只记 `{"sha256": …}`：`agent` 按上面的 IRI 规则（不超过 512 字符），`sessionRef` 按 `governance_record_approval` 自己的规则（可见 ASCII 字符，不含空白，1–200 字符）；值不是字符串时记 `null`。声明字段只用来关联，任何判定都不能用；`declared` 组的字段不出现在 `measured` 下。
- **读取**：`workbench` 画像经只读工具 `model_call_log` 读（§5.17）；`agent` 画像不列出它。
- **失败策略**：fail-open。日志写不进去（目录只读、磁盘满等）时工具结果逐字节不变，只在 stderr 警告。
- **威胁模型**：只保证服务进程按仓库里经过评审的代码诚实运行时，它经手的每次被审计调用都留一行。**不防代理篡改**：同一 macOS 用户下的代理能改服务端代码、换解释器、直接删改日志或绕过 MCP 改文件；不做哈希链（没有外部锚点挡不住重算）。日志不证明调用方身份，不代替 AgentActivity、`AISEP-Session` trailer 或批准记录。服务端写完文件、还没写日志时进程崩溃，这一行会丢。`argsSha256`、`irisSha256` 与 `{"sha256": …}` **不加盐，不是保密手段**：它们只让行里不出现原文，能读日志的人对候选值（短标签、常见文件名、猜得到的 IRI）逐个算哈希就能确认原值。通过形状校验原样记下的 IRI 可以含百分号编码（`%E4%B8%AD` 等），解码后可还原中文等内容，所以「只记标识符」不等于「不含可读内容」；不希望进日志的内容不要放进 IRI。防篡改的 B 层及其触发条件见 ADR-031 决策第 7 款。

---

## 4. 工具总表

**命名**：线上名一律小写加下划线（`model_diff`）。Anthropic API 的工具名不允许点号；MCP 规范虽允许点号，已有客户端会过滤带点的名字（三份草案各自查证，出处见附录 B）。规范 §8.3 的点号名保留为逻辑名，一一对应（§9 改文）。

**annotations**：除 `governance_record_approval`、`view_set_layout` 外 `openWorldHint: false`（只操作本地仓库；`model_query` 拒绝 `SERVICE`，见 F6）。这两个为 `true`：它们提交，会跑仓库里任意的 pre-commit 钩子，钩子可能访问外部。annotations 只是提示，不代替服务端校验。

| 工具（线上名） | §8.3 逻辑名 | readOnly | destructive | idempotent | 原型 CLI | 实现 |
|---|---|---|---|---|---|---|
| `model_query` | `model.query` | true | — | true | `query` | 复用；补结构化输出、限行、超时、拒绝 `SERVICE` |
| `model_check` | `model.check` | true | — | true | `check` | 复用 |
| `model_validate` | `model.validate` | true | — | true | `validate` | 复用 |
| `model_findings` | `model.findings` | true | — | true | `findings` | 复用；新增 `openViolations`（当前 L0–L2 全部违规，§5.4） |
| `model_gate` | `model.gate`（**新增**） | true | — | true | `gate` | 复用 |
| `model_impact` | `model.impact` | true | — | true | `impact` | 复用；路径结构化；未知元素报错（有意变更） |
| `model_diff` | `model.diff` | true | — | true（Git 引用模式结果只随 commit 变；worktree 模式结果随工作区内容变，但调用本身不改任何东西） | 无 | **新实现**；`head` 可为 Git 引用或 `{worktree: <分支名>}`（§5.8） |
| `model_branches` | 无（规范外，工作台专用） | true | — | true（结果只随引用变；调用本身不改任何东西，不 fetch） | 无 | **新实现**：列本地分支及其 Git 事实，供工作台进关口页（§5.11） |
| `model_add_element` | `model.add_element` | false | false | true（同参数重放 = 无变化） | 无 | **新实现**（校验复用 `check`） |
| `model_add_relationship` | `model.add_relationship` | false | false | true（同类型同端点 = 返回已有） | 无 | **新实现**（校验复用 `check`） |
| `model_remove` | `model.remove` | false | **true** | true（带 `planDigest` 重放、目标已不在 → 成功，`changed:false, alreadyAbsent:true`，同 add 的 `changed:false`） | 无（§8.2 未原型化） | **新实现** |
| `model_set_labels` | `model.set_labels`（**新增**） | false | **true**（覆盖原值，不是追加；原值留在 Git 历史里） | true（同参数重放 = 无变化） | 无 | **新实现**（校验复用 `check`） |
| `model_set_attributes` | `model.set_attributes`（**新增**） | false | **true**（按谓词整体替换原值；原值留在 Git 历史里） | true（同参数重放 = 无变化） | 无 | **新实现**（校验复用 `check`，§5.12） |
| `model_list_actions` | `model.list_actions`（**新增**） | true | — | true | 无 | **新实现**：列动作目录（§5.13） |
| `model_apply_action` | `model.apply_action`（**新增**） | false | **true**（目录里有含删除步骤的动作；按目录内容逐个变就会让 `tools/list` 随数据变，所以固定按最坏情形标） | true（各步互不覆盖的动作同参数重放 = 无变化，边界见 §5.14） | 无 | **新实现**：把现有写工具的计划函数按目录组合，交给一次 §5.1 写入（§5.14） |
| `model_list_views` | 无（规范外） | true | — | true | `diagram`（选视图部分） | **新实现**：列声明视图与可出图的投影（ArchiMate、C4、BPMN、UML、DDD），每项带出图参数（§5.15） |
| `model_render_view` | 无（规范外） | true | — | true（同一模型字节相同） | `diagram` | 复用 `aisep/diagram.py`、`diagram_c4.py`、`diagram_uml.py`、`diagram_ddd.py` 出 SVG，`diagram_bpmn.py` 出 BPMN 2.0 XML（§5.16） |
| `model_call_log` | 无（规范外，ADR-031） | true | — | true（结果随日志文件增长而变；调用本身不改任何东西，也不记日志） | 无 | **新实现**：分页读调用日志（§5.17） |
| `model_add_view` | 无（规范外，ADR-032 P2） | false | false | **false**（重放得 `IRI_EXISTS`，不是同一结果） | 无 | **新实现**：新建声明视图（§5.18） |
| `model_update_view_members` | 无（规范外，ADR-032 P2） | false | **true**（会删 `arch:inView` 三元组） | true（集合语义，同参数重放 = 无变化） | 无 | **新实现**：增删视图成员（§5.19） |
| `view_set_layout` | 无（规范外，ADR-032 P3） | false | **true**（`layout: null` 删文件） | true（重放不再产生效果：旧 `ifMatch` 得 `CONFLICT`，新 `ifMatch` 得 `unchanged`） | 无 | **新实现**：提交一张声明视图的布局文件（§5.20） |
| `governance_record_approval` | `governance.record_approval` | false | false | true（完全重复的请求不写；去重键含调用方给的 `headCommit`，重放稳定） | 无 | **新实现**（gate 复用） |

**画像**：启动参数 `--profile agent|workbench|all`，决定 `tools/list` 列出哪些工具。按进程定，不按连接变（满足 2026-07-28"`tools/list` 不得随连接变化"）。

| 画像 | 列出 |
|---|---|
| `agent` | 除 `governance_record_approval`、`model_branches`、`model_call_log` 外全部 |
| `workbench` | `model_query`、`model_findings`、`model_gate`、`model_impact`、`model_diff`、`model_branches`、`model_call_log`、`governance_record_approval`、`model_list_views`、`model_render_view`、`model_list_actions`（只读；不列 `model_apply_action`，Albert 2026-11-27 定）、`view_set_layout`（ADR-032 第 1 款） |
| `all` | 全部（测试用） |

画像**不是安全边界**：代理可以直接手写 Turtle 伪造批准记录，形状合法的伪造机械上没有人拦，批准是否出自批准人本人靠流程约定（`AGENTS.md`「分支与合并」：AI 不得以 Albert 的名义新增批准记录）与事后提醒（#218）。画像只防"顺手调用"。

**原 §8.3 之外加的工具**，按规范 §8.3 现状分两组（表中「**新增**」与「规范外」同此口径）：

- **规范内新增**（本设计加入，规范 §8.3 已列）：
  - `model_gate`：G10 规定提交和 CI 只认 gate，关口页和代理提交前自检都要这个结论；原 §8.3 漏列了它。
  - `model_set_labels`：规范 §3 规定"改名只改标签"，原 §8.3 没有对应的写工具；用户在另一会话拍板加入（2026-11-20，合并时并入，§5.10）。
  - `model_set_attributes`：补上非标签属性的修改入口（Albert 2026-11-25 放行阶段 A 时随之加入，§5.12）。
  - `model_list_actions`、`model_apply_action`：动作目录的两个固定入口，把几次写工具调用合成一次写入（ADR-026，§5.13、§5.14）。
- **规范外**（规范 §8.3 没有）：
  - `model_branches`：只读，工作台专用，列本地分支供进关口页（§5.11）。
  - `model_list_views`、`model_render_view`：工作台「能看视图」的第一阶段（2026-11-27），只读（§5.15、§5.16）。
  - `model_add_view`、`model_update_view_members`：ADR-032 P2 的视图语义写，只进 `agent` 画像；新建视图要铸 `{model}view-{slug}` 并写进 `models/<slug>/views/`，现有写工具的 `slug` 与落点都不允许，且视图要按 ADR-032 第 4 款做写入拒绝，所以单立两个工具（§5.18、§5.19）；改视点仍用 `model_set_attributes`，删视图仍用 `model_remove`。
  - `view_set_layout`：ADR-032 P3，保存视图布局，不进语义模型（§5.20）。
  - `model_call_log`：只读，给工作台读服务端调用日志（ADR-031，Albert 2026-11-27 拍板第 14 条，§3.6、§5.17）。

其他辅助工具（列元素、查词汇）一期不加，见 D4。

---

## 5. 工具详述

### 5.0 公共约定

**公共输入**

| 字段 | 类型 | 说明 |
|---|---|---|
| `repo` | string，绝对路径 | 可省，见 §3.3 |
| `ref` | string | 只读工具可选（`model_diff` 用 `head`/`base`）；写工具**不接受** |
| `mainRef` | string | 只有 `model_diff` 和 `record_approval` 用 |

**IRI 输入**：接受完整 IRI，也接受原型 `short()` 打印的 `slug:local`（如 `procurement:quotation`），展开规则同原型 `expand()`。展开结果必须是合法 IRI（含空格、`<>{}` 等字符的不算），否则 `INVALID_ARGUMENT`；IRI 先校验再用，不拼进 SPARQL 文本。**输出**一律完整 IRI。

**模型名 `model`**（写工具、四个只读工具、`governance_record_approval` 共用一个口径）：裸 slug（`^[A-Za-z0-9][A-Za-z0-9_-]*$`）或完整模型 IRI（末尾 `/` 可有可无；在该模型的根下，根按所读内容的 `models/roots.json`，元模型规范 §3、ADR-036）。其他形状（`procurement/`、`./procurement`、`../x`、`…/procurement/../x/`）→ `INVALID_ARGUMENT`，`details.rejectedFields` 含 `model`，不可重试；形状合法但没有 `models/<slug>/`（含大小写不符）→ `MODEL_NOT_FOUND`。

**公共输出**（`structuredContent`；每个工具声明 `outputSchema`）

```jsonc
{
  "source": { "repo": "/abs/path", "ref": "main" | null, "commit": "40hex" | null },
  "findings": [ /* §7.3 Finding */ ],
  // …各工具自己的字段
}
```

**`outputSchema` 是成功与错误两种形状的联合**：`oneOf: [<成功形状>, {type: object, required: ["error"], properties: {error: <ErrorEnvelope>}}]`。规范要求有 `outputSchema` 时 `structuredContent` 必须符合它；TS SDK v1 客户端在 `isError: true` 时照样校验，不符会抛 `InvalidParams`，§7.1 的 `code`、`hint` 就丢了。验收 T34 用 TS SDK 的 `Client.callTool` 对每个错误码各验一例。

`content[0].text` 放同一结果的简短中文摘要，加原型 CLI 格式的发现项行（代理直接读得懂）。文本内容里的控制字符与行分隔符按 `\n`、`\uXXXX` 转义（模型文本不能在摘要里伪造独立的一行），`structuredContent` 保持原文。**有意偏离**规范的 SHOULD（"同时把 structuredContent 序列化成 JSON 放进 TextContent"）：代理读摘要比读 JSON 省 token，客户端都能读 `structuredContent`。体量上限见 §3.5。

### 5.1 写入流程（七个 `model_*` 写工具共用：五个通用写工具与两个视图写工具）

1. 定位 `repo`；不是 worktree（裸仓库）→ `NOT_A_WORKTREE`。加锁（拿不到 → `LOCKED`）。
2. 按 §3.3 的统一文件集合和安全打开读当前工作区内容，记下每个文件的 sha256。某个文件列出之后、打开之前消失（被删除或改名）→ `CONFLICT`（可重试，`details.file`）；已列出的文件读不了（如该文件或路径上某级目录没有读权限）→ `PARSE_FAILED`（`details.file`、`details.error`），与非普通文件同口径。两种都不写。文件集合本身列不全（目录权限不全：路径上某级目录没有搜索（x）权限，其下文件判断不了在不在；目录有搜索权限、没有读权限，git 列不出其下未跟踪的新文件；或 git 读不了忽略规则文件等，见 §3.3）时走不到这一步：按 §3.3 整次 `PARSE_FAILED`（`details: {file, reason: "unlistable", error, source}`），`dryRun` 与正式写都一样，不写。
3. **基线**：在当前文件上跑 L0–L2，得到问题集合 B。L0 不过 → `PARSE_FAILED`（文件已坏，先修）。
4. 在内存里生成新文本，跑 L0–L2，得到集合 C。
5. **判定**：`C \ B` 里有 Violation → 拒绝，`WRITE_REJECTED`，附新增的违规，**磁盘一个字节不改**。比较按**问题实例**，身份键 = `(severity, layer, rule, focus, message)`，且按多重集计数（同一键在 C 里比 B 多出的次数算新增）。**不能**用展示去重键 `(severity, layer, message)`：基线里对象 A 已有一条通用措辞的错误，这次写入让对象 B 出现同样文字的错误，展示键会把它当旧问题放过。`file` 字段不进键；但原型有几条 L1 消息正文带文件路径（`aisep.py` 第 523、586、632 行的 `rel(f)`），这些规则在文件改名后会被视为新违规，方向偏保守，接受（写工具不搬文件，影响很小）（R2-20）。**实例键要求 `focus` 非空**（R2-6）：`focus` 为 null 时，"一次写入消除对象 A 的旧违规、同时给对象 B 引入同文案的新违规"会让多重集计数不变，新违规被当成旧的放过。所以写工具上线前，原型里所有 L0–L2 Violation 调用点都必须经 `Ctx.add` 给出 `focus`（T7 普查断言）；在此之前，`focus` 为 null 的 Violation 键里补上 `file`。基线已有的违规不阻塞（否则一个历史违规就让所有写入卡死），在结果的 `preexistingViolations` 里报数量。
   **标记 `preexisting`**（Q6 条件二）：不论接受还是拒绝，结果里候选图 C 的每条发现项都带 `preexisting`（§7.3）：按同一实例键的多重集，B 里已有的那几次计为 `true`，多出的计为 `false`。接受时 `findings` 里的 Violation 必然全是 `true`；拒绝时 `details.findings` 列出 C 的全部 Violation，`preexisting:false` 的就是本次新增、导致拒绝的那些，`true` 的是遗留违规，代理能一眼分清"我造成的"和"本来就有的"。遗留违规的完整清单另由 `model_findings` 的 `openViolations` 给出（§5.4），工作台"架构全景"显示计数徽标。
   **遗留违规从哪来**：pre-commit 的 gate 遇任何违规（不分新旧）都拦提交，所以正常流程下主分支和已提交内容里没有违规；已提交内容里的遗留违规只在两种情形出现：有人 `git commit --no-verify` 绕过钩子，或规则升级（新版本模块让原来合法的内容变成违规）。另外，写工具的基线读的是工作区，同一工作区里人或代理直接编辑 Turtle 造成、尚未提交的违规也会算进 B、标 `preexisting:true`；它们到提交时照样被 gate 拦下。写前只拒新增违规，是为了这两种情形下写工具不被一条无关的旧违规卡死，不是放宽提交门槛。
   **视图成员级判定**（ADR-032 第 4 款，P2）：计划带视图检查（两个视图写工具；`model_set_attributes` 改视图的视点；动作里这些步骤的并集）时，L0–L2 判定通过后、仍持锁时，对每张视图在 B 与 C 上分别算成员级问题（规则 `view-member-model`、`view-member-notation`、`view-relationship-endpoint`，§5.19），按实例键的多重集比较：C 比 B 多出的 → `WRITE_REJECTED`，`details.viewProblems` 列出；两边都有的在结果的 `preexistingViewProblems` 里报出，不阻塞（与上面「基线已有违规不阻塞」同口径）。视图级条件（`arch:inModel` 恰好一个、视点恰好一个且可写）不在这里比较，每次调用都硬判。这一判定只在写入路径上跑，不进 L0–L4，`gate` 不变。
6. **图等价断言（写盘前）**：在内存里解析候选文本，得到的图必须等于"旧图 − 计划删除的三元组 + 计划新增的三元组"。不等 → `EDIT_UNSAFE`，不写（例如作者把两个主语写在一个块里）。磁盘上只会出现通过断言的内容。
   **治理记录类型检查**（#167）：断言之后、第 5 步判定之前，计划的增删碰到批准记录、AI 活动、AI 代理（`aisep:ApprovalRecord`、`aisep:AgentActivity`、`aisep:AIAgent` 及子类，且带 `arch:inModel`）的实例，或使这类实例有增减 → `PROTECTED_RESOURCE`。`details`：`reason: "governance-type"`、`iri`、`types`（该实例所属的受保护类）、`iris`（全部命中的）。工作区里已有这类实例且写成匿名空白节点（`[]`；写 `_:b` 的标识固定，不在此列）时，它的标识每次解析都不同、写入前后无法比对，`model_*` 写工具与动作凡要改文件的都被拒绝；空白节点在 `iri`、`iris` 里按「文件: blank node [ 三元组 ]」的稳定文本给出，不给随机标识（内容完全相同的在 `iris` 里合成一条），另有 `details.blankNodes: [{ file, node, types }]` 每个节点一条（`node` 为同一文本）。出路：改成命名 IRI 或删掉那段手写内容（批准记录只能由批准流程产生）。
7. `dryRun: true` 到此返回，不写。
8. 落盘（§3.4 的比较并交换 + 替换）。
9. **不 `git add`、不提交**（§8.3 改文；Q6=A 已拍板，第①项）。结果列出改动的文件和前后 sha256，由代理随代码一起提交，pre-commit 的 gate 把关。提交前这些改动对工作台也看得见：`model_diff` 的 worktree 模式直接比较工作区（§5.8，Q6 条件一）。
10. 解锁。

**为什么写前不跑 L3**：L3 要 5 秒（F2），§8.3 写的就是 L1/L2；L3 由 pre-commit 的 gate 负责。

**文本怎么改（新实现）**：按主语块做文本编辑，**不整文件重新序列化**（例子文件注释很多，重序列化会冲掉注释、放大 diff 噪声）。
- 新增：在目标文件末尾追加一个主语块，格式同 `models/procurement`（`:slug a T ;` 换行缩进 4 格）。前缀用文件里已有的；缺的插到最后一条 `@prefix` 之后。
- 删除、摘除：一个小型 Turtle 词法器（识别字符串、IRI、注释，按顶层 `.` 切主语块）定位受影响的块，只重写这些块；其他块逐字节保留。
- 目标文件不存在时新建，写标准前缀头。

**写到哪个文件**（可选参数 `file` 覆盖，必须是 `models/<slug>/` 下的 `.ttl`）：

| 写什么 | 缺省文件 |
|---|---|
| 元素 | 按**声明该类型的模块目录**（不是按命名空间，F15）：`am4`→`am4.ttl`，`bpmn`→`bpmn.ttl`，`uml`→`uml.ttl`，`ddd`→`ddd.ttl`，`ext-code`→`code.ttl`，`ext-verification`→`verification.ttl`，其余（`ext-governance`、`aisep-core`、上游 core 的类，如 `arch:Stakeholder`）→`governance.ttl`；模型内的特化类跟随父类 |
| 关系 | 两端在同一文件 → 该文件；否则写**不在 `am4.ttl` 的那一端**所在的文件；两端都不在 `am4.ttl` → 源端所在文件 |
| 批准记录、AI 活动 | 每条记录新建一个文件 `models/<slug>/governance/<记录本地名>.ttl`，同次新建的活动写在同一文件（§5.9 第 5 步，U2）；已有 `governance.ttl` 里的记录不搬迁 |
| 视图与新增成员 | `models/<slug>/views/<视图 slug>.ttl`（§5.18；新增成员追加到视图 `rdf:type` 所在的文件，它须在 `models/<slug>/views/` 下，§5.19）；成员移除在 `arch:inView` 三元组实际所在的文件里摘。`views/` 是写工具唯一能新建的子目录，只由 `model_add_view` 新建这一层；通用写工具的 `file` 仍只收 `models/<slug>/<名>.ttl` |

- **"声明该类型的模块"怎么判定**：Language 类按命名空间即可（原型 `owner` 第 189–196 行、`Ctx.module_of` 第 266–272 行）。`aisep#` 由 aisep-core 声明 `ownsNamespace`，却被 `ext-code`、`ext-verification`、`ext-governance` 共用（F15），`owner()` 会把这些类都归到 aisep-core；所以对 `aisep#` 的类，按"哪个模块的 `aisep:loads` 文件里声明了这个类"判定（原型按文件分图载入本体，第 220–221 行，图名即文件）。原型没有现成函数，要新写一个小函数。
- **关系规则的核对**（合并时用 `models/procurement/` 的 27 个关系逐一核对，全部符合）：`rel-quoteApproval-realizes-procurementSubdomain`、`rel-procurementSystem-composedOf-quotationBC` 在 `ddd.ttl`，`rel-reqTwoLevelApproval-aggregates-acOver100kSecondLevel` 在 `verification.ttl`，refines 在 `uml.ttl`/`bpmn.ttl`，Implementation 在 `code.ttl`。本稿原写"源端元素所在的文件"，对上面前 3 条不符（源端在 `am4.ttl`），改用另一会话草案的规则。
- 新建模型目录（`arch:Model` 本身）不在 §8.3 范围内，v1 手工建；目标模型目录不存在 → `MODEL_NOT_FOUND`。

### 5.2 `model_add_element`

**输入**

| 字段 | 必填 | 说明 |
|---|---|---|
| `model` | ✔ | 模型 IRI 或 slug（`procurement`），口径见 §5.0 |
| `type` | ✔ | 类 IRI 或前缀名；必须是已加载模块的具体类，或模型里的单父类特化（R1、G6）。视图类（`arch:View` 的子类：`arch:Diagram`、`arch:Catalog`、`arch:Matrix`）→ `INVALID_ARGUMENT`（`rejectedFields: ["type"]`，`hint` 指向 `model_add_view`；动作的 `BasicAddElement` 同样拦住，拍板第 32 条 Q2）。批准记录、AI 活动（`aisep:ApprovalRecord`、`aisep:AgentActivity` 及其子类）→ `PROTECTED_RESOURCE`；动作定义 `aisep:ActionType` 只在工具区的 `modules/ext-actions/catalog.ttl` 里（ADR-026 补记 2026-11-27），不在写工具只读领域区的类表里，→ `UNKNOWN_TYPE`（ADR-030） |
| `prefLabel` | ✔ | 写成 `skos:prefLabel "…"@zh`。prefLabel/altLabel 不含控制字符、换行与 U+2028/2029，≤200 字符；definition 只允许 `\n`（`\r\n`、`\t` 都拒绝），≤4000 字符；违反 → `INVALID_ARGUMENT` |
| `altLabel` | — | 写成 `skos:altLabel "…"@en` |
| `slug` | 条件 | `^[A-Za-z][A-Za-z0-9]*$`（允许大写开头，例子里已有 UML 类 `QuotationEntity`）。不给时由 `altLabel` 转 camelCase；两者都没有 → `INVALID_ARGUMENT`（不自动拼音） |
| `definition` | — | `skos:definition "…"@zh` |
| `attributes` | — | `[{predicate, value: {iri} \| {value, datatype?, lang?}}]`，用于 `aisep:priority`、`aisep:path` 这类属性。合法与否由候选图上的 L1 闭世界规则（G7）判定，不另写白名单。不能含 `rdf:type`（类型只由 `type` 给出）、`arch:inModel`（所属模型由 `model` 给出）、`arch:source`、`arch:target`（关系端点只由 `model_add_relationship` 写入）、`arch:inView`（视图成员关系归视图，用 `model_update_view_members`，§5.19），违反 → `INVALID_ARGUMENT`，不留给 L1 兜底；`arch:viewConformsToViewpoint` 也拒绝（`INVALID_ARGUMENT`，`rejectedFields: ["attributes"]`）：本工具不建视图，主语一定不是视图，与 §5.12 对非视图主语的拒绝同口径；与 §5.12 的不接受谓词同口径、给同一条拒绝理由（服务器里只有一份清单），只有标签三谓词例外：写 skos:prefLabel / altLabel / definition 时受同样的标签约束；不合法的 IRI、语言标签或值 → `INVALID_ARGUMENT`。值的形状另有五条，违反也是 `INVALID_ARGUMENT`：字面量不含 C0/C1 控制字符（制表、换行、回车除外）与 U+2028/2029；`lang` 与 `datatype` 不能同时给；`lang` 不能为空（给了 `lang` 键就不能是空串或 null）；`datatype` 不能为空（给了 `datatype` 键就不能是空串或 null，不会退成普通字面量）；`predicate`、`iri`、`datatype` 不能用 `_:` 开头的空白节点名（否则会被展开成 IRI） |
| `file`、`dryRun` | — | §5.1 |

**IRI**：`{model}{slug}`。
- 已存在且三元组完全相同 → 成功，`changed: false`（幂等，代理超时重试安全）。
- 已存在但内容不同 → `IRI_EXISTS`，`details.existing` 给出现有类型和名称。元素的 slug 就是它的身份，**不自动加 `-2`**。

**输出**：`{ iri, file, changed, turtle, filesChanged: [{path, sha256Before, sha256After}], findings, preexistingViolations }`。`turtle` 是实际写入的片段，代理不用再读文件。`findings` 里每条带 `preexisting`（§5.1 第 5 步）。

**错误**：`MODEL_NOT_FOUND`、`UNKNOWN_TYPE`（`details.candidates` 给名字相近的最多 5 个类）、`ABSTRACT_TYPE`、`INVALID_ARGUMENT`、`IRI_EXISTS`、`WRITE_REJECTED`、`PARSE_FAILED`、`EDIT_UNSAFE`、`LOCKED`、`CONFLICT`。

**校验层**：候选图 L0–L2。

### 5.3 `model_add_relationship`

**输入**：`model?`（缺省取源端元素的模型）、`type`（限定关系类；为批准记录、AI 活动时 `PROTECTED_RESOURCE`；`aisep:ActionType` 不在领域区类表里，`UNKNOWN_TYPE`（ADR-030））、`source`、`target`、`file?`、`dryRun?`。

**IRI（§3）**：`{model}rel-{源slug}-{直连谓词本地名}-{目标slug}`。
- 直连谓词取该类最近的 `arch:unqualifiedForm`（同原型 `Ctx.nearest`）。
- 类没有声明直连形式：取类本地名，首字母小写（§3 补一句，§9；Q6=A 已拍板，第⑥项）。
- 重名加 `-2`、`-3`。真实撞名例子：F12。
- 存量 IRI 不改（F11），规则只约束新生成的 IRI。

**幂等**：已有**同类型、同端点**的关系 → 成功，`changed: false`，返回已有 IRI，不生成 `-2`。`-2` 只在不同关系类撞同一个本地名时出现（F12）。

**写前检查**：
- 端点不存在 → `ELEMENT_NOT_FOUND`（这一项在候选图之前直接查）。
- 记法混用（§7.3）、refines 层级（§7.2）、am4 矩阵（L2）：**由候选图上的 L1/L2 判定，不另写一套规则**（避免两套判定标准，G1 的教训）。违反 → `WRITE_REJECTED`，附原型原文（原文本身带修法，例如"改用 refines"）。
- 派生捷径只是 Warning：照写，放在 `findings` 里。
- 只写限定关系资源，绝不写直连三元组（§8.1）。

**输出**：同 `model_add_element`。

### 5.4 `model_check` / `model_validate` / `model_findings` / `model_gate`

| 工具 | 层 | 原型 | 耗时（采购例子） |
|---|---|---|---|
| `model_check` | L0–L2 | `cmd_check` | 0.07 秒 |
| `model_validate` | L0 + L3 | `cmd_validate` | ≈5 秒 |
| `model_findings` | L4（永不判 FAIL） | `cmd_findings` | <1 秒 |
| `model_gate` | L0–L4 在**同一次构建**上原子执行 | `cmd_gate` | 5.0 秒 |

- **输入**：公共字段 + `model?`（只看一个模型，缺省全部）。
- **输出**：

```jsonc
{ "result": "PASS" | "FAIL",            // 只有 model_gate 有
  "partial": true,                       // check/validate/findings 固定为 true：不是门禁结论（G10）
  "summary": { "violations": 0, "warnings": 1, "infos": 0,
               "violationsByLayer": { "L0":0, "build":0, "L1":0, "L2":0, "L3":0, "L4":0 }, "seconds": 5.0 },
  "findings": [ ... ], "source": { ... } }
```

- gate FAIL **不是工具错误**（`isError: false`），是正常结果。
- aisep-core 的 SHACL-SPARQL 约束（L1 与批准核对用，取自被检查内容自己的 `modules/`）在 §5.6 的同一种无网络子进程里执行（issue #66）：约束尝试建立网络连接 → `QUERY_NOT_READONLY`，无网络子进程建立不了 → `INTERNAL`。两者都是工具错误，gate 不会给出 PASS。
- `modules/` 下被读到的 `.ttl` 不能解析（模块清单 `aisep:loads` 的文件、`aisep:toolingLoads` 的工具区文件（ADR-030），或 L3 才读的形状文件）→ `PARSE_FAILED`，`details.file` 是该文件的仓库相对路径。清单列的文件不存在（manifest references missing file）、`aisep:toolingLoads` 列了本模块目录之外的文件（解析符号链接后判断，ADR-030）也报 `PARSE_FAILED`，`details.file` 同样是该文件的仓库相对路径。这是工具错误，不给部分结果；模型文件的解析失败仍是 L0 发现项。只有用到该文件的工具才报：形状文件坏了，`model_check`（L0–L2）照常返回，`model_validate`、`model_gate` 报错。
- 带 `ref` 时提交里有只差大小写或 Unicode 规范化（或完全同名）的路径，或路径含运行时 Unicode 数据未分配的字符，或有 §3.3 所列的畸形树（§3.3）→ `PARSE_FAILED`（`details.reason` 分别是 `"path-collision"`、`"path-unassigned-code-point"`、`"malformed-tree"`），四个工具都拒绝，是工具错误。
- 不带 `ref` 时工作区文件集合列不全（§3.3）→ `PARSE_FAILED`（`details.reason: "unlistable"`）。这是工具错误，不是 L0 发现项，四个工具都拒绝；`.ttl` 集合完整、只有视图布局文件判断不了在不在时，只有 `model_gate`（读布局文件）拒绝。
- 判定逻辑就是原型的那几个函数，只把 `report()` 改成返回数据。

**`model_findings` 的 `openViolations`**（Q6 条件二：写前只拒新增违规留下的遗留违规要查得到）

```jsonc
{ "partial": true,
  "summary": { … },                 // 仍只统计 L4，与原型 findings 一致
  "findings": [ /* L4 发现项 */ ],
  "openViolations": {
    "count": 1,
    "byLayer": { "L0": 0, "build": 0, "L1": 1, "L2": 0 },
    "items": [ /* Finding，severity 恒为 Violation，layer ∈ L0/build/L1/L2 */ ] },
  "source": { … } }
```

- 内容 = 在同一份内容（`ref` 或工作区，§3.3）上跑 L0–L2 得到的**全部** Violation 实例，结构化 Finding（§7.3），排序同 `model_check`，**不做展示去重**（R2-7）：两个不同 `focus` 的同文案违规是两项，`count` 数的是实例数，工作台才能逐个高亮。不新增层级，不新增严重度。
- **gate 不重复计数**：`openViolations` 只挂在 `model_findings` 的结果上，`model_gate` 的 `summary`、`violationsByLayer` 不读它，L4 仍"永不判 FAIL"。`model_findings` 的 `summary` 也不把它算进去。同一条违规在 `model_check` 和 `openViolations` 里都出现，是同一判定的两次展示，不是两条。
- 为什么挂在 `findings` 而不是只靠 `model_check`：工作台画像不列 `model_check`（§4），"架构全景"本来就要读一次诊断；代理也能用一次调用同时拿到 L4 提示和遗留违规。L0–L2 只要 0.07 秒（F1），附带算不影响 `findings` 的耗时量级。
- 没有开关参数，`openViolations` 总是返回（R2-22：原先为测试加的 `includeOpenViolations` 已删去；L0–L2 只要 0.07 秒，没有性能理由多一种输出形状。T3 与原型比对时忽略这个字段）。
- 工作台"架构全景"在标题旁显示违规计数徽标（`openViolations.count > 0` 时显示，点开列 `items`，按 `focus` 高亮元素）。主分支正常应为 0；不为 0 说明有人绕过了钩子或规则升级了（§5.1 第 5 步）。

### 5.5 `model_remove`（重点：级联）

**输入**

| 字段 | 缺省 | 说明 |
|---|---|---|
| `iri` | 必填 | 元素、关系或视图 |
| `cascade` | `false` | `false`：会牵连其他资源就拒绝，返回完整计划；`true`：按下面的算法级联 |
| `dryRun` | `false` | 只返回计划 |
| `planDigest` | — | 上次 `dryRun` 返回的计划哈希；不一致 → `PLAN_STALE`（不可重试，hint："先用 `dryRun: true` 取新计划"）。带 `planDigest` 且计划里的删除集已全部不在 → 成功，`changed: false, alreadyAbsent: true`（实删成功但响应丢失后的重放）。不带 `planDigest` 而目标不在 → `ELEMENT_NOT_FOUND`（多半是 IRI 写错） |

**受保护的资源**：目标是 `aisep:ApprovalRecord`、`aisep:AgentActivity`、`aisep:ActionType`（ADR-026 补记 2026-11-27）、`arch:Model` → `PROTECTED_RESOURCE`。这是**本文新增的规则**（依据：ADR-009 批准记录是模型仓库里的治理实体、单一事实来源 + 原则五人工把关），不是 ADR-009 的直接推论；Q6=A 已拍板采纳（第④项）。

**源图**：本节所有判据（闭包、外部引用、blockers 的 `file`）都在 `models/**/*.ttl` 解析出的**源图**上算，不加载本体、不构建。构建图里有派生直连三元组（`am4:assignedTo`、`arch:refines` 等），用它会让任何有关系的元素都落进"其他谓词 → 拒绝"（评审实测：指向 `quoteApproval` 的非端点三元组，构建图 6 条，源图只有 1 条）。

**级联算法**（目标 T，所在模型 M_T；范围 = 当前仓库全部模型源文件）：

1. 删除集 D = {T}。
2. **关系闭包**：反复把"`arch:source` 或 `arch:target` 属于 D、且 `arch:inModel` 为 M_T 的限定关系资源"加入 D，直到不变。属于**别的模型**的这类关系不进 D，记为 blocker（`reason: "cross-model-relationship"`）。这一步覆盖 §8.2 的"以它为端点的关系"和"它作为 refines 目标的关系"，也覆盖"指向关系的关系"（上游允许关系指向关系）。判据只看源三元组，不依赖本体。
3. D 中每个成员：删除它作为主语、位于 `models/<M_T 的 slug>/` 文件里的全部三元组，含它自己的 `arch:inView`；挂在下面的空白节点一并删除。D 的成员在别的模型目录里也作主语出现 → blocker，不删。
4. **外部引用** E = 源图上所有 `?s ?p ?d`，`d ∈ D`、`s ∉ D`。按谓词处理：

| 外部引用 | 处理 | 理由 |
|---|---|---|
| `arch:inView`（d 是视图） | 摘除这条三元组，成员元素保留 | §8.2 "指向它的 inView" |
| `bpmn:flowElements`、`bpmn:flowNodeRefs`、`bpmn:lanes`、`bpmn:laneSets` | 摘除这条三元组 | 纯成员关系，主语含义不变（Q6=A，第③项） |
| `bpmn:default` | **拒绝** | 会改网关语义（Q6=A，第③项） |
| `aisep:approves`、`aisep:approvedBy`、`aisep:activity`、`prov:wasAssociatedWith` | **拒绝** | 不能改写批准历史 |
| `dcterms:isReplacedBy` | **拒绝** | 删掉替换目标会让 Superseded 推导失效（G8） |
| `ad:relatedConcept`、`aisep:resultOf`、`ddd:payload`、`ddd:exposedAggregate`、`arch:hasQualityMeasure` | **拒绝**，列出引用方 | 语义引用，拿不准时拒绝；放开要逐条进规范 |
| 其他任何谓词 | **拒绝** | 未知谓词按拒绝处理 |
| s 属于**另一个模型**（任何谓词，含上面"摘除"的谓词） | **拒绝** | 写入方不改别人的模型（§3：悬空即 L1 报错）；第 2、3 步已保证跨模型的关系和主语也走这一条 |

**仓库外引用不检查**：附录 C 的独立模型仓库里指向 T 的引用看不到，删除后会在那边悬空。hint 和附录 C 写明这一点。

5. **布局**：`model_remove` 不改布局文件（`models/<slug>/views/*.layout.json`，ADR-032 第 6 款）。被删元素留下的键是孤儿键、被删视图留下的是孤儿文件：出图忽略，gate 只给 Warning；下一次 `view_set_layout`（§5.20）丢弃孤儿键。
6. **判定**：
   - 有拒绝项 → `REFERENCED`，`details.plan.blockers` 列出 `{subject, predicate, file}`，hint："改用 `owl:deprecated true` + `dcterms:isReplacedBy` 退役，元素会推导为 Superseded（§6.6、§7.2）"。
   - `cascade: false` 且计划不只 T 本身（`|D| > 1` 或有摘除）→ `CASCADE_REQUIRED`，返回完整计划，hint："确认后传 `cascade: true` 和 `planDigest`"。
   - 其余走 §5.1。候选图出现新违规 → 整体不写，`WRITE_REJECTED`；正常情况下级联不该引入悬空引用，出现说明实现有 bug。
7. **确定性**：计划里所有列表按 IRI 字典序排序；同一输入结果逐字节相同。

**视图**（ADR-032 P2）：「`models/<M_T 的 slug>/` 文件」含 `views/` 子目录。删一张视图：它的主语三元组与以它为宾语的 `arch:inView` 都在 D 与第 4 步的摘除里，所以第一次调用得 `CASCADE_REQUIRED`（计划的 `detach` 列出每条成员关系），带 `cascade: true` 与 `planDigest` 后不留任何以它为宾语的 `arch:inView`；视图文件只剩前缀头，`model_add_view` 可用同一 slug 再建（§5.18）。删一个元素：它在同模型视图文件里的 `<元素> arch:inView <视图>` 是它自己的三元组，按第 3 步一起删掉，视图本身不动。

**推论**：被批准过的元素删不掉，只能退役（由上表"`aisep:approves` 拒绝"这条本文新规则得出，Q6=A 已拍板）。

**输出**（`dryRun` 与实删相同，实删 `written: true`）

```jsonc
{ "target": "…/bpmnReview",
  "plan": {
    "delete": [ { "iri": "…/sf1", "kind": "relationship", "reason": "endpoint" },
                { "iri": "…/sf2", "kind": "relationship", "reason": "endpoint" } ],
    "detach": [ { "subject": "…/bpmnQuoteApproval", "predicate": "bpmn:flowElements", "object": "…/bpmnReview", "file": "models/procurement/bpmn.ttl" } ],
    "blockers": [] },
  "planDigest": "sha256:…", "written": false, "filesChanged": [], "findings": [] }
```

**按采购例子推算**（验收 T17）：
- `remove(quoteApproval)`：1 个拒绝项（`approval-20261119-arch-baseline aisep:approves`，F8）→ `REFERENCED`。
- `remove(quotation)`：3 条关系可级联（F9）；`cascade:false` → `CASCADE_REQUIRED`。
- `remove(bpmnReview, cascade:true)`：删 `sf1`、`sf2`，摘除 `flowElements`（F10）。

### 5.6 `model_query`

- **输入**：`sparql`（必填）、`limit`（缺省 1000，最大 10000）、`timeoutMs`（缺省 10000，最大 60000）、公共字段。
- **图**：只读领域区：构建后的图 + 全部本体 + 全部对齐（同原型 `cmd_query`，`use_default_graph_as_union=True`）；模块清单 `aisep:toolingLoads` 列的工具区文件（如 ext-actions 的 `onto.ttl`、`catalog.ttl`）不在库里，查不到（ADR-030），要列动作用 `model_list_actions`（§5.13）。默认图恒为领域区全部命名图的并集，查询里写的 `FROM` 不生效；`FROM NAMED` 只能在领域区的命名图里收窄 `GRAPH ?g` 遍历的范围，取不到工具区。原型预声明的前缀都可用。
- **只读的落实**：
  - 只调 `Store.query`，从不调 `Store.update`。Update 语句解析失败（F5）→ `QUERY_NOT_READONLY`，message 写"只接受 SELECT/ASK/CONSTRUCT/DESCRIBE"。
  - 不访问网络（F6，issue #60）：pyoxigraph 遇到 `SERVICE` 会真的发 HTTP 请求，所以查询在一个无网络的子进程里执行（`aisep/querybox.py`）。Linux 用 seccomp、macOS 用 sandbox，限制在读入查询之前生效，查询一旦尝试建立网络连接，子进程即被终止，不发出请求 → `QUERY_NOT_READONLY`。这条保证不看查询文本。限制建立不了或确认不了（其他平台、内核不支持）时不执行查询 → `INTERNAL`。超时后子进程被杀掉。
  - 文本里有 `SERVICE` 子句的写法（关键字单独成词，后接 IRI、变量或冒号，或隔空白后接 `SILENT`、前缀名）→ 不执行，直接 `QUERY_NOT_READONLY`。这条词法判断只决定错误码，不承担安全；它拒的写法都在原先 `\bSERVICE\b` 所拒的范围内，`am4:Service`、`?service`、`servicedesk:id` 这类前缀名照常放行。字面量或注释里出现形如子句的 `service <…`、`service: …` 仍会被拒。
  - `timeoutMs` 从启动子进程算起，含子进程启动与载入模型（本机约 0.05–0.1 秒），过小的值会让本来很快的查询超时。
- **输出**（完整 IRI，不用 CLI 的缩写）：
  - SELECT：`{ kind: "select", variables, rows: [{ var: { type: "iri"|"literal"|"bnode", value, datatype?, lang? } }], truncated }`
  - ASK：`{ kind: "ask", value: boolean }`
  - CONSTRUCT/DESCRIBE：`{ kind: "triples", triples: [[s, p, o]], truncated }`
- **错误**：`QUERY_FAILED`（带解析器原文和行列号）、`QUERY_NOT_READONLY`、`QUERY_TIMEOUT`、`PARSE_FAILED`、`INTERNAL`（无网络子进程建立不了）。
- L0 不过时**默认拒绝**：`PARSE_FAILED`，`details` 列出解析失败的文件。不带 `ref` 时工作区文件集合列不全，也回 `PARSE_FAILED`（`details.reason: "unlistable"`，§3.3），`allowPartial` 不放行；带 `ref` 时提交里有只差大小写或 Unicode 规范化（或完全同名）的路径，或路径含运行时 Unicode 数据未分配的字符，或有 §3.3 所列的畸形树，同样回 `PARSE_FAILED`（`details.reason` 分别是 `"path-collision"`、`"path-unassigned-code-point"`、`"malformed-tree"`，§3.3），`allowPartial` 也不放行。否则查询跑在少了文件的图上，调用方会把部分结果当完整结果。要诊断时传 `allowPartial: true`：照查，结果带 `partial: true` 和 `skippedFiles`，`findings` 里带 L0 违规。**与原型不同**（原型照查不提示），有意变更；P9 约束的是 gate 判定，不涉及查询。

### 5.7 `model_impact`

- **输入**：`focus`（IRI 或 `slug:local`）、`mode`（`depends`|`ripple`，缺省 depends）、`depth`（1–10，缺省 3）、`allowInvalid`（缺省 false）、公共字段。
- **G9**：先跑 L0–L2（同原型 `cmd_impact`）。
  - 有违规且 `allowInvalid: false` → `MODEL_INVALID`，`details.findings` 列出违规。
  - `allowInvalid: true` → 照算，结果带 `invalidModel: { violations: n }`，工作台必须醒目展示（对应原型的横幅）。
- **focus 不是合法 IRI 或前缀名**（§5.0）→ `INVALID_ARGUMENT`，`details.rejectedFields` 含 `focus`。
- **focus 不是元素** → `ELEMENT_NOT_FOUND`，`details.candidates` 给名称或 slug 最接近的最多 5 个。**与原型不同**（F4），有意变更。
- **输出**：

```jsonc
{ "focus": { "iri": "…/quotation", "label": "报价单", "types": ["…am4…#BusinessObject"] },
  "mode": "depends", "depth": 3, "invalidModel": null,
  "items": [ { "iri": "…/quotationAggregate", "label": "报价单聚合", "types": ["…ddd#Aggregate"],
               "depth": 1, "related": false,
               "path": [ { "from": "…/quotation", "relationship": "…/rel-quotationAggregate-realizes-quotation",
                           "via": "…am4…#Realization", "direction": "backward", "to": "…/quotationAggregate" } ] } ] }
```

- `direction`：`forward`（原型 `→`）、`backward`（`←`）、`related`（`~`，只出现在第 1 跳）。
- `items` 最多 500 条，超了带 `truncated: true`（§3.5）。
- 结果条目集合与原型 CLI 相同（采购例子 depends 15 个、ripple 17 个；F3 的 14、16 是 2026-11-20 原型时的实测值）。

### 5.8 `model_diff`（重点）

**输入**

| 字段 | 缺省 | 说明 |
|---|---|---|
| `head` | 必填 | 两种形状之一。① **Git 引用**（字符串）：分支名、标签或 commit，只比已提交内容。② **worktree 模式**（对象）`{ "worktree": "<分支名>" }`：比该分支检出的工作区当前内容，含未提交、未跟踪的改动（Q6 条件一）。对象只接受 `worktree` 一个键（`additionalProperties: false`）；值只接受分支短名，**不接受路径**。会话行传分支名（ADR-013 的共享键） |
| `base` | merge-base(head 侧 commit, mainRef) | 显式给出时原样解析（只接受 Git 引用）。worktree 模式下"head 侧 commit"= 该工作区的 `HEAD` |
| `mainRef` | §3.3 | 工作台不传，取启动参数；短名优先解析成远端跟踪引用 |
| `detail` | `"summary"` | `summary` / `items` / `triples` |
| `model` | 全部 | 只看一个模型 |
| `repo` | §3.3 | — |

**算法**（无状态；Git 引用模式只读 Git 对象；worktree 模式 head 侧读一个工作区的磁盘文件，index 只用来确定文件集合和标志位，内容以磁盘为准。两种模式都不写任何东西）

0. **worktree 模式的定位**（`head` 是对象时，先于第 1 步）：
   - **校验分支名**：以 `-`、`/`、`refs/` 开头，含 `\` 或 NUL → `INVALID_ARGUMENT`；再跑 `git check-ref-format --branch <名>`，失败或输出不等于原文（`@{-1}` 一类会被展开）→ `INVALID_ARGUMENT`。绝对路径、相对路径（`../x`）、工作区真实路径都在这一步被拒。
   - **定位**：`git worktree list --porcelain -z`，找 `branch refs/heads/<名>` **完全相等**的那一项，取它的 `worktree` 路径 W。服务器只读 Git 自己登记的路径，调用方给的字符串从不拼进文件路径，HTTP 客户端借此读不到任意文件。
   - 没有这一项（分支不存在，或存在但没检出）→ `WORKTREE_NOT_FOUND`，`details.branchExists` 区分两种情形；该项带 `prunable` 或 W 目录已不存在 → 同样 `WORKTREE_NOT_FOUND`。
   - **校验 W**（§3.3）：`realpath(W)` 不在 `--allow-root` 之下 → `PATH_OUTSIDE_ROOT`；W 的 common dir 与 `repo` 不同 → `WORKTREE_NOT_FOUND`。"调用方给的字符串不拼进路径"只防住了直接传路径，防不住登记在 Git 里的外部路径。
   - head 侧 commit = `git -C W rev-parse HEAD`，记为 `headCommit`。
1. **解析**：`rev-parse --verify --end-of-options <ref>^{commit}`，失败 → `REF_NOT_FOUND`。base 缺省时跑 `git merge-base --all <head 侧 commit> <mainRef>`：
   - 没有结果 → `NO_MERGE_BASE`；
   - 多于 1 个（交叉合并）→ `AMBIGUOUS_MERGE_BASE`，列出候选，要求显式传 `base`。不静默挑一个。
2. **有没有模型**：先用 `git ls-tree <commit> -- models` 判断两边各有没有 `models/`（`rev-parse <commit>:models` 在缺失时 rc=128，不能放在这一步之前）。分别返回 `baseHasModels`、`headHasModels`：
   - 两边都没有 → 全 0，不报错（附录 C 的独立模型仓库情形）；
   - base 有、head 没有 → 正常算，全部 `removed`（整个 `models/` 被删是要看见的灾难，不能报成"无模型"）；
   - base 没有、head 有 → 全部 `added`。
   worktree 模式下 head 侧"有没有模型"看工作区第 4 步读到的文件集合是否为空。
3. **快速路径**：两边都有时比 `git rev-parse <commit>:models` 的 tree 哈希，相等 → 直接返回全 0，不解析。大多数编码会话不改模型，这一栏几乎不花时间。只对 tree 哈希不同的模型目录继续。worktree 模式没有 tree 哈希可比：先跑 `git -C W ls-files -v -z -- models/`，只要有文件带 assume-unchanged（标志字母小写）或 skip-worktree（`S`）标志，或 W 开了 sparse-checkout，**不走快速路径**，直接进第 4 步逐文件读（R2-4、R2-17：这两种标志下 `git status` 会对已改的磁盘内容保持沉默，评审实测输出为空）。没有这些标志时，用 `git --no-optional-locks -C W status --porcelain --untracked-files=all -- models/` 判断工作区相对 `headCommit` 是否有改动，没有就退化成 Git 引用模式（`head = headCommit`）走快速路径。在这之前先按 §3.3 列一次工作区文件集合：列不全 → `PARSE_FAILED`（`git status` 对打不开的目录只在 stderr 打 warning、对判断不了在不在的已跟踪文件只在 stderr 报错，退出码仍为 0，这些文件都不出现在输出里，没有别的改动时输出为空，不能当作没有改动）。必须带 `--no-optional-locks`：普通 `git status` 会顺手刷新并回写 `.git/index`，会与代理自己的 git 操作抢 `index.lock`，也违背"只读"。输出里的 `dirty` 以第 4 步读到的内容与 `headCommit` 的逐文件比较为准（探针做法），不依赖 status 的 stat 缓存。
4. **读取**：
   - Git 对象一侧（base；Git 引用模式的 head）：`git ls-tree -r -z <commit> -- models/` 过滤 `.ttl`，`git cat-file --batch` 读 blob。
   - **工作区一侧**（worktree 模式的 head）：文件集合按 §3.3 的统一口径（已跟踪，含已暂存的新文件 ∪ 未跟踪且未被忽略，只留 `.ttl`，嵌套仓库不进入）；逐个读**磁盘当前内容**；磁盘上已不存在的（工作区删除，不论是否暂存）不进集合。即：已跟踪文件的当前内容 + 未跟踪未忽略的新 `.ttl` − 已删除的文件。被 `.gitignore` 忽略的文件不参与（它们本来就不会被提交）。例外：带 skip-worktree 标志、磁盘上不存在的文件（稀疏检出）按 `headCommit` 里的 blob 计入，不当作删除。
   - **符号链接与非普通文件不跟随**：按 §3.3 的安全打开逐级 `O_NOFOLLOW`，**任何一级**路径（文件本身或 `models/<slug>` 这类上级目录）是符号链接，或打开后不是普通文件（或提交里 mode 为 `120000`）→ 不读，当作该文件解析失败处理（`error: "symlink"` / `"not-regular"`），防止借链接读工作区外的文件。
   - **读不了的文件**：打开或读取时抛出其他 `OSError`（如文件权限为 000）→ 同样当作该文件解析失败处理，`error` 写 `"unreadable: <errno 名>"`（如 `"unreadable: EACCES"`），不回 `INTERNAL`。列出之后、读之前被删除（`FileNotFoundError`）不算这一种，按下面的前后核对整体重读。文件集合列不全时（目录权限不全：路径上某级目录没有搜索（x）权限，或目录有搜索权限、没有读权限；或 git 读不了忽略规则文件等，见 §3.3），走不到这一条：按 §3.3 整次 `PARSE_FAILED`，`details: {file, reason: "unlistable", error, source}`，不给 `incomplete` 的部分结果，也不把其下的已跟踪文件报成 `removed`、不漏报其下的未跟踪新文件；工作区没有别的改动时也一样（第 3 步）。被 `.gitignore` 忽略的目录 git 不进，里面若有已跟踪的文件：目录没有搜索权限时它们判断不了在不在，同样整次 `PARSE_FAILED`；有搜索权限、没有读权限时照常列出，安全打开逐级打开该目录失败，记 `"unreadable: EACCES"`。
   - **前后核对**（R2-5）：读之前记下 W 的 `HEAD` 和文件集合，读的同时算每个文件的 sha256；全部读完后再取一次 `HEAD`、文件集合并重算哈希。不一致（期间有保存、删除或提交）→ 整体重读，最多 3 次；仍不一致 → `WORKTREE_CHANGED`（可重试）。一次 `status` 不是快照边界。
   **L0 解析**：pyoxigraph 解析每个文件。
   - Git 对象一侧有文件解析失败 → `DIFF_PARSE_FAILED`，`details: {side, commit, file, error}`。不返回部分结果（已提交内容是坏的，结果没法解释）。
   - **工作区一侧**有文件解析失败（代理写到一半、手工编辑出错）→ **不报错**：结果带 `incomplete: true` 和 `failedFiles: [{file, error}]`，其余文件照常比较。失败文件里的主语**不可判定**：取该路径在 base 与 `headCommit` 两个已提交版本里出现过的全部主语 IRI，记入 `indeterminate`，这些主语不进 `items`、不进任何计数。绝不能把失败文件当成"不存在"——那样它的主语全部变成 `removed`，一次写到一半的保存就会显示成"整文件删除"（探针 F19 用变异验证过这个坑：去掉 indeterminate 处理后，写坏一半的 `code.ttl` 的 4 个主语全被报成 removed）。失败文件是新文件时，按路径取不到已提交版本，它里面的新主语看不到，`incomplete: true` 已如实表明。
     **按路径取不够**（R2-14）：文件改名后写坏（不论是否暂存），新路径没有历史、旧路径已不在工作区，按路径得到的 `indeterminate` 为空，旧文件的主语全被报成 removed（评审实测：`git mv code.ttl code2.ttl` 后截断，4 条 removed）；未提交时把主语从别的文件搬进失败文件也一样。所以 `incomplete` 为 true 时再加一条兜底：凡在 base 或 `headCommit` 里出现过、却在 head 侧所有**成功解析**的文件里都找不到的主语，一律进 `indeterminate`，不报 removed（宁可少报，不可误报删除）；视图按文件判（Albert 2026-12-05 定，取代 #261 按成员主语判的落实，理由：成员 m 的其他三元组与它的成员关系 `m arch:inView v` 可以写在不同文件里，m 不可判定不等于 v 的签名不可判定）：视图 v 进 `indeterminate`，当且仅当 (i) v 已按上面两条进了 `indeterminate`（是失败文件已提交版本里的主语，或经上面的兜底），或 (ii) 某个失败文件在 base 或 `headCommit` 的已提交版本里有指向 v 的成员三元组（按这条三元组所在的文件判，不按成员主语判），或 (iii) 有一条指向 v 的成员关系 base 或 `headCommit` 里有、工作区成功解析的文件里都没有，并且某个失败文件在工作区里的原文以整词出现了 v（它可能被挪进了那个失败文件，不报成「成员被删」）。整词指 v 的完整 IRI 的尖括号形式 `<…>`，或冒号后紧跟 v 的本地名（IRI 去掉末尾的 `/` 后，最后一个 `/` 或 `#` 之后的部分，如 `:view-x`、`proc:view-x`），且本地名后面紧跟的字符不会接续 Turtle 的本地名（PN_LOCAL）：不是 PN_CHARS（字母、数字、`_`、`-` 等）、`:`、`%` 加两位十六进制、`\` 转义，也不是后面还跟着这些字符的 `.`。所以 `:vt` 不会在 `:vt2`、`:vt.old` 里命中。失败文件读不到原文（符号链接、非常规文件、读不了）时按「出现了」处理：内容未知，宁可少报。**(iii) 按失败文件原文整词匹配是启发式（Albert 2026-12-05 定）**：只看文字、不解析，失败文件的注释或字面量里提到 v 也算（宁可少报）；只认上面两种整词形式：失败文件都读得到原文、原文里又都没有以这两种形式出现 v 时，(iii) 不让 v 进，挪进失败文件的成员关系就会漏，漏了按 base 比照常报出：v 没有因 (i)、(ii) 进 `indeterminate` 的，这条成员关系 base 里有就报成「成员被删」；只在 `headCommit` 里有的（分支已提交、工作区未提交地挪走），相对 base 本无这条成员关系，不算 v 的变化。会漏的写法例如：失败文件写到一半，截断在 v 的名字之前或名字中间（`:vmA arch:inV`、`:vmA arch:inView :v`，这正是代理写到一半的常见情形）；用 `@base` 写相对 IRI（`<vt>`）；v 的本地名用 `\` 转义来写（如 IRI `…/a~b` 写成 `:a\~b`）；完整 IRI 用 `\u` 转义来写；换了前缀写法使冒号后的部分不再是 v 的本地名（如 `@prefix pv: <…/v>` 下用 `pv:t` 指 `…/vt`）。`%xx` 在 Turtle 里原样留在 IRI 里，本地名照字面写就能命中。工作区新增、写在能解析的文件里的成员关系，本身不让 v 进 `indeterminate`；base 或 `headCommit` 里有、工作区看不到的成员关系，失败文件原文没有出现 v 时本身也不让 v 进，照常按 base 比：base 里有的报成「成员被删」（例如另有一个无关的坏文件时，未提交的成员删除照常报出）；只在 `headCommit` 里有的（分支已提交、工作区未提交地删掉或挪走），相对 base 本无这条成员关系，不算 v 的变化。但 v 只要因 (i)–(iii) 任一条进了 `indeterminate`，整张视图都不报，它的成员新增和成员删除也都不报（成员元素本身仍按自己的主语判，例如新建的成员元素照常报 `added`）。**限度**：未提交地把一条成员关系挪进失败文件、同时在能解析的文件里给同一张视图新加成员时，v 进 `indeterminate`，新加的那条成员关系也不报；这是视图粒度上的两难，(iii) 只看 `headCommit`、看 base 或 `headCommit`、按失败文件原文匹配三种判据都解不了。经第 6 步「具体化归目标规格」才进 `indeterminate` 的规格不传给视图，不可判定的视图也不传给以它为成员的视图。代价：`incomplete` 时真正的删除也只显示为不可判定，修好文件后重调即可。
5. **比较源图，不比较构建后的图**。理由：直连三元组、`aisep:notation` 由源三元组决定，比它们是重复计算；approvalState 由批准记录推导，比构建图会让"新增一条批准记录"把被批准元素显示成"修改"，混淆治理变化和设计变化。
6. **按主语 IRI 分组**：每个三元组归到主语名下。以某 IRI 为**宾语**的三元组变化，不算它被修改。三条例外：
   - **成员谓词归宾语**：`arch:inView` 的主语是元素、宾语是视图（`:customer … arch:inView :orgView`）。它的增删归到**视图**名下，不计入元素的签名，也不进 `changedElementCount`。否则只调整视图的会话会显示成"改了 N 个元素"，而真正变了的视图不显示。
   - **具体化归目标规格**（G4-4 的特例，Albert 2026-12-05 拍板，ADR-016 补记）：每条 `aisep:Elaboration`（含经模型文件里的单父类特化链 R1 回到它的子类；`model_diff` 不加载本体，不认模块里声明的子类，合并检查认，见 §5.9「对象的比较范围」）在它的每个 `arch:target` 的签名里加一项 `("^" + aisep:Elaboration 的 IRI, "<具体化 IRI> <源 IRI>")`。新增、删除一条指向规格的具体化，改具体化的 `arch:source`，或把它的 `arch:target` 从这条规格改走，规格的签名都会变，报 `modified`，`changedPredicates` 含 `aisep:Elaboration` 的 IRI；具体化自己的标签、注释等别的属性不进规格的签名。只折进在本侧有自己三元组的目标（目标不存在时不凭空生出主语）。工作区模式下具体化落进 `indeterminate` 时，它在 base、`headCommit`、工作区任一侧指向的规格也进 `indeterminate`。具体化本身照常作为关系报出。只有具体化这样处理，别的关系仍按本条开头「作宾语不算修改」。
   - **空白节点只支持树形**：一个空白节点恰好被一个三元组引用、且不成环时，把它的 `(p, o)` 递归排序后嵌进引用方的签名。其余情形——成环、被两个以上三元组共享、无人引用的顶层空白节点——一律 `DIFF_BNODE_UNSUPPORTED`，`details` 给文件和位置。不自写通用规范化；真要支持再用标准 RDF 数据集规范化算法。例子模型里没有空白节点（评审 grep 为空），这条眼下影响小。
7. **签名** = 主语名下全部三元组的集合，**与文件无关**。RDF 项按相等性比较（词法形式、数据类型、语言标签都相同才算相同）。
8. **分类**：只在 head = `added`；只在 base = `removed`；两边都有、签名不同 = `modified`；签名相同不出现。
9. **种类 `kind`**（**不加载本体**，只看模型三元组，所以快，也没有"用哪个版本的模块"的问题）：

| kind | 判据（新增、修改取 head 侧；删除取 base 侧） |
|---|---|
| `relationship` | 同时有 `arch:source` 和 `arch:target` |
| `view` | 类型是 `arch:Diagram`/`arch:Catalog`/`arch:Matrix`，或经模型文件里的单父类特化链（R1）回到它们 |
| `governance` | 类型是 `aisep:ApprovalRecord`、`aisep:AgentActivity`，或经特化链回到它们 |
| `schema` | 模型文件里的 `rdfs:subClassOf` 声明（R1） |
| `element` | 其余带 `arch:inModel` 的主语 |
| `other` | 其余（如模型 IRI 本身） |

按表中顺序判定，先命中的算（relationship → view → governance → schema → element → other）。特化链对 view、governance 统一解析（只看模型文件里的 `rdfs:subClassOf`，仍不加载本体）。否则模型里自定义的视图子类会被误判成 element。

10. **文件移动**：三元组在文件间搬动、拆分、合并、调顺序、改注释、改前缀，**都不算修改**，不进 `items`、不进计数。签名相同但所在文件变了的主语单列在 `moves: [{iri, files: {base, head}}]`（只在 `detail` 为 items/triples 时返回），只作提示。`items` 里每条照样带 `files`，不再有 `moved` 字段。
11. **改关系类型**：按 §8.2 新建 IRI 的，自然是一删一增。IRI 没变只改了 `rdf:type`（违反 §8.2，但 diff 如实报告）→ `modified` 并标 `typeChanged: true`。
12. 代码文件、`views/*.layout.json` 一概不看。

**两个计数**：
- `changedElementCount` = kind 为 `element` 的增 + 删 + 改。"AI 进行中"一栏显示它（D2）。
- `touchedElementCount` = 上面那些元素 ∪ 被增删改的关系的两个端点（删除的关系取 base 侧端点，新增的取 head 侧），只取 kind 为 element 的。关口页用它高亮。

**输出**

```jsonc
{
  "base": { "ref": null, "commit": "40hex", "viaMergeBase": true, "mainRef": "refs/remotes/origin/main" },
  "head": { "kind": "ref", "ref": "feat/x", "commit": "40hex" },
  // worktree 模式时：
  // "head": { "kind": "worktree", "branch": "feat/x", "headCommit": "40hex", "dirty": true },
  "baseHasModels": true, "headHasModels": true,
  "incomplete": false, "failedFiles": [], "indeterminate": [],   // 只有 worktree 模式可能为 true / 非空
  "counts": {
    "element":      { "added": 2, "modified": 1, "removed": 0 },
    "relationship": { "added": 3, "modified": 0, "removed": 1 },
    "view":         { "added": 0, "modified": 0, "removed": 0 },
    "governance":   { "added": 0, "modified": 0, "removed": 0 },
    "schema":       { "added": 0, "modified": 0, "removed": 0 },
    "other":        { "added": 0, "modified": 0, "removed": 0 }
  },
  "changedElementCount": 3,
  "touchedElementCount": 5,
  // detail = items | triples 才有：
  "items": [
    { "iri": "…/quoteApproval", "kind": "element", "change": "modified",
      "types": ["…am4…#Process"], "label": "报价审批",
      "files": { "base": ["models/procurement/am4.ttl"], "head": ["models/procurement/am4.ttl"] },
      "changedPredicates": ["http://www.w3.org/2004/02/skos/core#prefLabel"] },
    { "iri": "…/rel-supplier-assignedTo-quoteApproval", "kind": "relationship", "change": "added",
      "types": ["…am4…#Assignment"],
      "source": { "iri": "…/supplier", "label": "供应商" }, "target": { "iri": "…/quoteApproval", "label": "报价审批" },
      "files": { "base": [], "head": ["models/procurement/am4.ttl"] } }
  ],
  "touchedElements": ["…/quoteApproval", "…/supplier"],
  "moves": [], "truncated": false
  // detail = triples 时，每个 item 另带 "triples": { "added": [[p,o]], "removed": [[p,o]] }
}
```

- `base.mainRef`：base 缺省时是实际用来求 merge-base 的完整 ref 名（§3.3）；显式给出 `base` 时不涉及主分支，为 `null`。`truncated` 与 `items`、`touchedElements`、`moves` 同在，`detail: "summary"` 时不返回（计数永远完整，§3.5）。
- `head.kind` 标明比的是什么：`ref` 时 `head.commit` 是被比较的 commit；`worktree` 时 `head.headCommit` 是该工作区的 `HEAD`，`dirty` 表示工作区 `models/` 下的 `.ttl` 相对 `headCommit` 是否有改动（含未跟踪新文件、删除、读不了的文件；文件集合列不全时整次 `PARSE_FAILED`，不给 `dirty`，见 §3.3）。`dirty: false` 时结果与 `{head: headCommit}` 相同。
- `files.head` 在 worktree 模式下是工作区里的相对路径；`moves` 照常计算。
- `changedPredicates`：签名有差异的谓词 IRI，排序。两个内部标记映射回原谓词：视图成员的增删报 `arch:inView`，规格的具体化变化报 `aisep:Elaboration`（第 6 步）。`detail: "triples"` 的 `triples` 里保留内部标记原样（`"^https://meta.linked.archi/core#inView"`、`"^https://aisep.example/ont/aisep#Elaboration"`）。
- 删除项的 `types`、`label` 取 base 侧。关系端点的 `label` 取对应一侧（端点本身没变也给），差异图不用再查。
- 违规不阻止 diff（与 impact 不同）：违规的改动正是关口要看的，合法性由同页的 gate 负责。
- **校验层**：只有 L0。

**两个用途怎么调**

| 用途 | 调法 | 读哪些字段 |
|---|---|---|
| AI 进行中（每个会话一行） | **缺省 worktree 模式**：`{ head: { worktree: row.branch }, detail: "summary" }`，不传 base | `changedElementCount`；`head.dirty` 为 true 时数字旁标"含未提交"；`incomplete` 为 true 时标"部分文件解析失败"并悬停列出 `failedFiles`；悬停显示 `counts` 明细和 `base.commit` 前 7 位。`WORKTREE_NOT_FOUND`（会话的工作区已清理、分支只在远端等）→ 退回 Git 引用模式 `{ head: row.branch }` 再调一次 |
| 关口页差异图（批准前） | `{ head: <当前分支头 sha>, detail: "items" }`（**只用 Git 引用模式**） | `items` 画节点和边（绿增、黄改、红删），`touchedElements` 高亮 |
| 关口页回看历史批准 | `{ base: 活动.baseCommit, head: 活动.headCommit, detail: "items" }` | 同上；commit 内容不可变，但**只在仍可达时**能复现。Q5=A 已拍板：模型仓库禁用 squash 合并和 rebase 合并，批准提交经普通 merge 进受保护分支，headCommit 因此保持可达（§9 附录 C 改文；落实要同时禁止 force push、限制直接 push，见该条）；分支被删而尚未合并的批准随分支一起丢弃 |

- **批准只针对 commit**：关口页差异图、`record_approval` 的 `headCommit` 都只认已提交版本。worktree 模式的结果会随工作区每次保存而变，不能作为"人看过的那一版"的证据；工作台关口页不提供 worktree 模式。
- 批准提交只增加 `governance` 类变化，所以批准之后"改动元素"数不变（T22）。
- 没有 `branch` 的行不调用。worktree 模式下分支还没有提交也能看到改动；只有工作区找不到、退回 Git 引用模式时，"分支还没有提交 → 结果为 0"的旧限制才出现。
- 前提不变：模型文件与会话改动的代码在同一仓库、同一分支（附录 C）。worktree 模式不解决"模型仓库独立"的情形。

**错误**

| 错误码 | 情形 | 工作台显示 |
|---|---|---|
| `REF_NOT_FOUND` | 分支不在这个仓库（未推送、已删除） | "—（分支不在模型仓库）" |
| `NO_MERGE_BASE` | 没有共同祖先 | "无法比较" |
| `AMBIGUOUS_MERGE_BASE` | 交叉合并 | "无法比较" |
| `WORKTREE_NOT_FOUND` | worktree 模式：分支不存在、存在但没有检出的工作区、工作区目录已删除（`details.branchExists`）、登记的工作区不属于本仓库 | 退回 Git 引用模式重调；仍失败按 `REF_NOT_FOUND` 显示 |
| `PATH_OUTSIDE_ROOT` | worktree 模式：分支检出的工作区在 `--allow-root` 之外 | 退回 Git 引用模式重调 |
| `WORKTREE_CHANGED` | worktree 模式：读取期间工作区一直在变（重读 3 次仍不一致），可重试 | 保留上次的数字，下一轮刷新再调 |
| `DIFF_PARSE_FAILED` | Git 对象一侧（base，或 Git 引用模式的 head）L0 失败。工作区一侧的解析失败**不是错误**，见上文 `incomplete` | "模型解析失败" |
| `DIFF_BNODE_UNSUPPORTED` | 空白节点成环、共享或无人引用 | "模型解析失败" |
| `PARSE_FAILED` | worktree 模式：工作区文件集合列不全（目录权限不全等，`details.reason: "unlistable"`，§3.3） | — |
| `INVALID_ARGUMENT` | ref 以 `-` 开头；`head.worktree` 不是合法分支短名（路径、`refs/…`、`@{-1}` 等）；`head` 对象带 `worktree` 以外的键；`base` 传了对象 | — |

### 5.9 `governance_record_approval`（重点：活动参数）

**输入**

| 字段 | 必填 | 说明 |
|---|---|---|
| `model` | ✔ | 记录写进新建的 `models/<slug>/governance/<记录本地名>.ttl`，一条记录一个文件（U2，第 5 步） |
| `gate` | ✔ | `GateRequirements` / `GateArchitecture` / `GateDesign` / `GateMerge` / `GateRelease`，展开为 `aisep:<gate>`；取值集合来自模块（F14、G2） |
| `decision` | ✔ | `Approved` / `Rejected` |
| `approvedBy` | ✔ | **已有**的 `arch:Stakeholder` 实例 IRI，且**不能**是 `aisep:AIAgent` 的实例（Q4=C 已拍板：AI 不能批准，违反 → `APPROVER_NOT_ALLOWED`）；还须是被批模型 `model` 的成员（`arch:inModel` 指向它），否则 → `APPROVER_NOT_ALLOWED`（`details.reason: "approver-not-in-model"`，#73：别的模型的干系人在全仓库视图里算数，在被批模型自己的视图里不算；只约束新记录，主干上已有的跨模型记录不动）。不自动建人 |
| `approves` | ✔ | IRI 数组，≥1。每个都必须在 `headCommit` 里存在，是元素、模型或 ADR：元素不含 `aisep:ApprovalRecord`、`aisep:AgentActivity`、`arch:Stakeholder`；限定关系、视图不可被批准，它们的改动只计入所属模型的比较范围、不计入端点元素（规范 §6.6，第四轮 R4-5、G4-4）；`aisep:Elaboration` 是例外，它的增删与换源另计入它指向的规格（Albert 2026-12-05，见 §5.9「对象的比较范围」）。工作台用 diff 的 added + modified 元素预填，人可以删减 |
| `branch` | ✔ | 记录提交到哪条分支（Q2=A：缺省传会话分支，随 PR 合入；主线上已有提交的批准只有发布关口（U4①），传短命批准分支，见下文"发布关口"，R2-15）。只收分支短名，校验同 §5.8 第 0 步：以 `-`、`/`、`refs/` 开头或含 `\`、NUL → `INVALID_ARGUMENT`；`git check-ref-format --branch <名>` 失败或输出不等于原文 → `INVALID_ARGUMENT`；`refs/heads/<名>` 必须存在。`feat/x` 可以，`refs/heads/feat/x` 不行（第四轮 G4-5：存完整 ref 会让合并时检查项 4 与 `pull_request.head.ref` 比较失败）。标签、远端跟踪分支、`HEAD~1` 这类修订表达式 → `INVALID_ARGUMENT`。`branch` 不能是模型主分支（按短名比：mainRef 的分支短名，即解析前的短名，或远端跟踪引用去掉 `refs/remotes/<remote>/` 后的部分；第四轮复查）→ `INVALID_ARGUMENT`（`details.reason: "protected-branch"`），hint 指向"发布关口"的批准分支流程。理由：受保护分支禁止直接 push、不开例外（R2-15 已拍板），提交在本地主分支上的批准推不上去。原"本地主分支须等于跟踪远端，否则 `STALE_HEAD`"的同步校验随之取消 |
| `headCommit` | ✔ | 40 位十六进制；**人在差异图上看到的那个 commit**（diff 结果的 `head.commit`）。evidence 固定取它，服务器不再读"当前分支头"来定 evidence。有没有 `activity` 都必填 |
| `expectedBaseCommit` | — | diff 结果的 `base.commit`。给了就核对：服务器算出的 merge-base 不等 → `STALE_BASE`。只用于核对，不写入；baseCommit 仍由服务器算 |
| `slug` | — | 缺省 `{关口短名}-{headCommit 前 7 位}`，如 `architecture-9c41e07` |
| `prefLabel` | — | 缺省 `"{关口中文名}{批准\|驳回}：{第一个被批准对象的中文名}{等 n 项}"@zh` |
| `activity` | — | 见下表 |
| `mainRef` | — | §3.3 |

**不接受**的字段：`evidence`、`generatedAt`、`baseCommit`。`inputSchema` 写 `additionalProperties: false`，入口显式校验，传了就是工具执行错误 `INVALID_ARGUMENT`，`details.rejectedFields` 点名（§3.1；不是协议错误，规范把入参校验错误归为工具执行错误）。理由：evidence 和 baseCommit 由服务器算才不会错（附录 B.3 的"起点错误"）；时间由服务器给才不能倒填。Q6=A 已拍板采纳（第⑤项）。

**为什么 baseCommit 不收调用方的值**（异构评审提出"批准时主分支已移动，重算的 base 不是人看到的那个"）：`merge-base(headCommit, 主分支)` 是分叉点。主分支只往前走、没有合入这条分支的任何提交时，它不变；会变的只有"主分支合入了本分支的一部分"这类情形。这类情形用 `expectedBaseCommit` 核对兜住即可，不需要让调用方决定写入值。

**`activity` 对象**

| 字段 | 必填 | 规则 | 工作台从哪取 | 写成 |
|---|---|---|---|---|
| `agent` | ✔ | 已有模型元素 IRI，判定同 `prov:wasAssociatedWith`（§6） | AO `harness` 映射到模型里的代理元素（D5） | `prov:wasAssociatedWith` |
| `sessionRef` | ✔ | 不透明，1–200 个可见 ASCII 字符（`!`–`~`，不含空白与换行；它原样进提交的 `AISEP-Session` trailer），否则 `INVALID_ARGUMENT` | AO `session.id` | `aisep:sessionRef` |
| `branch` | — | 给了必须与顶层 `branch` 完全相同，否则 `INVALID_ARGUMENT` | — | `aisep:branch`（取顶层值，即分支短名，不含 `refs/heads/`，与 `pull_request.head.ref` 同形） |
| `startedAt` | ✔ | 严格 xsd:dateTime（同原型 `parse_xsd_datetime`） | AO 会话创建时间 | `prov:startedAtTime` |
| `endedAt` | — | 缺省 = 服务器当前时间（UTC）；开始不晚于结束 | — | `prov:endedAtTime` |
| `label` | — | 缺省 `"AI 活动：{branch}"@zh`；工作台建议传任务标题 | AO 任务标题 | `skos:prefLabel` |
| — | — | 顶层 `headCommit` | — | `aisep:headCommit` |
| — | — | **服务器算** merge-base(headCommit, mainRef)；多个 → `AMBIGUOUS_MERGE_BASE` | — | `aisep:baseCommit` |

**执行**（一次提交）

1. **分支头校验**（不论有没有 activity）：设 tip = `branch` 当前头。
   - headCommit 必须是 tip 的祖先（或等于 tip），否则 `STALE_HEAD`。
   - headCommit..tip 之间**逐个提交**检查，不看净差异（先加后删的净差异可能为空）。范围内有合并提交（`git rev-list --min-parents=2 headCommit..tip` 非空）→ 直接 `STALE_HEAD`，不去定义"与哪个父提交比"（R2-9：取 first-parent 会漏掉侧分支带进来的代码提交）。其余每个中间提交（恰有一个父提交）必须同时满足：(a) 恰好一个 `AISEP-Evidence` trailer，其值等于该提交新增的那条批准记录的 `aisep:evidence`（第三轮 A）；(b) 相对父提交**恰好新增一个文件**，不修改、不删除、不改名任何已有文件（含 `governance.ttl`；U2），新文件路径匹配 `models/<slug>/governance/[^/]+\.ttl`（只收 `.ttl`，不进子目录），文件模式为 `100644`（符号链接 `120000`、可执行 `100755` 都不算）（不限于本次调用的 `model`：同一分支先批准模型 A、再批准模型 B 时，A 的批准提交也要能过，R2-18）；(c) 该提交与其父提交的**源图差异**（复用 `model_diff` 的分组，§5.8，按 (b) 中那个模型计算）只有新增主语：**恰好一条** `aisep:ApprovalRecord`，另可带至多一个被它经 `aisep:activity` 引用的 `aisep:AgentActivity`，没有任何修改或删除（核对轮 6）。另直接解析 (b) 中的新文件本身（不靠并集图差异）：其中的主语只能是 (c) 中那条记录及其可选活动，每个主语的全部三元组都在该文件里，且文件名去掉 `.ttl` 等于记录 IRI 去掉 `{model}` 前缀的本地名（第四轮 R4-8：新文件复制一条已有记录、再加一条新记录，复制部分在图差异里消失）。新文件里有空白节点（作主语或宾语）或 RDF 1.2 三元组项 → 不是批准提交；空白节点无人引用、被共享或成环，使源图差异本身算不出（`DIFF_BNODE_UNSUPPORTED`，§5.8）时，同样判为不是批准提交，不抛异常。合并时校验在 PR 头、目标分支头、合并结果任一侧图差异算不出时都失败关闭：报一条 `check-error`，另对 `T..H` 中每个带 `AISEP-Evidence` trailer 的提交跑本判据，不合格的报 `not-approval-commit`（`aisep/mergecheck.py` 的 `_bnode_fallback`）；检查项 3、7 为记录的 evidence 提交另建的一侧算不出时，同样失败关闭，但只报一条 `check-error`，不跑逐提交判据。
   - 上面"无合并提交 + 每个提交满足 (a)(b)(c)"下称**批准提交判据**。合并时 CI 调用同一个函数（见下文"合并时校验"）。
   - **有效内容提交**（核对轮 4）：从某个提交沿第一个父提交回溯，跳过满足 (a)(b)(c) 的提交，得到的第一个提交。它是 mainRef（CI 中为 T）的祖先或等于它时，按"主线提交"处理。本步的"主线提交的批准"、合并时校验检查项 3、批准专用 PR 判定统一用它。理由：发布批准分支上的批准提交 A 不在主线上，但它只比 R 多一条记录；不这样算，对 A 补批 `GateArchitecture` 就绕过了 U4①。
   - 任何一条不满足 → `STALE_HEAD`，`details: {tip, offendingCommit, reason}`，工作台提示"分支有新提交，请刷新差异后再批"（Q3=A 已拍板）。
   - 只按文件路径判断不够：`governance/` 下的新文件里同样能写 `arch:Stakeholder` 等元素（governance 类元素本就写在这一带，§5.1 缺省文件表；例子里就有 `:chiefArchitect a arch:Stakeholder`），代理可以在 headCommit 之后加人，再拿这个人当 `approvedBy`。
   - 这样同一会话可以连过多个关口：第一次批准提交满足 (a)(b)(c)。
   - 这一步在无锁状态下先做一遍，是为了在跑 5 秒的 gate 之前尽早拒绝；**真正生效的是第 7 步锁内的复验和提交后核对**。第 1 步到第 7 步之间代理照样可以用自己的 `git commit` 提交（它不碰 `aisep-write.lock`），只做第 1 步会让批准提交叠在一个没人看过的代码提交上（R2-1、R2-13，评审实测）。
   - **主线提交的批准**（R2-15、U4①）：headCommit 的有效内容提交是 mainRef 的祖先或等于它（下称主线提交）时，**只允许 `gate = GateRelease`**，其他关口 → `INVALID_ARGUMENT`（`details.reason: "mainline-head-gate-not-release"`）。理由：非发布关口批准的是分支上待合入的改动；对主线上的旧提交补批，会把对旧内容的批准套到主线当前同 IRI 的元素上（第三轮 P）。反过来，`gate = GateRelease` 时 headCommit 本身必须是 mainRef 的祖先或等于它（不按有效内容提交放宽，evidence 就是被发布的 R），否则 `INVALID_ARGUMENT`（`details.reason: "release-head-not-on-main"`）。主线提交上带 `activity` → `INVALID_ARGUMENT`，`details.rejectedFields: ["activity"]`：此时 baseCommit 就是 headCommit，活动的差异为空；发布不是 AI 活动。
2. **evidence** = headCommit（§6.6 的 L1 规则天然满足）。
3. **gate**：在 headCommit 的快照（§3.3）上跑完整 gate：与 `model_gate`（§5.4）同一函数（`aisep/tools.py` 的 `gate_findings`）、同一范围，即不带 `model` 的整个仓库，含 headCommit 里全部 `models/*/views/*.layout.json` 的布局校验（规则 `layout-*`，ADR-032 第 6 款；布局文件按提交的树读，不看磁盘），与合并时校验对 evidence 跑的 gate（检查项 3）相同。`decision=Approved` 而 FAIL → `GATE_FAILED`，附违规（Q6=A，第②项）。`Rejected` 不要求 PASS。gate 摘要随结果返回，与同一提交上 `model_gate` 的 `result`、`summary` 相同（摘要不含 `seconds`）。ADR-019 2026-12-07 补记（批准第 3 步补布局校验）之前这一步不跑布局校验：布局校验报 Violation（如布局文件是符号链接、内容不是 JSON）而其余检查没有 Violation 时，`Approved` 照样落下记录、返回 gate PASS（合并时检查项 3 的 `evidence-gate-failed` 挡住合并）；其余检查已有 Violation 时，改前改后都是 `GATE_FAILED`。
4. **去重**：
   - 已有活动的 `(sessionRef, headCommit, branch)` 都相同 → 复用该活动，不新建；branch 不同则新建（否则活动的 `aisep:branch` 是旧分支，合并时检查项 4 拒绝；第四轮复查）。
   - 已有记录的 `(gate, decision, approvedBy, approves 集合, evidence)` 相同 → 不写、不提交，返回那条记录，`duplicate: true`。evidence 来自调用方给的 headCommit，所以"提交成功但响应丢失"后的重放能命中，不会写第二条。
5. **生成**：
   - 记录 IRI `{model}approval-{yyyymmddHHMMSS}-{slug}`（§3）；活动 IRI `{model}activity-{yyyymmddHHMMSS}-{headCommit 前 7 位}`（§3 新增行，Q6=A 第⑥项）；时间取 `prov:generatedAtTime` 的 UTC 年月日时分秒；重名加 `-2`。`-2` 只看得到本分支：两条分支对同一提交、同一关口批准时，跨分支不重名靠秒级时间；同一秒内并发仍会撞名，合并时 add/add 冲突，登记为残余风险（第四轮 R4-7，用户拍板只加秒级时间）。
   - `prov:generatedAtTime` = 服务器当前时间，UTC，`Z` 结尾（测试注入时钟）。
   - **新建一个记录文件**（U2）`models/<slug>/governance/<记录本地名>.ttl`，记录本地名即记录 IRI 去掉 `{model}` 前缀的部分（如 `approval-20261120093015-architecture-9c41e07.ttl`；重名加 `-2` 时文件名同步）。内容 = 标准前缀头 + 活动块（本次新建活动时）+ 记录块，记录用 `aisep:activity` 指向活动。`governance/` 目录不存在时先建。
   - 已有 `governance.ttl` 不动：其中的记录与人员不搬迁（IRI 不变），它仍是 `arch:Stakeholder` 等 governance 类元素的缺省写入文件（§5.1）。理由：两条分支各往 `governance.ttl` 末尾追加记录，合并必冲突；托管平台的服务端合并大概率不遵守 `.gitattributes` 的 `merge=union`（第三轮 git-1，平台事实见 [`docs/history/mcp-interface-records.md`](history/mcp-interface-records.md) 的「第三轮」）。每条记录一个新文件，两条分支各批准一次后都能干净合入（T43）。
6. **校验**：候选图跑 L0–L2，走 §5.1 的新违规判定；另外 `Ctx.approval_problems` 和 `activity_problems` 对新记录、新活动必须为空（G1：与推导用同一个函数）。不合法的记录不参与推导，写入一条注定被忽略的记录没有意义。
7. **Git 落地**（只碰一个路径）：
   - 用 `git worktree list --porcelain` 找 `branch` 检出在哪个 worktree（下称 W）。没有检出 → `BRANCH_NOT_CHECKED_OUT`（v1 不做无检出的底层提交：底层提交不跑钩子，"不跳过 pre-commit"就做不到）。
   - **校验 W**（§3.3）：`realpath(W)` 不在 `--allow-root` 之下 → `PATH_OUTSIDE_ROOT`；common dir 与 `repo` 不同 → `WORKTREE_NOT_FOUND`。否则服务器会对仓库外的目录、甚至另一个仓库执行 `git commit`。
   - **锁 W 的写锁**（§3.4 第 1 步），与 W 里代理的 `model_*` 写入互斥。
   - **加锁后的分支核对**：W 不能是 detached HEAD（→ `DETACHED_HEAD`）；W 的 `HEAD` 必须仍指向 `refs/heads/<branch>`，定位 W 到加锁之间 W 被切到别的分支 → `CONFLICT`（`details.reason: "worktree-switched"`，未写，可重试）。W 的模型文件集合（§3.3 统一口径）及其内容必须与 W 的 `HEAD` 完全一致（`git status --porcelain -- models/` 为空只是其必要条件），否则 `DIRTY_WORKTREE`（避免把别人的改动卷进来，也保证 pre-commit 的 gate 看到的模型就是"已提交 + 本次新建的记录文件"）。W 的文件集合列不全（目录权限不全等）→ 按 §3.3 回 `PARSE_FAILED`（`details.reason: "unlistable"`），不写记录、不提交；不当作干净，也不以 `DIRTY_WORKTREE` 报出部分文件。若与 `HEAD` 的差别恰好是 `governance/` 下一个未提交的新文件（未跟踪、只暂存，或 intent-to-add 登记：`git status --porcelain` 显示 ` A`；判定按磁盘文件与 `HEAD` 比较，三种都覆盖）、内容是一条批准记录（可含活动），`details.orphanApproval: true`，hint 给出恢复命令（`git rm --cached -q --ignore-unmatch -- <文件> && rm -- <文件>`；多半是上次调用在提交前被杀）。`DIRTY_WORKTREE` 的 `details.files` 按路径排序，列出内容与 `HEAD` 不同或只在一侧的模型文件，以及 `git diff --cached --name-only <HEAD> -- models/` 列出的暂存改动路径（不限 `.ttl`）。后一项照 git 的输出：两端都在 `models/` 下的暂存删除加新增被 git 认作重命名时（`diff.renames` 默认开着，且内容足够相似），只列新路径；旧路径是 `.ttl` 时，列不列只看前一项和下文读不了的情形：它不在 W 的模型文件集合里（如磁盘上删了，或成了被忽略的文件）、内容或种类与 `HEAD` 不同（两侧都是符号链接时只比种类，不比链接目标），或读不了时列出，否则不列（`diff.renames=false` 时两个都列）。除上面的记录文件情形和下面读不了的情形外，hint 为「先提交或清理 models/ 下的改动」。模型文件列出之后读时消失（`FileNotFoundError`），或读时出其他 `OSError`（如权限 000 的 `EACCES`、`EIO`），不当作与 `HEAD` 一致，同样回 `DIRTY_WORKTREE`：这些文件并进 `details.files`，另列在 `details.readErrors`，每项为 `{file, reason: "vanished"}` 或 `{file, reason: "unreadable", errno}`（`errno` 是错误码名，如 `"EACCES"`；异常不带错误码、或错误码没有对应名称时，是异常类名，如 `"OSError"`）；这时 hint 同时指向 `details.readErrors`（恢复权限或文件后重试）和 `details.files`（另有改动的也要先提交或清理），读不了的是上面那种未提交的记录文件时也不带 `orphanApproval`。列出的模型文件本身或任一级上级目录是符号链接，或文件能打开但不是普通文件（如 FIFO、目录），不算读不了：不进 `readErrors`；与 `HEAD` 上该路径的种类不同时（如 `HEAD` 上是普通文件，或该路径不在 `HEAD` 上）算作差别，进 `details.files`。不是普通文件、打开就出错的（如 socket，或权限 000 的 FIFO），按上面的读时 `OSError` 进 `readErrors`；顶替模型文件的目录列不出来时（如权限 000 或 0311），在列文件这一步就按上文回 `PARSE_FAILED`，走不到这里。
   - **锁内复验**：取 `git -C W rev-parse HEAD` 为 tip'，对它**重跑第 1 步的全部校验**（祖先、合并提交、逐提交 (a)(b)(c)、去重），记下 tip'。不过 → `STALE_HEAD`，不写。
   - 新建记录文件（经 §3.3 安全打开，`O_CREAT | O_EXCL`，目标已存在 → `CONFLICT`），记下所写内容的 sha256 → `git add --intent-to-add -- <记录文件>`（只登记路径、不暂存内容；未跟踪的新文件不先登记，`git commit --only` 会报 pathspec 不匹配，执行会话实测）。登记失败（如 `index.lock` 被占用）→ 已被别的提交带走则报 `CONFLICT`（taken，见下文"风险"），文件未被改动则删除它、报 `COMMIT_FAILED`（含 `index.lock` 时可重试），已被改动则保留、报 `CONFLICT`（不可重试，`details.fileKept`）→ `git commit` 前再比一次 sha256，不等 → 从 index 移除该路径（`git rm --cached -q -f --ignore-unmatch -- <记录文件>`）、保留文件、`CONFLICT`（不可重试，`details.fileKept`；`git rm --cached` 本身失败 → `COMMIT_FAILED`，`orphanApproval`，不可重试；文件已被别人删掉 → 移出 index 后现场已干净，`CONFLICT`，`details.reason: "file-deleted-before-commit"`，可重试，不带 `fileKept`）→ `git -c trailer.ifexists=add commit -q --only -m "aisep: <gate> <decision> <记录本地名>" --trailer "AISEP-Evidence: <evidence>" [--trailer "AISEP-Session: <sessionRef>"] -- models/<slug>/governance/<记录本地名>.ttl`（提交的是文件此刻的内容，钩子照常跑）。
   - **为什么用 intent-to-add**（提交 `6b2d340`，测试 `aisep-mcp/tests/test_record_approval_review.py` 的 `test_agent_commit_between_add_and_commit`）：intent-to-add 条目不进 `write-tree`，登记到提交之间代理在 W 里用普通的 `git add <自己的文件>` + `git commit`，不会把批准记录一起带走；之后按下文"提交后核对父提交"撤回本次提交、报 `STALE_HEAD`。普通 `git add` 会让记录进入暂存区，被代理的普通提交带走（26e7f7e 上实测）。
   - **风险**：intent-to-add 的路径算作已跟踪。登记到提交之间，代理执行任何按目录或"全部已跟踪文件"暂存、提交的命令，如 `git add -A`、`git add -u`、`git add .`、`git commit -a`、`git commit -- <目录>`，都会把这个尚未完成的记录文件一起提交进代理自己的提交（测试覆盖了 `commit-a` 一例）。服务器不回滚别人的提交：登记失败、提交前核对、提交失败（第 8 步）、提交后核对、落错分支的撤回这几处回滚之前，先看 W 的 `HEAD` 是否已跟踪该文件，是 → 不动 index 和文件，报 `CONFLICT`（`details.reason: "taken-by-other-commit"`，**不可重试**：带走它的提交还含代理的改动，要人判断；原样重试在第 1 步的无锁预检就报 `STALE_HEAD`：带走它的提交 C 不是批准提交，`headCommit..tip` 不再全是批准提交，走不到锁内复验，`aisep/approval.py` 的 `_stale`）。`details.takenByCommit` 为带走它的提交，hint 给出它的短 SHA；`details.commit` 只表示本次调用自己的批准提交 A，只在已有 A 时给出（提交后核对、落错分支的撤回两处）。代理侧的提交规范因此要求：有批准进行时，只按具体文件路径暂存和提交（同第 9 步）。
   - **不加 `--no-verify`**，pre-commit 的 gate 照常跑。作者身份取仓库自己的 git 配置，服务器不改。
   - **提交后核对父提交**：新提交记为 A。`A^` 必须等于 tip'。复验到 `git commit` 之间仍有毫秒级窗口，代理在此期间提交的 C 会让历史变成 tip'–C–A。不等时撤回本次提交：`git update-ref refs/heads/<branch> A^ A`（比较并交换，只在分支头仍是 A 时生效，C 原样保留）；从 index 移除记录文件（`git rm --cached -q -f --ignore-unmatch -- <记录文件>`），文件仍等于本次写入的 sha256 时删除它（不用 `git restore`）；然后报 `STALE_HEAD`（`details.reason: "concurrent-commit"`）。与第 8 步不同：文件被改动而保留时**仍报 `STALE_HEAD`**（`concurrent-commit`），不报 `CONFLICT`，但带 `details.fileKept: true` 和 `details.recover`，消息写明文件仍在；不清理的话下一次调用会报 `DIRTY_WORKTREE` + `orphanApproval`；`git rm --cached` 本身失败时也报 `STALE_HEAD`，但带 `details.orphanApproval: true` 和恢复命令。`update-ref` 的比较失败（A 之上又有新提交）→ 不再动分支，报 `CONFLICT`（不可重试），`details` 给出 A 和恢复提示，由人处理。不采用"临时 index + `commit-tree` + `update-ref` 原子提交"：它绕开仓库钩子，第一轮 #24 已否决。
   - **提交没落在 `branch` 顶端**（`aisep/approval.py` 的 `_landed`、`_misplaced`）：`git commit` 之后按提交内容（只新增这一个记录文件、blob 与所写内容一致）判断 `refs/heads/<branch>` 的头是不是本次提交。不是，多半是在上文"加锁后的分支核对"之后、`git commit` 之前 W 被切到了别的分支：按 SHA 找到本次提交，在**头恰好是它**的其他分支上用 `update-ref <ref> A^ A` 比较并交换撤回（从不动 `refs/heads/<branch>`），再按第 8 步移出 index、删除或保留文件，报 `CONFLICT`（`details.reason: "worktree-switched"`，`details.landedOn`）。本次提交不在任何分支头上（之上又被叠了提交，如 post-commit 钩子：`commit-stacked`；或找不到：`commit-not-found`）→ 不动 index 和文件，报 `CONFLICT`（不可重试）；落错的分支撤回失败、撤回后 `git rm --cached` 失败 → `CONFLICT`（不可重试）。各情形的 retryable 见 §7.2。
8. **回滚**：commit 失败（钩子拒绝、`index.lock` 被占用）→ 从 index 移除记录文件（`git rm --cached -q -f --ignore-unmatch -- <记录文件>`，`-f` 只动 index）；文件仍等于本次写入的 sha256 时删除它；不等（钩子或编辑器改过）→ 保留文件，返回 `CONFLICT`，**不可重试**（保留的文件会让原样重试先撞上第 7 步的 `DIRTY_WORKTREE`，§7.2）。凡保留文件的出口（第 7 步登记失败、提交前核对、提交后核对、落错分支的撤回，以及本步）`details` 一律带 `fileKept: true` 和 `recover`（人工清理命令），hint 写明文件被改过、未删除。W 的 `HEAD` 已跟踪该文件时不回滚（第 7 步"风险"）；`git rm --cached` 本身失败时文件留在 index 和磁盘上，报 `COMMIT_FAILED`（`details.orphanApproval: true`，不可重试）。**不用** `git restore`（会抹掉未知的外部改动）。只有记录已移出 index、文件已删除这一支报"已回滚"的 `COMMIT_FAILED`（输出含 `index.lock` 时可重试）。`details.output`（git 输出最后 50 行）只在有 git 输出可附的出口给出：第 7 步 `git add --intent-to-add` 失败的各出口（taken、kept、`COMMIT_FAILED`）和本步 `git commit` 失败的各出口（taken、`orphanApproval`、kept、已回滚）；第 7 步提交前核对、提交后核对、落错分支撤回这几处的出口（含其中的 kept 出口）不带 `output`。
9. **崩溃窗口如实写明**："新建记录文件"到"commit 结束"之间进程被杀，会留下一个未提交的记录文件。下一次调用在第 7 步以 `DIRTY_WORKTREE` + `orphanApproval` 报出来；pre-commit 不会拦它（记录本身合法），所以代理侧的提交规范要求只按具体文件路径暂存和提交（第 7 步"风险"）。改用临时 index + `commit-tree` 能消除这个窗口，但会绕开仓库钩子，v1 不取。
10. **批准之后再提交代码**（R2-13、U1、U3 已拍板）：第 1、7 步只管到本次提交为止，合并前的核对全部在下文"合并时校验"：
   - 之后分支上再有代码提交 → 合并时用同一判据拒绝，旧批准不会随合并进主线；
   - PR 修改了目标分支上已是 Approved 的元素，而本 PR 没有新增覆盖它的、结论为 Approved 的合法批准记录（关口不限，且须是该对象在合并结果中生效的那条；第四轮 R4-2、R4-3）→ 拒绝（U1，"改动已批准元素须重批"）；PR 删除了目标分支上已是 Approved 的元素 → 一律拒绝，提示改用 `owl:deprecated` + `dcterms:isReplacedBy` 退役（Q6④、§5.5"被批准过的元素删不掉，只能退役"；核对轮 1）；
   - PR 改写或删除了目标分支上已有的批准记录、AI 活动 → 拒绝（第三轮 E）；
   - CI 的结论可能对应旧的目标分支头：执行合并的人在合并前用同一脚本对**当前**目标分支头重算，不过不合（U3）。

**合并时校验**（R2-13 已拍板，与 Q3=A 合为一条规则；第三轮按 C–G、I、O、Q 与 U1、U3 收紧）

规则：批准记录的 evidence（有活动时就是活动的 headCommit）到所在分支头之间，只允许出现满足批准提交判据（第 1 步）的提交。记录时刻由第 1、7 步核对；合并进受保护分支前由 CI 再核对一次，判据相同、调用同一个函数。evidence 等于分支头是其特例（范围为空）。

CI 设为受保护分支的必需检查，PR 每次更新都跑；合并前由执行合并的人对当前目标分支头再跑一次（见下文"合并前重算"）。两处是同一个检查脚本。

**口径**（第三轮 F、G，写死）：

- PR 头 H = `pull_request.head.sha`（`refs/pull/N/head`），不用 `GITHUB_SHA`（那是测试合并提交）；目标分支头 T = 检查时远端 `refs/heads/<主分支>` 的当前值；合并结果 M = 在本次取得的 T 上本地 `git merge --no-ff --no-commit H` 的结果，CI 与合并前重算相同；合并冲突 → 判失败，提示先解决冲突。不用 `refs/pull/N/merge`：它可能基于旧的目标分支头生成，手动重跑 CI 也沿用旧的 `GITHUB_SHA`（第四轮 R4-10）。
- 完整克隆（`actions/checkout` 设 `fetch-depth: 0`）。任何 git 命令非零退出一律判失败，不得跳过；浅克隆下 `rev-list`、`merge-base` 出错同样判失败。
- "本 PR 新增"的主语 = H 的模型源图里有、T 的模型源图里没有的主语；PR 的提交范围 = `git rev-list H ^T`。两者都与 merge-base 个数无关，交叉合并产生多个 merge-base 时结论不变。
- "PR 带进来的模型差异" = M 相对 T 的源图差异（`model_diff` 分组，§5.8）。不用 T 与 H 直接比：主线在分叉后新增的内容会被误报为删除。
- "引入该记录的提交" = `git rev-list --reverse --topo-order H ^T` 中第一个在其树中含该记录主语的提交（核对轮 6）。逐条核对不过时，报出的 `offendingCommit` 就是它。
- **时间比较**（第四轮 G4-1）：凡比较 `prov:generatedAtTime`（检查项 2 的"更晚"、检查项 3 的未来时间、检查项 6 的生效记录、推导的"最近"与平局），一律先用 `parse_xsd_datetime` 归一化为 UTC 瞬间（不带时区的按 UTC）再比，不按字面串比；归一化后相同即为同时。
- **对象的比较范围**（核对轮 3；检查项 6、7 共用）：`approves` 中的对象是元素时，比较以它为主语的源图三元组；元素的批准不覆盖以它为端点的限定关系（与 §5.8 第 6 步"作宾语不算修改"一致），只改关系的端点不触发对端点元素的重批；要约束连接，按模型批准（第四轮 G4-4，用户拍板；残余见附录 C）。**特例：具体化算进它指向的规格**（Albert 2026-12-05 拍板「只给具体化开特例」，ADR-016 补记；按 ADR-019 第 2 款「AI 能绕过门禁」的例外修）：`aisep:Elaboration` 写明规格答的是哪条需求，与规格的名称、定义同等，所以每条具体化（含子类：合并检查按 T 与 M 加载的类闭包认，模块与模型文件里声明的都算）按 §5.8 第 6 步「具体化归目标规格」折进它的 `arch:target` 的签名。已批准的规格新增或删除一条具体化、具体化改了 `arch:source`、或具体化的 `arch:target` 从它改走，都算该规格被修改：检查项 6 要求同 PR 带覆盖该规格的 Approved 记录（只重批新的源需求不算），检查项 7 在 evidence 与 M 之间比同样的签名；具体化自己的标签等别的属性不算。其他限定关系（规格到验收标准的 `am4:Aggregation`、`am4:Association` 等）仍按 G4-4；是模型时，比较以模型 IRI 为主语的源图三元组（第四轮 R4-6：改模型名称、`arch:modelConformsToMetamodel` 也算修改）、该模型全部成员（`arch:inModel` 指向它的主语）以及以这些成员为端点的限定关系，成员不含 `aisep:ApprovalRecord`、`aisep:AgentActivity`（否则任何一条新批准都会让模型"被修改"）；是 ADR 时，比较 ADR 主语及以它为主语的三元组直接引用的 Option、Force 等节点（`ad:relatedConcept` 指向的模型元素不展开）。范围内任一三元组不同，该对象即按 modified 计。元素的 `arch:inView` 三元组计入视图、不计入元素（与 §5.8 第 6 步"成员谓词归宾语"一致）：只改已批准元素的视图从属（把它放进或移出某张视图）不算修改该元素，不触发重批；视图不可被批准，视图属于已批准模型时由模型的比较范围看到（第四轮复评 R3，Albert 2026-11-21 拍板，ADR-017；残余见附录 C）。

**普通 PR 不要求带批准记录**（第四轮 R4-1，2026-11-20 用户拍板，ADR-016）：未经批准的模型改动可以进主线，在主线上推导为 Proposed，由"待批准关口"列出（Q2=A）。下列检查项只管带进来的批准记录是否合法（1–4、7）、合并结果（5）与已批准内容被改动（6）。已知限制：按 U4①，主线提交只能批 `GateRelease`；主线上的 Proposed 元素要过其他关口，须从主线拉分支、先有一个非批准提交（可以是空提交，使有效内容提交不在主线上）再批；被批准对象与主线一致由检查项 7 保证，所以这一步只是形式门槛。登记附录 C。

**检查项**（所有 PR，不分批准专用与普通；任一不满足 → 拒绝合并，报出 `offendingCommit` 或对象 IRI）：

1. **已有治理记录不可改**（第三轮 E，ADR-009"批准只能新增"）：PR 带进来的模型差异里，T 上已有的 `aisep:ApprovalRecord`、`aisep:AgentActivity` 主语出现 modified 或 removed → 拒绝。删一条 Rejected 记录同样拒绝。
2. **查哪些记录**（第三轮 D）：本 PR 新增的**全部合法**批准记录（合法 = `approval_problems` 为空，与推导同一个函数，G1）。唯一豁免：同一 PR 内被一条"同关口、`approves` 为其超集、`prov:generatedAtTime` 更晚"的新记录取代的记录。不按"推导时是否被采用"挑，也不引用推导函数的 tie-break：approvalState 按对象取各关口中最新的一条，跨关口的新记录会让旧关口的记录"不被采用"，按采用与否挑会放过它。approvalState 的单值语义不变，跨关口覆盖的其余绕过由第 6 项（U1）兜住。
3. **逐条核对**（对第 2 项选出的每条记录）：
   - evidence 必须是 40 位十六进制 commit；`sha256:` 形式 → 拒绝（第三轮 C：它无法做 `evidence..H` 的祖先判断，不能经合并进受保护分支）。
   - `prov:generatedAtTime` 晚于检查执行时（CI 运行时，或合并前重算时）的当前 UTC 时间加 5 分钟 → 拒绝（第三轮 C，防倒填为"未来时间"抢占最新；核对轮 6）。不与提交的 committer 时间比：它由提交者本地设置，可以伪造。
   - `approves` 中每个 IRI 必须在 evidence 快照的源图中存在，否则拒绝（核对轮 2：先批准一个还不存在的 IRI、之后再创建它，会让新内容未经评审就显示为 Approved）。
   - `decision = Approved` 的记录：在 evidence 快照上跑 `model_gate`（与第 3 步同一函数 `gate_findings`、同一范围与快照口径 §3.3），FAIL → 拒绝，报出记录 IRI 与违规；Rejected 不查。同一 evidence 的结果可缓存（第四轮 R4-4：第 3 步只拦经 MCP 的写入，手写记录可以批准一个 gate 不通过的版本，主线随后修好无关违规，合并结果 gate 就通过了）。
   - evidence 必须是 H 的祖先；`evidence..H` 跑批准提交判据。范围只含分支这一侧的提交，不含合并时产生的合并提交本身。批准后把主分支合进本分支（含网页上的 Resolve conflicts，它把整个目标分支合进 PR 分支），范围里会出现合并提交，同样被拒，要求在新的提交上重新过关口：以合并后的提交为 evidence 的新记录按第 2 项取代旧记录后可以通过（合并提交不在新记录的 `evidence..H` 内；第四轮 G4-3）。
   - evidence 的有效内容提交（第 1 步）是 T 的祖先或等于 T（主线提交）→ 只能是 `GateRelease`、不带 `aisep:activity`（U4①；核对轮 4）。新增的 `GateRelease` 记录：evidence 必须是 T 的祖先或等于 T，且只能出现在批准专用 PR 里（第三轮 O）。
4. **新增活动核对**（第三轮 Q）：本 PR 新增的每条 `aisep:AgentActivity`，重算 `merge-base(aisep:headCommit, T)`（多个 → 拒绝）必须等于其 `aisep:baseCommit`，`aisep:branch` 必须等于 PR 源分支名（`pull_request.head.ref`）。只核对被第 2 项选出的记录经 `aisep:activity` 引用的活动；只被已取代记录引用的活动不重算 baseCommit，`aisep:branch` 仍须相等（第四轮 G4-6：批准后另一个 PR 把本分支的祖先提交合进主线，重算值会变，活动文件又不能改，只能在新提交上重批）。
5. **合并结果 gate**（U3）：在 M 上跑一次 `model_gate`，FAIL → 拒绝合并。批准期间主线可能前进，两边各自 PASS 不保证合并后 PASS。
6. **改动已批准元素须重批**（U1，普通 PR）：PR 带进来的模型差异里 removed 的元素若在 T 上推导为 Approved → 一律拒绝，不论有无覆盖记录，提示改用 `owl:deprecated` + `dcterms:isReplacedBy` 退役（Q6④、核对轮 1；第四轮 G4-2：原文把 removed 与 modified 并列，与第 10 步矛盾）。退役本身给元素加了三元组，按 modified 处理，同样须同 PR 内一条 Approved 覆盖记录；推导为 Superseded 时，生效记录仍按"各关口合法记录中时间最晚的一条"取（第四轮复查）。modified 的元素，若在 T 上推导的 approvalState = Approved，本 PR 必须有一条新增、且通过第 3 项逐条核对的合法批准记录覆盖它（`approves` 含它），否则拒绝。覆盖记录须为 `decision = Approved`，关口不限（approvalState 不分关口，§6.6）：Rejected 记录不算重批（第四轮 R4-2，用户拍板）。另在 M 上用推导同一函数（`derive_approval_state`）核对：该对象的生效记录（各关口合法记录中 `prov:generatedAtTime` 最晚、非歧义的一条）必须是这类覆盖记录之一，否则拒绝，须在分支头上重新批准、让新记录晚于 M 上已有的记录（第四轮 R4-3：防把新记录回填到旧批准之前，合并后旧批准仍生效）。在 T 上推导为 Approved、但 T 的源图里不存在的 IRI（预先批准），若本 PR 新增（added）它，同样须重批（核对轮 2）。模型、ADR 按上文"对象的比较范围"判定是否被修改（核对轮 3）。不改元模型，只在 CI 拦截。
7. **被批准内容与合并结果一致**（核对轮 5；所有 PR 共用，并入原批准专用 PR 的第三轮 I 规则）：第 2 项选出的每条记录，其 `approves` 中每个对象（按"对象的比较范围"展开）在 evidence 快照中与在 M 中的源图三元组必须相同，不同 → 拒绝，要求在新的提交上重新批准。后果：普通 PR 把主线合进分支后，合并前的批准因第 3 项失效，须以合并后的提交为 evidence 重批（第四轮 G4-3 更正原句"普通 PR 不能把主线合进分支"）；主线改了同一对象时，须基于新主线重开分支再批，或接受拒绝。
8. **治理记录不能是空白节点**（2026-11-22 取证疑点一）：PR 头 H 与合并结果 M 的模型源文件里，凡空白节点的 `rdf:type` 是 `aisep:ApprovalRecord`、`aisep:AgentActivity` 或其子类（子类按 M 上的模块与模型文件取闭包，同一文件里作子类的空白节点也算），本身就是这样的空白节点子类，或带这两类定义域的谓词（M 上声明 `rdfs:domain` 为这两类或其子类的谓词，至少含 `aisep:gate`、`aisep:decision`、`aisep:approvedBy`、`aisep:approves`、`aisep:evidence`、`aisep:activity`、`aisep:sessionRef`、`aisep:branch`、`aisep:baseCommit`、`aisep:headCommit`）→ 拒绝（`governance-blank-node`）。这里说的是被恰好一个三元组引用、不成环的空白节点；无人引用、被共享或成环的空白节点使图差异算不出，按第 1 步末尾的失败关闭报 `check-error`，不报本项原因码。理由：图差异把被引用的空白节点并进引用方的签名（§5.8），这样的记录不会被第 2 项选出，第 3、4 项都不执行，第 1 项也保护不到它。本项不依赖 gate：L1 另把空白节点的记录、活动，以及 `arch:inModel` 不指向 `arch:Model` 的记录、活动判为违规并让推导忽略它（元模型规范 §6.6、§6.7），第 5 项因此也会拒绝；两者各自成立。
9. **治理记录的类型只能写在 `models/` 下**（#105 评审）：合并结果 M 载入的模块或 vendor 文件里（即推导能看到的那些，连同模块清单 `aisep:toolingLoads` 列的工具区文件：它们不进领域查询库，本项另读工具区，失败关闭，ADR-030），凡给某个主语声明 `rdf:type` 为 `aisep:ApprovalRecord`、`aisep:AgentActivity` 或其子类 → 拒绝（`governance-type-outside-models`）。本项的子类闭包取领域区与工具区 `rdfs:subClassOf` 边的并集（链可以跨区），空白节点类（如 `a [ rdfs:subClassOf aisep:ApprovalRecord ]`）同样命中。理由：推导在全部图的并集上认类型，第 1–4 项只读 `models/` 下的源图，类型写在模块或 vendor 里的记录不会被第 2 项选出，第 1、3、4 项都不执行。第 1–4 项识别记录与活动时，类按 T 与 M 上下文（模块、vendor、模型文件）的 `rdfs:subClassOf*` 闭包取，与推导同口径（#105）。本项不依赖 gate：模型文件不能给元模型术语加三元组的 R1 规则另会让第 5 项拒绝；两者各自成立。
10. **已有记录的批准人不能改类型或删除**（PR #132 评审 N1，Albert 2026-11-26 同意）：目标分支 T 的模型源文件里被任一 `aisep:approvedBy` 引用的 IRI，若在 M 的模型源文件里不再作主语出现 → 拒绝（`governance-approver-removed`）；仍在、但推导判定它能否当批准人的结论（`rdf:type` 连同这些类沿 `rdfs:subClassOf` 的全部祖先：是 `arch:Stakeholder` 且不是 `aisep:AIAgent`；模型源文件、模块与 vendor 里写的都算）与 T 上不同 → 拒绝（`governance-approver-retyped`），例如改成 `aisep:AIAgent`、去掉 `arch:Stakeholder`、在模块里给它加类型 `aisep:AIAgent`、给它的类加父类 `aisep:AIAgent`。不改变这一结论的类型改动不拒，例如追加一个合法子类型、在模块里给 `arch:Stakeholder` 加无害的父类（#136 评审）。理由：这类改动让引用它的已有记录变为不合法，推导不再认它，已有的 Rejected 可能因此失效、状态变成 Approved；它不改记录本身，第 1 项管不到。改标签等不动类型的改动、新增干系人和新增记录都不受影响。本项不依赖 gate：第 5 项另会因记录不合法而拒绝；两者各自成立。本项属于 ADR-019 第 2 款治理加固冻结的例外，经 Albert 2026-11-26 同意（见 ADR-024 补记）。
11. **在用的模型根不许删改**（ADR-036）：T 上有模型在用的根，在合并结果里被删掉或改掉（包括给在用默认根的模型登记新根）→ 拒绝（`model-root-changed`）；「在用」指 T 的 `models/<slug>/` 下有 `.ttl`，或有 `arch:inModel` 指向它。新增没用过的根放行。与 gate 结论无关，合并后核验也跑。
12. **PR 头的树形**（ADR-019 2026-12-07 补记，畸形树）：先于其余各项，对 PR 头 H 跑 §3.3 的树形检查（与快照同一函数 `gitio.check_tree_shape`、同一范围：`models/`、`modules/`、`vendor/` 里的树查名字、重名与顺序，根树查顺序与这三个名字是否重复），有 §3.3 所列的畸形树 → 拒绝（`malformed-tree`，`offendingCommit` 是 H，报文带 §3.3 的 `problem` 与路径），不再建合并结果、不跑其余各项，命令行 `classification` 为 `null`。H 的树对象读不出（缺失、不是树、不合 git 的树格式）时记 `git-error`，同样不跑其余各项（改前 `git merge` 读不了它时也是 `git-error`）。不靠 `git merge` 把畸形项规范化：`git merge --no-commit` 之后 `write-tree` 对本次合并没改动的目录沿用 index 的 cache-tree，目标分支上已有的畸形子树原样留在合并结果里（改前实测：先合一个只带畸形 `modules/` 子树、模型不动的 PR，再合一个只把模型改坏的 PR，两次都退出码 0，合并后核验的合并提交与 squash 两种新头也都放行）。合并后核验在比对父提交之前，对 H 与新的主线头 M' 都跑这一项（父提交等于 [T, H] 时改前直接放行）。evidence 提交不另跑这一项：`decision = Approved` 的记录在第 3 项读 evidence 的快照，畸形时记 `evidence-gate-failed`；Rejected 记录的 evidence 不读快照，不查。目标分支 T、合并结果 M 的快照遇到畸形树记 `check-error`（§3.3）。完全同名的重复项也归本项（`problem: "duplicate-name"`）：`git merge` 写出的合并结果只留其中一项，其余各项看不到它，改前只在 PR 头里的重复项 mergecheck 与合并后核验都放行（实测，§3.3）。

**合并前重算**（U3）

不开"要求分支最新"，不用合并队列（仓库属于个人账号，GitHub 合并队列只对组织名下的仓库开放；仓库现为公开仓库，ADR-020 第 4 款）。不开"要求分支最新"时，目标分支前进不会让必需检查自动重跑，CI 的通过结论可能只对旧的 T 成立。所以：执行合并的人（按 AGENTS.md「分支与合并」第 2 条，目前由协调会话代合并）在 `gh pr merge` 之前，先 fetch，取当前 `refs/heads/<主分支>` 为 T，用同一个检查脚本重跑上面全部检查项（含合并结果 gate），不过不合。脚本已实现（`aisep/mergecheck.py`，附录 D）；重算、复核目标分支、合并后核验的具体命令写在 AGENTS.md 合并条款（ADR-017）。残余风险：绕过脚本直接点网页合并按钮时，合并结果 gate 可能只对旧主线有效（§9 附录 C）。

重算与合并之间没有原子绑定（第四轮 R4-11）：平台的合并接口只能锁 PR 头（`gh pr merge --match-head-commit H`），锁不了目标分支头，重算通过后、合并执行前目标分支仍可能前进。按以下流程把窗口压到最小，余下的登记为残余风险（§9 附录 C）：① 合并串行，同一时刻只有一个执行合并的会话；② 合并命令带 `--match-head-commit H`，执行前再 `git ls-remote` 一次目标分支，不等于重算用的 T 就重来；③ 合并后核验：取新的主线头 M'，先对 H 与 M' 跑检查项 12（树形），再确认其第一父等于 T、第二父等于 H；不等则对 M' 重跑合并结果 gate 与检查项 6、7、8、9、11（第 8、9 项只扫 M'），不过就立即开 revert PR 并报告。

**批准专用 PR**（R2-15，防死循环；第三轮 B、U4② 收紧）

批准分支的 PR 若也要求先过关口，就会再产生一条批准、再开一个 PR。CI 先判定，以下全部满足 → 批准专用 PR：

1. 范围 `git rev-list H ^T` 非空，且整段满足批准提交判据（无合并提交；每个提交满足第 1 步的 (a)(b)(c)）；
2. 至少一条新增 `aisep:ApprovalRecord`；
3. 每个新增的 `aisep:AgentActivity` 都被本 PR 新增的某条记录经 `aisep:activity` 引用（只含活动的提交不算）；
4. evidence 为主线提交（按有效内容提交判定，第 1 步）的新增记录只能是 `GateRelease`、不带活动（U4①；核对轮 4）。

批准专用 PR **只免"再过 AISEP 关口"**：上面"合并时校验"的全部检查项、合并前重算和下文的发布标签检查照跑。第三轮 I（只能批准与主线当前内容一致的版本，内容已变须重新选 R）已并入检查项 7：批准专用 PR 的 M 只比 T 多记录文件，"evidence 快照与 M 一致"即被批准对象在 `evidence..T` 之间未被修改或删除（核对轮 5）。不满足判定条件的按普通 PR 处理。判定由 CI 执行，负例见 T39。

批准专用 PR 按 ADR-021 第 1 款合并：协调会话机械核对它只含一个从被批准提交拉出的合法批准提交、`mergecheck` 通过后即合并，不需要独立评审（原为「仍须人工 PR 批准」，U4②）。信任模型同 §4：判据只验证提交的形状，不验证批准是否真由工作台和真人做出；有写权限的人或代理照样能手写一个合法形状的批准提交，机械上没有人拦。批准是否出自批准人本人，靠流程约定（`AGENTS.md`「分支与合并」：AI 不得以 Albert 的名义新增批准记录）与事后提醒。当前不引入签名或托管平台审批证明（第三轮 A 部分接受）；签名方案已备，触发条件见 #218。

**发布关口**（R2-15 已拍板：短命批准分支 + PR，受保护分支不开例外；第三轮 J、K、L、N 修订）

1. 人在关口页选定**被发布的那个主线提交** R（mainRef 上的某个提交，不一定是最新）。工作台（或会话脚本，见第 5 步）从 R 拉分支并检出：`git worktree add -b approval/release-{R 前 7 位}-{yyyymmddHHMMSS} <目录> R`（时间取 UTC，第三轮 L），目录在 `--allow-root` 之下；同名分支已存在 → `worktree add` 失败，报错由人处理。**必须从 R 拉**：从主线最新提交拉时，R 之后的主线提交落在 R..分支头之间，第 1 步报 `STALE_HEAD`；绕过 MCP 造出来的分支也会被合并时校验拒绝。
2. 调 `record_approval`：`gate: GateRelease`，`branch` = 该批准分支，`headCommit` = R，不带 `activity`。分支上只有这一个批准提交，evidence = R。合并时校验对它同样适用：R..分支头只有这一个批准提交。
3. **只有 `decision = Approved` 才打标签**（第三轮 J）：工作台（或会话脚本）给 R 打 `release/{yyyymmdd}-{R 前 7 位}`（批准日期，UTC；也可另用版本号 `release/v…`）。同名标签已存在：剥离到 commit 后指向 R → 幂等复用，不重建；指向别的提交 → 报错由人处理（第三轮 L）。`Rejected` 不得创建 release 标签。推送分支（和新建的标签），开 PR。PR 按批准专用 PR 处理（ADR-021 第 1 款：机械核对通过后合并，不需要独立评审），合并后删分支。PR 关闭未合并时不自动删标签：遗留的 release 标签由人清理，登记为残余风险（§9 附录 C；核对轮 7 取消第三轮 K 的"自动删除"）。标签是对外的发布指针；R 的可达性由主线保证（R 是主线提交），不靠标签防 GC（第三轮 N）。
4. **发布标签检查**（CI，合并前重算同跑）：PR 新增的每条 `decision = Approved` 的 `GateRelease` 记录，远端都要有一个名字合规（`release/{yyyymmdd}-{evidence 前 7 位}` 或 `release/v…`）、**剥离到 commit 后**等于其 evidence 的标签（取 `git ls-remote` 的 `^{}` 行，或 `git rev-parse <tag>^{commit}`；附注标签直接比较标签对象 sha 会误判），否则失败。`Rejected` 记录不要求标签。标签可被移动、删除：`release/*` 应以 tag ruleset 禁止删除与移动（private 仓库需 GitHub Pro 及以上），未配置时为残余风险（§9 附录 C）。不采纳"合并后由可信流程原子创建标签"：要新增一套机制（第三轮 K 部分接受）。
5. MCP 只做第 2 步的一次提交；拉分支、打标签、推送、开 PR 由工作台或会话脚本做，MCP 不推送、不打标签、不开 PR。工作台模型现行做法（ADR `workbench:adrReleaseStepsBySessionScript`，2026-11-25）：工作台前端不做 git 写操作，这几步由会话经 `$PY -P tools/pyrun.py aisep.release prepare|publish` 调用 `aisep/release.py` 完成；R 取 prepare 时 origin/main 的最新提交，分支在进入关口页前拉好（第 1 步「人选定 R」由此收窄为只能发布最新提交，关口页比对钉住的头与 origin/main 最新提交）；prepare 拉分支前、publish 打标签前都先在 R 上跑发布前检查（`tools/lifecycle.py` 的 release-check，docs/lifecycle.md 第 8 节；prepare 要给 `--release`），有缺口就停；publish 打标签前还对分支头跑与合并时相同的 `mergecheck.merge_check`；脚本只在记录 `decision = Approved` 且 evidence 等于 R 时打标签，批准记录仍只由人在关口页做出。

**输出**

```jsonc
{ "approval": { "iri": "…/approval-20261120093015-architecture-9c41e07", "file": "models/procurement/governance/approval-20261120093015-architecture-9c41e07.ttl" },
  "activity": { "iri": "…/activity-20261120093015-9c41e07", "reused": false },
  "evidence": "40hex", "baseCommit": "40hex", "commit": "新提交 sha", "branch": "feat/x",
  "duplicate": false,
  "gate": { "result": "PASS", "summary": { … } },
  "derivedApprovalState": [ { "iri": "…/quoteApproval", "before": "Proposed", "after": "Approved" } ],
  "findings": [] }
```

`derivedApprovalState`：在新提交上推导一次，**只描述 `branch` 上的状态**，供关口页显示"本次批准生效"。主分支要等合并后才变；工作台"待批准关口"不用它改写主分支那一行（§2）。

**错误**：`MODEL_NOT_FOUND`、`GATE_UNKNOWN`、`APPROVER_NOT_ALLOWED`、`AGENT_NOT_ALLOWED`、`ELEMENT_NOT_FOUND`（approves 目标在 headCommit 上不存在）、`INVALID_ARGUMENT`、`REF_NOT_FOUND`、`STALE_HEAD`、`STALE_BASE`、`AMBIGUOUS_MERGE_BASE`、`NO_MERGE_BASE`、`INVALID_DATETIME`、`ACTIVITY_TIME_ORDER`、`GATE_FAILED`、`WRITE_REJECTED`、`BRANCH_NOT_CHECKED_OUT`、`WORKTREE_NOT_FOUND`、`PATH_OUTSIDE_ROOT`、`DETACHED_HEAD`、`DIRTY_WORKTREE`（第 7 步：`details.files`；有模型文件读不了或读时消失时另带 `details.readErrors`）、`PARSE_FAILED`（第 3 步：headCommit 的快照里有只差大小写或 Unicode 规范化（或完全同名）的路径，`details.reason: "path-collision"`，或路径含运行时 Unicode 数据未分配的字符，`details.reason: "path-unassigned-code-point"`，或有 §3.3 所列的畸形树，`details.reason: "malformed-tree"`，Approved、Rejected 都不落记录，§3.3；例外：名字为空的树项、读不出的树对象（缺失、不是树、不合 git 的树格式）若在第 1 步 `git diff-tree` 比对的范围里（headCommit 与它的第一父提交不同的那些树，以及第 1 步沿第一父提交跳过批准提交时比对的各对），那一步先失败，经 MCP 回 `INTERNAL`（与改前相同）；由更早的提交带进、headCommit 没动的，到第 3 步读快照时才被拒，这三个目录里名字为空的回上面的 `malformed-tree`（改前 `INTERNAL`），读不出的树对象回 `INTERNAL`；都不落记录；第 7 步：W 的文件集合列不全，§3.3）、`CONFLICT`、`COMMIT_FAILED`、`LOCKED`、`MODULES_NOT_IN_REF`。

### 5.10 `model_set_labels`（规范内新增，§8.3 已列）

用户在另一会话拍板加入（2026-11-20），合并时并入，原草案名 `model.set_labels`。规范 §3"slug 一经创建不改：改名只改标签"的唯一写入口：只改名称、英文名和定义，不动 IRI、类型和关系。改类型仍是"不在本版"（§1）。

**输入**

| 字段 | 必填 | 说明 |
|---|---|---|
| `iri` | ✔ | 元素、关系或视图的 IRI（完整 IRI 或 `slug:local`，§5.0） |
| `prefLabel` | — | 新的 `skos:prefLabel "…"@zh`，替换现有的全部 `@zh` 名称；不接受空串（LabelShape 要求恰好一个 `@zh` 名称） |
| `altLabel` | — | 新的 `skos:altLabel "…"@en`，替换现有的全部 `@en` 别名；传 `null` 表示删除 |
| `definition` | — | 新的 `skos:definition "…"@zh`，替换现有的 `@zh` 定义；传 `null` 表示删除 |
| `dryRun` | — | §5.1 |

- 字段名与标签约束都与 `model_add_element` 一致（§5.2）。三个字段至少给一个，否则 `INVALID_ARGUMENT`；未给出的字段保持不变。别的语言的标签不动。
- 不接受 `file`：改的是主语已有的三元组，位置由现有文件决定。被替换的三元组在哪个文件，新值就写回哪个文件；要新增一个原来没有的属性（如第一次加定义）时，写进该主语 `rdf:type` 三元组所在的文件。

**前置检查**
- `iri` 是本仓库某个模型的成员 → 否则 `ELEMENT_NOT_FOUND`（`details.candidates` 同 §5.7）。
- 目标是 `aisep:ApprovalRecord` 或 `aisep:AgentActivity` → `PROTECTED_RESOURCE`：批准历史只追加不修改，改结论要写一条更晚的记录（§6.6、R3）。目标是 `aisep:ActionType` 同样 `PROTECTED_RESOURCE`（动作定义只在 `catalog.ttl` 里改，ADR-026 补记 2026-11-27）。
- 要改的三元组在别的模型目录里 → `PROTECTED_RESOURCE`（写入方不改别人的模型，同 §5.5 第 4 步）。

**执行**：走 §5.1 第 1–10 步。文本编辑用 §5.1 的主语块词法器，只重写含被替换三元组的那几个块；第 6 步的图等价断言照常生效。

**幂等**：给出的值与现有值完全相同 → 成功，`changed: false`，文件不变。

**输出**：`{ iri, changed, before: {prefLabel, altLabel, definition}, after: {prefLabel, altLabel, definition}, filesChanged: [{path, sha256Before, sha256After}], findings, preexistingViolations }`。`findings` 里每条带 `preexisting`（§5.1 第 5 步）。

**错误**：`ELEMENT_NOT_FOUND`、`PROTECTED_RESOURCE`、`INVALID_ARGUMENT`、`WRITE_REJECTED`、`PARSE_FAILED`、`EDIT_UNSAFE`、`NOT_A_WORKTREE`、`LOCKED`、`CONFLICT`。

**校验层**：候选图 L0–L2。会用到的规则：LabelShape（`modules/aisep-core/shapes.ttl` 第 73 行，恰好一个 `@zh` 名称）、G7 闭世界谓词（`l1_closed_predicates`）。

**对 diff 的影响**：改名后 `model_diff` 报该元素 `modified`，`changedPredicates` 只含被改的标签谓词（T15 已覆盖"只改 prefLabel"）。

### 5.11 `model_branches`（工作台入口，规范外）

2026-11-21 加入（L7）。工作台首页「待批准关口」区据此列出有模型改动的分支，整行链接到该分支的关口页。只返回 Git 事实，不算差异、不跑 gate；进度阶段由工作台自己推导。实现在 `aisep/branches.py`，契约测试 `aisep-mcp/tests/test_l7_model_branches.py`。

**输入**：只有通用的 `repo`（§5.0）。主分支取服务器的 `--main-branch`，按 §3.3 的规则解析（先远端跟踪分支）。

**输出**：`{ branches: [{branch, head, remoteHead, unpushed, mergedIntoMain, hasModelChanges}], main: {ref, commit} }`。`branches` 是全部本地分支（`refs/heads/*`），按名字排序，主分支自己也在里面；工作台自己筛选。

| 字段 | 说明 |
|---|---|
| `branch` | 本地分支短名（不带 `refs/heads/`），与 `governance_record_approval` 的 `branch` 入参同一写法 |
| `head` | 本地分支头，40 位十六进制 |
| `remoteHead` | `refs/remotes/origin/<branch>` 的提交；没有这个远端跟踪分支时为 `null` |
| `unpushed` | 本地分支头不是 `remoteHead` 的祖先（本地有远端没有的提交）时为 `true`；没有远端跟踪分支也算 `true` |
| `mergedIntoMain` | 本地分支头是主分支（`main.commit`）的祖先 |
| `hasModelChanges` | 从主分支与分支头的 merge-base 到分支头，改动了 `models/` 下的 `.ttl`（`diff-tree`，不认改名）；两者没有共同祖先时看分支头是否含 `models/` 下的 `.ttl`。已合入的分支通常为 `false` |
| `main` | 解析出的主分支：`ref` 为完整引用名，`commit` 为其提交 |

**只读、离线**：只用 plumbing 命令（`for-each-ref`、`merge-base`、`diff-tree`、`ls-tree`），不改工作区、索引和引用，**不 fetch**。远端跟踪分支是上次 fetch 留下的样子；要看远端最新状态，由调用方先 fetch。分支 worktree 里未提交的改动不算（看 `model_diff` 的 worktree 模式）。

**错误**：`NOT_A_GIT_REPO`、`PATH_OUTSIDE_ROOT`、`REF_NOT_FOUND`（找不到主分支）。

### 5.12 `model_set_attributes`（规范内新增，§8.3 已列）

Albert 2026-11-25 放行动作机制阶段 A，本工具随之加入：新增为独立工具，不改 `model_set_labels` 的契约，多值谓词按整体替换（这几点是调研报告的推荐，Albert 尚未逐条复核）。改已存在元素、关系或视图的非标签属性（如 `aisep:priority`、`aisep:gherkin`、`aisep:path`）的写入口，是 `model_set_labels` 模式的平移。不动 IRI、类型、所属模型和关系端点；改类型仍是"不在本版"（§1）。用法与组合见 `docs/actions.md`。

**输入**

| 字段 | 必填 | 说明 |
|---|---|---|
| `iri` | ✔ | 元素或关系的 IRI（完整 IRI 或 `slug:local`，§5.0） |
| `set` | 条件 | `[{predicate, value: {iri} \| {value, datatype?, lang?}}]`，`value` 的形状与 `model_add_element` 的 `attributes` 相同（§5.2）。**按谓词整体替换**：写入后，该主语在这个谓词上的值恰好是 `set` 里这个谓词的那几项。多值谓词把每个值各写一项、`predicate` 相同；重复的项只算一次 |
| `unset` | 条件 | `[predicate]`，删除该主语在这个谓词上的全部值 |
| `dryRun` | — | §5.1 |

- `set`、`unset` 至少给一个且不能都为空，否则 `INVALID_ARGUMENT`。同一个谓词同时出现在 `set` 和 `unset` 里 → `INVALID_ARGUMENT`。没有出现的谓词保持不变。
- **不接受的谓词**（出现在 `set` 或 `unset` 里 → `INVALID_ARGUMENT`，`details.rejectedFields` 为所在字段）：`rdf:type`、`arch:inModel`、`arch:source`、`arch:target`，以及 `skos:prefLabel`、`skos:altLabel`、`skos:definition`（这三个走 `model_set_labels`，那里有语言与长度约束）；还有 `arch:inView`：视图成员关系的增删归视图（§5.8 第 6 步"成员谓词归宾语"），用 `model_update_view_members`（§5.19）。
- **视点 `arch:viewConformsToViewpoint`**（ADR-032 第 4 款，P2）：主语不是视图（`arch:View` 的实例）而 `set`、`unset` 涉及它 → `INVALID_ARGUMENT`（`rejectedFields` 为所在字段）。主语是视图时：`set` 的值须是可写视点（同 §5.18 的白名单，否则 `INVALID_ARGUMENT`，`details.allowed` 给出全部候选；`c4vp:` 不是内置前缀，文件里没声明时用完整 IRI）；视图须恰好一个 `arch:inModel`（否则 `WRITE_REJECTED`，`details.viewProblems` 的 `rule` 为 `view-in-model`，每次硬判；这一判在下面「前置检查」的模型成员校验之前，所以 0 个 `arch:inModel` 也报 `WRITE_REJECTED`，不报 `ELEMENT_NOT_FOUND`）；然后按改后的视点对全部现有成员做 §5.1 第 5 步的视图成员级判定，记法问题的实例键含视点，所以改视点后不符的成员都算新增 → `WRITE_REJECTED`。`unset` 视点或 `set` 两个视点由现有 L1「view must declare exactly one arch:viewConformsToViewpoint」报 `WRITE_REJECTED`，不另加规则。只改视图的其他谓词（如 `skos:note`）不跑视图判定。动作的 `BasicSetAttributes` 步骤走同一计划函数，`model_apply_action` 合并各步计划时把视图检查一并带上。
- **其余谓词合不合法不另写白名单**，由候选图上的 L1 规则判定，与 `model_add_element` 的 `attributes` 同一口径：闭世界不允许的谓词（G7）、手写的 `arch:approvalState`（§6.6）都表现为新增违规 → `WRITE_REJECTED`。
- 不合法的 IRI、语言标签或值，以及违反 §5.2 `attributes` 那五条值形状规则（控制字符、`lang` 与 `datatype` 同给、空 `lang`、空 `datatype`、`_:` 空白节点名）→ `INVALID_ARGUMENT`。没有声明过的前缀不在此列：`x:y` 按 `slug:local` 展开（§5.0），得到的谓词没有声明，结果是 `WRITE_REJECTED`。
- `value.value` 给 JSON 数或布尔值时与 §5.2 的 `attributes` 一样，写成 `xsd:integer`、`xsd:double`、`xsd:boolean` 字面量。字符串里的换行与回车（U+000D）转义后写入，读回来逐字相同。
- 不接受 `file`：值没有变的三元组留在原处；新值写进被替换的三元组所在的文件，被替换的值分布在多个文件里时，写进其中第一个文件（按仓库相对路径的字符串顺序排在最前的那个）；这个谓词原来没有被替换的值时，写进该主语 `rdf:type` 三元组所在的文件。

**前置检查**
- 目标是 `arch:Model` → `PROTECTED_RESOURCE`（模型本身不经写工具修改，同 §5.5）。
- `iri` 是本仓库某个模型的成员 → 否则 `ELEMENT_NOT_FOUND`（`details.candidates` 同 §5.7）。
- 目标是 `aisep:ApprovalRecord` 或 `aisep:AgentActivity` → `PROTECTED_RESOURCE`：批准历史只追加不修改（§6.6、R3）。目标是 `aisep:ActionType` 同样 `PROTECTED_RESOURCE`（ADR-026 补记 2026-11-27）。
- 该主语的三元组有一部分在别的模型目录里 → `PROTECTED_RESOURCE`（写入方不改别人的模型，同 §5.10）。

参数错误先于目标检查报出。

**执行**：走 §5.1 第 1–10 步。文本编辑用 §5.1 的主语块词法器，只重写含被替换三元组的语句，或（新增一个原来没有的谓词时）该主语 `rdf:type` 所在的语句；第 6 步的图等价断言照常生效。被替换的值挂着空白节点、或语句不能安全改写 → `EDIT_UNSAFE`，不写。新写入的谓词、IRI 或数据类型在目标文件里没有对应前缀时写成完整 IRI，不往文件头加 `@prefix`。

**幂等**：每个给出的谓词的现有值集合都与要求的相同（`unset` 的谓词本来就没有值）→ 成功，`changed: false`，文件不变。

**输出**：`{ iri, changed, before, after, filesChanged: [{path, sha256Before, sha256After}], findings, preexistingViolations }`；改视图的视点时另有 `preexistingViewProblems`（§5.19）。`before`、`after` 以谓词的完整 IRI 为键，值是该谓词写入前、写入后的全部值，每个值的形状同输入的 `value`（IRI 展开为完整 IRI；`xsd:string` 的字面量不带 `datatype`），按固定顺序排列。只列 `set`、`unset` 里出现的谓词。`findings` 里每条带 `preexisting`（§5.1 第 5 步）。

**错误**：`ELEMENT_NOT_FOUND`、`PROTECTED_RESOURCE`、`INVALID_ARGUMENT`、`WRITE_REJECTED`、`PARSE_FAILED`、`EDIT_UNSAFE`、`NOT_A_WORKTREE`、`LOCKED`、`CONFLICT`。

**校验层**：候选图 L0–L2。

**对已批准元素**：写工具不拦，`gate` 照常 PASS；把关在合并，`mergecheck` 按图差异报 `unapproved-change-to-approved`（§5.9 的合并判据不因本工具改变）。

**对 diff 的影响**：`model_diff` 报该元素 `modified`，`changedPredicates` 只含值有变化的谓词。

### 5.13 `model_list_actions`（动作目录，规范内新增，§8.3 已列）

出处：Albert 2026-11-25 确认动作机制走「薄封装」方向，2026-11-26 放行阶段 C 时改选：动作定义建进元模型（新模块 `modules/ext-actions/`，参照 Palantir Foundry 的 Action type，只建定义、不建执行记录），目录从 RDF 读。本节与 §5.14 随之加入。字段名、错误码名、词汇细节是实现时的取舍，Albert 没有逐条定过。用法见 `docs/actions.md`「动作目录」一节。

**动作是什么**：现有写工具的具名组合，写成元模型里的 `aisep:ActionType` 个体，放在扩展模块 `modules/ext-actions/` 的 `catalog.ttl`（词汇在 `onto.ttl`，L3 形状 EA1–EA11 在 `shapes.ttl`）。`onto.ttl` 与 `catalog.ttl` 列在模块清单的 `aisep:toolingLoads` 里，属于工具区（ADR-030）：`gate` 在本模块那一轮 L3 用 `shapes.ttl` 校验它们，但它们不进领域查询库，`model_query` 查不到动作，要列动作用本工具；模型文件也不能引用工具区术语（L1 `tooling-term-in-model`，元模型规范 §6.9）。动作有 IRI（形如 `aisep:Action<名>`），调用时用短 id（`dcterms:identifier`）。动作个体不是模型元素：不在 `arch:Element` 之下，没有 `arch:inModel`，也没有批准状态。动作是**推荐通道**，不是唯一通道：逐个调写工具、直接编辑 `.ttl` 照旧允许，`gate` 与合并核对不知道改动是否经动作做的。动作不产生审批项，不在模型里留执行记录；`model_apply_action` 的每次调用（含 `dryRun` 与被拒）由服务端调用日志记一行（§3.6，ADR-031），那不是模型对象；`workbench` 画像可用只读工具 `model_call_log` 读取（§5.17）。

**两个工具的形状是固定的**：目录增删改动作，`tools/list` 都不变（参数 schema 由本工具返回，不进 `inputSchema`）。

**输入**：无（`inputSchema` 为空对象）。读服务器所服务工作区（`--repo`，缺省为当前目录）里的 `modules/ext-actions/catalog.ttl`。§5.14 执行时读的是同一份目录，不随调用的 `repo` 切换，所以列出的与执行的总是同一份定义。

**输出**：`{ catalogVersion, operations, actions: [...] }`。`catalogVersion` 是模块清单的 `owl:versionInfo`。`operations` 是执行器认识的基本动作对应的写工具，固定为 `model_add_element`、`model_add_relationship`、`model_remove`、`model_set_attributes`、`model_set_labels`（按名称排序；用的是 §5.2、§5.3、§5.5、§5.12、§5.10 的计划函数）。`actions` 按动作 IRI 排序，每项：

- 有效的定义：`{ id, iri, title, description, version, valid: true, params, iriParams, destructive, requiresPlanDigest, guards: [{id, hint}], steps: [{id, op}], definitionDigest }`。`params` 是由 `sh:parameter` 推出的 JSON Schema（`type: object`、`additionalProperties: false`，每个参数都是字符串，没标 `sh:optional true` 的进 `required`）；`iriParams` 列出带 `sh:nodeKind sh:IRI` 的参数；`steps[].op` 是该步基本动作对应的写工具名；`destructive` 与 `requiresPlanDigest` 都由执行器按「含删除步骤」推导，目录里没有能改低它的字段；`definitionDigest` 见下，计入 §5.14 的 `planDigest`。
- 无效的定义：`{ id, iri, valid: false, problems: [中文原因…] }`（取不到唯一的字符串 id 时 `id` 为 `null`，空白节点的动作 `iri` 为 `null`）。每条原因以规则号开头（EA*、X*）。一条定义坏了只影响它自己：执行器逐条校验，单条校验里的任何异常只把这一条判无效；其他动作照常列出、照常可执行，两个工具都不因此报 `INTERNAL`。

目录每次调用都从磁盘重读，不缓存。`catalog.ttl` 不是合法 Turtle → `PARSE_FAILED`（`details.file` 点名文件；这时 `gate`、pre-commit 同样失败）。`modules/ext-actions/` 不存在（很老的检出）→ `actions: []`，不报错。

**定义的写法**（`catalog.ttl`，前缀 `ap:` = `https://aisep.example/ont/ext-actions#`，参数键在这里，不声明为属性）：

| 部分 | 写法 | 规则 |
|---|---|---|
| 动作 | `aisep:Action<名> a aisep:ActionType` | IRI 形如 `aisep:Action<驼峰名>`；只带本表所列的谓词（`rdf:type` 与下面各行），不写 `rdfs:subClassOf` 等其他三元组（EA1，形状封闭）；`rdf:type` 只能是 `aisep:ActionType`，不另带领域类型（EA11） |
| id | `dcterms:identifier` | 恰好一个，`^[a-z][a-z0-9-]{0,63}` 且到此为止（不放过结尾换行），目录内唯一（重复的都判无效）（EA2、X9） |
| 标题、说明 | `skos:prefLabel`@zh 恰好一个、`skos:definition`@zh 至多一个 | EA3；列表输出里叫 `title`、`description` |
| 版本 | `owl:versionInfo` | 恰好一个，形如 `1.0.0`（EA4）；历史靠 Git |
| 参数 | `sh:parameter [ sh:path ap:<名> ; sh:datatype xsd:string 或 sh:nodeKind sh:IRI ; sh:optional true? ; sh:description "…"@zh? ]` | 参数名 = `sh:path` 的本地名（SHACL 的约定），本动作内唯一；只认这几个键（EA8、X7）。IRI 参数只接受完整 IRI，且在 `<模型根><模型>/<本地名>` 之下（默认根 `https://aisep.example/model/`，ADR-036）（本地名限 `[A-Za-z0-9._~%-]`），不接受 `slug:local` 短写 |
| 前置检查 | `aisep:guard [ a sh:SPARQLAskValidator ; dcterms:identifier "…" ; sh:ask "ASK { … }" ; sh:message "…"@zh ]` | `sh:ask` 是只读 SPARQL ASK 正文（不带 `PREFIX`，前缀由执行器补；不许 `SERVICE`），**结果为 true 即通过**（SHACL 原义）；查询里写作 `$名` 的本动作参数被预绑定（SHACL-SPARQL 的约定），预绑定的变量须出现在图模式里（只出现在 `FILTER` 或 `FILTER NOT EXISTS { … }` 里都不行，例如 `ASK { FILTER(isLiteral($label)) }` 判无效；要写成 `$x a ?type . FILTER NOT EXISTS { … }`）；加载时用哑值试跑一次，跑不了即判无效（EA9、X8）。`sh:message` 是中文修法，列表与错误里叫 `hint` |
| 步骤 | `aisep:steps ( <步骤> … )`，每步 `[ a aisep:ActionStep ; dcterms:identifier "…" ; aisep:invokes <基本动作> ; aisep:binding … ]` | 非空的良构 `rdf:List`，按表的顺序执行；步骤 id 本动作内唯一；基本动作只能是 `aisep:BasicAddElement`、`aisep:BasicAddRelationship`、`aisep:BasicSetLabels`、`aisep:BasicSetAttributes`、`aisep:BasicRemove` 之一（EA5、EA6、X2、X3） |
| 绑定 | `aisep:binding [ aisep:argument "<入参名>" ; <取值来源> ; aisep:attributePredicate <谓词>? ]` | 取值来源恰好一个：`aisep:constant <IRI 或字面量>`、`aisep:fromParameter ap:<名>`（本动作的参数）、`aisep:fromStep <前面某步>`（取该步产出的 IRI，删除步骤不产出）、`aisep:modelOf ap:<名>`（该 IRI 参数所指成员的 `arch:inModel`）（EA7、X4、X5） |

入参名与必填入参同对应写工具的参数（删除步骤只有 `iri`，执行器固定按级联规划；`model_set_attributes` 的 `set`、`unset` 至少绑定一项）。标量入参每个名字至多一个绑定；`attributes`、`set` 每项一个绑定，须带 `aisep:attributePredicate`，值是字面量还是 IRI 由参数类型或常量本身推出；`unset` 每项是 `aisep:constant <谓词 IRI>`。列表项按（谓词，值）排序后交给写工具，与书写顺序无关。可选参数没给时，引用它的标量入参或列表项省略（X3）。

所有嵌套节点（表节点、步骤、绑定、参数、guard）都须是空白节点，一个空白节点只能属于一个动作（X10）。**`definitionDigest`** = sha256（从动作 IRI 出发、沿宾语里的空白节点展开得到的三元组，空白节点按 RDF 规范化，N-Triples 行排序）。IRI 宾语不展开，所以改 `onto.ttl` 里基本动作的标签不会让 `planDigest` 失效；定义本身的任何改动（包括只改标题或说明）都会。

**加载校验同时拒绝「两步作用于同一个目标」的定义**（X6，判 `valid: false`，原因写进 `problems`），因为这类动作重放会被拒（§5.14「幂等」）：改已有资源的步骤（`BasicSetLabels`、`BasicSetAttributes`、`BasicRemove`）的 `iri` 取自本动作前一步的产出（`aisep:fromStep`）；两个这类步骤的 `iri` 取自同一个参数或同一个常量；删除步骤的 `iri` 与某个 `BasicAddRelationship` 步骤的 `source` 或 `target` 取自同一个参数或常量（级联会删掉那条新关系）。这一校验只看绑定本身：两个**不同**参数在调用时被填成同一个 IRI、`add_element` 的 slug 恰好等于同一动作里被删的 IRI，取决于调用时的值，加载时判不出来。X6 只由执行器判，`gate` 不知道它；仓库里的目录靠 CI 的 pytest（「仓库目录每条定义都有效」）挡在合并前。

`gate` 的 L3 用 `shapes.ttl` 判 EA1–EA11（SHACL Core 能说的结构）；执行器每次读目录都自己再判一遍同样的结构（X1，它不能假定 `gate` 跑过），再加 SHACL Core 说不了的 X2–X10。EA10 管模型文件：动作词汇（`aisep:steps`、`aisep:binding`、`aisep:argument` 等）写在模型元素上会在 L3 报 EA10。

**校验层**：无（只读目录，不读模型）。

**错误**：`INVALID_ARGUMENT`（多传了参数）、`PARSE_FAILED`（`catalog.ttl` 不能解析），以及定位工作区的 `NOT_A_GIT_REPO`、`PATH_OUTSIDE_ROOT`。

### 5.14 `model_apply_action`（执行一个动作，规范内新增，§8.3 已列）

出处同 §5.13。

**输入**

| 字段 | 必填 | 说明 |
|---|---|---|
| `action` | ✔ | 动作 id（`dcterms:identifier` 的短 id，不是 IRI） |
| `params` | — | 对象，按该动作的 `params` schema 校验；缺省为 `{}` |
| `dryRun` | — | §5.1 |
| `planDigest` | — | 上次 `dryRun` 返回的计划哈希。含删除步骤的动作实际执行时必填；其他动作给了也核对 |
| `repo` | — | §3.3 |

**执行顺序**

1. 读目录：与 §5.13 同一份，即服务器所服务工作区（`--repo`）的 `modules/ext-actions/catalog.ttl`，**不是** `repo` 所指工作区里的那份；`repo` 只决定写哪个工作区的模型。未合并分支的 worktree 里改了目录，不经 PR 合进所服务的检出就不生效（ADR-026 补记 2026-11-27）。没有这个动作 → `INVALID_ARGUMENT`（`details.available` 列出可用的 id）；定义无效 → `INVALID_ARGUMENT`（`details.problems`）。
2. 按 `params` schema 校验参数，再校验 IRI 参数（`iriParams`）的形状；不合规 → `INVALID_ARGUMENT`，`details.rejectedFields` 形如 `params.<名>`。参数只作为预绑定的项进入 guard 查询，不拼进查询文本。
3. 进入一次 §5.1 写入（加锁、读工作区、基线）。依次跑各步的计划函数；后一步在前一步结果的内存叠加上规划，与第二次工具调用看到的相同。中间结果只检查能否解析，不能 → `EDIT_UNSAFE`。步骤自己的拒绝原样抛出（`ELEMENT_NOT_FOUND`、`IRI_EXISTS`、`UNKNOWN_TYPE`、`PROTECTED_RESOURCE`、`REFERENCED` 等），`details.step` 标出是哪一步。可选参数没给时，引用它的入参或列表项省略；某步的必填入参因此缺失 → `INVALID_ARGUMENT`。
4. **判重放**：各步合并后的计划在当前工作区上无变化（每一步都无变化，或各步改动相互抵消、每个文件合并后的文本与工作区逐字节相同）→ 成功，`changed: false`，不重写文件，**不跑 guard**。只有部分文件相互抵消时，这些文件不计入改动。
5. **跑 guard**：每条 guard 的 ASK 结果为 false 即失败 → `PRECONDITION_FAILED`，零写入，`hint` 是第一条失败 guard 的修法（`sh:message`），`details.failedGuards: [{id, hint}]`。IRI 参数预绑定为 IRI，字符串参数预绑定为普通字面量。guard 与 `aisep:modelOf` 都看动作开始时的工作区，不看前面步骤的产出。guard 只看领域区（模型、构建图与领域元模型），看不到工具区的动作定义（ADR-030）。查询用到的可选参数没给时这条 guard 跳过。每条 guard 在 §5.6 的同一种无网络子进程里执行，限时 10 秒（同 `model_query` 的缺省 `timeoutMs`）：超时 → `QUERY_TIMEOUT`，零写入，`retryable: false`（guard 写法有问题，例如笛卡尔积，原样重试没有用，要改 `catalog.ttl`），`details: {action, guard}`；尝试联网 → `QUERY_NOT_READONLY`；子进程建立不了 → `INTERNAL`。
6. 算 `planDigest` = sha256（动作 id、`definitionDigest`、`params`、计划触及的每个文件改前与改后的 sha256）。带了 `planDigest` 而不等 → `PLAN_STALE`（相关模型文件、动作定义或参数在 `dryRun` 之后变了；定义的任何改动，包括只改标题或说明，都会让旧哈希失效）。含删除步骤、不是 `dryRun`、也没带 `planDigest` → `PLAN_REQUIRED`。这两种错误的 `details` 带 `planDigest`、`steps`、`files`，含删除步骤时另带 `cascade` 和 `impact`。它们在候选图判定之前抛出，所以不含 L0–L2 结论。
7. 把各步合并后的计划交回 §5.1 第 5–10 步：图等价断言、候选图 L0–L2 判定（只拒新增违规）、落盘。**一次动作就是一次写入**：工作区内全有或全无，不 `git add`、不提交。

**只判最终候选图，比逐步调用宽**：逐个调写工具时每一步的中间状态都要过 L0–L2；动作只把合并后的候选图判一次。中间状态有违规、最终合法的组合，动作能过，逐步调用不能。动作层不另写合法性判断：guard 只是提示，不是不变式，直接编辑或逐步调用不受它约束，`gate` 也不知道它。

**破坏性动作（含删除步骤，即 `aisep:BasicRemove`）**：删除步骤固定按级联规划（同 `model_remove` 带 `cascade: true`），有阻塞引用仍是 `REFERENCED`。必须两段式：先 `dryRun: true` 取 `planDigest`，再带它执行。`dryRun` 的返回附 `cascade`（级联闭包，`[{step, target, delete, detach, blockers}]`）和 `impact`（依赖闭包摘要：对每个删除目标跑 `model_impact`，`mode: depends`、`depth: 3`，最多 50 项，`[{focus, mode, depth, count, truncated, invalidModel, items}]`；`model_impact` 报错时该项为 `{focus, error}`）；`PLAN_REQUIRED`、`PLAN_STALE`、`REFERENCED` 的 `details` 也附 `impact`。**影响摘要只是提示**：它不计入 `planDigest`，在写入锁之外另读一次工作区，与计划不是同一份快照。`planDigest` 只保证执行的就是看过的那份计划，不代表批准；人的把关仍在关口。

**幂等（重放边界）**：重放判定是「合并后的计划在当前工作区上无变化」（第 4 步，按文件逐字节比较），所以同参数重放返回 `changed: false` 对各步互不覆盖的动作成立，对各步改动在最终文本上相互抵消的动作也成立。同一动作里先删后加同一 IRI、加元素后再改它这类组合，首次执行正常，重放会被拒（`PLAN_STALE`、`PLAN_REQUIRED` 或 `IRI_EXISTS`）。§5.13 的加载校验（X6）把能从定义上判出的这类组合判为无效，目录里不会出现。判不出的只有两类，都取决于调用时的值：调用方把两个**不同**参数填成同一个 IRI；`add_element` 的 `slug` 恰好等于同一动作里被删的 IRI。这两类首次执行的结果与依次调用写工具相同。重放时，合并后的文本与工作区逐字节相同（例如几步先后改同一 IRI 的名称，后一步覆盖前一步）就返回 `changed: false`，不重写文件；否则（例如涉及新增元素或删除步骤）重放可能被拒（`IRI_EXISTS`、`PLAN_STALE`、`PLAN_REQUIRED` 之一），零写入，不保证返回 `changed: false`。破坏性动作重放沿用 `model_remove` 的约定：目标已不在且带了 `planDigest` → `changed: false`，删除步骤的结果里 `alreadyAbsent: true`（此时不核对哈希的值）；不带 → `ELEMENT_NOT_FOUND`。

**输出**：在 §5.1 的通用字段（`changed`、`dryRun`、`filesChanged`、`findings`、`preexistingViolations`）之上：`action`（短 id）、`actionIri`（动作的 IRI）、`definitionDigest`、`destructive`、`steps: [{id, op, changed, result}]`（`op` 是写工具名；`result` 是对应写工具的结果：`iri`/`file`/`turtle`，改名称是 `iri`/`before`/`after`，改属性同 §5.12，删除步骤是 `target`/`plan`/`alreadyAbsent`）、`iris: {步骤 id: 产出的 IRI}`、`planDigest`（重放时回显入参）；含删除步骤时另有 `cascade`，`dryRun` 且有变化时另有 `impact`。

**参数里的特殊字符**：`}`、`>`、`;`、引号等只会得到 `INVALID_ARGUMENT` 或正常的 guard 结论，不会改变查询含义。字符串参数不另加限制，交给步骤对应写工具原有的检查；例如 `register-acceptance-criterion` 的 `gherkin` 经 `model_add_element` 的 `attributes` 写入，值里含回车（U+000D）时与直接调 `model_add_element` 一样返回 `EDIT_UNSAFE`，不写。

**错误**：`INVALID_ARGUMENT`、`PRECONDITION_FAILED`、`PLAN_REQUIRED`、`PLAN_STALE`、`QUERY_TIMEOUT`（guard 超时，不可重试），步骤对应写工具的全部错误（见 §5.2、§5.3、§5.5、§5.10、§5.12），以及 §5.1 的 `WRITE_REJECTED`、`PARSE_FAILED`、`EDIT_UNSAFE`、`NOT_A_WORKTREE`、`LOCKED`、`CONFLICT`。

**校验层**：候选图 L0–L2（只判最终状态）。

### 5.15 `model_list_views`（列视图，规范外）

2026-11-27 加入：工作台要先「能看视图」。**只读**（视图语义写见 §5.18、§5.19）。实现在 `aisep/views.py`，契约测试 `aisep-mcp/tests/test_views.py`。

视图有两种，出图规则都是 `tools/aisep.py diagram` 的（没有布局文件时 ELK 自动布局；ArchiMate、C4 声明视图可以有布局文件，见 §5.16「布局」）：**声明视图**是模型里的 `arch:Diagram`（成员经 `arch:inView`）；**投影**由出图器从模型里选元素：ArchiMate 视点按 vendor `archimate4_viewpoints.ttl` 的 `arch:includesConcept`（元素的断言类型或其 ArchiMate 类型的祖先在其中即入图；特化即 am4 以外、最近的语言模块祖先是 am4 类的类，如 `aisep:Specification` ⊑ `am4:Requirement`、模型自定的 am4 子类，按 ArchiMate 语言定制的惯例沿用父类记法，在名字上方或连线上加「«特化名»」（中文 `skos:prefLabel`，没有就用本地名；名字长时可按宽度折成几行，元素框里见 `aisep/diagram.py` 的 `label_lines`，连线上见 `line_label_forms`），`data-type` 仍是父类，另带 `data-specialization`；对齐到 am4 的别的记法的类如 `bpmn:Process` 不算），C4 视点按 `aisep/diagram_c4.py` 的四个（系统上下文、容器、组件、部署），各有一个范围；BPMN 每个 `bpmn:Process` 一张（`aisep/diagram_bpmn.py`，`docs/specs/bpmn-view.md`）；UML 类图每个模型一张（`aisep/diagram_uml.py`，`docs/specs/uml-class-diagram.md`）；DDD 每个模型一张上下文映射图、每个拥有聚合的限界上下文一张聚合图（`aisep/diagram_ddd.py`，`docs/specs/ddd-views.md`）。2026-11-27 第二次扩充加入 BPMN、UML、DDD。2026-12-04 起 ArchiMate 视点认特化：特化元素随其 am4 父类进入视点（如现有模型里的 `aisep:AcceptanceCriterion` ⊑ `am4:Requirement`、`aisep:Deployable` ⊑ `am4:Artifact`），相关投影的 `elementCount`、`relationshipCount` 随之变大；原有元素、它们之间的关系与声明视图都不变，由 `tests/acceptance/test_diagram_specialization.py` 的 `existing_case` 逐视点守护。

**输入**：`model`（可选，口径同 §5.0；不给就列全仓）、`repo`、`ref`（§5.0）。

**输出**：`{ models: [{model, slug, label, views, projections}], source }`，`models` 按模型 IRI 排序。

| 字段 | 说明 |
|---|---|
| `views[]` | 声明视图，按 IRI 排序：`{iri, label, notation: "archimate"\|"c4"\|"uml", viewpoint, viewpointLabel, memberCount, render: {view}}`。`viewpoint` 是 `arch:viewConformsToViewpoint`（多个取排序第一个，没有为 `null`）；视点是 `c4vp:` 下的就是 C4 视图，`umlvp:` 下的就是 UML 视图（首批只能画 `umlvp:ClassDiagram`，`viewpointLabel` 为「UML 类图」；别的 `umlvp:` 视图照样列出，出图时报 `INVALID_ARGUMENT`）。`memberCount` 是 `arch:inView` 指向它、且属于本模型的主语个数（元素与关系都算），不是画出来的个数 |
| `projections[]` | 本模型里至少能画出一个元素的视点投影：先 ArchiMate（按视点名），再 C4（系统上下文、容器、组件、部署，同类按范围）。ArchiMate 项 `{notation: "archimate", viewpoint: <视点本地名>, label, elementCount, relationshipCount, render: {viewpoint, model}}`；C4 项 `{notation: "c4", viewpoint, label, scope, scopeLabel, elementCount, relationshipCount, render: {c4viewpoint, of[, model]}}`；之后依次是 BPMN、UML、DDD：BPMN 项 `{notation: "bpmn", viewpoint: "Process", label: "BPMN 流程", scope: <流程 IRI>, scopeLabel, elementCount: <流程节点数>, relationshipCount: <顺序流数>, render: {process}}`（按流程 IRI 排序）；UML 项 `{notation: "uml", viewpoint: "ClassDiagram", label: "UML 类图", elementCount: <类元数>, relationshipCount, render: {umldiagram, model}}`；DDD 项先上下文映射图 `{notation: "ddd", viewpoint: "ContextMap", label: "上下文映射图", elementCount, relationshipCount, render: {dddviewpoint: "ContextMap", model}}`，再按限界上下文 IRI 排序的聚合图 `{notation: "ddd", viewpoint: "AggregateDiagram", label: "聚合图", scope, scopeLabel, elementCount, relationshipCount, render: {dddviewpoint: "AggregateDiagram", of}}`。DDD 的计数与 CLI 的 `SUMMARY` 相同（`aisep/diagram_ddd.py` 的 `counts`：元素不含限界上下文外框，关系含画在上下文里的归属） |
| `render` | 原样传给 `model_render_view` 就能画出这一项；`elementCount`、`relationshipCount` 与那次出图的结果相同（同一个选择函数算的） |

BPMN 流程的选择被出图器拒绝时（标签含 XML 1.0 不能承载的字符、本地名不是 bpmn-js 能读入的 id、id 重名等），这个流程不列，`tools/aisep.py diagram --process` 会说明原因；其余记法在选择阶段不核对文本，列出后出图时才报 `text-not-xml`（§5.16）。

C4 范围：每个内部软件系统（`c4:SoftwareSystem`，不含外部系统）一张系统上下文图；含容器的软件系统一张容器图；含组件的容器一张组件图；每个部署环境（`structurizr:environment`）一张部署图，`render` 带 `model`（同名环境可能在几个模型里）。环境名不是「字母开头、只含字母数字 `_` `-`」的不列（出图器把它拼进查询文本，§5.16）。

**错误**：`INVALID_ARGUMENT`、`MODEL_NOT_FOUND`、`PARSE_FAILED`（有模型文件解析失败，`details.files`、`details.findings`；不带 `ref` 时工作区文件集合列不全，`details.reason: "unlistable"`，§3.3；带 `ref` 时提交里有只差大小写或 Unicode 规范化（或完全同名）的路径，`details.reason: "path-collision"`，或路径含运行时 Unicode 数据未分配的字符，`details.reason: "path-unassigned-code-point"`，或有 §3.3 所列的畸形树，`details.reason: "malformed-tree"`，§3.3），以及定位的 `NOT_A_GIT_REPO`、`PATH_OUTSIDE_ROOT`、`REF_NOT_FOUND`、`MODULES_NOT_IN_REF`。

**校验层**：只要求 L0 能解析；L1–L4 的违规不影响看图。

### 5.16 `model_render_view`（画一个视图，规范外）

出处同 §5.15。**只读**（视图语义写见 §5.18、§5.19）。

**输入**：六选一（下表七种形式，`dddviewpoint` 有两种），外加可选的 `repo`、`ref`（§5.0）。不是这些组合之一 → `INVALID_ARGUMENT`（`details.rejectedFields` 点名多给或缺的字段）。不用 `oneOf` 写进 `inputSchema`：部分客户端不接受顶层组合关键字，组合由服务器校验。

| 形式 | 字段 | 说明 |
|---|---|---|
| 声明视图 | `view` | 视图 IRI 或 `slug:local`（至多 2048 字符，`of`、`process` 同）；视点是 `c4vp:` 下的按 C4 画，`umlvp:` 下的按 UML 画（只支持 `umlvp:ClassDiagram`，别的 `INVALID_ARGUMENT`，同 CLI），否则按 ArchiMate 画。不接受 `model`、`of` |
| ArchiMate 视点投影 | `viewpoint` + `model` | `viewpoint` 是视点本地名（如 `LayeredViewpoint`，`^[A-Za-z][A-Za-z0-9_-]*$`）；没有这个视点 → `INVALID_ARGUMENT`，`details.candidates` 列出全部视点名 |
| C4 视点投影 | `c4viewpoint` + `of`（+ `model`） | `c4viewpoint` ∈ `SystemContext`、`ContainerDiagram`、`ComponentDiagram`、`C4Deployment`。前三个的 `of` 是软件系统或容器的 IRI（模型由它决定，不接受 `model`）；`C4Deployment` 的 `of` 是环境名（同上的纯名字规则），`model` 可选，用来区分同名环境 |
| UML 类图投影 | `umldiagram` + `model` | `umldiagram` ∈ `ClassDiagram`（首批只有这一种）；画模型里全部类元，同 `diagram --uml ClassDiagram --model` |
| DDD 上下文映射图 | `dddviewpoint: "ContextMap"` + `model` | 不接受 `of`；模型里没有限界上下文 → `INVALID_ARGUMENT` |
| DDD 聚合图 | `dddviewpoint: "AggregateDiagram"` + `of` | `of` 是限界上下文的 IRI（模型由它决定，不接受 `model`）；不是限界上下文、或它不拥有聚合 → `INVALID_ARGUMENT` |
| BPMN 流程 | `process` | `bpmn:Process` 的 IRI 或 `slug:local`，同 `diagram --process`；不接受 `model`、`of`；不是 `bpmn:Process`、本地名不能作 id 等 → `INVALID_ARGUMENT` |

**输出**：`{ format, svg | content, hits?, origin?, layout?, title, notation, elementCount, relationshipCount, warnings, source }`（`hits` 只在 `format` 为 `"svg"` 时有，见下文「命中框」；`origin` 只在 ArchiMate、C4 的结果里有，`layout` 只在能有布局文件的声明视图里有，见下文「布局」）。`format` 为 `"svg"` 时图在 `svg` 字段（第一版就有的字段，ArchiMate、C4 照旧，UML、DDD 同样）；BPMN 流程的 `format` 为 `"bpmn-xml"`，图是 BPMN 2.0 XML（语义部分 + BPMNDI 坐标），在 `content` 字段，没有 `svg` 字段（`docs/specs/bpmn-view.md`：交给 bpmn-js 等标准查看器显示）。旧客户端只读 `svg` 的，对原有三种入口不受影响。但它请求 BPMN 流程（`process`）时读不到图：结果里没有 `svg` 字段，须先看 `format`，为 `"bpmn-xml"` 时改读 `content`。`notation` ∈ `archimate`、`c4`、`uml`、`ddd`、`bpmn`。BPMN 的 `title` 是流程标签（没有标签时为本地名），`elementCount` 是流程节点数、`relationshipCount` 是顺序流数。视图里至少有一个元素时，`svg` / `content` 与 `tools/aisep.py diagram` 对同一输入写出的文件逐字节相同（每种入口都如此，`aisep-mcp/tests/test_views.py` 逐一核对）；同一模型（声明视图还包括同一布局文件）两次调用逐字节相同。视图或范围属于几个模型（`arch:inModel` 不止一个）时，两边都取模型 IRI 排序后的第一个。除 BPMN 外，`elementCount` 是画出的元素个数（C4 不含边界与部署节点这类外框），`relationshipCount` 是画出的连线数。`warnings` 是出图器的提示（如「在视图里但另一端不在，不画」；原文为英文），视图里一个元素都没有时加一条「视图里没有元素」，仍返回只有标题与图例的 SVG；这时 CLI 不写文件、报 `[Violation]`（退出码 1），两边在这一种情况下不同，所以上面的逐字节相同限于有元素时。`content[0].text` 只放一句摘要，不放 SVG。

**命中框 `hits`**（2026-11-29 加入，ADR-032 P1a 出口⑦）：`format` 为 `"svg"` 时另有 `hits`，给把 SVG 放进 `<img>`、拿不到 SVG 内部 DOM 的客户端判断点中了哪个元素。每项 `{iri, kind, x, y, width, height}`：SVG 里每个同时带 `data-iri` 和 `data-box` 的图形各一项，`iri` 是完整模型 IRI，`kind` 取它的 `data-kind`（`element`、`boundary`、`deployment-node`、`package`、`aggregate` 等），坐标是 SVG 用户坐标（与根元素 `viewBox` 同一坐标系，原点在左上，渲染器的 `viewBox` 都从 `0 0` 开始、宽高与 `width`、`height` 相同）。按绘制顺序排列，后面的画在上面：外框（边界、部署节点、包、聚合）先于框里的元素，客户端取**最后一个**包含点击点的项。连线（`relationship`）、连线标签、UML 的属性行没有框，不在 `hits` 里。`hits` 由服务端解析刚画出的 SVG 得到，不改 SVG 本身，所以「与 CLI 逐字节相同」不受影响。`format` 为 `"bpmn-xml"` 时没有 `hits`（bpmn-js 自己有元素注册表）。

**布局**（ADR-032 第 6 款、第 9 款②，P3）：ArchiMate、C4 **声明视图**按布局文件 `models/<slug>/views/<主干>.layout.json`（格式见规范 §4「布局」）出图；图是（模型，可选布局文件）的纯函数，CLI `diagram --view` 读同一文件，仍逐字节相同。没有布局文件时与原来一样由 ELK 排布。

- `origin: {x, y}`：图坐标（布局文件的坐标）原点在 SVG 里的位置，布局坐标 = 命中框坐标 − `origin`。ArchiMate、C4 的 SVG 结果（含投影）都有。内容会压进保留区（ArchiMate 左侧层带标签列、C4 标题）时整张图平移，平移量加进 `origin`，存的坐标不变。
- `layout: {path, etag, source}`：`etag` 是布局文件原始字节的 sha256（工作区模式是磁盘字节，`ref` 模式是该提交里的 blob），没有文件为 `"absent"`，不是模式 100644 的普通文件（如符号链接）为 `"unsafe"`，不读内容（指向仓库外的链接也一样，两种模式同口径；`ref` 模式只有 `modules/`、`vendor/` 里指向快照外、经过 `models/` 里链接、或要经过按 git 树顺序排在它前面的成环链接的链接仍让整次读取被拒，回 `PATH_OUTSIDE_ROOT`（`reason: "link-outside-snapshot"`；按实际落盘处指向快照外的拒绝不靠 data 过滤器自己怎么解析，CPython 3.12.13 与 3.12.16 实测都拒；哪些链接被拒仍有少数形状随版本不同，见 §3.3），§3.3；提交里有只差大小写或 Unicode 规范化（或完全同名）的路径，或路径含运行时 Unicode 数据未分配的字符，或有 §3.3 所列的畸形树时，整次读取也被拒，回 `PARSE_FAILED`（`reason` 分别是 `"path-collision"`、`"path-unassigned-code-point"`、`"malformed-tree"`），也见 §3.3）。工作区模式下读不了的文件（如权限为 000、读时出 I/O 错误）同样为 `"unsafe"`，gate 同样报 `layout-file-mode`；列出文件之后、读到之前被删掉的，按没有文件处理（`"absent"`，gate 不报）。`source`：`"file"`（按布局文件画）、`"auto"`（没有文件）、`"invalid"`（文件无效，按没有布局画，`warnings` 加一条「布局文件无效，已忽略」，gate 另报 Violation）。投影没有这个字段；声明视图的本地名不是 `view-<小写主干>` 时也没有（不支持布局，ADR-032 P3）。文件清单与 gate 同一口径：工作区取已跟踪与未跟踪且未被忽略的（`lstat` 判模式、`O_NOFOLLOW` 打开），`ref` 模式只看 git 树。
- 有布局时：已存叶子的 `x`、`y` 原样使用，`w`、`h` 不小于自然尺寸；没有已存位置的叶子仍画出，保留 ELK 给出的相对位置，按组（ArchiMate 按层，放在已存内容右侧、对齐本层；C4 按所属边界，放在同组已存兄弟下方）放置，并整体下移到不与任何叶子、也不与非祖先的外框相交；C4 外框由子节点推出；连线由服务端按最终坐标画直角折线，**不避障**，C4 连线标签放在最长一段的中点；同一对端点的多条连线（不分方向）会重合，没有 warning，C4 里它们的标签在那里上下错开；叶子按面积从大到小画（面积相同按 IRI），小框在上。每次都先跑一遍 ELK，所以没装 elkjs 时同样是 `RENDERER_UNAVAILABLE`。
- 有布局时 `warnings` 另有以 `[<规则>] ` 开头的条目：`layout-incomplete`（每组一条，列出自动放置的成员）、`layout-orphan`、`layout-container-key`，以及几何问题 `layout-overlap`、`layout-occluded`、`layout-relationship-hidden`、`layout-sparse`、`edge-crosses-node`、`layer-band-overlap`、`layout-foreign-in-container`（判据同 gate，规范 §4；出图按全部成员的最终位置算，gate 只算已存的）。

**SVG 只含模型文本的转义**：标签、定义、技术、IRI 进 SVG 前一律经 `html.escape`（`< > & " '` 都转义），只作为元素文本或带引号的属性值；输出里没有 `<script>`、`on*` 属性、`href`、`foreignObject`。测试用含 `<script>`、`" onload=`、`' onmouseover=` 等的标签核对（`test_views.py::test_hostile_labels_are_inert_text`）。BPMN XML 里模型文本同样只作为转义后的属性值或元素文本。模型文本里有 XML 1.0 不能承载的字符（制表、换行、回车以外的 C0 控制字符、U+FFFE、U+FFFF 等，任何转义都写不进 XML）时**拒绝出图**，五种记法一致：`INVALID_ARGUMENT`，`details.reason` 为 `text-not-xml`，`details.rejectedFields` 为本次的 `view`、`viewpoint`、`of`、`umldiagram`、`dddviewpoint` 或 `process`（有 `of` 时为 `of`），message 写出字符码位；CLI 同样报 `[Violation]`。不剔除后照画：与写工具拒绝控制字符的口径一致，也不会悄悄画出和模型不一样的文字（`aisep/diagram.py` 的 `check_xml_text`，出图前、布局前核对）。BPMN 在选择阶段核对（`aisep/diagram_bpmn.py` 抛 `diagram.TextNotXml`，CLI 行为不变），其余在出图前。嵌入建议：BPMN XML 交给 bpmn-js 的只读查看器（`NavigatedViewer`）；SVG 用 `<img src="data:image/svg+xml,…">` 或 iframe，不直接 `innerHTML`：SVG 自带的 `<style>` 与 `<marker id>` 直接内联时会作用到整页、与别的图重名。

**出图器不可用**：布局用 elkjs（Node ≥ 20，`npm ci --prefix tools/elk --ignore-scripts`）。没装 elkjs、PATH 上没有 `node`、ELK 超时（120 秒）、ELK 运行失败或输出不是 JSON → `RENDERER_UNAVAILABLE`（不可重试，`details.reason` 依次为 `elkjs-missing`、`node-missing`、`layout-timeout`、`layout-failed`、`layout-failed`），不返回半成品。

**错误**：`INVALID_ARGUMENT`（含范围类型不对，如 `SystemContext` 的 `of` 是容器、`AggregateDiagram` 的 `of` 不是限界上下文；部署环境不存在；声明的部署视图暂不支持；不支持的 `umlvp:` 视点；`process` 不是 `bpmn:Process`）、`ELEMENT_NOT_FOUND`（`view`、`of` 或 `process` 不是任何模型的成员）、`MODEL_NOT_FOUND`、`PARSE_FAILED`、`RENDERER_UNAVAILABLE`，以及定位的 `NOT_A_GIT_REPO`、`PATH_OUTSIDE_ROOT`、`REF_NOT_FOUND`、`MODULES_NOT_IN_REF`。

**校验层**：同 §5.15。

### 5.17 `model_call_log`（读调用日志，规范外）

出处：ADR-031 规定服务端调用日志（§3.6）；Albert 2026-11-27 拍板第 14 条：新增本工具，只列在 `workbench` 画像（以及测试用的 `all`），只返回哈希与标识符，和写日志同一个 PR。参照 AWS CloudTrail `LookupEvents`（只读、按属性与时间过滤、不透明续页令牌）与 GitHub 审计日志 API（倒序、游标续页、新事件不让旧页错位）。

**画像**：不列在 `agent`：代理一旦能读跨调用存在的日志，就可能拿它当跨会话的「进行中状态」用（ADR-013）。画像不是安全边界（§4），代理照样能直接读文件；不列入只防顺手调用。

**读哪个文件**：和写入同一套规则，只看启动参数（§3.3、§3.6）。**不接受 `repo` 参数**。不读模型、不跑校验层。本工具不在审计集合里，调用它不写日志。

**入参**（全部可选，`additionalProperties: false`）：

| 参数 | 类型 | 含义 |
|---|---|---|
| `limit` | 整数 1–200，缺省 50 | 单页条数上限 |
| `cursor` | 字符串 | 上一页返回的 `nextCursor`，原样传回；续页时其他参数应与第一页相同 |
| `tools` | 字符串数组，取值限于 §3.6 审计集合里的工具名 | 按 `measured.tool` 过滤 |
| `outcome` | `"ok"`、`"rejected"`（结果不是 `ok` 的都算）、§7.2 的某个错误码或 `"UNKNOWN_TOOL"` | 按 `measured.outcome` 过滤 |
| `model` | 字符串 | 按 `measured.request.model` 精确匹配 |
| `actionId` | 字符串 | 按 `measured.request.actionId` 精确匹配 |
| `branch` | 字符串 | 按 `measured.target.branch` 精确匹配 |
| `since` / `until` | 带时区的 RFC 3339 时间（`2026-11-27T08:00:00Z`、`…+08:00`；不接受 `20261127T080000Z` 这类 ISO 8601 基本格式，也不接受不带时区的） | 按 `measured.time` 过滤，左闭右开 |

多个过滤条件同时给出时取交集。

**出参**：`{log, items, skipped, nextCursor}`。

- `log`：`{path, present, sizeBytes, resolvedFrom}`。`resolvedFrom` 为 `"allow-root"`、`"repo"` 或 `null`；取不到位置时 `path: null`。文件不存在时 `present: false`、`sizeBytes: null`、`items: []`，不报错。
- `items`：按文件里的顺序**倒序**（新的在前）。每项是日志里那一行原样解析出的对象，外加 `offset`（这一行在文件里的起始字节偏移，可当行键）。只返回 `v` 为 `1` 的行。
- `skipped`：`{malformed, unknownVersion}`，本次扫描跳过的行数。`malformed`：不是 JSON 对象（含 `NaN` 这类非标准 JSON，以及 `1e999` 这类超出有限浮点范围的数），或 `v` 为 1 但 `measured` 不是对象；`unknownVersion`：其余 `v` 不是整数 1 的行（含没有 `v` 的行）。日志不防篡改，坏行只计数，不让整页报错，所以不会出现 `PARSE_FAILED`。文件末尾没有换行的半行可能正在写入，既不返回也不计数。
- `nextCursor`：这一页满了 `limit` 条、且它最旧的一条之前还有内容时，给一个不透明字符串，否则 `null`。令牌里编的是文件的 inode、文件首行（含换行）的 sha256 与这一页最旧一行的偏移；续页只读这个偏移之前的行。日志只在文件尾追加，所以续页不会因为新写入而错位。服务端不保存任何游标（§3.5）。

**错误**：`INVALID_ARGUMENT`：参数不合规（`details.rejectedFields`）；或游标无效，此时 `rejectedFields: ["cursor"]`，提示「从第一页重新读」。游标对应的文件已被换掉（inode 变了、首行哈希变了（删掉重建后复用了 inode；新文件只有半行时也算）或文件不存在）时 `details.reason: "log-replaced"`，被截短到游标偏移之前时为 `"log-truncated"`。不新增错误码。

**幂等**：调用本身不改任何东西；结果随日志文件增长而变化，不随 Git 内容变化。两次调用之间重启服务器、中间没有被审计调用，结果相同（T4）。

**说明**：这是诊断视图，不防篡改（§3.6 威胁模型）；它返回的 `declared` 组是调用方自报，仅供关联。

### 5.18 `model_add_view`（新建视图，规范外，ADR-032 P2）

ADR-032 P2 加入，只在 `agent` 画像。新建一张声明视图（`arch:Diagram`）。改视点用 `model_set_attributes`（§5.12），删视图用 `model_remove`（§5.5），增删成员用 `model_update_view_members`（§5.19）。视图写不经动作：基本动作集合是封闭的（`docs/actions.md`）。实现在 `aisep/write_tools.py`，契约测试 `aisep-mcp/tests/test_view_write.py`。

**输入**（多余的键 → `INVALID_ARGUMENT`；不接受 `file`、`type`、`attributes`）

| 字段 | 必填 | 说明 |
|---|---|---|
| `model` | ✔ | 模型 IRI 或 slug，口径见 §5.0 |
| `slug` | ✔ | `^[A-Za-z][A-Za-z0-9]*$` |
| `viewpoint` | ✔ | 可写视点：带 `arch:includesConcept` 的 `am4vp:` 视点（与 `model_list_views` 的 ArchiMate 投影同一查询），加上 `c4vp:SystemContext`、`c4vp:ContainerDiagram`、`c4vp:ComponentDiagram`。`c4vp:C4Deployment`（出图不支持声明式部署视图）、`umlvp:` 与其他 IRI → `INVALID_ARGUMENT`，`details.allowed` 按名排序给出全部候选。`c4vp:` 前缀总能用 |
| `prefLabel` | ✔ | 约束同 §5.2 |
| `altLabel`、`definition` | — | 约束同 §5.2 |
| `members` | — | 初始成员的 IRI 数组，最多 200 个；判法同 §5.19 的 `add` |
| `dryRun` | — | §5.1 |

**IRI 与落点**：`{model}view-{slug}`（规范 §3）；文件 `models/<slug>/views/<slug>.ttl`（拍板第 32 条 Q1；视图 IRI 的本地名带 `view-`，文件名不带）。`views/` 不存在时只新建这一层，回滚时不删空目录。

**写入内容**：新文件，内容确定：前缀头，视图主语块（`a arch:Diagram`、恰好一个 `arch:inModel`、恰好一个视点、标签），然后每个初始成员一个主语块 `<x> arch:inView <视图> .`，按 IRI 字典序。

**已存在时**（不做内容比对式幂等）：

| 情形 | 结果 |
|---|---|
| 视图 IRI 已作为任何三元组的主语存在 | `IRI_EXISTS`，`details.existing = {type, viewpoint, prefLabel, file}` |
| IRI 不存在，目标文件存在但没有任何三元组（例如 `model_remove` 删视图后留下的只有前缀头的文件） | 视为文件不存在，覆盖写入 |
| IRI 不存在，目标文件存在且有三元组 | `EDIT_UNSAFE`，`details.file` |

**参数错误**（`INVALID_ARGUMENT`，`details.rejectedFields`）：`slug`、标签、`viewpoint` 见上表；`members` 超过 200，或其中有视图、模型。`model` 不存在 → `MODEL_NOT_FOUND`。初始成员不是任何模型的成员 → `ELEMENT_NOT_FOUND`（带 `candidates`）。初始成员的跨模型、记法、端点问题 → `WRITE_REJECTED`（§5.19 的成员级判定；新视图的基线里没有问题，等于全量判）。

**输出**：`{ iri, file, changed, dryRun, turtle, added, adopted, filesChanged, findings, preexistingViolations, preexistingViewProblems }`。`turtle` 是新文件的全文，`added` 是初始成员（按 IRI 排序）。`adopted` 是仓库里已有 `<x> arch:inView <新视图 IRI>`、本次没有写它却随新视图成为成员的主语（按 IRI 排序；例如合并留下、指向尚未存在的视图的悬空三元组）。视图 IRI 只作宾语出现不算「已存在」，不报 `IRI_EXISTS`；这些成员与初始成员一起做成员级判定，有问题照样 `WRITE_REJECTED`，没有问题就在 `adopted` 里报出，由调用方决定要不要用 §5.19 的 `remove` 摘掉。

**错误**：`MODEL_NOT_FOUND`、`INVALID_ARGUMENT`、`IRI_EXISTS`、`ELEMENT_NOT_FOUND`、`WRITE_REJECTED`、`PARSE_FAILED`、`EDIT_UNSAFE`、`NOT_A_WORKTREE`、`LOCKED`、`CONFLICT`。

**校验层**：候选图 L0–L2，加 §5.1 第 5 步的视图成员级判定。

### 5.19 `model_update_view_members`（增删视图成员，规范外，ADR-032 P2）

ADR-032 P2 加入，只在 `agent` 画像。按集合语义增删一张视图的 `arch:inView` 成员：先删后加，最后对结果状态做成员级判定。

**输入**

| 字段 | 必填 | 说明 |
|---|---|---|
| `view` | ✔ | 视图 IRI（完整 IRI 或 `slug:local`） |
| `add` | 条件 | 要加入的成员 IRI 数组 |
| `remove` | 条件 | 要移除的成员 IRI 数组 |
| `dryRun` | — | §5.1 |

**参数与前置条件**（按顺序判，前面的失败就不往下走）：

1. `add`、`remove` 至少一个非空，合计不超过 200；同一 IRI 同时出现在两边 → `INVALID_ARGUMENT`。
2. 定位视图：按 `<view> rdf:type ?t` 且 `?t` 是 `arch:Diagram`（或其子类）查，不要求它是模型成员。查不到 → `ELEMENT_NOT_FOUND`（带 `candidates`）；是别的视图类（`arch:Catalog`、`arch:Matrix`）→ `INVALID_ARGUMENT`（`rejectedFields: ["view"]`，`reason: "view-not-editable"`）。
3. 视图级硬判一（ADR-032 第 4 款情形一）：视图的 `arch:inModel` 不是恰好一个 → `WRITE_REJECTED`，`details.viewProblems: [{rule: "view-in-model", view, models}]`。0 个也报这个，不报 `ELEMENT_NOT_FOUND`。
4. 视图级硬判二：视图的视点不是恰好一个、或不在 §5.18 的白名单里 → `INVALID_ARGUMENT`（`rejectedFields: ["view"]`，`reason: "view-not-editable"`，`details.viewpoints`）。手写的 `umlvp:`、垃圾视点、缺视点或多视点的视图都不能经写工具编辑。
5. `add` 每项须是模型成员（带 `arch:inModel`）→ 否则 `ELEMENT_NOT_FOUND`（`rejectedFields: ["add"]`）；是视图或模型 → `INVALID_ARGUMENT`。
6. `remove` 的项不要求是模型成员，也不要求 IRI 还存在：有 `<x> arch:inView <view>` 就摘，合并留下的悬空成员也能清理。

**语义**：

- `add` 里已是成员的、`remove` 里本来就不是成员的，计入 `unchanged`，不报错。结果与现状一致 → `changed: false`，一个字节都不写。
- **级联**：移除元素 e 时，本视图里 `arch:source` 或 `arch:target` 为 e 的关系成员一并摘掉（指向关系的关系同样），计入 `cascaded`；同一次调用 `add` 里的关系不级联（端点规则会拒绝它）。
- **关系不必逐条加**：两端都在视图里的本模型关系，出图时本来就会画出（ArchiMate 按「两端都在就画」，C4 由 `c4:Using` 推边）。关系成员是可选的显式标注。

**落点**（ADR-032 第 3 款）：

- 新增：追加到视图 `rdf:type` 三元组所在的文件末尾，每个新成员一个主语块（按 IRI 排序）。这个文件须在 `models/<视图模型 slug>/views/` 下，否则 `EDIT_UNSAFE`（`details.file`，`hint`：先迁移视图）。
- 移除：在三元组实际所在的文件里摘，块删空后整条语句连同换行一起删掉；语句前面是空行、后面是空行或文件末尾时，前面那个空行也一起删掉，所以先加后删同一个成员得到逐字节相同的文件。所在文件在别的模型目录下 → `PROTECTED_RESOURCE`（`details.file`，同 §5.10、§5.12 的口径）；在 `governance/` 下 → §5.1 的路径检查照旧拒绝；语句写法不安全（多主语、空白节点、同一行多条语句）→ `EDIT_UNSAFE`。

**成员级判定**（ADR-032 第 4 款情形二、三，加关系端点规则；在 §5.1 第 5 步，只拒本次新增，拍板第 32 条 Q5）：对候选图上本视图的每个成员 x（元素与关系都算）：

| `rule` | 判法 | 实例键 |
|---|---|---|
| `view-member-model` | x 的 `arch:inModel` 集合须恰好等于 {视图的模型}；为空（悬空成员）、含别的模型、多值都算 | `(rule, view, member)`：不含视点，改视点不会把手写的旧跨模型成员变成新问题 |
| `view-member-notation` | 视点记法按命名空间：`am4vp:` → `am4`，`c4vp:` → `c4`。元素：它最具体类型的记法（与 L1「one notation per element」同一函数）去掉中立类后须恰好是视点记法；关系：其类型的记法须是视点记法或中立（`arch:Association` 等），跨记法的关系由端点与元素规则挡住 | `(rule, view, member, viewpoint)`：含视点，改视点后全部成员按新视点重判 |
| `view-relationship-endpoint` | 关系成员的 `arch:source`、`arch:target`（多值取排序后第一个，与出图同口径）须都是本视图成员。`missing` 给出缺的端点：把它一起加进 `add` 后重调 | `(rule, view, member, missingEndpoint)` |

候选比基线多出的实例 → `WRITE_REJECTED`（`details.viewProblems`，`details.findings` 照旧放 L0–L2 的 Violation）；两边都有的列进 `preexistingViewProblems`，不阻塞：手写视图里的历史问题不挡修复性写入（例如摘掉那个有问题的成员）。类型不在视点的 `arch:includesConcept` 里不拒绝，只由 gate 的 L3 给 Warning（ArchiMate 由 `core-shapes.ttl`，C4 由 c4 模块加载的 `c4_viewpoints.ttl`），写工具不跑 L3。这些判定只在写入路径上跑，gate 不变。

**输出**：`{ view, file, changed, dryRun, added, removed, cascaded, unchanged, preexistingViewProblems, filesChanged, findings, preexistingViolations }`。所有列表按 IRI 字典序，同一输入得到逐字节相同的输出。

**错误**：`ELEMENT_NOT_FOUND`、`INVALID_ARGUMENT`、`PROTECTED_RESOURCE`、`WRITE_REJECTED`、`PARSE_FAILED`、`EDIT_UNSAFE`、`NOT_A_WORKTREE`、`LOCKED`、`CONFLICT`。

**并发**：不收 `ifMatch`：成员增删是集合操作，同一工作区内有写锁串行化，跨分支的冲突交给 Git 与 `mergecheck`。

**对已批准模型**：视图属于已批准模型时，改它的成员算改该模型（ADR-032 第 5 款，R4-5），`mergecheck` 报 `unapproved-change-to-approved`，要重批该模型；`arch:inView` 计入视图、不计入元素（ADR-017 R3）。

**审计**：两个视图写工具都在 §3.6 的审计集合里，`view` 与 `members`、`add`、`remove` 的各项、`cascaded` 都进 `measured.request.iris`。

---

### 5.20 `view_set_layout`（保存视图布局，规范外，ADR-032 P3）

ADR-032 第 1、6–8 款，`agent` 与 `workbench` 两个画像都列。一次调用最多一个提交，提交里只有一个文件：`models/<slug>/views/<主干>.layout.json`（格式见规范 §4「布局」）。不碰模型（`.ttl`）、不碰 `governance/`，提交不带 `AISEP-Evidence`。

**输入**

| 字段 | 必填 | 说明 |
|---|---|---|
| `view` | ✔ | 视图的完整 IRI，须为 `{模型基址}view-<小写主干>`，`rdf:type` 写在同主干的 `views/<主干>.ttl`，记法是 ArchiMate 或 C4 |
| `branch` | ✔ | 分支短名；不能是默认分支；须有检出的工作区，提交写在那里 |
| `layout` | ✔ | `aisep-layout/1` 对象，`layout.view` 须等于 `view`；`null` 删除布局文件，回到自动布局 |
| `ifMatch` | ✔ | `model_render_view` 的 `layout.etag`：64 位小写十六进制 sha256，或 `"absent"` |
| `repo` | — | **只能在服务器 `--repo` 的那个仓库里**（`git-common-dir` 相同，它的任何 worktree 都行；没有 `--repo` 时取服务器 cwd 所在的仓库） |

**处理顺序**（第 3 步起都在 `branch` 工作区的写锁里，与 §3.4 的写工具、`governance_record_approval` 同一把锁）：

1. 参数：仓库、分支、`view` 的形状、`layout` 的 schema、`ifMatch` 的形状。`ifMatch` 为 `"unsafe"`（出图时布局文件不是 100644 的普通文件或读不了）在这一步就拒，不看文件现在的状态（已不存在、已换成普通文件也一样），重新出图取新的 `etag` 再保存。
2. 定位 `branch` 检出的工作区，取锁。
3. 工作区的 HEAD 须是 `refs/heads/<branch>`。
4. **工作区与分支顶端完全一致**，看整个工作区，不只 `models/`：先按 §3.3 列 `models/` 下的工作区文件集合（先 `.ttl`，再布局文件，与 `model_render_view`、gate 同一顺序），列不全 → `PARSE_FAILED`（`details: {file, reason: "unlistable", error, source}`），整次拒绝，报的是第一处列不全（先 `.ttl` 集合、再布局文件），与同一工作区里 gate、不带 `ref` 的 `model_render_view` 因列不全而拒绝时报的相同（`model_render_view` 先解析 `.ttl`、再列布局文件：有 `.ttl` 解析失败、只有布局文件列不全时，它先报解析失败，本工具与 gate 报列不全），先于下面各项；然后 `git status --porcelain --untracked-files=all` 为空（关掉 fsmonitor 与 untracked cache）；没有任何 index 条目设了 skip-worktree 或 assume-unchanged；目标文件没有被忽略，磁盘字节等于顶端的 blob，是 100644 的普通文件，路径上没有符号链接。目标文件读不了（打开时抛出文件不存在以外的 `OSError`，如列出之后它或上级目录的权限才被改掉）→ `PARSE_FAILED`（`details: {file, reason: "unreadable", error}`，`error` 是 errno 名，如 `EACCES`，没有 errno 时为异常类名；§5.1 第 2 步的 `details.error` 放的是错误说明原文，两者不同；`hint` 按 `error` 给补救，与 §3.3 的表相同），不写；目标文件本身没有读权限时，看 `git status` 看不看得见它：看得见的先回 `DIRTY_WORKTREE`，如未跟踪的，或已提交、git 比对 index 里的 stat 信息后要重读内容（读不了就报成已改）的，如 stat 信息不符（如 `core.trustctime` 为 true 时改权限让 ctime 变了）或它是 racily clean（mtime 不早于 index 文件的写入时间）；看不见的走这一条，如目标被忽略，或已提交、stat 信息仍与 index 相符又不是 racily clean 的（如 `core.trustctime=false`，且提交时 mtime 已早于 index 的写入时间）；实测 git 2.54.0（Apple Git-157）比这些时间只比到秒：同一秒内的 ctime 变化看不出，mtime 与 index 的写入时间在同一秒也算 racily clean。写入之后、提交之前复核与回滚时读不了的，见错误表；核对之后、写盘之前读不了的（`writer.write_files` 写前还会再读一次目标文件，它或上级目录的权限在核对之后才被改掉），仍回 `INTERNAL`（如「服务器内部错误：PermissionError: …」），没写，仓库状态不变。限度：列不全只查 `models/`；`models/` 以外有 git 打不开的目录（如 `docs/sub` 没有读权限或没有搜索权限）时，`git status` 退出码仍为 0、只打 warning，看不到其中未跟踪的文件，照写照提交（提交里仍只有这一个布局文件）。
5. **merge-base 之后没有新增批准**（任何模型的 `governance/*.ttl`）：按树比（看得见合并提交带进来的）与按提交比（合并提交的每个父都比，看得见先加后删的）取并集。
6. 在顶端的模型上核对视图；`layout.nodes` 里不是叶子成员的键（孤儿、外框、关系）丢掉，列进 `dropped`；对剩下的内容跑与 gate 相同的布局检查：叶子被盖住一半以上、关系可见长度不足、稀释 → 拒绝；其余进 `warnings`（含 `layout-incomplete`），不拒。
7. **先比 `ifMatch`**：与当前字节的 sha256（没有文件为 `"absent"`）不同 → `CONFLICT`，只回 `currentEtag`，不回对方内容（用 `ref=branch` 重新出图就能看到）。
8. 相符之后内容相同（或要删的文件本就不存在）→ `unchanged: true`，`commit: null`，不提交。所以成功之后拿旧 `ifMatch` 重放得到 `CONFLICT`，`currentEtag` 等于本次内容的哈希，客户端可据此当作已保存。
9. 动手前再核对一次 HEAD；写成规范形式（规范 §4），`git commit --only` 提交这一个文件，跑仓库的钩子。提交信息：`aisep: layout <slug>/<主干>`，trailer `AISEP-Tool: view_set_layout`、`AISEP-View: <IRI>`。
10. 提交后核对 `refs/heads/<branch>` 的顶端就是这个提交（只改这一个文件、blob、subject、trailer 都对得上），父提交就是第 3 步的顶端；否则撤回或报出（见错误表）。不看 HEAD，不信 reflog。

失败时的回滚不用 `git restore`：只有磁盘内容仍是本次写下的才恢复原样；钩子在别处留下的改动不动，列进 `details.residualPaths`。

**输出**：`{ view, branch, file, etag, etagBefore, commit, unchanged, dropped, warnings }`。`etag`、`etagBefore` 是写入后、写入前的 sha256 或 `"absent"`；`warnings` 是 `"[<规则>] <说明>"` 字符串，与 gate 对写出的文件报的 Warning 相同。

**错误**（不新增错误码，按 `details.reason` 分支；`—` 表示没有 `reason`）

| 情形 | 码 | `details.reason` |
|---|---|---|
| 默认分支 | `INVALID_ARGUMENT` | `protected-branch` |
| `branch` 不是分支短名、分支不存在 | `INVALID_ARGUMENT` | — |
| `layout` 不合格式 / `layout.view` 与 `view` 不同 | `INVALID_ARGUMENT` | `layout-schema` / `view-mismatch` |
| `view` 不是 `view-<小写主干>`，或不是声明在同主干的文件里 | `INVALID_ARGUMENT` | `view-name-unsupported` |
| `view` 不是本模型的 `arch:Diagram`，或不是 ArchiMate、C4 | `INVALID_ARGUMENT` | `view-notation-unsupported` |
| 目标是或经过符号链接、不是 100644 普通文件、被忽略；`ifMatch` 为 `"unsafe"`（出图时它不是 100644 的普通文件或读不了，第 1 步就拒） | `INVALID_ARGUMENT` | `unsafe-path` |
| `ifMatch` 形状不对 / `repo` 不在服务器的仓库里 | `INVALID_ARGUMENT` | `if-match-shape` / `repo-outside-server` |
| 视图 IRI 不存在 | `ELEMENT_NOT_FOUND` | — |
| 分支没有检出的工作区 / 工作区处于 detached HEAD / 锁被占（可重试） | `BRANCH_NOT_CHECKED_OUT` / `DETACHED_HEAD` / `LOCKED` | — |
| 工作区有改动 / 有 skip-worktree、assume-unchanged / 目标文件与顶端不同 | `DIRTY_WORKTREE` | `dirty-worktree` / `index-flags` / `disk-differs-from-tip`，附 `paths`（至多 20 条）、`pathCount` |
| merge-base 之后有批准新增 | `WRITE_REJECTED` | `approved-after-merge-base`，附 `paths`、`commits`（都至多 20 条） |
| 叶子被盖住一半以上 | `WRITE_REJECTED` | `layout-occludes-member`，`iris: [被盖住的, 盖住它的]` |
| 关系看不见 | `WRITE_REJECTED` | `layout-hides-relationship`，`iris: [起点, 终点]`（关系 IRI 在 `problems[].relationships`） |
| 稀释 | `WRITE_REJECTED` | `layout-too-sparse`，`iris: [离得远的节点]`（整图外接框过大时为空） |
| `ifMatch` 不符（可重试） | `CONFLICT` | `if-match-failed`，附 `currentEtag` |
| 工作区不在这条分支上（未写）；提交落到别的分支、已撤回（`landedOn`） | `CONFLICT`（可重试） | `worktree-switched`；落错的分支没能自动撤回时另有 `stuckOn`，不可重试 |
| 提交之上又有提交，或落在 detached HEAD 上 / 找不到提交（可能被钩子改过内容或提交信息）：都不自动撤回 | `CONFLICT`（不可重试） | `commit-stacked` / `commit-not-found` |
| 写盘前哈希核对不等（`aisep/writer.py`，未覆盖，可重试） | `CONFLICT` | — |
| 提交前文件被改动，且已被别人改回原样；或提交前复核读不了、回滚时读得到，已恢复原样（都可重试） | `CONFLICT` | `changed-before-commit` |
| 回滚时：文件又被别人改过或读不了，保留 / HEAD 上已被另一个提交改过，不动 | `CONFLICT`（不可重试） | `file-kept` / `taken-by-other-commit`，原来的原因在 `cause` |
| 钩子拒绝、`index.lock`，已回滚（含 `index.lock` 且没有 `residualPaths` 时可重试） | `COMMIT_FAILED` | —，附 `output` |
| 回滚时 index 写不了 | `COMMIT_FAILED`（不可重试） | `rollback-stuck` |
| 校验或提交期间分支有新提交（已提交的已撤回） | `STALE_HEAD` | `concurrent-commit` |
| 分支上有 `.ttl` 解析失败 | `PARSE_FAILED` | — |
| 分支顶端的树有只差大小写或 Unicode 规范化（或完全同名）的路径（§3.3） | `PARSE_FAILED` | `path-collision`，附 `file`、`collidesWith` |
| 分支顶端的树有路径含运行时 Unicode 数据未分配的字符（§3.3） | `PARSE_FAILED` | `path-unassigned-code-point`，附 `file`、`codePoint` |
| 分支顶端有 git 正常提交写不出的树（树项名为空、`.`、`..`、带 `/`，或没排好序，§3.3） | `PARSE_FAILED` | `malformed-tree`，附 `file`、`problem` |
| 工作区文件集合（`models/` 下的 `.ttl` 与布局文件）列不全（§3.3） | `PARSE_FAILED` | `unlistable`，附 `file`、`error`、`source` |
| 目标文件读不了（第 4 步；删除前读不了也是；核对之后、写盘之前才读不了的仍是 `INTERNAL`，见第 4 步） | `PARSE_FAILED` | `unreadable`，附 `file`、`error` |

另有定位与 Git 的 `NOT_A_GIT_REPO`、`PATH_OUTSIDE_ROOT`、`REF_NOT_FOUND`、`MODULES_NOT_IN_REF`、`WORKTREE_NOT_FOUND`、`NO_MERGE_BASE`、`AMBIGUOUS_MERGE_BASE`。三种几何拒绝可能同时命中：`reason`、`iris` 是第一个（按上表顺序），全部在 `details.problems`（每项 `{reason, iris, message}`）。

**残余风险**：不拿写锁的进程（编辑器、普通 git）在写盘与提交之间改同一个文件，由哈希核对与提交后核对发现，不能完全排除；工作区在提交的瞬间被切到默认分支时，本地默认分支会短暂多一个布局提交，随即撤回。

**审计**：在 §3.6 的审计集合里，没有 `dryRun`；`view` 进 `measured.request.iris`，布局内容只进 `argsSha256`。成功时提交号就是 `measured.target.head`。

---

## 6. `aisep:AgentActivity` 定稿与 PROV-O

### 6.1 字段表

`aisep:AgentActivity ⊑ arch:Element, prov:Activity`。和批准记录一样不属于任何记法，是具体类。

| 字段 | 基数 | 取值 | 校验层 | 谁填 | 与 v0.4 草案相比 |
|---|---|---|---|---|---|
| `rdf:type aisep:AgentActivity` | 1 | — | L1 | 服务器 | 不变 |
| IRI | — | `{model}activity-{yyyymmddHHMMSS}-{headCommit 前 7 位}`（UTC，第四轮 R4-7），重名加 `-2`；必须是 IRI，不能是空白节点 | 写入层；L1 + EG25 | 服务器 | **新增** IRI 规则 |
| `arch:inModel` | 1 | 模型 IRI | L1 | 服务器 | 不变 |
| `skos:prefLabel` | 1 `@zh` | 缺省 `"AI 活动：{branch}"`，工作台传任务标题 | L1 | 客户端可给 | **写明**（元素通则本来就要求） |
| `prov:wasAssociatedWith` | 1 | `arch:Stakeholder` 的实例，或 `aisep:AIAgent` 的实例（Q4=C） | L1 + EG17 | 客户端 | **放宽**：可指向 `aisep:AIAgent` |
| `prov:startedAtTime` | 1 | 严格 xsd:dateTime | L1 + EG24 | 客户端 | 不变 |
| `prov:endedAtTime` | 1 | 同上；开始 ≤ 结束（按时区归一化，不带时区按 UTC） | L1 + EG24 | 客户端或服务器 | 不变 |
| `aisep:sessionRef` | 1 | 非空字符串，对元模型不透明 | L1 | 客户端 | 不变 |
| `aisep:branch` | 1 | 非空字符串 | L1 | 客户端 | 不变 |
| `aisep:headCommit` | 1 | `^[0-9a-f]{40}$`；= 被批准的 commit；批准记录 evidence 为 commit 时必须相等 | L1 | **服务器核对后填** | **写明**来源 |
| `aisep:baseCommit` | 1 | `^[0-9a-f]{40}$`；= merge-base(headCommit, 模型主分支) | L1 只查格式；是否等于 merge-base 由写入层保证（L1 不查 Git） | **只由服务器算** | **写明**来源 |
| 唯一性 | — | 一个 `(sessionRef, headCommit, branch)` 只有一条；同一 head 过多个关口复用 | 写入层 | — | **新增** |
| 不存 | — | 作用于哪些元素（由 `model_diff(baseCommit, headCommit)` 算）；进行中状态；编排器的其他字段 | — | — | 不变 |

### 6.2 PROV-O 怎么处理（Q4=C，已拍板）

| 选项 | 做法 | 好处 | 问题 |
|---|---|---|---|
| A 现状 | 不加载；AI 代理也建模成 `arch:Stakeholder` | 零改动 | 把 AI 写成利益相关方，语义不对；`approvedBy` 也接受 AI |
| B 整体 vendor PROV-O | 加载 W3C `prov-o.ttl` | 标准齐全 | G7 把"已加载本体声明的谓词"视为合法，`prov:used` 等全部放行，要另加黑名单；`prov:Agent` 实例不是 `arch:Element`，骨架规则要开例外 |
| **C 最小桩（已拍板）** | aisep-core 声明 `aisep:AIAgent ⊑ arch:Element, prov:SoftwareAgent`，再加一条对齐公理 `prov:SoftwareAgent rdfs:subClassOf prov:Agent`（与 PROV-O 原文同义，是对上游术语的断言，所以按 ADR-010 放在 aisep-core 的**对齐文件**里，不放 `metamodel.ttl`；aisep-core 的 `ownsNamespace` 不含 prov#）；**不**加载 PROV-O | `a aisep:AIAgent` 可直接写（AISEP 自有具体类，满足闭世界）；祖先链含 `prov:Agent`，原型 `AGENTS` 判定按祖先求交（`self.ancestors`），**接受侧不用改代码**；G7 白名单不变 | 只能用 PROV-O 的一个类子集 |

C 的附带决定（同在 Q4，已拍板收紧）：`aisep:approvedBy` **只接受人**（`arch:Stakeholder` 且不是 `aisep:AIAgent`），理由是原则五"人工把关"。代价：`approval_problems` 与 `activity_problems` 现在共用 `AGENTS`，要拆成两个集合；G1 要求每个谓词各自只有一个定义，L1、L3（EG13、EG17）和推导三处共用。新增 2 个非法夹具。

以上"接受侧不用改代码"是读代码得出的，**没有跑过**（只读边界不允许建夹具），列为验收 T28。T28 另断言：这条公理不会让 `prov:SoftwareAgent` 自己成为可直接实例化的类（`a prov:SoftwareAgent` 仍报未声明的具体类）。

---

## 7. 统一错误模型与发现项格式

### 7.1 两类错误

| 类别 | 载体 | 何时用 |
|---|---|---|
| 协议错误 | JSON-RPC `error`（`-32602` 等） | 只用于未知工具、请求本身不符合 `CallToolRequest` 结构。SDK 处理 |
| 工具执行错误 | 正常 `result`，`isError: true`，`structuredContent.error` | 其余全部：**入参校验失败（含传了不接受的字段）**、业务拒绝、引用不存在、违规、Git 失败。MCP 规范（2025-11-25 起）把入参校验错误明确归在这一类，模型才能读到原因并自我修正。由 §3.1 的入口装饰器产出，SDK 不会自动产出这个结构 |

```jsonc
{ "error": {
    "code": "WRITE_REJECTED",
    "message": "写入会新增 1 个 L1 违规，已拒绝：procurement:bpmnReview（bpmn:Task）不能用 am4:Serving 连接",
    "hint": "改用 arch:Refines 连到 am4 节点；或换一个同记法的关系类",
    "retryable": false,
    "details": { "findings": [ /* Finding */ ] } } }
```

**让代理能自我修正的四条规则**
1. `message`：中文一句话，点名对象（短名 + 类型），不写"invalid input"。
2. `hint`：下一次调用怎么改，点名工具和参数，不写"请检查"。没有可行建议时省略。
3. 有候选值就放进 `details.candidates`，省一次查询。
4. `retryable` 只对 `LOCKED`、`CONFLICT`（回滚时保留了文件（kept）、记录已被别的提交带走（taken）、撤回失败这三类除外，见 §7.2）、`WORKTREE_CHANGED`、`COMMIT_FAILED`（`index.lock` 被占用且已回滚时）、`QUERY_TIMEOUT`（`model_apply_action` 的 guard 超时除外，§5.14）为 true；其他原样重试没有意义。`PLAN_STALE` 不可重试：带同一个旧 `planDigest` 重试永远失败，要先重新 `dryRun`。

`content[0].text` 放同一句 `message` + `hint` + 发现项的 CLI 格式行，控制字符与行分隔符的转义同 §5.0。

### 7.2 错误码

| 类别 | 错误码 | 可重试 |
|---|---|---|
| 参数 | `INVALID_ARGUMENT`、`UNKNOWN_TYPE`、`ABSTRACT_TYPE`、`INVALID_DATETIME`、`ACTIVITY_TIME_ORDER`、`GATE_UNKNOWN` | 否 |
| 定位 | `MODULES_NOT_IN_REF`、`PATH_OUTSIDE_ROOT`、`NOT_A_GIT_REPO`、`NOT_A_WORKTREE`、`MODEL_NOT_FOUND`、`ELEMENT_NOT_FOUND`、`REF_NOT_FOUND`、`BRANCH_NOT_CHECKED_OUT`、`WORKTREE_NOT_FOUND` | 否 |
| 语义拒绝 | `PLAN_STALE`、`PLAN_REQUIRED`（§5.14）、`PRECONDITION_FAILED`（§5.14）、`STALE_BASE`、`WRITE_REJECTED`、`REFERENCED`、`CASCADE_REQUIRED`、`PROTECTED_RESOURCE`、`IRI_EXISTS`、`MODEL_INVALID`（G9）、`GATE_FAILED`、`APPROVER_NOT_ALLOWED`、`AGENT_NOT_ALLOWED`、`STALE_HEAD` | 否 |
| Git | `NO_MERGE_BASE`、`AMBIGUOUS_MERGE_BASE`、`DETACHED_HEAD`、`DIRTY_WORKTREE`、`COMMIT_FAILED` | `COMMIT_FAILED` 只在 `index.lock` 被占用、且已回滚时是；回滚未完成（`orphanApproval`）为否；`git add --intent-to-add` 失败遇到 taken 时不报 `COMMIT_FAILED`，报 `CONFLICT`（不可重试），见本表下 `COMMIT_FAILED` 一段 |
| 并发 | `LOCKED`、`CONFLICT`、`WORKTREE_CHANGED` | `LOCKED`、`WORKTREE_CHANGED` 是；`CONFLICT` 见表下 |
| 解析 | `PARSE_FAILED`、`EDIT_UNSAFE`、`DIFF_PARSE_FAILED`、`DIFF_BNODE_UNSUPPORTED`、`QUERY_FAILED`、`QUERY_NOT_READONLY`、`QUERY_TIMEOUT` | 只有超时是 |
| 出图 | `RENDERER_UNAVAILABLE`（§5.16） | 否 |
| 其他 | `INTERNAL`（带 stderr 摘要） | 否 |

各工具 `outputSchema` 里 `error.code` 的枚举是上表全部错误码，只有 `PLAN_REQUIRED`、`PRECONDITION_FAILED` 例外：它们只由 `model_apply_action` 返回，只出现在它的枚举里（`aisep/errors.py` 的 `ACTION_CODES`），所以加入动作工具后，其余工具在 `tools/list` 里的条目与加入前相同。`RENDERER_UNAVAILABLE` 同理，只由 `model_render_view` 返回，只在它的枚举里（`VIEW_CODES`）。`view_set_layout`（§5.20）不新增错误码，它的枚举只列它会返回的那些（`LAYOUT_CODES`），客户端按 `details.reason` 分支。两个视图写工具（§5.18、§5.19）不新增错误码：`WRITE_REJECTED` 被视图规则触发时 `details.viewProblems` 列出问题，每项 `{rule, view, member?, viewpoint?, missing?, models?, reason}`，`rule` 为 `view-in-model`、`view-member-model`、`view-member-notation`、`view-relationship-endpoint` 之一（§5.19）；`INVALID_ARGUMENT` 带 `details.reason: "view-not-editable"` 表示该视图不能经写工具编辑（不是 `arch:Diagram`，或视点不是恰好一个可写视点）。

**`CONFLICT` 的 retryable**：缺省为 true（`aisep/errors.py` 的 `RETRYABLE`）。三类为 false（已拍板）：**回滚时保留了文件**（kept：文件被钩子或编辑器改过而保留，原样重试会先撞上 `DIRTY_WORKTREE`，没有意义，§5.9 第 8 步）；**记录已被别的提交带走**（taken：带走它的提交还含代理的改动，要人判断，§5.9 第 7 步"风险"）；**撤回失败**（提交或 index 条目留在原处，要人处理）。kept 出口 `details` 带 `fileKept: true` 和 `recover`；taken 出口 `details` 带 `takenByCommit`（带走记录的提交），`details.commit` 只在已有本次批准提交 A 时给出 A。`record_approval`（`aisep/approval.py`）逐项：

| 情形 | 现场 | 可重试 |
|---|---|---|
| 记录文件已存在（`O_EXCL`）；加锁后发现 W 已切到别的分支（`worktree-switched`，未写） | 未动 | 是 |
| 记录被代理的提交带走（`taken-by-other-commit`，§5.9 第 7 步"风险"；各回滚处都可能出现，含 `git add --intent-to-add` 失败处） | 不动 index 和文件 | **否** |
| W 在校验期间被切走，落错的提交已撤回、记录文件已删除（`worktree-switched`） | 已清理 | 是 |
| W 在校验期间被切走，落错的提交已撤回、记录文件已被改动而保留（`worktree-switched`） | 保留文件 | **否** |
| `git add --intent-to-add` 失败（§5.9 第 7 步）或 `git commit` 失败（§5.9 第 8 步），记录文件已被改动、保留 | 保留文件 | **否** |
| `git commit` 前 sha256 核对不等，已移出 index、保留文件（§5.9 第 7 步） | 保留文件 | **否** |
| `git commit` 前发现记录文件已被别人删掉，已移出 index（`file-deleted-before-commit`，§5.9 第 7 步） | 已干净 | 是 |
| 提交后撤回失败：`update-ref` 比较失败（A 之上又有新提交）；提交不在任何分支顶端（`commit-stacked`、`commit-not-found`）；落错的分支撤回失败；落错的分支撤回后 `git rm --cached` 失败（`worktree-switched` 路径；`concurrent-commit` 路径的同一情形报 `STALE_HEAD` + `orphanApproval`，§5.9 第 7 步） | 留在分支或 index 上 | **否** |

`COMMIT_FAILED`：`git commit` 失败且已回滚（记录已移出 index、文件已删除）时，输出含 `index.lock` 为可重试；`git rm --cached` 失败、回滚未完成（`orphanApproval`）为否。`git add --intent-to-add` 失败的出口分三支：记录已被别的提交带走 → 上表 taken 的 `CONFLICT`（不可重试）；文件被改动 → 上表 kept 的 `CONFLICT`；文件已删除 → `COMMIT_FAILED`"已删除新建的记录文件"，含 `index.lock` 时可重试。

`view_set_layout` 的 `CONFLICT` 与 `COMMIT_FAILED` 出口见 §5.20。

七个 `model_*` 写工具（`aisep/writer.py`，§3.4）：读工作区时文件消失 → `CONFLICT`，未写，可重试（§5.1 第 2 步）；rename 前哈希核对不等 → `CONFLICT`，未覆盖，可重试；进程内回滚时发现文件又被改动、保留现场（其余文件回滚完）→ `CONFLICT`，**不可重试**，`details.kept: true`、`details.keptFiles`（PR #34，§3.4 第 3 步）。

### 7.3 发现项 Finding

```ts
interface Finding {
  severity: "Violation" | "Warning" | "Info";   // 原型行首 [Violation]/[Warning]/[Info]
  layer: "L0" | "build" | "L1" | "L2" | "L3" | "L4";
  rule: string | null;    // "EG24"、"G7"、"R3"、"§7.3"、SHACL 形状短名；原型多数消息没有编号，v1 允许 null，逐步补
  focus: string | null;   // 焦点完整 IRI；工作台用它高亮节点
  file: string | null;    // 相对仓库根的路径
  message: string;        // 原型原文（英文），去掉行首 "[Violation] L1 "，不翻译
  preexisting?: boolean;  // 只在写工具结果（含 WRITE_REJECTED 的 details.findings）里出现：true = 写前基线已有，false = 本次写入新增（§5.1 第 5 步）
}
```

- CLI 行 `[Violation] L1 text` ⇔ `{severity:"Violation", layer:"L1", message:"text"}`。CLI 和 MCP 用同一个 `report` 函数产出，措辞只有一份，可逐条比对（T3）。
- `focus`：由 `Ctx.add` 的新参数直接给出；旧调用点暂未补参数的，解析消息开头的 `slug:local:` 再展开，解析不到为 null。
- 展示时的排序、去重同原型 `report()`：严重度 → 层 → 消息；去重键 `(severity, layer, message)`。§5.1 的"新违规"判定**不用**这个键，用实例键 `(severity, layer, rule, focus, message)` 的多重集（`focus` 为 null 时另加 `file`）。`model_findings` 的 `openViolations.items` 不做展示去重（§5.4）。
- 写工具新增的错误不是 Finding，是 §7.1 的错误对象；所以不需要 `layer: "write"`。
- `preexisting`（Q6 条件二）：按实例键多重集计算，同一实例键在基线里出现 k 次、候选图里出现 n 次时，前 min(k, n) 条标 `true`，其余标 `false`。只读工具不带这个字段（不是缺省 false）：它们没有"写前"可比。`model_findings` 的 `openViolations.items` 也不带——那里列的是当前全部违规，不分新旧。

---

## 8. 工作台 `client.ts` 正式接口草图

```ts
// aisep/data/client.ts — 正式版（替换 PROVISIONAL）。依据：docs/mcp-interface.md §5。
// 工作台不写语义模型（§2）：删除 write()、WriteOperation、WriteResult；写操作只有批准（recordApproval）与视图布局（setLayout，§5.20）。
export type Iri = string;
export type Sha = string; // 40 位十六进制
export type ApprovalState = "Proposed" | "Approved" | "Rejected" | "Superseded";
export type ImpactMode = "depends" | "ripple";
export type GateId = "GateRequirements" | "GateArchitecture" | "GateDesign" | "GateMerge" | "GateRelease";
export type Layer = "L0" | "build" | "L1" | "L2" | "L3" | "L4";
export type DiffKind = "element" | "relationship" | "view" | "governance" | "schema" | "other";
export type Change = "added" | "modified" | "removed";

export interface Target { repo?: string; ref?: string } // 工作台不传 repo（§3.3）；ref 按 §2 表：架构全景、待批准关口不传（读主分支），
                                                        // "已在分支批准"标记传会话分支，关口页传 head.commit

export interface Finding {
	severity: "Violation" | "Warning" | "Info";
	layer: Layer;
	rule: string | null;
	focus: Iri | null;
	file: string | null;
	message: string;
	preexisting?: boolean; // 只在写工具结果里出现（§7.3）；工作台不调写工具，读到也忽略
}

export interface Term { type: "iri" | "literal" | "bnode"; value: string; datatype?: string; lang?: string }
export type QueryResult = (
	| { kind: "select"; variables: string[]; rows: Record<string, Term>[]; truncated: boolean }
	| { kind: "ask"; value: boolean }
	| { kind: "triples"; triples: [Term, Term, Term][]; truncated: boolean }
) & {
	source: { repo: string; ref: string | null; commit: Sha | null }; // §5.0 公共输出
	findings: Finding[]; // §5.0；只有 allowPartial 时非空（工作台不传 allowPartial，所以也不会收到 partial、skippedFiles）
};
// 工作台只发 SELECT：query() 收到别的 kind 直接抛 AisepToolError("UNEXPECTED_RESULT_KIND")。

export interface GateResult {
	result: "PASS" | "FAIL";
	summary: { violations: number; warnings: number; infos: number; violationsByLayer: Record<Layer, number>; seconds: number };
	findings: Finding[];
	source: { repo: string; ref: string | null; commit: Sha | null };
}

export interface ImpactHop { from: Iri; relationship: Iri; via: Iri; direction: "forward" | "backward" | "related"; to: Iri }
export interface ImpactItem { iri: Iri; label?: string; types: Iri[]; depth: number; related: boolean; path: ImpactHop[] }
export interface ImpactResult {
	focus: { iri: Iri; label?: string; types: Iri[] };
	mode: ImpactMode;
	depth: number;
	invalidModel: { violations: number } | null;
	items: ImpactItem[]; // 最多 500 条（§3.5）
	truncated: boolean;  // items 超上限被截断
	findings: Finding[]; // §5.0；allowInvalid 时为 L0–L2 违规，否则为空
	source: { repo: string; ref: string | null; commit: Sha | null };
}

/** model_findings 结果（§5.4）。工作台只用 openViolations 画"架构全景"的违规计数徽标。 */
export interface OpenViolations {
	count: number;
	byLayer: Record<"L0" | "build" | "L1" | "L2", number>;
	items: Finding[]; // severity 恒为 Violation
}
export interface FindingsResult {
	partial: true;
	summary: GateResult["summary"];
	findings: Finding[];               // L4
	openViolations: OpenViolations;       // 总是返回；items 不做展示去重，count 为实例数
	source: { repo: string; ref: string | null; commit: Sha | null };
}

export type Counts = Record<Change, number>;
export interface Endpoint { iri: Iri; label?: string }
export interface DiffItem {
	iri: Iri; kind: DiffKind; change: Change; types: Iri[]; label?: string;
	source?: Endpoint; target?: Endpoint;
	files: { base: string[]; head: string[] }; typeChanged?: boolean;
	changedPredicates?: Iri[];
	triples?: { added: [string, Term][]; removed: [string, Term][] };
}
export interface DiffResult {
	base: { ref: string | null; commit: Sha; viaMergeBase: boolean; mainRef: string | null }; // base 显式给出时 mainRef 为 null（§5.8）
	head:
		| { kind: "ref"; ref: string | null; commit: Sha }
		| { kind: "worktree"; branch: string; headCommit: Sha; dirty: boolean };
	baseHasModels: boolean;
	headHasModels: boolean;
	incomplete: boolean;                       // 只有 worktree 模式可能为 true
	failedFiles: { file: string; error: string }[];
	indeterminate: Iri[];                      // 失败文件里的主语，不进 items 与计数
	counts: Record<DiffKind, Counts>;
	changedElementCount: number;
	touchedElementCount: number;
	items?: DiffItem[];           // detail = items | triples
	touchedElements?: Iri[];
	moves?: { iri: Iri; files: { base: string[]; head: string[] } }[];
	truncated?: boolean;          // 与 items 同在：detail = summary 时没有（§5.8）
}

export interface ActivityInput {
	agent: Iri; sessionRef: string; branch?: string; // 给了必须等于 ApprovalInput.branch
	startedAt: string; endedAt?: string; label?: string;
}
export interface ApprovalInput {
	repo?: string; model: string; gate: GateId; decision: "Approved" | "Rejected";
	approvedBy: Iri; approves: Iri[]; branch: string; headCommit: Sha; expectedBaseCommit?: Sha; mainRef?: string;
	slug?: string; prefLabel?: string; activity?: ActivityInput;
}
export interface ApprovalResult {
	approval: { iri: Iri; file: string };
	activity?: { iri: Iri; reused: boolean };
	evidence: string; baseCommit?: Sha; commit: Sha; branch: string; duplicate: boolean;
	gate: { result: "PASS" | "FAIL"; summary: GateResult["summary"] };
	derivedApprovalState: { iri: Iri; before: ApprovalState; after: ApprovalState }[];
	findings: Finding[];
}

/** model_call_log 结果（§5.17）。items 是日志行（§3.6）原样解析出的对象外加 offset，只含 v 为 1 的行。 */
export type AuditedTool = "model_add_element" | "model_add_relationship" | "model_set_labels" | "model_set_attributes"
	| "model_remove" | "model_apply_action" | "model_add_view" | "model_update_view_members"
	| "view_set_layout" | "governance_record_approval";
export type Hashed = { sha256: string }; // 调用方的值没通过形状校验（或超长）时只记它的哈希（不加盐，§3.6）
export interface CallLogRequest {
	argsSha256: string; model: string | Hashed | null;
	iris: (string | Hashed)[]; // 最多 50 项（前 50 项）；全部项数与整个列表的哈希见下两项
	irisCount: number | null; irisSha256: string | null; // UNKNOWN_TOOL 行为 null
	actionId: string | Hashed | null; actionVersion: string | null;
	definitionDigest: string | null; dryRun: boolean | null; planDigestGiven: boolean | null; repoArg: string | Hashed | null;
}
export interface CallLogLine {
	offset: number; // 这一行在文件里的起始字节偏移
	v: 1;
	measured: {
		time: string; durationMs: number; tool: string; outcome: string; // outcome：ok、§7.2 错误码或 UNKNOWN_TOOL
		server: { pid: number; profile: string; transport: string; allowRoots: string[]; repo: string | null };
		request: CallLogRequest;
		target: { worktree: string | Hashed; branch: string | null; head: Sha | null } | null;
		files: { path: string | Hashed; before: string | null; after: string | null }[]; // 本次写下、仍在磁盘上的文件；after 是写下的内容的哈希，删除为 null
		approval?: { commit: Sha; activity: Iri | null };
	};
	declared: { clientInfo: Record<string, unknown> | null; activity?: { agent: string | Hashed | null; sessionRef: string | Hashed | null } }; // 调用方自报，只用来关联
}
export interface CallLogResult {
	log: { path: string | null; present: boolean; sizeBytes: number | null; resolvedFrom: "allow-root" | "repo" | null };
	items: CallLogLine[]; // 新的在前
	skipped: { malformed: number; unknownVersion: number };
	nextCursor: string | null; // 不透明，原样传回
}
export interface CallLogInput {
	limit?: number; cursor?: string; tools?: AuditedTool[]; outcome?: string; // outcome："ok"、"rejected"、§7.2 错误码或 "UNKNOWN_TOOL"
	model?: string; actionId?: string; branch?: string; since?: string; until?: string; // 不接受 repo（§5.17）
}

/** view_set_layout（§5.20）。ifMatch 取 model_render_view 的 layout.etag；成功后以 ref=branch 重新出图拿新 etag。 */
export interface LayoutBox { x: number; y: number; w: number; h: number } // 整数，图坐标（命中框坐标 − origin）
export interface ViewLayout { format: "aisep-layout/1"; view: Iri; nodes: Record<Iri, LayoutBox> }
export interface SetLayoutInput { view: Iri; branch: string; layout: ViewLayout | null; ifMatch: string; repo?: string }
export interface SetLayoutResult {
	view: Iri; branch: string; file: string;
	etag: string; etagBefore: string; // sha256，或 "absent"
	commit: Sha | null;               // unchanged 时为 null
	unchanged: boolean; dropped: Iri[]; warnings: string[]; // "[<规则>] <说明>"
}

/** 写语义模型的 model_* 写工具（含动作与视图语义写）都不列在 workbench 画像（一期），
 *  所以这里没有对应方法。 */
export interface AisepModelClient {
	query(sparql: string, target?: Target & { limit?: number }): Promise<QueryResult>;
	gate(target?: Target & { model?: string }): Promise<GateResult>;
	findings(target?: Target & { model?: string }): Promise<FindingsResult>;
	impact(focus: Iri, options?: Target & { mode?: ImpactMode; depth?: number; allowInvalid?: boolean }): Promise<ImpactResult>;
	diff(input: { repo?: string; head: string | { worktree: string }; base?: string; mainRef?: string; model?: string;
	              detail?: "summary" | "items" | "triples" }): Promise<DiffResult>;
	recordApproval(input: ApprovalInput): Promise<ApprovalResult>;
	setLayout(input: SetLayoutInput): Promise<SetLayoutResult>; // 视图布局（§5.20）
	callLog(input?: CallLogInput): Promise<CallLogResult>; // 只读调用日志（§5.17）
}

/** isError: true 的工具结果统一抛成它；code 取 §7.2。 */
export class AisepToolError extends Error {
	constructor(readonly code: string, message: string, readonly retryable: boolean,
	            readonly hint?: string, readonly details?: { findings?: Finding[] } & Record<string, unknown>) {
		super(message);
	}
}

/** F7：approvalState 是 IRI，不是字符串。 */
export const APPROVAL_STATE_IRI: Record<string, ApprovalState> = {
	"https://meta.linked.archi/core#Proposed": "Proposed",
	"https://meta.linked.archi/core#Approved": "Approved",
	"https://aisep.example/ont/aisep#Rejected": "Rejected",
	"https://aisep.example/ont/aisep#Superseded": "Superseded",
};
// 推导范围是口径 A（Albert 已定，#29 已实现，见规范 §6.6）：aisep:ApprovalRecord、aisep:AgentActivity、arch:Stakeholder 都没有 approvalState。
// 两条固定查询（D4：只是工作台的固定 SPARQL，不是新工具），缺省读主分支（"已批准、待合并"标记另按 ref=branch 读会话分支：选法同 ELEMENTS_QUERY，另加 arch:Model 实例本身，§2）、都排除 aisep:ApprovalRecord 与 aisep:AgentActivity 的实例
// （它们也是 arch:Element、也有 inModel 和 zh 名称，实测：采购例子里 approval-20261119-arch-baseline）：
// - ELEMENTS_QUERY（架构全景）：选有 arch:inModel 和 zh 名称的主语；arch:approvalState 用 OPTIONAL。缺失 → 显示"无批准状态"
//   （如 Stakeholder），**不**当作 Proposed：那个状态不是推导给出的，违背 P4。
// - PENDING_QUERY（待批准关口）：只选 arch:approvalState 为 arch:Proposed 的主语。
// elementsFromRows 改为读 Term.value，approvalState 有值时用 APPROVAL_STATE_IRI 映射；映射不到的 IRI 直接抛错。
```

`ao-sessions.ts` 的 `AgentSessionRow` 不变，**不新增任何 AO 接口或字段**：仓库路径和主分支由工作台的服务器进程启动参数 `--repo`、`--main-branch` 给出（§3.3），工作台调用时不传。P10 的上游接触面（`GET /api/v1/sessions` 及 `UPSTREAM.md` 已登记的字段）不扩大。代价：v1 一个工作台服务器进程只服务一个仓库，与 §1"不做多仓库项目"一致。

**替换路径**（每步一个可验证落点）

| 步 | 动作 | 验证 |
|---|---|---|
| 1 | `client.ts` 换成正式接口。`FixtureClient` 跟着实现新接口：`write()` 删掉，`recordApproval` 抛 `AisepToolError("READ_ONLY_FIXTURE", …)`；新增 `fixtures/diff-*.json`。fixture **由真实服务器对采购例子输出后落盘**，不手写 | `npm run typecheck`；基线 292 项 + fixture 测试 |
| 2 | 新增 `aisep/data/mcp-client.ts`：`McpModelClient`，用 `fetch` 向 `127.0.0.1` 发 JSON-RPC `tools/call`，按 **2026-07-28** 的形状：不发 `initialize`；请求头 `Content-Type: application/json`、`Accept: application/json, text/event-stream`、`MCP-Protocol-Version: 2026-07-28`、`Mcp-Method: tools/call`、`Mcp-Name: <工具名>`；`params._meta` 带 `io.modelcontextprotocol/protocolVersion`、`clientCapabilities`、`clientInfo`。把 `structuredContent` 转成类型，`isError` 转成 `AisepToolError`。**不加 npm 依赖**：`@modelcontextprotocol/sdk` 会改上游的 `package.json` 和锁文件（P10）。手写客户端只服务这一个版本；SDK 升级时由 T30 的契约测试先报警 | 单测：用录制的真实响应喂假 `fetch` |
| 3 | `AisepWorkbenchPage` 缺省 client：配置了服务器地址就用 `McpModelClient`，否则 `FixtureClient` 并保留"示例数据"提示 | 页面测试覆盖两条分支 |
| 4 | "改动元素"一栏：`AiActivitySection` 对每个有 `branch` 的行调 `diff({head: {worktree: row.branch}, detail:"summary"})`（缺省 worktree 模式），TanStack Query 键 `["aisep","diff","wt",branch]`，按固定间隔重取（工作区改动不改分支头，没有别的失效信号）；`WORKTREE_NOT_FOUND` → 改调 `diff({head: row.branch})`；`head.dirty` 显示"含未提交"，`incomplete` 显示"部分文件解析失败"；`REF_NOT_FOUND` 显示"分支不在模型仓库"，`baseHasModels` 与 `headHasModels` 都为 false 显示"此仓库无模型"，其他错误显示"暂不可用" | 页面测试覆盖 6 种状态（正常、含未提交、incomplete、退回引用模式、分支不在、无模型）+ 错误 |
| 4b | "架构全景"违规计数徽标：页面打开时调 `findings()`，`openViolations.count > 0` 显示徽标，点开列 `items` 并按 `focus` 高亮 | 页面测试：夹具植入 1 个遗留 L1 违规 → 徽标显示 1；0 违规不显示 |
| 5 | 关口页（新路由，在 `aisep/` 目录内，经已有的 `_shell.aisep.$.tsx` 壳）：差异图 + gate + 批准按钮 | 端到端：在临时仓库里批准，再查询到记录 |

---

## 9. 需要改动的规范条文（可直接替换）

已移至 [`docs/history/mcp-interface-mirrors.md`](history/mcp-interface-mirrors.md) 的「§9」，原文未改。这些改文已落入元模型规范（`docs/metamodel-spec.md`），现行条文以它为准。

---

## 10. 设计会话的拍板

已移至 [`docs/history/mcp-interface-records.md`](history/mcp-interface-records.md) 的「§10（含 §10.1、§10.2）」，原文未改。

---

## 11. 验收：每项主张怎么用可执行测试证明

已移至 [`docs/history/mcp-interface-mirrors.md`](history/mcp-interface-mirrors.md) 的「§11（验收表 T1–T43）」，原文未改。

**ADR-032 P2 出口对应的测试**（出口原文见 ADR-032「推进顺序」P2；测试在 `aisep-mcp/tests/`，出口的期望值以独立评审的探针为准，下列测试是契约回归）：

| 出口 | 测试 |
|---|---|
| ① 通用写工具写 `arch:inView` 仍被拒 | `test_view_write.py::test_inview_through_generic_tools_stays_refused` |
| ② 成员增删只改视图文件，元素文件 sha256 不变 | `test_view_write.py::test_update_touches_only_the_view_file_and_replay_is_a_no_op`、`::test_add_view_writes_exactly_one_new_view_file`、`::test_add_then_remove_gives_back_the_same_bytes` |
| ③ 第 4 款三种情形被拒，含经 `model_set_attributes` 改视点 | `test_view_write.py::test_update_view_without_exactly_one_inmodel_is_write_rejected`、`::test_update_cross_model_member_is_write_rejected`、`::test_update_am4_member_into_c4_view_is_write_rejected`、`::test_add_view_with_wrong_notation_member_is_write_rejected`、`::test_set_attributes_viewpoint_change_rechecks_members`、`::test_set_attributes_viewpoint_change_via_action_is_rechecked_too`、`::test_set_attributes_viewpoint_on_view_without_exactly_one_inmodel_is_write_rejected` |
| ④ 删视图后没有残留以它为宾语的 `arch:inView` | `test_view_write.py::test_remove_view_leaves_no_inview` |
| ⑤ 通用写工具与动作写 `models/<slug>/views/x.ttl` 仍被拒 | `test_view_write.py::test_inview_through_generic_tools_stays_refused`、`::test_only_the_views_dir_may_be_created`；`test_actions_invariants.py::test_action_file_parameter_cannot_reach_frozen_paths`（子目录负例） |
| ⑥ 被拒调用在调用日志里有对应行 | `test_view_write.py::test_call_log_has_view_and_member_iris_for_refused_and_cascaded_calls` |
| ⑦ `test_merge_check_inview.py` 照常通过 | `test_merge_check_inview.py`（整个文件） |

---

## 附录 A：三份草案的冲突与裁决

已移至 [`docs/history/mcp-interface-records.md`](history/mcp-interface-records.md) 的「附录 A」，原文未改。

## 附录 B：外部事实出处

已移至 [`docs/history/mcp-interface-records.md`](history/mcp-interface-records.md) 的「附录 B」，原文未改。

## 附录 D：工具 ↔ 规范 ↔ 原型追溯表

已移至 [`docs/history/mcp-interface-mirrors.md`](history/mcp-interface-mirrors.md) 的「附录 D」，原文未改。

---

## 附：评审与辩论记录（2026-11-20）

已移至 [`docs/history/mcp-interface-records.md`](history/mcp-interface-records.md) 的「附：评审与辩论记录（含第二、三、四轮）」，原文未改。

---

## 附：设计会话拍板记录（2026-11-20）

已移至 [`docs/history/mcp-interface-records.md`](history/mcp-interface-records.md) 的「附：设计会话拍板记录」，原文未改。

## 附：合并记录（2026-11-20）

已移至 [`docs/history/mcp-interface-records.md`](history/mcp-interface-records.md) 的「附：合并记录」，原文未改。

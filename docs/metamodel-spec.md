# AISEP 第二步：元模型规范（v0.4）

状态：§14 的 D1–D10 已于 2026-11-19 全部按建议拍板（ADR-011）；v0.3 = v0.2 + 三轮审计和第二次 GPT 评审之后补的 R1–R4、G1–G10，全部已在原型里实现并验证。v0.4 = v0.3 + “AI 进行中”的数据来源（ADR-013）：新增 `aisep:AgentActivity`（§6.7）、批准记录的 `aisep:activity`（§6.6）、MCP 的 `model.diff` 与 `governance.record_approval` 改动（§8.3）；AgentActivity 与 `model.diff`、`governance.record_approval` 已在《MCP Server 接口设计》中定稿（ADR-014）。v0.4 之后补入动作扩展（ADR-026）：新增扩展模块 ext-actions（§6.9），动作定义建进元模型，MCP 增加 `model.list_actions`、`model.apply_action`（§8.3）。依据：`spike-linked-archi/spike-result.md`（第一步结论）、《方法论总纲（草案1）》§6/§6a、《AISEP 架构原则》、`adr/`（ADR-003/004/007/008/009/010）。
基线：Linked.Archi core 0.7.0 + ArchiMate 4.0（vendored，按 SHA256 锁定）。命名空间：字典（模块本体）根是占位符 `https://aisep.example/`，等第一次正式给外部用之前再换；模型根按模型可配置，没登记的用 `https://aisep.example/model/`（§3，ADR-036）。
原型：`metamodel-prototype/`（179 项测试全部通过，详见 [`docs/history/metamodel-spec-prototype-and-revisions.md`](history/metamodel-spec-prototype-and-revisions.md) 的「§15」）。修订与辩论记录见同一文件的「附 B」，已知限制见本文附 C。

## 0. 一页摘要

- **底座照搬 Linked.Archi core**：元素 `arch:Element`、关系 `arch:QualifiedRelationship`、视图 `arch:View`、容器 `arch:Model`、记法清单 `arch:Metamodel`。AISEP 不发明新的原语。
- **枢纽记法 ArchiMate 4.0**。其他记法用 `rdfs:subClassOf`/`subPropertyOf` 挂到 4.0 上，这层对齐**由 AISEP 自己写**（ADR-010）。例外是 C4：它与 4.0 是双模型，不挂到 4.0 上，两边用 `arch:refines` 关联（§6.8，ADR-025）。
- **AISEP 自己补的部分**：闭世界规则、写入层（只写限定关系）、记法混用规则、`refines` 层级规则、按模块划定校验范围、影响分析口径（作为数据）、批准记录（ADR-009）、验证扩展、代码追溯扩展、动作定义（ADR-026）、IRI 与版本策略。
- **对外形态**：以上能力都通过 MCP Server 暴露（ADR-008）；本规范定义它的语义契约（§8.3）。
- **第一批模块**：ArchiMate 4.0（枢纽）、BPMN、UML（子集）、DDD（新建，基于 Context Mapper CML）；扩展：治理与批准、架构决策（ADR）、质量、验证、代码追溯、动作（ext-actions，ADR-026）。

## 1. 架构原则如何落到元模型

| 原则 | 元模型里的硬规则 |
|---|---|
| 一 单一事实来源 | 一个事物在一种记法里只有一个节点；不同记法里的表示用 `arch:refines` 按层级连接（§7.2）。关系只存限定关系资源（§8）。`approvalState` 由批准记录推导，不手填（§6.6）。 |
| 二 模型即资产 | 模型是 Git 里的 Turtle 文件；所有能力都可以从命令行或 MCP 调用，可以进 CI（§10）。 |
| 三 全程可追溯 | 跨记法连接只有固定几种（§7.1）；影响分析口径定义成数据（§9）。 |
| 四 标准优先 | 优先复用 ArchiMate 4.0、BPMN 2.0、UML 2.5、CML、OSLC、SPDX、PROV-O；AISEP 自己定义的部分本身也是带版本的模块（§5）。 |
| 五 自动执行，人工把关 | 校验分层，自动运行（§10）；五个关口的批准是模型里的实体（§6.6）。 |

## 2. 存储与引擎

- **一个模型 = 一个目录 = 一个命名图**：`models/<model-slug>/*.ttl`，目录里可以按记法拆成多个文件；图 IRI = 模型 IRI；每个成员都写 `arch:inModel`。
- **目录**（第三步落地）：`vendor/`（上游，只读）、`modules/<模块>/`（AISEP 的本体、shapes、对齐、测试）、`models/`、`build/`（生成物，不提交）。
- **引擎分工**：pyoxigraph 负责存储、查询、读 RDF 1.2、L1/L2 检查；pyshacl 只跑 SHACL Core 和能通过它语法检查的 SPARQL 约束（不能含 `MINUS`，不能含 `SERVICE` 字样）。
- **作者写的 Turtle 里禁止出现 `rdf:reifies` 和 `<<( )>>`**。

## 3. 标识（IRI）策略

| 对象 | 格式 | 例子 |
|---|---|---|
| AISEP 模块本体 | `{base}ont/{module}#` | `https://aisep.example/ont/ddd#BoundedContext` |
| 模型 | `{模型根}{model-slug}/` | `https://aisep.example/model/procurement/` |
| 元素 | `{model}{slug}` | `…/procurement/quoteApproval` |
| 关系 | `{model}rel-{源slug}-{直连谓词本地名}-{目标slug}`，重名时加 `-2`。直连谓词本地名取关系类最近的 `arch:unqualifiedForm`；类没有声明时取类本地名，首字母小写。 | `…/procurement/rel-supplier-assignedTo-quoteApproval` |
| 视图 | `{model}view-{slug}` | `…/procurement/view-quote` |
| 批准记录 | `{model}approval-{yyyymmddHHMMSS}-{slug}`（UTC；2026-11-20 前的存量记录按 `{yyyymmdd}` 命名，不改） | `…/procurement/approval-20261119-arch-baseline` |
| AI 活动 | `{model}activity-{yyyymmddHHMMSS}-{headCommit 前 7 位}`（UTC），重名时加 `-2` | `…/procurement/activity-20261120093015-9c41e07` |

- **模型根**（ADR-036）：默认 `https://aisep.example/model/`。`models/roots.json` 可以给单个模型登记别的根，格式 `{"models": {"<slug>": {"root": "https://…/", "purpose": "<用途>"}}}`，只写根与用途，不写个人信息；没有这个文件时全部模型用默认根。根是以 `/` 结尾的 https 网址，互不为前缀；一个模型只在自己的根下，同一个 slug 不能再用默认根。文件写坏是 L0 Violation。
- **没登记的根判错**（L1，规则名 `model-root`）：`models/` 下的源文件里，作主语的 IRI 与 `arch:inModel` 的取值都要在它那个模型的根下（默认根，或登记的根）；登记的根下的模型概念缺 `arch:inModel` 同样是 Violation（默认根下由 MembershipShape 查）。
- **读哪一份配置**：与所查的内容同源（工作区读磁盘，提交读它自己的树），不读工具所在检出的。合并检查另比目标分支与合并结果：目标分支上有模型在用的根不许删改（`model-root-changed`），给还没有的模型新增登记可以，走合并前评审。
- slug 用可读英文 camelCase。**一经创建不改**：改名只改标签。改标签经 `model.set_labels` 写入（§8.3）。IRI 由写入层生成（§8），不靠人记规则。
- 跨模型引用直接写对方的 IRI；被引用元素被删除时 L1 报错（原型已验证）。
- 修订历史交给 Git。
- 现有手写 IRI 不按本表重命名（slug 一经创建不改）；本表只约束写入层新生成的 IRI。
- 动作（ADR-026）：动作类型个体是 `{base}ont/aisep#Action{驼峰名}`（只在 `modules/ext-actions/catalog.ttl` 里声明，L3 EA1）；参数键是 `{base}ont/ext-actions#{参数名}`（即上表「AISEP 模块本体」一行，参数名 = `sh:path` 的本地名，不声明为属性）；动作的短 id 是 `dcterms:identifier`（`^[a-z][a-z0-9-]{0,63}\Z`），由 `model.apply_action` 用来调用。动作 IRI 与参数键同样一经创建不改。

## 4. 三原语骨架（AISEP 最小必填）

**元素**
- `rdf:type`：**恰好一个最具体的类**，必须是已加载模块里声明过的类，或者其子类链能回到已声明的类。允许额外断言它的超类（导入器常这样做，语义上是冗余的）；**不允许出现两个互不为超类的类型**。
- `arch:inModel`：恰好 1 个。只对模型根（默认根与登记的根，§3）下的 IRI 强制，避免误伤本体里的个体。
- 名称：`skos:prefLabel` **恰好一个 `@zh`**；英文名放 `skos:altLabel "…"@en`。上游 BPMN/UML 的 shapes 要求 prefLabel 最多一个，用这个办法两边都满足。junction、gateway、关系资源可以没有名称（`aisep:labelOptional`）。
- 可选：`skos:definition`、`arch:conceptOwner`、`arch:architectureState`。`arch:approvalState` **不手填**（§6.6）；`aisep:notation` 由类型推出，也不手填。

**关系**
- 一个限定关系资源（`am4:Serving` 等），带 `arch:source`、`arch:target`、`arch:inModel`，各恰好 1 个。
- 直连三元组由构建生成，**作者不写**（§8）。端点必须是某个模型里的元素，或者是关系（上游允许关系指向关系）。
- 必须遵守记法混用规则（§7.3）。

**视图**
- `arch:Diagram`/`arch:Catalog`/`arch:Matrix`，恰好一个 `arch:viewConformsToViewpoint`；成员用 `arch:inView` 指向视图。
- `arch:inModel` 必填（恰好一个）。声明视图放在 `models/<slug>/views/<视图 slug>.ttl`，成员三元组落在视图文件里，每个成员一个主语块 `<x> arch:inView <视图> .`（ADR-032 第 3 款）。
- 写入口（`model_add_view`、`model_update_view_members`、`model_set_attributes` 改视点）限制成员只来自本模型、成员记法与视点记法一致、关系成员的两端都在视图里（ADR-032 第 4 款，接口文档 §5.19）；手写 ttl 仍可能出现跨模型成员与记法不符，gate 不拒，由关口页的视图分组让人看见（ADR-032 P1b）。
- **布局**（ADR-032 第 6 款，P3）：声明视图可以有一个可选的布局覆盖层 `models/<slug>/views/<主干>.layout.json`，只存叶子成员画在哪里，不进语义模型（不是 `.ttl`，`model_query`、mergecheck 都不读）；不使用 core-vis（CC-BY-SA）。
  - 唯一不变式：布局不能增删、隐藏成员；成员含关系。缺坐标的成员照样画出（自动放置），存的宽高只能把框放大到不小于按标签算出的自然尺寸。
  - 命名：视图 IRI 是 `{模型基址}view-<主干>`，主干只用小写 `[a-z][a-z0-9-]*`；本地名不是 `view-*` 的视图暂不支持布局。
  - 格式 `aisep-layout/1`：顶层恰好 `format`、`nodes`、`view` 三个键；`nodes` 以成员的绝对 IRI（≤ 512 字符）为键，每条恰好 `x`、`y`、`w`、`h` 四个 JSON 整数，`0 ≤ x, y ≤ 20000`、`0 ≤ w, h ≤ 4000`，最多 2000 条。UTF-8 无 BOM；`NaN`/`Infinity`、重复键、小数与指数写法、`true`/`false` 都不合法。
  - 规范化写法（工具只写这一种）：各层键按码点序；顶层缩进 2 格、每个节点一行缩进 4 格，行内是 `{"h": …, "w": …, "x": …, "y": …}`；非 ASCII 写成小写 `\uXXXX`（BMP 以外写成代理对）；`nodes` 为空写成 `"nodes": {},`；文件以一个换行结尾。
  - 坐标空间：图坐标，左上为原点，嵌套成员也存相对视图原点的绝对坐标。C4 边界、部署节点这类外框不存，几何由子节点外扩内边距推出；布局里给外框的键忽略。
  - 关系可见：画出的连线（有布局时是两框之间不避障的直角折线）去掉被叶子框盖住的部分后，可见长度不足 15 个图单位，就算关系被藏住。
  - gate 布局校验（L1，规则名 `layout-*`，另有 `edge-crosses-node`（连线穿框）与 `layer-band-overlap`（ArchiMate 层带交叠）两条不带前缀；CLI 问题行以 `[<规则>] <路径>: ` 开头）：不是 UTF-8 JSON、不合格式、`view` 与路径不对应、不是 100644 普通文件（如符号链接）报 Violation；视图已不存在、视图不是 ArchiMate 或 C4 声明视图（`layout-notation-unsupported`，如 UML 视图，布局文件不用）、键不是成员或是外框、没有规范化、有成员缺坐标，以及在已存框上算出的几何问题（重叠、盖住一半以上、关系不可见、稀释、连线穿框、ArchiMate 层带交叠、C4 框落进不属于它的边界）只报 Warning，gate 仍 PASS。

**禁用**：`arch:partOfModel`、`arch:exposedInView`、`arch:contains`（L1 报错）。

**一个元素只属于一个记法**：它的所有类型（化简到最具体的那个之后）必须属于同一个记法模块；冗余的超类也只能来自本记法。跨记法的"混合类型"一律改用 `arch:refines`（L1 报错）。

**模型文件不能修改元模型**：模型文件里唯一允许出现的 schema 级三元组，是"单父类特化"，即 `:X rdfs:subClassOf <一个已声明的元素类>`，父类恰好一个，可以附带名称和定义。下面这些都在 L1 报错：声明属性或子属性、一个类有多个父类、以模块或上游术语为主语的三元组、在模型里写 `aisep:assertedShortcut`/`aisep:dependency`/`arch:unqualifiedForm`。这些注解只有写在模块文件里才生效。父类必须是 Language 或 Extension 模块里的**具体类**，不能是 `arch:Element`、`arch:QualifiedRelationship` 这类抽象根类。模型文件也不能往模块的概念表里添加成员（例如自造一个关口）。（原型审计发现：如果不加这条，模型文件可以绕过单一类型、禁手填 approvalState、派生捷径 Warning 等规则。）

**谓词也是闭世界**：模型文件里用到的每个谓词，必须是已加载模块或上游本体声明过的属性，或者在一个小白名单里（`rdf:type`、SKOS 名称与定义、`dcterms:isReplacedBy`、`owl:deprecated`、`prov:generatedAtTime`、`prov:startedAtTime`、`prov:endedAtTime`、`prov:wasAssociatedWith` 等）。两个模型元素之间的连接，必须是限定关系资源；能直接写成谓词的只有几种追溯属性（`aisep:approves`、`ad:relatedConcept`、`aisep:activity`、`prov:wasAssociatedWith` 等）；其中 `aisep:activity` 只能用在批准记录上、`prov:wasAssociatedWith` 只能用在 `aisep:AgentActivity` 上（L1 报错）。

**属性只能用在定义域上**（issue #67）：模块文件（`modules/**`）声明的 `rdfs:domain` 在 L1 强制，模型文件里用到某属性的主语，必须在源文件里声明为定义域类或其子类；写了几条定义域就要全部满足（RDFS 的交集），写成 `owl:unionOf` 类表的定义域满足其中任一类即可（如 `ddd:triggers`）。每个模块属性（`owl:ObjectProperty`、`owl:DatatypeProperty`、`rdf:Property`，不含 `owl:AnnotationProperty`）都必须声明定义域，取值是 IRI 或 `owl:unionOf` 的 IRI 列表，这是模块合约，由 pytest `aisep-mcp/tests/test_module_property_domains.py` 检查。`vendor/` 上游本体声明的定义域暂不强制（ADR-029）。（GPT 评审发现：如果不加这条，一个自定义谓词就能绕过全部关系规则。）

## 5. 模块体系

- 每个模块是一个 `arch:Metamodel` 清单，带这些属性：
  - `aisep:moduleKind` ∈ {Language, Extension, Alignment, Framework}。
  - 清单里的文件路径（`aisep:loads`、`aisep:toolingLoads`、`aisep:shapesFile`、`aisep:alignmentFile`、`aisep:impactFile`）一律写相对路径：以 `vendor/`、`modules/`、`models/` 开头的相对仓库根，其余相对本模块目录。写绝对路径（即使落在本模块目录内），用 `../` 跳出仓库根，或解析符号链接后落在仓库根之外 → 发现模块时报 `PARSE_FAILED`（`details.file` 为相对仓库根的路径），免得清单把本机路径或本机目录结构带进仓库，也免得 `gate` 顺着这些路径读到仓库外的文件（清单文件 `metamodel.ttl` 自身是符号链接的情形不在此列）。
  - `aisep:loads`：按加载顺序列出依赖的文件。
  - `aisep:toolingLoads`：本模块的工具区文件（ADR-030），可出现多次。照常解析（解析失败照旧 `PARSE_FAILED`），由本模块的 `aisep:shapesFile` 在 L3 本模块那一轮校验，但不进领域查询库，不参与领域判定（查询、其余 L1 规则、L2/L4、写工具、影响分析、guard 都看不到；只有 L1 `tooling-term-in-model`（§6.9）与 mergecheck 检查项 9 读它，用来拒绝越区写法）；归区由清单声明，不按路径或内容推断。只能列本模块目录（`modules/<本模块>/`）下的文件，解析符号链接后越界（别的模块、`vendor/`、`../`）→ 发现模块时报 `PARSE_FAILED`。同一文件若既在某模块的 `aisep:loads` 里、又在另一模块的 `aisep:toolingLoads` 里，按工具区处理，不进领域查询库。ext-actions 的 `onto.ttl`、`catalog.ttl` 列在这里。
  - `aisep:shapesFile`。
  - `aisep:alignmentFile`：只包含子类/子属性公理。
  - `aisep:impactFile`：影响分析口径的覆盖，必须在清单里声明才会生效。
  - `aisep:inheritsHubRules`：只对 Language 模块有意义，见 §10.2。
  - `aisep:notationLevel` ∈ {code, design, hub}，见 §7.2。
  - `aisep:ownsNamespace`。
  - `owl:versionInfo`（semver）。
- 模块文件声明的每个属性都要有 `rdfs:domain`（§4「属性只能用在定义域上」）。关系类的直连谓词（`arch:unqualifiedForm`）的定义域取该关系类定义里写明的源端类型。
- 对齐公理**只放在 AISEP 自己的图里**，不往第三方词汇文件里写。上游的 SKOS 映射文件原样保留，只当文档用。
- 每个模块都带 `tests/valid` 和 `tests/invalid`。原型的 8 个模块共 83 个用例，每条规则至少各有一个正例和一个负例。ext-actions 的正例只有一个（`tests/valid/catalog-loads.ttl`：清单 `aisep:toolingLoads` 列的 `catalog.ttl` 在本模块那一轮 L3 必须满足 EA1–EA11），每条 EA 规则各有负例。

## 6. 第一批模块

### 6.1 ArchiMate 4.0（枢纽，Language，level=hub）
- 原样使用 vendored 的 onto、shapes、relationship-tables、viewpoints。补丁：`am4:Grouping`、`am4:Location` ⊑ `am4:CommonDomainElement`（OWL 和分类表不一致，以分类表为准）。
- **"通用域风味"规则**（business/application/technology）：沿分派链推出，只用于查询和视图，不进校验。**未原型化。**
- 上游 `archimate4_principle-shapes` 里有 6 条约束 pyshacl 不接受，先不用。

### 6.2 BPMN（Language，`inheritsHubRules=false`，level=design）
- 采用完整的 `bpmn:`（`https://meta.linked.archi/bpmn/onto#`），不用 bpmn-lite。
- 对齐只升格上游标为 closeMatch 的项：Process/SubProcess ⊑ am4:Process；Event ⊑ am4:Event；SequenceFlow ⊑ am4:Triggering；MessageFlow ⊑ am4:Flow；DataObject ⊑ am4:BusinessObject；Collaboration ⊑ am4:Collaboration。
- **[D4]** Task、Lane 不升格（上游只标为 relatedMatch）。泳道和参与者与 am4 角色之间的对应，上游没有任何映射（v0.1 的说法有误）。BPMN 节点进入枢纽的唯一方式是 `arch:refines`（§7）。一个 BPMN 节点只要**被测试验证或被代码实现**，就必须经 refines 链连到继承枢纽规则的节点（am4 或 DDD）；否则 L4 报"追溯缺口"。（UML 节点同理。）
- 原型证实：任务 → 网关 → 任务的连线在本规则下通过；把同一份对齐放进 am4 校验则会误报。

### 6.3 UML（Language，子集，`inheritsHubRules=false`，level=code）
- 第一批：Class、Property、Operation、Association、Generalization、Interface、Component、Package、Activity、Action、StateMachine/State。
- 只对齐语义明确的：Interface ⊑ am4:ApplicationInterface；Activity ⊑ am4:Process；Generalization ⊑ am4:Specialization；Node/Device/Artifact/ExecutionEnvironment ⊑ 对应的技术层类。
- 多义的 `uml:Class`、`uml:Component` 不做子类对齐，只能通过 `arch:refines` 指向 DDD 或 am4 节点。

### 6.4 DDD（Language，新建，`inheritsHubRules=true`，level=design）
来源是 Context Mapper CML（Apache-2.0），概念用 `skos:exactMatch` 对到 CML 名和 jMolecules 注解；不复制 ddd-crew 的文字。

| DDD 概念 | ⊑ ArchiMate 4.0 | 备注 |
|---|---|---|
| Domain、ContextMap | Grouping | |
| Subdomain | Capability **[D2]** | `ddd:subdomainType` ∈ {Core, Supporting, Generic} |
| BoundedContext | ApplicationComponent **[D1]** | `ddd:contextType` ∈ {Feature, Application, System} |
| Team | BusinessActor | |
| Aggregate / Entity / ValueObject / ReadModel | DataObject | |
| DomainEvent | Event | |
| Command | Event **[D3]** | 可选 `ddd:payload` → DataObject，承载命令数据 |
| DomainService | Function | |
| ApplicationService | Service | |
| Policy | Process | |

| DDD 关系 | ⊑ am4 关系 | ArchiMate 4.0 关系表 |
|---|---|---|
| UpstreamDownstream（含 CustomerSupplier） | Serving | AC→AC：**只允许作为派生关系**（`permitsDirect=false`） |
| Partnership、SharedKernel | Association | |
| owns（BC → Aggregate） | Assignment | 可以直接画 |
| contains（Aggregate → Entity/VO） | Composition | 可以直接画 |
| implements（BC → Subdomain） | Realization | AC→Capability：只允许作为派生关系 |
| triggers（DomainService/Policy → Event） | Triggering | |

- **"派生捷径"规则**：ArchiMate 表里标为"只能派生"的关系，AISEP 默认在 L2 报 Warning。模块可以给自己的关系类声明 `aisep:assertedShortcut true`，表示"作为建模约定接受直接画"；这样不再报 Warning，影响分析也照常计入。DDD 的 UpstreamDownstream 和 implements 都这样声明。原因是派生引擎不在第一批范围内，上下游、实现子域这类关系又必须能直接写。
- DDD 自带的 shapes：CustomerSupplier 不允许 CF/OHS 角色；Partnership/SharedKernel 不带角色；每个 Aggregate 恰好 1 个根 Entity、恰好被 1 个 BC 拥有；暴露的 Aggregate 必须属于上游 BC。DomainEvent 名称用过去时的 Warning **未原型化**。

### 6.5 验证扩展（Extension）
- `aisep:TestCase` ⊑ `arch:Element`，**不挂到任何 am4 类下**。
- `aisep:Verification`（限定关系，TestCase → 任意元素），直连谓词 `aisep:verifies`。
- `aisep:AcceptanceCriterion` ⊑ `am4:Requirement`：通过 `am4:Aggregation` 从属于父需求（表里可以直接画），可选 `aisep:gherkin`。
- `aisep:Specification`「规格」⊑ `am4:Requirement`（模块 v0.5.0）：把组织层需求落到一个领域里去做的说法。可带 `aisep:priority`（EV9/EV10 的目标是 `am4:Requirement`，含其子类）；验收标准可以用 `am4:Aggregation` 挂在规格下（EV7 只要求父端是 `am4:Requirement`）。EV15：每条规格必须是一条 `aisep:Elaboration` 的目标，且源是组织层需求（`am4:Requirement`，但不是规格也不是验收标准）；只用普通聚合、组合挂着不算。
- `aisep:Elaboration`「具体化」⊑ `am4:Aggregation`（限定关系，组织层需求 → 规格，模块 v0.5.0），直连谓词 `aisep:elaboratedBy` ⊑ `am4:aggregates`。EV16：源必须是组织层需求，目标必须是规格。不叫「细化」：那是 `arch:refines`（§7.2）。影响方向见 §9。
- `aisep:TestResult`：`aisep:resultOf` → TestCase；`aisep:verdict` ∈ {Passed, Failed, Blocked, Skipped, Error}；`prov:generatedAtTime`。
  - 可选的运行出处（模块 v0.3.0）：`aisep:testedCommit`（被测提交，40 位小写十六进制字符串，写法同 `aisep:headCommit`）、`aisep:ciRun`（产出该结果的 CI 运行或作业的网址，如 GitHub Actions 的 run 或 job 网址，IRI）、`schema:codeRepository`（代码仓库网址，IRI），各至多一个（EV11–EV13）。`aisep:testedCommit`、`aisep:ciRun` 只能写在 TestResult 上（EV14）；提交锚点挂在每次运行的结果上，不改已批准的代码位置。
- `aisep:priority` ∈ {Must, Should, Could, Wont}（MoSCoW），挂在需求上。**只有 Must 级**的需求、规格或验收标准没有 TestCase 时，才算追溯缺口（L4）。
- 概念名用 `skos:exactMatch` 对到 OSLC QM/RM；不导入 OSLC。

### 6.6 治理与批准（Extension，ADR-009）
- `aisep:ApprovalRecord` ⊑ `arch:Element`。这是作者写的唯一治理事实。记录本身必须是模型元素（IRI，`arch:inModel` 指向一个 `arch:Model`），不能是空白节点，也不能是不属于任何模型的资源，否则 L1 报错，不参与推导；合并时另拒绝模型源文件里任何空白节点形式的批准记录或 AI 活动。字段：
  - `aisep:gate` ∈ {需求确认, 架构决策, 设计评审, 代码合并, 发布上线}，即架构原则五的五个关口（SKOS）；
  - `aisep:decision` ∈ {Approved, Rejected}；
  - `aisep:approvedBy` → 人（必须是 `arch:Stakeholder` 的实例，且不能是 `aisep:AIAgent`；AI 不能批准，原则五）；
  - `prov:generatedAtTime`；
  - `aisep:approves` → 一个或多个元素、模型或 ADR。允许集合：带 `arch:inModel` 的元素（不含 `aisep:ApprovalRecord`、`aisep:AgentActivity`、`arch:Stakeholder`）、`arch:Model` 实例、ADR（`ad:Decision`）；限定关系和视图不可被批准，它们的改动只计入所属模型、不计入端点元素（`aisep:Elaboration` 例外：它的增删与换源另计入它指向的规格，Albert 2026-12-05，ADR-016 补记）。目标必须写成 IRI：写成空白节点或任何字面量（含看起来像 IRI 的）的记录不合法（L1 报错，整条不参与推导）；目标存在但类型不在集合内的记录不合法（L1 报错，不参与推导；ADR-016）；目标不存在的按原口径处理（不因此报 L1）；
  - `aisep:evidence`（**必填**，恰好一个）：批准时那次校验报告对应的 git commit（40 位十六进制）或 `sha256:<64 位十六进制>`，证明"批准的是哪个版本"。经 MCP 写入时自动填写：取调用方给出的 headCommit（人评审的那个提交；有活动时等于该活动的 `aisep:headCommit`），写入层核对它与分支头之间只有批准提交：其间不得有合并提交，每个提交都恰好带一个值等于所新增记录 evidence 的 `AISEP-Evidence` trailer、恰好新增一个 `models/<slug>/governance/` 下的 `.ttl` 普通文件（不进子目录，不修改、不删除已有文件）、且源图只新增一条批准记录（可另带一条被它引用的 AI 活动；无修改、无删除）；该核对在提交前持锁复做一次，提交后父提交不是被核对的分支头时撤回。写入前在该提交上运行 `gate`，结论为 Approved 而 gate 未通过时拒绝写入。

    批准提交判据：一个提交只有一个父提交，恰好带一个 `AISEP-Evidence` trailer 且其值等于该提交新增记录的 evidence，相对父提交恰好新增一个文件（路径为 `models/<slug>/governance/<文件名>.ttl`，不在子目录，文件模式 100644），不修改、不删除已有文件，且相对父提交源图只新增一条批准记录，另可带至多一条被它引用的 AI 活动（无修改、无删除）；新文件里只能有这条记录及其活动，文件名等于记录 IRI 的本地名。批准记录的 evidence（有活动时即活动的 headCommit）到所在分支头之间只允许出现满足该判据的提交；evidence 等于分支头是其特例。写入时由写入层核对；合并进受保护分支前由 CI 用同一判据再核对一次（范围 `evidence..分支头`，不含合并提交本身），查本次合并新增的全部合法记录（同一合并请求内被同关口、`approves` 为其超集、时间（按时区归一化）更晚的新记录取代的除外）。合并时另要求：新记录的 evidence 必须是 40 位 commit，结论为 Approved 的新记录在 evidence 上运行 `gate` 须通过，生成时间不得晚于检查时的当前时间 5 分钟以上（不与可伪造的提交时间比）；被批准对象必须在 evidence 中存在，且其内容（模型按它自身、全部成员及以成员为端点的关系，ADR 按它及其直接引用的组成节点）在 evidence 与合并结果中必须相同；目标分支上已有的批准记录和 AI 活动不得修改或删除；修改目标分支上已批准的元素，或新增目标分支上已显示为批准但尚不存在的元素，须在同一合并请求里有新的、结论为 Approved 的合法批准记录覆盖（关口不限），且它须是该对象在合并结果中生效的那条记录；删除目标分支上已批准的元素一律拒绝（被批准过的元素只能退役，Q6④）；新增 AI 活动的 baseCommit、branch 须与按目标分支重算的值一致；合并请求头与合并结果的模型源文件里不得有空白节点形式的批准记录或 AI 活动；在合并结果上运行 `gate`。任一不通过即拒绝合并，须在新的提交上重新过关口。CI 通过后目标分支可能前进，执行合并的人在合并前用同一检查对当前目标分支头重算，不过不合。只含批准提交、至少新增一条批准记录、且新增的 AI 活动都被新记录引用的合并请求不要求再过关口，上述核对、`gate` 与人工合并批准照常；夹带其他提交的按普通合并请求处理。

    已在主分支上的提交只能批准发布关口，其他关口拒绝；判断时从被批准的提交沿第一父提交回溯、跳过批准提交，取得到的第一个提交（有效内容提交）。这类批准不直接提交到主分支：从被批准的那个提交拉短命分支，只提交这一条批准记录，经合并请求合入后删分支；这类记录只能经只含批准提交的合并请求合入，夹带其他提交的合并请求中出现即拒绝。这类批准不带 AI 活动；evidence 是被发布的主分支提交，必须是目标分支头的祖先，被批准对象在 evidence 到目标分支当前头之间不得被修改或删除（内容已变须重新选被发布的提交）。只有结论为 Approved 时被发布的提交才打 `release/{yyyymmdd}-{前 7 位}` 标签（或版本号标签 `release/v…`），Rejected 不打；标签是对外的发布指针，被发布提交的可达性由主线保证。

  - `aisep:activity`（可选，最多一个）→ 一条 `aisep:AgentActivity`（§6.7），表示这次批准针对的是哪次 AI 活动；必须是模型元素（IRI，带 `arch:inModel`），不能是空白节点。evidence 是 40 位 commit 时，必须等于该活动的 `aisep:headCommit`，否则 L1 报错。
  - 类型：approvalState 推导认 `aisep:ApprovalRecord` 的任何子类（不论声明在模块、vendor 还是模型文件里）。批准提交判据（下文）识别新增的记录与活动时，只认 `aisep:ApprovalRecord` / `aisep:AgentActivity`（§6.7）本类，以及同一模型目录 `models/<slug>/` 下模型文件声明的子类链；经 MCP 写入的记录一律用本类。用模块、vendor 或别的模型目录声明的子类做类型的记录，推导会认，但新增它的提交不是批准提交：合并检查按「不是批准提交」拒绝，只含它的合并请求按普通合并请求处理，发布批准也不认。
  - 文件：每条批准记录单独一个文件 `models/<slug>/governance/<记录本地名>.ttl`（同次写入的 AI 活动在同一文件）；批准只新增文件，不改已有文件。早先写在 `governance.ttl` 里的记录与人员不搬迁，`governance.ttl` 仍放 `arch:Stakeholder` 等治理类元素。
- **`arch:approvalState` 由构建推导**，只推导给可被批准的元素（元素部分与 `aisep:approves` 的允许集合一致；模型、ADR 只在有记录时有状态。第四轮 R4-5、ADR-016、ADR-017）：带 `arch:inModel` 的 `arch:Element`，不含限定关系、`aisep:ApprovalRecord`、`aisep:AgentActivity`、`arch:Stakeholder`，这几类没有 approvalState。取值：取（按时区归一化，不带时区的按 UTC）最近一条**合法**批准记录的结论（不合法的记录不参与推导，构建时报 Warning）；没有记录则为 Proposed；元素本身被合并、替换（带 `dcterms:isReplacedBy`，且目标必须是某个模型里的元素，否则 L1 报错，也不触发）则为 Superseded。`aisep:Rejected`、`aisep:Superseded` 是 AISEP 补的取值，上游只有 Proposed/Approved。同一元素有两条时间相同（按时区归一化后）但结论不同的记录时，L1 报"批准有歧义"。手填 approvalState，包括通过子属性间接写入，都在 L1 报错。
- 工作台只展示批准记录、触发新增批准记录，不保存状态（ADR-009）。
- 架构决策采用 vendored 的 `arch-decision`（ADR：Decision/Option/Force），用 `ad:relatedConcept` 连接元素。它的 shapes 读的是直连三元组，所以 L3 必须跑在构建后的图上（§10）。
- 质量：`arch:hasQualityMeasure` + ISO 25010 个体；补 `aisep:value`、`aisep:unit`、`aisep:target`、`prov:generatedAtTime`。

### 6.7 代码与交付追溯（Extension）
- `aisep:CodeLocation`：`schema:codeRepository`（命名空间统一用 `https://schema.org/`）、`aisep:path`、可选 `aisep:symbol`、`aisep:swhid`。
- `aisep:Implementation`（限定关系，CodeLocation → 设计元素），直连谓词 `aisep:implements`。
- `aisep:Deployable` ⊑ `am4:Artifact`，带 `aisep:packageUrl`（purl）。Artifact → ApplicationComponent 的 Realization 可以直接画。
- `aisep:AIAgent` ⊑ `arch:Element`、`prov:SoftwareAgent`（aisep-core 另声明 `prov:SoftwareAgent ⊑ prov:Agent`；不加载 PROV-O 本体）：执行任务的 AI 代理，按元素通则写名称和 `arch:inModel`。
- `aisep:AgentActivity` ⊑ `arch:Element`、`prov:Activity`（ADR-013、ADR-014）：一次**已完成**的 AI 活动。只在任务过关口时由 `governance.record_approval` 写入，与批准记录在同一次提交里；进行中的状态不进模型仓库。一个（sessionRef, headCommit, branch）只有一条，同一 head 过多个关口时复用；IRI 见 §3。字段：
  - `skos:prefLabel` 恰好一个 `@zh`（缺省"AI 活动：{分支}"，建议写任务标题），`arch:inModel` 恰好一个；活动必须是 IRI、`arch:inModel` 指向一个 `arch:Model`，不能是空白节点（否则 L1 报错）；
  - `prov:wasAssociatedWith` → 执行的代理，恰好一个，必须是 `arch:Stakeholder` 或 `aisep:AIAgent` 的实例；
  - `prov:startedAtTime`、`prov:endedAtTime`，各恰好一个 xsd:dateTime，开始不晚于结束（按时区归一化，不带时区的按 UTC）；
  - `aisep:sessionRef`：外部编排器的会话标识，非空字符串，恰好一个；对元模型不透明，不绑定 AO；
  - `aisep:branch`：分支短名（不含 `refs/heads/`），非空字符串，恰好一个；
  - `aisep:baseCommit`、`aisep:headCommit`：各恰好一个 40 位十六进制 commit，**只由写入层填写**：headCommit 是被批准的那个 commit（写入层核对它与分支头之间只有批准提交），baseCommit 是它与模型主分支的 merge-base。L1 只校验格式。
  - **不存"作用于哪些元素"**：由 `model.diff(baseCommit, headCommit)` 实时算出（§8.3）。
- 提交、构建、部署的溯源只定义词汇（PROV-O），不做接入。

### 6.8 C4（Language，`inheritsHubRules=false`，level=design；第一批之后由 PR #106 加入）
- 模块 `modules/c4`（`https://aisep.example/module/c4`）。需求与关口 A 的决定见 `docs/specs/c4-archimate4-dual-model.md` 和 `docs/specs/c4-archimate4-verification.md` §9.3，实施说明见 `docs/specs/c4-archimate4-step4.md`。
- **双模型**：ArchiMate 记录系统对企业意味着什么，C4 记录系统在技术上长什么样。同一事实只在一边记录，两边通过 `arch:refines` 关联（§7）。「同一事实只在一边记录」是建模约定，gate 不检查。C4 不是 ArchiMate 的视图，模块**不声明任何对齐公理**（没有 C4 ⊑ am4）。
- 词汇只用上游原样文件：`c4/onto`（人、软件系统、容器及其子类 Database/MobileApp/ClientSideWebApp、组件、外部人、外部系统；`c4:Using`、`c4:ContainerContainment`、`c4:ComponentContainment`；`c4:technology`），以及 `c4/structurizr`（部署节点、基础设施节点，`structurizr:Deployment`）。模块拥有这两个命名空间。另加载 `c4/viewpoints`（视点个体，不是元素或关系的词汇，命名空间不归本模块）：视图写了 `c4vp:` 视点时，供 L3 的视点核对与视图写工具用（ADR-032 P2）。上游 `c4/shapes`、`c4/structurizr-shapes` 原样运行。
- 跨模型关联：C4 元素 refines am4 元素（design → hub）。规则 R1–R9（`modules/c4/shapes.ttl`）：
  - R1：本方软件系统恰好 refines 一个 `am4:ApplicationComponent`，外部系统除外；一个组件至多被一个 C4 软件系统 refines。
  - R2：容器恰好属于一个软件系统。
  - R3：`c4:Database` 必须 refines 一个 `am4:DataObject`。按主锚唯一（§7.2），多个逻辑数据对象要先在 am4 侧聚合，数据库再 refines 聚合后的那个。
  - R4：不另写规则，由 §8.1 只写限定关系覆盖。
  - R5：跨容器的 `c4:Using` 必须写 `c4:technology`。
  - R6–R9 是 Warning：
    - R6：被 C4 软件系统或容器 refines 的 am4 组件，应直接或经一个 Role 执行 Function/Process。上游 am4 4.0 关系表中，组件只能直接分派到 Role 和 DataObject；分派到 Function/Process 必须经过 Role，直接画属于派生，见核实报告 §8 S10。
    - R7：这类组件（直接或经 Role）执行的行为所实现的服务，应能追溯到 Capability 或 Requirement。只检查追溯这一半，不检查服务是否被行为实现：没有行为实现的服务连不到 C4 元素，无法限定在 C4 所描述的系统内，所以不报（夹具 `r7-unrealized-service-not-checked-ok.ttl`）。
    - R8：一个 DataObject 至多有一个权威来源（被 ApplicationComponent 分派）。作用于全部 DataObject，不限于 C4 所描述的系统；模型中没有 C4 元素时同样生效（夹具 `r8-no-c4-elements-warns.ttl`）。
    - R9：每个 `c4:Component` 应恰好属于一个容器（一条 `c4:ComponentContainment`）。规范第 7 节没有这一条，是 AISEP 的补充（issue #122）；组件归属不唯一时 R5 会漏报。
- 不加载 c4 的 notation、deliverable-templates；不加载 core-vis、edgy（§12）。

### 6.9 动作（Extension，ADR-026）
- 动作是现有写工具的具名组合，参照 Palantir Foundry 的 Action type；只建定义，不在模型里建执行记录（ADR-013）；例外：服务端调用日志按 ADR-031 在模型外另记（接口文档 §3.6）。动作是推荐通道，直接编辑照旧允许；`gate` 与合并核对不知道改动是否经动作做的。
- `aisep:ActionType` ⊑ `sh:Parameterizable`（只作文档，不加载 SHACL 词汇，不参与推理），**不在 `arch:Element` 之下**：没有 `arch:inModel`，也没有批准状态。个体只在 `modules/ext-actions/catalog.ttl` 里声明才生效，IRI 形如 `aisep:Action<名>`（§3）。字段：`dcterms:identifier`（短 id，恰好一个）、`skos:prefLabel`@zh 恰好一个、`skos:definition`@zh 至多一个、`owl:versionInfo`（semver，恰好一个）、`sh:parameter`（参数）、`aisep:guard`（前置检查）、`aisep:steps`（步骤表，恰好一个、非空）。
- 参数：`sh:parameter [ sh:path <参数键> ; sh:datatype xsd:string 或 sh:nodeKind sh:IRI ; sh:optional true? ; sh:description @zh? ]`，只认这几个键。参数键在 `ont/ext-actions#`，不声明为属性，G7 照样拒绝模型文件把它们当谓词用。
- 前置检查：`sh:SPARQLAskValidator`（`sh:ask`、`sh:message`@zh、`dcterms:identifier`），ASK 为 true 即通过，参数以 `$名` 预绑定；不过则拒绝本次动作（`PRECONDITION_FAILED`，零写入），但它不是合法性定义，`gate` 不知道它（§8.3）。
- 步骤：`aisep:ActionStep`，`aisep:invokes` 五个基本动作之一（`aisep:BasicAddElement`、`aisep:BasicAddRelationship`、`aisep:BasicSetLabels`、`aisep:BasicSetAttributes`、`aisep:BasicRemove`，封闭集合，`skos:notation` 是对应 MCP 写工具名），每个入参一个 `aisep:binding` 空白节点（不写类型，按 `aisep:binding` 的值域是 `aisep:ActionBinding`，它是下面几个属性的定义域）：`aisep:argument` 加取值来源四选一（`aisep:constant`、`aisep:fromParameter`、`aisep:fromStep`、`aisep:modelOf`），列表型入参的一项另带 `aisep:attributePredicate`。
- 校验：L3 `shapes.ttl` 的 EA1–EA11（结构；EA1 的动作形状封闭，动作上不能写 `rdfs:subClassOf` 等其他三元组；EA10 防止动作词汇被写到模型元素上；EA11 禁止动作个体另带领域类型）；执行器每次读目录再判同样的结构，另判 SHACL Core 说不了的 X2–X10（表良构、入参名、引用、guard 能执行、id 唯一、空白节点不共享、两步作用于同一目标）。
- 工具区（ADR-030）：`onto.ttl`、`catalog.ttl` 列在清单 `aisep:toolingLoads` 里，不进领域查询库；列动作用 `model_list_actions`，`model.query` 查不到。**L1 `tooling-term-in-model`**：工具区文件里作主语、且领域区没有声明的 IRI（如 `aisep:ActionType`、`aisep:steps`、`aisep:ActionRemoveElement`），出现在模型源图的主语、谓词、`rdf:type` 宾语或 `aisep:approves` 宾语位置 → Violation。其他谓词的宾语位置刻意不在本规则范围内：那里的引用不让模型获得动作语义，谓词本身另由 G7 与其余 L1 规则约束。写工具的可实例化类表只读领域区，`aisep:ActionType` 按「未知类型」拒绝。
- 不采纳：Foundry 的 Function rule、side effects、action log、「默认只能经动作编辑」。

## 7. 跨记法追溯

### 7.1 跨记法连接只有三类
1. **枢纽关系**：am4 关系类（以及继承枢纽规则的 DDD 关系），两端都必须是枢纽可判定的元素。
2. **`arch:refines`**：同一事物在更细的记法里的表示（§7.2）。
3. **追溯关系**：`aisep:Verification`、`aisep:Implementation`、`aisep:approves`、`ad:relatedConcept`。

通用遍历：`?r a/rdfs:subClassOf* arch:QualifiedRelationship ; arch:source ?s ; arch:target ?t`，类型判断走 `rdf:type/rdfs:subClassOf*`。这条查询在构建后的图上运行（直连三元组已经归一化），所以不存在"漏掉作者手写的直连边"的问题。原型用一条完全不含记法专有谓词的查询，从 TestCase 出发走通了 21 条边、18 个节点：经过 am4、DDD 到达代码和可部署包；BPMN 和 UML 节点作为 refines 的叶子挂在路径旁边（它们是细化分支，不在主链上）。

### 7.2 `arch:refines` 的层级规则（同一性治理）
- **方向**：从细到粗，按 `aisep:notationLevel`：code（UML）→ design（DDD、BPMN、C4）→ hub（am4）。refines 必须指向**更高层级**的记法（可以跨级，例如 UML 直接指向 am4）；同级或同一记法内**禁止**使用（同记法内的细化用它自己的 Specialization/Composition）。refines 指向已废弃或已被替换的节点时，L4 报 Warning，提示把追溯链迁移到替换它的节点。同一节点在不同层级的锚点之间是否互相一致（例如 UML 类的 am4 锚点是否等于它 DDD 锚点的 am4 锚点），第一批不检查。
- **无环**：由层级方向保证。
- **主锚唯一**：一个节点对每种更高级别的记法**最多 refines 一个节点**。被 refines 的那个节点就是它在该层级的主锚。
- **合并与拆分**：两个节点要合并时，保留一个，另一个标 `owl:deprecated true` 并加 `dcterms:isReplacedBy`，追溯链迁移到保留的节点上；拆分时，原节点也标 deprecated。不使用 `owl:sameAs`，不使用多类型。

### 7.3 记法混用规则（修复原型审计的漏洞 H）
- 记法 N 的关系类（例如 `bpmn:SequenceFlow`），两端都必须是记法 N 的节点。
- 核心的通用关系 `arch:Association`、`arch:HasPart`、`arch:DependsOn`（core 0.7.0 新增，PR #103 补入）以及模型里对它们的特化也一样：只能连接同一记法的节点，或两个不属于任何记法的节点。
- C4 的关系类（`c4:Using`、`c4:ContainerContainment`、`c4:ComponentContainment`、`structurizr:Deployment`）同样只连 C4 节点。C4 与 am4 之间只能用 `arch:refines`（§6.8）。
- 不同记法之间只能通过 §7.1 的三类连接。
- am4 关系类的两端由 am4 矩阵判定；端点类型若属于 `inheritsHubRules=false` 的模块（例如 BPMN 任务），在矩阵里视为未知类型，直接报错，并提示改用 refines。

## 8. 写入层

### 8.1 只写限定关系
- 作者（人或 AI）只写限定关系资源。构建时，对上游或 AISEP 声明了 `arch:unqualifiedForm` 的关系类生成直连三元组；没有声明的，保持只有限定形式。
- L1 规则：源文件里出现直连三元组即报错，并给出改写建议（原型对 am4、DDD、BPMN 三种记法都已验证）。

### 8.2 删除与变更
- 删除元素：一并删除以它为端点的关系、指向它的 `inView`、它作为 refines 目标的关系；或者拒绝删除并列出引用。
- 改关系类型 = 删掉旧资源、新建一个，IRI 跟着变。
- 删除由 `model.remove` 执行（接口文档 §5.5）。删除集从目标开始，反复加入以删除集成员为 `arch:source` 或 `arch:target`、且与目标同属一个模型的限定关系，直到不变；删除集成员在本模型文件里作为主语的三元组全部删除。判据在模型源文件上算，不用构建后的图。外部引用中，`arch:inView` 与 BPMN 成员属性（flowElements、flowNodeRefs、lanes、laneSets）摘除；其他谓词（含批准、替换、追溯、`bpmn:default`）与跨模型引用（含别的模型里以目标为端点的关系）一律拒绝并列出，提示改用 `owl:deprecated` + `dcterms:isReplacedBy` 退役。批准记录、AI 活动、模型本身不能删除。默认不级联（有牵连即拒绝并返回计划），`cascade` 显式开启；支持 dryRun。删除后不得引入新的 L0–L2 违规，否则整体不写。按主语块编辑文本，编辑后必须与预期的图等价，否则不写。

### 8.3 MCP Server 语义契约（ADR-008）
| 工具 | 语义 | 对应层 |
|---|---|---|
| `model.add_element` | 生成 IRI（§3），写入恰好一个类型、inModel、zh 名称 | 写入前在候选图上跑 L0–L2，只拒绝新增的违规；结果逐条标明违规是写前已有还是本次新增 |
| `model.add_relationship` | 只写限定关系；先查记法混用规则和矩阵，不合法就拒绝写入并说明原因 | L1/L2 |
| `model.remove` | 按 §8.2 级联删除，或者拒绝 | L1 |
| `model.set_labels` | 只改名称（`skos:prefLabel` @zh）、英文名（`skos:altLabel` @en）、定义（`skos:definition` @zh），IRI、类型、关系不变；§3"改名只改标签"的写入口。批准记录、AI 活动不能改 | 写入前在候选图上跑 L0–L2，只拒绝新增的违规 |
| `model.set_attributes` | 改已存在元素或关系的其他属性：按谓词整体替换该谓词的全部值，或删除该谓词的全部值；IRI、类型、所属模型、关系端点不变，名称、英文名、定义不经它改（走 `model.set_labels`）。谓词合不合法由 L1 判定，不另设白名单。批准记录、AI 活动、模型本身不能改 | 写入前在候选图上跑 L0–L2，只拒绝新增的违规 |
| `model.list_actions` | 只读：列出 `modules/ext-actions/catalog.ttl` 里的动作（id、IRI、参数 schema、步骤、前置检查提示、definitionDigest）；坏定义只标无效，不影响其他动作 | —（执行器加载校验 X1–X10） |
| `model.apply_action` | 按动作 id 执行一个动作：各步写工具的计划函数依次规划，合并成一次写入，全有或全无；含删除步骤的动作须先 dryRun 再带 planDigest；前置检查不过则拒绝本次动作（零写入，dryRun 同样拒绝；计划没有任何改动时不跑），但它不是模型不变式：直接编辑、逐步调用写工具和 gate 都不受它约束；不在模型里留执行记录（服务端调用日志按 ADR-031 另记） | 写入前在候选图上跑 L0–L2（只判最终候选图），只拒绝新增的违规 |
| `model.check` / `model.validate` | L0–L2 / L3 | §10 |
| `model.gate` | 只读，原子执行 L0–L4，一份合并结论；提交、CI 与关口页只认它（G10） | L0–L4 |
| `model.query` | 只读 SPARQL，跑在构建后的图上（只含领域区，不含 `aisep:toolingLoads` 的工具区文件，ADR-030） | — |
| `model.impact` | §9 两种模式 | — |
| `model.findings` | L4；另返回 openViolations：同一份内容上 L0–L2 的全部违规（结构化发现项），供查看写入时被放过的遗留违规。openViolations 不新增层级，不计入 gate 结论 | L4（openViolations 复用 L0–L2） |
| `governance.record_approval` | 新增一条批准记录（不改状态字段）。顶层必填 branch、headCommit（有无活动都必填）；可选 expectedBaseCommit，只用于核对、不写入（不等于被拒收的 baseCommit）。写入层核对 headCommit 与分支头之间只有批准提交（无合并提交；每个提交恰好带一个值等于记录 evidence 的 `AISEP-Evidence` trailer、恰好新增一个 governance 目录下的 `.ttl` 普通文件、源图只新增一条批准记录（可另带一条它引用的 AI 活动）），提交前持锁复核。branch 不能是主分支；headCommit 已在主分支上（按有效内容提交判定，§6.6）时只接受发布关口、不接受活动信息；发布关口的 headCommit 必须在主分支上。可选活动信息只含代理、sessionRef、起止时间和标签：写入层算出 baseCommit，在同一次提交里写入 `aisep:AgentActivity`（分支、headCommit 取顶层值）并用 `aisep:activity` 关联；evidence 取调用方给出的 headCommit，generatedAtTime、baseCommit 由写入层填，不接受调用方传入 evidence、generatedAtTime、baseCommit。Approved 要求 evidence 处 gate 通过。每条记录新建一个 `governance/<记录本地名>.ttl`，只提交这一个路径，不跳过 pre-commit | L0–L2 + gate |
| `model.diff` | 只读。base 是 Git 引用（不给时取 head 侧 commit 与模型主分支的 merge-base）；head 有两种：Git 引用，或某分支检出的工作区（按分支名经 `git worktree list` 定位，只接受分支名，不接受路径）。工作区内容 = 该工作区模型目录下已跟踪 Turtle 文件的当前内容 + 未跟踪且未被忽略的新 Turtle 文件 − 已在工作区删除的文件。返回新增、修改、删除的元素和关系清单（按 IRI；同一 IRI 的三元组有变化算修改；改关系类型按 §8.2 表现为删除加新增）。比较的是两边模型源文件的并集图（构建前）；三元组在文件间移动、排版和注释变化不算修改。多个 merge-base 时报错，要求显式给 base。结果按 kind（element / relationship / view / governance / schema / other）分组计数；detail 取 summary / items / triples；标明 head 的种类、对应 commit 和工作区是否有未提交改动。工作区里某个文件解析失败时，结果标为不完整并列出失败文件，其余照常比较，失败文件里的主语不判为删除。无状态，不写任何东西，可从任意 worktree 调用 | L0 |

所有写操作都是 Turtle 文件的修改，进 Git；MCP 不保存任何不在文件里的状态，唯一例外是服务端调用日志（ADR-031：本机运维记录，不是模型或治理状态，不参与任何判定）。接口的具体设计见《MCP Server 接口设计》（`docs/mcp-interface.md`）。线上工具名把点换成下划线（`model.diff` → `model_diff`）。写工具只改工作区、不提交；`governance.record_approval` 例外，自己做一次只含 governance 文件的提交。`model.apply_action` 也一样只改工作区：一次动作是一次普通写入，不在模型里记录「执行过哪个动作」，服务端调用日志按 ADR-031 另记。

`model.diff` 同时服务两处：工作台"AI 进行中"区域（每个编排器会话按分支名算改动元素）和关口页的模型差异图，接口按这两个用途一起设计。"AI 进行中"缺省比较会话分支的工作区（含未提交改动），关口页差异图和批准只认已提交的 commit；前提是模型文件和会话改动的代码在同一个仓库、同一条分支上（见附录 C）。**不提供任何"上报进行中状态"的写工具**（ADR-013）。

## 9. 影响分析口径（作为数据）

每种关系类声明 `aisep:dependency` ∈ {Forward（目标依赖源）、Backward（源依赖目标）、Both、None}；子类继承父类，模块覆盖必须写在清单的 `aisep:impactFile` 里。

| 关系 | 依赖方向 | 读法 |
|---|---|---|
| Serving | Forward | 被服务者依赖服务者 |
| Realization | Both | 被实现者依赖实现者，实现者也必须符合被实现者 |
| Access | Backward | 行为依赖它访问的数据 |
| Assignment | Both | 执行者和行为相互依赖 |
| Composition | **Both** | 部分的存在依赖整体，整体的结构依赖部分（v0.1 写成 Backward，有误） |
| Aggregation | Backward | 整体依赖部分；部分可以独立存在 |
| Triggering、Flow、Influence | Forward | 下游依赖上游 |
| Specialization | Backward | 特化依赖泛化 |
| Association | None | 只在第 1 跳列出，标为"相关" |
| `arch:refines` | Backward | 细化方依赖被细化方 |
| `arch:DependsOn`（core 0.7.0） | Backward | 依赖方（源）依赖被依赖方（目标）；与 `am4:serves` ⊑ `arch:dependencyOf` 记为 Forward 同一口径 |
| C4 `c4:Using` | Backward | 使用方依赖被使用方（C4 的箭头从使用方指向被使用方，与 Serving 相反） |
| C4 `c4:ContainerContainment`、`c4:ComponentContainment` | Both | 同 Composition：容器、组件只属于一个上级，上级的结构依赖它们 |
| Structurizr `structurizr:Deployment` | Backward | 容器依赖它部署到的节点 |
| `arch:HasPart` | Backward | 同 Aggregation：从整体画向部分，整体依赖部分 |
| UML `uml:Dependency` 及其子类（Abstraction、Realization、InterfaceRealization、Usage、Deployment） | Backward | 源依赖目标：Dependency、Usage 是 client 依赖 supplier（UML 2.5.1 §7.7）；Realization 是实现依赖规格，不取 am4 Realization 的 Both；Deployment 是制品依赖它部署到的节点，同 `structurizr:Deployment` |
| UML `uml:Association` | None | 同 `am4:Association`：类元之间的结构连接，两端互不依赖 |
| UML `uml:Aggregation` | Backward | 同 `am4:Aggregation`：上游从整体画向部分（`uml:aggregates`），共享的部分可独立存在，整体依赖部分 |
| UML `uml:Composition` | Both | 同 `am4:Composition`：上游从整体画向部分（`uml:composedOf`），部分随整体删除，整体的结构依赖部分 |
| UML `uml:Include`、`uml:Extend` | Backward | Include 从基用例画向被包含用例，基用例并入并依赖被包含的行为；Extend 从扩展用例画向被扩展用例，被扩展用例不依赖扩展，扩展依赖它（UML 2.5.1 §18.2，按上游定义所引） |
| UML `uml:InformationFlow`、`uml:ActivityEdge`（ControlFlow、ObjectFlow 继承） | Forward | 同 Flow：信息项、控制令牌、对象令牌从源流向目标，下游依赖上游（§20.2、§15.2） |
| UML `uml:PackageImport`、`uml:PackageMerge` | Backward | 导入方按名字引用被导入包的成员；接收包并入被合并包的内容；都是源依赖目标（§12.2） |
| 决策 `ad:IncludesConcept` | Backward | 同 `arch:HasPart`：从方案画向它包含的模型概念（`ad:includesConcept` ⊑ `arch:hasPart`），方案依赖这些概念 |
| 决策 `ad:HasSelectedOption`、`ad:HasAlternative` | Backward | 从决策画向选中的方案、考虑过的候选方案：决策依赖它权衡过的方案，方案变了要重看决策 |
| 决策 `ad:AddressesForce` | Backward | 从方案画向它应对的驱动力或约束（`ad:Force`）：方案依赖它；与上一行相接，约束变了能走到决策 |
| 决策 `ad:RelatedConcept` | None | 上游定义「相关或受影响」没有给出方向，不传播；在第 1 跳两头都列出，标为"相关" |
| `aisep:verifies`、`aisep:implements` | Backward | 测试、代码依赖设计 |
| `aisep:Elaboration`「具体化」（验证扩展 v0.5.0） | **Both** | 组织层需求变了可能改坏它的规格，规格变了也可能不再满足它具体化的需求；不取父类 Aggregation 的 Backward。副作用同 Composition：从一条规格出发，第 1 跳到需求，第 2 跳会经需求走到同一需求下的兄弟规格 |

**两种模式**：
- **`depends`（默认）**：沿上表的依赖方向找，默认深度 3。回答"谁会被改坏"。
- **`ripple`**：声明为 Forward、Backward、Both 的关系类一律双向，默认深度 3。回答"谁可能要一起改"，范围更大。

两种模式下，声明为 None 和没有声明方向的关系类都不遍历，只在第 1 跳列为"相关"。没有声明方向的类由测试 `aisep-mcp/tests/test_impact_undeclared.py` 逐个列明（#181）：上游多出新类，或 `models/` 用到其中的类，测试就变红，要先定方向。

**模型有 L1/L2 违规时，impact 拒绝输出**（脏数据会污染影响结论），除非显式加 `--allow-invalid`，此时会在结果顶部打印警告。

spike 里 AI 试验用的 7 元素标准答案，其实是无向的 3 跳邻域，所以对应 `ripple` 模式。在原 spike 模型上，`depends` 模式得到 5 个元素（原型已验证）。v0.1 把"7 个元素"写成 `depends` 的回归用例，和表本身矛盾，已更正。

## 10. 校验分层

### 10.1 分层
| 层 | 做什么 | 引擎 | 何时跑 |
|---|---|---|---|
| L0 | 能解析 | pyoxigraph | 每次写入 |
| L1 | 闭世界：类型、必填项、禁用词汇、禁写直连三元组、禁手填 approvalState、悬空引用、记法混用、refines 层级、模块属性的定义域（§4） | pyoxigraph SPARQL | 每次写入 |
| L2 | 枢纽关系表查表 + 派生捷径 Warning | pyoxigraph + Python | 每次写入 |
| L3 | 完整 SHACL（含各记法自己的 shapes、闭合取值集）；视点不符（成员类型不在视点的 `arch:includesConcept` 里；`core-shapes.ttl` 对声明了 `arch:includesConcept` 的视点生效，如 ArchiMate、C4；Warning） | pyshacl，跑在**构建后的图**上 | pre-commit 和 CI |
| L4 | 发现项：追溯缺口（Must 级的需求或验收标准没有测试用例，Warning；它经 `am4:Aggregation` 聚合的任一目标（通常是验收标准）被验证也算有测试用例；`inheritsHubRules=false` 的记法（BPMN、UML、C4）的节点被验证或实现（`aisep:Verification`、`aisep:Implementation` 的目标），却没有 `arch:refines` 链连到 `inheritsHubRules=true` 的节点，Warning）、`arch:refines` 指向已弃用或已被替换的节点（v0.2.1 R4，Warning）、孤立元素、ADR-024 恢复条件②的提示（同一模型声明了两个及以上能当批准人的干系人，指向追踪 issue #141） | pyoxigraph | CI、关口评审 |

- 原型实测（采购例子，6 个文件）：L0–L2 用时 0.06–0.14 秒，L3 用时 4.7–5.6 秒，所以 **pre-commit 跑 L0–L3**。原型审计发现，有些错误只有一层能抓到（取值集只在 L3，直连三元组只在 L1），只跑其中一层就会漏。
- L2 只查枢纽矩阵。BPMN、UML、DDD 自己的规则都在 L3，不另建快速表。
- **统一入口 `gate`**：原子执行 L0–L4，给出一份合并结论；**pre-commit 和 CI 只认 `gate`**。check、validate 只用于开发时的快速反馈。（GPT 评审指出：分开跑会出现"validate 绿、check 红"的结论分裂。）
- **批准记录的合法性只有一个定义**，L1、L3 和 approvalState 推导共用同一个函数，避免三处判断标准不一致（原型第三轮审计发现过这种不一致）。

### 10.2 对齐公理和校验范围
- **L3 跑 am4 shapes 时**，数据图里放入：枢纽和核心模块、`inheritsHubRules=true` 的 Language 模块、**所有 Extension 模块**（例如 `Deployable ⊑ Artifact` 必须常驻，否则 Deployable 会逃过矩阵）的对齐公理。不放入 `inheritsHubRules=false` 的 Language 对齐。
- 其他每个模块的 shapes，在"源文件 + 构建出的直连三元组 + 本模块依赖"上单独运行。
- 工具区文件（`aisep:toolingLoads`，ADR-030）不进上面任何一轮领域数据图；只有声明它的模块那一轮，数据图是领域区文件 + 本模块工具区文件 + 模型。ext-actions 那一轮因此校验 `catalog.ttl`（动作目录），`catalog.ttl` 写坏会让 L3 报 EA1–EA11（ADR-026）。工具区文件只能在本模块目录下（§5 `aisep:toolingLoads`），不会把别的模块拉进依赖闭包，这一轮的依赖只来自枢纽模块和 `aisep:loads`、`aisep:shapesFile`、`aisep:alignmentFile`、`aisep:impactFile` 这些清单路径（#203 起；ADR-030 补记，#204）。
- 查询和影响分析加载全部对齐公理。

## 11. 版本与 vendoring
- `vendor/MANIFEST.json`：每个上游文件记录 URL、抓取时间、SHA256、许可证、`owl:versionInfo`。
- 升级上游是一次显式变更：抓取 → 生成差异报告 → 全部模块测试回归 → 人工批准（一条批准记录，关口为"架构决策"）。MVP 期间最后一步暂停：差异报告写进 PR，不要求批准记录（ADR-024）。
- `arch:modelConformsToMetamodel` 指向 AISEP 模块 IRI；AISEP 模块按 semver 发版。

## 12. 许可证立场
- AISEP 自己的本体和 shapes 用 CC-BY-4.0，`NOTICE` 里署名 Linked.Archi。
- 允许引入：CC-BY-4.0（Linked.Archi 的大部分文件，含 arch-decision）、Apache-2.0（CML、jMolecules、OSLC 的概念名）。
- 不引入：core-vis、edgy（CC-BY-SA）、ddd-crew 的文字（CC-BY-SA）。SPDX、OSLC 只用 `skos:exactMatch` 引用。

## 13. 不在第一批范围
Backstage 接入、TOGAF 内容元模型、ArchiMate 派生规则引擎、图形布局（ArchiMate、C4 声明视图的布局文件格式与 gate 校验已在范围内，见 §4「布局」；BPMN、UML、DDD 视图的布局，以及避障走线仍不在范围）、成本扩展、ADM 框架实例化（第三步）、CI/CD 实际接入。（C4 已于 PR #106 作为模块加入，见 §6.8；从 C4 模型生成视图已可用，见接口文档 §5.16；arc42 文档骨架尚未实现。）

## 14. 决策（2026-11-19 已拍板，全部按建议采纳，见 ADR-011）

| # | 决策 | 建议 | 主要备选 | 依据与影响 |
|---|---|---|---|---|
| D1 | BoundedContext ⊑ ? | ApplicationComponent | Grouping | 两者在矩阵里都只能派生出 Serving/Flow（v0.1 的论据有误，已更正）。按语义选：BC "封装行为和数据"，更贴近组件；选 Grouping 则 BC 只是边界，不能被分派行为 |
| D2 | Subdomain ⊑ ? | Capability，并把 implements 声明为派生捷径 | Grouping | 能力地图、热力图可以直接复用 |
| D3 | Command ⊑ ? | Event + 可选 payload DataObject | DataObject | DataObject 不能触发行为 |
| D4 | BPMN Task/Lane 是否升格 | 不升格；要追溯的节点必须 refines 到 am4 | 升格 | 升格的话 ArchiMate 里流程数量会膨胀 |
| D5 | 作者只写限定关系 | 是 | 两种都写 | 单一事实来源；原型已验证 |
| D6 | 多类型元素 | 只允许一个最具体类型，可附带它的超类 | 完全禁止 / 完全允许 | 兼顾导入器习惯和校验的可预测性 |
| D7 | 影响口径 | §9 表 + 两种模式 | 只用一种模式 | 决定所有影响分析的答案 |
| D8 | 跨记法连接只允许三类（§7.1/§7.3） | 是 | 允许各记法关系随意跨接 | 不这样定，就会出现审计 H 那样两套规则都管不到的漏洞 |
| D9 | refines 的层级方向与主锚唯一（§7.2） | code → design → hub | 不设层级 | 防环、防一个节点挂多个主锚、防同记法内滥用 |
| D10 | approvalState 由批准记录推导（§6.6） | 是 | 允许手填 | ADR-009 + 单一事实来源 |

## 15. 原型验证结果（`metamodel-prototype/`）

已移至 [`docs/history/metamodel-spec-prototype-and-revisions.md`](history/metamodel-spec-prototype-and-revisions.md) 的「§15」，原文未改。

## 附 A：可直接粘贴到《总纲（草案1）》的更新

已移至 [`docs/history/metamodel-spec-prototype-and-revisions.md`](history/metamodel-spec-prototype-and-revisions.md) 的「附 A」，原文未改。

## 附 B：修订与辩论记录

已移至 [`docs/history/metamodel-spec-prototype-and-revisions.md`](history/metamodel-spec-prototype-and-revisions.md) 的「附 B（含 B.1–B.3）」，原文未改。

## 附 C：已知限制（第一批不处理）

- `model.diff` 的 worktree 模式读的是会话分支检出的工作区：会话的工作区已被清理（只剩分支）时退回只比较已提交内容；工作区里写到一半的文件会让结果标为不完整（失败文件里的主语不计）。index（暂存区）与磁盘不同时以磁盘为准。
- 分支差异的前提是模型文件和会话改动的代码在同一仓库、同一分支；模型仓库独立时，编码会话的分支里没有模型差异。

- 同一节点在不同层级的锚点是否互相一致（UML 类的 am4 锚点是否等于它 DDD 锚点的 am4 锚点），不检查。
- Verification、Implementation 指向已被替换的节点时，不提示迁移；多步替换链（旧 → 中 → 新）只提示第一步。
- 模型里声明的类不能用 deprecated/isReplacedBy 退役（R1 只允许名称和定义）；合并、拆分模式只适用于实例。
- "通用域风味"推导规则（§6.1）、DomainEvent 过去时 Warning（§6.4）、`rm` 级联删除（§8.2）没有原型化，留给 MCP Server 实现。
- G7 的"元素间直连"白名单包含 BPMN 结构属性（flowElements、lanes 等）和 `arch:hasQualityMeasure`、`ddd:exposedAggregate`。这是为了让合法模型通过而做的判断，未经异构评审。
- PROV-O 不整体加载；aisep-core 只声明 `aisep:AIAgent`，另在其对齐文件里加 `prov:SoftwareAgent ⊑ prov:Agent` 一条（ADR-010），其余 PROV-O 术语不可用，G7 白名单不变。
- 历史批准的差异图和 gate 重跑依赖 headCommit 仍可达。模型仓库禁用 squash 合并和 rebase 合并，批准提交只经普通 merge 进受保护分支（ADR-014）；落实要同时做到：托管平台关闭 squash、rebase 两种 PR 合并方式，受保护分支禁止 force push、限制直接 push，PR 合并保留原提交（cherry-pick、rebase 都会生成新的 commit id）。这些是仓库托管平台的设置，元模型和 MCP 不检查；合并时校验已要求新记录的 evidence 是合并请求头的祖先（发布批准还须是目标分支头的祖先）。绕过它合入、或分支未合并就删除时，旧 commit 可能被 GC，历史批准无法重跑；管理员绕过分支保护、force push 后重开合并请求，同样可能让已合入记录的 evidence 不再可达。本仓库已于 2026-11-20 配置：只允许普通合并（关闭 squash、rebase），`main` 受保护（必需检查 `gate`、`mergecheck`、`pytest`，不要求分支最新、禁止 force push 与删除、管理员同样受约束）；未要求平台上的 PR 评审批准（个人仓库没有第二人评审）。合并条件见 AGENTS.md「分支与合并」第 2 条：必需检查通过，且由没参与实现的 agent 独立评审通过。
- 合并时校验（evidence 到分支头之间只有批准提交、已有记录不可改、已批准元素改动须重批、合并结果 gate 等）、批准专用合并请求的判定、发布标签检查由 CI 的 `mergecheck` 执行（脚本 `aisep/mergecheck.py`），本仓库已把它设为受保护分支的必需检查；元模型和 MCP 不检查 CI 是否配上。不开"要求分支最新"、不用合并队列（个人账号的 private 仓库用不了合并队列），目标分支前进后必需检查不会自动重跑，所以合并前由执行合并的人用同一检查对当前目标分支头重算；绕过它直接在网页上点合并时，合并结果 gate 可能只对旧主线有效，这是残余风险。重算与合并之间也没有原子绑定：平台合并只能锁合并请求头、锁不了目标分支头，重算通过后目标分支仍可能前进；由合并串行、合并前再比对目标分支头、合并后核验父提交并在不过时回滚来压缩，余下为残余风险。重算、复核、合并后核验三步已写进 AGENTS.md 的合并条款（ADR-017），但只靠执行合并的人照做，没有机制强制；第四轮负例（`test_merge_check_negatives.py`）不在 CI 里，涉及 mergecheck 的合并请求是否在本地跑过，同样只靠执行合并的人核对。
- 普通合并请求不要求带批准记录，未经批准的模型改动可以进主分支（推导为 Proposed，ADR-016）。主线提交只能批准发布关口，所以主线上的 Proposed 元素要过其他关口，须从主分支拉分支、先有一个非批准提交（可以是空提交）再批；这是已拍板规则组合（ADR-015 U4①、ADR-016）的已知限制。
- 元素级批准不覆盖以它为端点的限定关系：合并请求只改一条关系的端点（如换掉 target）时，被连接的已批准元素不须重批，合并后仍显示 Approved。要约束连接，须按模型批准（模型的比较范围含以成员为端点的关系）。这是有意的口径（第四轮 G4-4，用户拍板），否则每加一条代码追溯都会触发对设计元素的重批。唯一的特例是具体化（Albert 2026-12-05 拍板，ADR-016 补记）：`aisep:Elaboration` 写明规格答的是哪条需求，计入它指向的规格，已批准的规格被换挂到别的需求（改具体化的源，或删旧的加新的）、多挂一条或少挂一条，都要重批该规格；规格的其他关系（如到验收标准的聚合）仍按上句。
- 视图从属不计入元素：`arch:inView` 三元组计入视图、不计入元素（与接口文档 §5.8 一致），所以合并请求只改已批准元素的 `arch:inView`（把它放进或移出某张视图）时，该元素不须重批。视图不可被批准（R4-5）：视图属于某个已批准模型时，模型的比较范围能看到这个改动；视图在其他模型里时，没有检查项能看到。这是有意的口径（第四轮复评 R3，Albert 2026-11-21 拍板，ADR-017）。跨模型成员（视图属 A、成员属 B）这条残余风险在写工具路径上已关闭（ADR-032 P2 的写入拒绝），手写 ttl 仍可能出现，gate 不拒，由关口页的视图分组让人看见。
- 合并产生的悬空 `arch:inView`：一个分支删了元素 e，另一个分支把 e 加进某张视图，两边合并后留下 `<e> arch:inView <视图>`，e 已不存在；L0–L2 不报。`model_update_view_members` 的 `remove` 不要求成员还存在，可以清掉它。
- 手写在 A 模型目录里的 B 模型成员（`<B 的元素> arch:inView <A 的视图>` 写在 `models/A/` 下）会让 B 这个元素之后的 `model_set_labels`、`model_set_attributes`、`model_remove` 因「三元组有一部分在别的模型目录里」被拒（`PROTECTED_RESOURCE`）；经写工具加入的成员只来自本模型，不会出现这种情况。
- 进入受保护分支的批准记录 evidence 只能是 40 位 commit：`sha256:<64 位十六进制>` 形式 L1 合法，但合并时校验判断不了它与分支的祖先关系，一律拒绝；它只适用于不经合并进受保护分支的场合。
- `release/*` 标签由托管平台的 tag ruleset 禁止删除与移动（本仓库 2026-11-20 已配置规则集 `release-tags-immutable`：规则 deletion、update、non_fast_forward，无绕过者，管理员同样受约束；探针实测创建可以、强推移动与删除均被 GH013 拒绝）。规则集被停用或修改时，标签可被移动、删除，发布标签检查又只在合并时看一次，此时为残余风险。
- 发布批准的合并请求关闭未合并时，已推送的 `release/*` 标签不自动删除，由人清理；清理前它指向一个未合入主线的发布批准。因规则集禁止删除，清理须由仓库管理员临时停用规则集、删标签、再启用；规则集不设绕过者，是为了不让与人共用账号凭据的 AI 也能绕过。
- 写入层对工作区文件的"写前哈希核对"不是真正的比较并交换：不遵守写锁的外部编辑器或 Git 命令在核对与替换之间（毫秒级）写入的内容会被覆盖。
- `model.remove` 只检查本仓库：独立模型仓库里指向被删元素的引用看不到，删除后会在那边悬空。
- `governance.record_approval` 在"新建记录文件"与"提交完成"之间被杀，会留下未提交的记录文件；下次调用以 DIRTY_WORKTREE 报出，需人工清理。多文件写入同样不是崩溃原子的，由 gate 兜底。
- `model.remove` 对 BPMN 成员属性以外的引用一律拒绝，放开需要逐条进规范。`model.remove` 不改布局文件：被删元素留下的键是孤儿键，gate 给 Warning，下一次布局写丢弃。
- `tools/aisep.py` 需要 Python 3.12 及以上。
- C4 的 R5 只管容器之间（组件按所属容器算）的 `c4:Using`：容器调用外部系统、人使用系统等其他 `c4:Using` 不要求写 `c4:technology`（Albert 2026-11-27 定为不升级，§6.8）。
- C4 的 `c4:Database` 在 am4 侧按主锚唯一（§7.2）至多 refines 一个节点，R3 又要求这个节点是 `am4:DataObject`：一个独立治理、本身就是 am4 应用组件的数据库，无法同时 refines 该组件和它承载的 DataObject（Albert 2026-11-27 定为等真实用例再处理，§6.8）。

/* AISEP 工作台原型 · 第 1 块：顶层骨架（线框）
   - 只定信息架构、导航、页面区域划分、每块的数据来源与借鉴对象，不做真实数据和细节交互。
   - 结构（已定）：组织为容器，下分两条轴——资产轴（领域 → 模型 → 元素）与变更轴（一次 ADM 周期 → 关口 → AI 任务）。
     领域层界面预留、模型少时折叠；变更可横跨多个模型。借鉴来源见 ../references.md。
   - 零依赖：用本机静态服务打开 index.html，哈希路由。
   - 区域标签：蓝 = 数据来源（MCP 工具，workbench 画像）；紫 = 借鉴的软件；橙 = 待定。
   - 每块区域带编号（页面字母 + 序号，如 G3），共建时直接说「改 G3」。 */
(function () {
  'use strict';

  // ── 示例数据（只为骨架能点通，字段取自规范，内容取自 models/） ─────────
  const ORG = { name: '示例企业', repo: 'AISEP 仓库' };
  const MODELS = [
    { id: 'procurement', title: '采购', domain: null },
    { id: 'workbench', title: '工作台', domain: null },
  ];
  const CHANGES = [
    { id: 'quote-two-level', title: '报价二级审批', phase: '02 业务', done: 62, models: ['procurement'], gate: '架构关口 · 待你批准' },
    { id: 'approval-progress', title: '工作台批准进度展示', phase: '代码合并', done: 85, models: ['workbench'], gate: '已批准待合并' },
  ];
  const CHANGE_TABS = [
    { key: 'adm', title: 'ADM 引导' },
    { key: 'progress', title: '进度' },
    { key: 'gate', title: '关口' },
    { key: 'tasks', title: 'AI 任务' },
  ];

  // ── 线框区域 ─────────────────────────────────────────────
  let code = 'D', seq = 0;
  function R(area, title, o) {
    o = o || {};
    seq += 1;
    const tags = []
      .concat((o.src || []).map(s => `<span class="tag src">${s}</span>`))
      .concat((o.ref || []).map(s => `<span class="tag ref">借鉴 ${s}</span>`))
      .concat(o.todo ? [`<span class="tag new">${o.todo}</span>`] : []);
    const items = o.items ? `<ul>${o.items.map(i => `<li>${i}</li>`).join('')}</ul>` : '';
    const link = o.href ? ` onclick="location.hash='#${o.href}'" style="cursor:pointer"` : '';
    return `<section class="region" style="grid-area:${area}"${link}>
      <h3><span class="rid mono">${code}${seq}</span>${title}${tags.join('')}</h3>
      ${o.desc ? `<div class="desc">${o.desc}</div>` : ''}${items}
      ${o.actions ? `<div class="actions">${o.actions}</div>` : ''}
      <div class="stub"><div class="bar w80"></div><div class="bar w60"></div><div class="bar w40"></div></div>
    </section>`;
  }
  const grid = (cols, rows, areas, body) =>
    `<div class="grid" style="grid-template-columns:${cols};grid-template-rows:${rows};grid-template-areas:${areas.map(a => `'${a}'`).join(' ')}">${body}</div>`;
  const page = (title, purpose, body, extra) =>
    `<div class="page-head"><h1>${title}</h1>${extra || ''}</div><p class="page-purpose">${purpose}</p>${body}`;

  // ── 组织层页面 ───────────────────────────────────────────
  const orgPages = {
    dashboard: () => page('驾驶舱', '整个组织的一眼总览：在改什么、什么在等你、资产健康不健康。只放导向下一步的信息，细节点进去看。',
      grid('1fr 1fr 1fr 1fr', 'auto 230px 210px', ['k1 k2 k3 k4', 'chg chg inbox inbox', 'map map ai ai'],
        R('k1', '进行中的变更', { src: ['推导'], desc: '数量；点开变更列表', href: '/changes' }) +
        R('k2', '待你处理', { src: ['model_branches', 'model_gate'], desc: '收件箱未读数', href: '/inbox' }) +
        R('k3', 'AI 进行中', { src: ['AO 会话'], desc: '会话数（ADR-013：运行态读编排器）' }) +
        R('k4', '资产健康', { src: ['model_findings'], ref: ['Compass 记分卡'], desc: '各模型记分卡汇总', href: '/health' }) +
        R('chg', '进行中的变更', { src: ['推导'], ref: ['Linear Projects'], desc: '每行一次 ADM 周期：名称 · 当前阶段 · 加权完成度 · 涉及模型 · 关口状态；点行进变更工作区', href: '/changes/quote-two-level/adm' }) +
        R('inbox', '待你处理', { src: ['model_branches', 'model_gate'], ref: ['Linear Inbox'], desc: '待批准关口、AI 求助、需复核元素，最紧的排最上', href: '/inbox' }) +
        R('map', '企业地图缩略', { src: ['model_query'], ref: ['Ardoq', 'LeanIX'], desc: '领域 → 模型的格子，按 ArchiMate 分层显示元素数与已批准占比', href: '/map' }) +
        R('ai', 'AI 正在干的活', { src: ['AO 会话', 'model_diff'], ref: ['AO 看板「Working」'], desc: '每行一个编排器会话：代理、所属变更、状态、改动元素数（已实现）' })
      )),

    inbox: () => page('收件箱', '所有需要你本人动手或拍板的事，集中在一处。处理完就消失，不用到各页面去找。',
      grid('340px 1fr', '420px', ['list detail'],
        R('list', '待处理列表', { src: ['model_branches', 'model_gate', 'AO 会话'], ref: ['Linear Inbox', 'GitHub 通知'], desc: '类型：待你批准的关口 · AI 求助（Needs you）· 批准后被改动需复核 · 校验新增违规；按紧急度排序，可标已读 / 稍后' }) +
        R('detail', '预览', { desc: '选中一条在右侧预览，主操作直达（例：直接打开关口页批准）', actions: '<button class="btn primary">打开</button><button class="btn">稍后</button>' })
      )),

    map: () => page('企业地图', '企业有哪些架构资产：按领域和模型铺开，一眼看到哪里健全、哪里空白。',
      grid('1fr 300px', '460px', ['grid side'],
        R('grid', '领域 × 分层地图', { src: ['model_query', 'model_findings'], ref: ['Ardoq 地图', 'LeanIX Landscape', 'TOGAF Landscape'], todo: '领域层界面预留', desc: '行 = 领域 / 模型（领域未定义时按模型直接排）；列 = 动机 · 业务 · 应用 · 技术 · 实施迁移 · DDD · 代码 · 验证；格子里是元素数与已批准占比，点格子进模型浏览并按该层过滤', href: '/models/procurement' }) +
        R('side', '图例与筛选', { desc: '按批准状态、健康度、正被哪次变更改动筛选；正在被改的模型带变更标记' })
      )),

    log: () => page('治理日志', '组织级的「谁在什么时候批准了什么」：所有关口结论、批准记录、架构决策，按时间排。', grid('1fr 300px', '420px', ['tl side'],
      R('tl', '时间线', { src: ['model_query'], ref: ['TOGAF Governance Log', 'GitHub 审计日志'], desc: '每条：时间 · 关口（GateRequirements / Architecture / Design / Merge / Release）· 结论 · 批准人 · 证据提交 · 所属变更 · 批准的元素；ApprovalRecord 与 ad:Decision 混排，可筛选' }) +
      R('side', '筛选与导出', { desc: '按变更、模型、关口类型、时间筛选；导出为评审包' }))),

    health: () => page('校验记分卡', '把校验结果汇总成每个模型的健康度，再下钻到具体问题；每条问题能定位到元素、能派 AI 修。',
      grid('1fr 320px', '200px 300px', ['score score', 'table side'],
        R('score', '各模型记分卡', { src: ['model_findings', 'model_gate'], ref: ['Compass Scorecards', 'Cortex Scorecards'], desc: '每个模型一张卡：gate 结论 · Violation / Warning 数 · Must 级追溯缺口 · 孤立元素；领域层汇总（预留）' }) +
        R('table', '发现项列表', { src: ['model_findings'], ref: ['Polarion 覆盖率报告'], desc: '列：严重度 · 层（L0 / build / L1–L4）· 规则 · 焦点元素 · 文件 · 消息（原文英文，不翻译）；筛选：只看新增、只看某次变更' }) +
        R('side', '详情', { desc: '焦点元素小图 + 规则说明 + 规范条款', actions: '<button class="btn primary">派 AI 修复</button><button class="btn">在模型中查看</button>' })
      )),

    query: () => page('查询台', '跑仓库里的固定 SPARQL 查询，或临时写一条；作用域默认取顶栏当前选中的模型或变更。',
      grid('260px 1fr', '200px 260px', ['lib edit', 'lib res'],
        R('lib', '查询库', { src: ['docs/queries/*.rq'], todo: '参考待细查', desc: '固定查询列表，例：code-to-capability.rq' }) +
        R('edit', '编辑器', { desc: 'SPARQL 高亮、前缀补全；只读（服务端拒绝 SERVICE）', actions: '<button class="btn primary">运行</button>' }) +
        R('res', '结果', { src: ['model_query'], desc: '表格；限行与超时提示；IRI 列点开元素详情' })
      )),

    trace: () => page('追溯与影响', '两个问题：一个需求一路落到了哪些设计、代码和测试（追溯）；改一个元素会波及谁（影响）。也能从元素详情页直接进入。',
      `<div class="actions" style="margin-bottom:12px"><span class="chip-btn on">追溯</span><span class="chip-btn">影响分析</span></div>` +
      grid('260px 1fr', '420px', ['pick lanes'],
        R('pick', '选起点', { src: ['model_query'], desc: '搜元素或选一组需求；影响分析另选方向（depends / dependents）与跳数' }) +
        R('lanes', '追溯瓦片 / 影响图', { src: ['model_query', 'model_impact'], ref: ['Jama Live Trace Explorer', 'Jama Coverage Explorer'], desc: '按层排瓦片：需求 → 验收标准 → 流程（am4 / BPMN）→ 能力 / 子域 → 限界上下文 / 聚合 → UML 类 → 代码，测试类挂在旁边；瓦片间连线标覆盖率，缺口标红' })
      )),
  };

  // ── 变更轴 ───────────────────────────────────────────────
  const changesList = () => page('变更', '每一次变更就是一次裁剪后的 ADM 周期：从需求到代码合并，可横跨多个模型。关口、AI 任务都挂在它下面。',
    grid('1fr 300px', '420px', ['list side'],
      R('list', '变更列表', { src: ['推导'], ref: ['Linear Projects', 'Ardoq Scenarios', 'LeanIX Initiative'], todo: '变更如何存储待定', desc: '列：名称 · 当前 ADM 阶段 · 加权完成度 · 涉及模型 · 关口状态 · 负责人 · 更新时间；点行进变更工作区', href: '/changes/quote-two-level/adm' }) +
      R('side', '新建变更', { desc: '填目标与范围（涉及哪些模型），从「需求管理」阶段开始；之后由 AI 按阶段推进', actions: '<button class="btn primary">新建变更</button>' })
    ));

  const changeTabs = {
    adm: c => grid('300px 1fr 300px', '300px 260px', ['ring steps out', 'ring doc trace'],
      R('ring', '阶段环（第 1 层）', { ref: ['Visual Paradigm Guide-Through'], desc: `需求管理在中心，外圈 01 愿景 → 02 业务 → 03 数据 → 04 应用+技术 → 05 路线图；当前「${c.phase}」高亮；每段显示状态（未开始 / 进行中 / 待关口 / 已过关）`, items: ['裁剪：G 实施治理、H 变更管理不单设阶段，并入关口与进度', '「你在这里 / 下一步」指示'] }) +
      R('steps', '活动流程与步骤页（第 2、3 层）', { src: ['docs/adm/<阶段>/prompt.md'], ref: ['Visual Paradigm 步骤页'], desc: '活动：① 入口条件 → ② 访谈与输入 → ③ 派 AI 按模板产出 → ④ 自检（gate / findings）→ ⑤ 提交关口。步骤页左列步骤清单（当前加粗），每步含 说明 / 示例 / 执行 / 标记完成', actions: '<button class="btn primary">派给 AI</button><button class="btn">查看示例</button><button class="btn">标记完成</button>' }) +
      R('out', '本阶段应产出', { src: ['template.md', 'model_query'], desc: '模板「本阶段产出的模型元素」表：每类元素 应有 / 已有，缺的标出', items: ['am4:Capability 3 / ≥1', 'am4:ValueStream 0 / ≥1 ⚠'] }) +
      R('doc', '交付物', { src: ['template.md'], ref: ['VP 交付物泳道'], desc: '模板各章节的填充度与预览；交付物齐了才能提交关口；表格里的 IRI 可点进元素详情' }) +
      R('trace', '必需追溯', { src: ['model_findings'], desc: '模板「必需的追溯」逐条打勾，缺口来自 L4 发现项' })),

    progress: c => grid('1fr 1fr', '170px 280px', ['score score', 'phases board'],
      R('score', `加权完成度 ${c.done}%`, { src: ['推导'], ref: ['LeanIX 完成度'], desc: '完成度 = Σ(权重 × 子项分) ÷ Σ权重，向下取整。子项：应产出元素覆盖率 · 必需追溯覆盖率 · 关口是否通过；权重可调（默认 4 : 4 : 2，待定）' }) +
      R('phases', '各阶段', { ref: ['VP 活动打勾'], desc: '每阶段一条：三项子分 + 活动打勾数 + 关口状态' }) +
      R('board', '批准进度看板', { src: ['approval-progress', 'AO 会话'], ref: ['AO 看板'], desc: '泳道：AI 进行中 · 待你批准 · 已批准待推送 · 已推送待合并 · 已合入（四阶段已实现）' })),

    gate: () => grid('1fr 320px', 'auto 320px 220px auto', ['sum prog', 'diff list', 'tabs chat', 'bar bar'],
      R('sum', 'AI 摘要', { src: ['AgentActivity', 'AO 会话'], ref: ['GitHub PR 描述'], desc: '做了什么、依据什么标准（引用模板 / 原则 / ADR）' }) +
      R('prog', '批准进度', { src: ['approval-progress'], desc: '待批准 → 已批准待推送 → 已推送待合并 → 已合入（已实现）' }) +
      R('diff', '模型差异图', { src: ['model_diff', 'model_impact'], ref: ['Ardoq Visual diff'], desc: '主干 / 本变更 / 差异 三视点切换，节点位置不动；绿 = 新增、蓝 = 修改、红 = 删除、灰 = 未变；受影响上下游虚线；跨多个模型时按模型分组' }) +
      R('list', '差异清单', { src: ['model_diff'], ref: ['GitHub Viewed', 'Sparx 基线比较树'], desc: '按模型 → 记法分组的差异树，逐项勾「已看」，头部显示已看进度' }) +
      R('tabs', '校验与未决问题', { src: ['model_gate', 'model_findings', 'model_impact'], ref: ['GitHub Checks'], desc: '标签页：自动检查 · 关口专项清单 · 影响分析 · 遗留违规 · 代码改动（折叠）' }) +
      R('chat', '问 AI', { ref: ['CopilotKit'], desc: '就这个关口问「为什么这么设计」；回答引用元素可点' }) +
      R('bar', '决定', { src: ['governance_record_approval'], ref: ['GitHub Review'], desc: '批准 / 驳回 / 要求修改；结论写进治理日志；批准只由 Albert 本人做出', actions: '<button class="btn primary">批准</button><button class="btn">要求修改</button><button class="btn danger">驳回</button>' })),

    tasks: () => grid('1fr 320px', '420px', ['list side'],
      R('list', 'AI 任务', { src: ['AO 会话', 'model_diff'], ref: ['Linear Issues（可委派代理）', 'AO 看板'], desc: '本变更下的编排器会话：代理 · 任务 · 状态（Working / Needs you / In review / Ready）· 改动元素数 · 分支；共享键是分支名' }) +
      R('side', '派新任务', { ref: ['Port Self-service actions'], desc: '选阶段与模板，预填提示词，交给 AO 新建任务（工作台不直接写模型）', actions: '<button class="btn primary">派给 AI</button>' })),
  };

  function changePage(c, tab) {
    const tabs = CHANGE_TABS.map(t => `<a class="chip-btn${t.key === tab ? ' on' : ''}" href="#/changes/${c.id}/${t.key}">${t.title}</a>`).join('');
    const meta = `<span class="muted">${c.phase} · 完成度 ${c.done}% · 涉及模型 ${c.models.map(m => `<a class="mono" href="#/models/${m}">${m}</a>`).join('、')} · ${c.gate}</span>`;
    return page(c.title, `一次变更 = 一次裁剪后的 ADM 周期。下面四个标签页是同一次变更的不同侧面。`,
      `<div class="actions" style="margin-bottom:12px">${tabs}</div>` + changeTabs[tab](c), meta);
  }

  // ── 资产轴 ───────────────────────────────────────────────
  const modelPage = m => page(`${m.title} 模型`, '只读看模型：左边树找元素，中间按视图看图，右边看属性。要改就交给 AI，在某次变更里改。',
    `<div class="actions" style="margin-bottom:12px"><span class="chip-btn on">视图</span><span class="chip-btn">元素目录</span><span class="chip-btn">记分卡</span><span class="chip-btn">正在改它的变更</span></div>` +
    grid('260px 1fr 300px', '480px', ['tree canvas props'],
      R('tree', '模型树', { src: ['model_query'], ref: ['Archi 模型树'], todo: '参考待细查', desc: '记法（am4 / bpmn / ddd / uml / code / verification / governance）→ 元素类型 → 元素；搜索、按批准状态筛' }) +
      R('canvas', '画布', { src: ['model_query'], ref: ['Archi 视图', 'bpmn-js', 'React Flow'], desc: '视图标签：ArchiMate · BPMN · DDD 上下文图 · UML · 追溯；只读，缩放 / 平移 / 小地图；节点颜色按 ArchiMate 层，徽章表示批准状态' }) +
      R('props', '属性面板', { ref: ['Archi Properties'], desc: 'IRI、类型、中英文标签、批准状态、出入关系、所在文件', actions: '<button class="btn" onclick="location.hash=\'#/element/quoteApproval\'">打开详情</button><button class="btn">让 AI 修改</button>' })
    ));

  const elementPage = () => page('元素详情', '一个元素的完整档案：它是什么、连着谁、追溯到哪、谁批准过、正被哪次变更改动。全工作台任何地方点元素都到这里。',
    grid('1fr 300px', '110px 340px', ['head head', 'tabs side'],
      R('head', '头部', { ref: ['LeanIX Fact Sheet'], todo: '「需复核」印章待定', desc: '名称 · 类型 · 批准状态印章 · IRI（永久链接，可复制）· 所属组织 / 领域 / 模型 · 所在文件' }) +
      R('tabs', '内容标签页', { src: ['model_query', 'model_impact', 'model_findings'], ref: ['Backstage Relations'], desc: '概览 · 关系（标类型、可下钻、看全图可调深度 / 方向）· 追溯链 · 影响分析 · 批准历史（ApprovalRecord + AgentActivity）· 相关变更 · 发现项' }) +
      R('side', '侧栏', { desc: '快捷动作与相关元素', actions: '<button class="btn">让 AI 修改</button><button class="btn" onclick="location.hash=\'#/trace\'">追溯</button>' })
    ));

  // ── 路由 ─────────────────────────────────────────────────
  // 返回 { body(), code, active（侧栏高亮键）, crumbs }
  function resolve(path) {
    const seg = path.split('/').filter(Boolean);
    const org = { '': ['dashboard', 'D', '驾驶舱'], inbox: ['inbox', 'N', '收件箱'], map: ['map', 'W', '企业地图'], log: ['log', 'J', '治理日志'],
      health: ['health', 'F', '校验记分卡'], query: ['query', 'Q', '查询台'], trace: ['trace', 'T', '追溯与影响'] };
    if (seg.length <= 1 && org[seg[0] || '']) {
      const [k, c, t] = org[seg[0] || ''];
      return { body: orgPages[k], code: c, active: '/' + (seg[0] || ''), crumbs: [t] };
    }
    if (seg[0] === 'changes') {
      const c = CHANGES.find(x => x.id === seg[1]);
      if (!c) return { body: changesList, code: 'C', active: '/changes', crumbs: ['变更'] };
      const tab = changeTabs[seg[2]] ? seg[2] : 'adm';
      const tc = { adm: 'A', progress: 'P', gate: 'G', tasks: 'K' }[tab];
      return { body: () => changePage(c, tab), code: tc, active: '/changes/' + c.id, crumbs: ['变更', c.title, CHANGE_TABS.find(t => t.key === tab).title] };
    }
    if (seg[0] === 'models') {
      const m = MODELS.find(x => x.id === seg[1]) || MODELS[0];
      return { body: () => modelPage(m), code: 'M', active: '/models/' + m.id, crumbs: ['资产', m.title] };
    }
    if (seg[0] === 'element') return { body: elementPage, code: 'E', active: '/models/procurement', crumbs: ['资产', '采购', seg[1] || '元素'] };
    return resolve('/');
  }

  // ── 壳 ───────────────────────────────────────────────────
  const row = (href, label, active, extra) =>
    `<a class="nav-row${href === active ? ' active' : ''}" href="#${href}"><span class="ico"></span>${label}${extra || ''}</a>`;
  function sidebar(active) {
    const changes = CHANGES.map(c => row(`/changes/${c.id}`, c.title, active, `<span class="count">${c.phase}</span>`)).join('');
    const models = MODELS.map(m => row(`/models/${m.id}`, `${m.title} <span class="passive mono">${m.id}</span>`, active)).join('');
    return `<nav class="sidebar">
      <div class="brand"><span class="brand-mark"></span>Agent Orchestrator</div>
      <div class="nav-row upstream"><span class="ico"></span>Home<span class="count">上游</span></div>
      <div class="nav-row upstream"><span class="ico"></span>Board<span class="count">上游</span></div>
      <div class="org-switch" title="组织切换（借鉴 GitHub / Linear 的工作区切换器）">
        <span class="org-mark">企</span><span><b>${ORG.name}</b><br><span class="passive">${ORG.repo}</span></span><span class="passive" style="margin-left:auto">⌄</span>
      </div>
      ${row('/', '驾驶舱', active)}
      ${row('/inbox', '收件箱', active, '<span class="count alert">3</span>')}
      ${row('/map', '企业地图', active)}
      ${row('/log', '治理日志', active)}
      <div class="nav-label">变更 <span class="passive">· 在改什么</span></div>
      ${changes}
      ${row('/changes', '全部变更', active)}
      <div class="nav-label">资产 <span class="passive">· 有什么</span></div>
      <div class="nav-sub passive" title="领域层界面预留：元模型未定义领域，模型少时折叠在这里">未分领域 · 2 个模型</div>
      ${models}
      ${row('/health', '校验记分卡', active, '<span class="count">3</span>')}
      ${row('/trace', '追溯与影响', active)}
      ${row('/query', '查询台', active)}
      <div class="sidebar-foot muted">
        <div><span class="dot" style="background:var(--status-ready)"></span>MCP 已连接 · workbench 画像</div>
        <div class="passive mono" style="margin-top:2px">127.0.0.1 · Streamable HTTP</div>
      </div>
    </nav>`;
  }

  function topbar(crumbs) {
    return `<header class="topbar">
      <span class="crumbs" title="作用域：所有页面按它过滤（借鉴 GitHub 上下文切换、Azure DevOps Area）">${ORG.name} / ${crumbs.map((c, i) => i === crumbs.length - 1 ? `<b>${c}</b>` : c).join(' / ')}</span>
      <span class="spacer"></span>
      <span class="chip-btn" id="open-palette">搜索与命令 <kbd>⌘K</kbd></span>
      <span class="chip-btn" id="toggle-ai">问 AI <kbd>⌘J</kbd></span>
    </header>`;
  }

  function inspector(ctx) {
    return `<aside class="inspector" id="inspector">
      <div class="inspector-head">问 AI<span style="flex:1"></span><span class="chip-btn" id="close-ai">关闭</span></div>
      <div class="inspector-body">
        ${R('auto', '上下文条', { desc: `自动带上当前作用域「${ctx}」与选中元素；可移除` })}
        ${R('auto', '对话', { ref: ['Lovable 选择模式', 'CopilotKit'], desc: '点选页面上的区域或模型节点，作为引用带进对话；回答里引用的元素可点' })}
        ${R('auto', '输入框', { desc: '要改模型时，AI 在当前变更下起一个 AO 任务去改，不在这里直接写', actions: '<button class="btn primary">发送</button><button class="btn">派成任务</button>' })}
      </div>
    </aside>`;
  }

  // ── 命令面板 ─────────────────────────────────────────────
  const PALETTE = [
    ['驾驶舱', '页面', '/'], ['收件箱', '页面', '/inbox'], ['企业地图', '页面', '/map'], ['治理日志', '页面', '/log'],
    ['全部变更', '页面', '/changes'], ['校验记分卡', '页面', '/health'], ['追溯与影响', '页面', '/trace'], ['查询台', '页面', '/query'],
  ].map(([label, kind, href]) => ({ label, kind, href }))
    .concat(CHANGES.map(c => ({ label: `${c.title} · ${c.phase}`, kind: '变更', href: `/changes/${c.id}/adm` })))
    .concat(MODELS.map(m => ({ label: `${m.title} ${m.id}`, kind: '模型', href: `/models/${m.id}` })))
    .concat([
      { label: '报价审批 · am4:Process', kind: '元素', href: '/element/quoteApproval' },
      { label: '单笔超过10万需二级审批 · am4:Requirement', kind: '元素', href: '/element/reqTwoLevelApproval' },
      { label: '报价二级审批 · 架构关口', kind: '关口', href: '/changes/quote-two-level/gate' },
      { label: '新建变更', kind: '动作', href: '/changes' },
    ]);
  let sel = 0;
  function renderPalette() {
    const q = document.getElementById('palette-q').value.trim().toLowerCase();
    const items = PALETTE.filter(p => !q || p.label.toLowerCase().includes(q));
    sel = Math.min(sel, Math.max(items.length - 1, 0));
    document.getElementById('palette-list').innerHTML = items.map((p, i) =>
      `<div class="palette-item${i === sel ? ' sel' : ''}" data-href="${p.href}">${p.label}<span class="kind">${p.kind}</span></div>`).join('')
      || '<div class="palette-item muted">没有匹配项</div>';
    return items;
  }
  function setPalette(open) {
    const el = document.getElementById('palette');
    el.classList.toggle('open', open);
    if (open) { const i = document.getElementById('palette-q'); i.value = ''; sel = 0; renderPalette(); i.focus(); }
  }

  // ── 渲染 ─────────────────────────────────────────────────
  let aiOpen = false;
  function render() {
    const r = resolve((location.hash || '#/').slice(1) || '/');
    code = r.code; seq = 0;
    const body = r.body();
    code = 'X'; seq = 0;
    const side = inspector(r.crumbs.join(' / '));
    document.getElementById('app').innerHTML =
      `<div class="shell">${sidebar(r.active)}<main class="center">${topbar(r.crumbs)}<div class="page">${body}</div></main>${side}</div>` +
      `<div class="palette-back" id="palette"><div class="palette"><input id="palette-q" placeholder="搜页面、变更、模型、元素，或输入动作…"><div class="palette-list" id="palette-list"></div></div></div>`;
    document.title = `${r.crumbs[r.crumbs.length - 1]} · AISEP 工作台原型`;
    document.getElementById('inspector').classList.toggle('open', aiOpen);
    document.getElementById('toggle-ai').classList.toggle('on', aiOpen);
    document.getElementById('toggle-ai').onclick = () => { aiOpen = !aiOpen; render(); };
    document.getElementById('close-ai').onclick = () => { aiOpen = false; render(); };
    document.getElementById('open-palette').onclick = () => setPalette(true);
    document.getElementById('palette').onclick = e => {
      if (e.target.id === 'palette') return setPalette(false);
      const it = e.target.closest('.palette-item[data-href]');
      if (it) { setPalette(false); location.hash = '#' + it.dataset.href; }
    };
    document.getElementById('palette-q').oninput = () => { sel = 0; renderPalette(); };
  }

  document.addEventListener('keydown', e => {
    const mod = e.metaKey || e.ctrlKey;
    const pal = document.getElementById('palette');
    if (mod && e.key.toLowerCase() === 'k') { e.preventDefault(); setPalette(!pal.classList.contains('open')); return; }
    if (mod && e.key.toLowerCase() === 'j') { e.preventDefault(); aiOpen = !aiOpen; render(); return; }
    if (!pal || !pal.classList.contains('open')) return;
    if (e.key === 'Escape') setPalette(false);
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault(); const n = renderPalette().length;
      sel = (sel + (e.key === 'ArrowDown' ? 1 : n - 1)) % Math.max(n, 1); renderPalette();
    }
    if (e.key === 'Enter') { const items = renderPalette(); if (items[sel]) { setPalette(false); location.hash = '#' + items[sel].href; } }
  });
  window.addEventListener('hashchange', render);
  render();
})();

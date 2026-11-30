"""Write tools model_add_element, model_add_relationship, model_set_labels, model_remove, model_set_attributes
(docs/mcp-interface.md §5.1-5.3, §5.5, §5.10, §5.12).
Validation is the prototype's L0-L2 on the candidate graph (no second rule set); these functions only decide WHAT to
write and WHERE, then hand the edit to aisep.writer.transaction."""
import difflib, os, re

import pyoxigraph as ox

from aisep import core, roots, writer
from aisep.errors import AisepError

SKOS = core.SKOS
PREF, ALT, DEF = SKOS + "prefLabel", SKOS + "altLabel", SKOS + "definition"
IN_MODEL, SOURCE, TARGET = core.ARCH + "inModel", core.ARCH + "source", core.ARCH + "target"
SUBCLASS = core.NS["rdfs"] + "subClassOf"
MODULE_FILE = {"am4": "am4.ttl", "bpmn": "bpmn.ttl", "uml": "uml.ttl", "ddd": "ddd.ttl", "ext-code": "code.ttl",
               "ext-verification": "verification.ttl"}  # everything else -> governance.ttl (§5.1 table)
SLUG_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")
LABEL_MAX, DEFINITION_MAX = 200, 4000
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_TEXT_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029]")  # as _CONTROL, but tab, LF, CR pass
RDF_TYPE = core.A
LABEL_LIMITS = {PREF: LABEL_MAX, ALT: LABEL_MAX, DEF: DEFINITION_MAX}
UNSET = object()
# approval records and AI activities are append-only governance records; action definitions live only in
# modules/ext-actions/catalog.ttl (a model file typed aisep:ActionType is never an action, ADR-026 补记 2026-11-27).
# Since ADR-030 aisep:ActionType is a tool-zone class, absent from _classes, so on the add paths _resolve_class refuses it
# first (UNKNOWN_TYPE) and this set is the second line there; it still decides set_labels/set_attributes/remove on an
# existing subject, and takes over the add paths again should the class ever move back into the domain zone.
PROTECTED_TYPES = {core.AISEP + "ApprovalRecord", core.AISEP + "AgentActivity", core.AISEP + "ActionType"}
# views (ADR-032 P2, docs/mcp-interface.md §5.18-5.19)
VIEW, DIAGRAM = core.ARCH + "View", core.ARCH + "Diagram"
IN_VIEW, VIEWPOINT = core.ARCH + "inView", core.ARCH + "viewConformsToViewpoint"
AM4VP, C4VP = core.NS["am4vp"], "https://meta.linked.archi/c4/viewpoints#"
# viewpoint namespace -> notation (Language module); no module owns a viewpoint namespace, so core.owner cannot say it.
# views.py dispatches on the same prefixes for reading (merging the two is deferred until a third row appears).
VIEWPOINT_NOTATION = {AM4VP: "am4", C4VP: "c4"}
C4_VIEWPOINTS = ("SystemContext", "ContainerDiagram", "ComponentDiagram")  # not C4Deployment: no declared deployment view
VIEW_MEMBERS_MAX = 200


# ---------------------------------------------------------------- helpers

def _no_extra(extra):
    """Unknown arguments are a tool execution error naming them, not a TypeError (§3.1, contract of the S4 tests)."""
    if extra:
        raise AisepError("INVALID_ARGUMENT", f"不接受的参数：{', '.join(sorted(extra))}",
                         details={"rejectedFields": sorted(extra)})


def _bad(field, msg):
    return AisepError("INVALID_ARGUMENT", msg, details={"rejectedFields": [field]})


def _model(ws, ctx, model):
    """A bare slug or the full model IRI (with or without its trailing '/'); anything path-like is an argument error,
    and the slug must name an existing models/<slug>/ directory with exactly that spelling (case-insensitive file
    systems would otherwise accept 'Procurement')."""
    slug = core.model_slug(model, ctx.roots)
    mdir = os.path.join(ws.root, "models")
    if slug not in (os.listdir(mdir) if os.path.isdir(mdir) else ()) or not os.path.isdir(os.path.join(mdir, slug)):
        raise AisepError("MODEL_NOT_FOUND", f"没有模型 {model}（models/{slug}/ 不存在）", details={"model": model})
    return slug, ctx.roots.model_iri(slug)


def _slug_of(ctx, model_iri):
    """The slug of the model an arch:inModel value names; an IRI under no registered root is refused (ADR-036)."""
    tail = ctx.roots.tail(model_iri)
    if tail is None:
        raise AisepError("WRITE_REJECTED", f"模型 {model_iri} 不在登记的模型根下（{roots.FILE}），已拒绝")
    return tail.strip("/")


def _check_text(field, v, limit, allow_newline=False):
    """Labels are one line of plain text: no control or line-separator characters (a label must not be able to forge a
    separate line in a tool's text output, SEC-7), at most `limit` characters. A definition may hold newlines."""
    bad = _CONTROL.search(v.replace("\n", "") if allow_newline else v)
    if bad:
        raise _bad(field, f"{field} 不能含控制字符或换行（U+{ord(bad.group()):04X}）")
    if len(v) > limit:
        raise _bad(field, f"{field} 最长 {limit} 个字符（现为 {len(v)}）")


def _expand_term(ctx, name, field):
    """core.expand, but a '_:' name is refused: it would be expanded into an IRI, never a blank node."""
    if isinstance(name, str) and name.startswith("_:"):
        raise _bad(field, f"{field} 里不能用空白节点 {name}（写工具只写 IRI 或字面量）")
    return core.expand(ctx, name)


def _escape_cr(text, triples):
    """writer.term leaves U+000D raw, which a short string may not hold: escape it in the rendered text of the literals
    being written (step 6, graph equivalence, still judges the result)."""
    for body in {writer.term(ox.Literal(t.object.value), {}) for t in triples
                 if isinstance(t.object, ox.Literal) and "\r" in t.object.value}:
        text = text.replace(body, body.replace("\r", "\\r"))
    return text


def _value_term(ctx, v, field):
    """The `value` shape shared by model_add_element's attributes (§5.2) and model_set_attributes' set (§5.12):
    {iri} or {value, datatype?, lang?}; lang and datatype exclude each other, both are non-empty, and a literal holds no
    C0/C1 control character other than tab, LF and CR, nor U+2028/2029 (NUL would turn the .ttl into a binary file)."""
    if set(v) == {"iri"}:
        return ox.NamedNode(_expand_term(ctx, v["iri"], field))
    if "value" not in v or not set(v) <= {"value", "datatype", "lang"}:
        raise _bad(field, f"{field} 的 value 须为 {{iri}} 或 {{value, datatype?, lang?}}")
    if "lang" in v and "datatype" in v:
        raise _bad(field, f"{field} 的 value 不能同时给 lang 和 datatype")
    if "lang" in v and not v["lang"]:
        raise _bad(field, f"{field} 的 lang 不能为空")
    if "datatype" in v and not v["datatype"]:
        raise _bad(field, f"{field} 的 datatype 不能为空")
    o = ox.Literal(v["value"], language=v["lang"]) if "lang" in v else \
        ox.Literal(v["value"], datatype=ox.NamedNode(_expand_term(ctx, v["datatype"], field))) if v.get("datatype") else \
        ox.Literal(v["value"])
    bad = _TEXT_CONTROL.search(o.value)
    if bad:
        raise _bad(field, f"{field} 的值不能含控制字符（U+{ord(bad.group()):04X}）")
    return o


def _pfx(ws, f, model_iri):
    """Prefixes for rendering into file f: the file's own, else the prototype's, plus ':' = the model namespace."""
    p = dict(core.NS)
    p[""] = model_iri
    p.update(writer.file_prefixes(ws.text(f)))
    return p


def _classes(ctx):
    """Declared classes: owl:Class / rdfs:Class in module graphs + model-declared specialisations (R1)."""
    onto = {c for (c,) in ctx.rows(f"SELECT DISTINCT ?c WHERE {{ GRAPH ?g {{ ?c a ?k }} {ctx.onto_graph_filter()} "
                                    "VALUES ?k { owl:Class rdfs:Class } }")}
    model = {c for (c,) in ctx.rows(f"SELECT DISTINCT ?c WHERE {{ GRAPH ?g {{ ?c rdfs:subClassOf ?d }} {ctx.src_graph_filter()} }}")}
    return onto | model


def _resolve_class(ctx, name, field="type"):
    try:
        iri = core.expand(ctx, name)
    except AisepError:
        iri = None
    known = _classes(ctx)
    if iri not in known:
        want = name.split(":")[-1].split("#")[-1].lower()
        cands = sorted(known, key=lambda c: -difflib.SequenceMatcher(None, want, c.rsplit("#", 1)[-1].rsplit("/", 1)[-1].lower()).ratio())
        raise AisepError("UNKNOWN_TYPE", f"{name} 不是已加载模块声明的类", hint="从 details.candidates 里选一个",
                         details={"candidates": [core.short(c) for c in cands[:5]], "rejectedFields": [field]})
    abstract = {c for (c,) in ctx.rows(f"SELECT ?c WHERE {{ GRAPH ?g {{ ?c arch:isAbstractClass true }} {ctx.onto_graph_filter()} }}")}
    if iri in core.ABSTRACT_ROOTS or iri in abstract:
        raise AisepError("ABSTRACT_TYPE", f"{core.short(iri)} 是抽象类，不能直接实例化", details={"rejectedFields": [field]})
    return iri


def _subject_triples(ctx):
    """subject IRI -> [(file rel, Triple)] over the source files."""
    out = {}
    for f, qs in ctx.src_quads.items():
        for q in qs:
            if isinstance(q.subject, ox.NamedNode):
                out.setdefault(q.subject.value, []).append((ctx.rel(f), ox.Triple(q.subject, q.predicate, q.object)))
    return out


def _type_file(st, iri):
    return next((f for f, t in st.get(iri, ()) if t.predicate.value == core.A), None)


def declaring_module(ctx, cls):
    """§5.1: the module that declares a class. Language namespaces by aisep:ownsNamespace; the shared aisep# namespace
    by which module's own aisep:loads file declares the class (F15). Model specialisations follow their parent."""
    seen = set()
    while cls not in seen:
        seen.add(cls)
        parents = [d for (d,) in ctx.rows(f"SELECT ?d WHERE {{ GRAPH ?g {{ <{cls}> rdfs:subClassOf ?d }} {ctx.src_graph_filter()} }}")]
        if not parents:
            break
        cls = parents[0]
    if not cls.startswith(core.AISEP):
        o = core.owner(ctx.mods, cls)
        return o.name if o else None
    graphs = [g for (g,) in ctx.rows(f"SELECT DISTINCT ?g WHERE {{ GRAPH ?g {{ <{cls}> a ?k }} {ctx.onto_graph_filter()} }}")]
    for g in graphs:
        f = g[len(core.ONTO_G):]
        for m in ctx.mods:
            if any(ctx.rel(x) == f for x in m.loads) and f.startswith(f"modules/{m.name}/"):
                return m.name
    return None


def default_element_file(ctx, slug, cls):
    return f"models/{slug}/{MODULE_FILE.get(declaring_module(ctx, cls), 'governance.ttl')}"


def default_relationship_file(st, slug, source, target):
    """§5.1: both ends in one file -> it; else the end that is not in am4.ttl; neither in am4.ttl -> the source's."""
    fs, ft = _type_file(st, source), _type_file(st, target)
    if fs == ft and fs:
        return fs
    am4 = f"models/{slug}/am4.ttl"
    if fs == am4 and ft:
        return ft
    return fs or ft or am4


def _check_file(slug, f):
    if not isinstance(f, str) or not re.fullmatch(rf"models/{re.escape(slug)}/[^/]+\.ttl", f):
        raise _bad("file", f"file 必须是 models/{slug}/ 下的 .ttl 文件")
    return f


def _member(ctx, st, iri_in, field):
    try:
        iri = core.expand(ctx, iri_in)
    except AisepError:
        iri = iri_in
    if not any(t.predicate.value == IN_MODEL for _, t in st.get(iri, ())):
        from aisep.tools import _candidates
        raise AisepError("ELEMENT_NOT_FOUND", f"{core.short(iri)} 不是本仓库模型的成员", hint="从 details.candidates 里选",
                         details={"candidates": _candidates(ctx, iri), "rejectedFields": [field]})
    return iri


def _camel(s):
    words = re.findall(r"[A-Za-z0-9]+", s)
    return (words[0][0].lower() + words[0][1:] + "".join(w[0].upper() + w[1:] for w in words[1:])) if words else ""


def _lit(v, lang):
    return ox.Literal(v, language=lang)


# ---------------------------------------------------------------- §5.2

# Predicates no attribute argument may write, with the one reason both model_add_element (`attributes`) and
# model_set_attributes (`set`/`unset`) give (issue #164). The server writes the type and model; endpoints belong to
# model_add_relationship; view membership belongs to model_update_view_members (§5.19, ADR-032 P2).
_NEW_REL = "关系端点只由 model_add_relationship 写入，建成后不能改（改端点 = 删掉旧关系、新建一个）"
RESERVED = {RDF_TYPE: "类型只由 model_add_element 的 type 参数给出，建成后不能改（改类型不在本版）",
            IN_MODEL: "所属模型由写工具按 model 参数写入，不能另写或改", SOURCE: _NEW_REL, TARGET: _NEW_REL,
            core.ARCH + "inView": "视图成员关系归视图，用 model_update_view_members 增删"}
_USE_LABELS = "名称、英文名、定义请用 model_set_labels"
NOT_SETTABLE = {**RESERVED, PREF: _USE_LABELS, ALT: _USE_LABELS, DEF: _USE_LABELS}  # add_element takes labels (SEC-7)


def _refuse(table, p, field):
    if p in table:
        raise _bad(field, f"{field} 不能含 {core.short(p)}：{table[p]}")


def add_element_build(model, type, prefLabel, altLabel=None, slug=None, definition=None, attributes=None, file=None):
    """The plan function of model_add_element (argument checks here, the rest in build(ws, ctx)); aisep.actions
    composes it with other plan functions inside one writer.transaction."""
    if not isinstance(prefLabel, str) or not prefLabel.strip():
        raise _bad("prefLabel", "prefLabel 不能为空")
    _check_text("prefLabel", prefLabel, LABEL_MAX)
    for name, v in (("altLabel", altLabel), ("definition", definition)):
        if v is not None and not isinstance(v, str):
            raise _bad(name, f"{name} 须为字符串")
    if altLabel:
        _check_text("altLabel", altLabel, LABEL_MAX)
    if definition:
        _check_text("definition", definition, DEFINITION_MAX, allow_newline=True)
    if slug is None:
        if not altLabel:
            raise _bad("slug", "slug 与 altLabel 都没给，无法生成 IRI（不自动拼音）")
        slug = _camel(altLabel)
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise _bad("slug", f"slug {slug!r} 须匹配 ^[A-Za-z][A-Za-z0-9]*$")

    def build(ws, ctx):
        mslug, model_iri = _model(ws, ctx, model)
        cls = _resolve_class(ctx, type)
        if PROTECTED_TYPES & set(ctx.ancestors(cls)):  # approval records and AI activities never come from a write tool
            raise AisepError("PROTECTED_RESOURCE", f"{core.short(cls)} 是批准记录、AI 活动或动作定义，不能经写工具新增",
                             hint="批准只能由批准人经 governance_record_approval 记录", details={"rejectedFields": ["type"]})
        if core.ARCH + "QualifiedRelationship" in ctx.ancestors(cls):
            raise _bad("type", f"{core.short(cls)} 是关系类，请用 model_add_relationship")
        if VIEW in ctx.ancestors(cls):  # ADR-032 P2, decision 32 Q2: views only through model_add_view
            raise AisepError("INVALID_ARGUMENT", f"{core.short(cls)} 是视图类，不能经 model_add_element 新建",
                             hint="新建视图用 model_add_view", details={"rejectedFields": ["type"]})
        iri = model_iri + slug
        s = ox.NamedNode(iri)
        triples = [ox.Triple(s, ox.NamedNode(core.A), ox.NamedNode(cls)),
                   ox.Triple(s, ox.NamedNode(IN_MODEL), ox.NamedNode(model_iri)),
                   ox.Triple(s, ox.NamedNode(PREF), _lit(prefLabel, "zh"))]
        if altLabel:
            triples.append(ox.Triple(s, ox.NamedNode(ALT), _lit(altLabel, "en")))
        if definition:
            triples.append(ox.Triple(s, ox.NamedNode(DEF), _lit(definition, "zh")))
        for a in attributes or ():
            if not isinstance(a, dict) or set(a) != {"predicate", "value"} or not isinstance(a["value"], dict):
                raise _bad("attributes", "attributes 每项须为 {predicate, value}")
            v = a["value"]
            try:  # pyoxigraph rejects a bad IRI, language tag or non-string value with ValueError/TypeError (MCP-5)
                o = _value_term(ctx, v, "attributes")
                p = ox.NamedNode(_expand_term(ctx, a["predicate"], "attributes"))
            except (ValueError, TypeError) as e:
                raise _bad("attributes", f"attributes 里有不合法的 IRI、语言标签或值：{e}") from None
            except AisepError as e:  # core.expand refused an IRI or prefix (its own error names no field)
                if "rejectedFields" in e.details:
                    raise
                raise _bad("attributes", f"attributes 里有不合法的 IRI 或前缀名：{e.message}") from None
            _refuse(RESERVED, p.value, "attributes")  # same stand as model_set_attributes (issue #164)
            if p.value == VIEWPOINT:  # the subject is never a view here (views only through model_add_view)
                raise _bad("attributes", f"{core.short(cls)} 不是视图，不能写 arch:viewConformsToViewpoint")
            if p.value in LABEL_LIMITS and isinstance(o, ox.Literal):  # same rules as the named arguments (SEC-7)
                _check_text("attributes", o.value, LABEL_LIMITS[p.value], allow_newline=p.value == DEF)
            triples.append(ox.Triple(s, p, o))
        st = _subject_triples(ctx)
        f = _check_file(mslug, file) if file else default_element_file(ctx, mslug, cls)
        pfx = _pfx(ws, f, model_iri)
        block = _escape_cr(writer.render_block(s, [(t.predicate, t.object) for t in triples], pfx), triples)
        result = {"iri": iri, "file": f, "turtle": block}
        if iri in st:
            if writer.canon([t for _, t in st[iri]]) == writer.canon(triples):
                return {"result": dict(result, file=_type_file(st, iri) or f), "edits": {}}
            raise AisepError("IRI_EXISTS", f"{core.short(iri)} 已存在且内容不同（元素的 slug 就是身份，不自动加 -2）",
                             hint="换一个 slug，或用 model_set_labels 改名称",
                             details={"existing": {"types": [core.short(t.object) for _, t in st[iri] if t.predicate.value == core.A],
                                                   "label": ctx.label(iri)}})
        return {"result": result, "edits": {f: writer.append_block(ws.text(f), block, pfx)}, "added": {f: triples}}

    return build


def model_add_element(cfg, model, type, prefLabel, altLabel=None, slug=None, definition=None, attributes=None,
                      file=None, dryRun=False, repo=None, **extra):
    _no_extra(extra)
    return writer.transaction(cfg, repo, add_element_build(model, type, prefLabel, altLabel, slug, definition,
                                                           attributes, file), dryRun)


# ---------------------------------------------------------------- §5.3

def add_relationship_build(type, source, target, model=None, file=None):
    """The plan function of model_add_relationship."""

    def build(ws, ctx):
        st = _subject_triples(ctx)
        s_iri, t_iri = _member(ctx, st, source, "source"), _member(ctx, st, target, "target")
        cls = _resolve_class(ctx, type)
        if PROTECTED_TYPES & set(ctx.ancestors(cls)):
            raise AisepError("PROTECTED_RESOURCE", f"{core.short(cls)} 是批准记录、AI 活动或动作定义，不能经写工具新增",
                             details={"rejectedFields": ["type"]})
        if core.ARCH + "QualifiedRelationship" not in ctx.ancestors(cls):
            raise _bad("type", f"{core.short(cls)} 不是限定关系类，元素请用 model_add_element")
        if model is None:
            m = next(t.object.value for _, t in st[s_iri] if t.predicate.value == IN_MODEL)
        else:
            m = model
        mslug, model_iri = _model(ws, ctx, m)
        for r, ts in st.items():  # idempotent: same class, same endpoints -> the existing resource
            p = {(t.predicate.value, t.object.value) for _, t in ts}
            if (core.A, cls) in p and (SOURCE, s_iri) in p and (TARGET, t_iri) in p:
                return {"result": {"iri": r, "file": _type_file(st, r), "turtle": None}, "edits": {}}
        uf = ctx.nearest(cls, ctx.uf)
        verb = re.split(r"[#/]", uf)[-1] if uf else (lambda n: n[:1].lower() + n[1:])(re.split(r"[#/]", cls)[-1])
        local = lambda x: x.rsplit("/", 1)[-1]
        base = f"{model_iri}rel-{local(s_iri)}-{verb}-{local(t_iri)}"
        iri, n = base, 1
        while iri in st:  # a different relationship class already took the name (F12)
            n += 1
            iri = f"{base}-{n}"
        s = ox.NamedNode(iri)
        triples = [ox.Triple(s, ox.NamedNode(core.A), ox.NamedNode(cls)),
                   ox.Triple(s, ox.NamedNode(IN_MODEL), ox.NamedNode(model_iri)),
                   ox.Triple(s, ox.NamedNode(SOURCE), ox.NamedNode(s_iri)),
                   ox.Triple(s, ox.NamedNode(TARGET), ox.NamedNode(t_iri))]
        f = _check_file(mslug, file) if file else default_relationship_file(st, mslug, s_iri, t_iri)
        pfx = _pfx(ws, f, model_iri)
        block = writer.render_block(s, [(t.predicate, t.object) for t in triples], pfx)
        return {"result": {"iri": iri, "file": f, "turtle": block},
                "edits": {f: writer.append_block(ws.text(f), block, pfx)}, "added": {f: triples}}

    return build


def model_add_relationship(cfg, type, source, target, model=None, file=None, dryRun=False, repo=None, **extra):
    _no_extra(extra)
    return writer.transaction(cfg, repo, add_relationship_build(type, source, target, model, file), dryRun)


# ---------------------------------------------------------------- §5.10

def set_labels_build(iri, prefLabel=UNSET, altLabel=UNSET, definition=UNSET):
    """The plan function of model_set_labels."""
    if prefLabel is UNSET and altLabel is UNSET and definition is UNSET:
        raise AisepError("INVALID_ARGUMENT", "prefLabel、altLabel、definition 至少给一个",
                         details={"rejectedFields": ["prefLabel", "altLabel", "definition"]})
    if prefLabel is not UNSET and (not isinstance(prefLabel, str) or not prefLabel.strip()):
        raise _bad("prefLabel", "prefLabel 不能为空，也不能删除（恰好一个 @zh 名称）")
    for name, v in (("altLabel", altLabel), ("definition", definition)):
        if v is not UNSET and v is not None and (not isinstance(v, str) or not v.strip()):
            raise _bad(name, f"{name} 须为非空字符串，或 null 表示删除")
    for name, v, limit in (("prefLabel", prefLabel, LABEL_MAX), ("altLabel", altLabel, LABEL_MAX),
                           ("definition", definition, DEFINITION_MAX)):
        if isinstance(v, str):
            _check_text(name, v, limit, allow_newline=name == "definition")

    def build(ws, ctx):
        st = _subject_triples(ctx)
        x = _member(ctx, st, iri, "iri")
        types = {t.object.value for _, t in st[x] if t.predicate.value == core.A}
        if any(PROTECTED_TYPES & set(ctx.ancestors(c)) for c in types):
            raise AisepError("PROTECTED_RESOURCE", f"{core.short(x)} 是批准记录、AI 活动或动作定义，只追加不修改",
                             hint="改结论请写一条更晚的批准记录")
        mslug = _slug_of(ctx, next(t.object.value for _, t in st[x] if t.predicate.value == IN_MODEL))
        outside = sorted({f for f, _ in st[x] if not f.startswith(f"models/{mslug}/")})
        if outside:
            raise AisepError("PROTECTED_RESOURCE", f"{core.short(x)} 的三元组有一部分在别的模型目录里，不改别人的模型",
                             details={"files": outside})
        spec = [(PREF, "zh", prefLabel), (ALT, "en", altLabel), (DEF, "zh", definition)]
        before = {k: next((t.object.value for _, t in st[x] if t.predicate.value == p and isinstance(t.object, ox.Literal)
                           and (t.object.language or "") == lang), None)
                  for k, (p, lang, _) in zip(("prefLabel", "altLabel", "definition"), spec)}
        removed, added, adds = {}, {}, {}
        type_file = _type_file(st, x)
        for p, lang, v in spec:
            if v is UNSET:
                continue
            old = [(f, t) for f, t in st[x] if t.predicate.value == p and isinstance(t.object, ox.Literal)
                   and (t.object.language or "") == lang]
            if v is not None and [t.object.value for _, t in old] == [v]:
                continue  # unchanged
            for f, t in old:
                removed.setdefault(f, set()).add((t.subject.value, p, t.object))
            if v is not None:
                f = old[0][0] if old else type_file
                nt = ox.Triple(ox.NamedNode(x), ox.NamedNode(p), _lit(v, lang))
                added.setdefault(f, []).append(nt)
                adds.setdefault(f, {}).setdefault(x, []).append((nt.predicate, nt.object))
        after = {k: before[k] if v is UNSET else v for k, (_, _, v) in zip(("prefLabel", "altLabel", "definition"), spec)}
        result = {"iri": x, "before": before, "after": after}
        files = sorted(set(removed) | set(added))
        edits = {f: writer.rewrite_blocks(ws.text(f), removed.get(f, set()), adds.get(f, {})) for f in files}
        return {"result": result, "edits": edits, "removed": removed, "added": added}

    return build


def model_set_labels(cfg, iri, prefLabel=UNSET, altLabel=UNSET, definition=UNSET, dryRun=False, repo=None, **extra):
    _no_extra(extra)
    return writer.transaction(cfg, repo, set_labels_build(iri, prefLabel, altLabel, definition), dryRun)


# ---------------------------------------------------------------- §5.5

DETACH = {core.ARCH + "inView"} | {core.NS["bpmn"] + p for p in ("flowElements", "flowNodeRefs", "lanes", "laneSets")}
NOT_REMOVABLE = {core.ARCH + "Model"}


def _kind(ctx, st, iri):
    preds = {t.predicate.value for _, t in st.get(iri, ())}
    if SOURCE in preds and TARGET in preds:
        return "relationship"
    if any({core.ARCH + "Diagram", core.ARCH + "Catalog", core.ARCH + "Matrix"} & set(ctx.ancestors(t.object.value))
           for _, t in st.get(iri, ()) if t.predicate.value == core.A):
        return "view"
    return "element"


def remove_plan(ctx, st, target):
    """§5.5 steps 1-4 on the SOURCE graph: (delete entries, detach entries, blockers, triples to remove per file)."""
    model_iri = next(t.object.value for _, t in st[target] if t.predicate.value == IN_MODEL)
    mdir = f"models/{_slug_of(ctx, model_iri)}/"
    D, reason = [target], {target: "target"}
    blockers = {}

    def block(s, p, f, why):
        blockers.setdefault((s, p, f), why)
    changed = True
    while changed:  # step 2: relationship closure (relationships pointing to relationships included)
        changed = False
        for r, ts in sorted(st.items()):
            if r in reason:
                continue
            ends = [(f, t) for f, t in ts if t.predicate.value in (SOURCE, TARGET) and t.object.value in reason]
            if not ends:
                continue
            r_model = next((t.object.value for _, t in ts if t.predicate.value == IN_MODEL), None)
            if r_model == model_iri:
                D.append(r)
                reason[r] = "endpoint"
                changed = True
            else:
                for f, t in ends:
                    block(r, t.predicate.value, f, "cross-model-relationship")
    remove, detach = {}, []
    for d in D:  # step 3: the members' own triples, only inside the target's model directory
        for f, t in st.get(d, ()):
            if f.startswith(mdir):
                remove.setdefault(f, set()).add((d, t.predicate.value, t.object))
            else:
                block(d, t.predicate.value, f, "other-model-subject")
    members = set(D)
    for s, ts in sorted(st.items()):  # step 4: external references to D
        if s in members:
            continue
        for f, t in ts:
            if not (isinstance(t.object, ox.NamedNode) and t.object.value in members):
                continue
            p = t.predicate.value
            if not f.startswith(mdir):
                block(s, p, f, "other-model")
            elif p in DETACH:
                detach.append({"subject": s, "predicate": core.short(p), "object": t.object.value, "file": f})
                remove.setdefault(f, set()).add((s, p, t.object))
            else:
                block(s, p, f, "referenced")
    for f, qs in ctx.src_quads.items():  # blank-node references to D are not handled automatically
        for q in qs:
            if isinstance(q.subject, ox.BlankNode) and isinstance(q.object, ox.NamedNode) and q.object.value in members:
                block(str(q.subject), q.predicate.value, ctx.rel(f), "referenced")
    delete = sorted(({"iri": d, "kind": _kind(ctx, st, d), "reason": reason[d]} for d in D), key=lambda e: e["iri"])
    plan = {"delete": delete, "detach": sorted(detach, key=lambda e: (e["subject"], e["predicate"], e["object"])),
            "blockers": [{"subject": s, "predicate": core.short(p), "file": f, "reason": why}
                         for (s, p, f), why in sorted(blockers.items())]}
    return plan, remove


def plan_digest(target, plan, files):
    """sha256 over the target, the plan and the current bytes of every file the plan touches: any later change to
    those files (even a comment) makes an old digest stale (T18)."""
    import hashlib, json
    return "sha256:" + hashlib.sha256(json.dumps({"target": target, "plan": plan, "files": files}, sort_keys=True,
                                                 ensure_ascii=False).encode()).hexdigest()


def remove_build(iri, cascade=False, dryRun=False, planDigest=None, verify_digest=True):
    """The plan function of model_remove. verify_digest=False (aisep.actions, which binds its own digest over the
    whole action) skips the PLAN_STALE comparison; planDigest then only marks a replay (alreadyAbsent)."""

    def build(ws, ctx):
        st = _subject_triples(ctx)
        try:
            target = core.expand(ctx, iri)
        except AisepError:
            target = iri
        if target not in st:
            if planDigest is not None:  # the delete already happened (response lost, replayed)
                return {"result": {"target": target, "plan": None, "planDigest": planDigest, "written": False,
                                   "alreadyAbsent": True}, "edits": {}}
            from aisep.tools import _candidates
            raise AisepError("ELEMENT_NOT_FOUND", f"{core.short(target)} 不存在", hint="从 details.candidates 里选",
                             details={"candidates": _candidates(ctx, target)})
        types = {t.object.value for _, t in st[target] if t.predicate.value == core.A}
        if any((PROTECTED_TYPES | NOT_REMOVABLE) & set(ctx.ancestors(c)) for c in types):
            raise AisepError("PROTECTED_RESOURCE", f"{core.short(target)} 是批准记录、AI 活动、动作定义或模型本身，不能删除")
        if not any(t.predicate.value == IN_MODEL for _, t in st[target]):
            raise AisepError("ELEMENT_NOT_FOUND", f"{core.short(target)} 不是模型成员")
        plan, remove = remove_plan(ctx, st, target)
        digest = plan_digest(target, plan, {f: writer.sha(ws.data.get(f)) for f in sorted(remove)})
        details = {"plan": plan, "planDigest": digest}
        if verify_digest and planDigest is not None and planDigest != digest:
            raise AisepError("PLAN_STALE", "计划已变化（文件在 dryRun 之后被改过）", hint="先用 dryRun: true 取新计划",
                             details=details)
        if plan["blockers"]:
            raise AisepError("REFERENCED", f"{core.short(target)} 被 {len(plan['blockers'])} 处引用，不能删除",
                             hint="改用 owl:deprecated true + dcterms:isReplacedBy 退役，元素会推导为 Superseded（§6.6、§7.2）",
                             details=details)
        if not cascade and (len(plan["delete"]) > 1 or plan["detach"]):
            raise AisepError("CASCADE_REQUIRED", f"删除 {core.short(target)} 会连带 {len(plan['delete']) - 1} 个关系、"
                             f"摘除 {len(plan['detach'])} 条成员关系", hint="确认后传 cascade: true 和 planDigest",
                             details=details)
        if any(isinstance(o, ox.BlankNode) for rs in remove.values() for _, _, o in rs):
            raise AisepError("EDIT_UNSAFE", "要删的三元组挂着空白节点，不自动删除，请手工编辑", details=details)
        edits = {f: writer.rewrite_blocks(ws.text(f), rs, {}) for f, rs in sorted(remove.items())}
        return {"result": {"target": target, "plan": plan, "planDigest": digest, "written": not dryRun,
                           "alreadyAbsent": False},
                "edits": edits, "removed": remove}

    return build


def model_remove(cfg, iri, cascade=False, dryRun=False, planDigest=None, repo=None, **extra):
    _no_extra(extra)
    return writer.transaction(cfg, repo, remove_build(iri, cascade, dryRun, planDigest), dryRun)


# ---------------------------------------------------------------- §5.12

XSD_STRING = core.NS["xsd"] + "string"


def _attr_value(o):
    """A term in the shape of the `value` argument: {iri} or {value, lang?, datatype?} (a blank node: {bnode})."""
    if isinstance(o, ox.NamedNode):
        return {"iri": o.value}
    if isinstance(o, ox.BlankNode):
        return {"bnode": o.value}
    if o.language:
        return {"value": o.value, "lang": o.language}
    return {"value": o.value} if o.datatype.value == XSD_STRING else {"value": o.value, "datatype": o.datatype.value}


def _attr_values(objects):
    return sorted((_attr_value(o) for o in objects), key=lambda v: sorted(v.items()))


def _settable(ctx, name, field):
    try:
        p = _expand_term(ctx, name, field)
    except AisepError as e:
        if "rejectedFields" in e.details:
            raise
        raise _bad(field, f"{field} 里有不合法的 IRI 或前缀名：{e.message}") from None
    _refuse(NOT_SETTABLE, p, field)
    return p


def set_attributes_build(iri, set=None, unset=None):
    """The plan function of model_set_attributes."""
    return _set_attributes_build(iri, set, unset)


def _set_attributes_build(iri, new, drop):  # not set/unset: the body uses the builtin set()
    if not new and not drop:
        raise AisepError("INVALID_ARGUMENT", "set、unset 至少给一个，且不能都为空", details={"rejectedFields": ["set", "unset"]})
    for field, v in (("set", new), ("unset", drop)):
        if v is not None and not isinstance(v, list):
            raise _bad(field, f"{field} 须为数组")

    def build(ws, ctx):
        want = {}  # predicate IRI -> the complete list of its new values ([] = unset), in argument order
        for a in new or ():
            if not isinstance(a, dict) or set(a) != {"predicate", "value"} or not isinstance(a["value"], dict):
                raise _bad("set", "set 每项须为 {predicate, value}")
            p, v = _settable(ctx, a["predicate"], "set"), a["value"]
            try:  # pyoxigraph rejects a bad IRI, language tag or non-string value with ValueError/TypeError
                o = _value_term(ctx, v, "set")
            except (ValueError, TypeError) as e:
                raise _bad("set", f"set 里有不合法的 IRI、语言标签或值：{e}") from None
            except AisepError as e:  # core.expand refused an IRI or prefix (its own error names no field)
                if "rejectedFields" in e.details:
                    raise
                raise _bad("set", f"set 里有不合法的 IRI 或前缀名：{e.message}") from None
            if o not in want.setdefault(p, []):
                want[p].append(o)
        for name in drop or ():
            p = _settable(ctx, name, "unset")
            if want.get(p):
                raise AisepError("INVALID_ARGUMENT", f"{core.short(p)} 同时出现在 set 和 unset 里",
                                 details={"rejectedFields": ["set", "unset"]})
            want[p] = []
        vp_field = None if VIEWPOINT not in want else "set" if want[VIEWPOINT] else "unset"
        st = _subject_triples(ctx)
        try:
            x = core.expand(ctx, iri)
        except AisepError:
            x = iri
        types = {t.object.value for _, t in st.get(x, ()) if t.predicate.value == core.A}
        if any(NOT_REMOVABLE & set(ctx.ancestors(c)) for c in types):  # the model resource is not a member of itself
            raise AisepError("PROTECTED_RESOURCE", f"{core.short(x)} 是模型本身，不经写工具修改")
        if vp_field and any(VIEW in ctx.ancestors(c) for c in types):
            _view_in_model(st, x)  # ADR-032 point 4, case one: 0 arch:inModel is WRITE_REJECTED, not ELEMENT_NOT_FOUND
        x = _member(ctx, st, iri, "iri")
        if any(PROTECTED_TYPES & set(ctx.ancestors(c)) for c in types):
            raise AisepError("PROTECTED_RESOURCE", f"{core.short(x)} 是批准记录、AI 活动或动作定义，只追加不修改",
                             hint="改结论请写一条更晚的批准记录")
        mslug = _slug_of(ctx, next(t.object.value for _, t in st[x] if t.predicate.value == IN_MODEL))
        outside = sorted({f for f, _ in st[x] if not f.startswith(f"models/{mslug}/")})
        if outside:
            raise AisepError("PROTECTED_RESOURCE", f"{core.short(x)} 的三元组有一部分在别的模型目录里，不改别人的模型",
                             details={"files": outside})
        view_check = None
        if vp_field:  # ADR-032 point 4 (P2): the viewpoint is a view's, from the whitelist, and its members must fit it
            if not any(VIEW in ctx.ancestors(c) for c in types):
                raise _bad(vp_field, f"{core.short(x)} 不是视图，不能写 arch:viewConformsToViewpoint")
            for o in want[VIEWPOINT]:
                _check_viewpoint(ctx, o.value if isinstance(o, ox.NamedNode) else None, "set")
            _view_in_model(st, x)
            view_check = {"views": [x]}
        type_file = _type_file(st, x)
        before, after, removed, added, adds = {}, {}, {}, {}, {}
        for p, objs in want.items():
            old = [(f, t) for f, t in st[x] if t.predicate.value == p]
            have = {t.object for _, t in old}
            before[p], after[p] = _attr_values(have), _attr_values(objs)
            gone = [(f, t) for f, t in old if t.object not in objs]  # values that stay are left where they are
            if any(isinstance(t.object, ox.BlankNode) for _, t in gone):  # a fresh parse relabels it: the plan could not name it
                raise AisepError("EDIT_UNSAFE", f"{core.short(p)} 的现有值是空白节点，不自动改写，请手工编辑")
            for f, t in gone:
                removed.setdefault(f, set()).add((x, p, t.object))
            f = gone[0][0] if gone else type_file  # a file where rewrite_blocks finds a statement of x to put them in
            for o in objs:
                if o not in have:
                    nt = ox.Triple(ox.NamedNode(x), ox.NamedNode(p), o)
                    added.setdefault(f, []).append(nt)
                    adds.setdefault(f, {}).setdefault(x, []).append((nt.predicate, nt.object))
        files = sorted(set(removed) | set(added))
        edits = {f: writer.rewrite_blocks(ws.text(f), removed.get(f, set()), adds.get(f, {})) for f in files}
        for f, ts in added.items():
            edits[f] = _escape_cr(edits[f], ts)
        plan = {"result": {"iri": x, "before": before, "after": after}, "edits": edits, "removed": removed, "added": added}
        if view_check:
            plan["viewCheck"] = view_check
        return plan

    return build


def model_set_attributes(cfg, iri, set=None, unset=None, dryRun=False, repo=None, **extra):
    """Replace, per predicate, ALL values the subject has on it (`set`) or drop them (`unset`). Which predicates are
    legal is decided by L1 on the candidate graph (closed world, hand-written approvalState), not by a list here."""
    _no_extra(extra)
    return writer.transaction(cfg, repo, set_attributes_build(iri, set, unset), dryRun)


# ---------------------------------------------------------------- §5.18-5.19 views (ADR-032 P2)

def view_viewpoints(ctx):
    """The viewpoints a view written by a tool may declare: those the renderers can draw (ADR-032 P2, H3) — every am4vp:
    individual with arch:includesConcept (the query of views._am4_viewpoints) and three c4vp: ones."""
    am4 = {v for (v,) in ctx.rows(f'SELECT DISTINCT ?v WHERE {{ ?v arch:includesConcept ?c FILTER(STRSTARTS(STR(?v), "{AM4VP}")) }}')}
    return am4 | {C4VP + n for n in C4_VIEWPOINTS}


def _vp_short(v):
    for k, ns in (("am4vp", AM4VP), ("c4vp", C4VP)):
        if v.startswith(ns):
            return f"{k}:{v[len(ns):]}"
    return core.short(v)


def _check_viewpoint(ctx, vp, field):
    allowed = view_viewpoints(ctx)
    if vp not in allowed:
        raise AisepError("INVALID_ARGUMENT", f"{vp!r} 不是可写的视点（ArchiMate 4 视点，或 c4vp:SystemContext、ContainerDiagram、"
                         "ComponentDiagram）", hint="从 details.allowed 里选一个",
                         details={"rejectedFields": [field], "allowed": sorted(_vp_short(v) for v in allowed)})
    return vp


def _expand_viewpoint(ctx, name):
    if isinstance(name, str) and name.startswith("c4vp:"):  # core.NS has no c4vp prefix
        return C4VP + name[len("c4vp:"):]
    try:
        return core.expand(ctx, name)
    except AisepError:
        return None


def _view_in_model(st, view):
    """ADR-032 point 4, case one, a hard check (not "only new"): the view has exactly one arch:inModel."""
    models = sorted({t.object.value for _, t in st.get(view, ()) if t.predicate.value == IN_MODEL})
    if len(models) != 1:
        raise AisepError("WRITE_REJECTED", f"视图 {core.short(view)} 有 {len(models)} 个 arch:inModel（须恰好一个），已拒绝",
                         hint="先手工修好视图的 arch:inModel",
                         details={"viewProblems": [{"rule": "view-in-model", "view": view, "models": models,
                                                    "reason": "视图须恰好属于一个模型"}]})
    return models[0]


def _objects(st, x, p):
    return sorted({t.object.value for _, t in st.get(x, ()) if t.predicate.value == p})


def view_problems(ctx, view):
    """Member-level problems of one view on a graph, as [(instance key, problem)] (ADR-032 point 4 cases two and
    three, plus the relationship-endpoint rule). Only the write path runs this; gate does not (ADR-032 point 4)."""
    st = _subject_triples(ctx)
    models, vps = _objects(st, view, IN_MODEL), _objects(st, view, VIEWPOINT)
    if len(models) != 1:  # view-level: refused by _view_in_model before; nothing to compare members with
        return []
    m = models[0]
    vp = vps[0] if len(vps) == 1 else None  # 0 or 2+ viewpoints is an L1 Violation of its own
    notation = next((n for ns, n in VIEWPOINT_NOTATION.items() if vp and vp.startswith(ns)), None)
    members = {s for s, ts in st.items() for _, t in ts if t.predicate.value == IN_VIEW and t.object.value == view}
    out = []
    for x in sorted(members):
        if _objects(st, x, IN_MODEL) != [m]:
            out.append((("view-member-model", view, x), {
                "rule": "view-member-model", "view": view, "member": x, "models": _objects(st, x, IN_MODEL),
                "reason": "成员须与视图属于同一个模型（按 arch:inModel 判）"}))
        types = ctx.specific(x) or [t for t in _objects(st, x, core.A)]
        langs = {(lambda o: o.name if o else None)(ctx.language_of_type(t)) for t in types}
        is_rel = bool(_objects(st, x, SOURCE)) and bool(_objects(st, x, TARGET))
        if notation is not None:
            fits = langs <= {notation, None} if is_rel else langs - {None} == {notation}
            if not fits:
                out.append((("view-member-notation", view, x, vp), {
                    "rule": "view-member-notation", "view": view, "member": x, "viewpoint": vp,
                    "notations": sorted(n for n in langs if n), "reason": f"成员的记法须与视点的记法 {notation} 相符"}))
        if is_rel:
            for end in (_objects(st, x, SOURCE)[0], _objects(st, x, TARGET)[0]):
                if end not in members:
                    out.append((("view-relationship-endpoint", view, x, end), {
                        "rule": "view-relationship-endpoint", "view": view, "member": x, "missing": end,
                        "reason": "关系成员的两端须都在视图里：把缺的端点一起加进 add"}))
    return out


def judge_views(base_ctx, cand_ctx, views):
    """(new problems, preexisting problems): instance-key multiset of the candidate against the baseline, as judge()
    does for L0-L2 (ADR-032 P2, decision 32 Q5: member-level problems are refused only when new)."""
    seen = {}
    for v in views:
        for key, _ in view_problems(base_ctx, v):
            seen[key] = seen.get(key, 0) + 1
    new, pre = [], []
    for v in sorted(set(views)):
        for key, p in view_problems(cand_ctx, v):
            if seen.get(key, 0) > 0:
                seen[key] -= 1
                pre.append(p)
            else:
                new.append(p)
    return new, pre


def _view_member(ctx, st, name, field):
    """A model member that may go into a view: not a view, not a model."""
    x = _member(ctx, st, name, field)
    if any({VIEW, core.ARCH + "Model"} & set(ctx.ancestors(t)) for t in _objects(st, x, core.A)):
        raise _bad(field, f"{core.short(x)} 是视图或模型，不能作为视图成员")
    return x


def _iri_list(v, field):
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
        raise _bad(field, f"{field} 须为 IRI 字符串数组")
    return v


def _check_view_file(mslug, f):
    """The only subdirectory a write tool creates or writes: models/<slug>/views/ (ADR-032 point 3); internal."""
    if not re.fullmatch(rf"models/{re.escape(mslug)}/views/[A-Za-z][A-Za-z0-9]*\.ttl", f):
        raise _bad("slug", f"视图文件 {f} 不在 models/{mslug}/views/ 下")
    return f


def add_view_build(model, slug, viewpoint, prefLabel, altLabel=None, definition=None, members=None):
    """The plan function of model_add_view (§5.18)."""
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise _bad("slug", f"slug {slug!r} 须匹配 ^[A-Za-z][A-Za-z0-9]*$")
    if not isinstance(prefLabel, str) or not prefLabel.strip():
        raise _bad("prefLabel", "prefLabel 不能为空")
    _check_text("prefLabel", prefLabel, LABEL_MAX)
    for name, v in (("altLabel", altLabel), ("definition", definition)):
        if v is not None and not isinstance(v, str):
            raise _bad(name, f"{name} 须为字符串")
    if altLabel:
        _check_text("altLabel", altLabel, LABEL_MAX)
    if definition:
        _check_text("definition", definition, DEFINITION_MAX, allow_newline=True)
    members = _iri_list(members, "members")
    if len(members) > VIEW_MEMBERS_MAX:
        raise _bad("members", f"members 最多 {VIEW_MEMBERS_MAX} 个（现为 {len(members)}）")

    def build(ws, ctx):
        mslug, model_iri = _model(ws, ctx, model)
        vp = _check_viewpoint(ctx, _expand_viewpoint(ctx, viewpoint), "viewpoint")
        iri = f"{model_iri}view-{slug}"
        st = _subject_triples(ctx)
        f = _check_view_file(mslug, f"models/{mslug}/views/{slug}.ttl")
        if iri in st:
            raise AisepError("IRI_EXISTS", f"{core.short(iri)} 已存在（视图的 slug 就是身份，重放也报这个）",
                             hint="看 details.existing 判断是不是自己上次建的；不是就换一个 slug",
                             details={"existing": {"type": [core.short(t) for t in _objects(st, iri, core.A)],
                                                   "viewpoint": _objects(st, iri, VIEWPOINT), "prefLabel": ctx.label(iri),
                                                   "file": _type_file(st, iri)}})
        if f in ws.data and parse_nonempty(ws.text(f)):
            raise AisepError("EDIT_UNSAFE", f"{f} 已存在且有三元组，但不是视图 {core.short(iri)} 的文件",
                             hint="先处理这个残留文件", details={"file": f})
        xs = sorted({_view_member(ctx, st, x, "members") for x in members})
        # subjects that already say `<x> arch:inView <iri>` (e.g. left dangling by a merge) become members of the new
        # view without a byte written for them: reported, and judged with the rest by viewCheck
        adopted = sorted(sx for sx, ts in st.items() if sx not in xs
                         and any(t.predicate.value == IN_VIEW and t.object.value == iri for _, t in ts))
        s = ox.NamedNode(iri)
        pairs = [(ox.NamedNode(core.A), ox.NamedNode(DIAGRAM)), (ox.NamedNode(IN_MODEL), ox.NamedNode(model_iri)),
                 (ox.NamedNode(VIEWPOINT), ox.NamedNode(vp)), (ox.NamedNode(PREF), _lit(prefLabel, "zh"))]
        if altLabel:
            pairs.append((ox.NamedNode(ALT), _lit(altLabel, "en")))
        if definition:
            pairs.append((ox.NamedNode(DEF), _lit(definition, "zh")))
        triples = [ox.Triple(s, p, o) for p, o in pairs] + [ox.Triple(ox.NamedNode(x), ox.NamedNode(IN_VIEW), s) for x in xs]
        pfx = {"arch": core.ARCH, "skos": SKOS, "am4vp": AM4VP, "c4vp": C4VP, "": model_iri}
        text = writer.append_block("", _escape_cr(writer.render_block(s, pairs, pfx), triples), pfx)
        for x in xs:
            text = writer.append_block(text, writer.render_block(ox.NamedNode(x), [(ox.NamedNode(IN_VIEW), s)], pfx), pfx)
        return {"result": {"iri": iri, "file": f, "turtle": text, "added": xs, "adopted": adopted}, "edits": {f: text},
                "removed": {f: {(t.subject.value, t.predicate.value, t.object) for t in writer.parse(ws.text(f))}}
                if f in ws.data else {}, "added": {f: triples}, "viewCheck": {"views": [iri]}}

    return build


def parse_nonempty(text):
    try:
        return bool(writer.parse(text))
    except SyntaxError:
        return True


def model_add_view(cfg, model, slug, viewpoint, prefLabel, altLabel=None, definition=None, members=None, dryRun=False,
                   repo=None, **extra):
    _no_extra(extra)
    return writer.transaction(cfg, repo, add_view_build(model, slug, viewpoint, prefLabel, altLabel, definition, members),
                              dryRun)


def update_view_members_build(view, add=None, remove=None):
    """The plan function of model_update_view_members (§5.19): set semantics, remove first, then add; removing an
    element also removes the relationship members of this view that end on it (cascaded)."""
    add, remove = _iri_list(add, "add"), _iri_list(remove, "remove")
    if not add and not remove:
        raise AisepError("INVALID_ARGUMENT", "add、remove 至少给一个非空", details={"rejectedFields": ["add", "remove"]})
    if len(add) + len(remove) > VIEW_MEMBERS_MAX:
        raise AisepError("INVALID_ARGUMENT", f"add 与 remove 合计最多 {VIEW_MEMBERS_MAX} 个（现为 {len(add) + len(remove)}）",
                         details={"rejectedFields": ["add", "remove"]})

    def build(ws, ctx):
        def expand(x):
            try:
                return core.expand(ctx, x)
            except AisepError:
                return x
        both = sorted({expand(x) for x in add} & {expand(x) for x in remove})
        if both:  # §5.19 step 1: before the view is located
            raise AisepError("INVALID_ARGUMENT", f"{core.short(both[0])} 同时出现在 add 和 remove 里",
                             details={"rejectedFields": ["add", "remove"], "iris": both})
        st = _subject_triples(ctx)
        v = expand(view)
        types = _objects(st, v, core.A)
        if not any(DIAGRAM in ctx.ancestors(t) for t in types):
            if any(VIEW in ctx.ancestors(t) for t in types):
                raise AisepError("INVALID_ARGUMENT", f"{core.short(v)} 不是 arch:Diagram，P2 只编辑图视图",
                                 details={"rejectedFields": ["view"], "reason": "view-not-editable"})
            from aisep.tools import _candidates
            raise AisepError("ELEMENT_NOT_FOUND", f"{core.short(v)} 不是视图（arch:Diagram）", hint="从 details.candidates 里选",
                             details={"candidates": _candidates(ctx, v), "rejectedFields": ["view"]})
        m = _view_in_model(st, v)
        vps = _objects(st, v, VIEWPOINT)
        if len(vps) != 1 or vps[0] not in view_viewpoints(ctx):
            raise AisepError("INVALID_ARGUMENT", f"视图 {core.short(v)} 的视点不是恰好一个可写视点，不经写工具编辑",
                             hint="先手工修好视图的 arch:viewConformsToViewpoint",
                             details={"rejectedFields": ["view"], "reason": "view-not-editable", "viewpoints": vps})
        mslug = _slug_of(ctx, m)
        adds = [_view_member(ctx, st, x, "add") for x in add]
        drops = [expand(x) for x in remove]  # need not be a member of any model, nor exist: dangling members go too
        where = {}  # current member -> files holding its `<x> arch:inView <v>`
        for s, ts in st.items():
            for f, t in ts:
                if t.predicate.value == IN_VIEW and t.object.value == v:
                    where.setdefault(s, set()).add(f)
        removed_x = sorted({x for x in drops if x in where})
        gone, cascaded = set(removed_x), []
        changed = True
        while changed:  # relationship members ending on a removed member go too (relationships on relationships included)
            changed = False
            for r in sorted(where):
                if r in gone or r in adds:
                    continue
                if {e for e in _objects(st, r, SOURCE) + _objects(st, r, TARGET)} & gone:
                    gone.add(r)
                    cascaded.append(r)
                    changed = True
        added_x = sorted({x for x in adds if x not in where})
        unchanged = sorted({x for x in adds if x in where} | {x for x in drops if x not in where})
        result = {"view": v, "file": _type_file(st, v), "added": added_x, "removed": removed_x,
                  "cascaded": sorted(cascaded), "unchanged": unchanged}
        if cascaded:
            from aisep import calllog
            calllog.note_iris(sorted(cascaded))
        if not added_x and not gone:
            return {"result": result, "edits": {}, "viewCheck": {"views": [v]}}
        removed = {}
        for x in sorted(gone):
            for f in sorted(where[x]):
                if not f.startswith(f"models/{mslug}/"):
                    raise AisepError("PROTECTED_RESOURCE", f"{core.short(x)} 的视图成员三元组写在别的模型目录里，不改别人的模型",
                                     details={"file": f})
                removed.setdefault(f, set()).add((x, IN_VIEW, ox.NamedNode(v)))
        edits = {f: writer.rewrite_blocks(ws.text(f), rs, {}) for f, rs in sorted(removed.items())}
        added = {}
        if added_x:
            vf = result["file"]
            if not vf or not re.fullmatch(rf"models/{re.escape(mslug)}/views/[^/]+\.ttl", vf):
                raise AisepError("EDIT_UNSAFE", f"视图 {core.short(v)} 不在 models/{mslug}/views/ 下的视图文件里，不往别处追加成员",
                                 hint="先把视图迁到 models/<slug>/views/<视图 slug>.ttl", details={"file": vf})
            pfx = _pfx(ws, vf, m)
            text = edits.get(vf, ws.text(vf))
            for x in added_x:
                text = writer.append_block(text, writer.render_block(ox.NamedNode(x), [(ox.NamedNode(IN_VIEW), ox.NamedNode(v))],
                                                                     pfx), pfx)
            edits[vf] = text
            added[vf] = [ox.Triple(ox.NamedNode(x), ox.NamedNode(IN_VIEW), ox.NamedNode(v)) for x in added_x]
        return {"result": result, "edits": edits, "removed": removed, "added": added, "viewCheck": {"views": [v]}}

    return build


def model_update_view_members(cfg, view, add=None, remove=None, dryRun=False, repo=None, **extra):
    _no_extra(extra)
    return writer.transaction(cfg, repo, update_view_members_build(view, add, remove), dryRun)

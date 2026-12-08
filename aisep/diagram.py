"""ArchiMate 4 views → SVG, generated from the model and, for a declared view, its optional layout file.

A view is either
  * declared: an `arch:Diagram` member of the model (`{model}view-{slug}`, spec §3); its elements and relationships are
    the model members that name it with `arch:inView`, plus every relationship whose two ends are both in the view;
  * a viewpoint projection: every model element whose asserted type, or an ancestor of an ArchiMate type of it, is in
    the viewpoint's `arch:includesConcept` (vendor archimate4_viewpoints.ttl), plus every relationship whose two ends are
    both in the view.

Specialization (ArchiMate language customization): a member asserted a class outside am4 whose nearest ancestor owned
by a language module is an am4 class (aisep:Specification ⊑ am4:Requirement, a model's own subclass of am4:Device) is
drawn with that am4 class's notation, and «the class's Chinese prefLabel» (local name without one) above its name or on
its line. A class aligned to another notation (bpmn:Process ⊑ am4:Process) is not an ArchiMate specialization.

Layout is ELK layered (elkjs, pinned in tools/elk/package-lock.json, run with Node) with fixed options and seed;
each ArchiMate domain band is an ELK partition, so bands stack top to bottom. Shapes, icons and colours follow the `amnode` renderer
of the AISEP architecture document. The output is a pure function of (the model, the optional layout file of a
declared view, ADR-032 point 6): same input, same bytes. With a layout (aisep/layout.py compose), stored boxes keep
their x, y and grow to the label's size, members without one are placed clear of the stored ones in their layer, and
relationships are drawn as orthogonal polylines between the final boxes (not obstacle-avoiding); without one the
drawing is ELK's, unchanged.
"""
import json, os, re, subprocess
from html import escape

from aisep import layout as lay
from aisep.core import ARCH, NS, owner

AM4 = NS["am4"]
AM4VP = NS["am4vp"]
SKOS = NS["skos"]

# ------------------------------------------------------------------ notation tables

# domain bands, top to bottom: (key, superclass in am4, Chinese title)
BANDS = [("mot", "MotivationElement", "动机"), ("str", "StrategyElement", "策略"),
         ("biz", "BusinessDomainElement", "业务"), ("com", "CommonDomainElement", "通用"),
         ("app", "ApplicationDomainElement", "应用"), ("tech", "TechnologyDomainElement", "技术"),
         ("imp", "ImplementationAndMigrationDomainElement", "实施与迁移"), ("oth", None, "其他")]

# am4 element local name -> (shape, icon); shapes: rect round cut obj event wave junction
SHAPES = {
    "BusinessActor": ("rect", "actor"), "Role": ("rect", "role"), "Collaboration": ("rect", "collab"),
    "BusinessInterface": ("rect", "ainterface"), "ApplicationInterface": ("rect", "ainterface"),
    "TechnologyInterface": ("rect", "ainterface"), "Service": ("round", "service"), "Process": ("round", "process"),
    "Function": ("round", "function"), "Event": ("event", None), "Path": ("rect", "path"),
    "BusinessObject": ("obj", None), "DataObject": ("obj", None), "ApplicationComponent": ("rect", "comp"),
    "Node": ("rect", "node"), "SystemSoftware": ("rect", "syssw"), "Artifact": ("rect", "artifact"),
    "Stakeholder": ("cut", "role"), "Driver": ("cut", "driver"), "Goal": ("cut", "goal"),
    "Outcome": ("cut", "outcome"), "Principle": ("cut", "principle"), "Requirement": ("cut", "requirement"),
    "Assessment": ("cut", None), "Value": ("cut", None), "Meaning": ("cut", None),
    "WorkPackage": ("round", "workpackage"), "Deliverable": ("wave", "deliverable"), "Plateau": ("rect", "plateau"),
    "AndJunction": ("junction", None), "OrJunction": ("junction", None),
}

ICON = {
    "actor": [("c", 8, 2.6, 2.2), ("p", "M8,4.8 V8.6 M4,6.3 H12 M8,8.6 L5,12 M8,8.6 L11,12")],
    "role": [("p", "M5,2 H12 A2.6,4 0 0 1 12,10 H5"), ("e", 5, 6, 2.6, 4)],
    "collab": [("c", 6, 6, 4.2), ("c", 10.5, 6, 4.2)],
    "service": [("r", 1, 3, 14, 7, 3.5)],
    "process": [("p", "M1,5 H10 V2.5 L15,6.5 L10,10.5 V8 H1 Z")],
    "function": [("p", "M2,4 L8,1 L14,4 V12 L8,9 L2,12 Z")],
    "comp": [("r", 4, 1, 11, 10, 0), ("r", 1.5, 3, 5, 2.4, 0), ("r", 1.5, 7, 5, 2.4, 0)],
    "ainterface": [("c", 11, 6, 3.4), ("p", "M1,6 H7.6")],
    "node": [("p", "M1,4 L4,1 H15 V9 L12,12 H1 Z M1,4 H12 V12 M12,4 L15,1")],
    "syssw": [("c", 7, 7, 4.4), ("p", "M6.5,2.8 A4.4,4.4 0 0 1 13.2,6.8")],
    "artifact": [("p", "M3,0.5 H10 L13,3.5 V11.5 H3 Z M10,0.5 V3.5 H13")],
    "driver": [("c", 8, 6, 4.6), ("p", "M8,0.4 V11.6 M2.4,6 H13.6 M4,2 L12,10 M12,2 L4,10"), ("cf", 8, 6, 1.5)],
    "goal": [("c", 8, 6, 5.4), ("c", 8, 6, 3.2), ("cf", 8, 6, 1.1)],
    "outcome": [("c", 7, 7, 4.6), ("c", 7, 7, 2.4), ("p", "M8,6 L14.5,0.5 M11.8,0.5 H14.5 V3.2")],
    "principle": [("r", 4, 0.5, 8, 11, 0), ("p", "M8,2.6 V7.4"), ("cf", 8, 9.4, 0.7)],
    "requirement": [("p", "M4.5,1 H15 L11.5,11 H1 Z")],
    "workpackage": [("p", "M12.8,8.5 A5,4.6 0 1 1 9.5,1.5"), ("p", "M8.2,-0.4 L10.2,1.6 L8.2,3.6")],
    "deliverable": [("p", "M1,1 H15 V9 Q11.5,6.6 8,9 T1,9 Z")],
    "plateau": [("p", "M5,2 H15 M3,6 H13 M1,10 H11")],
    "path": [("p", "M1,6 H15"), ("p", "M4,3.5 L1,6 L4,8.5 M12,3.5 L15,6 L12,8.5")],
}

# am4 relationship local name -> (path class, marker-start, marker-end); nearest ancestor wins (ReadAccess → Access …)
EDGES = {
    "Serving": ("e", None, "m-open"), "Realization": ("e e-dot", None, "m-tri"),
    "Assignment": ("e", "m-dot", "m-fill"), "Access": ("e e-acc", None, None),
    "ReadAccess": ("e e-acc", "m-open-s", None), "WriteAccess": ("e e-acc", None, "m-open-s"),
    "ReadWriteAccess": ("e e-acc", "m-open-s", "m-open-s"), "Flow": ("e e-d", None, "m-fill"),
    "Triggering": ("e", None, "m-fill"), "Composition": ("e", "m-dia-f", None),
    "Aggregation": ("e", "m-dia-h", None), "Influence": ("e e-d", None, "m-open"),
    "Association": ("e", None, None), "DirectedAssociation": ("e", None, "m-open"),
    "Specialization": ("e", None, "m-tri"),
}

ZH = {"MotivationElement": "动机", "Requirement": "需求", "Driver": "驱动因素", "Goal": "目标", "Outcome": "成果",
      "Principle": "原则", "Stakeholder": "干系人", "Assessment": "评估", "Value": "价值", "Meaning": "含义",
      "Role": "角色", "Process": "过程", "Function": "功能", "Service": "服务", "Event": "事件",
      "BusinessActor": "业务参与者", "BusinessObject": "业务对象", "DataObject": "数据对象",
      "ApplicationComponent": "应用组件", "ApplicationInterface": "应用接口", "Node": "节点",
      "SystemSoftware": "系统软件", "Artifact": "制品", "WorkPackage": "工作包", "Deliverable": "可交付物",
      "Plateau": "平台期", "Collaboration": "协作", "Serving": "服务于", "Realization": "实现",
      "Assignment": "指派", "Access": "访问", "ReadAccess": "读", "WriteAccess": "写", "ReadWriteAccess": "读写",
      "Flow": "流", "Triggering": "触发", "Composition": "组合", "Aggregation": "聚合", "Influence": "影响",
      "Association": "关联", "DirectedAssociation": "有向关联", "Specialization": "特化"}

NODE_W, BAND_PAD, LABEL_W, MARGIN = 168, 18, 64, 20

STYLE = """
svg{--bg:#ffffff;--fg:#18202d;--muted:#586375;--edge:#3d495b;--band:#f3f5f8;
 --am-biz:#fff4b3;--am-app:#c4edf7;--am-tech:#ccedc4;--am-mot:#ddd9f7;--am-imp:#fadcdc;--am-com:#eae4d7;
 --am-str:#f5deaa;--am-oth:#e2e5ea;--am-fg:#1c2230;--am-stroke:#596071}
@media (prefers-color-scheme:dark){svg{--bg:#151b24;--fg:#e5eaf1;--muted:#9ba6b7;--edge:#a9b3c2;--band:#1b222d;
 --am-biz:#4a4526;--am-app:#1e4550;--am-tech:#23442a;--am-mot:#38355b;--am-imp:#4c2e31;--am-com:#453e35;
 --am-str:#4d3f24;--am-oth:#33393f;--am-fg:#eef0f4;--am-stroke:#9aa3b2}}
text{font-family:-apple-system,"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",sans-serif}
.bg{fill:var(--bg)} .band{fill:var(--band)} .band-t{font-size:12px;font-weight:600;fill:var(--muted)}
.title{font-size:16px;font-weight:600;fill:var(--fg)} .sub{font-size:11px;fill:var(--muted)}
.am{stroke:var(--am-stroke);stroke-width:1.1} .am-t{font-size:12px;font-weight:500;fill:var(--am-fg)}
.am-biz{fill:var(--am-biz)} .am-app{fill:var(--am-app)} .am-tech{fill:var(--am-tech)} .am-mot{fill:var(--am-mot)}
.am-imp{fill:var(--am-imp)} .am-com{fill:var(--am-com)} .am-str{fill:var(--am-str)} .am-oth{fill:var(--am-oth)}
.ico{fill:none;stroke:var(--am-fg);stroke-width:1.1;stroke-linecap:round;stroke-linejoin:round}
.ico-f{fill:var(--am-fg);stroke:none}
.e{fill:none;stroke:var(--edge);stroke-width:1.3} .e-d{stroke-dasharray:6 4} .e-dot{stroke-dasharray:2 3}
.e-acc{stroke-dasharray:1.5 3}
.mk-s{fill:none;stroke:var(--edge);stroke-width:1.4;stroke-linejoin:round} .mk-f{fill:var(--edge)}
.mk-h{fill:var(--bg);stroke:var(--edge);stroke-width:1.2}
.lg-t{font-size:11px;fill:var(--fg)} .lg-h{font-size:11px;font-weight:600;fill:var(--muted)}
"""

MARKERS = """<defs>
<marker id="m-open" viewBox="0 0 10 10" refX="9.2" refY="5" markerWidth="10" markerHeight="10" orient="auto-start-reverse" markerUnits="userSpaceOnUse"><path class="mk-s" d="M1,1 L9,5 L1,9"/></marker>
<marker id="m-open-s" viewBox="0 0 10 10" refX="9.2" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse" markerUnits="userSpaceOnUse"><path class="mk-s" d="M1,1 L9,5 L1,9"/></marker>
<marker id="m-fill" viewBox="0 0 10 10" refX="9.5" refY="5" markerWidth="10" markerHeight="10" orient="auto-start-reverse" markerUnits="userSpaceOnUse"><path class="mk-f" d="M0,1 L10,5 L0,9 Z"/></marker>
<marker id="m-tri" viewBox="-1 -1 14 14" refX="12" refY="6" markerWidth="13" markerHeight="13" orient="auto" markerUnits="userSpaceOnUse"><path class="mk-h" d="M0,0 L12,6 L0,12 Z"/></marker>
<marker id="m-dot" viewBox="0 0 8 8" refX="4" refY="4" markerWidth="8" markerHeight="8" orient="auto" markerUnits="userSpaceOnUse"><circle class="mk-f" cx="4" cy="4" r="3"/></marker>
<marker id="m-dia-f" viewBox="-1 -1 14 12" refX="0" refY="5" markerWidth="14" markerHeight="12" orient="auto" markerUnits="userSpaceOnUse"><path class="mk-f" d="M0,5 L6,1.5 L12,5 L6,8.5 Z"/></marker>
<marker id="m-dia-h" viewBox="-1 -1 14 12" refX="0" refY="5" markerWidth="14" markerHeight="12" orient="auto" markerUnits="userSpaceOnUse"><path class="mk-h" d="M0,5 L6,1.5 L12,5 L6,8.5 Z"/></marker>
</defs>"""


def local(iri):
    return iri.rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def f(v):
    """Fixed-precision number for stable output."""
    s = f"{v:.1f}"
    return s[:-2] if s.endswith(".0") else s


# ------------------------------------------------------------------ selecting a view

def _members(ctx, model):
    """Model members written in the sources: iri -> asserted types."""
    rows = ctx.rows(f"SELECT DISTINCT ?x WHERE {{ ?x arch:inModel <{model}> }}")
    return {x: ctx.asserted.get(x, []) for (x,) in rows if x in ctx.asserted}


def _specializes_am4(ctx, t):
    """t is outside am4 and its nearest ancestor owned by a language module is an am4 class (an ArchiMate
    specialization), not a class of another notation aligned to am4 (bpmn:Process ⊑ am4:Process)."""
    if t.startswith(AM4):
        return False
    lang = next((d for d in ctx.ancestors(t) if getattr(owner(ctx.mods, d), "kind", None) == "Language"), None)
    return bool(lang and lang.startswith(AM4))


def _archimate_types(ctx, types):
    """The asserted types drawn with ArchiMate notation: am4 classes and ArchiMate specializations."""
    return sorted(t for t in set(types) if t.startswith(AM4) or _specializes_am4(ctx, t))


def _am4_type(ctx, types):
    """(local name of the most specific am4 class among the asserted ArchiMate types and their ancestors, or None;
    the specialization class IRI when the most specific asserted type is a specialization of it, else None)."""
    arch = _archimate_types(ctx, types)
    am = sorted({a for t in arch for a in ctx.ancestors(t) if a.startswith(AM4)})
    am = [t for t in am if not any(u != t and t in ctx.ancestors(u) for u in am)]
    if not am:
        return None, None
    spec = [t for t in arch if not t.startswith(AM4) and am[0] in ctx.ancestors(t)]
    spec = [t for t in spec if not any(u != t and t in ctx.ancestors(u) for u in spec)]
    return local(am[0]), (spec[0] if spec else None)


def _in_viewpoint(ctx, types, concepts):
    """An asserted type, or an ancestor of an asserted ArchiMate type, is one of the viewpoint's concepts."""
    return bool(set(types) & concepts or {a for t in _archimate_types(ctx, types) for a in ctx.ancestors(t)} & concepts)


def _spec_label(ctx, c):
    """The Chinese skos:prefLabel of a specialization class, its local name without one."""
    zh = sorted(l for l, g in ctx.rows(f"SELECT ?l (LANG(?l) AS ?g) WHERE {{ <{c}> skos:prefLabel ?l }}")
                if g.lower().startswith("zh"))
    return zh[0] if zh else local(c)


def _notation(ctx, types, rec):
    """Add "type" (the am4 local name, or the first asserted type's local name) and, for a specialization,
    "specialization" (its class IRI) and "specLabel" to rec."""
    t, spec = _am4_type(ctx, types)
    rec["type"] = t or local(sorted(types)[0])
    if spec:
        rec.update(specialization=spec, specLabel=_spec_label(ctx, spec))
    return rec


def select(ctx, model, view=None, viewpoint=None):
    """(title, subtitle, elements, relationships, warnings). elements: [{iri,type,label,band,definition}];
    relationships: [{iri,type,source,target}]; a specialization also has specialization (class IRI) and specLabel.
    Exactly one of view / viewpoint."""
    members = _members(ctx, model)
    ends = {}  # a relationship with several sources/targets is an L1 Violation; still pick deterministically
    for x, s, t in sorted(ctx.rows(
            f"SELECT ?x ?s ?t WHERE {{ ?x arch:inModel <{model}> ; arch:source ?s ; arch:target ?t }}")):
        ends.setdefault(x, (s, t))
    warnings = []
    if view:
        if view not in members or not ctx.is_a(view, ARCH + "Diagram"):
            raise ValueError(f"{view} is not an arch:Diagram in model {model}")
        vps = sorted(v for (v,) in ctx.rows(f"SELECT ?v WHERE {{ <{view}> arch:viewConformsToViewpoint ?v }}"))
        inview = {x for (x,) in ctx.rows(f"SELECT ?x WHERE {{ ?x arch:inView <{view}> }}")}
        elem_iris = {x for x in inview if x in members and x not in ends}
        explicit_rels = {x for x in inview if x in ends}
        title, vp = ctx.label(view) or local(view), (vps[0] if vps else None)
    else:
        vp = AM4VP + viewpoint  # the CLI accepts only a plain viewpoint name
        concepts = {c for (c,) in ctx.rows(f"SELECT ?c WHERE {{ <{vp}> arch:includesConcept ?c }}")}
        if not concepts:
            raise ValueError(f"unknown viewpoint or viewpoint without arch:includesConcept: {vp}")
        elem_iris = {x for x, ts in members.items() if x not in ends and _in_viewpoint(ctx, ts, concepts)}
        explicit_rels = set()
        title = None
    concepts = {c for (c,) in ctx.rows(f"SELECT ?c WHERE {{ <{vp}> arch:includesConcept ?c }}")} if vp else set()
    vp_label = (ctx.label(vp) or local(vp)) if vp else "（未声明视点）"
    title = title or vp_label
    elements = []
    for x in sorted(elem_iris):
        types = members[x]
        if concepts and not _in_viewpoint(ctx, types, concepts):
            warnings.append(f"{x}: type not in viewpoint {local(vp)}")
        band = next((k for k, sup, _ in BANDS if sup and ctx.is_a(x, AM4 + sup)), "oth")
        d = ctx.rows(f'SELECT ?d WHERE {{ <{x}> skos:definition ?d FILTER(LANGMATCHES(LANG(?d),"zh")) }}')
        elements.append(_notation(ctx, types, {"iri": x, "type": None, "label": ctx.label(x), "band": band,
                                               "definition": d[0][0] if d else ""}))
    rels = []
    for x in sorted(set(ends) & set(members)):
        s, t = ends[x]
        if s in elem_iris and t in elem_iris and s != t:
            rels.append(_notation(ctx, members[x], {"iri": x, "type": None, "source": s, "target": t}))
        elif x in explicit_rels:
            warnings.append(f"{x}: in view but an end is not, not drawn")
    sub = f"{local(model.rstrip('/'))} · {vp_label} · 元素 {len(elements)} · 关系 {len(rels)} · 由 tools/aisep.py diagram 从模型生成"
    return title, sub, elements, rels, warnings


# ------------------------------------------------------------------ text metrics

def tw(s, px):
    w = 0.0
    for ch in s:
        c = ord(ch)
        if c > 0x2E80: w += px
        elif ch.isupper(): w += px * 0.64
        elif ch.isalnum(): w += px * 0.56
        elif ch == " ": w += px * 0.3
        else: w += px * 0.42
    return w


def wrap(s, max_w, px):
    lines, cur = [], ""
    for ch in s:
        if tw(cur + ch, px) > max_w and cur.strip() and ch not in "，。、；：）」』！？,.;:)":
            lines.append(cur.strip()); cur = ch
        else:
            cur += ch
    if cur.strip():
        lines.append(cur.strip())
    return lines or [""]


def label_lines(e):
    """The wrapped text lines of an element's box: «specialization» first when it has one, then its name."""
    head = wrap(f"«{e['specLabel']}»", NODE_W - 48, 12) if e.get("specLabel") else []
    return head + wrap(e["label"], NODE_W - 48, 12)


def legend_lines(s, max_w):
    """The text lines of a legend item (.lg-t, 11px): s itself when it fits in max_w px, else wrapped like a box's
    label (wrap), so a long «specialization» stays in its legend column."""
    return [s] if tw(s, 11) <= max_w else wrap(s, max_w, 11)


def _legend_rows(texts, per_row):
    """Height of each legend row of items with text lines texts: 26, plus 14 for each line beyond the first of the
    row's longest text."""
    return [26 + 14 * (max(len(t) for t in texts[i:i + per_row]) - 1) for i in range(0, len(texts), per_row)]


def line_label_forms(s, room):
    """The forms a line label s (.sub, 11px) may take, each a list of text lines: s wrapped like a box's label (wrap)
    to NODE_W px, then to 2, 3, ... times that while s is wider (tw) and the width less 11 (a line breaks only when the
    next character, at most 11px, would pass the width) is under room (px: a first line that wide could not fit, unless
    wrap dropped white space where it ends, which may leave out a form whose lines would all fit), each
    kept only with fewer lines than the one before (a closing » left alone on a last line joins the line before, with
    the white space before it in s); last s on one line. Just [[s]] when s is at most NODE_W wide."""
    forms, k = [], 1
    while tw(s, 11) > k * NODE_W and k * NODE_W - 11 < room:
        lines = wrap(s, k * NODE_W, 11)
        if len(lines) > 1 and lines[-1] == "»":
            lines = lines[:-2] + [lines[-2] + s[len(s[:-1].rstrip()):]]
        if len(lines) > 1 and (not forms or len(lines) < len(forms[-1])):
            forms.append(lines)
        k += 1
    return forms + [[s]]


def label_box(x, y, anchor, w, n=1):
    """(x0, y0, x1, y1) of a line label's n text lines estimated as drawn (.sub, 11px, a line every 14px): width w
    (tw of the widest line), ascent 11 above the first baseline y, descent 3 below the last, placed on x by its
    text-anchor."""
    x0 = x - w / 2 if anchor == "middle" else x - w if anchor == "end" else x
    return x0, y - 11, x0 + w, y + 3 + 14 * (n - 1)


def _sides(x, y, horiz, d=0, h=0):
    """First-baseline positions of a label h px taller than one line (14 per extra line), d px further out than
    beside (x, y) on a line: above then below a horizontal stretch, right then left of a vertical one (centred on y),
    then the other two, then the four corners (above / below, starting right of x or ending left of it)."""
    above, below = (x, y - 5 - d - h, "middle"), (x, y + 16 + d, "middle")
    right, left = (x + 5 + d, y + 4 - h / 2, "start"), (x - 5 - d, y + 4 - h / 2, "end")
    corners = [(x + 5, y - 5 - d - h, "start"), (x - 5, y - 5 - d - h, "end"), (x + 5, y + 16 + d, "start"),
               (x - 5, y + 16 + d, "end")]
    return ([above, below, right, left] if horiz else [right, left, above, below]) + corners


def _gap(bb, pts):
    """Squared distance from text box bb (x0, y0, x1, y1) to the orthogonal polyline pts."""
    return min(max(bb[0] - max(a[0], b[0]), min(a[0], b[0]) - bb[2], 0) ** 2
               + max(bb[1] - max(a[1], b[1]), min(a[1], b[1]) - bb[3], 0) ** 2
               for a, b in (list(zip(pts, pts[1:])) or [(pts[0], pts[0])]))


def _line_label(pts, forms, boxes, ends, area):
    """(x, y, text-anchor, lines) of a relationship's «specialization» label, its text lines one of forms
    (line_label_forms; y the first baseline, the box of all lines label_box), each form placed the way graphviz / ELK
    place edge
    labels: candidate positions beside the polyline pts (its middle at half its length, then each segment's middle
    and eighths, nearest the middle along the line first; above then below a horizontal stretch, right then left of a
    vertical one), the first whose estimated text box (label_box) lies inside area (x0, y0, x1, y1: the canvas below
    the title and above the legend) and keeps 2 px (its halo) off pts and off boxes (every element's x, y, w, h), so
    the box as printed (one decimal) still misses them. When none is clear (no room between close boxes; a route
    between touching boxes collapsed to one point), rings of positions around those points (_sides), 4 px further out
    each ring up to 400 px. Of the forms placed so, the one nearest its line (the first of those as near). When no
    form has such a place, the same with the first of all those positions inside area clear of ends (the two end
    boxes); then the last form (one line) beside the middle."""
    segs = [(a, b, abs(b[0] - a[0]) + abs(b[1] - a[1])) for a, b in zip(pts, pts[1:])] or [(pts[0], pts[0], 0)]
    half, run, along, mid = sum(n for _, _, n in segs) / 2, 0.0, [], None
    for i, (a, b, n) in enumerate(segs):
        horiz = abs(b[0] - a[0]) >= abs(b[1] - a[1])
        if mid is None and (half <= run + n or i == len(segs) - 1):
            k = (half - run) / n if n else 0
            mid = (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, horiz)
        for j in range(1, 8) if n else ():
            along.append((abs(run + n * j / 8 - half), i, j, a[0] + (b[0] - a[0]) * j / 8,
                          a[1] + (b[1] - a[1]) * j / 8, horiz))
        run += n
    at = [mid] + [(x, y, h) for *_, x, y, h in sorted(along)]

    def every(up):
        yield from (c for p in at for c in _sides(*p, h=up)[:2])
        for d in range(0, 401, 4):
            for p in at:
                yield from _sides(*p, d, up)

    def clear(c, keep, w, n):
        bb = label_box(c[0], c[1], c[2], w, n)
        return area[0] <= bb[0] and bb[2] <= area[2] and area[1] <= bb[1] and bb[3] <= area[3] and \
            _gap(bb, pts) > 3.9 and not any(bb[0] < x + bw + 2 and x - 2 < bb[2] and bb[1] < y + bh + 2
                                           and y - 2 < bb[3] for x, y, bw, bh in keep)
    for keep in (boxes, ends):
        found = []
        for lines in forms:
            w, n = max(tw(s, 11) for s in lines), len(lines)
            c = next((c for c in every(14 * (n - 1)) if clear(c, keep, w, n)), None)
            if c:
                found.append((_gap(label_box(c[0], c[1], c[2], w, n), pts), c + (lines,)))
        if found:
            return min(found, key=lambda g: g[0])[1]
    return next(every(14 * (len(forms[-1]) - 1))) + (forms[-1],)


# ------------------------------------------------------------------ layout (ELK, tools/elk)

ELK_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "elk")
# Fixed options and a fixed seed: the same graph always gets the same coordinates (asserted by test_diagram.py).
ELK_OPTIONS = {
    "elk.algorithm": "layered", "elk.direction": "DOWN", "elk.randomSeed": "1",
    "elk.partitioning.activate": "true", "elk.edgeRouting": "ORTHOGONAL",
    "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
    "elk.spacing.nodeNode": "28", "elk.layered.spacing.nodeNodeBetweenLayers": "46",
    "elk.spacing.edgeNode": "14", "elk.spacing.edgeEdge": "8",
    "elk.padding": f"[top=0,left={LABEL_W + BAND_PAD},bottom=0,right={BAND_PAD}]",
}


class RendererUnavailable(RuntimeError):
    """No layout, so no SVG: elkjs not installed (`elkjs-missing`), node not on PATH (`node-missing`), ELK ran out of
    time (`layout-timeout`) or failed or printed no JSON (`layout-failed`). A RuntimeError, so the CLI's handling is
    unchanged; the MCP view tool maps it to one error code."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


ELK_TIMEOUT = 120  # seconds


def elk_layout(graph):
    """Run tools/elk/layout.cjs (elkjs, pinned in tools/elk/package-lock.json) on an ELK JSON graph."""
    if not os.path.isdir(os.path.join(ELK_DIR, "node_modules", "elkjs")):
        raise RendererUnavailable("elkjs-missing", "elkjs is not installed: run `npm ci --prefix tools/elk --ignore-scripts`")
    try:
        p = subprocess.run(["node", os.path.join(ELK_DIR, "layout.cjs")], input=json.dumps(graph), cwd=ELK_DIR,
                           capture_output=True, text=True, timeout=ELK_TIMEOUT)
    except FileNotFoundError:
        raise RendererUnavailable("node-missing", "node is not on PATH (needed by elkjs; Node >= 20)") from None
    except subprocess.TimeoutExpired:
        raise RendererUnavailable("layout-timeout", f"ELK layout did not finish in {ELK_TIMEOUT} s") from None
    if p.returncode != 0:
        raise RendererUnavailable("layout-failed", f"ELK layout failed: {p.stderr.strip()[-400:]}")
    try:  # a JSONDecodeError is a ValueError, which callers read as "bad input": it is the layout that failed
        return json.loads(p.stdout)
    except ValueError:
        raise RendererUnavailable("layout-failed", f"ELK layout printed no JSON: {p.stdout.strip()[:200]!r}") from None


# XML 1.0 Char (production [2]); anything else (C0 controls but tab/LF/CR, U+FFFE/FFFF, lone surrogates) makes the
# document not well-formed, and no escape can carry it. The SVG renderers refuse such text rather than drop it silently.
NOT_XML_CHAR = re.compile("[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


class TextNotXml(ValueError):
    """Model text has a character XML 1.0 cannot carry. Its own class, so callers map only this refusal to
    `text-not-xml` and any other ValueError from a renderer stays an internal error."""


def check_xml_text(*values):
    """Raise TextNotXml if a string anywhere in values (dicts, lists, tuples, sets walked) has a character XML 1.0
    cannot carry. Run before layout, so a refused view costs no node process."""
    stack = list(values)
    while stack:
        v = stack.pop()
        if isinstance(v, str):
            c = NOT_XML_CHAR.search(v)
            if c:
                raise TextNotXml(f"model text contains U+{ord(c.group()):04X}, a character XML 1.0 cannot carry: {v[:80]!r}")
        elif isinstance(v, dict):
            stack.extend(v.keys()); stack.extend(v.values())
        elif isinstance(v, (list, tuple, set, frozenset)):
            stack.extend(v)


def layout(elements, rels, lines):
    """{iri: (x, y, w, h)}, {rel iri: [(x, y), ...]} from ELK. Nodes are sized by their wrapped labels; each ArchiMate
    domain band is an ELK partition, so bands come out top to bottom without overlapping."""
    order = [k for k, _, _ in BANDS]
    nid = {e["iri"]: f"n{i}" for i, e in enumerate(elements)}
    # With more than one band, separateConnectedComponents goes off: layered splits the graph into connected components
    # before the partition constraints are added, so an unconnected element would be laid out alone and packed beside or
    # above other bands (bands overlap). One band has nothing to overlap, so it keeps the default component packing.
    multi = len({e["band"] for e in elements}) > 1
    graph = {"id": "root",
             "layoutOptions": {**ELK_OPTIONS, "elk.separateConnectedComponents": "false"} if multi else ELK_OPTIONS,
             "children": [{"id": nid[e["iri"]], "width": NODE_W, "height": max(54, 22 + 16 * len(lines[e["iri"]])),
                           "layoutOptions": {"elk.partitioning.partition": str(order.index(e["band"]))}}
                          for e in elements],
             "edges": [{"id": f"e{i}", "sources": [nid[r["source"]]], "targets": [nid[r["target"]]]}
                       for i, r in enumerate(rels)]}
    out = elk_layout(graph)
    pos = {c["id"]: (c["x"], c["y"], c["width"], c["height"]) for c in out.get("children", [])}
    routes = {}
    for e in out.get("edges", []):
        s = e["sections"][0]
        routes[e["id"]] = [(s["startPoint"]["x"], s["startPoint"]["y"])] + \
                          [(b["x"], b["y"]) for b in s.get("bendPoints", [])] + [(s["endPoint"]["x"], s["endPoint"]["y"])]
    return ({e["iri"]: pos[nid[e["iri"]]] for e in elements},
            {r["iri"]: routes[f"e{i}"] for i, r in enumerate(rels)}, out.get("width", 0), out.get("height", 0))



# ------------------------------------------------------------------ rendering

def _shape(e, x, y, w, h):
    shape = SHAPES.get(e["type"], ("rect", None))[0]
    cls = f'am am-{e["band"]}'
    if shape in ("rect", "obj"):
        out = [f'<rect x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}" rx="1.5" class="{cls}"/>']
        if shape == "obj":
            out.append(f'<line x1="{f(x)}" y1="{f(y + 16)}" x2="{f(x + w)}" y2="{f(y + 16)}" class="am"/>')
        return out
    if shape == "round":
        return [f'<rect x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}" rx="12" class="{cls}"/>']
    if shape == "cut":
        c = 10
        return [f'<path d="M{f(x + c)},{f(y)} H{f(x + w - c)} L{f(x + w)},{f(y + c)} V{f(y + h - c)} L{f(x + w - c)},'
                f'{f(y + h)} H{f(x + c)} L{f(x)},{f(y + h - c)} V{f(y + c)} Z" class="{cls}"/>']
    if shape == "event":
        return [f'<path d="M{f(x)},{f(y)} H{f(x + w - h / 2)} A{f(h / 2)},{f(h / 2)} 0 0 1 {f(x + w - h / 2)},{f(y + h)} '
                f'H{f(x)} L{f(x + 14)},{f(y + h / 2)} Z" class="{cls}"/>']
    if shape == "wave":
        return [f'<path d="M{f(x)},{f(y)} H{f(x + w)} V{f(y + h - 8)} Q{f(x + w * 0.75)},{f(y + h - 20)} {f(x + w / 2)},'
                f'{f(y + h - 8)} T{f(x)},{f(y + h - 8)} Z" class="{cls}"/>']
    return [f'<circle cx="{f(x + w / 2)}" cy="{f(y + h / 2)}" r="7" class="{cls}"/>']  # junction


def _icon(name, ox, oy):
    out = []
    for d in ICON.get(name or "", []):
        if d[0] in ("c", "cf"):
            out.append(f'<circle cx="{f(ox + d[1])}" cy="{f(oy + d[2])}" r="{f(d[3])}" class="{"ico" if d[0] == "c" else "ico-f"}"/>')
        elif d[0] == "e":
            out.append(f'<ellipse cx="{f(ox + d[1])}" cy="{f(oy + d[2])}" rx="{f(d[3])}" ry="{f(d[4])}" class="ico"/>')
        elif d[0] == "r":
            out.append(f'<rect x="{f(ox + d[1])}" y="{f(oy + d[2])}" width="{f(d[3])}" height="{f(d[4])}" rx="{f(d[5])}" class="ico"/>')
        else:
            out.append(f'<path d="{d[1]}" transform="translate({f(ox)},{f(oy)})" class="ico"/>')
    return out


def _spec_attr(rec):
    """data-specialization="<class IRI>" (with a trailing space) for a specialization, else nothing."""
    return f'data-specialization="{escape(rec["specialization"])}" ' if rec.get("specialization") else ""


def render(title, sub, elements, rels, stored=None, meta=None):
    """The SVG of a view. stored: the "nodes" of the view's layout file, or None (no layout: ELK's drawing, unchanged).
    meta: a dict that, when given, gets "origin" (where graph / layout coordinates (0, 0) are in the SVG: a hit box
    minus origin is the stored x, y) and "warnings" (the layout's [(rule, focus, message)], empty without one)."""
    check_xml_text(title, sub, elements, rels)
    by = {e["iri"]: e for e in elements}
    lines = {e["iri"]: label_lines(e) for e in elements}
    box, route, gw, gh = layout(elements, rels, lines) if elements else ({}, {}, 0, 0)
    top = MARGIN + 46 + BAND_PAD  # graph origin
    order, notes, origin = sorted(box), [], (MARGIN, top)
    if stored is not None:
        c = lay.compose("archimate", box, stored, [(r["iri"], r["source"], r["target"]) for r in rels],
                        band={e["iri"]: e["band"] for e in elements}, bands=[k for k, _, _ in BANDS],
                        reserve=(LABEL_W + BAND_PAD, 0))
        box, order, notes = c["boxes"], c["order"], c["warnings"]
        route = {r["iri"]: lay.route(box[r["source"]], box[r["target"]]) for r in rels}
        gw = max((x + w for x, _, w, _ in box.values()), default=0) + BAND_PAD
        gh = max((y_ + h for _, y_, _, h in box.values()), default=0)
        origin = (MARGIN + c["shift"][0], top + c["shift"][1])
    width = max(MARGIN * 2 + gw, 560)
    # bands: vertical extent of each band's nodes (ELK partitions do not interleave)
    bands = []
    for key, _, name in BANDS:
        ys = [(box[e["iri"]][1], box[e["iri"]][1] + box[e["iri"]][3]) for e in elements if e["band"] == key]
        if ys:
            bands.append((name, top + min(a for a, _ in ys) - BAND_PAD, top + max(b for _, b in ys) + BAND_PAD))
    y = top + gh + BAND_PAD + 24
    etypes = sorted({(e["band"], e["type"], e.get("specLabel", "")) for e in elements},
                    key=lambda t: ([b[0] for b in BANDS].index(t[0]), t[1], t[2]))
    rtypes = sorted({(r["type"], r.get("specLabel", "")) for r in rels})
    per_row = max(1, int((width - 2 * MARGIN - 60) // 150))
    etexts = [legend_lines(f"«{spec}»" if spec else ZH.get(t, t), 150 - 36) for _, t, spec in etypes]
    rtexts = [legend_lines(f"«{spec}»" if spec else ZH.get(t, t), 150 - 40) for t, spec in rtypes]
    erows, rrows = _legend_rows(etexts, per_row), _legend_rows(rtexts, per_row)
    height = y + 22 + sum(erows) + sum(rrows) + MARGIN

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {f(width)} {f(height)}" width="{f(width)}" '
           f'height="{f(height)}" role="img" aria-label="{escape(title)}">',
           f"<style>{STYLE}</style>", MARKERS,
           f'<rect class="bg" x="0" y="0" width="{f(width)}" height="{f(height)}"/>',
           f'<text x="{MARGIN}" y="{MARGIN + 14}" class="title">{escape(title)}</text>',
           f'<text x="{MARGIN}" y="{MARGIN + 32}" class="sub">{escape(sub)}</text>']
    for name, y0, y1 in bands:
        out.append(f'<rect class="band" x="{MARGIN}" y="{f(y0)}" width="{f(width - 2 * MARGIN)}" height="{f(y1 - y0)}" rx="8"/>')
        out.append(f'<text class="band-t" x="{MARGIN + 12}" y="{f(y0 + 20)}">{name}</text>')
    for r in rels:
        pts = [(MARGIN + x, top + y_) for x, y_ in route[r["iri"]]]
        d = "M" + " L".join(f"{f(x)},{f(y_)}" for x, y_ in pts)
        cls, ms, me = EDGES.get(r["type"], ("e", None, None))
        mk = (f' marker-start="url(#{ms})"' if ms else "") + (f' marker-end="url(#{me})"' if me else "")
        tip = f'{r.get("specLabel") or ZH.get(r["type"], r["type"])}：{by[r["source"]]["label"]} → {by[r["target"]]["label"]}'
        out.append(f'<path data-kind="relationship" data-iri="{escape(r["iri"])}" data-type="am4:{escape(r["type"])}" '
                   + _spec_attr(r) +
                   f'data-source="{escape(r["source"])}" data-target="{escape(r["target"])}" '
                   f'd="{d}" class="{cls}"{mk}><title>{escape(tip)}</title></path>')
        if r.get("specLabel"):
            at = {n: (MARGIN + x, top + y_, w, h) for n, (x, y_, w, h) in box.items()}
            forms = line_label_forms(f'«{r["specLabel"]}»', width - 4)
            lx, ly, anchor, tl = _line_label(pts, forms, list(at.values()), [at[r["source"]], at[r["target"]]],
                                             (2, MARGIN + 36, width - 2, y))
            body = escape(tl[0]) if len(tl) == 1 else "".join(
                f'<tspan x="{f(lx)}" dy="{14 if k else 0}">{escape(s)}</tspan>' for k, s in enumerate(tl))
            out.append(f'<text x="{f(lx)}" y="{f(ly)}" text-anchor="{anchor}" class="sub" style="paint-order:stroke;'
                       f'stroke:var(--bg);stroke-width:3px;stroke-linejoin:round">{body}</text>')
    for n in order:
        e = by[n]
        x, y0, w, h = MARGIN + box[n][0], top + box[n][1], box[n][2], box[n][3]
        shape, icon = SHAPES.get(e["type"], ("rect", None))
        tip = f'{e.get("specLabel") or ZH.get(e["type"], e["type"])}：{e["label"]}' + \
            (f'\n{e["definition"]}' if e["definition"] else "")
        out.append(f'<g data-kind="element" data-iri="{escape(n)}" data-type="am4:{escape(e["type"])}" '
                   + _spec_attr(e) + f'data-box="{f(x)} {f(y0)} {f(w)} {f(h)}"><title>{escape(tip)}</title>')
        out += _shape(e, x, y0, w, h)
        out += _icon(icon, x + w - 21, y0 + 6)
        t0 = y0 + (16 if shape == "obj" else 0)
        ty = t0 + (y0 + h - t0) / 2 - 8 * len(lines[n]) + 12
        for k, s in enumerate(lines[n]):
            out.append(f'<text x="{f(x + w / 2)}" y="{f(ty + 16 * k)}" text-anchor="middle" class="am-t">{escape(s)}</text>')
        out.append("</g>")
    out.append(f'<text class="lg-h" x="{MARGIN}" y="{f(y + 12)}">图例</text>')
    ly = y + 22
    for i, (band, t, spec) in enumerate(etypes):
        lx, yy = MARGIN + 60 + (i % per_row) * 150, ly + sum(erows[:i // per_row])
        out += _shape({"type": t, "band": band}, lx, yy, 30, 18)
        out += _icon(SHAPES.get(t, ("rect", None))[1], lx + 7, yy + 3)
        for k, s in enumerate(etexts[i]):
            out.append(f'<text class="lg-t" x="{f(lx + 36)}" y="{f(yy + 13 + 14 * k)}">{escape(s)}</text>')
    ly += sum(erows)
    for i, (t, spec) in enumerate(rtypes):
        lx, yy = MARGIN + 60 + (i % per_row) * 150, ly + sum(rrows[:i // per_row]) + 9
        cls, ms, me = EDGES.get(t, ("e", None, None))
        mk = (f' marker-start="url(#{ms})"' if ms else "") + (f' marker-end="url(#{me})"' if me else "")
        out.append(f'<path d="M{f(lx + 2)},{f(yy)} L{f(lx + 32)},{f(yy)}" class="{cls}"{mk}/>')
        for k, s in enumerate(rtexts[i]):
            out.append(f'<text class="lg-t" x="{f(lx + 40)}" y="{f(yy + 4 + 14 * k)}">{escape(s)}</text>')
    out.append("</svg>")
    if meta is not None:
        meta.update(origin=origin, warnings=notes)
    return "\n".join(out) + "\n"

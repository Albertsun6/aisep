"""Acceptance test for ArchiMate specializations in `aisep.py diagram` (language customization: a class outside am4 that
specializes an am4 class is drawn with that class's notation and «its Chinese label» above the name or on the line).

Fixture: a copy of models/workbench plus one file with an organizational requirement elaborated by an
aisep:Specification (aisep:Elaboration ⊑ am4:Aggregation), aggregating an aisep:AcceptanceCriterion, a model's own
subclass of am4:Device and a subclass of that (one member asserted both, the parent IRI sorting first), a member
asserted both aisep:Specification and am4:Requirement, a model class with no Chinese label, one with a long Chinese
label (wrapped to 2 lines in its box and in the legend, the legend text staying in its column and inside the SVG),
one with a Chinese label in both zh and zh-Hans (the smaller string shown, in python processes with different
PYTHONHASHSEED), and a declared view (MotivationViewpoint) of the first three. What the viewpoints add from the
workbench itself (criteria, elaborations) is counted by SPARQL, not written down. The unmodified procurement
and workbench models are drawn in every am4
viewpoint: elements drawn before (asserted type in the viewpoint, no specialization asserted) and the relationships
among them not asserted a specialization stay, unspecialized; the only additions are specializations (a class outside
the language modules' namespaces with an am4 superclass and none of another language module). Full scan: copies of both models with every am4 relationship specialized,
drawn in every am4 viewpoint: every «label» text box (with its halo) overlaps no element box, stays inside the canvas
and stays off its line (a dense model may push it to a far ring, so no upper bound there). Layout-file constructions with no room beside the line's middle (boxes side by side
32px apart; 20px apart with a jog; stacked touching and side by side touching, the route one point; side by side
touching, one taller; stacked 18 or 20px apart and offset, the label at a corner of the fallback's rings; stacked 40px
apart with a short jog): the same, and the label is within 6px of the nearest free place found by brute force, at the
exact place for all but the first two;
the middle blocked by a third box: the exact place along the line; one clear horizontal stretch: above its middle;
a long label beside a line near the SVG's right
edge, and a longer one beside a line near its left edge with a box right of the line: inside the canvas. Long line labels
(WRAP): in a narrow ELK drawing of two elements (32, 48, 80 Chinese characters, a long English name without spaces),
above a horizontal stretch at the top of the drawing, beside a line near either edge, and with no room for any form:
each drawn line inside the canvas below the title (MARGIN + 36) and above the legend, overlapping no element box and off
its own line; the lines are the name cut in order (by width, not at spaces); placed exactly where each construction puts
them, one of them across another relationship's line (only its own line is avoided); a box at the canvas's top or
bottom edge to the pixel stays, 0.5px past it moves; with no form clear of every element box but one clear of the two
ends, drawn in several lines over the third box; names with & and < escaped (the SVG parses). Every layout-file
drawing (those before the long line labels, and 12 more stacked pairs) has the same bytes in python
processes with different PYTHONHASHSEED. Expected element sets come from SPARQL run
through `aisep.py query`, never from aisep/diagram.py. Each claim prints CONFIRMED / REFUTED with evidence;
exit 0 only if every claim is CONFIRMED.

Run:  <venv python> tests/acceptance/test_diagram_specialization.py      (also run by `aisep.py test`)
"""
import functools, glob, json, os, re, shutil, subprocess, sys, tempfile
from xml.etree import ElementTree

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AISEP = os.path.join(ROOT, "tools", "aisep.py")
M = "https://aisep.example/model/workbench/"
VP = "https://meta.linked.archi/archimate4/viewpoints#"
AM4 = "https://meta.linked.archi/archimate4/onto#"
AISEP_NS = "https://aisep.example/ont/aisep#"
SVG = "{http://www.w3.org/2000/svg}"
VIEW = M + "view-specProbe"
REQ, SPEC, AC, SRV = M + "reqSpecProbe", M + "specSpecProbe", M + "acSpecProbe", M + "specProbeServer"
ELAB, AGG = M + "rel-reqSpecProbe-elaboratedBy-specSpecProbe", M + "rel-reqSpecProbe-aggregates-acSpecProbe"
SRV_CLASS = M + "SpecProbeServer"
GPU, GPU_CLASS = M + "specProbeGpuServer", M + "SpecProbeServerGpu"
DUAL, NOZH, NOZH_CLASS = M + "specSpecProbeDual", M + "specProbeHost", M + "SpecProbeHost"
LONGSPEC, LONGSPEC_CLASS = M + "specProbeLongHost", M + "SpecProbeLongHost"
# a specialization class with a Chinese prefLabel in both zh and zh-Hans: the smaller string (乙 U+4E59 < 甲 U+7532),
# whichever language tag it has, in every process
BILING, BILING_LABEL = M + "specProbeBilingualHost", "探针双标签服务器乙"
PROC = "https://aisep.example/model/procurement/"
results = []
# stored layouts (aisep/layout.py) of the declared view, drawn by dg.render: GROW a box smaller than its natural size;
# PAIRS (name, layout, why) with no room beside the line's middle, why "box" (beside the middle overlaps an end box),
# "point" (the route is one point) or "line" (beside the middle crosses the line itself): side by side 32px apart (the
# middle on the vertical stretch between them), 20px apart and 15px lower (a short jog), stacked touching and side by
# side touching (the route collapses to one point on the shared edge), side by side touching with one taller (the route
# an 8px stretch on the shared edge), stacked 18px apart and offset (the route turns back into the gap, the label at a
# corner of the rings), stacked 20px apart offset either way (a Z route, the label at a corner), stacked 40px apart
# offset 36px (a short jog: beside the middle crosses the jog's own stubs, the nearest place 2px off the line); several
# are placed by the rings of the fallback; BLOCKED the line's middle covered by a third box; LONG a long label
# (LONG_LABEL) beside a vertical stretch at the canvas's right
GROW = {SPEC: {"x": 400, "y": 10, "w": 100, "h": 20}, REQ: {"x": 120, "y": 10, "w": 168, "h": 54}}
PAIRS = (("side by side 32px apart", {REQ: {"x": 120, "y": 10, "w": 168, "h": 54},
                                      SPEC: {"x": 320, "y": 40, "w": 168, "h": 70}}, "box"),
         ("side by side 20px apart, 15px lower", {REQ: {"x": 0, "y": 0, "w": 168, "h": 54},
                                                  SPEC: {"x": 188, "y": 15, "w": 168, "h": 70}}, "box"),
         ("stacked touching", {REQ: {"x": 120, "y": 10, "w": 168, "h": 54},
                               SPEC: {"x": 120, "y": 64, "w": 168, "h": 70}}, "point"),
         ("side by side touching", {REQ: {"x": 120, "y": 10, "w": 168, "h": 70},
                                    SPEC: {"x": 288, "y": 10, "w": 168, "h": 70}}, "point"),
         ("side by side touching, one 16px taller", {REQ: {"x": 120, "y": 10, "w": 168, "h": 54},
                                                     SPEC: {"x": 288, "y": 10, "w": 168, "h": 70}}, "box"),
         ("stacked 18px apart, 88px right", {REQ: {"x": 0, "y": 0, "w": 168, "h": 54},
                                             SPEC: {"x": 88, "y": 72, "w": 168, "h": 70}}, "box"),
         ("stacked 20px apart, 100px left", {REQ: {"x": 120, "y": 100, "w": 168, "h": 54},
                                             SPEC: {"x": 20, "y": 174, "w": 168, "h": 70}}, "box"),
         ("stacked 20px apart, 90px right", {REQ: {"x": 120, "y": 100, "w": 168, "h": 54},
                                             SPEC: {"x": 210, "y": 174, "w": 168, "h": 70}}, "box"),
         ("stacked 40px apart, 36px left", {REQ: {"x": 120, "y": 10, "w": 168, "h": 54},
                                            SPEC: {"x": 84, "y": 104, "w": 168, "h": 70}}, "line"))
BLOCKED = {REQ: {"x": 0, "y": 0, "w": 168, "h": 54}, SPEC: {"x": 400, "y": 200, "w": 168, "h": 54},
           AC: {"x": 200, "y": 100, "w": 168, "h": 54}}
LONG = {AC: {"x": 0, "y": 0, "w": 168, "h": 54}, REQ: {"x": 400, "y": 0, "w": 168, "h": 54},
        SPEC: {"x": 400, "y": 150, "w": 168, "h": 54}}
LONG_LABEL = "超长特化名用于画布右缘探针"
# its mirror at the canvas's left: the pair stacked at the left of the drawing, the criterion right of the line between
# them, so the label (LEFT_LABEL, longer) fits neither right of the line (the criterion) nor left of it (the SVG's edge)
LEFT = {REQ: {"x": 0, "y": 0, "w": 168, "h": 54}, SPEC: {"x": 0, "y": 120, "w": 168, "h": 54},
        AC: {"x": 90, "y": 60, "w": 168, "h": 54}}
LEFT_LABEL = "采购平台报价服务部署节点特化类型名称"
# long specializations of the declared view's specification and criterion: in its legend (3 columns, 560px wide) the
# first sorts into the middle column, the second into the last one; unwrapped, one would run into the next item, the
# other out of the SVG
LEGEND_LONG = {SPEC: "超长特化名称的探针服务器类", AC: "验收标准超长特化名称探针类"}
# two boxes side by side 232px apart, vertical centres level: the route one horizontal stretch, its middle clear
HORIZ = {REQ: {"x": 0, "y": 8, "w": 168, "h": 54}, SPEC: {"x": 400, "y": 0, "w": 168, "h": 70}}
# long line labels: the names (WRAP_NAMES, cut from WRAP_HAN) and the stored layouts they are drawn with. A label wider
# than an element box (NODE_W, 168px) may be wrapped into lines (aisep.diagram.line_label_forms): a narrow ELK drawing of
# REQ and SPEC alone (layout None); HORIZ (a horizontal stretch at the top of the drawing: 6 lines above it would reach
# the title, below it the legend); LEFT_WRAP (boxes 100px wide at the drawing's left, the line down their middle, the
# criterion right of it); LONG (the line near the SVG's right edge); WRAP_SIDE (boxes side by side 92px apart: no room
# for any form of a 300-character name). WRAP_LINES: number of lines of each name in the narrow drawing. WRAP_AT: the
# exact (x, y, text-anchor) of the label, as drawn when this test was written, in the declared view's ELK drawing with
# the 80-character name (the corner above-right of a point on the line) and with the 32-character name (on one line,
# across the aggregation's line: other relationships' lines are not avoided), with WRAP_CORNER (the corner above-left)
# and with WRAP_SAME (a form with as many lines as the narrower one before it is not tried: 48 characters wrapped to
# 3 x 168px would sit nearer the line than the 168px wrap drawn, but has as many lines as the 2 x 168px wrap).
# EDGE_AT(h): REQ and SPEC h px tall side by side 232px apart at the top, one horizontal stretch between their centres
# (h / 2 below the graph's top), to put a label's box at the canvas's top or bottom edge to the pixel. WRAP_MIDDLE: no
# form of the 300-character name clear of every element box, one clear of the two ends (REQ, SPEC), drawn over AC
WRAP_HAN = "规格具体化采购平台报价服务部署节点特化类型名称验收标准组织层需求聚合关系探针超长"
WRAP_NAMES = {"32": WRAP_HAN[:32], "48": (WRAP_HAN * 2)[:48], "80": (WRAP_HAN * 3)[:80],
              "en": "ProcurementPlatformQuotationServiceDeploymentNodeSpecializationTypeName",
              "40": WRAP_HAN, "16": WRAP_HAN[:16], "29": WRAP_HAN[:29], "29 space": WRAP_HAN[:29] + " ", "comma": WRAP_HAN[:14] + "，" + WRAP_HAN[14:30],
              "spaces": "Quotation Service Deployment Node Specialization Type Name For Procurement",
              "300": (WRAP_HAN * 8)[:300], "64": (WRAP_HAN * 2)[:64]}


def EDGE_AT(h):
    return {REQ: {"x": 0, "y": 0, "w": 168, "h": h}, SPEC: {"x": 400, "y": 0, "w": 168, "h": h}}


WRAP_MIDDLE = {REQ: {"x": 40, "y": 140, "w": 168, "h": 70}, SPEC: {"x": 240, "y": 240, "w": 168, "h": 140},
               AC: {"x": 240, "y": 40, "w": 168, "h": 140}}
LEFT_WRAP = {REQ: {"x": 0, "y": 0, "w": 100, "h": 54}, SPEC: {"x": 0, "y": 120, "w": 100, "h": 54},
             AC: {"x": 60, "y": 60, "w": 168, "h": 54}}
WRAP_SIDE = {REQ: {"x": 0, "y": 0, "w": 168, "h": 54}, SPEC: {"x": 260, "y": 0, "w": 168, "h": 54}}
WRAP_CORNER = {REQ: {"x": 300, "y": 200, "w": 168, "h": 54}, SPEC: {"x": 0, "y": 200, "w": 168, "h": 54},
               AC: {"x": 300, "y": 140, "w": 168, "h": 54}}
WRAP_SAME = {REQ: {"x": 300, "y": 200, "w": 168, "h": 54}, SPEC: {"x": 180, "y": 320, "w": 168, "h": 54},
             AC: {"x": 600, "y": 140, "w": 168, "h": 54}}
WRAP_LINES = {"narrow 32": 3, "narrow 48": 2, "narrow 80": 3, "narrow en": 3}
WRAP_AT = {"declared view 80": (None, "80", ("330", "73", "start")),
           "declared view 32": (None, "32", ("377", "161", "end")),
           "corner 80": (WRAP_CORNER, "80", ("331", "209", "end")),
           "same lines 48": (WRAP_SAME, "48", ("379", "387", "start"))}
# label (x, y, text-anchor) of the constructions placed by the fallback's rings or the jog, as drawn when this test was
# written: the rings stop at the first clear place in their fixed order (sides, then corners), so any change of that
# order or of the 2px kept off the line moves them
RING_AT = {"stacked touching": ("224", "87", "middle"), "side by side touching": ("308", "177", "middle"),
           "side by side touching, one 16px taller": ("303", "161", "end"),
           "stacked 18px apart, 88px right": ("235", "151", "start"),
           "stacked 20px apart, 100px left": ("241", "251.5", "start"),
           "stacked 20px apart, 90px right": ("274", "251.5", "start"),
           "stacked 40px apart, 36px left": ("197", "163", "middle")}
# more stacked pairs for the cross-process check only: SPEC below REQ by each gap, offset sideways by each shift;
# in all but 2 of them another order of the rings' sides or corners gives another label place
GRID = [{REQ: {"x": 120, "y": 10, "w": 168, "h": 54}, SPEC: {"x": 120 + dx, "y": 64 + gap, "w": 168, "h": 70}}
        for gap in (4, 18, 40) for dx in (-120, -100, 90, 120)]
SEEDS = ("0", "1", "2", "5")  # PYTHONHASHSEED values for the cross-process check (they order a set of positions 3 ways)
OFF = 1.9  # a label's text box keeps more than this off its own line: its 2px halo, less printing round-off
CHILD = """import json, os, sys
sys.path[:0] = [sys.argv[1], os.path.join(sys.argv[1], "tests", "acceptance")]
import test_diagram_specialization as T
json.dump({"svgs": T.layout_svgs(sys.argv[2:]), "bilingual": T.bilingual_label(sys.argv[2:])}, sys.stdout)
"""

FIXTURE = f"""@prefix :      <{M}> .
@prefix aisep: <{AISEP_NS}> .
@prefix arch:  <https://meta.linked.archi/core#> .
@prefix am4:   <https://meta.linked.archi/archimate4/onto#> .
@prefix skos:  <http://www.w3.org/2004/02/skos/core#> .
@prefix rdfs:  <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl:   <http://www.w3.org/2002/07/owl#> .

:reqSpecProbe a am4:Requirement ;
    arch:inModel <{M}> ;
    skos:prefLabel "出图探针组织需求"@zh ;
    arch:inView <{VIEW}> .

:specSpecProbe a aisep:Specification ;
    arch:inModel <{M}> ;
    skos:prefLabel "出图探针分级规则超十万元走二级"@zh ;
    arch:inView <{VIEW}> .

:rel-reqSpecProbe-elaboratedBy-specSpecProbe a aisep:Elaboration ;
    arch:inModel <{M}> ;
    arch:source :reqSpecProbe ;
    arch:target :specSpecProbe ;
    arch:inView <{VIEW}> .

:specSpecProbeDual a aisep:Specification, am4:Requirement ;
    arch:inModel <{M}> ;
    skos:prefLabel "出图探针双断言规格"@zh .

:rel-reqSpecProbe-elaboratedBy-specSpecProbeDual a aisep:Elaboration ;
    arch:inModel <{M}> ;
    arch:source :reqSpecProbe ;
    arch:target :specSpecProbeDual .

:acSpecProbe a aisep:AcceptanceCriterion ;
    arch:inModel <{M}> ;
    skos:prefLabel "出图探针十万元一级"@zh ;
    arch:inView <{VIEW}> .

:rel-reqSpecProbe-aggregates-acSpecProbe a am4:Aggregation ;
    arch:inModel <{M}> ;
    arch:source :reqSpecProbe ;
    arch:target :acSpecProbe ;
    arch:inView <{VIEW}> .

:SpecProbeServer a owl:Class ;
    rdfs:subClassOf am4:Device ;
    skos:prefLabel "探针服务器"@zh .

:specProbeServer a :SpecProbeServer ;
    arch:inModel <{M}> ;
    skos:prefLabel "出图探针推理机"@zh .

:SpecProbeServerGpu a owl:Class ;
    rdfs:subClassOf :SpecProbeServer ;
    skos:prefLabel "探针GPU服务器"@zh .

:specProbeGpuServer a :SpecProbeServer, :SpecProbeServerGpu ;
    arch:inModel <{M}> ;
    skos:prefLabel "出图探针训练机"@zh .

:SpecProbeLongHost a owl:Class ;
    rdfs:subClassOf am4:Device ;
    skos:prefLabel "超长特化名称的探针服务器类"@zh .

:specProbeLongHost a :SpecProbeLongHost ;
    arch:inModel <{M}> ;
    skos:prefLabel "出图探针长类名机"@zh .

:SpecProbeBilingualHost a owl:Class ;
    rdfs:subClassOf am4:Device ;
    skos:prefLabel "探针双标签服务器甲"@zh, "{BILING_LABEL}"@zh-Hans .

:specProbeBilingualHost a :SpecProbeBilingualHost ;
    arch:inModel <{M}> ;
    skos:prefLabel "出图探针双标签机"@zh .

:SpecProbeHost a owl:Class ;
    rdfs:subClassOf am4:Device ;
    rdfs:label "Probe server without a Chinese label"@en .

:specProbeHost a :SpecProbeHost ;
    arch:inModel <{M}> ;
    skos:prefLabel "出图探针无中文类名机"@zh .

<{VIEW}> a arch:Diagram ;
    arch:inModel <{M}> ;
    skos:prefLabel "特化出图探针视图"@zh ;
    arch:viewConformsToViewpoint <{VP}MotivationViewpoint> .
"""


def run(*args):
    p = subprocess.run([sys.executable, AISEP, *args], cwd=ROOT, capture_output=True, text=True, timeout=600)
    return p.returncode, p.stdout + p.stderr


def claim(text, ok, evidence):
    results.append(bool(ok))
    print(f"[{'CONFIRMED' if ok else 'REFUTED'}] {text}\n      evidence: {evidence}")


@functools.cache
def language_namespaces():
    """The namespaces of the language modules (aisep:moduleKind aisep:Language in their manifests, read by
    aisep.core.discover, not by aisep/diagram.py): am4 and the other notations, whose classes are aligned to am4
    (bpmn:Process ⊑ am4:Process) but are not ArchiMate."""
    sys.path.insert(0, ROOT)
    from aisep.core import discover
    return sorted(ns for m in discover() if m.kind == "Language" for ns in m.owns)


def specialization(v):
    """SPARQL condition: the class ?v is an ArchiMate specialization: outside every language module's namespace, with
    an am4 superclass and no superclass of another language module (a model's subclass of bpmn:Process is BPMN)."""
    langs, n = language_namespaces(), v.lstrip("?")
    return (" && ".join(f'!STRSTARTS(STR({v}), "{ns}")' for ns in langs)
            + f' && EXISTS {{ {v} rdfs:subClassOf+ ?{n}_am FILTER(STRSTARTS(STR(?{n}_am), "{AM4}")) }}'
            + f' && NOT EXISTS {{ {v} rdfs:subClassOf+ ?{n}_ot FILTER('
            + " || ".join(f'STRSTARTS(STR(?{n}_ot), "{ns}")' for ns in langs if ns != AM4) + ") }")


def archimate(v):
    """SPARQL condition: the class ?v is drawn with ArchiMate notation (an am4 class or a specialization)."""
    return f'(STRSTARTS(STR({v}), "{AM4}") || ({specialization(v)}))'


def unspecialized(x):
    """SPARQL graph pattern: ?x is asserted no specialization class (it was drawn the same before specializations)."""
    return f"FILTER NOT EXISTS {{ {x} a ?{x.lstrip('?')}_sc FILTER({specialization('?' + x.lstrip('?') + '_sc')}) }}"


def rows(q, fs):
    rc, out = run("query", q, *fs)
    assert rc == 0, out
    return [tuple(l.split("\t")) for l in out.splitlines()[1:] if l and not l.startswith("--")]


def diagram(out, *args):
    """(svg text, log, {data-iri: element}) of one CLI run; the SVG must be well-formed XML."""
    rc, log = run("diagram", *args, "-o", out)
    assert rc == 0, log
    with open(out, encoding="utf-8") as fh:
        svg = fh.read()
    root = ElementTree.fromstring(svg)
    return svg, log, {e.get("data-iri"): e for e in root.iter() if e.get("data-kind")}, root


def texts(g):
    return [t.text for t in g.iter(SVG + "text")]


def shape_sig(g):
    """The drawn shape of an element group: tag, class and attributes other than position, plus its icon paths."""
    kids = [k for k in g if k.tag != SVG + "title" and k.tag != SVG + "text"]
    first = kids[0]
    return (first.tag, first.get("class"), first.get("rx"), tuple(k.get("d") for k in kids[1:]))


def box(e):
    return tuple(float(v) for v in e.get("data-box").split())


def inside(x, y, b):
    return b[0] <= x <= b[0] + b[2] and b[1] <= y <= b[1] + b[3]


def poly_dist(bb, pts):
    """Distance from text box bb (x0, y0, x1, y1) to the orthogonal polyline pts (0 when they touch or cross)."""
    return min((max(bb[0] - max(a[0], b[0]), min(a[0], b[0]) - bb[2], 0) ** 2
                + max(bb[1] - max(a[1], b[1]), min(a[1], b[1]) - bb[3], 0) ** 2) ** 0.5
               for a, b in (list(zip(pts, pts[1:])) or [(pts[0], pts[0])]))


def path_pts(p):
    return [tuple(float(v) for v in xy.split(",")) for xy in p.get("d").lstrip("M").split(" L")]


def canvas(root):
    """(x0, y0, x1, y1) where a line label can be seen without covering other text: the SVG's viewBox, below the
    subtitle (baseline + descent 3) and above the legend heading (baseline - ascent 11)."""
    W, H = (float(v) for v in root.get("viewBox").split()[2:])
    sub = next(t for t in root if t.tag == SVG + "text" and t.get("class") == "sub")
    lg = [float(t.get("y")) - 11 for t in root if t.get("class") == "lg-h"]
    return 0, float(sub.get("y")) + 3, W, min(lg + [H])


def text_lines(t):
    """The drawn lines of a line label <text> t: [(line text, its text box)], one line when t has no <tspan>, else one
    per <tspan> (its own x, baseline y moved down by its dy from the line before, starting at t's y; a <tspan>
    without x continues where the line before ends, one without dy stays on its baseline). Each box is estimated from
    the line's text width (aisep.diagram.tw) at the .sub font size (11px): baseline y, ascent 11, descent 3; t's
    text-anchor middle / start / end positions it on x."""
    sys.path.insert(0, ROOT)
    from aisep.diagram import tw
    x, y, out = float(t.get("x")), float(t.get("y")), []
    for s, sx, dy in ([(sp.text, sp.get("x"), float(sp.get("dy", 0))) for sp in t] or [(t.text, t.get("x"), 0.0)]):
        y += dy
        if sx is None:
            x0 = out[-1][1][2] if out else x
        else:
            x0 = {"middle": float(sx) - tw(s, 11) / 2, "end": float(sx) - tw(s, 11)}.get(t.get("text-anchor"), float(sx))
        out.append((s, (x0, y - 11, x0 + tw(s, 11), y + 3)))
    return out


def line_labels(root, items):
    """For each specialized relationship path, the «label» text right after it: (iri, text (its lines joined), text
    bbox, distance from the bbox to the polyline, element boxes it or its 1.5px halo overlaps (any element, ends
    included), whether the bbox lies inside canvas(root)). The bbox is the smallest box around the boxes of its lines
    (text_lines)."""
    kids, out, cv = list(root), [], canvas(root)
    boxes = {i: box(e) for i, e in items.items() if e.get("data-kind") == "element"}
    for i, p in enumerate(kids):
        if p.get("data-kind") != "relationship" or not p.get("data-specialization"):
            continue
        t, ls = kids[i + 1], text_lines(kids[i + 1])
        bb = tuple(f(b[k] for _, b in ls) for k, f in enumerate((min, min, max, max)))
        hits = sorted(e for e, b in boxes.items()  # the text's halo (stroke 3px) counts: 1.5px around the box
                      if bb[0] - 1.5 < b[0] + b[2] and b[0] < bb[2] + 1.5 and bb[1] - 1.5 < b[1] + b[3]
                      and b[1] < bb[3] + 1.5)
        ins = cv[0] <= bb[0] and bb[2] <= cv[2] and cv[1] <= bb[1] and bb[3] <= cv[3]
        out.append((p.get("data-iri"), "".join(s for s, _ in ls), bb, poly_dist(bb, path_pts(p)), hits, ins))
    return out


def wrap_label(svg):
    """(root, the label <text> of ELAB, text_lines of it, ELAB's polyline, the label area: x 0 to the SVG's width,
    y from MARGIN + 36 (the subtitle's baseline + 4) to the legend's top (its heading's baseline - ascent 11)) of a
    drawing of the declared view."""
    root = ElementTree.fromstring(svg)
    kids = list(root)
    p = next(k for k in kids if k.get("data-iri") == ELAB)
    t = kids[kids.index(p) + 1]
    W, H = (float(v) for v in root.get("viewBox").split()[2:])
    sub = next(k for k in kids if k.tag == SVG + "text" and k.get("class") == "sub")
    lg = [float(k.get("y")) - 11 for k in kids if k.get("class") == "lg-h"]
    return root, t, text_lines(t), path_pts(p), (0, float(sub.get("y")) + 4, W, min(lg + [H]))


def wrap_problems(root, ls, pts, area):
    """What is wrong with label lines ls (text_lines) of a drawing: lines whose box leaves area (top, bottom, left,
    right), overlaps an element box with its 1.5px halo, or is within OFF of the polyline pts."""
    boxes = {local_name(e.get("data-iri")): box(e) for e in root.iter() if e.get("data-kind") == "element"}
    bad = []
    for s, bb in ls:
        for side, out in (("top", not area[1] <= bb[1]), ("bottom", not bb[3] <= area[3]),
                          ("left", not area[0] <= bb[0]), ("right", not bb[2] <= area[2])):
            if out:
                bad.append((s[:6], side, tuple(round(v, 1) for v in bb)))
        bad += [(s[:6], "box", n) for n, b in boxes.items() if bb[0] - 1.5 < b[0] + b[2] and b[0] < bb[2] + 1.5
                and bb[1] - 1.5 < b[1] + b[3] and b[1] < bb[3] + 1.5]
        if not OFF < poly_dist(bb, pts):
            bad.append((s[:6], "line", round(poly_dist(bb, pts), 1)))
    return bad


def nearest_clear(pts, w, boxes, area):
    """Brute force, independent of aisep/diagram.py: the smallest distance to polyline pts of a w x 14 text box at any
    whole-pixel position within 120 px of the polyline's bounding box, inside area, overlapping no box and not
    touching the line."""
    best = None
    for x0 in range(int(min(p[0] for p in pts) - 120 - w), int(max(p[0] for p in pts) + 121)):
        for y0 in range(int(min(p[1] for p in pts) - 134), int(max(p[1] for p in pts) + 121)):
            bb = (x0, y0, x0 + w, y0 + 14)
            if not (area[0] <= bb[0] and bb[2] <= area[2] and area[1] <= bb[1] and bb[3] <= area[3]) or any(
                    bb[0] < b[0] + b[2] and b[0] < bb[2] and bb[1] < b[1] + b[3] and b[1] < bb[3] for b in boxes):
                continue
            d = poly_dist(bb, pts)
            if d > 0 and (best is None or d < best):
                best = d
    return best


def spec_rels(model, fs, drawn=None):
    """SPARQL, independent of aisep/diagram.py: {relationship IRI: {«label» of each specialization class asserted}}
    for the relationships of model with both ends in drawn (element IRIs; any when None) that are asserted a class outside am4 and
    the other notations with an am4 superclass (specialization()); a class's label is its smallest Chinese skos:prefLabel (zh, zh-*), its
    local name without one."""
    got = rows(f"""SELECT DISTINCT (CONCAT("<", STR(?r), ">") AS ?ri) (CONCAT("<", STR(?s), ">") AS ?si)
                   (CONCAT("<", STR(?o), ">") AS ?oi) (CONCAT("<", STR(?c), ">") AS ?ci) WHERE {{
                   ?r arch:inModel <{model}> ; arch:source ?s ; arch:target ?o ; a ?c .
                   FILTER({specialization("?c")}) }}""", fs)
    zh = {}
    for c, l, g in rows(f"""SELECT DISTINCT (CONCAT("<", STR(?c), ">") AS ?ci) ?l (LANG(?l) AS ?g) WHERE {{
                            ?r arch:inModel <{model}> ; arch:source ?s ; a ?c . ?c skos:prefLabel ?l }}""", fs):
        if g.lower().startswith("zh"):
            zh.setdefault(c[1:-1], []).append(l)
    out = {}
    for r, a, b, c in got:
        if drawn is None or a[1:-1] in drawn and b[1:-1] in drawn and a != b:
            out.setdefault(r[1:-1], set()).add(f"«{min(zh[c[1:-1]]) if c[1:-1] in zh else local_name(c[1:-1])}»")
    return out


def check_line_labels(what, root, items, want, near=True):
    """The «label» of each specialized relationship: exactly the relationships of want ({IRI: its possible label
    texts}) carry one, its text one of those; its estimated text box overlaps no element box and lies inside the
    canvas, and it is off its line (the text box more than OFF from the polyline: its 2px halo, less 0.1 for
    coordinates printed with one decimal); with near (a controlled construction), also beside it (at most 5px). A real
    model may leave no room near a line, and the label may then go to a far ring of the fallback."""
    ls = line_labels(root, items)
    claim(f"{what}: each specialized relationship ({len(want)}) has its «label», whose text box overlaps no element box "
          f"and lies inside the canvas",
          sorted(i for i, *_ in ls) == sorted(want) and all(t in want[i] and not hits and ins
                                                            for i, t, _, _, hits, ins in ls),
          [(local_name(i), t, tuple(round(v) for v in bb), hits, ins) for i, t, bb, _, hits, ins in ls]
          + [f"want={sorted((local_name(i), sorted(t)) for i, t in want.items())}"])
    claim(f"{what}: each specialized relationship's «label» is off its line"
          + (" and beside it (text box 2 to 5px from the polyline)" if near else " (text box over 2px from the polyline)"),
          len(ls) == len(want) and all(OFF < d and (d <= 5 or not near) for _, _, _, d, _, _ in ls),
          [round(d, 1) for _, _, _, d, _, _ in ls])


def direct(model, vp, fs):
    """Members of model whose asserted type itself is in the viewpoint's arch:includesConcept (the rule before
    specializations were drawn) and asserted no specialization class: the elements a viewpoint drew before, which
    must stay and stay unspecialized (one also asserted a specialization, aisep:Specification and am4:Requirement,
    is drawn as the specialization)."""
    return {x for (x,) in rows(f"""SELECT DISTINCT ?x WHERE {{ ?x arch:inModel <{model}> ; a ?t .
                <{vp}> arch:includesConcept ?t FILTER NOT EXISTS {{ ?x arch:source ?s0 }} {unspecialized("?x")} }}""",
                               fs)}


def notation_of(model, fs):
    """SPARQL, independent of aisep/diagram.py: {member (prefixed): {("am4:<local name>", specialization class IRI)}}
    for each asserted specialization class with no other asserted one below it, paired with each of its am4
    superclasses with no other am4 superclass of it below that one."""
    got = {}
    for x, c, a in rows(f"""SELECT DISTINCT ?x (CONCAT("<", STR(?c), ">") AS ?ci) ?a WHERE {{
                            ?x arch:inModel <{model}> ; a ?c . FILTER({specialization("?c")})
                            FILTER NOT EXISTS {{ ?x a ?c2 . ?c2 rdfs:subClassOf+ ?c FILTER(?c2 != ?c
                                                 && {specialization("?c2")}) }}
                            ?c rdfs:subClassOf+ ?a FILTER(STRSTARTS(STR(?a), "{AM4}"))
                            FILTER NOT EXISTS {{ ?c rdfs:subClassOf+ ?b . ?b rdfs:subClassOf+ ?a
                                                 FILTER(?b != ?a && STRSTARTS(STR(?b), "{AM4}")) }} }}""", fs):
        got.setdefault(x, set()).add((a, c[1:-1]))
    return got


def prefixed(model, iri):
    return f"{model.rstrip('/').rsplit('/', 1)[1]}:{iri[len(model):]}"


def existing_case(slug, tmp):
    """Every am4 viewpoint of an unmodified model: the elements whose asserted type is in the viewpoint (asserted no
    specialization class) and the relationships among them not asserted a specialization (spec_rels) are drawn as before, without data-specialization
    or a «» line; every other drawn element is a specialization (a superclass of an asserted type is in the viewpoint)
    and every other drawn relationship is a specialization or has an end among those."""
    model = f"https://aisep.example/model/{slug}/"
    fs = sorted(glob.glob(os.path.join(ROOT, "models", slug, "**", "*.ttl"), recursive=True))
    direct_, every = {}, {}
    for vp, x in rows(f"""SELECT DISTINCT ?vp ?x WHERE {{ ?x arch:inModel <{model}> ; a ?t . ?vp arch:includesConcept ?t
                          FILTER NOT EXISTS {{ ?x arch:source ?s0 }} {unspecialized("?x")} }}""", fs):
        direct_.setdefault(vp, set()).add(x)
    for vp, x in rows(f"""SELECT DISTINCT ?vp ?x WHERE {{ ?x arch:inModel <{model}> ; a ?u . ?u rdfs:subClassOf* ?t .
                          ?vp arch:includesConcept ?t FILTER({archimate("?u")})
                          FILTER NOT EXISTS {{ ?x arch:source ?s0 }} }}""", fs):
        every.setdefault(vp, set()).add(x)
    ends = rows(f"""SELECT DISTINCT ?r ?s ?o WHERE {{ ?r arch:inModel <{model}> ; arch:source ?s ; arch:target ?o
                    FILTER(?s != ?o) }}""", fs)
    full = lambda i: model + i.split(":", 1)[1]
    specialized = set(spec_rels(model, fs))
    bad, changed, vps = [], [], sorted(v for v in every if v.startswith("am4vp:"))
    n = len(vps)
    for vp in vps:
        name = vp.split(":", 1)[1]
        old = {full(x) for x in direct_.get(vp, set())}
        want = {full(x) for x in every[vp]}
        both_old = {full(r) for r, a, b in ends if full(a) in old and full(b) in old}
        old_r = both_old - specialized
        _, _, items, _ = diagram(os.path.join(tmp, f"{slug}-{name}.svg"), "--viewpoint", name, "--model", slug, *fs)
        els = {i: e for i, e in items.items() if e.get("data-kind") == "element"}
        rels = {i: e for i, e in items.items() if e.get("data-kind") == "relationship"}
        plain = {i for i, e in els.items() if not e.get("data-specialization") and not texts(e)[0].startswith("«")}
        spec = {i for i, e in els.items() if e.get("data-specialization")}
        plain_r = {i for i in rels if rels[i].get("data-source") in old and rels[i].get("data-target") in old
                   and not rels[i].get("data-specialization")}
        ok = (plain == old and spec == want - old and set(els) == want and plain_r == old_r
              and old_r <= set(rels) and not any(rels[i].get("data-specialization") for i in old_r))
        if not ok:
            bad.append(f"{name}: plain={len(plain)} old={len(old)} spec={len(spec)} want={len(want)} "
                       f"rels_old={len(plain_r)}/{len(old_r)}")
        if want != old:
            classes = sorted({local_name(els[i].get("data-specialization")) for i in spec})
            changed.append(f"{name} {len(old)}->{len(want)} (+{','.join(classes)})")
    claim(f"existing model {slug}: in every am4 viewpoint the elements drawn before and the relationships among them "
          f"stay, unspecialized; the only additions are specializations",
          not bad and n > 0, f"viewpoints={n} changed={changed} bad={bad[:3]}")


def scan_case(slug, tmp):
    """Full scan: in a copy of the model, every relationship asserted an am4 type also gets a specialization of that
    type («全量扫描特化»); every am4 viewpoint is drawn. (viewpoints drawn, relationships drawn, of them specialized,
    labels, labels overlapping an element box with evidence, labels on their line (text box within 2px of it), labels
    outside the canvas). How far off the line is not bounded: a dense model may leave room only in a far ring."""
    sys.path.insert(0, ROOT)
    from aisep import diagram as dg
    from aisep.core import Ctx, discover
    model, d = f"https://aisep.example/model/{slug}/", os.path.join(tmp, "scan-" + slug)
    shutil.copytree(os.path.join(ROOT, "models", slug), d)
    fs = sorted(glob.glob(os.path.join(d, "**", "*.ttl"), recursive=True))
    rels = Ctx(discover(), fs).rows(f"""SELECT DISTINCT ?r ?t WHERE {{ ?r arch:inModel <{model}> ; arch:source ?s ; a ?t
                                        FILTER(STRSTARTS(STR(?t), "{dg.AM4}")) }}""")
    ttl = ["@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .", "@prefix owl: <http://www.w3.org/2002/07/owl#> .",
           "@prefix skos: <http://www.w3.org/2004/02/skos/core#> ."]
    for t in sorted({t for _, t in rels}):
        ttl.append(f'<{model}ScanSpec{local_name(t)}> a owl:Class ; rdfs:subClassOf <{t}> ; '
                   f'skos:prefLabel "全量扫描特化"@zh .')
    ttl += [f"<{r}> a <{model}ScanSpec{local_name(t)}> ." for r, t in sorted(rels)]
    with open(os.path.join(d, "scan-specializations.ttl"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(ttl) + "\n")
    fs = sorted(glob.glob(os.path.join(d, "**", "*.ttl"), recursive=True))
    ctx = Ctx(discover(), fs)
    vps = sorted({v for (v,) in ctx.rows(f"""SELECT DISTINCT ?v WHERE {{ ?v arch:includesConcept ?c
                                            FILTER(STRSTARTS(STR(?v), "{dg.AM4VP}")) }}""")})
    n_rel = n_spec = n_lab = 0
    bad, on, oob = [], [], []
    for vp in vps:
        title, sub, els, rs, _ = dg.select(ctx, model, viewpoint=local_name(vp))
        root = ElementTree.fromstring(dg.render(title, sub, els, rs))
        items = {e.get("data-iri"): e for e in root.iter() if e.get("data-kind")}
        drawn = [e for e in items.values() if e.get("data-kind") == "relationship"]
        n_rel += len(drawn)
        n_spec += sum(1 for e in drawn if e.get("data-specialization"))
        for iri, text, bb, dist, hits, ins in line_labels(root, items):
            n_lab += 1
            if hits:
                bad.append((local_name(vp), local_name(iri), tuple(round(v) for v in bb), [local_name(h) for h in hits]))
            if not OFF < dist:
                on.append((local_name(vp), local_name(iri), round(dist, 1)))
            if not ins:
                oob.append((local_name(vp), local_name(iri), tuple(round(v) for v in bb), canvas(root)))
    return len(vps), n_rel, n_spec, n_lab, bad, on, oob


def beside_mid(pts, w):
    """The text box of a label of width w beside the middle (half the length) of polyline pts, above a horizontal
    stretch or a single point, right of a vertical one: where a label goes when it does not avoid boxes."""
    segs = [(a, b, abs(b[0] - a[0]) + abs(b[1] - a[1])) for a, b in zip(pts, pts[1:])] or [(pts[0], pts[0], 0)]
    rest = sum(n for _, _, n in segs) / 2
    for a, b, n in segs:
        if rest <= n:
            break
        rest -= n
    k = rest / n if n else 0
    x, y = a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k
    return (x - w / 2, y - 16, x + w / 2, y - 2) if abs(b[0] - a[0]) >= abs(b[1] - a[1]) else (x + 5, y - 7, x + 5 + w, y + 7)


def local_name(iri):
    return iri.rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def long_rels(rels_, label=LONG_LABEL):
    return [dict(r, specLabel=label) if r.get("specLabel") else r for r in rels_]


def layout_svgs(fs):
    """SVG text of the declared view drawn with each stored layout (GROW, PAIRS, BLOCKED, LONG with LONG_LABEL, GRID),
    from a fresh model load of fs."""
    sys.path.insert(0, ROOT)
    from aisep import diagram as dg
    from aisep.core import Ctx, discover
    title, sub, elements, rels_, _ = dg.select(Ctx(discover(), fs), M, view=VIEW)
    return [dg.render(title, sub, elements, rels_, st, {}) for st in [GROW] + [st for _, st, _ in PAIRS] + [BLOCKED]] \
        + [dg.render(title, sub, elements, long_rels(rels_), LONG, {})] \
        + [dg.render(title, sub, elements, rels_, st, {}) for st in GRID]


def bilingual_label(fs):
    """The specLabel diagram.select gives the bilingual probe (BILING) in TechnologyViewpoint, from a fresh model
    load of fs."""
    sys.path.insert(0, ROOT)
    from aisep import diagram as dg
    from aisep.core import Ctx, discover
    return next(e.get("specLabel") for e in dg.select(Ctx(discover(), fs), M, viewpoint="TechnologyViewpoint")[2]
                if e["iri"] == BILING)


def legend_problems(root):
    """Legend items (after the 图例 heading, each its shape, icon and .lg-t text lines) whose text, as estimated (tw at
    11px: ascent 11, descent 3 around the baseline), leaves the SVG, reaches the next item of its row (the item whose
    first shape starts level with its own, nearest to its right) or overlaps another item's text."""
    sys.path.insert(0, ROOT)
    from aisep.diagram import tw
    kids = list(root)
    W, H = (float(v) for v in root.get("viewBox").split()[2:])
    items, after_text = [], True
    for k in kids[next(i for i, k in enumerate(kids) if k.get("class") == "lg-h") + 1:]:
        if k.tag == SVG + "text":
            x, y = float(k.get("x")), float(k.get("y"))
            items[-1][2].append((x, y - 11, x + tw(k.text, 11), y + 3))
            after_text = True
            continue
        if after_text:  # the item's shape: a rect, or a path starting at its top left (relationships: the line's start)
            at = ((float(k.get("x")), float(k.get("y"))) if k.tag == SVG + "rect" else
                  tuple(float(v) for v in re.match(r"M(-?[\d.]+),(-?[\d.]+)", k.get("d")).groups()))
            items.append((at[0], at[1], []))
        after_text = False
    bad = []
    for i, (x, y, tb) in enumerate(items):
        nxt = min((x2 for x2, y2, _ in items if y2 == y and x2 > x), default=None)
        for b in tb:
            if b[0] < 0 or b[2] > W or b[1] < 0 or b[3] > H:
                bad.append(("outside the SVG", tuple(round(v) for v in b), (W, H)))
            if nxt is not None and b[2] > nxt:
                bad.append(("reaches the next item", tuple(round(v) for v in b), nxt))
            if any(b[0] < c[2] and c[0] < b[2] and b[1] < c[3] and c[1] < b[3]
                   for j, (_, _, tc) in enumerate(items) if j != i for c in tc):
                bad.append(("overlaps another item's text", tuple(round(v) for v in b)))
    return len(items), bad


def start_processes(fs, tmp):
    """{seed: a separate python process with PYTHONHASHSEED=seed (str hashing, so set order, differs between them)
    printing layout_svgs(fs) and bilingual_label(fs)}, started side by side (and alongside the rest of the test); the child script is written
    to tmp."""
    script = os.path.join(tmp, "layout_child.py")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(CHILD)
    return {s: subprocess.Popen([sys.executable, script, ROOT, *fs], cwd=ROOT, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=dict(os.environ, PYTHONHASHSEED=s)) for s in SEEDS}


def across_processes(procs):
    """{seed: {"svgs": layout_svgs(fs), "bilingual": bilingual_label(fs)}} read from the processes of
    start_processes."""
    out = {}
    for s, p in procs.items():
        so, se = p.communicate(timeout=600)
        assert p.returncode == 0, se.decode()
        out[s] = json.loads(so)
    return out


def main():
    tmp = tempfile.mkdtemp(prefix="aisep-diagram-spec-")
    try:
        d = os.path.join(tmp, "wb")
        shutil.copytree(os.path.join(ROOT, "models", "workbench"), d)
        with open(os.path.join(d, "specialization-probe.ttl"), "w", encoding="utf-8") as fh:
            fh.write(FIXTURE)
        fs = sorted(glob.glob(os.path.join(d, "*.ttl")))
        procs = start_processes(fs, tmp)
        rc, log = run("gate", *fs)
        claim("specialization fixture passes gate", rc == 0, log.strip().splitlines()[-1])

        # ---- viewpoint projection: MotivationViewpoint includes am4:Requirement
        vp = VP + "MotivationViewpoint"
        n = rows(f"SELECT (COUNT(*) AS ?n) WHERE {{ <{vp}> arch:includesConcept am4:Requirement }}", fs)
        claim("MotivationViewpoint includes am4:Requirement (not aisep:Specification / AcceptanceCriterion)",
              n == [("1",)] and rows(f"SELECT (COUNT(*) AS ?n) WHERE {{ <{vp}> arch:includesConcept ?c "
                                     f'FILTER(STRSTARTS(STR(?c), "{AISEP_NS}")) }}', fs) == [("0",)], n)
        want = {x for (x,) in rows(f"""SELECT DISTINCT ?x WHERE {{ ?x arch:inModel <{M}> ; a ?t0 .
                    ?t0 rdfs:subClassOf* ?t . <{vp}> arch:includesConcept ?t FILTER({archimate("?t0")})
                    FILTER NOT EXISTS {{ ?x arch:source ?s0 }} }}""", fs)}
        out = os.path.join(tmp, "motivation.svg")
        svg, log, items, root = diagram(out, "--viewpoint", "MotivationViewpoint", "--model", "workbench", *fs)
        drawn = {i for i, e in items.items() if e.get("data-kind") == "element"}
        short = {"workbench:" + i[len(M):] for i in drawn}
        claim("viewpoint: drawn element set equals SPARQL (asserted type or a superclass in includesConcept, "
              "other notations excluded), specification and acceptance criterion included",
              short == want and {REQ, SPEC, AC} <= drawn,
              f"only_svg={sorted(short - want)[:3]} only_sparql={sorted(want - short)[:3]} n={len(drawn)}")
        plain = {"workbench:" + i[len(M):] for i in drawn if not items[i].get("data-specialization")}
        old = direct(M, vp, fs)
        added = {x for (x,) in rows(f"""SELECT DISTINCT ?x WHERE {{ ?x arch:inModel <{M}> ; a ?c .
                    ?c rdfs:subClassOf+ ?t . <{vp}> arch:includesConcept ?t FILTER({specialization("?c")})
                    FILTER NOT EXISTS {{ ?x arch:source ?s0 }} }}""", fs)}
        probes = {"workbench:" + i[len(M):] for i in (SPEC, AC, DUAL)}
        claim("viewpoint: the elements without data-specialization are exactly those whose asserted type is in the "
              "viewpoint and asserted no specialization (what was drawn before specializations); the others are "
              "exactly the members SPARQL finds asserted a specialization with an am4 superclass in the viewpoint "
              "(the probe's specification, criterion and dual-asserted member among them)",
              plain == old and short - plain == added and probes <= added,
              f"plain={len(plain)} old={len(old)} added={len(short - plain)} want_added={len(added)} "
              f"probes_missing={sorted(probes - added)}")
        claim("viewpoint: specialization and criterion have the requirement's data-type, plain requirement none",
              [items[x].get("data-type") for x in (REQ, SPEC, AC)] == ["am4:Requirement"] * 3,
              [items[x].get("data-type") for x in (REQ, SPEC, AC)])
        claim("viewpoint: data-specialization is the specialization class IRI, absent on the plain requirement",
              (items[REQ].get("data-specialization"), items[SPEC].get("data-specialization"),
               items[AC].get("data-specialization")) == (None, AISEP_NS + "Specification", AISEP_NS + "AcceptanceCriterion"),
              [items[x].get("data-specialization") for x in (REQ, SPEC, AC)])
        claim("viewpoint: specification and criterion are drawn with the requirement's shape and icon",
              shape_sig(items[SPEC]) == shape_sig(items[REQ]) == shape_sig(items[AC]),
              f"req={shape_sig(items[REQ])[:3]} spec={shape_sig(items[SPEC])[:3]}")
        ts, ta = texts(items[SPEC]), texts(items[AC])
        claim("viewpoint: «规格» / «验收标准» is the first line of the box, the name follows",
              ts[0] == "«规格»" and "".join(ts[1:]) == "出图探针分级规则超十万元走二级"
              and ta == ["«验收标准»", "出图探针十万元一级"] and texts(items[REQ]) == ["出图探针组织需求"], f"{ts} {ta}")
        ys = [float(t.get("y")) for t in items[SPEC].iter(SVG + "text")]
        claim("viewpoint: the «规格» line is above the name lines", ys == sorted(ys) and len(ys) == 3, ys)
        claim("viewpoint: the «规格» line counts in the box height (3 lines: 22 + 16 * 3 = 70; a 1-line box is 54)",
              box(items[SPEC])[3] == 70 and box(items[REQ])[3] == 54, f"spec={box(items[SPEC])} req={box(items[REQ])}")
        claim("viewpoint: a member asserted aisep:Specification and am4:Requirement is a specialization «规格»",
              items[DUAL].get("data-type") == "am4:Requirement"
              and items[DUAL].get("data-specialization") == AISEP_NS + "Specification" and texts(items[DUAL])[0] == "«规格»",
              (items[DUAL].get("data-type"), items[DUAL].get("data-specialization"), texts(items[DUAL])))
        tip = items[SPEC].find(SVG + "title").text
        claim("viewpoint: element tooltip reads 「规格：名字」", tip.startswith("规格：出图探针分级规则"), tip[:30])
        el, ag = items[ELAB], items[AGG]
        claim("viewpoint: elaboration has data-type am4:Aggregation and data-specialization aisep:Elaboration",
              (el.get("data-type"), el.get("data-specialization")) == ("am4:Aggregation", AISEP_NS + "Elaboration")
              and (ag.get("data-type"), ag.get("data-specialization")) == ("am4:Aggregation", None),
              f"{el.get('data-type')} {el.get('data-specialization')} / {ag.get('data-type')} {ag.get('data-specialization')}")
        claim("viewpoint: elaboration is drawn as an aggregation (hollow diamond at the source, same class)",
              el.get("marker-start") == ag.get("marker-start") == "url(#m-dia-h)" and el.get("class") == ag.get("class")
              and el.get("marker-end") is None, f"{el.get('marker-start')} {el.get('class')} / {ag.get('marker-start')}")
        claim("viewpoint: relationship tooltip reads 「具体化：源 → 目标」",
              el.find(SVG + "title").text.startswith("具体化：出图探针组织需求 → "), el.find(SVG + "title").text[:20])
        labels = [t for t in root.iter(SVG + "text") if t.text == "«具体化»" and t.get("class") != "lg-t"]
        lx, ly = (float(labels[0].get("x")), float(labels[0].get("y"))) if labels else (None, None)
        out_ = [not any(inside(float(t.get("x")), float(t.get("y")), box(items[e])) for e in (REQ, SPEC, DUAL))
                for t in labels]
        # an elaboration also asserted a subclass of aisep:Elaboration is drawn as that one (the most specific)
        n_elab = sum(1 for _, a, b in rows(f"""SELECT DISTINCT ?r ?s ?o WHERE {{ ?r arch:inModel <{M}> ;
                         a aisep:Elaboration ; arch:source ?s ; arch:target ?o FILTER(?s != ?o)
                         FILTER NOT EXISTS {{ ?r a ?sub . ?sub rdfs:subClassOf+ aisep:Elaboration
                                              FILTER(?sub != aisep:Elaboration) }} }}""", fs)
                     if a in want and b in want)
        claim(f"viewpoint: one «具体化» label per elaboration with both ends drawn and no subclass of aisep:Elaboration "
              f"asserted (SPARQL: {n_elab}, the probe's 2 among them), each outside the probe's end boxes",
              len(labels) == n_elab >= 2 and all(out_), f"labels={len(labels)} at=({lx}, {ly}) outside={out_}")
        check_line_labels("viewpoint", root, items, spec_rels(M, fs, {M + x.split(":", 1)[1] for x in want}), near=False)
        legend = [t.text for t in root.iter(SVG + "text") if t.get("class") == "lg-t"]
        claim("viewpoint: legend has «规格», «验收标准», «具体化» besides 需求 and 聚合",
              {"«规格»", "«验收标准»", "«具体化»", "需求", "聚合"} <= set(legend), legend)
        svg2, _, _, _ = diagram(out + ".2.svg", "--viewpoint", "MotivationViewpoint", "--model", "workbench", *fs)
        claim("viewpoint: generating twice gives identical bytes", svg == svg2, f"len={len(svg)}")

        # ---- a model's own specialization of am4:Device (TechnologyViewpoint includes am4:Device)
        svg, _, items, root = diagram(os.path.join(tmp, "tech.svg"), "--viewpoint", "TechnologyViewpoint",
                                      "--model", "workbench", *fs)
        s = items.get(SRV)
        claim("model specialization: drawn in TechnologyViewpoint as am4:Device with «探针服务器» and its class IRI",
              s is not None and s.get("data-type") == "am4:Device" and s.get("data-specialization") == SRV_CLASS
              and texts(s)[0] == "«探针服务器»",
              None if s is None else (s.get("data-type"), s.get("data-specialization"), texts(s)))
        g = items.get(GPU)
        claim("model specialization: a member asserted a class and its subclass (parent IRI sorts first) is drawn "
              "as the most specific one, «探针GPU服务器»",
              g is not None and g.get("data-type") == "am4:Device" and g.get("data-specialization") == GPU_CLASS
              and texts(g)[0] == "«探针GPU服务器»" and g.find(SVG + "title").text.startswith("探针GPU服务器："),
              None if g is None else (g.get("data-specialization"), texts(g)))

        z = items.get(NOZH)
        claim("model specialization: a class without a Chinese skos:prefLabel shows its local name «SpecProbeHost»",
              z is not None and z.get("data-type") == "am4:Device" and z.get("data-specialization") == NOZH_CLASS
              and texts(z)[0] == "«SpecProbeHost»",
              None if z is None else (z.get("data-specialization"), texts(z)))

        lg = items.get(LONGSPEC)
        lt = [] if lg is None else texts(lg)
        claim("model specialization: a long «超长特化名称的探针服务器类» wraps like the name (beside the type icon) into 2 "
              "lines above the name; the box grows to 3 lines (22 + 16 * 3 = 70)",
              lg is not None and lg.get("data-specialization") == LONGSPEC_CLASS
              and lt == ["«超长特化名称的探针", "服务器类»", "出图探针长类名机"] and box(lg)[3] == 70,
              None if lg is None else (lt, box(lg)))
        bl = items.get(BILING)
        claim(f"model specialization: a class with a Chinese prefLabel in both zh and zh-Hans shows the smaller "
              f"string «{BILING_LABEL}» (the zh-Hans one here)",
              bl is not None and texts(bl)[0] == f"«{BILING_LABEL}»", None if bl is None else texts(bl))
        legend = [t.text for t in root.iter(SVG + "text") if t.get("class") == "lg-t"]
        n_leg, bad = legend_problems(root)
        claim("legend: a long «超长特化名称的探针服务器类» wraps to 2 lines in its column, the canvas grows to hold "
              "them; no legend text leaves the SVG, reaches the next item of its row or overlaps another item's text",
              any(legend[i:i + 2] == ["«超长特化名称的探针", "服务器类»"] for i in range(len(legend)))
              and n_leg > 1 and not bad, f"items={n_leg} problems={bad[:3]}")

        # ---- the unmodified models in every am4 viewpoint: only specializations are added
        for slug in ("procurement", "workbench"):
            existing_case(slug, tmp)

        # ---- full scan: every am4 relationship of both models specialized, every am4 viewpoint drawn (ELK layout)
        for slug in ("procurement", "workbench"):
            nv, nr, ns, nl, bad, on, oob = scan_case(slug, tmp)
            claim(f"full scan {slug}: with every am4 relationship specialized, every drawn relationship carries a "
                  f"«label»; no label's text box overlaps any element box, leaves the canvas, or lies on its line "
                  f"(within 2px of it)",
                  nr > 0 and ns == nr == nl and not bad and not on and not oob,
                  f"viewpoints={nv} relationships={nr} specialized={ns} labels={nl} overlapping={len(bad)} "
                  f"{bad[:4]} on_line={len(on)} {on[:3]} outside_canvas={len(oob)} {oob[:3]}")

        # ---- the unmodified procurement model: its specializations (today an aisep:Deployable of ext-code, ⊑
        #      am4:Artifact) are now drawn in their am4 notation; every element drawn before is still drawn, unspecialized
        pfs = sorted(glob.glob(os.path.join(ROOT, "models", "procurement", "**", "*.ttl"), recursive=True))
        vp = VP + "TechnologyViewpoint"
        _, _, items, _ = diagram(os.path.join(tmp, "proc-tech.svg"), "--viewpoint", "TechnologyViewpoint",
                                 "--model", "procurement", *pfs)
        els = {i: e for i, e in items.items() if e.get("data-kind") == "element"}
        plain = {prefixed(PROC, i) for i, e in els.items() if not e.get("data-specialization")}
        spec = {i: (e.get("data-type"), e.get("data-specialization"), texts(e)[0]) for i, e in els.items()
                if e.get("data-specialization")}
        pwant = {x for (x,) in rows(f"""SELECT DISTINCT ?x WHERE {{ ?x arch:inModel <{PROC}> ; a ?t0 .
                    ?t0 rdfs:subClassOf* ?t . <{vp}> arch:includesConcept ?t FILTER({archimate("?t0")})
                    FILTER NOT EXISTS {{ ?x arch:source ?s0 }} }}""", pfs)}
        before = direct(PROC, vp, pfs)
        notations = notation_of(PROC, pfs)
        wrong = {prefixed(PROC, i): v for i, v in spec.items()
                 if (v[0], v[1]) not in notations.get(prefixed(PROC, i), set()) or not v[2].startswith("«")}
        claim("existing model: procurement TechnologyViewpoint draws what it drew before, unspecialized, plus exactly "
              "the specializations SPARQL finds (a superclass of an asserted type in the viewpoint), each with the "
              "most specific asserted specialization class as data-specialization, its most specific am4 superclass "
              "as data-type and a «» line",
              plain == before and {prefixed(PROC, i) for i in spec} == pwant - before and not wrong,
              f"plain={sorted(plain)} before={sorted(before)} spec={spec} want_spec={sorted(pwant - before)} "
              f"wrong={wrong}")

        # ---- declared view (MotivationViewpoint): no false "type not in viewpoint" warning
        out = os.path.join(tmp, "view.svg")
        svg, log, items, root = diagram(out, "--view", VIEW, *fs)
        els = sorted(i for i, e in items.items() if e.get("data-kind") == "element")
        rels = sorted(i for i, e in items.items() if e.get("data-kind") == "relationship")
        claim("declared view: exactly its 3 elements and 2 relationships are drawn",
              els == sorted([REQ, SPEC, AC]) and rels == sorted([ELAB, AGG]), f"els={len(els)} rels={len(rels)}")
        claim("declared view: no 'type not in viewpoint' warning", "not in viewpoint" not in log,
              [l for l in log.splitlines() if "Warning" in l][:3])
        claim("declared view: «规格», «验收标准», «具体化» drawn, elaboration with the hollow diamond",
              all(t in svg for t in (">«规格»<", ">«验收标准»<", ">«具体化»<"))
              and items[ELAB].get("marker-start") == "url(#m-dia-h)", "texts and marker checked")
        check_line_labels("declared view", root, items, {ELAB: {"«具体化»"}})
        svg2, _, _, _ = diagram(out + ".2.svg", "--view", VIEW, *fs)
        claim("declared view: generating twice gives identical bytes", svg == svg2, f"len={len(svg)}")
        # mutation control: a member outside the viewpoint (the device) is still reported
        d2 = os.path.join(tmp, "wb2")
        shutil.copytree(d, d2)
        with open(os.path.join(d2, "specialization-probe.ttl"), "a", encoding="utf-8") as fh:
            fh.write(f"\n:specProbeServer arch:inView <{VIEW}> .\n")
        _, log2, _, _ = diagram(os.path.join(tmp, "view-mut.svg"), "--view", VIEW, *sorted(glob.glob(os.path.join(d2, "*.ttl"))))
        bad = [l for l in log2.splitlines() if "not in viewpoint" in l]
        claim("mutation control - a device member of the Motivation view is warned as not in the viewpoint (only it)",
              len(bad) == 1 and SRV in bad[0], bad)

        # ---- the layout-file path (aisep/layout.py compose): natural sizes include the «规格» line
        sys.path.insert(0, ROOT)
        from aisep import diagram as dg, layout
        from aisep.core import Ctx, discover
        ctx = Ctx(discover(), fs)
        nat = layout.scene(ctx, VIEW)["natural"]
        claim("layout: natural box of the specification counts the «规格» line (168 x 70)",
              nat[SPEC] == (168, 70) and nat[REQ] == (168, 54), f"spec={nat[SPEC]} req={nat[REQ]}")
        title, sub, elements, rels_, _ = dg.select(ctx, M, view=VIEW)
        meta = {}
        a = dg.render(title, sub, elements, rels_, GROW, meta)
        b = dg.render(title, sub, elements, rels_, GROW, {})
        root = ElementTree.fromstring(a)
        items = {e.get("data-iri"): e for e in root.iter() if e.get("data-kind")}
        ox, oy = meta["origin"]
        bx = box(items[SPEC])
        claim("layout: a stored box keeps x, y and grows to the natural size with the «规格» line; same bytes twice",
              (bx[0] - ox, bx[1] - oy, bx[2], bx[3]) == (400, 10, 168, 70) and texts(items[SPEC])[0] == "«规格»"
              and items[ELAB].get("data-specialization") == AISEP_NS + "Elaboration" and ">«具体化»<" in a and a == b,
              f"box={bx} origin={meta['origin']} same={a == b}")
        # stored layouts with no room beside the line's middle (PAIRS)
        w = dg.tw("«具体化»", 11)
        for what, st, why in PAIRS:
            a = dg.render(title, sub, elements, rels_, st, {})
            root = ElementTree.fromstring(a)
            items = {e.get("data-iri"): e for e in root.iter() if e.get("data-kind")}
            pts = path_pts(items[ELAB])
            mid = beside_mid(pts, w)
            ends = [box(items[REQ]), box(items[SPEC])]
            hit = [b for b in ends if mid[0] < b[0] + b[2] and b[0] < mid[2] and mid[1] < b[1] + b[3] and b[1] < mid[3]]
            on_line = poly_dist(mid, pts) == 0
            ls = line_labels(root, items)
            best = nearest_clear(pts, w, [box(e) for e in items.values() if e.get("data-kind") == "element"],
                                 canvas(root))
            claim(f"layout, {what}: a label beside the line's middle would "
                  + ("cross the line itself, not an end box" if why == "line" else "overlap an end box")
                  + (" (the route is one point)" if why == "point" else ""),
                  (not hit and on_line) if why == "line" else bool(hit) and (len(pts) == 1) == (why == "point"),
                  f"route={pts} beside_middle={tuple(round(v) for v in mid)} hits_end={bool(hit)} on_line={on_line}")
            claim(f"layout, {what}: the «具体化» label's text box overlaps no element box, lies inside the canvas, is "
                  f"2px off its line and within 6px (4px search step + 2px halo) of the nearest place off it (brute "
                  f"force); same bytes twice",
                  len(ls) == 1 and not ls[0][4] and ls[0][5] and best is not None and OFF < ls[0][3] <= best + 6
                  and a == dg.render(title, sub, elements, rels_, st, {}),
                  [(t, tuple(round(v) for v in bb), round(d, 1), [local_name(h) for h in hits], ins)
                   for _, t, bb, d, hits, ins in ls] + [f"nearest={best}"])
            if what in RING_AT:
                kids = list(root)
                t = kids[kids.index(items[ELAB]) + 1]
                got = (t.get("x"), t.get("y"), t.get("text-anchor"))
                claim(f"layout, {what}: the «具体化» label is at exactly (x, y, text-anchor) = {RING_AT[what]}",
                      got == RING_AT[what], f"route={pts} label={got}")
        # the middle blocked by a third box (the criterion) with room further along: REQ's right side to SPEC's left
        # side runs right 116, down 208, right 116; the criterion covers the down stretch around its middle. The
        # nearest free place along the line from the middle is the eighth 2/8 down that stretch (y + 52 from its top;
        # 6/8, as near, comes later), its right side: text starting 5px right of the line, baseline 4px below.
        a = dg.render(title, sub, elements, rels_, BLOCKED, {})
        root = ElementTree.fromstring(a)
        items = {e.get("data-iri"): e for e in root.iter() if e.get("data-kind")}
        pts = path_pts(items[ELAB])
        kids = list(root)
        t = kids[kids.index(items[ELAB]) + 1]
        got = (float(t.get("x")), float(t.get("y")), t.get("text-anchor"))
        ok_route = len(pts) == 4 and pts[1][0] == pts[2][0] and pts[2][1] - pts[1][1] == 208
        want = (pts[1][0] + 5, pts[1][1] + 52 + 4, "start") if ok_route else None
        ls = line_labels(root, items)
        claim("layout, middle blocked by a third box: the «具体化» label is right of the down stretch at its 2/8 point "
              "(the nearest free place along the line), overlapping no element box",
              ok_route and got == want and len(ls) == 1 and not ls[0][4] and ls[0][5],
              f"route={pts} label={got} want={want} hits={ls[0][4] if ls else None}")
        # one horizontal stretch with its middle clear: the label is above the middle (a horizontal stretch's first
        # candidate is above, then below), centred on it, baseline 5px above the line
        a = dg.render(title, sub, elements, rels_, HORIZ, {})
        root = ElementTree.fromstring(a)
        items = {e.get("data-iri"): e for e in root.iter() if e.get("data-kind")}
        pts = path_pts(items[ELAB])
        kids = list(root)
        t = kids[kids.index(items[ELAB]) + 1]
        got = (float(t.get("x")), float(t.get("y")), t.get("text-anchor"))
        horiz = len(pts) == 2 and pts[0][1] == pts[1][1]
        want = ((pts[0][0] + pts[1][0]) / 2, pts[0][1] - 5, "middle") if horiz else None
        claim("layout, one horizontal stretch: the «具体化» label is above its middle (above before below), centred",
              horiz and got == want, f"route={pts} label={got} want={want}")
        # a long label beside a vertical stretch at the canvas's right: the pair stacked at the right of the drawing,
        # the line down their middle 84px from their right side, 38px more to the SVG's edge; right of the line the
        # label (12 characters, over 130px) would leave the canvas, so it goes left of the line
        a = dg.render(title, sub, elements, long_rels(rels_), LONG, {})
        root = ElementTree.fromstring(a)
        items = {e.get("data-iri"): e for e in root.iter() if e.get("data-kind")}
        pts, ls, cv = path_pts(items[ELAB]), line_labels(root, items), canvas(root)
        right = pts[0][0] + 5 + dg.tw(f"«{LONG_LABEL}»", 11)
        claim("layout, long label at the canvas's right: right of the line it would leave the SVG; it is drawn inside "
              "the canvas, overlapping no element box, 2 to 5px from its line",
              len(pts) == 2 and pts[0][0] == pts[1][0] and right > cv[2] and len(ls) == 1 and ls[0][5]
              and not ls[0][4] and OFF < ls[0][3] <= 5,
              f"route={pts} right_of_line_ends={round(right, 1)} canvas={cv} "
              f"label={[(tuple(round(v) for v in bb), round(d, 1), hits, ins) for _, _, bb, d, hits, ins in ls]}")
        # the mirror at the canvas's left (LEFT): on one line, left of the down stretch the label would leave the SVG,
        # right of it it would cover the criterion, so it goes elsewhere (wrapped, left of the line), inside the canvas
        a = dg.render(title, sub, elements, long_rels(rels_, LEFT_LABEL), LEFT, {})
        root = ElementTree.fromstring(a)
        items = {e.get("data-iri"): e for e in root.iter() if e.get("data-kind")}
        pts, ls, cv = path_pts(items[ELAB]), line_labels(root, items), canvas(root)
        w = dg.tw(f"«{LEFT_LABEL}»", 11)
        left = pts[0][0] - 5 - w
        right = (pts[0][0] + 5, pts[0][1], pts[0][0] + 5 + w, pts[-1][1])
        ac = box(items[AC])
        covers = right[0] < ac[0] + ac[2] and ac[0] < right[2] and right[1] < ac[1] + ac[3] and ac[1] < right[3]
        claim("layout, long label at the canvas's left: on one line, left of the line it would leave the SVG, right of "
              "it cover the criterion; it is drawn inside the canvas, overlapping no element box, off its line",
              len(pts) == 2 and pts[0][0] == pts[1][0] and left < cv[0] and covers and len(ls) == 1 and ls[0][5]
              and not ls[0][4] and OFF < ls[0][3],
              f"route={pts} left_of_line_starts={round(left, 1)} right_covers_criterion={covers} canvas={cv} "
              f"label={[(tuple(round(v) for v in bb), round(d, 1), hits, ins) for _, _, bb, d, hits, ins in ls]}")
        # long line labels (WRAP_*). A narrow ELK drawing of the requirement and the specification alone, the
        # elaboration one vertical stretch between them: each name drawn in WRAP_LINES lines, inside the label area,
        # overlapping no element box, off its line and at most 5px from it
        two = [e for e in elements if e["iri"] in (REQ, SPEC)]
        drawn = {}
        for key in ("32", "48", "80", "en"):
            root, t, ls, pts, area = wrap_label(dg.render(title, sub, two, [r for r in long_rels(rels_, WRAP_NAMES[key])
                                                                            if r["iri"] == ELAB]))
            drawn[f"narrow {key}"] = ls
            bad = wrap_problems(root, ls, pts, area)
            near = min(poly_dist(bb, pts) for _, bb in ls)
            claim(f"long line label, narrow ELK drawing of two elements, {len(WRAP_NAMES[key])} characters "
                  f"({'English, no space' if key == 'en' else 'Chinese'}): {WRAP_LINES[f'narrow {key}']} lines, each "
                  f"inside the canvas below the title and above the legend, overlapping no element box, off its line and "
                  f"at most 5px from it",
                  len(ls) == WRAP_LINES[f"narrow {key}"] and not bad and near <= 5,
                  f"width={area[2]} area={area} route={pts} lines={[(s, tuple(round(v, 1) for v in bb)) for s, bb in ls]}"
                  f" problems={bad} nearest={round(near, 1)}")
        # above a horizontal stretch at the top of the drawing (HORIZ): 6 lines above it would reach the title, below
        # it the legend; with 80 characters and with 48 (4 lines, above the middle: the last baseline 5px above the
        # line, the lines 14px apart); left of the line near the SVG's left edge (LEFT_WRAP); near its right edge (LONG:
        # left of the down stretch's middle, ending 5px left of it, the lines centred on the middle)
        for what, st, key in (("above a horizontal stretch at the top", HORIZ, "80"),
                              ("above a horizontal stretch at the top", HORIZ, "48"),
                              ("beside a line near the left edge", LEFT_WRAP, "40"),
                              ("beside a line near the right edge", LONG, "40")):
            root, t, ls, pts, area = wrap_label(dg.render(title, sub, elements, long_rels(rels_, WRAP_NAMES[key]), st, {}))
            drawn[f"{what} {key}"] = ls
            bad = wrap_problems(root, ls, pts, area)
            claim(f"long line label {what}, {len(WRAP_NAMES[key])} characters: {len(ls)} lines, each inside the canvas "
                  f"(top at or below MARGIN + 36, bottom at or above the legend's top, within the SVG's width), "
                  f"overlapping no element box, off its line",
                  len(ls) > 1 and not bad,
                  f"area={area} route={pts} lines={[(s[:6], tuple(round(v, 1) for v in bb)) for s, bb in ls]} "
                  f"problems={bad}")
            got = (float(t.get("x")), float(t.get("y")), t.get("text-anchor"))
            gaps = [round(b[1] - a[1], 3) for (_, a), (_, b) in zip(ls, ls[1:])]
            if st is HORIZ and key == "48":
                want = ((pts[0][0] + pts[1][0]) / 2, pts[0][1] - 5 - 14 * (len(ls) - 1), "middle") \
                    if len(pts) == 2 and pts[0][1] == pts[1][1] else None
                claim("long line label above a horizontal stretch: centred above its middle, the last line's baseline 5px "
                      "above the line, each line 14px below the one before",
                      got == want and gaps == [14] * (len(ls) - 1), f"route={pts} label={got} want={want} gaps={gaps}")
            if st is LONG:
                want = (pts[0][0] - 5, (pts[0][1] + pts[1][1]) / 2 + 4 - 7 * (len(ls) - 1), "end") \
                    if len(pts) == 2 and pts[0][0] == pts[1][0] else None
                claim("long line label beside a line near the right edge: left of the down stretch's middle, ending 5px "
                      "left of it, its lines centred on the middle (the first baseline 7px higher per line beyond one)",
                      got == want and gaps == [14] * (len(ls) - 1), f"route={pts} label={got} want={want} gaps={gaps}")
        for key in ("16", "29", "29 space", "comma", "spaces"):
            root, t, ls, pts, area = wrap_label(dg.render(title, sub, elements, long_rels(rels_, WRAP_NAMES[key]), LONG, {}))
            drawn[f"right edge {key}"] = ls
        spaces = [s for s, _ in drawn["right edge spaces"]]
        claim("long line label with spaces: cut by width like a box's label, not at a space (lines as drawn when this "
              "test was written)",
              spaces == ["«Quotation Service Deploymen", "t Node Specialization Type N", "ame For Procurement»"], spaces)
        # WRAP_AT: the declared view's own ELK drawing (three elements) with 80 and 32 characters, WRAP_CORNER, WRAP_SAME
        for what, (st, key, want) in WRAP_AT.items():
            root, t, ls, pts, area = wrap_label(dg.render(title, sub, elements, long_rels(rels_, WRAP_NAMES[key]), st, {}))
            drawn[what] = ls
            bad = wrap_problems(root, ls, pts, area)
            got = (t.get("x"), t.get("y"), t.get("text-anchor"))
            agg = path_pts(next(p for p in root if p.get("data-iri") == AGG))
            across = min(poly_dist(bb, agg) for _, bb in ls) == 0
            claim(f"long line label, {what} characters: inside the canvas, overlapping no element box, off its line, at "
                  f"exactly (x, y, text-anchor) = {want}" + (", across the aggregation's line" if key == "32" else ""),
                  got == want and not bad and (across or key != "32"),
                  f"route={pts} label={got} lines={len(ls)} problems={bad} across_aggregation={across}")
        # the canvas's top and bottom edge to the pixel (EDGE_AT). 64 characters make 5 lines (168px each): above the
        # stretch (the last baseline 5px above it) their box would start 72px above it, at MARGIN + 35.5 with h 87 (so
        # they go below it) and at MARGIN + 36 with h 88 (so they stay above it, touching the edge). 80 characters make
        # 6 lines: below the stretch (the first baseline 16px below it) their box would end 89px below it, 0.5px lower
        # than the legend's heading baseline - 12 with h 93 (so they go elsewhere) and on it with h 94 (so they stay)
        edge = {}
        for h, key in ((87, "64"), (88, "64"), (93, "80"), (94, "80")):
            root, t, ls, pts, area = wrap_label(dg.render(
                title, sub, two, [r for r in long_rels(rels_, WRAP_NAMES[key]) if r["iri"] == ELAB], EDGE_AT(h), {}))
            drawn[f"edge {h} {key}"] = ls
            lg = next(float(k.get("y")) for k in root if k.get("class") == "lg-h")
            line = pts[0][1] if len(pts) == 2 and pts[0][1] == pts[1][1] else None
            edge[h] = (line, area, lg, [b for _, b in ls], wrap_problems(root, ls, pts, area))
        ev = {h: f"line_y={v[0]} area={v[1]} legend_heading={v[2]} lines={[tuple(b) for b in v[3]]} problems={v[4]}"
              for h, v in edge.items()}
        (y87, a87, _, b87, p87), (y88, a88, _, b88, p88) = edge[87], edge[88]
        claim("long line label at the canvas's top edge (5 lines above a horizontal stretch): with the box's top at "
              "MARGIN + 35.5 it goes below the stretch; at MARGIN + 36 it stays above it, its top exactly MARGIN + 36",
              None not in (y87, y88) and a87[1] == a88[1] == 56 and y87 - 5 - 14 * 4 - 11 == a87[1] - 0.5
              and len(b87) == 5 and b87[0][1] == y87 + 5 and not p87
              and len(b88) == 5 and b88[0][1] == a88[1] and b88[-1][3] == y88 - 2 and not p88,
              f"h87: {ev[87]}; h88: {ev[88]}")
        (y93, _, l93, b93, p93), (y94, _, l94, b94, p94) = edge[93], edge[94]
        claim("long line label at the canvas's bottom edge (6 lines below a horizontal stretch): with the box's bottom "
              "0.5px below the legend's heading baseline - 12 it goes elsewhere; on it, it stays below the stretch, its "
              "bottom exactly there",
              None not in (y93, y94) and y93 + 16 + 14 * 5 + 3 == l93 - 12 + 0.5 and len(b93) != 6 and not p93
              and len(b94) == 6 and b94[0][1] == y94 + 5 and b94[-1][3] == l94 - 12 and not p94,
              f"h93: {ev[93]}; h94: {ev[94]}")
        # WRAP_MIDDLE: no form has a place clear of every element box; the first pass that keeps clear of the two ends
        # only puts the 300-character name in several lines over the criterion (as drawn when this test was written)
        root, t, ls, pts, area = wrap_label(dg.render(title, sub, elements, long_rels(rels_, WRAP_NAMES["300"]),
                                                      WRAP_MIDDLE, {}))
        drawn["middle 300"] = ls
        bad = wrap_problems(root, ls, pts, area)
        got = (t.get("x"), t.get("y"), t.get("text-anchor"))
        claim("long line label with no form clear of every element box but one clear of the two ends (300 characters, "
              "WRAP_MIDDLE): drawn in 10 lines over the criterion only, inside the canvas, off its line, at exactly "
              "(x, y, text-anchor) = ('284', '92', 'middle')",
              len(ls) == 10 and got == ("284", "92", "middle") and bad
              and {(side, n) for _, side, n in bad} == {("box", local_name(AC))},
              f"route={pts} label={got} lines={len(ls)} problems={bad}")
        # names with XML's special characters on a line label, wrapped (each <tspan>) and on one line: the SVG parses
        # and the drawn text is the «name»
        esc = {}
        for key, nm in (("wrapped", "研发&测试<需求>" * 6), ("one line", "研发&测试<需求>")):
            try:
                root, t, ls, pts, area = wrap_label(dg.render(title, sub, elements, long_rels(rels_, nm), LONG, {}))
                esc[key] = (len(t), "".join(s for s, _ in ls) == f"«{nm}»", [s for s, _ in ls])
            except ElementTree.ParseError as e:
                esc[key] = (None, False, f"ParseError: {e}")
        claim("long line label with & and < in the name (beside a line near the right edge): the SVG parses; wrapped, "
              "its <tspan> lines join to the «name»; on one line, one <text> without <tspan> whose text is the «name»",
              (esc["wrapped"][0] or 0) > 1 and esc["wrapped"][1] and esc["one line"][0] == 0 and esc["one line"][1], esc)
        # every wrapped drawing: its lines are the «name» cut in order (only white space between them dropped), no line
        # is a closing » alone, none starts with a closing punctuation mark (wrap keeps those on the line before)
        cut = {}
        for what, ls in drawn.items():
            name = next(f"«{v}»" for k, v in WRAP_NAMES.items() if what.endswith(" " + k))
            lines = [s for s, _ in ls]
            cut[what] = (bool(re.fullmatch(r"\s*".join(map(re.escape, lines)), name)) and "»" not in lines
                         and not any(s[:1] in "，。、；：）」』！？,.;:)" for s in lines[1:]))
        claim(f"long line labels ({len(drawn)} drawings): the lines are the «name» cut in order, only white space at a "
              f"cut dropped; no line is a closing » alone, none starts with a closing punctuation mark; beside the line near the "
              f"right edge the 16-character name (just wider than an element box), the 29-character one (with and "
              f"without a space before »), the one with 「，」 and the one with spaces are each wrapped",
              all(cut.values()) and all(len(drawn[f"right edge {k}"]) > 1
                                        for k in ("16", "29", "29 space", "comma", "spaces")),
              f"bad={[w for w, ok in cut.items() if not ok]} "
              f"lines={ {k: [s for s, _ in v] for k, v in drawn.items() if k.startswith('right edge')} }")
        # no room for any form (300 characters, boxes side by side 92px apart): one line beside the middle, where a
        # label went before wrapping; a label at most NODE_W (168px) wide stays one <text> without <tspan>
        root, t, ls, pts, area = wrap_label(dg.render(title, sub, elements, long_rels(rels_, WRAP_NAMES["300"]),
                                                      WRAP_SIDE, {}))
        mid = beside_mid(pts, dg.tw(f"«{WRAP_NAMES['300']}»", 11))
        claim("long line label with no room for any form (300 characters, boxes side by side 92px apart): one line, "
              "beside the line's middle",
              len(ls) == 1 and tuple(round(v, 3) for v in ls[0][1]) == tuple(round(v, 3) for v in mid),
              f"route={pts} label={[tuple(round(v, 1) for v in bb) for _, bb in ls]} "
              f"beside_middle={tuple(round(v, 1) for v in mid)}")
        root, t, ls, pts, area = wrap_label(dg.render(title, sub, elements, long_rels(rels_), LONG, {}))
        claim(f"line label at most an element box wide (LONG_LABEL, {round(dg.tw(f'«{LONG_LABEL}»', 11))}px): one "
              f"<text> without <tspan>, its text the «name»",
              dg.tw(f"«{LONG_LABEL}»", 11) <= dg.NODE_W and len(t) == 0 and t.text == f"«{LONG_LABEL}»",
              f"children={len(t)} text={t.text}")
        # forms of a 3000-character name in the narrowest canvas (560px, room 556 inside its 2px margins): wrapped to
        # 168, 336 and 504px (wider ones would have a first line over 556 - 11), then one line; untried widths are
        # what keeps a long name from costing seconds (wrapped to every multiple of 168px, about 13s)
        forms = dg.line_label_forms(f"«{(WRAP_HAN * 75)[:3000]}»", 556)
        claim("long line label forms in a 556px room: wrapped to at most 3 widths (each first line under 556px), then "
              "the name on one line",
              2 <= len(forms) <= 4 and forms[-1] == [f"«{(WRAP_HAN * 75)[:3000]}»"]
              and all(dg.tw(f[0], 11) < 556 for f in forms[:-1]),
              f"forms={len(forms)} lines={[len(f) for f in forms]} first_widths={[round(dg.tw(f[0], 11)) for f in forms]}")
        # long specializations in a narrow legend (ELK layout): each wraps in its column, the canvas grows to hold it
        els_ = [dict(e, specLabel=LEGEND_LONG[e["iri"]]) if e["iri"] in LEGEND_LONG else e for e in elements]
        root = ElementTree.fromstring(dg.render(title, sub, els_, long_rels(rels_)))
        legend = [t.text for t in root.iter(SVG + "text") if t.get("class") == "lg-t"]
        n_leg, bad = legend_problems(root)
        claim("legend, long specializations in the middle and last columns of a narrow drawing: wrapped (each a 2-line "
              "item); no legend text leaves the SVG, reaches the next item of its row or overlaps another item's text",
              n_leg == 5 and len(legend) == 8 and not bad,
              f"width={root.get('viewBox').split()[2]} items={n_leg} lines={legend} problems={bad[:3]}")
        # same bytes across processes: "same bytes twice" above stays in this process, where str hashing (so the
        # iteration order of any set of positions) is fixed; separate processes with different PYTHONHASHSEED are not
        # (they run side by side, so the first seed's drawings are the reference rather than a drawing in this process)
        there = across_processes(procs)
        ref = there[SEEDS[0]]["svgs"]
        diff = {s: [i for i, (x, y) in enumerate(zip(ref, r["svgs"])) if x != y] or len(r["svgs"]) != len(ref)
                for s, r in there.items()}
        bil = {s: r["bilingual"] for s, r in there.items()}
        claim(f"bilingual specialization label: python processes with PYTHONHASHSEED {', '.join(SEEDS)} all give "
              f"{BILING_LABEL}", set(bil.values()) == {BILING_LABEL}, bil)
        claim(f"layout: every stored-layout drawing ({len(ref)}: grow, {', '.join(n for n, _, _ in PAIRS)}, middle "
              f"blocked, long label, {len(GRID)} stacked pairs) has the same SVG bytes in python processes with "
              f"PYTHONHASHSEED {', '.join(SEEDS)}",
              len(ref) == len(PAIRS) + 3 + len(GRID) and not any(diff.values()), f"differing drawings by seed={diff}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ok = all(results)
    print(f"SUMMARY diagram-specialization-acceptance claims={len(results)} confirmed={sum(results)} "
          f"result={'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

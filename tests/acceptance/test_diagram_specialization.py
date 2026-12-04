"""Acceptance test for ArchiMate specializations in `aisep.py diagram` (language customization: a class outside am4 that
specializes an am4 class is drawn with that class's notation and «its Chinese label» above the name or on the line).

Fixture: a copy of models/workbench plus one file with an organizational requirement elaborated by an
aisep:Specification (aisep:Elaboration ⊑ am4:Aggregation), aggregating an aisep:AcceptanceCriterion, a model's own
subclass of am4:Device and a subclass of that (one member asserted both, the parent IRI sorting first), and a declared view (MotivationViewpoint) of the first three. Expected element sets come from
SPARQL run through `aisep.py query`, never from aisep/diagram.py. Each claim prints CONFIRMED / REFUTED with evidence;
exit 0 only if every claim is CONFIRMED.

Run:  <venv python> tests/acceptance/test_diagram_specialization.py      (also run by `aisep.py test`)
"""
import glob, os, shutil, subprocess, sys, tempfile
from xml.etree import ElementTree

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AISEP = os.path.join(ROOT, "tools", "aisep.py")
M = "https://aisep.example/model/workbench/"
VP = "https://meta.linked.archi/archimate4/viewpoints#"
AISEP_NS = "https://aisep.example/ont/aisep#"
SVG = "{http://www.w3.org/2000/svg}"
VIEW = M + "view-specProbe"
REQ, SPEC, AC, SRV = M + "reqSpecProbe", M + "specSpecProbe", M + "acSpecProbe", M + "specProbeServer"
ELAB, AGG = M + "rel-reqSpecProbe-elaboratedBy-specSpecProbe", M + "rel-reqSpecProbe-aggregates-acSpecProbe"
SRV_CLASS = M + "SpecProbeServer"
GPU, GPU_CLASS = M + "specProbeGpuServer", M + "SpecProbeServerGpu"
PROC = "https://aisep.example/model/procurement/"
# other notations' namespaces: their classes are aligned to am4 (bpmn:Process ⊑ am4:Process) but are not ArchiMate
OTHER = ("https://meta.linked.archi/bpmn/onto#", "https://aisep.example/ont/ddd#", "https://meta.linked.archi/uml/onto#",
         "https://meta.linked.archi/c4/")
results = []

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


def direct(model, vp, fs):
    """Members of model whose asserted type itself is in the viewpoint's arch:includesConcept (the rule before
    specializations were drawn): the elements a viewpoint drew before, which must stay and stay unspecialized."""
    return {x for (x,) in rows(f"""SELECT DISTINCT ?x WHERE {{ ?x arch:inModel <{model}> ; a ?t .
                <{vp}> arch:includesConcept ?t FILTER NOT EXISTS {{ ?x arch:source ?s0 }} }}""", fs)}


def prefixed(model, iri):
    return f"{model.rstrip('/').rsplit('/', 1)[1]}:{iri[len(model):]}"


def main():
    tmp = tempfile.mkdtemp(prefix="aisep-diagram-spec-")
    try:
        d = os.path.join(tmp, "wb")
        shutil.copytree(os.path.join(ROOT, "models", "workbench"), d)
        with open(os.path.join(d, "specialization-probe.ttl"), "w", encoding="utf-8") as fh:
            fh.write(FIXTURE)
        fs = sorted(glob.glob(os.path.join(d, "*.ttl")))
        rc, log = run("gate", *fs)
        claim("specialization fixture passes gate", rc == 0, log.strip().splitlines()[-1])

        # ---- viewpoint projection: MotivationViewpoint includes am4:Requirement
        vp = VP + "MotivationViewpoint"
        n = rows(f"SELECT (COUNT(*) AS ?n) WHERE {{ <{vp}> arch:includesConcept am4:Requirement }}", fs)
        claim("MotivationViewpoint includes am4:Requirement (not aisep:Specification / AcceptanceCriterion)",
              n == [("1",)] and rows(f"SELECT (COUNT(*) AS ?n) WHERE {{ <{vp}> arch:includesConcept ?c "
                                     f'FILTER(STRSTARTS(STR(?c), "{AISEP_NS}")) }}', fs) == [("0",)], n)
        flt = " && ".join(f'!STRSTARTS(STR(?t0), "{ns}")' for ns in OTHER)
        want = {x for (x,) in rows(f"""SELECT DISTINCT ?x WHERE {{ ?x arch:inModel <{M}> ; a ?t0 .
                    ?t0 rdfs:subClassOf* ?t . <{vp}> arch:includesConcept ?t FILTER({flt})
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
        added = {x for (x,) in rows(f"""SELECT DISTINCT ?x WHERE {{ ?x arch:inModel <{M}> ; a ?t
                    VALUES ?t {{ aisep:Specification aisep:AcceptanceCriterion }} }}""", fs)}
        claim("viewpoint: the elements without data-specialization are exactly those whose asserted type is in the "
              "viewpoint (what was drawn before specializations); the others are exactly the specifications and "
              "acceptance criteria (workbench's 34 existing criteria included)",
              plain == old and short - plain == added and len(added) == 36,
              f"plain={len(plain)} old={len(old)} added={len(short - plain)} want_added={len(added)}")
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
        claim("viewpoint: exactly one «具体化» label on the line, outside both end boxes",
              len(labels) == 1 and not inside(lx, ly, box(items[REQ])) and not inside(lx, ly, box(items[SPEC])),
              f"labels={len(labels)} at=({lx}, {ly})")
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

        # ---- the unmodified procurement model: its aisep:Deployable (ext-code, ⊑ am4:Artifact) is now drawn, as an
        #      artifact «可部署包»; every element drawn before is still drawn, unspecialized
        pfs = sorted(glob.glob(os.path.join(ROOT, "models", "procurement", "**", "*.ttl"), recursive=True))
        vp = VP + "TechnologyViewpoint"
        _, _, items, _ = diagram(os.path.join(tmp, "proc-tech.svg"), "--viewpoint", "TechnologyViewpoint",
                                 "--model", "procurement", *pfs)
        els = {i: e for i, e in items.items() if e.get("data-kind") == "element"}
        plain = {prefixed(PROC, i) for i, e in els.items() if not e.get("data-specialization")}
        spec = {i: (e.get("data-type"), e.get("data-specialization"), texts(e)[0]) for i, e in els.items()
                if e.get("data-specialization")}
        claim("existing model: procurement TechnologyViewpoint draws what it drew before, unspecialized, plus only "
              "quotationPackage as am4:Artifact «可部署包» (aisep:Deployable)",
              plain == direct(PROC, vp, pfs) and spec == {PROC + "quotationPackage": (
                  "am4:Artifact", AISEP_NS + "Deployable", "«可部署包»")},
              f"plain={sorted(plain)} before={sorted(direct(PROC, vp, pfs))} spec={spec}")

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
        stored = {SPEC: {"x": 400, "y": 10, "w": 100, "h": 20}, REQ: {"x": 120, "y": 10, "w": 168, "h": 54}}
        meta = {}
        a = dg.render(title, sub, elements, rels_, stored, meta)
        b = dg.render(title, sub, elements, rels_, stored, {})
        root = ElementTree.fromstring(a)
        items = {e.get("data-iri"): e for e in root.iter() if e.get("data-kind")}
        ox, oy = meta["origin"]
        bx = box(items[SPEC])
        claim("layout: a stored box keeps x, y and grows to the natural size with the «规格» line; same bytes twice",
              (bx[0] - ox, bx[1] - oy, bx[2], bx[3]) == (400, 10, 168, 70) and texts(items[SPEC])[0] == "«规格»"
              and items[ELAB].get("data-specialization") == AISEP_NS + "Elaboration" and ">«具体化»<" in a and a == b,
              f"box={bx} origin={meta['origin']} same={a == b}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ok = all(results)
    print(f"SUMMARY diagram-specialization-acceptance claims={len(results)} confirmed={sum(results)} "
          f"result={'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

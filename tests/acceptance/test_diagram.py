"""Acceptance test for `aisep.py diagram` (ArchiMate 4 view -> SVG generated from the model).

Every expected number comes from an independent SPARQL query run through `aisep.py query`, never from aisep/diagram.py.
Each claim prints CONFIRMED / REFUTED with evidence; exit 0 only if every claim is CONFIRMED.

Run:  <venv python> tests/acceptance/test_diagram.py      (also run by `aisep.py test`)
"""
import functools, glob, json, os, re, shutil, subprocess, sys, tempfile
from xml.etree import ElementTree

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AISEP = os.path.join(ROOT, "tools", "aisep.py")
M = "https://aisep.example/model/"
VP = "https://meta.linked.archi/archimate4/viewpoints#"
AM4 = "https://meta.linked.archi/archimate4/onto#"
results = []
LAST_ENDS = {}  # relationship IRI -> (source, target, data-type) of the last diagram() call
LAST_SPEC = {}  # relationship IRI -> data-specialization (class IRI) or None, of the last diagram() call
LAST_GEO = {}   # "boxes": element IRI -> (x, y, w, h); "paths": relationship IRI -> [(x, y), ...]


def run(*args):
    p = subprocess.run([sys.executable, AISEP, *args], cwd=ROOT, capture_output=True, text=True, timeout=600)
    return p.returncode, p.stdout + p.stderr


def files(slug, d=None):
    return sorted(glob.glob(os.path.join(d or os.path.join(ROOT, "models", slug), "*.ttl")))


def count(q, fs):
    rc, out = run("query", q, *fs)
    lines = [l for l in out.splitlines() if l and not l.startswith("--")]
    assert rc == 0 and lines[0] == "n", out
    return int(lines[1])


def iris_in_model(model, fs):
    rc, out = run("query", f"SELECT DISTINCT ?x WHERE {{ ?x arch:inModel <{model}> }}", *fs)
    assert rc == 0, out
    return {l for l in out.splitlines()[1:] if l and not l.startswith("--")}


def rows(q, fs):
    rc, out = run("query", q, *fs)
    assert rc == 0, out
    return [tuple(l.split("\t")) for l in out.splitlines()[1:] if l and not l.startswith("--")]


def short(iri):
    slug, loc = iri[len(M):].split("/", 1)
    return f"{slug}:{loc}"


def claim(text, ok, evidence):
    results.append(ok)
    print(f"[{'CONFIRMED' if ok else 'REFUTED'}] {text}\n      evidence: {evidence}")


# Several `aisep.py diagram` runs in one process: tools/aisep.py's main() once per argument list, the same command-line
# path, without paying interpreter start-up and imports for every picture. Prints [[exit code, output], ...] last.
BATCH = ("import contextlib, io, json, runpy, sys\n"
         "cli, res = runpy.run_path(sys.argv[1], run_name='aisep_cli'), []\n"
         "for argv in json.load(sys.stdin):\n"
         "    with contextlib.redirect_stdout(io.StringIO()) as out:\n"
         "        rc = cli['main'](argv)\n"
         "    res.append((rc, out.getvalue()))\n"
         "print('\\n' + json.dumps(res))\n")


def diagrams(jobs):
    """[(out, args), ...] -> the SVG text of each `aisep.py diagram args -o out`, all run in one process (BATCH)."""
    p = subprocess.run([sys.executable, "-P", "-c", BATCH, AISEP], input=json.dumps(
        [["diagram", *args, "-o", out] for out, args in jobs]), cwd=ROOT, capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stdout + p.stderr
    res = json.loads(p.stdout.splitlines()[-1])
    assert len(res) == len(jobs), res
    svgs = []
    for (rc, log), (out, _) in zip(res, jobs):
        assert rc == 0, log
        with open(out, encoding="utf-8") as fh:
            svgs.append(fh.read())
    return svgs


def diagram(out, *args):
    rc, log = run("diagram", *args, "-o", out)
    assert rc == 0, log
    with open(out, encoding="utf-8") as fh:
        return parse(fh.read())


def parse(svg):
    """svg -> (svg, element IRIs, relationship IRIs); LAST_ENDS and LAST_GEO describe this picture afterwards."""
    root = ElementTree.fromstring(svg)  # claim: well-formed XML (raises otherwise)
    kinds, ends, boxes, paths, spec = {}, {}, {}, {}, {}
    for e in root.iter():
        k = e.get("data-kind")
        if k:
            kinds.setdefault(k, []).append(e.get("data-iri"))
        if k == "relationship":
            ends[e.get("data-iri")] = (e.get("data-source"), e.get("data-target"), e.get("data-type"))
            spec[e.get("data-iri")] = e.get("data-specialization")
            paths[e.get("data-iri")] = [tuple(float(v) for v in p.split(",")) for p in e.get("d")[1:].split(" L")]
        if k == "element":
            boxes[e.get("data-iri")] = tuple(float(v) for v in e.get("data-box").split())
    LAST_ENDS.clear(); LAST_ENDS.update(ends)
    LAST_SPEC.clear(); LAST_SPEC.update(spec)
    LAST_GEO.clear(); LAST_GEO.update(boxes=boxes, paths=paths)
    return svg, kinds.get("element", []), kinds.get("relationship", [])


@functools.cache
def language_namespaces():
    """The namespaces of the language modules (aisep:moduleKind aisep:Language in their manifests, read by
    aisep.core.discover, not by aisep/diagram.py): am4 and the other notations, whose classes are aligned to am4
    (bpmn:Process ⊑ am4:Process) but are not ArchiMate."""
    sys.path.insert(0, ROOT)
    from aisep.core import discover
    return sorted(ns for m in discover() if m.kind == "Language" for ns in m.owns)


def archimate(v):
    """SPARQL condition: the class ?v is drawn with ArchiMate notation: an am4 class, or a specialization (outside
    every language module's namespace, with an am4 superclass and no superclass of another language module: a model's
    subclass of bpmn:DataObject or ddd:Entity is that notation's, not ArchiMate)."""
    langs, n = language_namespaces(), v.lstrip("?")
    return (f'(STRSTARTS(STR({v}), "{AM4}") || ('
            + " && ".join(f'!STRSTARTS(STR({v}), "{ns}")' for ns in langs)
            + f' && EXISTS {{ {v} rdfs:subClassOf+ ?{n}_am FILTER(STRSTARTS(STR(?{n}_am), "{AM4}")) }}'
            + f' && NOT EXISTS {{ {v} rdfs:subClassOf+ ?{n}_ot FILTER('
            + " || ".join(f'STRSTARTS(STR(?{n}_ot), "{ns}")' for ns in langs if ns != AM4) + ") }))")


def elem(m, vp, x="?x", t="?t", u="?u", s0="?s0"):
    """Elements of model m in viewpoint vp: an asserted type drawn with ArchiMate notation (archimate()), or a
    superclass of it, is in the viewpoint's arch:includesConcept (an ArchiMate specialization such as
    aisep:AcceptanceCriterion counts)."""
    return (f"{{ {x} arch:inModel <{m}> . {x} a {u} . {u} rdfs:subClassOf* {t} . <{vp}> arch:includesConcept {t} "
            f"FILTER({archimate(u)}) FILTER NOT EXISTS {{ {x} arch:source {s0} }} }}")


def viewpoint_case(slug, viewpoint, tmp):
    model, vp, fs = f"{M}{slug}/", VP + viewpoint, files(slug)
    want_e = count(f"SELECT (COUNT(DISTINCT ?x) AS ?n) WHERE {elem(model, vp)}", fs)
    el_s = elem(model, vp, "?s", "?ts", "?us", "?s1")
    el_t = elem(model, vp, "?o", "?to", "?uo", "?s2")
    want_r = count(f"""SELECT (COUNT(DISTINCT ?r) AS ?n) WHERE {{ ?r arch:inModel <{model}> ; arch:source ?s ;
                       arch:target ?o FILTER(?s != ?o) {el_s} {el_t} }}""", fs)
    out = os.path.join(tmp, f"{slug}-{viewpoint}.svg")
    svg, els, rels = diagram(out, "--viewpoint", viewpoint, "--model", slug, *fs)
    claim(f"{slug} {viewpoint}: element count equals SPARQL count (>0)", len(els) == want_e > 0,
          f"svg={len(els)} sparql={want_e}")
    want_set = {x for (x,) in rows(f"SELECT DISTINCT ?x WHERE {elem(model, vp)}", fs)}
    claim(f"{slug} {viewpoint}: drawn element set equals the SPARQL element set",
          {short(i) for i in els} == want_set, f"only_svg={sorted({short(i) for i in els} - want_set)[:3]} "
          f"only_sparql={sorted(want_set - {short(i) for i in els})[:3]}")
    ends_claim(f"{slug} {viewpoint}", model, fs)
    geometry_claim(f"{slug} {viewpoint}")
    claim(f"{slug} {viewpoint}: relationship count equals SPARQL count (>0)", len(rels) == want_r > 0,
          f"svg={len(rels)} sparql={want_r}")
    members = iris_in_model(model, fs)
    ghosts = [i for i in els + rels if short(i) not in members]
    claim(f"{slug} {viewpoint}: every data-iri is a member of the model", not ghosts, f"not members: {ghosts[:3]}")
    claim(f"{slug} {viewpoint}: no element or relationship drawn twice", len(set(els)) == len(els)
          and len(set(rels)) == len(rels), f"elements={len(els)} distinct={len(set(els))}")
    svg2, _, _ = diagram(out + ".2.svg", "--viewpoint", viewpoint, "--model", slug, *fs)
    claim(f"{slug} {viewpoint}: generating twice gives identical bytes", svg == svg2, f"len={len(svg)}")
    return svg, els, rels


def on_border(p, box, tol=1.5):
    x, y, w, h = box
    px, py = p
    return ((abs(px - x) <= tol or abs(px - x - w) <= tol) and y - tol <= py <= y + h + tol) or \
           ((abs(py - y) <= tol or abs(py - y - h) <= tol) and x - tol <= px <= x + w + tol)


def off_box(paths):
    b, bad = LAST_GEO["boxes"], []
    for r, pts in paths.items():
        s, t, _ = LAST_ENDS[r]
        if not (on_border(pts[0], b[s]) and on_border(pts[-1], b[t])):
            bad.append(short(r))
    return bad


def geometry_claim(name):
    """Each drawn line starts on its data-source's box and ends on its data-target's box."""
    bad = off_box(LAST_GEO["paths"])
    claim(f"{name}: every line starts on its source's box and ends on its target's box (geometry)",
          not bad and bool(LAST_GEO["paths"]), f"off-box={bad[:3]} checked={len(LAST_GEO['paths'])}")
    # mutation control: the same lines drawn backwards (an edge reversed in the layout) must all be caught
    rev = off_box({r: pts[::-1] for r, pts in LAST_GEO["paths"].items()})
    claim(f"{name}: mutation control - every line reversed is caught by the geometry check",
          len(rev) == len(LAST_GEO["paths"]) > 0, f"caught={len(rev)} of {len(LAST_GEO['paths'])}")


def ends_claim(name, model, fs):
    """Every drawn relationship has the model's source, target and type (SPARQL): its data-type is an asserted type or
    an am4 superclass of one drawn with ArchiMate notation (archimate()), its data-specialization, if any, an asserted
    type."""
    facts = rows(f"""SELECT ?r ?s ?o ?t (CONCAT("<", STR(?t), ">") AS ?f) WHERE {{ ?r arch:inModel <{model}> ;
                     arch:source ?s ; arch:target ?o ; a ?t }}""", fs)
    anc = rows(f"""SELECT DISTINCT ?r ?a WHERE {{ ?r arch:inModel <{model}> ; arch:source ?s ; a ?t .
                   ?t rdfs:subClassOf+ ?a FILTER(STRSTARTS(STR(?a), "{AM4}") && {archimate("?t")}) }}""", fs)
    st, types, asserted = {r: (s, o) for r, s, o, _, _ in facts}, {}, {}
    for r, _, _, t, f in facts:
        types.setdefault(r, set()).add(t)
        asserted.setdefault(r, set()).add(f[1:-1])
    for r, a in anc:
        types.setdefault(r, set()).add(a)
    def mismatched(ends):
        return [short(r) for r, (s, o, t) in ends.items()
                if (short(s), short(o)) != st.get(short(r)) or t not in types.get(short(r), set())
                or LAST_SPEC.get(r) not in asserted.get(short(r), set()) | {None}]
    bad = mismatched(LAST_ENDS)
    claim(f"{name}: every drawn relationship has the model's source, target and type", not bad and bool(LAST_ENDS),
          f"mismatched={bad[:3]} checked={len(LAST_ENDS)}")
    # mutation control: every relationship with source and target swapped must be caught
    swapped = mismatched({r: (o, s, t) for r, (s, o, t) in LAST_ENDS.items()})
    claim(f"{name}: mutation control - every relationship with swapped ends is caught by the endpoint check",
          len(swapped) == len(LAST_ENDS) > 0, f"caught={len(swapped)} of {len(LAST_ENDS)}")


# ArchiMate 4 layers top to bottom (the band titles the picture draws) and the am4 class each one gathers; an element
# under none of them goes in "其他", last. An element under several takes the first.
LAYERS = [("动机", "MotivationElement"), ("策略", "StrategyElement"), ("业务", "BusinessDomainElement"),
          ("通用", "CommonDomainElement"), ("应用", "ApplicationDomainElement"), ("技术", "TechnologyDomainElement"),
          ("实施与迁移", "ImplementationAndMigrationDomainElement"), ("其他", None)]


def layer_of(model, fs):
    """element (short IRI) -> layer title, by SPARQL over the am4 class hierarchy."""
    sups = " ".join(f"am4:{s}" for _, s in LAYERS if s)
    got = {}
    for x, sup in rows(f"SELECT ?x ?sup WHERE {{ ?x arch:inModel <{model}> ; a ?t . VALUES ?sup {{ {sups} }} "
                       f"?t rdfs:subClassOf* ?sup }}", fs):
        got.setdefault(x, []).append(sup.split(":", 1)[1])
    return {x: next(n for n, s in LAYERS if s in ss) for x, ss in got.items()}


def band_problems(svg, layer):
    """Problems of one picture's layer bands: two band rectangles overlapping vertically, bands out of layer order,
    an element box not inside the band of its own layer. Also the containment problems if every element were moved to
    the next band down (mutation control: must be one per element whenever there are two bands or more)."""
    root, ns = ElementTree.fromstring(svg), "{http://www.w3.org/2000/svg}"
    rects = [r for r in root.iter(ns + "rect") if r.get("class") == "band"]
    names = [t.text for t in root.iter(ns + "text") if t.get("class") == "band-t"]
    assert len(rects) == len(names), (len(rects), names)
    bands = sorted((float(r.get("y")), float(r.get("y")) + float(r.get("height")), n) for r, n in zip(rects, names))
    order = [n for n, _ in LAYERS]
    bad = [f"{a[2]}[{a[0]:.0f},{a[1]:.0f}] overlaps {b[2]}[{b[0]:.0f},{b[1]:.0f}]"
           for i, a in enumerate(bands) for b in bands[i + 1:] if b[0] < a[1]]
    seq = [n for _, _, n in bands]
    if seq != sorted(seq, key=order.index):
        bad.append(f"band order {seq}")
    span = {n: (y0, y1) for y0, y1, n in bands}
    nxt = {n: seq[(i + 1) % len(seq)] for i, n in enumerate(seq)}

    def outside(where):
        out = []
        for e in root.iter(ns + "g"):
            if e.get("data-kind") == "element":
                _, y, _, h = (float(v) for v in e.get("data-box").split())
                y0, y1 = span.get(where(layer.get(short(e.get("data-iri")), "其他")), (0, -1))
                if not (y0 <= y and y + h <= y1):
                    out.append(short(e.get("data-iri")))
        return out
    bad += [f"{x} outside its band" for x in outside(lambda n: n)]
    return bad, (outside(lambda n: nxt.get(n, n)) if len(seq) > 1 else None), seq


def bands_case(name, model, fs, tmp, viewpoints=None):
    """Every ArchiMate viewpoint projection of the model (the viewpoints SPARQL finds an element of the model for, or
    the ones given): bands do not overlap and stack in layer order, every element box is inside its own layer's band."""
    if viewpoints is None:
        viewpoints = sorted(v.split(":", 1)[1] for (v,) in rows(
            f'SELECT DISTINCT ?v WHERE {{ ?v arch:includesConcept ?t FILTER(STRSTARTS(STR(?v), "{VP}")) '
            f"?x arch:inModel <{model}> ; a ?t FILTER NOT EXISTS {{ ?x arch:source ?s0 }} }}", fs))
    layer, bad, missed, multi, drawn = layer_of(model, fs), [], [], 0, {}
    svgs = diagrams([(os.path.join(tmp, f"bands-{name}-{vp}.svg"),
                      ("--viewpoint", vp, "--model", model[len(M):].rstrip("/"), *fs)) for vp in viewpoints])
    for vp, svg in zip(viewpoints, svgs):
        parse(svg)
        probs, moved, seq = band_problems(svg, layer)
        drawn[vp] = (seq, {short(x) for x in LAST_GEO["boxes"]})
        bad += [f"{vp}: {p}" for p in probs]
        if moved is not None:
            multi += 1
            if len(moved) != len(LAST_GEO["boxes"]):
                missed.append(f"{vp}: caught {len(moved)} of {len(LAST_GEO['boxes'])}")
    claim(f"{name}: in all {len(viewpoints)} ArchiMate viewpoint projections the layer bands do not overlap, stack in "
          "layer order, and every element box is inside its own layer's band", not bad and len(viewpoints) > 0,
          f"problems={bad[:4]} ({len(bad)})")
    claim(f"{name}: mutation control - every element moved to another band is caught by the band check",
          not missed and multi > 0, f"views with 2+ bands={multi} missed={missed[:3]}")
    return drawn, layer


def probe_model(d, name, nodes, rels):
    """Write a small model of its own into the new directory d, never a copy of a sample model: nodes are
    [(local name, am4 type)], rels [(am4 type, source, target)]. Returns (model IRI, its files)."""
    mb = f"{M}bandprobe{name}/"
    os.mkdir(d)
    with open(os.path.join(d, "am4.ttl"), "w", encoding="utf-8") as fh:
        fh.write("@prefix skos: <http://www.w3.org/2004/02/skos/core#> .\n"
                 "@prefix arch: <https://meta.linked.archi/core#> .\n"
                 "@prefix am4:  <https://meta.linked.archi/archimate4/onto#> .\n"
                 f"@prefix :     <{mb}> .\n\n"
                 f'<{mb}> a arch:Model ;\n    skos:prefLabel "层带探针模型 {name}"@zh .\n')
        fh.write("".join(f"\n:{x} a am4:{t} ;\n    arch:inModel <{mb}> ;\n"
                         f'    skos:prefLabel "层带探针：{t} {x[len("bandProbe"):]}"@zh .\n' for x, t in nodes))
        fh.write("".join(f"\n:rel-{s}-{t} a am4:{r} ;\n    arch:inModel <{mb}> ;\n"
                         f"    arch:source :{s} ;\n    arch:target :{t} .\n" for r, s, t in rels))
    return mb, files(None, d)


def one_band_case(tmp, cases):
    """Pictures with a single layer band: nothing can overlap, so ELK keeps packing connected components (a block near
    its default aspect ratio) and the unconnected elements must not all be laid in one row. Each case is
    (name, viewpoint, the one band title, relationship type, types of a 3-element chain, types the 12 unconnected
    elements cycle through); each gets a small model of its own (probe_model), all drawn in one diagrams() batch.
    Returns name -> (model directory, model IRI)."""
    jobs, fixtures, made = [], [], {}
    for name, vp, band, rel, chain_t, lone_t in cases:
        d = os.path.join(tmp, f"oneband-{name}")
        chain = [(f"bandProbeChain{i}", t) for i, t in enumerate(chain_t)]
        lone = [(f"bandProbeLone{i:02d}", lone_t[i % len(lone_t)]) for i in range(12)]
        mb, fs = probe_model(d, name, chain + lone, [(rel, s, t) for (s, _), (t, _) in zip(chain, chain[1:])])
        made[name] = (d, mb)
        vals = " ".join(f":{x}" for x, _ in lone)
        claim(f"single-band fixture {name}: the 12 probes have no relationship", count(
            f"PREFIX : <{mb}> SELECT (COUNT(*) AS ?n) WHERE {{ VALUES ?x {{ {vals} }} "
            f"?r arch:source|arch:target ?x }}", fs) == 0, "relationships counted by SPARQL")
        jobs.append((os.path.join(tmp, f"oneband-{name}.svg"),
                     ("--viewpoint", vp, "--model", f"bandprobe{name}", *fs)))
        fixtures.append((name, band, mb, lone, layer_of(mb, fs)))
    for svg, (name, band, mb, lone, layer) in zip(diagrams(jobs), fixtures):
        parse(svg)
        probs, _, seq = band_problems(svg, layer)
        types = {e.get("data-type") for e in ElementTree.fromstring(svg).iter()
                 if e.get("data-kind") == "element"}
        boxes = [LAST_GEO["boxes"].get(f"{mb}{x}") for x, _ in lone]
        claim(f"single-band fixture {name}: one band ({band}), several element types, all 12 probes drawn inside it",
              seq == [band] and len(types) > 1 and None not in boxes and not probs,
              f"bands={seq} types={sorted(types)} probes drawn={sum(b is not None for b in boxes)} "
              f"problems={probs[:3]}")
        if None not in boxes:
            # one row = some horizontal line crosses every probe box
            one_row = max(y for _, y, _, _ in boxes) < min(y + h for _, y, _, h in boxes)
            size = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg).groups()
            claim(f"single-band fixture {name}: the 12 unconnected probes are packed, not all laid in one row",
                  not one_row, f"probe rows y={sorted({round(y) for _, y, _, _ in boxes})} picture={'x'.join(size)}")
    return made


def main():
    tmp = tempfile.mkdtemp(prefix="aisep-diagram-")
    try:
        # 1-2: one view per sample model (workbench: requirements realization incl. business-common Process/Role;
        #      procurement: layered = business + application)
        svg, els, rels = viewpoint_case("workbench", "RequirementsRealizationViewpoint", tmp)
        claim("workbench view contains a business/common-domain element (am4:Process)",
              'data-type="am4:Process"' in svg, "am4:Process present" if 'am4:Process' in svg else "absent")
        viewpoint_case("procurement", "LayeredViewpoint", tmp)

        # layer bands: every ArchiMate projection of both sample models, then a copy with an element that has no
        # relationship (its own connected component) in the technology layer, which is never the top band
        for slug in ("workbench", "procurement"):
            bands_case(slug, f"{M}{slug}/", files(slug), tmp)
        d0 = os.path.join(tmp, "isolated")
        shutil.copytree(os.path.join(ROOT, "models", "procurement"), d0)
        probe = "procurement:bandProbeIsolated"
        with open(os.path.join(d0, "am4.ttl"), "a", encoding="utf-8") as fh:
            fh.write(f"\n:bandProbeIsolated a am4:Artifact ;\n    arch:inModel <{M}procurement/> ;\n"
                     f'    skos:prefLabel "层带探针：孤立制品"@zh .\n')
        fs0 = files("procurement", d0)
        claim("isolated-element fixture: the probe has no relationship", count(
            f"PREFIX : <{M}procurement/> SELECT (COUNT(*) AS ?n) WHERE {{ ?r arch:source|arch:target :bandProbeIsolated }}",
            fs0) == 0, "relationships counted by SPARQL")
        drawn, layer = bands_case("procurement + isolated element", f"{M}procurement/", fs0, tmp)
        below = sorted(vp for vp, (seq, xs) in drawn.items() if probe in xs and seq.index(layer[probe]) > 0)
        claim("isolated-element fixture: the probe is drawn below the top band in some projection", bool(below),
              f"projections={below}")

        # one band: nothing to overlap, so unconnected elements keep ELK's connected-component packing; one small
        # model of its own per band (every layer and 其他), each drawing that one band with several element types, so
        # no condition that looks at which bands are drawn instead of how many can pass
        made = one_band_case(tmp, [
            ("motivation", "MotivationViewpoint", "动机", "Influence",
             ["Driver", "Goal", "Outcome"],
             ["Stakeholder", "Driver", "Assessment", "Goal", "Outcome", "Principle", "Requirement"]),
            ("strategy", "StrategyViewpoint", "策略", "Association",
             ["Capability", "ValueStream", "Resource"], ["Capability", "Resource", "ValueStream", "CourseOfAction"]),
            ("business", "OrganizationViewpoint", "业务", "Association",
             ["BusinessActor", "BusinessInterface", "BusinessActor"],
             ["BusinessActor", "BusinessInterface"]),
            ("common", "ProcessCooperationViewpoint", "通用", "Association",
             ["Role", "Process", "Service"], ["Role", "Process", "Function", "Service", "Event", "Collaboration"]),
            ("application", "ApplicationStructureViewpoint", "应用", "Association",
             ["ApplicationComponent", "ApplicationInterface", "DataObject"],
             ["ApplicationComponent", "ApplicationInterface", "DataObject"]),
            ("technology", "TechnologyViewpoint", "技术", "Association",
             ["Node", "SystemSoftware", "Artifact"],
             ["Node", "Device", "SystemSoftware", "Artifact", "TechnologyInterface", "CommunicationNetwork"]),
            ("implementation", "MigrationViewpoint", "实施与迁移", "Association",
             ["WorkPackage", "Deliverable", "Plateau"], ["WorkPackage", "Deliverable", "Plateau"]),
            ("other", "MigrationViewpoint", "其他", "Association",
             ["AndJunction", "OrJunction", "AndJunction"], ["AndJunction", "OrJunction"])])

        # two bands, 动机 and 业务 only: a Goal chain, an associated actor and interface, one unconnected actor
        mb4, fs4 = probe_model(os.path.join(tmp, "twoband-motbiz"), "motbiz",
                               [("bandProbeGoal0", "Goal"), ("bandProbeGoal1", "Goal"), ("bandProbeGoal2", "Goal"),
                                ("bandProbeActor", "BusinessActor"), ("bandProbeInterface", "BusinessInterface"),
                                ("bandProbeLoneActor", "BusinessActor")],
                               [("Influence", "bandProbeGoal0", "bandProbeGoal1"),
                                ("Influence", "bandProbeGoal1", "bandProbeGoal2"),
                                ("Association", "bandProbeActor", "bandProbeInterface")])
        claim("motivation + business fixture: the lone actor has no relationship", count(
            f"SELECT (COUNT(*) AS ?n) WHERE {{ ?r arch:source|arch:target <{mb4}bandProbeLoneActor> }}", fs4) == 0,
            "relationships counted by SPARQL")
        two = ["RequirementsRealizationViewpoint", "ProjectViewpoint"]
        drawn, _ = bands_case("motivation + business", mb4, fs4, tmp, two)
        claim("motivation + business fixture: exactly the bands 动机 and 业务, the lone actor drawn, in both projections",
              all(drawn[vp][0] == ["动机", "业务"] and short(f"{mb4}bandProbeLoneActor") in drawn[vp][1] for vp in two),
              f"bands={[drawn[vp][0] for vp in two]}")

        # the same two bands with no unconnected element: two connected components, one per band, still must not overlap
        mb5, fs5 = probe_model(os.path.join(tmp, "twoband-motbiz-nolone"), "motbiznolone",
                               [("bandProbeGoal0", "Goal"), ("bandProbeGoal1", "Goal"), ("bandProbeGoal2", "Goal"),
                                ("bandProbeActor", "BusinessActor"), ("bandProbeInterface", "BusinessInterface")],
                               [("Influence", "bandProbeGoal0", "bandProbeGoal1"),
                                ("Influence", "bandProbeGoal1", "bandProbeGoal2"),
                                ("Association", "bandProbeActor", "bandProbeInterface")])
        claim("motivation + business fixture without a lone element: every element is in a relationship", count(
            f"SELECT (COUNT(DISTINCT ?x) AS ?n) WHERE {{ ?x arch:inModel <{mb5}> FILTER NOT EXISTS {{ ?x arch:source ?s0 }} "
            f"FILTER NOT EXISTS {{ ?r arch:source|arch:target ?x }} FILTER(?x != <{mb5}>) }}", fs5) == 0,
            "elements without a relationship counted by SPARQL")
        drawn, _ = bands_case("motivation + business, no lone element", mb5, fs5, tmp, two)
        claim("motivation + business fixture without a lone element: exactly the bands 动机 and 业务 in both projections",
              all(drawn[vp][0] == ["动机", "业务"] for vp in two), f"bands={[drawn[vp][0] for vp in two]}")

        # two bands, one of them 其他: the business fixture plus an unconnected am4:AndJunction (under no layer class),
        # named to sort between the business elements, so the first and the last element are both in 业务
        d2, mb2 = made["business"]
        d3 = os.path.join(tmp, "twoband-business")
        shutil.copytree(d2, d3)
        with open(os.path.join(d3, "am4.ttl"), "a", encoding="utf-8") as fh:
            fh.write(f"\n<{mb2}bandProbeJunction> a am4:AndJunction ;\n    arch:inModel <{mb2}> ;\n"
                     f'    skos:prefLabel "层带探针：孤立联结"@zh .\n')
        fs3 = files(None, d3)
        claim("business + isolated junction fixture: the junction has no relationship", count(
            f"SELECT (COUNT(*) AS ?n) WHERE {{ ?r arch:source|arch:target <{mb2}bandProbeJunction> }}", fs3) == 0,
            "relationships counted by SPARQL")
        drawn, _ = bands_case("business + isolated junction", mb2, fs3, tmp, ["OrganizationViewpoint"])
        claim("business + isolated junction fixture: exactly the bands 业务 and 其他, the junction drawn",
              drawn["OrganizationViewpoint"][0] == ["业务", "其他"]
              and short(f"{mb2}bandProbeJunction") in drawn["OrganizationViewpoint"][1],
              f"bands={drawn['OrganizationViewpoint'][0]}")

        # 3: renaming an element changes the picture, nothing else
        d = os.path.join(tmp, "wb")
        shutil.copytree(os.path.join(ROOT, "models", "workbench"), d)
        am4 = os.path.join(d, "am4.ttl")
        txt = open(am4, encoding="utf-8").read()
        old, new = '"关口批准流转"@zh', '"关口批准流转（改名探针）"@zh'
        assert txt.count(old) == 1
        open(am4, "w", encoding="utf-8").write(txt.replace(old, new))
        svg3, els3, rels3 = diagram(os.path.join(tmp, "renamed.svg"), "--viewpoint", "RequirementsRealizationViewpoint",
                                    "--model", "workbench", *files("workbench", d))
        claim("rename: new label drawn, old label gone, same data-iri sets",
              "关口批准流转（改名探针）" in svg3 and ">关口批准流转<" in svg and ">关口批准流转<" not in svg3
              and sorted(els3) == sorted(els) and sorted(rels3) == sorted(rels),
              f"new_in={'关口批准流转（改名探针）' in svg3} old_before={'>关口批准流转<' in svg}")

        # 5: declared view (arch:Diagram + arch:inView): exactly its members, plus relationships between them
        d2 = os.path.join(tmp, "wb2")
        shutil.copytree(os.path.join(ROOT, "models", "workbench"), d2)
        view = f"{M}workbench/view-diagramProbe"
        members = ["gateApprovalFlow", "approverRole", "reqApprovalProgress"]
        with open(os.path.join(d2, "am4.ttl"), "a", encoding="utf-8") as fh:
            fh.write(f"\n<{view}> a arch:Diagram ;\n    arch:inModel <{M}workbench/> ;\n"
                     f'    skos:prefLabel "出图探针视图"@zh ;\n'
                     f"    arch:viewConformsToViewpoint <{VP}RequirementsRealizationViewpoint> .\n"
                     + "".join(f":{x} arch:inView <{view}> .\n" for x in members)
                     # a relationship asserted with an am4 type and its am4 subclass: the subclass must be drawn
                     + f":rel-diagramProbe-twoTypes a am4:Association, am4:DirectedAssociation ;\n"
                       f"    arch:inModel <{M}workbench/> ;\n"
                       f'    skos:prefLabel "出图探针：多类型关系"@zh ;\n'
                       f"    arch:source :approverRole ;\n    arch:target :reqApprovalProgress .\n")
        fs2 = files("workbench", d2)
        rc, log = run("gate", *fs2)
        claim("declared view fixture passes gate", rc == 0, log.strip().splitlines()[-1])
        vals = " ".join(f":{x}" for x in members)
        want_r = count(f"""PREFIX : <{M}workbench/> SELECT (COUNT(DISTINCT ?r) AS ?n) WHERE {{
                           VALUES ?s {{ {vals} }} VALUES ?o {{ {vals} }} ?r arch:source ?s ; arch:target ?o
                           FILTER(?s != ?o) }}""", fs2)
        svg5, els5, rels5 = diagram(os.path.join(tmp, "declared.svg"), "--view", view, *fs2)
        claim("declared view: exactly the 3 arch:inView members are drawn",
              sorted(els5) == sorted(f"{M}workbench/{x}" for x in members), f"drawn={[short(i) for i in els5]}")
        claim("declared view: relationship count equals SPARQL count (>0)", len(rels5) == want_r > 0,
              f"svg={len(rels5)} sparql={want_r}")
        ends_claim("declared view", f"{M}workbench/", fs2)
        geometry_claim("declared view")
        claim("declared view: title is the view's prefLabel", ">出图探针视图<" in svg5, "title checked")
        two = LAST_ENDS.get(f"{M}workbench/rel-diagramProbe-twoTypes", (None, None, None))[2]
        claim("a relationship typed am4:Association and am4:DirectedAssociation is drawn as the most specific type",
              two == "am4:DirectedAssociation", f"data-type={two}")

        # errors are reported, not drawn
        rc, log = run("diagram", "--viewpoint", "NoSuchViewpoint", "--model", "workbench", "-o",
                      os.path.join(tmp, "x.svg"), *files("workbench"))
        claim("unknown viewpoint exits 1 with a Violation", rc == 1 and "[Violation]" in log, log.strip()[-120:])
        rc, log = run("diagram", "--view", "http://not an iri/", "-o", os.path.join(tmp, "v.svg"), *files("workbench"))
        claim("--view that is not a valid IRI exits 1 with a Violation", rc == 1 and "[Violation]" in log
              and not os.path.exists(os.path.join(tmp, "v.svg")), log.strip()[-120:])
        rc, log = run("diagram", "--viewpoint", "LayeredViewpoint", "--model", "procurement/> } #", "-o",
                      os.path.join(tmp, "y.svg"), *files("procurement"))
        claim("--model that is not a plain name is refused (no SPARQL injection)", rc == 1 and "[Violation]" in log
              and not os.path.exists(os.path.join(tmp, "y.svg")), log.strip()[-120:])
        rc, log = run("diagram", "--viewpoint", "LayeredViewpoint", "--model", "noSuchModel", "-o",
                      os.path.join(tmp, "z.svg"), *files("procurement"))
        claim("a view with no element exits 1 instead of writing an empty picture", rc == 1 and "[Violation]" in log
              and not os.path.exists(os.path.join(tmp, "z.svg")), log.strip()[-120:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ok = all(results)
    print(f"SUMMARY diagram-acceptance claims={len(results)} confirmed={sum(results)} result={'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

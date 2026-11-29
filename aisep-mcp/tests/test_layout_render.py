"""ADR-032 P3 S2: drawing a declared view with its layout file (design P3 §3.2, §4.2; exits ③⑤⑥ of the renderer side).

Expected values come from the SVG (data-box, path d), from the stored file the test itself wrote, or from hand-worked
geometry, never from aisep/layout.py: a member set is what the plain (no layout) drawing of the same view shows.
Rendering needs elkjs (CI installs it)."""
import hashlib, os, random, re, subprocess, sys
from xml.etree import ElementTree

import pytest

from aisep import diagram, diagram_c4, layout, server as S, tools as T
from conftest import ROOT, commit_all

PY = sys.executable
P = "https://aisep.example/model/procurement/"
CONTAINERS = P + "view-procurement-platform-containers"
USAGE = P + "view-quote-approval-app-usage"
CREL = "models/procurement/views/procurement-platform-containers.layout.json"
UREL = "models/procurement/views/quote-approval-app-usage.layout.json"
X = "https://x.example/"


def cfg(repo):
    return T.Config(allow_roots=(str(repo.parent),), repo=str(repo))


def render(repo, view, **kw):
    r = S.call(cfg(repo), "model_render_view", {"view": view, **kw})
    assert not r.is_error, r.structured_content
    return r.structured_content


def put(repo, rel, data):
    path = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def layout_bytes(view, nodes):
    """A normalised file written by hand from the format description (not with layout.dumps)."""
    lines = [f'    "{k}": {{"h": {h}, "w": {w}, "x": {x}, "y": {y}}}' for k, (x, y, w, h) in sorted(nodes.items())]
    body = ('  "nodes": {\n' + ",\n".join(lines) + "\n  },\n") if lines else '  "nodes": {},\n'
    return f'{{\n  "format": "aisep-layout/1",\n{body}  "view": "{view}"\n}}\n'.encode("ascii")


def boxes(svg, kind=None):
    """{iri: (x, y, w, h)} of every shape with a data-box, from the SVG text; kind filters on data-kind."""
    out = {}
    for el in ElementTree.fromstring(svg).iter():
        if el.get("data-box") and (kind is None or el.get("data-kind") == kind):
            out[el.get("data-iri")] = tuple(float(v) for v in el.get("data-box").split())
    return out


def drawn_order(svg):
    return re.findall(r'data-kind="element" data-iri="([^"]*)"', svg)


def inter(a, b):
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return w > 0 and h > 0


def inside(inner, outer):
    return outer[0] <= inner[0] and outer[1] <= inner[1] and inner[0] + inner[2] <= outer[0] + outer[2] \
        and inner[1] + inner[3] <= outer[1] + outer[3]


def assert_in_view_box(svg):
    """Every box lies inside the viewBox (a member outside it is drawn but cannot be seen)."""
    x, y, w, h = map(float, ElementTree.fromstring(svg).get("viewBox").split())
    for k, b in boxes(svg).items():
        assert inside(b, (x, y, w, h)), k


def rule_names(warnings):
    return {m.group(1) for w in warnings if (m := re.match(r"\[([a-z-]+)\]", w))}


# ---------------------------------------------------------------- no layout: the drawing of before

def test_without_a_layout_file_the_result_says_auto_and_origin(repo):
    for view, origin in ((USAGE, {"x": 20, "y": 84}), (CONTAINERS, {"x": 20, "y": 72})):  # MARGIN, MARGIN + 46 + 18 | + 52
        r = render(repo, view)
        assert r["layout"] == {"path": layout.path_for_view(view), "etag": "absent", "source": "auto"}
        assert r["origin"] == origin
        assert not rule_names(r["warnings"])


def test_projections_have_origin_but_no_layout(repo):
    r = S.call(cfg(repo), "model_render_view", {"viewpoint": "LayeredViewpoint", "model": "procurement"}).structured_content
    assert r["origin"] == {"x": 20, "y": 84} and "layout" not in r


def test_invalid_file_is_ignored_with_a_warning_and_its_etag(repo):
    plain = render(repo, CONTAINERS)
    raw = b'{"format": "aisep-layout/1", "nodes": {}, "view": "x:y"'  # not JSON
    put(repo, CREL, raw)
    r = render(repo, CONTAINERS)
    assert r["svg"] == plain["svg"]
    assert r["layout"] == {"path": CREL, "etag": hashlib.sha256(raw).hexdigest(), "source": "invalid"}
    assert any("布局文件无效" in w and "[layout-json]" in w for w in r["warnings"])
    put(repo, CREL, layout_bytes(USAGE, {}))  # valid file, but for another view
    r = render(repo, CONTAINERS)
    assert r["layout"]["source"] == "invalid" and r["svg"] == plain["svg"]
    assert any("[layout-view]" in w for w in r["warnings"])


@pytest.mark.parametrize("raw", [b"[" * 100000, b'{"format":' * 50000], ids=["arrays", "objects"])
def test_deeply_nested_file_is_invalid_not_a_crash(repo, raw):
    plain = render(repo, CONTAINERS)
    put(repo, CREL, raw)
    r = render(repo, CONTAINERS)
    assert r["svg"] == plain["svg"]
    assert r["layout"] == {"path": CREL, "etag": hashlib.sha256(raw).hexdigest(), "source": "invalid"}
    assert any("[layout-json]" in w for w in r["warnings"])


@pytest.mark.parametrize("mode", ["workspace", "ref"])
def test_symlinked_layout_is_not_followed(repo, mode):
    plain = render(repo, CONTAINERS)
    secret = layout_bytes(CONTAINERS, {P + "quotationWebApp": (9000, 9000, 0, 0)})
    put(repo, "models/procurement/secret.json", secret)
    os.symlink("../secret.json", os.path.join(repo, CREL))
    kw = {}
    if mode == "ref":
        commit_all(repo, "symlink")
        kw = {"ref": "main"}
    r = render(repo, CONTAINERS, **kw)
    assert r["layout"] == {"path": CREL, "etag": "unsafe", "source": "invalid"}
    assert r["svg"] == plain["svg"] and "9000" not in str(r["warnings"])


# ---------------------------------------------------------------- stored boxes: hits - origin == stored

@pytest.mark.parametrize("mode", ["workspace", "ref"])
def test_hits_minus_origin_are_the_stored_boxes(repo, mode):
    """Every member stored at a hand-picked place, ArchiMate and C4. The ArchiMate one stores x = 0, inside the band
    label column (64 + 18), so the drawing is shifted and origin absorbs it."""
    auto = {v: boxes(render(repo, v)["svg"], "element") for v in (USAGE, CONTAINERS)}
    assert len(auto[USAGE]) >= 2 and len(auto[CONTAINERS]) >= 2
    want = {USAGE: {k: (i * 200, 100 * (i % 3), 168, 54) for i, k in enumerate(sorted(auto[USAGE]))},
            CONTAINERS: {k: (16 + 260 * i, 0, 200, 86) for i, k in enumerate(sorted(auto[CONTAINERS]))}}
    put(repo, UREL, layout_bytes(USAGE, want[USAGE]))
    put(repo, CREL, layout_bytes(CONTAINERS, want[CONTAINERS]))
    kw = {}
    if mode == "ref":
        commit_all(repo, "layouts")
        kw = {"ref": "main"}
    for view, rel in ((USAGE, UREL), (CONTAINERS, CREL)):
        r = render(repo, view, **kw)
        with open(os.path.join(repo, rel), "rb") as f:
            assert r["layout"] == {"path": rel, "etag": hashlib.sha256(f.read()).hexdigest(), "source": "file"}
        hits = {h["iri"]: h for h in r["hits"] if h["kind"] == "element"}
        o = r["origin"]
        assert set(hits) == set(want[view])
        for k, (x, y, w, h) in want[view].items():
            assert (hits[k]["x"] - o["x"], hits[k]["y"] - o["y"]) == (x, y), k
            assert (hits[k]["width"], hits[k]["height"]) == (max(w, auto[view][k][2]), max(h, auto[view][k][3]))
        assert_in_view_box(r["svg"])
    u = render(repo, USAGE, **kw)
    assert u["origin"] == {"x": 20 + 82, "y": 84}  # shifted right by LABEL_W + BAND_PAD
    assert min(h["x"] for h in u["hits"]) >= 20 + 82  # no box over the band label column
    c = render(repo, CONTAINERS, **kw)
    assert all(h["x"] >= 20 and h["y"] >= 72 for h in c["hits"])  # the boundary is not above the title block


def test_ref_reads_the_commit_not_the_workspace(repo):
    k = sorted(boxes(render(repo, CONTAINERS)["svg"], "element"))[0]
    put(repo, UREL, layout_bytes(USAGE, {}))  # in the workspace only
    assert render(repo, USAGE, ref="main")["layout"] == {"path": UREL, "etag": "absent", "source": "auto"}
    committed, edited = (layout_bytes(CONTAINERS, {k: (x, y, 0, 0)}) for x, y in ((100, 40), (700, 300)))
    put(repo, CREL, committed)
    commit_all(repo, "layouts")
    put(repo, CREL, edited)
    for kw, raw, at in (({"ref": "main"}, committed, (100, 40)), ({}, edited, (700, 300))):
        r = render(repo, CONTAINERS, **kw)
        assert r["layout"]["etag"] == hashlib.sha256(raw).hexdigest()
        h = next(h for h in r["hits"] if h["iri"] == k)
        assert (h["x"] - r["origin"]["x"], h["y"] - r["origin"]["y"]) == at


def test_natural_boxes_are_the_drawn_sizes(repo):
    """layout.natural_boxes (what the gate and the write tool clamp to) equals the renderers' sizes, per member."""
    with T.loaded(cfg(repo)) as (ctx, _):
        for view in (USAGE, CONTAINERS):
            sc = layout.scene(ctx, view)
            hits = boxes(render(repo, view)["svg"], "element")
            assert set(sc["natural"]) == set(hits)
            for k, (w, h) in sc["natural"].items():
                assert (w, h) == (hits[k][2], hits[k][3]), k


def test_w_zero_cannot_hide_a_member(repo):
    auto = boxes(render(repo, CONTAINERS)["svg"], "element")
    put(repo, CREL, layout_bytes(CONTAINERS, {k: (16 + 300 * i, 0, 0, 0) for i, k in enumerate(sorted(auto))}))
    hits = boxes(render(repo, CONTAINERS)["svg"], "element")
    for k in auto:
        assert hits[k][2] >= auto[k][2] and hits[k][3] >= auto[k][3]


def test_container_key_is_ignored_and_boundary_still_holds_its_children(repo):
    auto = render(repo, CONTAINERS)
    leaves = boxes(auto["svg"], "element")
    bnd = boxes(auto["svg"], "boundary")
    assert bnd
    nodes = {k: (16 + 300 * i, 0, 200, 86) for i, k in enumerate(sorted(leaves))}
    nodes.update({k: (5000, 5000, 10, 10) for k in bnd})
    put(repo, CREL, layout_bytes(CONTAINERS, nodes))
    r = render(repo, CONTAINERS)
    assert "layout-container-key" in rule_names(r["warnings"])
    hits = {h["iri"]: h for h in r["hits"]}
    parent = dict(re.findall(r'data-iri="([^"]*)" data-type="[^"]*" data-parent="([^"]*)"', r["svg"]))
    for k in leaves:
        if parent[k]:
            b, c = hits[k], hits[parent[k]]
            assert inside((b["x"], b["y"], b["width"], b["height"]), (c["x"], c["y"], c["width"], c["height"]))
            assert c["x"] < 1000  # the stored 5000 was not used


def test_mcp_and_cli_are_byte_identical_with_a_layout(repo, tmp_path):
    """The CLI of the fixture repo (its ROOT is the repo, so it reads the repo's layout file) and model_render_view."""
    os.symlink(os.path.join(ROOT, "tools", "elk", "node_modules"), os.path.join(repo, "tools", "elk", "node_modules"))
    auto = boxes(render(repo, CONTAINERS)["svg"], "element")
    put(repo, CREL, layout_bytes(CONTAINERS, {sorted(auto)[0]: (400, 30, 200, 86)}))  # the other member auto-placed
    put(repo, UREL, layout_bytes(USAGE, {}))  # every member auto-placed
    for view, stem in ((CONTAINERS, "c"), (USAGE, "u")):
        out = tmp_path / f"{stem}.svg"
        p = subprocess.run([PY, os.path.join(repo, "tools", "aisep.py"), "diagram", "--view", view, "-o", str(out)],
                           cwd=repo, capture_output=True, text=True, timeout=600)
        assert p.returncode == 0, p.stdout + p.stderr
        r = render(repo, view)
        assert r["layout"]["source"] == "file"
        assert r["svg"].encode() == out.read_bytes()
        assert "[layout-incomplete]" in p.stdout and "layout-incomplete" in rule_names(r["warnings"])
        assert render(repo, view)["svg"] == r["svg"]  # deterministic


def test_auto_placed_members_are_drawn_and_listed(repo):
    """T3-3 (renderer side): a layout with one member missing still draws every member of the plain drawing, the
    missing one clear of the stored ones."""
    auto = boxes(render(repo, USAGE)["svg"], "element")
    keep = sorted(auto)[1:]
    put(repo, UREL, layout_bytes(USAGE, {k: (82 + 200 * (i % 3), 90 * (i // 3), 168, 54) for i, k in enumerate(keep)}))
    r = render(repo, USAGE)
    hits = boxes(r["svg"], "element")
    assert set(hits) == set(auto)
    missing = sorted(auto)[0]
    assert not any(inter(hits[missing], hits[k]) for k in keep)
    assert any(missing in w and "没有已存位置" in w for w in r["warnings"])
    rels = set(re.findall(r'data-kind="relationship" data-iri="([^"]*)"', render(repo, USAGE)["svg"]))
    assert rels == set(re.findall(r'data-kind="relationship" data-iri="([^"]*)"', r["svg"]))


# ---------------------------------------------------------------- the renderers on hand-made scenes (T3-1, -1b, -6, -8, -9)

def c4box(name, kind, parent=None, compound=False, definition=""):
    return {"iri": X + name, "kind": kind, "label": name, "tech": "", "definition": definition,
            "parent": parent and X + parent, "compound": compound, "instances": ""}


def node(x, y, w, h):
    return {"x": x, "y": y, "w": w, "h": h}


def c4draw(bxs, edges, stored):
    meta = {}
    svg = diagram_c4.render("t", "s", {X + b["label"]: b for b in bxs}, edges, stored, meta)
    return svg, meta


def am(name, band="biz", typ="Role"):
    return {"iri": X + name, "type": typ, "label": name, "band": band, "definition": ""}


def amdraw(els, rels, stored):
    meta = {}
    return diagram.render("t", "s", els, rels, stored, meta), meta


def test_t3_1_two_boundaries_new_member_clear_of_the_other_boundary():
    """Boundary A holds a1 at (0, 0), boundary B holds b1 at (0, 200); A gets a tall new member a2. a2 must overlap no
    leaf and not enter B's box as derived from b1 (b1 padded: 16 left/right/bottom, 48 top)."""
    bxs = [c4box("A", "sys", compound=True), c4box("B", "sys", compound=True), c4box("a1", "cont", "A"),
           c4box("b1", "cont", "B"), c4box("a2", "cont", "A", definition="很长的说明文字" * 8)]
    svg, meta = c4draw(bxs, [], {X + "a1": node(0, 0, 160, 80), X + "b1": node(0, 200, 160, 80)})
    h, o = boxes(svg), meta["origin"]
    assert (h[X + "a1"][0] - o[0], h[X + "a1"][1] - o[1]) == (0, 0)
    assert (h[X + "b1"][0] - o[0], h[X + "b1"][1] - o[1]) == (0, 200)
    a2, b1 = h[X + "a2"], h[X + "b1"]
    assert a2[3] > 100  # tall, as the case needs
    assert not inter(a2, h[X + "a1"]) and not inter(a2, b1)
    assert not inter(a2, (b1[0] - 16, b1[1] - 48, b1[2] + 32, b1[3] + 64))
    for c, kids in (("A", ("a1", "a2")), ("B", ("b1",))):
        for k in kids:
            assert inside(h[X + k], h[X + c]), (c, k)
    rules = {r for r, _, _ in meta["warnings"]}
    assert "layout-incomplete" in rules
    assert inter(h[X + "A"], h[X + "B"]) and "layout-foreign-in-container" in rules  # A grew around a2, over B


def test_t3_1_new_boundary_counts_its_padding():
    """A boundary whose only member is new: its outline (title band 48) must not land on a stored leaf below the
    reference either (the first ELK probe of the design missed the padding and put X on web)."""
    bxs = [c4box("S", "sys", compound=True), c4box("web", "cont", "S"), c4box("C", "sys", compound=True),
           c4box("x", "cont", "C"), c4box("u", "person")]
    svg, _ = c4draw(bxs, [], {X + "web": node(0, 0, 200, 86), X + "u": node(0, 300, 200, 86)})
    h = boxes(svg)
    for k in ("web", "u"):
        assert not inter(h[X + "C"], h[X + k]), k
    assert not inter(h[X + "C"], h[X + "S"])


def test_t3_1b_new_archimate_member_stays_in_its_layer():
    els = [am("b1"), am("b2"), am("t1", "tech", "Node"), am("bnew")]
    stored = {X + "b1": node(100, 0, 168, 54), X + "b2": node(300, 0, 168, 54), X + "t1": node(100, 200, 168, 54)}
    svg, meta = amdraw(els, [], stored)
    h = boxes(svg)
    biz = (h[X + "b1"][1], h[X + "b1"][1] + h[X + "b1"][3])
    new = h[X + "bnew"]
    assert new[1] < biz[1] and new[1] + new[3] > biz[0]  # y ranges meet
    assert new[1] < h[X + "t1"][1]  # not pushed below the technology layer
    assert not any(inter(new, h[X + k]) for k in ("b1", "b2", "t1"))


def test_t3_6_touching_boxes_hide_the_relationship():
    """A = (100, 0, 160, 80) right on top of B = (100, 80, 160, 80): the line between them has length 0. Its length
    is read from the SVG path; the renderer's warning must agree."""
    els = [am("a"), am("b")]
    rels = [{"iri": X + "r", "type": "Serving", "source": X + "a", "target": X + "b"}]
    svg, meta = amdraw(els, rels, {X + "a": node(100, 0, 160, 80), X + "b": node(100, 80, 160, 80)})
    d = re.search(r'data-kind="relationship"[^>]* d="M([^"]*)"', svg).group(1)
    pts = [tuple(float(v) for v in p.split(",")) for p in d.split(" L")]
    assert sum(abs(q[0] - p[0]) + abs(q[1] - p[1]) for p, q in zip(pts, pts[1:])) < 15
    assert "layout-relationship-hidden" in {r for r, _, _ in meta["warnings"]}


def test_t3_6_line_under_a_third_box_is_hidden_and_drawn_below_it():
    els = [am("a"), am("b"), am("c")]
    rels = [{"iri": X + "r", "type": "Serving", "source": X + "a", "target": X + "b"}]
    svg, meta = amdraw(els, rels, {X + "a": node(100, 0, 168, 54), X + "b": node(100, 100, 168, 54),
                                   X + "c": node(90, 40, 200, 80)})
    d = re.search(r'data-kind="relationship"[^>]* d="M([^"]*)"', svg).group(1)
    pts = [tuple(float(v) for v in p.split(",")) for p in d.split(" L")]
    c = boxes(svg)[X + "c"]
    for p, q in zip(pts, pts[1:]):  # every segment of the path lies within c's box
        assert all(c[0] <= x <= c[0] + c[2] and c[1] <= y <= c[1] + c[3] for x, y in (p, q))
    assert svg.index('data-kind="relationship"') < svg.index(f'data-iri="{X}c"')
    assert {"layout-relationship-hidden", "edge-crosses-node"} <= {r for r, _, _ in meta["warnings"]}


def test_lines_are_orthogonal_polylines_between_the_final_boxes():
    els = [am("a"), am("b")]
    rels = [{"iri": X + "r", "type": "Serving", "source": X + "a", "target": X + "b"}]
    svg, _ = amdraw(els, rels, {X + "a": node(100, 0, 168, 54), X + "b": node(300, 600, 168, 54)})
    h = boxes(svg)
    d = re.search(r'data-kind="relationship"[^>]* d="M([^"]*)"', svg).group(1)
    pts = [tuple(float(v) for v in p.split(",")) for p in d.split(" L")]
    assert all(p[0] == q[0] or p[1] == q[1] for p, q in zip(pts, pts[1:]))
    a, b = h[X + "a"], h[X + "b"]
    assert pts[0] == (a[0] + a[2] / 2, a[1] + a[3]) and pts[-1] == (b[0] + b[2] / 2, b[1])  # bottom middle -> top middle


def test_c4_label_sits_on_the_longest_segment():
    bxs = [c4box("p", "person"), c4box("s", "extsys")]
    edges = [{"iris": [X + "u"], "source": X + "p", "target": X + "s", "a": X + "p", "b": X + "s", "implied": False,
              "label": "调用", "tech": ""}]
    svg, _ = c4draw(bxs, edges, {X + "p": node(0, 0, 200, 86), X + "s": node(0, 400, 200, 86)})
    d = re.search(r'data-kind="relationship"[^>]* d="M([^"]*)"', svg).group(1)
    (x0, y0), (x1, y1) = [tuple(float(v) for v in p.split(",")) for p in d.split(" L")]
    m = re.search(r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)" rx="3" class="elab-bg"/>', svg)
    lx, ly, lw, lh = (float(v) for v in m.groups())
    assert abs(lx + lw / 2 - (x0 + x1) / 2) < 0.06 and abs(ly + lh / 2 - (y0 + y1) / 2) < 0.06


@pytest.mark.parametrize("places", [((0, 0), (0, 400)), ((0, 0), (500, 0)), ((0, 0), (300, 400)), ((300, 400), (0, 0))],
                         ids=["below", "right", "diagonal", "diagonal-up"])
def test_c4_labels_of_one_pair_of_ends_do_not_cover_each_other(places):
    """Three a->b and one b->a (their lines coincide): the label backgrounds in the SVG are pairwise disjoint, clear of
    the view title, and within the viewBox."""
    bxs = [c4box("a", "person"), c4box("b", "extsys")]
    edges = [{"iris": [X + i], "source": X + s, "target": X + t, "a": X + s, "b": X + t, "implied": False,
              "label": "调用" + i, "tech": "HTTP"} for i, s, t in (("u1", "a", "b"), ("u2", "a", "b"), ("u3", "b", "a"),
                                                                   ("u4", "a", "b"))]
    svg, _ = c4draw(bxs, edges, {X + n: node(*p, 200, 86) for n, p in zip("ab", places)})
    rs = [tuple(float(v) for v in m) for m in
          re.findall(r'<rect x="([-\d.]+)" y="([-\d.]+)" width="([\d.]+)" height="([\d.]+)" rx="3" class="elab-bg"/>', svg)]
    assert len(rs) == 4
    assert not any(inter(r, s) for i, r in enumerate(rs) for s in rs[:i])
    _, _, w, h = map(float, ElementTree.fromstring(svg).get("viewBox").split())
    assert all(inside(r, (0, 20 + 52, w, h - 20 - 52)) for r in rs)


def test_t3_8_reserved_zones():
    """ArchiMate x = 0 would sit on the band label column; C4 y = 0 would put the boundary title over the view title.
    Both shift the drawing, origin absorbs it."""
    svg, meta = amdraw([am("a")], [], {X + "a": node(0, 0, 168, 54)})
    a = boxes(svg)[X + "a"]
    assert a[0] >= 20 + 64 + 18 and (a[0] - meta["origin"][0], a[1] - meta["origin"][1]) == (0, 0)
    svg, meta = c4draw([c4box("S", "sys", compound=True), c4box("w", "cont", "S")], [], {X + "w": node(0, 0, 200, 86)})
    h = boxes(svg)
    assert h[X + "S"][0] >= 20 and h[X + "S"][1] >= 20 + 52
    assert (h[X + "w"][0] - meta["origin"][0], h[X + "w"][1] - meta["origin"][1]) == (0, 0)


@pytest.mark.parametrize("small, big", [("a-small", "z-big"), ("z-small", "a-big")])
def test_t3_9_a_box_inside_a_bigger_one_is_drawn_after_it(small, big):
    svg, meta = amdraw([am(small), am(big)], [], {X + small: node(150, 20, 168, 54), X + big: node(100, 0, 400, 200)})
    assert drawn_order(svg) == [X + big, X + small]
    assert "layout-overlap" in {r for r, _, _ in meta["warnings"]}


def test_c4_touching_boxes_with_a_labelled_relationship_still_draw():
    """The line between boxes stacked edge to edge is a single point: drawn, reported as hidden, no crash."""
    bxs = [c4box("p", "person"), c4box("s", "extsys")]
    edges = [{"iris": [X + "u"], "source": X + "p", "target": X + "s", "a": X + "p", "b": X + "s", "implied": False,
              "label": "调用", "tech": "HTTP"}]
    svg, meta = c4draw(bxs, edges, {X + "p": node(0, 0, 200, 86), X + "s": node(0, 86, 200, 86)})
    assert set(boxes(svg, "element")) == {X + "p", X + "s"} and 'data-iri="https://x.example/u"' in svg
    assert "layout-relationship-hidden" in {r for r, _, _ in meta["warnings"]}


def test_c4_order_of_nested_boundaries_and_missing_everywhere():
    """System S > container W > components (none stored), a stored sibling container, a second system. Deep nesting:
    the new outline of W (and what it holds) touches nothing but its own ancestors."""
    bxs = [c4box("S", "sys", compound=True), c4box("W", "cont", "S", compound=True), c4box("c1", "comp", "W"),
           c4box("c2", "comp", "W"), c4box("db", "db", "S"), c4box("T", "sys", compound=True), c4box("t1", "cont", "T"),
           c4box("t2", "cont", "T"), c4box("u", "person")]
    edges = [{"iris": [X + "e"], "source": X + "c1", "target": X + "c2", "a": X + "c1", "b": X + "c2",
              "implied": False, "label": "", "tech": ""}]
    svg, meta = c4draw(bxs, edges, {X + "db": node(40, 60, 200, 94), X + "t1": node(40, 300, 200, 86)})
    h = boxes(svg)
    assert set(h) == {X + b["label"] for b in bxs}
    leaf = [X + n for n in ("c1", "c2", "db", "t1", "t2", "u")]
    assert not any(inter(h[a], h[b]) for a in leaf for b in leaf if a < b)
    for k, p in (("c1", "W"), ("c2", "W"), ("W", "S"), ("db", "S"), ("t1", "T"), ("t2", "T")):
        assert inside(h[X + k], h[X + p]), (k, p)
    assert not inter(h[X + "W"], h[X + "db"]) and not inter(h[X + "W"], h[X + "T"])


@pytest.mark.parametrize("seed", range(40))
def test_random_c4_layouts_keep_the_placement_guarantees(seed):
    """§4.2 step 3 on random trees, no ELK: every leaf gets a box; stored leaves are exactly where stored (plus the
    shift) and at least the natural size; an automatically placed leaf overlaps no other leaf and does not enter the
    padded box (own calculation) of a boundary with stored children that does not hold it; nothing is in the reserved zone."""
    rnd = random.Random(seed)
    cs = [f"C{i}" for i in range(rnd.randint(1, 5))]
    parent = {c: (rnd.choice(cs[:i]) if i and rnd.random() < .6 else None) for i, c in enumerate(cs)}
    leaves = [f"l{i}" for i in range(rnd.randint(2, 12))]
    parent.update({n: rnd.choice(cs + [None]) for n in leaves})
    auto, y = {}, 0
    for n in leaves:  # an overlap-free stand-in for ELK's drawing, with fractions
        auto[n] = (rnd.randint(0, 3) * 250 + 1 / 3, y, 200, rnd.choice([86, 101.4, 121.1])); y += 130.7
    stored = {n: node(rnd.randint(0, 900), rnd.randint(0, 900), rnd.choice([0, 200, 350]), rnd.choice([0, 86, 200]))
              for n in leaves if rnd.random() < .5}
    r = layout.compose("c4", auto, stored, [], parent=parent, containers=set(cs), container_min={})
    b, (sx, sy) = r["boxes"], r["shift"]
    assert set(b) == set(leaves) and type(sx) is int and type(sy) is int  # origin is whole units
    for n, s in stored.items():
        assert b[n] == (s["x"] + sx, s["y"] + sy, max(s["w"], auto[n][2]), max(s["h"], auto[n][3]))

    def holders(n):
        out = []
        while parent[n] is not None:
            n = parent[n]; out.append(n)
        return out

    def outline(c):  # padded box of c from stored leaves only, children first
        rs = [b[n] for n in stored if parent[n] == c] + [o for k in cs if parent[k] == c and (o := outline(k))]
        if not rs:
            return None
        x0, y0 = min(q[0] for q in rs) - 16, min(q[1] for q in rs) - 48
        return (x0, y0, max(q[0] + q[2] for q in rs) + 16 - x0, max(q[1] + q[3] for q in rs) + 16 - y0)
    for n in set(leaves) - set(stored):
        assert b[n][2:] == auto[n][2:]
        assert not any(inter(b[n], b[m]) for m in leaves if m != n), n
        for c in cs:
            if c not in holders(n) and (o := outline(c)):
                assert not inter(b[n], o), (n, c)
    assert all(q[0] >= -1e-6 and q[1] >= -1e-6 for q in [*b.values(), *r["containers"].values()])
    for n in leaves:
        assert parent[n] is None or inside(b[n], r["containers"][parent[n]])


@pytest.mark.parametrize("seed", range(20))
def test_random_archimate_layouts_keep_the_placement_guarantees(seed):
    rnd = random.Random(seed)
    bands, names = ["biz", "app", "tech"], [f"n{i}" for i in range(rnd.randint(2, 14))]
    band = {n: rnd.choice(bands) for n in names}
    auto = {n: (82 + 196 * i, 100 * bands.index(band[n]), 168, 54) for i, n in enumerate(names)}
    stored = {n: node(rnd.randint(0, 700), rnd.randint(0, 700), 0, 0) for n in names if rnd.random() < .5}
    r = layout.compose("archimate", auto, stored, [], band=band, bands=bands, reserve=(82, 0))
    b, (sx, sy) = r["boxes"], r["shift"]
    assert set(b) == set(names) and min(q[0] for q in b.values()) >= 82
    for n in names:
        if n in stored:
            assert b[n] == (stored[n]["x"] + sx, stored[n]["y"] + sy, 168, 54)
        else:
            assert not any(inter(b[n], b[m]) for m in names if m != n)


@pytest.mark.parametrize("shape", ["empty", "one", "half", "same", "orphans", "random"])
def test_any_layout_draws_exactly_the_members(repo, shape):
    """T3-3: elements and relationships drawn are those the sources put in the view (own SPARQL), whatever is stored."""
    def q(sparql):
        res = T.model_query(cfg(repo), sparql=sparql)
        return {row[res["variables"][0]]["value"] for row in res["rows"]}
    members = q(f"SELECT ?x WHERE {{ ?x arch:inView <{USAGE}> FILTER NOT EXISTS {{ ?x arch:source ?s }} }}")
    vals = " ".join(f"<{m}>" for m in members)
    rels = q(f"SELECT ?r WHERE {{ ?r arch:source ?s ; arch:target ?t VALUES ?s {{ {vals} }} VALUES ?t {{ {vals} }} "
             f"FILTER(?s != ?t) }}")
    assert len(members) >= 2 and rels
    ks, rnd = sorted(members), random.Random(7)
    nodes = {"empty": {}, "one": {ks[0]: (300, 40, 168, 54)},
             "half": {k: (82 + 220 * i, 0, 168, 54) for i, k in enumerate(ks[::2])},
             "same": {k: (100, 100, 168, 54) for k in ks},
             "orphans": {"https://x.example/gone": (20000, 20000, 1, 1)},
             "random": {k: (rnd.randint(0, 2000), rnd.randint(0, 2000), rnd.randint(0, 300), rnd.randint(0, 300)) for k in ks}}
    put(repo, UREL, layout_bytes(USAGE, nodes[shape]))
    r = render(repo, USAGE)
    h = boxes(r["svg"], "element")
    assert r["layout"]["source"] == "file" and set(h) == members
    assert set(re.findall(r'data-kind="relationship" data-iri="([^"]*)"', r["svg"])) == rels
    assert all(b[2] >= 168 and b[3] >= 54 for b in h.values())
    assert_in_view_box(r["svg"])
    assert ("layout-orphan" in rule_names(r["warnings"])) == (shape == "orphans")
    if shape == "orphans":  # the orphan's far box does not stretch the drawing
        assert max(b[0] for b in h.values()) < 5000


def test_same_layout_same_bytes():
    els = [am("a"), am("b"), am("c")]
    rels = [{"iri": X + "r", "type": "Serving", "source": X + "a", "target": X + "c"}]
    stored = {X + "a": node(100, 0, 168, 54)}
    assert amdraw(els, rels, stored)[0] == amdraw(els, rels, stored)[0]

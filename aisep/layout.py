"""View layout files `aisep-layout/1` (ADR-032 points 6-9, P3; docs/metamodel-spec.md §4): an optional overlay that
stores where the leaf members of one declared ArchiMate / C4 view are drawn. Never part of the RDF model.

- `path_for_view` / `view_for_path`: `models/<slug>/views/<stem>.layout.json` <-> `{model base}view-<stem>`
- `parse` (bytes -> object, the strict reader) / `validate` (object -> object) / `dumps` (object -> the ONE normal form)
- `natural_boxes`: the size a renderer gives each node from its wrapped label (stored sizes are clamped up to it)
- `route` / `visible_length`: the orthogonal polyline drawn between two boxes when a layout is used, and how much of it
  no leaf box covers
- `derive_containers`: C4 boundary boxes are never stored; they are the padded bounding box of their children
- `geometry`: the geometry warnings of §4.2 step 9 on final boxes (gate, renderers and the write tool share it)
- `check`: the gate's layout checks (rules `layout-*`, layer L1)

Pure Python: nothing here runs ELK or node.
"""
import json, re

from aisep import core

FORMAT = "aisep-layout/1"
SUFFIX = ".layout.json"
MAX_COORD, MAX_SIZE, MAX_NODES, MAX_IRI = 20000, 4000, 2000, 512
# Thresholds of §4.2 steps 7 and 9, calibrated in S0 on the two procurement views (each auto layout is at least 3x
# away from every threshold; the numbers are in the PR of P3 S0+S1). MIN_EDGE_VISIBLE is 15, not the design's initial
# 16: the shortest auto edge is a straight line between two ArchiMate layers, ELK's layer spacing of 46 units.
MIN_EDGE_VISIBLE = 15   # graph units of a relationship's polyline no leaf box covers
OCCLUDED_RATIO = 0.5    # intersection / smaller box area
SPARSE_GAP = 1200       # rectangle distance from a leaf to its nearest other leaf
SPARSE_RATIO = 40       # bounding-box area / sum of leaf areas
LAYER = "L1"

IRI_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:[^\s<>\"{}|\\^`\x00-\x1f\x7f\ud800-\udfff]+\Z")
STEM_RE = re.compile(r"[a-z][a-z0-9-]*")
PATH_RE = re.compile(r"^models/([^/]+)/views/([^/]+)\.layout\.json\Z")
NODE_KEYS = ("h", "w", "x", "y")
TOP_KEYS = ("format", "nodes", "view")
LIMIT = {"x": MAX_COORD, "y": MAX_COORD, "w": MAX_SIZE, "h": MAX_SIZE}


class LayoutError(ValueError):
    """A layout file or object that is not `aisep-layout/1`. rule: `layout-json` (not UTF-8 JSON as required) or
    `layout-format` (valid JSON, wrong shape). The message names a position or a field, never the file's bytes."""

    def __init__(self, rule, message):
        super().__init__(message)
        self.rule = rule


# ---------------------------------------------------------------- paths

def path_for_view(view):
    """`{MODEL_BASE}<slug>/view-<stem>` -> `models/<slug>/views/<stem>.layout.json`. ValueError when the view IRI is
    not of that shape (another base, a slug outside the model-name rule, a local name not `view-<lowercase stem>`)."""
    if not isinstance(view, str) or not view.startswith(core.MODEL_BASE):
        raise ValueError("view IRI is not under the model base")
    slug, sep, name = view[len(core.MODEL_BASE):].partition("/")
    if not sep or not core.MODEL_SLUG_RE.fullmatch(slug) or not name.startswith("view-") \
            or not STEM_RE.fullmatch(name[len("view-"):]):
        raise ValueError("view IRI is not {model base}<slug>/view-<stem> with a lowercase [a-z][a-z0-9-]* stem")
    return f"models/{slug}/views/{name[len('view-'):]}{SUFFIX}"


def view_for_path(rel):
    """Inverse of path_for_view; ValueError for any other path."""
    m = PATH_RE.match(rel)
    if not m or not core.MODEL_SLUG_RE.fullmatch(m.group(1)) or not STEM_RE.fullmatch(m.group(2)):
        raise ValueError("not models/<slug>/views/<lowercase stem>.layout.json")
    return f"{core.MODEL_BASE}{m.group(1)}/view-{m.group(2)}"


# ---------------------------------------------------------------- reading, checking, writing the format

def _no_float(s):
    raise LayoutError("layout-format", "numbers must be JSON integer literals (no fraction, no exponent)")


def _no_constant(s):
    raise LayoutError("layout-json", "NaN and Infinity are not JSON")


def _pairs(pairs):
    seen = set()
    for k, _ in pairs:
        if k in seen:
            raise LayoutError("layout-json", "duplicate key in an object")
        seen.add(k)
    return dict(pairs)


def _iri_ok(s):
    return isinstance(s, str) and len(s) <= MAX_IRI and bool(IRI_RE.match(s))


def validate(obj):
    """obj when it is an `aisep-layout/1` object, else LayoutError('layout-format'). Checks the shape only, not
    whether the view exists or the keys are members."""
    fmt = lambda m: LayoutError("layout-format", m)
    if not isinstance(obj, dict) or sorted(obj) != list(TOP_KEYS):
        raise fmt('the top level must be an object with exactly the keys "format", "nodes", "view"')
    if obj["format"] != FORMAT:
        raise fmt(f'"format" must be "{FORMAT}"')
    if not _iri_ok(obj["view"]):
        raise fmt('"view" must be an absolute IRI of at most 512 characters')
    nodes = obj["nodes"]
    if not isinstance(nodes, dict):
        raise fmt('"nodes" must be an object')
    if len(nodes) > MAX_NODES:
        raise fmt(f'"nodes" has more than {MAX_NODES} entries')
    for i, (k, rec) in enumerate(sorted(nodes.items()), 1):
        if not _iri_ok(k):
            raise fmt(f"node key #{i} (in code point order) is not an absolute IRI of at most 512 characters")
        if not isinstance(rec, dict) or sorted(rec) != list(NODE_KEYS):
            raise fmt(f'node <{k}> must be an object with exactly the keys "x", "y", "w", "h"')
        for f in ("x", "y", "w", "h"):
            v = rec[f]
            if type(v) is not int:  # bool is an int subclass; floats never get here from parse
                raise fmt(f'node <{k}>: "{f}" must be an integer')
            if not 0 <= v <= LIMIT[f]:
                raise fmt(f'node <{k}>: "{f}" must be between 0 and {LIMIT[f]}')
    return obj


def parse(data):
    """bytes of a layout file -> the layout object; LayoutError otherwise. Strict where json.loads is lenient: UTF-8
    without BOM, no NaN/Infinity, no duplicate keys, integers only (no 1.0, no 1e2, no true for 1)."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("parse takes bytes")
    if data.startswith(b"\xef\xbb\xbf"):
        raise LayoutError("layout-json", "the file starts with a UTF-8 byte order mark")
    try:
        text = bytes(data).decode("utf-8")
    except UnicodeDecodeError as e:
        raise LayoutError("layout-json", f"not UTF-8 (byte offset {e.start})") from None
    try:
        obj = json.loads(text, object_pairs_hook=_pairs, parse_float=_no_float, parse_constant=_no_constant)
    except json.JSONDecodeError as e:
        raise LayoutError("layout-json", f"not JSON: {e.msg} at line {e.lineno} column {e.colno}") from None
    except ValueError as e:  # e.g. an integer literal longer than Python's int string limit
        if isinstance(e, LayoutError):
            raise
        raise LayoutError("layout-format", "an integer literal is too long") from None
    return validate(obj)


def dumps(obj):
    """The normal form (bytes, ASCII): keys in code point order at every level; two-space indent, one node per line
    (`{"h": .., "w": .., "x": .., "y": ..}`), no trailing comma, one final newline; non-ASCII as lowercase \\uXXXX
    (surrogate pairs above the BMP); empty nodes as `"nodes": {},`."""
    validate(obj)
    s = lambda v: json.dumps(v, ensure_ascii=True)
    out = ["{", f'  "format": {s(obj["format"])},']
    nodes = obj["nodes"]
    if nodes:
        out.append('  "nodes": {')
        keys = sorted(nodes)
        for i, k in enumerate(keys):
            r = nodes[k]
            out.append(f'    {s(k)}: {{"h": {r["h"]}, "w": {r["w"]}, "x": {r["x"]}, "y": {r["y"]}}}'
                       + ("," if i < len(keys) - 1 else ""))
        out.append("  },")
    else:
        out.append('  "nodes": {},')
    out += [f'  "view": {s(obj["view"])}', "}"]
    return ("\n".join(out) + "\n").encode("ascii")


# ---------------------------------------------------------------- what a view draws, and natural sizes

def scene(ctx, view):
    """The members of a declared view as the renderers select them (diagram.select / diagram_c4.select):
    {notation, leaves: {id: label-ish record}, containers: set, parent: {id: parent id or None}, band: {id: band},
    edges: [(key, source id, target id)], natural: {id: (w, h)}, container_min: {id: (w, h)}}.
    Raises ValueError when the view is not a drawable ArchiMate / C4 declared view."""
    from aisep import diagram, diagram_c4  # renderers import this module's siblings; keep the import local
    model = view[:len(core.MODEL_BASE)] + view[len(core.MODEL_BASE):].split("/", 1)[0] + "/"
    vps = sorted(v for (v,) in ctx.rows(f"SELECT ?v WHERE {{ <{view}> arch:viewConformsToViewpoint ?v }}"))
    if vps and vps[0].startswith(diagram_c4.C4VP):
        _, _, boxes, edges, _, _ = diagram_c4.select(ctx, vps[0], None, view=view)
        leaves = {i: b for i, b in boxes.items() if not b["compound"]}
        containers = {i for i, b in boxes.items() if b["compound"]}
        return {"notation": "c4", "leaves": leaves, "containers": containers,
                "parent": {i: b["parent"] for i, b in boxes.items()}, "band": {},
                "edges": [(" ".join(e["iris"]), e["a"], e["b"]) for e in edges],
                "natural": natural_boxes("c4", boxes), "container_min": _c4_container_min(boxes)}
    if vps and not vps[0].startswith(diagram.AM4VP):
        raise ValueError("not an ArchiMate or C4 view")
    _, _, elements, rels, _ = diagram.select(ctx, model, view=view)
    leaves = {e["iri"]: e for e in elements}
    return {"notation": "archimate", "leaves": leaves, "containers": set(), "parent": {i: None for i in leaves},
            "band": {e["iri"]: e["band"] for e in elements},
            "edges": [(r["iri"], r["source"], r["target"]) for r in rels],
            "natural": natural_boxes("archimate", elements), "container_min": {}}


def natural_boxes(notation, items):
    """{leaf id: (w, h)}: the size the renderer gives each leaf from its wrapped label (diagram.layout,
    diagram_c4.layout). archimate: items = diagram.select's elements; c4: items = diagram_c4.select's boxes."""
    from aisep import diagram, diagram_c4
    if notation == "archimate":
        return {e["iri"]: (diagram.NODE_W, max(54, 22 + 16 * len(diagram.wrap(e["label"], diagram.NODE_W - 48, 12))))
                for e in items}
    out = {}
    for i, b in items.items():
        if b["compound"]:
            continue
        lh = sum(px * 1.38 for _, _, px in diagram_c4._lines(b))
        out[i] = (diagram_c4.NODE_W, round(max(86, lh + 28 + (8 if b["kind"] == "db" else 0)), 1))
    return out


C4_PAD = {"top": 48, "left": 16, "bottom": 16, "right": 16}  # diagram_c4.BOX_PADDING


def _c4_container_min(boxes):
    from aisep import diagram_c4
    out = {}
    for i, b in boxes.items():
        if b["compound"]:
            h, s = diagram_c4._box_title(b)
            out[i] = (max(diagram_c4.NODE_W, diagram_c4.tw(h, 13) + 32, diagram_c4.tw(s, 11) + 32), 90)
    return out


def derive_containers(boxes, parent, containers, minimum):
    """{container id: (x, y, w, h)} for every container with at least one placed descendant: the bounding box of its
    children's boxes (nested containers first) plus the C4 padding, at least `minimum` in size. Containers are never
    stored (§4.2 step 4)."""
    kids = {}
    for i, p in parent.items():
        if p is not None:
            kids.setdefault(p, []).append(i)

    def depth(i):
        n, seen = 0, set()
        while parent.get(i) is not None and i not in seen:
            seen.add(i); i, n = parent[i], n + 1
        return n
    out = {}
    for c in sorted(containers, key=lambda c: (-depth(c), c)):
        rs = [boxes[k] if k in boxes else out[k] for k in kids.get(c, []) if k in boxes or k in out]
        if not rs:
            continue
        x0, y0 = min(r[0] for r in rs) - C4_PAD["left"], min(r[1] for r in rs) - C4_PAD["top"]
        x1 = max(r[0] + r[2] for r in rs) + C4_PAD["right"]
        y1 = max(r[1] + r[3] for r in rs) + C4_PAD["bottom"]
        mw, mh = minimum.get(c, (0, 0))
        out[c] = (x0, y0, max(x1 - x0, mw), max(y1 - y0, mh))
    return out


# ---------------------------------------------------------------- edges

def route(a, b):
    """The orthogonal polyline drawn from box a to box b when a layout is used (Q3: not obstacle-avoiding). From the
    middle of the side of a facing b to the middle of the side of b facing a, with one middle segment: vertical
    first when the centres are at least as far apart vertically as horizontally, else horizontal first."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    acx, acy, bcx, bcy = ax + aw / 2, ay + ah / 2, bx + bw / 2, by + bh / 2
    if abs(bcy - acy) >= abs(bcx - acx):
        down = bcy >= acy
        s, e = (acx, ay + ah if down else ay), (bcx, by if down else by + bh)
        m = (s[1] + e[1]) / 2
        pts = [s, (s[0], m), (e[0], m), e]
    else:
        right = bcx >= acx
        s, e = (ax + aw if right else ax, acy), (bx if right else bx + bw, bcy)
        m = (s[0] + e[0]) / 2
        pts = [s, (m, s[1]), (m, e[1]), e]
    out = []
    for p in pts:  # drop repeated points and bends that are not bends (both neighbours on one axis line)
        if out and out[-1] == p:
            continue
        if len(out) >= 2 and (out[-2][0] == out[-1][0] == p[0] or out[-2][1] == out[-1][1] == p[1]):
            out[-1] = p
        else:
            out.append(p)
    return out


def _seg_inside(p, q, r):
    """Length of the axis-parallel segment p-q strictly inside the interior of rectangle r, as an interval (lo, hi)
    along the segment's axis, or None."""
    x, y, w, h = r
    if p[0] == q[0]:  # vertical
        if not x < p[0] < x + w:
            return None
        lo, hi = max(min(p[1], q[1]), y), min(max(p[1], q[1]), y + h)
    else:
        if not y < p[1] < y + h:
            return None
        lo, hi = max(min(p[0], q[0]), x), min(max(p[0], q[0]), x + w)
    return (lo, hi) if hi > lo else None


def visible_length(pts, rects):
    """Length of the polyline pts not covered by the interior of any of rects (leaves are drawn over edges)."""
    total = 0.0
    for p, q in zip(pts, pts[1:]):
        length = abs(q[0] - p[0]) + abs(q[1] - p[1])
        cover = sorted(iv for r in rects if (iv := _seg_inside(p, q, r)))
        covered, end = 0.0, None
        for lo, hi in cover:
            if end is None or lo > end:
                covered += hi - lo; end = hi
            elif hi > end:
                covered += hi - end; end = hi
        total += length - covered
    return total


# ---------------------------------------------------------------- geometry warnings (§4.2 step 9)

def _area(r):
    return r[2] * r[3]


def _inter(a, b):
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0


def _gap(a, b):
    dx = max(0, max(a[0], b[0]) - min(a[0] + a[2], b[0] + b[2]))
    dy = max(0, max(a[1], b[1]) - min(a[1] + a[3], b[1] + b[3]))
    return (dx * dx + dy * dy) ** 0.5


def _ancestors(i, parent):
    out, seen = [], {i}
    while parent.get(i) is not None and parent[i] not in seen:
        i = parent[i]; out.append(i); seen.add(i)
    return out


def geometry(boxes, edges, band=None, parent=None, containers=None):
    """Geometry warnings on final boxes: [(rule, focus, message)], in a fixed order.
    boxes: {leaf id: (x, y, w, h)}; edges: [(key, source id, target id)] (only those with both ends in boxes count);
    band: {leaf id: ArchiMate band}; parent: {id: parent id}; containers: {container id: derived (x, y, w, h)}."""
    band, parent, containers = band or {}, parent or {}, containers or {}
    out, ids = [], sorted(boxes)
    for k, a in enumerate(ids):
        for b in ids[k + 1:]:
            area = _inter(boxes[a], boxes[b])
            if area:
                out.append(("layout-overlap", a, f"<{a}> and <{b}> overlap"))
                if area >= OCCLUDED_RATIO * min(_area(boxes[a]), _area(boxes[b])):
                    small, big = (a, b) if (_area(boxes[a]), a) <= (_area(boxes[b]), b) else (b, a)
                    out.append(("layout-occluded", small, f"<{small}> is at least half covered by <{big}>"))
    for key, s, t in edges:
        if s not in boxes or t not in boxes:
            continue
        pts = route(boxes[s], boxes[t])
        if visible_length(pts, list(boxes.values())) < MIN_EDGE_VISIBLE:
            out.append(("layout-relationship-hidden", key.split(" ")[0],
                        f"relationship <{key}> from <{s}> to <{t}> has less than {MIN_EDGE_VISIBLE} visible units"))
        for n in ids:
            if n not in (s, t) and any(_seg_inside(p, q, boxes[n]) for p, q in zip(pts, pts[1:])):
                out.append(("edge-crosses-node", key.split(" ")[0], f"relationship <{key}> is drawn across <{n}>"))
    if len(ids) >= 2:
        for a in ids:
            near = min(_gap(boxes[a], boxes[b]) for b in ids if b != a)
            if near > SPARSE_GAP:
                out.append(("layout-sparse", a, f"<{a}> is {round(near)} units from the nearest other box "
                                                f"(more than {SPARSE_GAP})"))
        x0, y0 = min(r[0] for r in boxes.values()), min(r[1] for r in boxes.values())
        x1, y1 = max(r[0] + r[2] for r in boxes.values()), max(r[1] + r[3] for r in boxes.values())
        leaf_area = sum(_area(r) for r in boxes.values())
        if leaf_area and (x1 - x0) * (y1 - y0) > SPARSE_RATIO * leaf_area:
            out.append(("layout-sparse", None, f"the drawing's bounding box is more than {SPARSE_RATIO} times the "
                                               f"area of its boxes"))
    spans = {}
    for i in ids:
        if i in band:
            r = boxes[i]
            lo, hi = spans.get(band[i], (r[1], r[1] + r[3]))
            spans[band[i]] = (min(lo, r[1]), max(hi, r[1] + r[3]))
    bands = sorted(spans)
    for k, a in enumerate(bands):
        for b in bands[k + 1:]:
            if spans[a][0] < spans[b][1] and spans[b][0] < spans[a][1]:
                out.append(("layer-band-overlap", None, f"the vertical extents of layers {a} and {b} overlap"))
    cids = sorted(containers)
    for i in ids:
        anc = set(_ancestors(i, parent))
        for c in cids:
            if c not in anc and _inter(boxes[i], containers[c]):
                out.append(("layout-foreign-in-container", i, f"<{i}> is drawn inside <{c}>, which does not contain it"))
    for k, a in enumerate(cids):
        for b in cids[k + 1:]:
            if a not in _ancestors(b, parent) and b not in _ancestors(a, parent) and _inter(containers[a], containers[b]):
                out.append(("layout-foreign-in-container", a, f"boundaries <{a}> and <{b}> overlap"))
    return out


def effective(stored, natural):
    """Stored boxes with w/h clamped up to the natural size (§4.2 step 2): a stored size can grow a box, never hide it."""
    out = {}
    for i, r in stored.items():
        nw, nh = natural.get(i, (0, 0))
        out[i] = (r["x"], r["y"], max(r["w"], nw), max(r["h"], nh))
    return out


# ---------------------------------------------------------------- gate (§5)

def check(ctx, files, model_ok=True):
    """Add the layout findings of `files` (gitio.layout_files) to ctx, layer L1, every message starting with
    `[<rule>] <path>: `. Violations: the file is not a regular 100644 file, not `aisep-layout/1`, or its `view` is not
    the IRI its path names. Warnings (never FAIL: merges of layout-only branches must not turn main red): the view is
    gone, keys that are not leaf members, the file is not in normal form, members without a stored box, and the geometry
    warnings on the stored boxes. model_ok=False (an L0 failure) runs only the file checks."""
    def add(sev, rule, path, msg, focus=None):
        ctx.add(sev, LAYER, f"[{rule}] {path}: {msg}", focus=focus, rule=rule, file=path)

    for e in files:
        path, mode, data = e["path"], e["mode"], e["data"]
        try:
            expect = view_for_path(path)
        except ValueError:
            add("Violation", "layout-view", path, "a layout file must be models/<slug>/views/<stem>.layout.json with a "
                                                  "lowercase [a-z][a-z0-9-]* stem, for the view {model}view-<stem>")
            continue
        if mode != "100644" or data is None:
            add("Violation", "layout-file-mode", path, f"not a regular 100644 file (mode {mode}); not read")
            continue
        try:
            obj = parse(data)
        except LayoutError as err:
            add("Violation", err.rule, path, str(err))
            continue
        if obj["view"] != expect:
            add("Violation", "layout-view", path, f'"view" must be <{expect}>, the view this path names')
            continue
        if dumps(obj) != bytes(data):
            add("Warning", "layout-unnormalized", path, "not in normal form (key order, indentation or spacing); "
                                                        "view_set_layout writes it normalised", focus=expect)
        if model_ok:
            _check_view(ctx, add, path, obj)


def _check_view(ctx, add, path, obj):
    view = obj["view"]
    model = view[:len(core.MODEL_BASE)] + view[len(core.MODEL_BASE):].split("/", 1)[0] + "/"
    is_view = bool(ctx.rows(f"SELECT ?t WHERE {{ <{view}> arch:inModel <{model}> }} LIMIT 1")) and ctx.is_a(view, core.ARCH + "Diagram")
    if not is_view:
        add("Warning", "layout-orphan-file", path, f"<{view}> is not an arch:Diagram of {model}; the file is unused")
        return
    try:
        sc = scene(ctx, view)
    except ValueError:
        add("Warning", "layout-notation-unsupported", path,
            f"<{view}> is not a declared ArchiMate or C4 view the renderers can lay out; the file is unused", focus=view)
        return
    stored = obj["nodes"]
    rel_iris = {i for key, _, _ in sc["edges"] for i in key.split(" ")}
    for k in sorted(stored):
        if k in sc["containers"]:
            add("Warning", "layout-container-key", path, f"<{k}> is a boundary: its box is derived from its children, "
                                                        f"the stored one is ignored", focus=k)
        elif k in rel_iris:
            add("Warning", "layout-orphan", path, f"<{k}> is a relationship of the view: it is drawn between its ends "
                                                  f"and has no box of its own; ignored", focus=k)
        elif k not in sc["leaves"]:
            add("Warning", "layout-orphan", path, f"<{k}> is not a member of the view; ignored", focus=k)
    missing = sorted(set(sc["leaves"]) - set(stored))
    if missing:
        add("Warning", "layout-incomplete", path, f"{len(missing)} member(s) have no stored box and are placed "
                                                  f"automatically: " + ", ".join(f"<{m}>" for m in missing[:5])
            + (" ..." if len(missing) > 5 else ""), focus=view)
    boxes = effective({k: v for k, v in stored.items() if k in sc["leaves"]}, sc["natural"])
    derived = derive_containers(boxes, sc["parent"], sc["containers"], sc["container_min"])
    for rule, focus, msg in geometry(boxes, sc["edges"], sc["band"], sc["parent"], derived):
        add("Warning", rule, path, msg, focus=focus or view)

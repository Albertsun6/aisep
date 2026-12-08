"""ADR-032 P3 S1: the gate's layout checks (design P3 §5) through both entry points — MCP model_gate (workspace and ref
mode) and the CLI `gate` — plus T5 (a layout file adds nothing to the model graph).

Violations FAIL the gate (not UTF-8 JSON, not the format, `view` not the IRI the path names, not a regular 100644
file); orphans, unnormalised files, missing members and geometry are Warnings and the gate PASSes."""
import contextlib, errno, os, shutil

import pytest

from aisep import gitio, server as S, tools as T
from conftest import ROOT, commit_all, git, run_cli

CFG = T.Config()
P = "https://aisep.example/model/procurement/"
CONTAINERS = P + "view-procurement-platform-containers"
USAGE = P + "view-quote-approval-app-usage"
CREL = "models/procurement/views/procurement-platform-containers.layout.json"
UREL = "models/procurement/views/quote-approval-app-usage.layout.json"
GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "layout")


def golden(name):
    with open(os.path.join(GOLDEN, name), "rb") as f:
        return f.read()


def put(repo, rel, data):
    path = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def layout_bytes(view, nodes):
    """A normalised file written out by hand from the format description (not with layout.dumps)."""
    lines = [f'    "{k}": {{"h": {h}, "w": {w}, "x": {x}, "y": {y}}}' for k, (x, y, w, h) in sorted(nodes.items())]
    body = ('  "nodes": {\n' + ",\n".join(lines) + "\n  },\n") if lines else '  "nodes": {},\n'
    return f'{{\n  "format": "aisep-layout/1",\n{body}  "view": "{view}"\n}}\n'.encode("ascii")


# the auto layout of quote-approval-app-usage, in graph coordinates (SVG hit minus origin (20, 84)), rounded
USAGE_AUTO = {P + "reqTwoLevelApproval": (377, 0, 168, 54), P + "quotation": (180, 100, 168, 54),
              P + "procurementManager": (279, 200, 168, 54), P + "quoteApprovalAppRole": (82, 200, 168, 54),
              P + "quoteManagementService": (476, 200, 168, 54), P + "quoteApproval": (279, 300, 168, 54),
              P + "procurementSystem": (82, 400, 168, 54)}


def layout_findings(g):
    return [f for f in g["findings"] if f["rule"] and (f["rule"].startswith("layout-")
                                                       or f["rule"] in ("edge-crosses-node", "layer-band-overlap"))]


def rules(g, sev=None):
    return sorted(f["rule"] for f in layout_findings(g) if sev is None or f["severity"] == sev)


def gate_both(repo):
    """(workspace model_gate, ref model_gate on a commit of the same tree, CLI gate output)."""
    ws = T.model_gate(CFG, repo=str(repo))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "--no-verify", "-m", "layout")
    ref = T.model_gate(CFG, repo=str(repo), ref="HEAD")
    rc, out, _ = run_cli(repo, "gate")
    return ws, ref, (rc, out)


def test_no_layout_files_no_layout_findings(repo):
    g = T.model_gate(CFG, repo=str(repo))
    assert g["result"] == "PASS" and layout_findings(g) == []


def test_complete_normalised_layout_has_zero_layout_findings(repo):
    """Q1 premise: a full, normalised layout with nothing misleading has no layout Violation or Warning."""
    put(repo, CREL, golden("containers.json"))
    ws, ref, (rc, out) = gate_both(repo)
    for g in (ws, ref):
        assert g["result"] == "PASS" and layout_findings(g) == [], layout_findings(g)
    assert rc == 0 and "[layout-" not in out


def test_auto_positions_of_usage_view_only_cross_nodes(repo):
    """Saving the auto layout's positions keeps everything but ELK's obstacle-avoiding routes: the straight-through
    orthogonal polylines (Q3) cross three boxes, which the gate reports as edge-crosses-node Warnings."""
    put(repo, UREL, layout_bytes(USAGE, USAGE_AUTO))
    g = T.model_gate(CFG, repo=str(repo))
    assert g["result"] == "PASS"
    assert set(rules(g)) == {"edge-crosses-node"}, layout_findings(g)


@pytest.mark.parametrize("raw,rule", [
    (b'{"format": "aisep-layout/1", "nodes": {}, "view": "x:y"', "layout-json"),
    (b"\xef\xbb\xbf" + layout_bytes(CONTAINERS, {}), "layout-json"),
    (layout_bytes(CONTAINERS, {P + "quotationWebApp": (0, 0, 0, 0)}).replace(b'"x": 0', b'"x": NaN'), "layout-json"),
    (layout_bytes(CONTAINERS, {P + "quotationWebApp": (0, 0, 0, 0)}).replace(b'"x": 0', b'"x": 1e999'), "layout-format"),
    (layout_bytes(CONTAINERS, {P + "quotationWebApp": (0, 0, 0, 0)}).replace(b'"x": 0', b'"x": 0, "x": 1'), "layout-json"),
    (layout_bytes(CONTAINERS, {P + "quotationWebApp": (0, 0, 0, 0)}).replace(b'"x": 0', b'"x": true'), "layout-format"),
    (layout_bytes(CONTAINERS, {P + "quotationWebApp": (0, 0, 0, 0)}).replace(b'"x": 0', b'"x": 1.0'), "layout-format"),
    (layout_bytes(CONTAINERS, {P + "quotationWebApp": (0, 0, 0, 0)}).replace(b'"x": 0', b'"x": 0, "z": 1'), "layout-format"),
    (layout_bytes(CONTAINERS, {P + "quotationWebApp": (0, 0, 0, 0)}).replace(b'"x": 0', b'"x": 20001'), "layout-format"),
    (layout_bytes(CONTAINERS, {"quotation WebApp": (0, 0, 0, 0)}), "layout-format"),
    (layout_bytes(CONTAINERS, {"quotationWebApp": (0, 0, 0, 0)}), "layout-format"),
    (layout_bytes(CONTAINERS, {}).replace(b"aisep-layout/1", b"aisep-layout/9"), "layout-format"),
    (layout_bytes(USAGE, {}), "layout-view"),
    (layout_bytes(P + "procurement-platform-containers", {}), "layout-view"),
])
def test_schema_negatives_are_violations_in_both_entry_points(repo, raw, rule):
    put(repo, CREL, raw)
    ws, ref, (rc, out) = gate_both(repo)
    for g in (ws, ref):
        assert g["result"] == "FAIL"
        assert rules(g, "Violation") == [rule], layout_findings(g)
        assert [f["file"] for f in layout_findings(g)] == [CREL]
    assert rc == 1 and f"[Violation] L1 [{rule}] {CREL}: " in out


@pytest.mark.parametrize("rel", ["models/procurement/views/Upper.layout.json",
                                 "models/procurement/views/a_b.layout.json"])
def test_path_without_a_view_shape_is_a_violation(repo, rel):
    put(repo, rel, layout_bytes(CONTAINERS, {}))
    ws, ref, (rc, out) = gate_both(repo)
    for g in (ws, ref):
        assert g["result"] == "FAIL" and rules(g) == ["layout-view"]
    assert rc == 1


def test_symlink_is_a_violation_and_never_read(repo, tmp_path):
    """Workspace (lstat) and ref (ls-tree mode 120000) both refuse without following the link. The link is relative
    and stays inside the tree; links that leave it: test_ref_symlinks.py."""
    put(repo, "models/procurement/secret.txt", "TOP-SECRET-CONTENT\n")
    os.symlink("../secret.txt", os.path.join(repo, CREL))
    ws, ref, (rc, out) = gate_both(repo)
    for g in (ws, ref):
        assert g["result"] == "FAIL" and rules(g) == ["layout-file-mode"], layout_findings(g)
        assert "TOP-SECRET" not in str(g)
    assert rc == 1 and "[layout-file-mode]" in out and "TOP-SECRET" not in out


def test_absolute_symlink_is_a_violation_in_the_workspace(repo, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET-CONTENT\n")
    os.symlink(str(secret), os.path.join(repo, CREL))
    g = T.model_gate(CFG, repo=str(repo))
    assert g["result"] == "FAIL" and rules(g) == ["layout-file-mode"] and "TOP-SECRET" not in str(g)


def test_symlinked_views_directory_is_not_followed(repo, tmp_path):
    """models/procurement/views -> elsewhere: lstat on the file sees a regular file; read_file refuses the link."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "procurement-platform-containers.layout.json").write_bytes(layout_bytes(CONTAINERS, {}))
    os.rename(os.path.join(repo, "models/procurement/views"), str(tmp_path / "views-moved"))
    shutil.copytree(str(tmp_path / "views-moved"), str(outside), dirs_exist_ok=True)
    os.symlink(str(outside), os.path.join(repo, "models/procurement/views"))
    g = T.model_gate(CFG, repo=str(repo))
    # git does not list paths behind a symlinked directory, so nothing is read through it
    assert all(f["file"] is None or not f["file"].endswith(".layout.json") or f["rule"] == "layout-file-mode"
               for f in g["findings"])


def test_executable_file_is_a_violation(repo):
    put(repo, CREL, golden("containers.json"))
    os.chmod(os.path.join(repo, CREL), 0o755)
    ws, ref, (rc, _) = gate_both(repo)
    for g in (ws, ref):
        assert g["result"] == "FAIL" and rules(g) == ["layout-file-mode"]


def test_t4_unnormalised_is_a_warning_and_normal_form_clears_it(repo):
    put(repo, CREL, golden("containers-shuffled.input.json"))
    ws, ref, (rc, out) = gate_both(repo)
    for g in (ws, ref):
        assert g["result"] == "PASS" and rules(g) == ["layout-unnormalized"]
    assert rc == 0 and f"[Warning] L1 [layout-unnormalized] {CREL}: " in out
    put(repo, CREL, golden("containers.json"))  # what the write tool writes for this object (T4)
    g = T.model_gate(CFG, repo=str(repo))
    assert g["result"] == "PASS" and layout_findings(g) == []


def test_orphan_key_container_key_and_incomplete_are_warnings(repo):
    nodes = {P + "procurementManagerUser": (16, 0, 200, 86), P + "procurementPlatform": (0, 0, 300, 300),
             P + "noSuchElement": (500, 0, 10, 10)}
    put(repo, CREL, layout_bytes(CONTAINERS, nodes))
    ws, ref, (rc, out) = gate_both(repo)
    for g in (ws, ref):
        assert g["result"] == "PASS"
        assert rules(g) == ["layout-container-key", "layout-incomplete", "layout-orphan"], layout_findings(g)
        focus = {f["rule"]: f["focus"] for f in layout_findings(g)}
        assert focus == {"layout-container-key": P + "procurementPlatform", "layout-orphan": P + "noSuchElement",
                         "layout-incomplete": CONTAINERS}
    assert rc == 0


def test_a_relationship_key_is_an_orphan_warning_that_says_it_is_a_relationship(repo):
    rel = P + "rel-procurementSystem-assigned-quoteApprovalAppRole"
    put(repo, UREL, layout_bytes(USAGE, {**USAGE_AUTO, rel: (0, 0, 10, 10)}))
    ws, ref, (rc, _) = gate_both(repo)
    for g in (ws, ref):
        assert g["result"] == "PASS"
        orphan = [f for f in layout_findings(g) if f["rule"] == "layout-orphan"]
        assert [f["focus"] for f in orphan] == [rel] and "is a relationship of the view" in orphan[0]["message"]
    assert rc == 0


def test_layout_of_a_removed_view_is_an_orphan_file_warning(repo):
    put(repo, "models/procurement/views/gone.layout.json", layout_bytes(P + "view-gone", {P + "quotation": (0, 0, 1, 1)}))
    ws, ref, (rc, _) = gate_both(repo)
    for g in (ws, ref):
        assert g["result"] == "PASS" and rules(g) == ["layout-orphan-file"]
    assert rc == 0


def test_geometry_problems_are_warnings_and_gate_passes(repo):
    """T3-5 / T3-6 / T3-7 / layer band on the stored boxes: a 99% cover, two stacked boxes with a relationship,
    a far box, a business element dragged into the application band."""
    nodes = dict(USAGE_AUTO)
    nodes[P + "quoteApproval"] = (281, 201, 168, 54)          # 99%+ over procurementManager, and into its band
    nodes[P + "procurementSystem"] = (504, 400, 0, 0)          # w = h = 0 clamps up to (168, 54): not hidden
    put(repo, UREL, layout_bytes(USAGE, nodes))
    ws, ref, _ = gate_both(repo)
    for g in (ws, ref):
        assert g["result"] == "PASS"
        assert {"layout-overlap", "layout-occluded"} <= set(rules(g, "Warning")), layout_findings(g)
        assert rules(g, "Violation") == []
    nodes = dict(USAGE_AUTO)
    nodes[P + "procurementSystem"] = (20000, 20000, 168, 54)
    put(repo, UREL, layout_bytes(USAGE, nodes))
    g = T.model_gate(CFG, repo=str(repo))
    assert g["result"] == "PASS" and "layout-sparse" in rules(g)


def test_model_filter_applies_to_layout_files(repo):
    put(repo, CREL, b"not json")
    assert T.model_gate(CFG, repo=str(repo), model="procurement")["result"] == "FAIL"
    os.makedirs(os.path.join(repo, "models/other/views"))
    put(repo, "models/other/x.ttl", "")
    g = T.model_gate(CFG, repo=str(repo), model="other")
    assert layout_findings(g) == []


@pytest.mark.parametrize("rel,raw,want,clean", [
    (CREL, b"not json", [("Violation", "layout-json")], [("Violation", "layout-json")]),
    (CREL, golden("containers-shuffled.input.json"), [("Warning", "layout-unnormalized")],
     [("Warning", "layout-unnormalized")]),
    (CREL, layout_bytes(CONTAINERS, {P + "procurementPlatform": (0, 0, 300, 300), P + "noSuchElement": (500, 0, 10, 10)}),
     [], [("Warning", "layout-container-key"), ("Warning", "layout-incomplete"), ("Warning", "layout-orphan")]),
    (CREL, layout_bytes(USAGE, {}), [("Violation", "layout-view")], [("Violation", "layout-view")]),
    (CREL, layout_bytes(CONTAINERS, {}).replace(b"aisep-layout/1", b"aisep-layout/9"), [("Violation", "layout-format")],
     [("Violation", "layout-format")]),
    ("models/procurement/views/Upper.layout.json", layout_bytes(CONTAINERS, {}), [("Violation", "layout-view")],
     [("Violation", "layout-view")]),
    (CREL, None, [("Violation", "layout-file-mode")], [("Violation", "layout-file-mode")]),
], ids=["not-json", "unnormalised", "view-checks-only", "wrong-view", "bad-format", "bad-path", "symlink"])
def test_l0_failure_runs_the_file_checks_only(repo, rel, raw, want, clean):
    """A .ttl that cannot be parsed (L0): layout.check gets model_ok=False and still runs its file checks (path, mode,
    JSON, format, view IRI, normal form), so their findings count; the checks against the view (orphans, container keys,
    incomplete, geometry) are skipped. `clean` is the same file without the L0 failure. raw None: `rel` is a symlink."""
    if raw is None:
        os.symlink("../procurement.ttl", os.path.join(repo, rel))
    else:
        put(repo, rel, raw)
    g = T.model_gate(CFG, repo=str(repo))
    assert sorted((f["severity"], f["rule"]) for f in layout_findings(g)) == clean, layout_findings(g)
    put(repo, "models/procurement/legacy.ttl", "this is not turtle\n")
    ws, ref, (rc, out) = gate_both(repo)
    for g in (ws, ref):
        assert g["result"] == "FAIL" and [f["rule"] for f in g["findings"] if f["layer"] == "L0"] == [None]
        assert sorted((f["severity"], f["rule"]) for f in layout_findings(g)) == want, layout_findings(g)
        assert all(f["file"] == rel for f in layout_findings(g)), layout_findings(g)
    assert rc == 1 and sorted(line.split(f" {rel}:")[0] for line in out.splitlines() if "[layout-" in line) == [
        f"[{sev}] L1 [{rule}]" for sev, rule in want]


def test_ignored_layout_file_is_not_checked(repo):
    put(repo, CREL, b"not json")
    with open(os.path.join(repo, ".gitignore"), "a") as f:
        f.write("\n*.layout.json\n")
    g = T.model_gate(CFG, repo=str(repo))
    assert layout_findings(g) == []


def test_cli_gate_with_explicit_files_skips_layouts(repo):
    put(repo, CREL, b"not json")
    rc, out, _ = run_cli(repo, "gate", os.path.join(str(repo), "models/procurement/am4.ttl"))
    assert "[layout-" not in out


# ---------------------------------------------------------------- a workspace layout file that cannot be read or is gone
# gitio.layout_files: another OSError while lstat'ing or reading -> mode "unreadable" (gate layout-file-mode, render
# etag "unsafe", contents never used); FileNotFoundError there -> no file at all. Neither is INTERNAL / a traceback.
# The stored box at 9000 shows up in the drawing if the file were read anyway.

STORED = {P + "quotationWebApp": (9000, 9000, 0, 0)}
UNREADABLE = f"[layout-file-mode] {CREL}: cannot be read (mode unreadable); not read"


def render(repo):
    r = S.call(T.Config(allow_roots=(str(repo.parent),), repo=str(repo)), "model_render_view", {"view": CONTAINERS})
    assert not r.is_error, r.structured_content
    return r.structured_content


def cli_svg(repo, out):
    elk = os.path.join(repo, "tools", "elk", "node_modules")
    if not os.path.lexists(elk):  # the fixture repo is copied without it (test_layout_render.py does the same)
        os.symlink(os.path.join(ROOT, "tools", "elk", "node_modules"), elk)
    rc, stdout, err = run_cli(repo, "diagram", "--view", CONTAINERS, "-o", str(out))
    assert rc == 0 and "Traceback" not in err, (stdout, err)
    return stdout, out.read_bytes()


def gone_at(monkeypatch, repo, step, exc=None):
    """Make CREL disappear (exc None) or raise exc at `step` of layout_files' workspace branch: "lstat" (its own lstat,
    after the listing in gitio._workspace_files saw the file: the listing's lstat is left alone, injecting by path and
    caller, not by replacing lstat for everyone) or "read" (gitio.read_file)."""
    full = os.path.join(str(repo), CREL)
    if step == "lstat":
        lstat, listing, inside = os.lstat, gitio._workspace_files, []

        def fake_listing(*a, **kw):
            inside.append(True)
            try:
                return listing(*a, **kw)
            finally:
                inside.pop()

        def fake_lstat(p, *a, **kw):
            if p == full and not inside:
                if exc is not None:
                    raise exc
                with contextlib.suppress(FileNotFoundError):
                    os.remove(p)
            return lstat(p, *a, **kw)
        monkeypatch.setattr(gitio, "_workspace_files", fake_listing)
        monkeypatch.setattr(gitio.os, "lstat", fake_lstat)
    else:
        read = gitio.read_file

        def fake_read(root, rel):
            if rel == CREL:
                if exc is not None:
                    raise exc
                if os.path.lexists(full):
                    os.remove(full)
            return read(root, rel)
        monkeypatch.setattr(gitio, "read_file", fake_read)


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root reads a mode-000 file anyway")
def test_mode_000_layout_file_is_a_violation_not_internal(repo, tmp_path):
    plain, plain_cli = render(repo), cli_svg(repo, tmp_path / "plain.svg")[1]
    put(repo, CREL, layout_bytes(CONTAINERS, STORED))
    os.chmod(os.path.join(repo, CREL), 0)
    try:
        g = T.model_gate(CFG, repo=str(repo))
        r = render(repo)
        rc, out, err = run_cli(repo, "gate")
        dout, svg = cli_svg(repo, tmp_path / "c.svg")
    finally:
        os.chmod(os.path.join(repo, CREL), 0o644)
    assert g["result"] == "FAIL" and [f["message"] for f in layout_findings(g)] == [UNREADABLE]
    assert r["layout"] == {"path": CREL, "etag": "unsafe", "source": "invalid"} and r["svg"] == plain["svg"]
    assert f"布局文件无效，已忽略：[layout-file-mode] {CREL} 读不了（mode unreadable），没有读取" in r["warnings"]
    assert rc == 1 and f"[Violation] L1 {UNREADABLE}" in out.splitlines() and "Traceback" not in err
    assert svg == plain_cli and "9000" not in dout


# other broken layout files around CREL in path order (two before it, two after it): skipping the gone file must not
# drop the files after it from the list
AROUND = ["models/procurement/views/gone.layout.json", "models/procurement/views/other.layout.json", UREL,
          "models/procurement/views/v1.layout.json"]


@pytest.mark.parametrize("step", ["lstat", "read"])
def test_layout_file_gone_before_it_is_read_is_no_file(repo, monkeypatch, step):
    plain = render(repo)
    gone_at(monkeypatch, repo, step)
    put(repo, CREL, b"not json")  # a Violation (layout-json) if it were still read
    for rel in AROUND:
        put(repo, rel, b"not json")
    g = T.model_gate(CFG, repo=str(repo))
    assert os.path.basename(CREL) not in os.listdir(os.path.join(repo, os.path.dirname(CREL)))  # it was there
    assert sorted(AROUND + [CREL]) == AROUND[:2] + [CREL] + AROUND[2:]  # CREL is in the middle in path order
    assert g["result"] == "FAIL"
    assert [(f["severity"], f["rule"], f["file"]) for f in layout_findings(g)] == [
        ("Violation", "layout-json", rel) for rel in AROUND]
    put(repo, CREL, layout_bytes(CONTAINERS, STORED))
    r = render(repo)
    assert r["layout"] == {"path": CREL, "etag": "absent", "source": "auto"} and r["svg"] == plain["svg"]


@pytest.mark.parametrize("step", ["lstat", "read"])
@pytest.mark.parametrize("exc", [PermissionError(errno.EACCES, "denied"), OSError(errno.EIO, "I/O error")],
                         ids=["EACCES", "EIO"])
def test_layout_file_that_raises_another_oserror_is_a_violation(repo, monkeypatch, step, exc):
    plain = render(repo)
    put(repo, CREL, layout_bytes(CONTAINERS, STORED))
    gone_at(monkeypatch, repo, step, exc)
    g = T.model_gate(CFG, repo=str(repo))
    assert g["result"] == "FAIL" and [f["message"] for f in layout_findings(g)] == [UNREADABLE]
    r = render(repo)
    assert r["layout"] == {"path": CREL, "etag": "unsafe", "source": "invalid"} and r["svg"] == plain["svg"]


# ---------------------------------------------------------------- T5: a layout file is not part of the model graph

COUNT = "SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }"


def _count(repo, ref=None):
    r = T.model_query(CFG, COUNT, repo=str(repo), ref=ref)
    return r["rows"]


def test_t5_layout_file_adds_no_triples_workspace_and_ref(repo):
    before_ws, before_ref = _count(repo), _count(repo, "HEAD")
    put(repo, CREL, golden("containers.json"))
    put(repo, UREL, layout_bytes(USAGE, USAGE_AUTO))
    assert _count(repo) == before_ws
    commit_all(repo, "layouts")
    assert _count(repo, "HEAD") == before_ref
    assert git(repo, "ls-tree", "--name-only", "HEAD", "models/procurement/views/").count(".layout.json") == 2

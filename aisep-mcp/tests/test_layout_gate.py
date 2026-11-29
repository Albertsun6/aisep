"""ADR-032 P3 S1: the gate's layout checks (design P3 §5) through both entry points — MCP model_gate (workspace and ref
mode) and the CLI `gate` — plus T5 (a layout file adds nothing to the model graph).

Violations FAIL the gate (not UTF-8 JSON, not the format, `view` not the IRI the path names, not a regular 100644
file); orphans, unnormalised files, missing members and geometry are Warnings and the gate PASSes."""
import os, shutil

import pytest

from aisep import tools as T
from conftest import commit_all, git, run_cli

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
    and stays inside the tree: snapshot's tar filter refuses absolute links for every ref-mode tool already."""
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

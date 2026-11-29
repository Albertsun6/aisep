"""ADR-032 P3 exit ⑥ (design T6, T6b, T6c): a PR that only adds a view layout file does not disturb merge_check on a
model with approved content on main, and the merged result's gate PASSes. The control twin adds the same layout file
plus a relabel of the approved element and must be rejected (the scenario does see model changes). T6c: two branches
that each append a different node can only end in a Git conflict or a gate Violation, never in broken JSON that PASSes."""
import subprocess
from datetime import datetime, timezone

from fixtures.topology import M, Topo

from aisep import mergecheck, tools

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
MAIN = "refs/heads/main"
VIEW = M + "view-quote-approval-app-usage"
REL = "models/procurement/views/quote-approval-app-usage.layout.json"


def layout(*nodes):
    """Hand-written normal form; nodes: (local name, x, y) with the natural ArchiMate size 168 x 54."""
    lines = [f'    "{M}{n}": {{"h": 54, "w": 168, "x": {x}, "y": {y}}}' for n, x, y in sorted(nodes)]
    return '{\n  "format": "aisep-layout/1",\n  "nodes": {\n' + ",\n".join(lines) + \
        f'\n  }},\n  "view": "{VIEW}"\n}}\n'


def test_t6_layout_only_pr_passes_merge_check(template, tmp_path):
    t = Topo(template, tmp_path)
    t.checkout("main", new="feat/layout")
    t.write(REL, layout(("quotation", 181, 100), ("procurementManager", 280, 200)))
    head = t.commit_all("aisep: layout procurement/quote-approval-app-usage")
    problems = mergecheck.merge_check(str(t.root), head, MAIN, head_ref="feat/layout", now=NOW)
    assert problems == [], problems
    t.checkout("main")
    t.git("merge", "-q", "--no-ff", "-m", "merge layout", "feat/layout")
    g = tools.model_gate(tools.Config(), repo=str(t.root), ref="HEAD")
    assert g["result"] == "PASS"
    assert any(f["rule"] == "layout-incomplete" for f in g["findings"])  # it was read: the PASS is not vacuous


def test_t6b_control_layout_plus_relabel_of_approved_element_is_rejected(template, tmp_path):
    t = Topo(template, tmp_path)
    t.checkout("main", new="feat/layout-relabel")
    t.write(REL, layout(("quotation", 181, 100)))
    t.commit_all("layout")
    head = t.relabel("auditTrail", "审计轨迹V2")
    problems = mergecheck.merge_check(str(t.root), head, MAIN, head_ref="feat/layout-relabel", now=NOW)
    hits = [p for p in problems if p["reason"] == "unapproved-change-to-approved"]
    assert hits and M + "auditTrail" in {p.get("iri") for p in hits}, problems


def test_t6c_line_merge_of_two_appended_nodes_never_passes_broken(template, tmp_path):
    t = Topo(template, tmp_path)
    t.write(REL, layout(("quotation", 181, 100)))
    t.commit_all("base layout")
    t.checkout("main", new="a")
    t.write(REL, layout(("quotation", 181, 100), ("quoteApproval", 198, 300)))
    t.commit_all("a")
    t.checkout("main", new="b")
    t.write(REL, layout(("quotation", 181, 100), ("reqTwoLevelApproval", 82, 0)))
    t.commit_all("b")
    p = subprocess.run(["git", "-C", str(t.root), "-c", "commit.gpgsign=false", "merge", "-q", "--no-edit", "a"],
                       capture_output=True, text=True)
    if p.returncode != 0:  # the expected outcome: both appended after the same last line
        assert "CONFLICT" in p.stdout + p.stderr
        return
    g = tools.model_gate(tools.Config(), repo=str(t.root), ref="HEAD")
    layout_v = [f for f in g["findings"] if f["severity"] == "Violation" and (f["rule"] or "").startswith("layout-")]
    assert g["result"] == "FAIL" and layout_v or g["result"] == "PASS" and not layout_v
    if g["result"] == "PASS":
        from aisep import layout as L
        L.parse(open(t.path(REL), "rb").read())  # a PASS means the merged file is a valid layout

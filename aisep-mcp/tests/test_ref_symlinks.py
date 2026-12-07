"""Committed symlinks and ref-mode reads (docs/mcp-interface.md §3.3, §5.16): a link under models/, wherever it points,
is never followed and never turns the whole read into INTERNAL; the answer is the workspace one. Links that leave the
snapshot from modules/ or vendor/ are still refused, and so is every such link for mergecheck and the approval gate:
refused with PATH_OUTSIDE_ROOT ({file, reason: "link-outside-snapshot"}), never INTERNAL or a traceback."""
import dataclasses, errno, json, os, subprocess, sys, tarfile
from datetime import datetime, timezone

import jsonschema
import pytest

from conftest import commit_all, git
from fixtures.topology import M, Topo
from aisep import approval, gitio, mergecheck, server, tools, views
from aisep.errors import AisepError

CFG = tools.Config()
NOW = datetime(2026, 11, 20, 12, tzinfo=timezone.utc)
AM4 = "models/procurement/am4.ttl"
VIEW = M + "view-procurement-platform-containers"
LAYOUT = "models/procurement/views/procurement-platform-containers.layout.json"
SECRET = "@prefix x: <urn:outside#> .\nx:secret x:p x:o .\n"
KINDS = ["absolute", "relative-outside", "relative-inside"]


def target(repo, tmp_path, rel, kind):
    """Link text of `kind` for a link at repo/rel, to a readable Turtle file holding SECRET."""
    if kind == "relative-inside":
        (repo / "models/procurement/secret.txt").write_text(SECRET)
        return os.path.relpath(repo / "models/procurement/secret.txt", (repo / rel).parent)
    out = tmp_path / "outside"
    out.mkdir(exist_ok=True)
    (out / "secret.ttl").write_text(SECRET)
    return str(out / "secret.ttl") if kind == "absolute" else os.path.relpath(out / "secret.ttl", (repo / rel).parent)


def link(repo, tmp_path, rel, kind):
    text = target(repo, tmp_path, rel, kind)
    if os.path.lexists(repo / rel):
        os.remove(repo / rel)
    os.symlink(text, repo / rel)
    return text


def refused(file):
    """The refusal of a link that leaves the snapshot: what to expect of pytest.raises(AisepError)."""
    return {"code": "PATH_OUTSIDE_ROOT", "details": {"file": file, "reason": "link-outside-snapshot"}}


def as_raised(e):
    return {"code": e.value.code, "details": e.value.details}


def found(g):
    return sorted((f["layer"], f["severity"], f["rule"], f["file"], f["message"]) for f in g["findings"])


@pytest.mark.parametrize("kind", KINDS)
def test_model_file_link_reads_as_in_the_workspace(repo, tmp_path, kind):
    link(repo, tmp_path, "models/procurement/zlink.ttl", kind)
    ws = tools.model_gate(CFG, repo=str(repo))
    commit_all(repo, "link")
    ref = tools.model_gate(CFG, repo=str(repo), ref="HEAD")
    assert ref["result"] == "FAIL" and found(ref) == found(ws)
    assert [f["message"] for f in ref["findings"] if f["severity"] == "Violation"] == \
        ["cannot parse models/procurement/zlink.ttl: symlink"]
    assert "urn:outside" not in str(ref)


@pytest.mark.parametrize("kind", KINDS)
def test_layout_link_is_unsafe_and_a_violation(repo, tmp_path, kind):
    link(repo, tmp_path, LAYOUT, kind)
    ws = tools.model_gate(CFG, repo=str(repo))
    commit_all(repo, "link")
    assert [e for e in gitio.layout_files(str(repo), git(repo, "rev-parse", "HEAD")) if e["path"] == LAYOUT] == \
        [{"path": LAYOUT, "mode": "120000", "data": None}]
    ref = tools.model_gate(CFG, repo=str(repo), ref="HEAD")
    assert ref["result"] == "FAIL" and found(ref) == found(ws)
    assert [f["rule"] for f in ref["findings"] if f["severity"] == "Violation"] == ["layout-file-mode"]


@pytest.mark.parametrize("kind", KINDS)
def test_render_ref_answers_unsafe(repo, tmp_path, kind):
    plain = views.model_render_view(CFG, view=VIEW, repo=str(repo), ref="main")
    link(repo, tmp_path, LAYOUT, kind)
    commit_all(repo, "link")
    r = views.model_render_view(CFG, view=VIEW, repo=str(repo), ref="main")
    assert r["layout"] == {"path": LAYOUT, "etag": "unsafe", "source": "invalid"} and r["svg"] == plain["svg"]


def test_links_of_no_interest_do_not_block_the_read(repo, tmp_path):
    """A model directory and a non-model file that are links out of the repository: not model files in either mode."""
    ws0 = found(tools.model_gate(CFG, repo=str(repo)))
    (tmp_path / "outdir").mkdir()
    (tmp_path / "outdir/a.ttl").write_text(SECRET)
    os.symlink(tmp_path / "outdir", repo / "models/linkdir")
    os.symlink("../../../../../../../../etc/hosts", repo / "models/procurement/notes.md")
    ws = found(tools.model_gate(CFG, repo=str(repo)))
    commit_all(repo, "links")
    assert found(tools.model_gate(CFG, repo=str(repo), ref="HEAD")) == ws == ws0
    q = "SELECT ?o WHERE { <urn:outside#secret> ?p ?o }"
    assert tools.model_query(CFG, q, repo=str(repo), ref="HEAD")["rows"] == []


def test_models_itself_a_link(repo, tmp_path):
    os.rename(repo / "models", tmp_path / "elsewhere")
    os.symlink(tmp_path / "elsewhere", repo / "models")
    c = commit_all(repo, "models link")
    assert gitio.model_files(str(repo)) == []
    with gitio.snapshot(str(repo), c, inert_links=True) as (snap, files):
        assert files == [] and os.readlink(os.path.join(snap, "models")) == "models"


@pytest.mark.parametrize("kind", KINDS)
def test_snapshot_never_holds_a_usable_model_link(repo, tmp_path, kind):
    link(repo, tmp_path, "models/procurement/zlink.ttl", kind)
    c = commit_all(repo, "link")
    with gitio.snapshot(str(repo), c, inert_links=True) as (snap, files):
        p = os.path.join(snap, "models/procurement/zlink.ttl")
        assert "models/procurement/zlink.ttl" in files and os.readlink(p) == "zlink.ttl"
        with pytest.raises(OSError):  # ELOOP: not even a plain open gets through
            open(p, "rb")
        with pytest.raises(gitio.UnsafeFile, match="symlink"):
            gitio.read_file(snap, "models/procurement/zlink.ttl")
        with open(os.path.join(snap, AM4), "rb") as f:  # regular files are the committed bytes
            assert f.read() == (repo / AM4).read_bytes()
    assert not os.path.exists(snap)


# ---------------------------------------------------------------- what stays refused

def test_refusal_is_the_default(repo, tmp_path):
    link(repo, tmp_path, "models/procurement/notes.md", "absolute")
    c = commit_all(repo, "link")
    with pytest.raises(AisepError) as e:
        gitio.snapshot(str(repo), c).__enter__()
    assert as_raised(e) == refused("models/procurement/notes.md")


@pytest.mark.parametrize("zone", ["modules", "vendor"])
@pytest.mark.parametrize("kind", ["absolute", "relative-outside"])
def test_module_and_vendor_links_out_are_still_refused(repo, tmp_path, zone, kind):
    rel = f"{zone}/zlink.ttl"
    link(repo, tmp_path, rel, kind)
    c = commit_all(repo, "link")
    for read in (lambda: gitio.snapshot(str(repo), c, inert_links=True).__enter__(),
                 lambda: gitio.snapshot(str(repo), c).__enter__(),
                 lambda: tools.model_gate(CFG, repo=str(repo), ref="HEAD")):
        with pytest.raises(AisepError) as e:
            read()
        assert as_raised(e) == refused(rel)


ZONE_LINKS = [(zone, kind) for zone in ("modules", "vendor") for kind in ("absolute", "relative-outside")]


@pytest.mark.parametrize("tool,args", [
    ("model_check", {}), ("model_gate", {}), ("model_validate", {}), ("model_query", {"sparql": "ASK {}"}),
    ("model_render_view", {"view": VIEW}),
], ids=lambda x: x if isinstance(x, str) else "")
@pytest.mark.parametrize("zone,kind", ZONE_LINKS)
def test_read_tools_answer_path_outside_root_not_internal(repo, tmp_path, zone, kind, tool, args):
    """Through the MCP layer (server.call, what on_call_tool runs): a structured refusal naming the file."""
    link(repo, tmp_path, f"{zone}/zlink.ttl", kind)
    commit_all(repo, "link")
    cfg = tools.Config(allow_roots=(str(repo.parent),), repo=str(repo))
    r = server.call(cfg, tool, {**args, "ref": "HEAD"})
    jsonschema.validate(r.structured_content, server.TOOLS[tool][3])  # the code is in the tool's own enum
    assert r.is_error and r.structured_content["error"]["code"] == "PATH_OUTSIDE_ROOT", r.structured_content
    assert r.structured_content["error"]["details"] == refused(f"{zone}/zlink.ttl")["details"]
    assert "urn:outside" not in str(r.structured_content) and "服务器内部错误" not in r.content[0].text


@pytest.mark.parametrize("zone,kind", ZONE_LINKS)
def test_view_set_layout_answers_path_outside_root(repo, tmp_path, zone, kind):
    """The layout write reads its branch tip as a snapshot too: refused before anything is written."""
    git(repo, "switch", "-q", "-c", "feat")
    link(repo, tmp_path, f"{zone}/zlink.ttl", kind)
    tip = commit_all(repo, "link")
    cfg = tools.Config(allow_roots=(str(repo.parent),), repo=str(repo))
    run = {"pid": 0, "profile": "all", "transport": "test", "allowRoots": [], "repo": None}
    lay = {"view": VIEW, "format": "aisep-layout/1", "nodes": {}}
    r = server.logged_call(cfg, run, "view_set_layout", {"view": VIEW, "branch": "feat", "layout": lay, "ifMatch": "absent"})
    jsonschema.validate(r.structured_content, server.TOOLS["view_set_layout"][3])
    assert r.is_error and r.structured_content["error"]["code"] == "PATH_OUTSIDE_ROOT", r.structured_content
    assert r.structured_content["error"]["details"] == refused(f"{zone}/zlink.ttl")["details"]
    assert git(repo, "rev-parse", "feat") == tip and git(repo, "status", "--porcelain") == ""


def test_module_link_through_a_model_link_fails_closed(repo):
    """The literal target is inside the snapshot, but a link under models/ is on the way: the workspace follows both
    (here nothing loads the file); in ref mode the data filter cannot resolve the target and the whole read fails."""
    (repo / "models/procurement/real").mkdir()
    (repo / "models/procurement/real/s.txt").write_text(SECRET)
    os.symlink("real", repo / "models/procurement/d")
    os.symlink("../models/procurement/d/s.txt", repo / "modules/zz.ttl")
    assert tools.model_gate(CFG, repo=str(repo))["result"] == "PASS"
    commit_all(repo, "links")
    with pytest.raises(AisepError) as e:
        tools.model_gate(CFG, repo=str(repo), ref="HEAD")
    assert as_raised(e) == refused("modules/zz.ttl") and "models/ 里的链接" in e.value.message
    with gitio.snapshot(str(repo), git(repo, "rev-parse", "HEAD")) as (snap, _):  # strict: the models/ link keeps its target
        assert open(os.path.join(snap, "modules/zz.ttl")).read() == SECRET


def test_link_after_links_pointing_at_each_other_is_refused_as_a_loop(repo):
    """zloop-c points into zloop-a <-> zloop-b, all inside the snapshot and none under models/, and comes after both in
    tree order, so it cannot be resolved either: the same refusal, file is zloop-c (here not a link of the loop; usually
    so, see LOOP_EXCEPTIONS below), and the message names the loop rather than sending the reader to models/ alone. The
    loop alone, or a link sorting before it, is not refused (the data filter resolves with missing parts allowed; §3.3),
    unless its way also runs through another loop link sorting before it (LOOPS, LOOP_EXCEPTIONS below)."""
    for name, to in (("zloop-a", "zloop-b"), ("zloop-b", "zloop-a"), ("zloop-c", "zloop-a")):
        os.symlink(to, repo / "vendor" / name)
    commit_all(repo, "links")
    with pytest.raises(AisepError) as e:
        tools.model_gate(CFG, repo=str(repo), ref="HEAD")
    assert as_raised(e) == refused("vendor/zloop-c")
    assert "要经过成环的链接才到目标的链接（models/ 里的链接在快照里都指向自己；或排在它前面、指向自己或互相指向的链接）" in e.value.message


def member(name, type_, linkname="", mode=0o644):
    m = tarfile.TarInfo(name)
    m.type, m.linkname, m.mode = type_, linkname, mode
    return m


@pytest.mark.parametrize("m", [
    member("models/p/dev", tarfile.CHRTYPE), member("models/p/blk", tarfile.BLKTYPE),
    member("models/p/fifo", tarfile.FIFOTYPE), member("models/../../x", tarfile.REGTYPE),
    member("models/../../x", tarfile.SYMTYPE, "y"), member("models/p/hard", tarfile.LNKTYPE, "/etc/hosts"),
    member("models/p/hard", tarfile.LNKTYPE, "../x"), member("vendor/x", tarfile.SYMTYPE, "/etc/hosts"),
    member("modelsx/x", tarfile.SYMTYPE, "/etc/hosts"), member("modules/models/x", tarfile.SYMTYPE, "/etc/hosts"),
], ids=lambda m: f"{m.name}:{m.type.decode()}:{m.linkname}")
def test_other_dangerous_members_are_refused_as_by_the_data_filter(tmp_path, m):
    with pytest.raises(tarfile.FilterError) as plain:
        tarfile.data_filter(m, str(tmp_path))
    with pytest.raises(type(plain.value)):
        gitio._inert_model_links(m, str(tmp_path))


def test_setuid_and_group_write_bits_are_dropped(tmp_path):
    m = member("models/p/a.ttl", tarfile.REGTYPE, mode=0o6777)
    assert gitio._inert_model_links(m, str(tmp_path)).mode == tarfile.data_filter(m, str(tmp_path)).mode == 0o755


# ---------------------------------------------------------------- mergecheck and the approval gate are unchanged

@pytest.mark.parametrize("rel", ["models/procurement/zlink.ttl", "models/procurement/notes.md", LAYOUT])
@pytest.mark.parametrize("where", ["head", "target"])
def test_merge_check_still_refuses(template, tmp_path, rel, where):
    """A link nothing reports (notes.md) must not turn a refused merge into a passing one."""
    t = Topo(template, tmp_path)
    if where == "target":
        t.checkout("main")
        os.makedirs((t.root / rel).parent, exist_ok=True)
        os.symlink("/etc/hosts", t.root / rel)
        t.commit_all("link on main")
    t.checkout("main", new="feat/x")
    if where == "head":
        os.makedirs((t.root / rel).parent, exist_ok=True)
        os.symlink("/etc/hosts", t.root / rel)
    else:
        os.remove(t.root / rel)  # M is clean, T is not
    head = t.commit_all("x")
    problems = mergecheck.merge_check(str(t.root), head, "refs/heads/main", head_ref="feat/x", now=NOW)
    assert len(problems) == 1 and problems[0]["reason"] == "check-error", problems  # fails closed, a plain finding
    assert problems[0]["message"].startswith("PATH_OUTSIDE_ROOT：提交 ") and f" 的 {rel} 是指向快照外的链接" in problems[0]["message"]


@pytest.mark.parametrize("kind", ["absolute", "relative-outside"])
def test_merge_check_cli_reports_the_refusal(repo, tmp_path, kind):
    """The mergecheck CLI (what CI and the three-step merge run): exit 1 with a JSON problem, no traceback."""
    git(repo, "switch", "-q", "-c", "feat")
    link(repo, tmp_path, "vendor/zlink.ttl", kind)
    head = commit_all(repo, "link")
    p = subprocess.run([sys.executable, "-P", os.path.join(str(repo), "tools", "pyrun.py"), "aisep.mergecheck", "--repo",
                        str(repo), "--pr-head", head, "--head-ref", "feat", "--target", "refs/heads/main",
                        "--now", "2026-11-20T12:00:00Z"], cwd=str(repo), capture_output=True, text=True)
    assert p.returncode == 1 and "Traceback" not in p.stderr, p.stderr
    problems = json.loads(p.stdout)["problems"]
    assert [x["reason"] for x in problems] == ["check-error"]
    assert problems[0]["message"].startswith("PATH_OUTSIDE_ROOT：提交 ") and " 的 vendor/zlink.ttl 是指向快照外的链接" in problems[0]["message"]


def test_merge_gate_of_a_commit_still_refuses(repo, tmp_path):
    link(repo, tmp_path, "models/procurement/notes.md", "absolute")
    c = commit_all(repo, "link")
    with pytest.raises(AisepError) as e:
        mergecheck._gate(str(repo), c)
    assert as_raised(e) == refused("models/procurement/notes.md")
    assert tools.model_gate(CFG, repo=str(repo), ref=c)["result"] == "PASS"  # the read tool does not


def test_merge_check_evidence_gate_refusal_is_evidence_gate_failed(template, tmp_path):
    """Check 3 runs the gate of each Approved record's evidence commit. A link there that leaves the snapshot, gone again
    from the target and the merge result (so nothing else loads it), is refused as evidence-gate-failed, not check-error."""
    t = Topo(template, tmp_path)
    t.checkout("main")
    os.symlink("/etc/hosts", t.root / "models/procurement/notes.md")
    t.commit_all("link on main")
    t.checkout("main", new="feat/x")
    h = t.add_element("newThing", "新东西")
    a, _, _ = t.approve("GateArchitecture", ["newThing"], evidence=h)
    t.checkout("main")
    t.git("rm", "-q", "models/procurement/notes.md")
    t.commit_all("drop the link")
    t.checkout("feat/x")
    problems = mergecheck.merge_check(str(t.root), a, "refs/heads/main", head_ref="feat/x", now=NOW)
    assert [p["reason"] for p in problems] == ["evidence-gate-failed"], problems
    assert problems[0]["message"] == (f"evidence {h[:7]} 跑不了 gate：提交 {h[:7]} 的 models/procurement/notes.md "
                                      "是指向快照外的链接，拒绝读取这个提交")


@pytest.mark.parametrize("rel", ["models/procurement/zlink.ttl", "vendor/zlink.ttl"])
@pytest.mark.parametrize("kind", ["absolute", "relative-outside"])
def test_approval_gate_step_answers_path_outside_root(repo, tmp_path, rel, kind):
    """record_approval step 3 as it loads the headCommit (strict links): the refusal is PATH_OUTSIDE_ROOT."""
    link(repo, tmp_path, rel, kind)
    c = commit_all(repo, "link")
    with pytest.raises(AisepError) as e:
        with tools.loaded(dataclasses.replace(CFG, strict_links=True), repo=str(repo), ref=c, check=True):
            pass
    assert as_raised(e) == refused(rel)


def test_approval_gate_still_refuses(template, tmp_path):
    t = Topo(template, tmp_path)
    t.checkout("main", new="feat/x")
    os.symlink("/etc/hosts", t.root / "models/procurement/notes.md")
    head = t.add_element("newThing", "新东西")
    with pytest.raises(AisepError) as e:
        approval.governance_record_approval(
            tools.Config(allow_roots=(str(t.tmp),)), model="procurement", gate="GateArchitecture",
            decision="Approved", approvedBy=M + "chiefArchitect", approves=[M + "newThing"], branch="feat/x",
            headCommit=head, repo=str(t.root), now=NOW)
    assert as_raised(e) == refused("models/procurement/notes.md")
    assert t.rev("refs/heads/feat/x") == head


# ---------------------------------------------------------------- links running into a loop of links, in both snapshots

STRICT = dataclasses.replace(CFG, strict_links=True)
INERT_LOOP = "是要经过成环的链接才到目标的链接（models/ 里的链接在快照里都指向自己；或排在它前面、指向自己或互相指向的链接），拒绝读取这个提交"
STRICT_LOOP = "是要经过成环的链接才到目标的链接（排在它前面、指向自己或互相指向的链接），拒绝读取这个提交"

# A link whose way runs into a loop written before it (tree order: models/ < modules/ < vendor/), and the refused file.
# The strict snapshot (mergecheck, record_approval step 3) keeps the targets of links under models/, so the loop and
# the refused link can be there too.
INTO_LOOP = {
    "self+into": ([("vendor/zself", "zself"), ("vendor/zz-into", "zself")], "vendor/zz-into"),
    "mutual+into": ([("vendor/zloop-a", "zloop-b"), ("vendor/zloop-b", "zloop-a"), ("vendor/zloop-c", "zloop-a")],
                    "vendor/zloop-c"),
    "three+into": ([("vendor/zr-a", "zr-b"), ("vendor/zr-b", "zr-c"), ("vendor/zr-c", "zr-a"), ("vendor/zr-d", "zr-a")],
                   "vendor/zr-d"),
    "models-self+into": ([("models/procurement/zself", "zself"), ("models/procurement/zz-into", "zself")],
                         "models/procurement/zz-into"),
    "modules-into-models-self": ([("models/procurement/zself", "zself"), ("modules/zz-into", "../models/procurement/zself")],
                                 "modules/zz-into"),
    "into-file-through-loop": ([("vendor/zself", "zself"), ("vendor/zz-into", "zself/x.ttl")], "vendor/zz-into"),
}


def put_links(root, links):
    for rel, to in links:
        os.symlink(to, root / rel)


def strict_step3(repo, c):
    """record_approval step 3 as it loads the headCommit (approval.py), without recording anything."""
    with tools.loaded(STRICT, repo=str(repo), ref=c, check=True):
        pass


@pytest.mark.parametrize("entry", ["approval-step3", "mergecheck-gate"])
@pytest.mark.parametrize("shape", INTO_LOOP)
def test_strict_link_into_a_loop_is_refused_as_path_outside_root(repo, shape, entry):
    """Was a bare OSError (ELOOP) naming a link of the loop under the system temp dir: INTERNAL through MCP for
    record_approval (the same server.call wrapper turns any other exception into INTERNAL, as
    test_read_tools_answer_path_outside_root_not_internal shows it passes AisepError through)."""
    links, file = INTO_LOOP[shape]
    put_links(repo, links)
    c = commit_all(repo, "links")
    with pytest.raises(AisepError) as e:
        strict_step3(repo, c) if entry == "approval-step3" else mergecheck._gate(str(repo), c)
    assert as_raised(e) == refused(file)
    assert e.value.message == f"提交 {c[:7]} 的 {file} {STRICT_LOOP}" and "在快照里都指向自己" not in e.value.message


@pytest.mark.parametrize("shape", INTO_LOOP)
def test_strict_link_into_a_loop_is_one_check_error(repo, shape):
    git(repo, "switch", "-q", "-c", "feat")
    links, file = INTO_LOOP[shape]
    put_links(repo, links)
    head = commit_all(repo, "links")
    problems = mergecheck.merge_check(str(repo), head, "refs/heads/main", head_ref="feat", now=NOW)
    assert [p["reason"] for p in problems] == ["check-error"], problems
    assert problems[0]["message"].startswith("PATH_OUTSIDE_ROOT：提交 ") and problems[0]["message"].endswith(f" 的 {file} {STRICT_LOOP}")


@pytest.mark.parametrize("shape", INTO_LOOP)
def test_strict_link_into_a_loop_cli_exits_1_without_a_traceback(repo, shape):
    git(repo, "switch", "-q", "-c", "feat")
    links, file = INTO_LOOP[shape]
    put_links(repo, links)
    head = commit_all(repo, "links")
    p = subprocess.run([sys.executable, "-P", os.path.join(str(repo), "tools", "pyrun.py"), "aisep.mergecheck", "--repo",
                        str(repo), "--pr-head", head, "--head-ref", "feat", "--target", "refs/heads/main",
                        "--now", "2026-11-20T12:00:00Z"], cwd=str(repo), capture_output=True, text=True)
    assert p.returncode == 1 and "Traceback" not in p.stderr, p.stderr
    problems = json.loads(p.stdout)["problems"]
    assert [x["reason"] for x in problems] == ["check-error"]
    assert problems[0]["message"].startswith("PATH_OUTSIDE_ROOT：提交 ") and problems[0]["message"].endswith(f" 的 {file} {STRICT_LOOP}")


@pytest.mark.parametrize("shape", INTO_LOOP)
def test_strict_link_into_a_loop_only_in_evidence_is_evidence_gate_failed(template, tmp_path, shape):
    """As test_merge_check_evidence_gate_refusal_is_evidence_gate_failed, with the loop instead of a link out."""
    t = Topo(template, tmp_path)
    t.checkout("main")
    links, file = INTO_LOOP[shape]
    put_links(t.root, links)
    t.commit_all("loop on main")
    t.checkout("main", new="feat/x")
    h = t.add_element("newThing", "新东西")
    a, _, _ = t.approve("GateArchitecture", ["newThing"], evidence=h)
    t.checkout("main")
    t.git("rm", "-q", *[rel for rel, _ in links])
    t.commit_all("drop the loop")
    t.checkout("feat/x")
    problems = mergecheck.merge_check(str(t.root), a, "refs/heads/main", head_ref="feat/x", now=NOW)
    assert [p["reason"] for p in problems] == ["evidence-gate-failed"], problems
    assert problems[0]["message"] == f"evidence {h[:7]} 跑不了 gate：提交 {h[:7]} 的 {file} {STRICT_LOOP}"


@pytest.mark.parametrize("shape", INTO_LOOP)
def test_strict_link_into_a_loop_post_merge_is_check_error(repo, shape):
    """post_merge_verify on its slow path (T moved after the check) reads T and M as merge_check does."""
    git(repo, "switch", "-q", "-c", "feat")
    links, file = INTO_LOOP[shape]
    put_links(repo, links)
    h = commit_all(repo, "links")
    git(repo, "switch", "-q", "main")
    (repo / "models/procurement/zz-main.md").write_text("m")
    t = commit_all(repo, "main moves")
    git(repo, "merge", "-q", "--no-ff", "-m", "merge", "feat")
    m = git(repo, "rev-parse", "HEAD")
    problems = mergecheck.post_merge_verify(str(repo), m, git(repo, "rev-parse", t + "~1"), h, head_ref="feat", now=NOW)
    assert [p["reason"] for p in problems] == ["check-error"], problems
    assert problems[0]["message"].endswith(f" 的 {file} {STRICT_LOOP}")


# Loops alone, and links before or inside a loop: the data filter writes members in order and resolves with missing
# parts allowed, so none of these is refused, in either snapshot.
LOOPS = {
    "self": [("za", "za")], "mutual": [("za", "zb"), ("zb", "za")],
    "three": [("za", "zb"), ("zb", "zc"), ("zc", "za")], "three-rev": [("za", "zc"), ("zc", "zb"), ("zb", "za")],
    "before": [("za", "zb"), ("zb", "zc"), ("zc", "zb")], "before-self": [("za", "zb"), ("zb", "zb")],
    "middle": [("za", "zc"), ("zc", "za"), ("zb", "za")],
}


@pytest.mark.parametrize("shape", LOOPS)
def test_loops_and_links_before_or_inside_them_are_read(repo, shape):
    put_links(repo, [(f"vendor/{n}", to) for n, to in LOOPS[shape]])
    c = commit_all(repo, "links")
    with gitio.snapshot(str(repo), c, inert_links=True) as (snap, _):  # every link written as committed
        assert {n: os.readlink(os.path.join(snap, "vendor", n)) for n, _ in LOOPS[shape]} == dict(LOOPS[shape])
    assert tools.model_gate(CFG, repo=str(repo), ref="HEAD")["result"] == "PASS"


@pytest.mark.parametrize("entry", ["approval-step3", "mergecheck-gate", "merge-check"])
@pytest.mark.parametrize("shape", ["self", "mutual", "three"])
def test_strict_loops_alone_are_read(repo, shape, entry):
    git(repo, "switch", "-q", "-c", "feat")
    put_links(repo, [(f"vendor/{n}", to) for n, to in LOOPS[shape]])
    c = commit_all(repo, "links")
    with gitio.snapshot(str(repo), c) as (snap, _):  # strict: every link written as committed
        assert {n: os.readlink(os.path.join(snap, "vendor", n)) for n, _ in LOOPS[shape]} == dict(LOOPS[shape])
    if entry == "approval-step3":
        strict_step3(repo, c)
    elif entry == "mergecheck-gate":
        assert mergecheck._gate(str(repo), c)["result"] == "PASS"
    else:
        assert mergecheck.merge_check(str(repo), c, "refs/heads/main", head_ref="feat", now=NOW) == []


# Refused although written before its own loop is complete, or itself part of a loop by its text: its way runs through
# another loop link written before it first. The refused file is the later link. The two ".." shapes take a data filter
# that resolves the link text as written (CPython 3.12.13, measured); from 3.12.14 tarfile resolves the
# normpath'd text (za0/../zc2 as zc2), so there they are a plain loop and read (3.12.16, measured).
LOOP_EXCEPTIONS = {
    "after-self": ([("za", "za"), ("zb", "za")], "vendor/zb"),
    "a0-b1-c2": ([("za0", "za0"), ("zb1", "za0/../zc2"), ("zc2", "zb1")], "vendor/zb1"),
    "a0-b1": ([("za0", "za0"), ("zb1", "za0/../zb1")], "vendor/zb1"),
}


def filter_resolves_text_as_written(tmp_path):
    """Whether this Python's tarfile.data_filter resolves a link through a0 in a0/../b1 (ELOOP), or its normpath (b1)."""
    os.symlink("a0", tmp_path / "a0")
    m = member("b1", tarfile.SYMTYPE, "a0/../b1")
    try:
        tarfile.data_filter(m, str(tmp_path))
        return False
    except OSError:
        return True


@pytest.mark.parametrize("mode", ["inert", "strict"])
@pytest.mark.parametrize("shape", LOOP_EXCEPTIONS)
def test_link_through_an_earlier_loop_is_refused_even_inside_its_own_loop(repo, tmp_path, shape, mode):
    links, file = LOOP_EXCEPTIONS[shape]
    put_links(repo, [(f"vendor/{n}", to) for n, to in links])
    c = commit_all(repo, "links")
    read = (lambda: tools.model_gate(CFG, repo=str(repo), ref=c)["result"]) if mode == "inert" else (lambda: strict_step3(repo, c))
    if "/../" in dict(links).get("zb1", "") and not filter_resolves_text_as_written(tmp_path):
        assert read() == ("PASS" if mode == "inert" else None)  # a plain loop zb1 -> zc2 (or zb1 -> zb1): read
        return
    with pytest.raises(AisepError) as e:
        read()
    assert as_raised(e) == refused(file)
    assert e.value.message == f"提交 {c[:7]} 的 {file} {INERT_LOOP if mode == 'inert' else STRICT_LOOP}"


# ---------------------------------------------------------------- links leaving by the text written, whichever filter

OUTSIDE = "是指向快照外的链接，拒绝读取这个提交"

# (links in tree order, the refused file). The helper link a0 is written first; a data filter resolving the committed
# text through it (CPython 3.12.13, measured) lands inside the snapshot, while the text written (its normpath) leaves.
# From 3.12.14 tarfile resolves the normpath'd text and refuses these itself, so old_filter stands in for 3.12.13.
ESCAPES = {
    "vendor": ([("vendor/a0", "sub/deep"), ("vendor/b", "a0/../../../x")], "vendor/b"),
    "modules-manifest": ([("modules/zesc/a0", "sub/deep"), ("modules/zesc/metamodel.ttl", "a0/../../../../x.ttl")],
                         "modules/zesc/metamodel.ttl"),
    "models": ([("models/procurement/a0", "sub/deep"), ("models/procurement/b.ttl", "a0/../../../../x.ttl")],
               "models/procurement/b.ttl"),
    "cross-modules-vendor": ([("modules/a0", "sub/deep"), ("vendor/b", "../modules/a0/../../../x")], "vendor/b"),
    "parent-of-root": ([("vendor/a0", "sub/deep"), ("vendor/b", "a0/../../..")], "vendor/b"),  # written as ../..
}
# Read on 3.12.16 (measured) and so under old_filter too: the text written stays inside the snapshot.
INSIDE = {
    "boundary": ([("vendor/a0", "sub/deep"), ("vendor/b", "a0/../../x")], "vendor/b", "../x"),
    "one-level": ([("vendor/a0", "sub"), ("vendor/b", "a0/../../x")], "vendor/b", "../x"),
    "root-itself": ([("vendor/b", "..")], "vendor/b", ".."),
    "dotdot-name": ([("vendor/b", "../..x")], "vendor/b", "../..x"),
}


def put_links_deep(root, links):
    for rel, to in links:
        os.makedirs((root / rel).parent, exist_ok=True)
        os.symlink(to, root / rel)


def old_filter(monkeypatch, names, answer="pass"):
    """tarfile.data_filter answering for the links `names` as CPython 3.12.13 does for ESCAPES: let through with the
    normpath'd text (what it writes), or (answer="eloop") fail with ELOOP as when the way runs into a loop. Every
    other member goes to this Python's own filter, and so does the check's own question where a link that failed
    would be written (asked as for a regular file). Returns the names it answered for, in order."""
    real, seen = tarfile.data_filter, []

    def fake(m, dest):
        if m.name not in names or not m.issym():
            return real(m, dest)
        seen.append(m.name)
        if answer == "eloop":
            raise OSError(errno.ELOOP, "Too many levels of symbolic links", m.name)
        return m.replace(linkname=os.path.normpath(m.linkname), deep=False)
    monkeypatch.setattr(tarfile, "data_filter", fake)
    return seen


@pytest.mark.parametrize("mode", ["inert", "strict"])
@pytest.mark.parametrize("shape", ESCAPES)
def test_link_leaving_by_its_written_text_is_refused_though_the_data_filter_lets_it_through(repo, monkeypatch, shape,
                                                                                           mode):
    links, file = ESCAPES[shape]
    put_links_deep(repo, links)
    c = commit_all(repo, "links")
    seen = old_filter(monkeypatch, {file})
    if mode == "inert" and file.startswith("models/"):  # written as a link to itself: nothing to refuse
        with gitio.snapshot(str(repo), c, inert_links=True) as (snap, _):
            assert os.readlink(os.path.join(snap, file)) == os.path.basename(file)
        assert seen == [file]
        return
    with pytest.raises(AisepError) as e:
        gitio.snapshot(str(repo), c, inert_links=mode == "inert").__enter__()
    assert seen == [file]  # the data filter let it through: refused by the check after it
    assert as_raised(e) == refused(file) and e.value.message == f"提交 {c[:7]} 的 {file} {OUTSIDE}"


@pytest.mark.parametrize("entry", ["read-tool", "approval-step3", "mergecheck-gate"])
@pytest.mark.parametrize("shape", ["vendor", "modules-manifest"])
def test_link_leaving_by_its_written_text_is_refused_by_every_entry(repo, monkeypatch, shape, entry):
    links, file = ESCAPES[shape]
    put_links_deep(repo, links)
    c = commit_all(repo, "links")
    seen = old_filter(monkeypatch, {file})
    with pytest.raises(AisepError) as e:
        if entry == "read-tool":
            tools.model_gate(CFG, repo=str(repo), ref=c)
        else:
            strict_step3(repo, c) if entry == "approval-step3" else mergecheck._gate(str(repo), c)
    assert seen and as_raised(e) == refused(file)


@pytest.mark.parametrize("mode", ["inert", "strict"])
@pytest.mark.parametrize("shape", ESCAPES)
def test_link_leaving_by_its_written_text_is_refused_on_this_python(repo, shape, mode):
    """No stand-in: whichever filter refuses first (3.12.16: tarfile's; 3.12.13: the check after it), the answer is
    the same. Tree order swapped too (helper z-prefixed, written after the link; cross-modules-vendor keeps it first,
    modules/ sorting before vendor/)."""
    for order in ("helper-first", "helper-last"):
        links, file = ESCAPES[shape]
        if order == "helper-last":
            links = [(rel.replace("/a0", "/za0"), to.replace("a0/", "za0/")) for rel, to in links]
        put_links_deep(repo, links)
        c = commit_all(repo, f"links {order}")
        if mode == "inert" and file.startswith("models/"):
            with gitio.snapshot(str(repo), c, inert_links=True) as (snap, _):
                assert os.readlink(os.path.join(snap, file)) == os.path.basename(file)
        else:
            with pytest.raises(AisepError) as e:
                gitio.snapshot(str(repo), c, inert_links=mode == "inert").__enter__()
            assert as_raised(e) == refused(file) and e.value.message == f"提交 {c[:7]} 的 {file} {OUTSIDE}"
        git(repo, "rm", "-q", *[rel for rel, _ in links])
        commit_all(repo, f"drop {order}")


@pytest.mark.parametrize("mode", ["inert", "strict"])
@pytest.mark.parametrize("shape", INSIDE)
def test_link_whose_written_text_stays_inside_is_read(repo, monkeypatch, shape, mode):
    links, file, written = INSIDE[shape]
    put_links_deep(repo, links)
    c = commit_all(repo, "links")
    seen = old_filter(monkeypatch, {file})
    with gitio.snapshot(str(repo), c, inert_links=mode == "inert") as (snap, _):
        assert os.readlink(os.path.join(snap, file)) == written
    assert seen == [file]  # reached the check after the data filter, which let it be


def test_link_leaving_through_a_loop_is_named_as_leaving(repo, monkeypatch):
    """A data filter that fails with ELOOP on the way (3.12.13 through za -> za) must not hide that the text written
    leaves the snapshot: named as leaving, as 3.12.16 does. An ELOOP whose text stays inside is still the loop."""
    put_links(repo, [("vendor/za", "za"), ("vendor/zb", "za/../../../x"), ("vendor/zc", "za/../zz")])
    c = commit_all(repo, "links")
    seen = old_filter(monkeypatch, {"vendor/zb"}, answer="eloop")
    with pytest.raises(AisepError) as e:
        gitio.snapshot(str(repo), c).__enter__()
    assert seen == ["vendor/zb"] and as_raised(e) == refused("vendor/zb")
    assert e.value.message == f"提交 {c[:7]} 的 vendor/zb {OUTSIDE}"
    git(repo, "rm", "-q", "vendor/zb")
    c = commit_all(repo, "drop zb")
    seen = old_filter(monkeypatch, {"vendor/zc"}, answer="eloop")
    with pytest.raises(AisepError) as e:
        gitio.snapshot(str(repo), c).__enter__()
    assert seen == ["vendor/zc"] and e.value.message == f"提交 {c[:7]} 的 vendor/zc {STRICT_LOOP}"


@pytest.mark.parametrize("name,linkname,leaves", [
    ("b", "..", True), ("b", "x", False), ("b", "", False),  # a link at the top: its directory is the root
    ("vendor/b/", "../../x", True), ("vendor/b/", "../x", False),  # written at vendor/b, trailing / dropped
    ("vendor/b", "./../x", False), ("vendor/b", "a0//../../../x", True),
])
def test_written_text_is_read_from_the_links_own_directory(tmp_path, monkeypatch, name, linkname, leaves):
    old_filter(monkeypatch, {name})
    m = member(name, tarfile.SYMTYPE, linkname)
    if leaves:
        with pytest.raises(tarfile.LinkOutsideDestinationError):
            gitio._refuse_loops(m, str(tmp_path))
    else:
        assert gitio._refuse_loops(m, str(tmp_path)).linkname == os.path.normpath(linkname)


# ---------------------------------------------------------------- crafted trees: a link's directory runs through a link
# Since gitio.check_tree_shape, snapshot refuses every crafted tree below (a name holding '/' or named '.' or '..')
# before extracting anything (PARSE_FAILED, reason "malformed-tree": test_crafted_trees_are_malformed_first). The
# tests here switch that check off (behind_the_shape_check) to keep guarding the layer after it, _refuse_loops.

def behind_the_shape_check(monkeypatch):
    monkeypatch.setattr(gitio, "check_tree_shape", lambda repo, commit: None)


def raw_tree(repo, entries):
    """A tree object as given (git hash-object --literally): names may hold '/' or be '.' or '..', which git's own
    commands refuse to write but a crafted commit can carry. entries: (mode, name, payload) in stored order; payload is
    bytes (a blob), a list (a subtree) or an object id."""
    raw = b""
    for mode, name, payload in entries:
        oid = (raw_tree(repo, payload) if isinstance(payload, list) else payload if isinstance(payload, str) else
               subprocess.run(["git", "-C", str(repo), "hash-object", "-w", "--stdin"], input=payload,
                              capture_output=True, check=True).stdout.decode().strip())
        raw += f"{mode} {name}".encode() + b"\0" + bytes.fromhex(oid)
    return subprocess.run(["git", "-C", str(repo), "hash-object", "-t", "tree", "-w", "--literally", "--stdin"],
                          input=raw, capture_output=True, check=True).stdout.decode().strip()


def crafted(repo, top, extra):
    """A commit on HEAD whose tree `top` (vendor or modules) is HEAD's with the entries `extra` appended."""
    def entries(spec):
        return [(m.lstrip("0"), n, o) for m, _, o, n in
                (line.replace("\t", " ").split(" ", 3) for line in git(repo, "ls-tree", spec).splitlines())]
    root = [(m, n, raw_tree(repo, entries(f"HEAD:{top}") + extra) if n == top else o) for m, n, o in entries("HEAD")]
    return git(repo, "commit-tree", raw_tree(repo, root), "-p", "HEAD", "-m", "crafted")


SYM, DIR = "120000", "40000"
DEEP3 = [(SYM, "a0", b"s/t/u"), (SYM, "zb", b"a0/../../../../x")]  # written as ../../../x
DEEP2 = [(SYM, "a0", b"s/t"), (SYM, "zb", b"a0/../../../x")]  # written as ../../x
# (tree, entries appended to it in this order, the refused file). zp -> . puts what is named under zp/ one level up:
# read from the link's name, zb stays inside; from where it is written, it leaves. Measured: CPython 3.12.13's data
# filter, resolving the text as committed through a0, lets zb through; 3.12.16's refuses it, and old_filter stands in.
CRAFTED = {
    "slash-in-name": ("vendor", [(SYM, "zp", b"."), (DIR, "zp/q", DEEP3)], "vendor/zp/q/zb"),
    "dot-name": ("vendor", [(SYM, "zp", b"."), (DIR, ".", [(DIR, "zp", DEEP2)])], "vendor/./zp/zb"),
    "dotdot-name": ("vendor", [(SYM, "zp", b"."), (DIR, "zd", [(DIR, "..", [(DIR, "zp", DEEP2)])])],
                    "vendor/zd/../zp/zb"),
    "slash-in-name-modules": ("modules", [(SYM, "zp", b"."), (DIR, "zp/q", DEEP3)], "modules/zp/q/zb"),
}


@pytest.mark.parametrize("mode", ["inert", "strict"])
@pytest.mark.parametrize("shape", CRAFTED)
def test_link_under_a_crafted_name_is_refused_from_where_it_is_written(repo, monkeypatch, shape, mode):
    behind_the_shape_check(monkeypatch)
    top, extra, file = CRAFTED[shape]
    c = crafted(repo, top, extra)
    seen = old_filter(monkeypatch, {file})
    with pytest.raises(AisepError) as e:
        gitio.snapshot(str(repo), c, inert_links=mode == "inert").__enter__()
    assert seen == [file]  # the data filter let it through: refused by the check after it
    assert as_raised(e) == refused(file) and e.value.message == f"提交 {c[:7]} 的 {file} {OUTSIDE}"


@pytest.mark.parametrize("mode", ["inert", "strict"])
@pytest.mark.parametrize("shape", CRAFTED)
def test_link_under_a_crafted_name_is_refused_on_this_python(repo, monkeypatch, shape, mode):
    behind_the_shape_check(monkeypatch)
    top, extra, file = CRAFTED[shape]
    c = crafted(repo, top, extra)
    with pytest.raises(AisepError) as e:
        gitio.snapshot(str(repo), c, inert_links=mode == "inert").__enter__()
    assert as_raised(e) == refused(file) and e.value.message == f"提交 {c[:7]} 的 {file} {OUTSIDE}"


@pytest.mark.parametrize("stand_in", [True, False])
def test_link_under_a_crafted_name_landing_deeper_is_read(repo, monkeypatch, stand_in):
    """zp -> zs/deeper puts zp/q/zb two levels down: its text leaves from the name, not from where it is written."""
    behind_the_shape_check(monkeypatch)
    c = crafted(repo, "vendor", [(DIR, "zs", [(DIR, "deeper", [("100644", "k", b"k\n")])]), (SYM, "zp", b"zs/deeper"),
                                 (DIR, "zp/q", [(SYM, "zb", b"../../../../x")])])
    seen = old_filter(monkeypatch, {"vendor/zp/q/zb"}) if stand_in else None
    with gitio.snapshot(str(repo), c) as (snap, _):
        assert os.readlink(os.path.join(snap, "vendor/zs/deeper/q/zb")) == "../../../../x"
    assert seen in (None, ["vendor/zp/q/zb"])


# ---------------------------------------------------------------- crafted names holding '..' after a link

def filter_writes_normalized_name(tmp_path):
    """Whether this Python's tarfile.data_filter writes a member named a/../b at b (its normpath) or as named."""
    d = tmp_path / "filter-probe"
    d.mkdir()
    return tarfile.data_filter(member("a/../b", tarfile.REGTYPE), str(d)).name == "b"


# (tree, entries appended, the member's name, where a filter that normpaths the name writes it, its text). Measured:
# CPython 3.12.16's data filter writes the link at the normpath'd name, inside the snapshot, and the read goes on; the
# check after it starts from there too. 3.12.13's writes it as named, through zd (-> . or ..), and refuses these itself
# (the text leaves from there), as it did before that check.
NAME_DOTDOT = {
    "dot": ("vendor", [(SYM, "zd", b"."), (DIR, "zd/..", [(DIR, "zq", [(SYM, "zb", b"../../x")])])],
            "vendor/zd/../zq/zb", "vendor/zq/zb", "../../x"),
    "dotdot": ("vendor", [(DIR, "zs", [(SYM, "zd", b".."), (DIR, "zd/..", [(DIR, "zp", [(SYM, "zb", b"../../../x")])])])],
               "vendor/zs/zd/../zp/zb", "vendor/zs/zp/zb", "../../../x"),
    "dot-modules": ("modules", [(SYM, "zd", b"."), (DIR, "zd/..", [(DIR, "zq", [(SYM, "zb", b"../../x")])])],
                    "modules/zd/../zq/zb", "modules/zq/zb", "../../x"),
    "dotdot-models": ("models", [(DIR, "zs", [(SYM, "zd", b".."), (DIR, "zd/..", [(DIR, "zp", [(SYM, "zb", b"../../x")])])])],
                      "models/zs/zd/../zp/zb", "models/zs/zp/zb", "../../x"),
}


@pytest.mark.parametrize("shape,mode", [(s, m) for s in NAME_DOTDOT for m in ("inert", "strict")
                                        if not (s.endswith("models") and m == "inert")])  # inert: links to themselves
def test_link_under_a_name_with_dotdot_is_checked_from_where_it_is_written(repo, tmp_path, monkeypatch, shape, mode):
    behind_the_shape_check(monkeypatch)
    top, extra, file, written, text = NAME_DOTDOT[shape]
    c = crafted(repo, top, extra)
    if filter_writes_normalized_name(tmp_path):  # 3.12.16 (CI): read, the link inside the snapshot
        with gitio.snapshot(str(repo), c, inert_links=mode == "inert") as (snap, _):
            top_dir = os.path.realpath(snap)
            assert os.readlink(os.path.join(snap, written)) == text
            assert os.path.commonpath([os.path.realpath(os.path.join(snap, written)), top_dir]) == top_dir
        return
    with pytest.raises(AisepError) as e:  # 3.12.13 (local venv only): tarfile refuses it, as before the check
        gitio.snapshot(str(repo), c, inert_links=mode == "inert").__enter__()
    assert as_raised(e) == refused(file) and e.value.message == f"提交 {c[:7]} 的 {file} {OUTSIDE}"


@pytest.mark.parametrize("mode", ["inert", "strict"])
def test_link_into_a_loop_from_where_it_is_written_is_named_as_a_loop(repo, tmp_path, monkeypatch, mode):
    """Written at vendor/zq/zb (3.12.16), its text runs into za -> za: a loop, not leaving, though from the name as
    committed (through zd -> .) the same text would leave. 3.12.13 refuses it as leaving itself, as before."""
    behind_the_shape_check(monkeypatch)
    file = "vendor/zd/../zq/zb"
    c = crafted(repo, "vendor", [(SYM, "za", b"za"), (SYM, "zd", b"."),
                                 (DIR, "zd/..", [(DIR, "zq", [(SYM, "zb", b"../../vendor/za/y")])])])
    with pytest.raises(AisepError) as e:
        gitio.snapshot(str(repo), c, inert_links=mode == "inert").__enter__()
    loop = INERT_LOOP if mode == "inert" else STRICT_LOOP
    assert as_raised(e) == refused(file)
    assert e.value.message == f"提交 {c[:7]} 的 {file} {loop if filter_writes_normalized_name(tmp_path) else OUTSIDE}"


@pytest.mark.parametrize("mode", ["inert", "strict"])
@pytest.mark.parametrize("text", ["x", "../../../x"])  # the second leaves from zp/zb's name as committed
def test_link_whose_own_name_runs_into_a_loop_is_refused_as_a_loop(repo, monkeypatch, mode, text):
    """zp -> zp, then a link named zp/zb: the data filter cannot place it (ELOOP), nor say where it would write it, so
    there is nowhere to check its text from and it is the loop, whatever the text (as without the check after it)."""
    behind_the_shape_check(monkeypatch)
    c = crafted(repo, "vendor", [(SYM, "zp", b"zp"), (SYM, "zp/zb", text.encode())])
    with pytest.raises(AisepError) as e:
        gitio.snapshot(str(repo), c, inert_links=mode == "inert").__enter__()
    assert as_raised(e) == refused("vendor/zp/zb")
    assert e.value.message == f"提交 {c[:7]} 的 vendor/zp/zb {INERT_LOOP if mode == 'inert' else STRICT_LOOP}"


# the first problem in stored order: crafted() appends after the tree's own entries, so zd after zp is unsorted
CRAFTED_FIRST = {"slash-in-name": "slash-in-name", "dot-name": "dot-name", "dotdot-name": "unsorted",
                 "slash-in-name-modules": "slash-in-name"}
FIRST = {**{f"crafted-{k}": (top, extra, CRAFTED_FIRST[k]) for k, (top, extra, _) in CRAFTED.items()},
         **{f"name-dotdot-{k}": (v[0], v[1], "slash-in-name") for k, v in NAME_DOTDOT.items()},
         "loop-from-where-written": ("vendor", [(SYM, "za", b"za"), (SYM, "zd", b"."),
                                                (DIR, "zd/..", [(DIR, "zq", [(SYM, "zb", b"../../vendor/za/y")])])],
                                     "slash-in-name"),
         "own-name-into-a-loop": ("vendor", [(SYM, "zp", b"zp"), (SYM, "zp/zb", b"x")], "slash-in-name")}


@pytest.mark.parametrize("mode", ["inert", "strict"])
@pytest.mark.parametrize("shape", FIRST)
def test_crafted_trees_are_malformed_first(repo, shape, mode):
    """Without behind_the_shape_check: the same crafted trees never reach the extraction (§3.3 malformed-tree)."""
    top, extra, problem = FIRST[shape]
    c = crafted(repo, top, extra)
    with pytest.raises(AisepError) as e:
        gitio.snapshot(str(repo), c, inert_links=mode == "inert").__enter__()
    assert e.value.code == "PARSE_FAILED" and e.value.details["reason"] == "malformed-tree", e.value.details
    assert e.value.details["problem"] == problem

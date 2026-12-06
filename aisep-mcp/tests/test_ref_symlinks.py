"""Committed symlinks and ref-mode reads (docs/mcp-interface.md §3.3, §5.16): a link under models/, wherever it points,
is never followed and never turns the whole read into INTERNAL; the answer is the workspace one. Links that leave the
snapshot from modules/ or vendor/ are still refused, and so is every such link for mergecheck and the approval gate:
refused with PATH_OUTSIDE_ROOT ({file, reason: "link-outside-snapshot"}), never INTERNAL or a traceback."""
import dataclasses, json, os, subprocess, sys, tarfile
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
    tree order, so it cannot be resolved either: the same refusal, file is zloop-c (not a link of the loop), and the
    message names the loop rather than sending the reader to models/ alone. The loop alone, or a link sorting before
    it, is not refused (the data filter resolves with missing parts allowed; §3.3)."""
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

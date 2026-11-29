"""Committed symlinks and ref-mode reads (docs/mcp-interface.md §3.3, §5.16): a link under models/, wherever it points,
is never followed and never turns the whole read into INTERNAL; the answer is the workspace one. Links that leave the
snapshot from modules/ or vendor/ are still refused, and so is every such link for mergecheck and the approval gate."""
import errno, os, tarfile
from datetime import datetime, timezone

import pytest

from conftest import commit_all, git
from fixtures.topology import M, Topo
from aisep import approval, gitio, mergecheck, tools, views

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
    with pytest.raises(tarfile.AbsoluteLinkError):
        gitio.snapshot(str(repo), c).__enter__()


@pytest.mark.parametrize("zone", ["modules", "vendor"])
@pytest.mark.parametrize("kind", ["absolute", "relative-outside"])
def test_module_and_vendor_links_out_are_still_refused(repo, tmp_path, zone, kind):
    rel = f"{zone}/zlink.ttl"
    link(repo, tmp_path, rel, kind)
    c = commit_all(repo, "link")
    want = tarfile.AbsoluteLinkError if kind == "absolute" else tarfile.LinkOutsideDestinationError
    with pytest.raises(want):
        gitio.snapshot(str(repo), c, inert_links=True).__enter__()
    with pytest.raises(want):
        tools.model_gate(CFG, repo=str(repo), ref="HEAD")


def test_module_link_through_a_model_link_fails_closed(repo):
    """The literal target is inside the snapshot, but a link under models/ is on the way: the workspace follows both
    (here nothing loads the file); in ref mode the data filter cannot resolve the target and the whole read fails."""
    (repo / "models/procurement/real").mkdir()
    (repo / "models/procurement/real/s.txt").write_text(SECRET)
    os.symlink("real", repo / "models/procurement/d")
    os.symlink("../models/procurement/d/s.txt", repo / "modules/zz.ttl")
    assert tools.model_gate(CFG, repo=str(repo))["result"] == "PASS"
    commit_all(repo, "links")
    with pytest.raises(OSError) as e:
        tools.model_gate(CFG, repo=str(repo), ref="HEAD")
    assert e.value.errno == errno.ELOOP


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
    with pytest.raises(tarfile.AbsoluteLinkError):
        mergecheck.merge_check(str(t.root), head, "refs/heads/main", head_ref="feat/x",
                               now=NOW)


def test_merge_gate_of_a_commit_still_refuses(repo, tmp_path):
    link(repo, tmp_path, "models/procurement/notes.md", "absolute")
    c = commit_all(repo, "link")
    with pytest.raises(tarfile.AbsoluteLinkError):
        mergecheck._gate(str(repo), c)
    assert tools.model_gate(CFG, repo=str(repo), ref=c)["result"] == "PASS"  # the read tool does not


def test_approval_gate_still_refuses(template, tmp_path):
    t = Topo(template, tmp_path)
    t.checkout("main", new="feat/x")
    os.symlink("/etc/hosts", t.root / "models/procurement/notes.md")
    head = t.add_element("newThing", "新东西")
    with pytest.raises(tarfile.AbsoluteLinkError):
        approval.governance_record_approval(
            tools.Config(allow_roots=(str(t.tmp),)), model="procurement", gate="GateArchitecture",
            decision="Approved", approvedBy=M + "chiefArchitect", approves=[M + "newThing"], branch="feat/x",
            headCommit=head, repo=str(t.root), now=NOW)
    assert t.rev("refs/heads/feat/x") == head

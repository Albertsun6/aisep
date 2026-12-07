"""ADR-032 P3 S3: view_set_layout (design P3 §3.1, §6; exits ①②⑦ = T1, T2, T7, rollback and audit cases).

Every file content expected here is hand-written from the format description and compared byte by byte; every refusal
is checked against the repository itself (all refs, git status, index flags and every file's bytes), not against the tool's answer.
Calls go through server.logged_call, what on_call_tool runs. Approval records in these repos are written by plain git,
never by the approval tool."""
import hashlib, json, os, shutil, subprocess, sys, textwrap, time

import anyio
import jsonschema
import pytest
from mcp import Client, StdioServerParameters

from aisep import approval, calllog, errors, gitio, layout as L, layout_write as LW, server as S, tools as T, writer
from conftest import ROOT, commit_all, git, init_repo

PY = sys.executable
P = "https://aisep.example/model/procurement/"
VIEW = P + "view-quote-approval-app-usage"
REL = "models/procurement/views/quote-approval-app-usage.layout.json"
CVIEW = P + "view-procurement-platform-containers"
CREL = "models/procurement/views/procurement-platform-containers.layout.json"
RUN = {"pid": 0, "profile": "all", "transport": "test", "allowRoots": [], "repo": None}
ONE = {"quotation": (10, 100)}
TWO = {"quotation": (10, 100), "procurementManager": (280, 300)}
THREE = {"quotation": (40, 100), "procurementManager": (280, 300)}


def text(nodes, view=VIEW):
    lines = [f'    "{P}{n}": {{"h": 54, "w": 168, "x": {x}, "y": {y}}}' for n, (x, y) in sorted(nodes.items())]
    return (f'{{\n  "format": "aisep-layout/1",\n  "nodes": {{\n' + ",\n".join(lines) + f'\n  }},\n  "view": "{view}"\n}}\n').encode()


def obj(nodes, view=VIEW):
    return {"view": view, "format": "aisep-layout/1",
            "nodes": {P + n: {"x": x, "y": y, "w": 168, "h": 54} for n, (x, y) in nodes.items()}}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def cfg(repo):
    return T.Config(allow_roots=(str(repo.parent),), repo=str(repo))


def raw(repo, /, **kw):
    args = {"view": VIEW, "branch": "feat", "layout": obj(TWO), "ifMatch": "absent", **kw}
    return S.logged_call(cfg(repo), RUN, "view_set_layout", args)


def ok(repo, /, **kw):
    r = raw(repo, **kw)
    assert not r.is_error, r.structured_content
    jsonschema.validate(r.structured_content, S.TOOLS["view_set_layout"][3])
    return r.structured_content


def err(repo, /, **kw):
    r = raw(repo, **kw)
    assert r.is_error, r.structured_content
    jsonschema.validate(r.structured_content, S.TOOLS["view_set_layout"][3])
    return r.structured_content["error"]


def state(repo):
    """Refs, status, index flags and the bytes of every file that is not ignored."""
    names = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    files = {}
    for n in names:
        p = os.path.join(repo, n)
        if n and os.path.islink(p):
            files[n] = os.readlink(p)
        elif n and os.path.isfile(p):
            files[n] = sha(open(p, "rb").read())
    return (git(repo, "for-each-ref"), git(repo, "symbolic-ref", "HEAD"), git(repo, "status", "--porcelain=v1", "-uall"),
            git(repo, "ls-files", "-v", "-s"), files)


def refused(repo, code, reason, /, **kw):
    before = state(repo)
    e = err(repo, **kw)
    assert (e["code"], e["details"].get("reason")) == (code, reason), e
    assert state(repo) == before
    return e


def put(repo, rel, data):
    p = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())


def disk(repo, rel=REL):
    p = os.path.join(repo, rel)
    return open(p, "rb").read() if os.path.exists(p) else None


def rev(repo, ref="HEAD"):
    return git(repo, "rev-parse", ref)


def lines(repo):
    p = os.path.join(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"), "aisep", calllog.LOG)
    return [json.loads(x) for x in open(p, encoding="utf-8")] if os.path.exists(p) else []


def hook(repo, body, name="pre-commit"):
    p = os.path.join(repo, ".git", "hooks", name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(p, 0o755)


@pytest.fixture
def feat(repo):
    """main has the procurement example; the only worktree is on `feat`, one commit ahead (docs/x.md)."""
    git(repo, "switch", "-q", "-c", "feat")
    put(repo, "docs/x.md", "x\n")
    commit_all(repo, "x")
    return repo


# ---------------------------------------------------------------- the write itself: add, change, delete

def test_add_change_delete_each_one_commit(feat):
    tip = rev(feat)
    r = ok(feat)
    want = text(TWO)
    assert r["etag"] == sha(want) and r["etagBefore"] == "absent" and not r["unchanged"] and r["dropped"] == []
    assert (r["view"], r["branch"], r["file"]) == (VIEW, "feat", REL)
    assert disk(feat) == want and rev(feat) == r["commit"] == rev(feat, "feat") and rev(feat, "HEAD^") == tip
    assert git(feat, "show", "--no-renames", "--format=", "--raw", "--no-abbrev", "HEAD").split()[-2:] == ["A", REL]
    assert git(feat, "log", "-1", "--format=%B").splitlines() == [
        "aisep: layout procurement/quote-approval-app-usage", "", "AISEP-Tool: view_set_layout", f"AISEP-View: {VIEW}"]
    assert any(w.startswith("[layout-incomplete] ") for w in r["warnings"])
    assert git(feat, "status", "--porcelain") == ""

    r2 = ok(feat, layout=obj(THREE), ifMatch=r["etag"])
    assert disk(feat) == text(THREE) and r2["etagBefore"] == r["etag"] and r2["etag"] == sha(text(THREE))
    assert git(feat, "diff", "--name-status", "HEAD^", "HEAD").split() == ["M", REL]

    r3 = ok(feat, layout=None, ifMatch=r2["etag"])
    assert r3["etag"] == "absent" and disk(feat) is None and r3["warnings"] == []
    assert git(feat, "diff", "--name-status", "HEAD^", "HEAD").split() == ["D", REL]
    assert git(feat, "status", "--porcelain") == "" and rev(feat, "HEAD~3") == tip
    assert rev(feat, "main") == rev(feat, "feat~4")
    r4 = ok(feat, layout=None, ifMatch="absent")
    assert r4["unchanged"] and r4["commit"] is None and rev(feat) == r3["commit"]


def test_c4_view_drops_boundary_orphan_and_relationship_keys(feat):
    leaf = {"procurementManagerUser": (0, 0), "quotationWebApp": (0, 300)}
    lay = obj(leaf, CVIEW)
    box = {"x": 1, "y": 1, "w": 1, "h": 1}
    extra = [P + "procurementPlatform", P + "auditTrailX", P + "rel-procurementManagerUser-uses-quotationWebApp"]
    for k in extra:
        lay["nodes"][k] = dict(box)
    r = ok(feat, view=CVIEW, layout=lay)
    assert r["dropped"] == sorted(extra) and r["file"] == CREL
    assert disk(feat, CREL) == text(leaf, CVIEW)


def test_an_invalid_file_already_on_the_branch_can_be_overwritten_and_rolled_back(feat):
    bad = b"\xff\xfe not json"
    put(feat, REL, bad)
    commit_all(feat, "bad layout")
    hook(feat, "exit 1\n")
    e = err(feat, ifMatch=sha(bad))
    assert e["code"] == "COMMIT_FAILED" and disk(feat) == bad and git(feat, "status", "--porcelain") == ""
    os.remove(os.path.join(feat, ".git/hooks/pre-commit"))
    ok(feat, ifMatch=sha(bad))
    assert disk(feat) == text(TWO)


def test_linked_worktree_and_repo_argument_inside_the_server_repository(repo, tmp_path):
    w = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "-b", "feat", str(w))
    main = rev(repo, "main")
    r = ok(repo, repo=str(w / "models"))
    assert rev(w) == r["commit"] and disk(w) == text(TWO) and disk(repo) is None and rev(repo, "main") == main


def test_written_text_is_ascii_and_reaches_the_disk_unchanged(tmp_path):
    iri = "https://x.example/é\U0001F600"
    data = L.dumps({"format": "aisep-layout/1", "view": "https://x.example/v", "nodes": {iri: {"x": 0, "y": 0, "w": 1, "h": 1}}})
    r = init_repo(tmp_path / "r")
    put(r, "models/a/views/k", "k")
    writer.write_files(str(r), {"models/a/views/v.layout.json": data.decode("ascii")}, {"models/a/views/v.layout.json": None})
    assert disk(r, "models/a/views/v.layout.json") == data and b"\\u00e9\\ud83d\\ude00" in data


# ---------------------------------------------------------------- T1 ifMatch

def test_T1_second_writer_with_the_same_ifMatch_gets_conflict(feat):
    first = ok(feat)
    e = refused(feat, "CONFLICT", "if-match-failed", layout=obj(THREE))
    assert e["retryable"] is True and e["details"]["currentEtag"] == sha(text(TWO)) == first["etag"]


def test_T1b_replay_with_the_old_ifMatch_conflicts_and_with_the_new_one_is_unchanged(feat):
    r = ok(feat)
    e = refused(feat, "CONFLICT", "if-match-failed")
    assert e["details"]["currentEtag"] == sha(text(TWO))
    before = state(feat)
    again = ok(feat, ifMatch=r["etag"])
    assert again["unchanged"] is True and again["commit"] is None and again["etag"] == r["etag"]
    assert state(feat) == before
    refused(feat, "CONFLICT", "if-match-failed", layout=None)  # compared before "there is nothing to delete"
    refused(feat, "CONFLICT", "if-match-failed", ifMatch="0" * 64)


def test_T1a_two_processes_end_in_one_write_and_one_conflict(feat):
    code = textwrap.dedent("""
        import json, sys, time
        sys.path.insert(0, sys.argv[1])
        from aisep import server as S, tools as T
        cfg, args = T.Config(repo=sys.argv[2]), json.loads(sys.argv[3])
        sys.stdin.readline()
        for _ in range(600):
            r = S.call(cfg, "view_set_layout", args)
            if not (r.is_error and r.structured_content["error"]["code"] == "LOCKED"):
                break
            time.sleep(0.1)
        print(json.dumps(r.structured_content))""")
    ps = [subprocess.Popen([PY, "-c", code, ROOT, str(feat), json.dumps(
        {"view": VIEW, "branch": "feat", "layout": obj(n), "ifMatch": "absent"})], stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, text=True) for n in (TWO, THREE)]
    for p in ps:
        p.stdin.write("go\n")
        p.stdin.flush()
    outs = [json.loads(p.communicate(timeout=180)[0]) for p in ps]
    won = [o for o in outs if "error" not in o]
    lost = [o["error"] for o in outs if "error" in o]
    assert len(won) == len(lost) == 1, outs
    assert lost[0]["code"] == "CONFLICT" and lost[0]["details"]["reason"] == "if-match-failed"
    assert sha(disk(feat)) == won[0]["etag"] == lost[0]["details"]["currentEtag"] and rev(feat) == won[0]["commit"]


def test_T1_locked_while_another_writer_holds_the_worktree(feat):
    before = state(feat)
    with writer.lock(str(feat)):
        e = err(feat)
    assert e["code"] == "LOCKED" and e["retryable"] is True and state(feat) == before
    ok(feat)


# ---------------------------------------------------------------- T2 refusals

def test_T2_1_default_branch(feat):
    e = refused(feat, "INVALID_ARGUMENT", "protected-branch", branch="main")
    assert "布局只能写在非默认分支上" in e["hint"] and "发布" not in e["hint"]


def _untracked_layout(r):
    put(r, "models/procurement/views/other.layout.json", "{}\n")


def _tracked_layout_not_staged(r):
    put(r, REL, text(THREE))


def _outside_models(r):
    put(r, "docs/x.md", "changed\n")


def _staged_only(r):
    put(r, "docs/x.md", "changed\n")
    git(r, "add", "--", "docs/x.md")
    put(r, "docs/x.md", "x\n")  # the disk equals HEAD, only the index differs


@pytest.mark.parametrize("change", [_untracked_layout, _tracked_layout_not_staged, _outside_models, _staged_only])
def test_T2_2_to_4_uncommitted_changes_anywhere(feat, change):
    r = ok(feat)
    change(feat)
    e = refused(feat, "DIRTY_WORKTREE", "dirty-worktree", layout=obj(THREE), ifMatch=r["etag"])
    assert e["details"]["paths"]


def test_T2_2_status_config_cannot_hide_untracked_files(feat):
    git(feat, "config", "status.showUntrackedFiles", "no")
    _untracked_layout(feat)
    refused(feat, "DIRTY_WORKTREE", "dirty-worktree")


@pytest.mark.parametrize("flag", ["--skip-worktree", "--assume-unchanged"])
@pytest.mark.parametrize("path", ["docs/x.md", REL])
def test_T2_2c_2d_changes_behind_index_flags(feat, flag, path):
    r = ok(feat)
    git(feat, "update-index", flag, "--", path)
    put(feat, path, b"agent's edit\n")
    assert git(feat, "status", "--porcelain", "-uall") == ""  # git status does not see it
    e = refused(feat, "DIRTY_WORKTREE", "index-flags", layout=obj(THREE), ifMatch=r["etag"])
    assert e["details"]["paths"] == [path] and disk(feat, path) == b"agent's edit\n"


def test_T2_disk_differs_from_tip_without_status_seeing_it(feat):
    """A filter attribute makes git status report nothing while the bytes on disk are not the committed ones."""
    r = ok(feat)
    put(feat, ".gitattributes", "*.layout.json text eol=crlf\n")
    commit_all(feat, "attributes")
    put(feat, REL, text(TWO).replace(b"\n", b"\r\n"))
    git(feat, "add", "--", REL)  # the blob stays the same (the filter turns CRLF into LF), only the stat data is refreshed
    assert git(feat, "status", "--porcelain", "-uall") == ""
    refused(feat, "DIRTY_WORKTREE", "disk-differs-from-tip", layout=obj(THREE), ifMatch=r["etag"])


def test_T2_4b_ignored_target(feat):
    with open(os.path.join(feat, ".gitignore"), "a") as f:
        f.write("*.layout.json\n")
    commit_all(feat, "ignore")
    refused(feat, "INVALID_ARGUMENT", "unsafe-path")
    put(feat, REL, text(ONE))  # an ignored file is invisible to git status
    refused(feat, "INVALID_ARGUMENT", "unsafe-path", ifMatch=sha(text(ONE)))


GOV = "models/other/governance/approval-1.ttl"


def test_T2_5_approval_of_another_model_after_the_merge_base(feat):
    put(feat, GOV, "# record\n")
    c = commit_all(feat, "approve")
    e = refused(feat, "WRITE_REJECTED", "approved-after-merge-base")
    assert e["details"]["paths"] == [GOV] and e["details"]["commits"] == [c]
    git(feat, "rm", "-q", GOV)  # added, then deleted again: the trees show nothing, the commits do
    git(feat, "commit", "-q", "-m", "undo")
    e = refused(feat, "WRITE_REJECTED", "approved-after-merge-base")
    assert e["details"]["commits"] == [c]


def test_T2_6_approval_by_rename(feat):
    git(feat, "switch", "-q", "main")
    put(feat, "models/other/draft.ttl", "# a record that will move\n" * 20)
    commit_all(feat, "draft on main")
    git(feat, "switch", "-q", "feat")
    git(feat, "rebase", "-q", "main")
    os.makedirs(os.path.join(feat, "models/other/governance"))
    git(feat, "mv", "models/other/draft.ttl", GOV)
    git(feat, "commit", "-q", "-m", "rename")
    assert git(feat, "diff", "-M", "--name-status", "main", "HEAD", "--", "models").startswith("R100")
    refused(feat, "WRITE_REJECTED", "approved-after-merge-base")


@pytest.mark.parametrize("config", [None, ("log.diffMerges", "off"), ("log.diffMerges", "first-parent")])
def test_T2_6b_approval_only_in_a_merge_commit_also_when_removed_again(feat, config):
    if config:
        git(feat, "config", *config)
    git(feat, "switch", "-q", "-c", "side", "main")
    put(feat, "docs/side.md", "s\n")
    commit_all(feat, "side")
    git(feat, "switch", "-q", "feat")
    git(feat, "merge", "-q", "--no-ff", "--no-commit", "side")
    put(feat, GOV, "# record\n")
    git(feat, "add", "--", GOV)
    git(feat, "commit", "-q", "-m", "merge with a record")
    refused(feat, "WRITE_REJECTED", "approved-after-merge-base")
    git(feat, "rm", "-q", GOV)
    git(feat, "commit", "-q", "-m", "undo")
    refused(feat, "WRITE_REJECTED", "approved-after-merge-base")


def test_T2_7_approval_already_on_main_does_not_refuse(repo):
    put(repo, "models/procurement/governance/approval-1.ttl", "# a comment, no record\n")
    commit_all(repo, "approval on main")
    git(repo, "switch", "-q", "-c", "feat")
    ok(repo)


def test_approval_tool_lock_and_layout_tool_exclude_each_other(feat, monkeypatch):
    """T1c: a record committed by the approval side right after this call started is seen (the checks run under the same
    lock); one committed during the write ends in STALE_HEAD, never in one commit with both."""
    def commits_a_record(w):
        put(feat, GOV, "# record\n")
        git(feat, "add", "--", GOV)
        git(feat, "commit", "-q", "-m", "approve", "--only", "--", GOV)
    monkeypatch.setattr(LW, "_before_commit", commits_a_record)
    tip = rev(feat)
    e = err(feat)
    assert (e["code"], e["details"]["reason"]) == ("STALE_HEAD", "concurrent-commit"), e
    assert rev(feat, "feat^") == tip and git(feat, "diff", "--name-only", "HEAD^", "HEAD") == GOV
    assert disk(feat) is None and git(feat, "status", "--porcelain") == ""
    monkeypatch.undo()
    refused(feat, "WRITE_REJECTED", "approved-after-merge-base")


# ---------------------------------------------------------------- T2-8: W switched to another branch

@pytest.mark.parametrize("kind", ["A", "M", "D"])
@pytest.mark.parametrize("target", ["main", "same-tip"])
def test_T2_8_worktree_switched_before_the_commit(repo, monkeypatch, kind, target):
    if kind != "A":
        put(repo, REL, text(TWO))
        commit_all(repo, "layout on main")
    git(repo, "switch", "-q", "-c", "feat")
    git(repo, "branch", "-q", "same-tip")
    before, files = git(repo, "for-each-ref"), state(repo)[4]
    monkeypatch.setattr(LW, "_before_commit", lambda w: git(repo, "switch", "-q", target))
    kw = {"A": {}, "M": dict(layout=obj(THREE), ifMatch=sha(text(TWO))), "D": dict(layout=None, ifMatch=sha(text(TWO)))}[kind]
    e = err(repo, **kw)
    assert (e["code"], e["details"]["reason"]) == ("CONFLICT", "worktree-switched"), e
    assert e["details"]["landedOn"] == [f"refs/heads/{target}"] and e["retryable"] is True
    assert git(repo, "for-each-ref") == before
    assert git(repo, "status", "--porcelain") == "" and state(repo)[4] == files
    assert lines(repo)[-1]["measured"]["files"] == []


def test_worktree_switched_while_the_model_is_read(feat, monkeypatch):
    real = LW._content

    def slow(*a):
        out = real(*a)
        git(feat, "switch", "-q", "main")
        return out
    monkeypatch.setattr(LW, "_content", slow)
    refs = git(feat, "for-each-ref")
    e = err(feat)
    assert (e["code"], e["details"]["reason"]) == ("CONFLICT", "worktree-switched")
    assert "commit" not in e["details"]  # noticed before anything was written, not taken back afterwards
    assert git(feat, "for-each-ref") == refs and disk(feat) is None and git(feat, "status", "--porcelain") == ""


def test_switched_to_detached_head_is_reported_not_taken_back(feat, monkeypatch):
    monkeypatch.setattr(LW, "_before_commit", lambda w: git(feat, "switch", "-q", "--detach"))
    refs = git(feat, "for-each-ref")
    e = err(feat)
    assert (e["code"], e["details"]["reason"], e["retryable"]) == ("CONFLICT", "commit-stacked", False)
    assert git(feat, "for-each-ref") == refs and e["details"]["commit"] == rev(feat)


def test_an_earlier_identical_save_on_another_branch_is_never_taken_back(feat, monkeypatch):
    """`other` holds a commit with the same file, content, subject and trailers from an earlier save. Ours lands on a
    detached HEAD and is then lost from sight: the earlier one must not be mistaken for it."""
    git(feat, "branch", "-q", "other")
    ok(feat)
    git(feat, "branch", "-q", "-f", "other", "feat")
    git(feat, "switch", "-q", "other")
    git(feat, "branch", "-q", "-f", "feat", "other^")
    git(feat, "switch", "-q", "feat")
    refs = git(feat, "for-each-ref")
    real = LW._layout_landed

    def lost(*a):
        git(feat, "switch", "-q", "--detach", "main")
        return real(*a)
    monkeypatch.setattr(LW, "_before_commit", lambda w: git(feat, "switch", "-q", "--detach"))
    monkeypatch.setattr(LW, "_layout_landed", lost)
    e = err(feat)
    assert (e["code"], e["details"]["reason"], e["details"]["landedOn"]) == ("CONFLICT", "commit-not-found", [])
    assert git(feat, "for-each-ref") == refs


def test_a_commit_of_another_worktree_is_never_taken_back(feat, tmp_path, monkeypatch):
    """A commit with the same file, content, subject and trailers appears on a branch checked out elsewhere, after this
    call's `git commit`; ours is lost from sight. Theirs must not be mistaken for it."""
    wt = tmp_path / "wt"
    git(feat, "worktree", "add", "-q", "-b", "other", str(wt))
    git(wt, "commit", "-q", "--allow-empty", "-m", "another parent")
    real, refs = LW._layout_landed, []

    def lost(*a):
        git(wt, "cherry-pick", rev(feat))
        git(feat, "switch", "-q", "--detach", "main")
        refs.append(git(feat, "for-each-ref"))
        return real(*a)
    monkeypatch.setattr(LW, "_before_commit", lambda w: git(feat, "switch", "-q", "--detach"))
    monkeypatch.setattr(LW, "_layout_landed", lost)
    e = err(feat)
    assert (e["code"], e["details"]["reason"], e["details"]["landedOn"]) == ("CONFLICT", "commit-not-found", [])
    assert git(feat, "for-each-ref") == refs[0] and disk(wt) == text(TWO)


def _stack_before_update_ref(monkeypatch, repo):
    """Someone else commits on the branch between finding our commit and moving the branch back."""
    real, stacked = gitio.git, []

    def racing(cwd, *args, **kw):
        if args[0] == "update-ref":
            stacked.append(git(repo, "commit-tree", "-p", args[1], "-m", "stacked", args[1] + "^{tree}"))
            git(repo, "update-ref", args[1], stacked[-1])
        return real(cwd, *args, **kw)
    monkeypatch.setattr(gitio, "git", racing)
    return stacked


def test_commit_stacked_on_a_misplaced_one_survives_the_take_back(feat, monkeypatch):
    monkeypatch.setattr(LW, "_before_commit", lambda w: git(feat, "switch", "-q", "main"))
    tip, stacked = rev(feat), _stack_before_update_ref(monkeypatch, feat)
    e = err(feat)
    assert (e["code"], e["details"]["reason"], e["retryable"]) == ("CONFLICT", "worktree-switched", False), e
    assert e["details"]["stuckOn"] == ["refs/heads/main"] and stacked == [rev(feat, "main")]
    assert rev(feat, "main^") == e["details"]["commit"] and rev(feat, "feat") == tip


def test_commit_stacked_after_a_concurrent_one_survives_the_take_back(feat, monkeypatch):
    monkeypatch.setattr(LW, "_before_commit", lambda w: git(feat, "commit", "-q", "--allow-empty", "-m", "agent", "--only"))
    tip, stacked = rev(feat), _stack_before_update_ref(monkeypatch, feat)
    e = err(feat)
    assert (e["code"], e["details"]["reason"], e["retryable"]) == ("CONFLICT", "commit-stacked", False), e
    assert stacked == [rev(feat, "feat")] and rev(feat, "feat^") == e["details"]["commit"] and rev(feat, "feat~3") == tip


@pytest.mark.parametrize("trailer", ["AISEP-Tool", "AISEP-View"])
def test_hook_dropping_a_trailer_is_not_reported_as_saved(feat, trailer):
    hook(feat, f'grep -v "^{trailer}:" "$1" > "$1.new"; mv "$1.new" "$1"\n', "commit-msg")
    e = err(feat)
    assert (e["code"], e["details"]["reason"], e["retryable"]) == ("CONFLICT", "commit-not-found", False), e


@pytest.mark.parametrize("key, value", [("ifmissing", "doNothing"), ("separators", "="), ("separators", "=:")])
def test_trailer_config_of_the_repository_is_ignored(feat, key, value):
    git(feat, "config", f"trailer.{key}", value)
    r = ok(feat)
    assert r["commit"] == rev(feat, "feat") and git(feat, "log", "-1", "--format=%B").splitlines()[2:] == [
        "AISEP-Tool: view_set_layout", f"AISEP-View: {VIEW}"]


@pytest.mark.parametrize("token", ["AISEP-Tool", "AISEP-View"])
def test_per_token_trailer_config_is_never_reported_as_saved(feat, token):
    """trailer.<name>.* of one token overrides the global keys the tool fixes, so the commit lacks that trailer. The tool
    must not say saved nor take the commit back: it stays on the branch for a human (known limit, #222)."""
    git(feat, "config", "trailer.own.key", token)
    git(feat, "config", "trailer.own.ifmissing", "doNothing")
    tip = rev(feat)
    e = err(feat)
    assert (e["code"], e["details"]["reason"], e["retryable"]) == ("CONFLICT", "commit-not-found", False), e
    assert rev(feat, "feat^") == tip and git(feat, "log", "-1", "--format=%B", "feat").count(token + ":") == 0
    assert git(feat, "diff", "--name-only", "feat^", "feat") == REL and disk(feat) == text(TWO)


def test_post_commit_hook_stacking_a_commit_is_left_for_a_human(feat):
    hook(feat, 'rm -f "$0"; git commit -q --allow-empty -m stacked\n', "post-commit")
    tip = rev(feat)
    e = err(feat)
    assert (e["code"], e["details"]["reason"], e["retryable"]) == ("CONFLICT", "commit-stacked", False)
    assert rev(feat, "feat~2") == tip and e["details"]["commit"] == rev(feat, "feat^")


def test_hook_rewriting_the_file_is_not_reported_as_saved(feat):
    hook(feat, f"printf x >> {REL}; git add -- {REL}\n")
    e = err(feat)
    assert e["code"] == "CONFLICT" and e["details"]["reason"] == "commit-not-found" and e["retryable"] is False


def test_detached_head(feat):
    """`branch` is found by its worktree, so detaching happens between finding and locking."""
    real = gitio.locate_worktree

    def locate(*a):
        w = real(*a)
        git(feat, "switch", "-q", "--detach")
        return w
    with pytest.MonkeyPatch.context() as m:
        m.setattr(gitio, "locate_worktree", locate)
        assert err(feat)["code"] == "DETACHED_HEAD"


def test_branch_without_a_worktree(feat):
    git(feat, "branch", "-q", "idle")
    before = state(feat)
    assert err(feat, branch="idle")["code"] == "BRANCH_NOT_CHECKED_OUT"
    assert err(feat, branch="no-such")["code"] == "INVALID_ARGUMENT"
    assert err(feat, branch="refs/heads/feat")["code"] == "INVALID_ARGUMENT"
    assert state(feat) == before


# ---------------------------------------------------------------- rollback

ROLLBACK = {"A": {}, "M": dict(layout=obj(THREE), ifMatch=sha(text(TWO))), "D": dict(layout=None, ifMatch=sha(text(TWO)))}


@pytest.mark.parametrize("kind", ["A", "M", "D"])
def test_commit_refused_by_a_hook_rolls_back(feat, kind):
    if kind != "A":
        ok(feat)
    hook(feat, "echo no; exit 1\n")
    e = refused(feat, "COMMIT_FAILED", None, **ROLLBACK[kind])
    assert "no" in e["details"]["output"] and e["retryable"] is False and "residualPaths" not in e["details"]
    assert lines(feat)[-1]["measured"]["files"] == []


@pytest.mark.parametrize("kind", ["A", "M", "D"])
def test_hook_changing_another_file_is_listed_not_touched(feat, kind):
    if kind != "A":
        ok(feat)
    hook(feat, "echo edited > docs/x.md; exit 1\n")
    before = disk(feat)
    e = err(feat, **ROLLBACK[kind])
    assert e["code"] == "COMMIT_FAILED" and e["details"]["residualPaths"] == ["docs/x.md"] and e["retryable"] is False
    assert disk(feat) == before and disk(feat, "docs/x.md") == b"edited\n"
    assert git(feat, "status", "--porcelain").split() == ["M", "docs/x.md"]


@pytest.mark.parametrize("kind", ["A", "M", "D"])
def test_index_lock_is_retryable_after_the_rollback(feat, kind, monkeypatch):
    if kind != "A":
        ok(feat)
    lock = os.path.join(feat, ".git", "index.lock")
    refs, was = git(feat, "for-each-ref"), disk(feat)
    real = LW._write

    def write(*a):
        real(*a)
        open(lock, "x").close()
    monkeypatch.setattr(LW, "_write", write)
    e = err(feat, **ROLLBACK[kind])
    os.remove(lock)
    assert e["code"] == "COMMIT_FAILED" and e["retryable"] is True, e
    assert disk(feat) == was and git(feat, "for-each-ref") == refs and git(feat, "status", "--porcelain") == ""


@pytest.mark.parametrize("kind", ["A", "M", "D"])
def test_concurrent_commit_is_kept_and_ours_taken_back(feat, monkeypatch, kind):
    if kind != "A":
        ok(feat)
    was = disk(feat)

    def agent(w):
        put(feat, "docs/agent.md", "a\n")
        git(feat, "add", "--", "docs/agent.md")
        git(feat, "commit", "-q", "-m", "agent", "--only", "--", "docs/agent.md")
    monkeypatch.setattr(LW, "_before_commit", agent)
    tip = rev(feat)
    e = err(feat, **ROLLBACK[kind])
    assert (e["code"], e["details"]["reason"]) == ("STALE_HEAD", "concurrent-commit"), e
    assert git(feat, "log", "-1", "--format=%s", "feat") == "agent" and rev(feat, "feat^") == tip
    assert disk(feat) == was and git(feat, "status", "--porcelain") == ""


def test_file_changed_by_someone_else_is_kept(feat):
    ok(feat)
    hook(feat, f"printf theirs > {REL}; exit 1\n")
    e = err(feat, **ROLLBACK["M"])
    assert (e["code"], e["details"]["reason"], e["retryable"]) == ("CONFLICT", "file-kept", False)
    assert disk(feat) == b"theirs" and git(feat, "status", "--porcelain").split() == ["M", REL]
    (f,) = lines(feat)[-1]["measured"]["files"]
    assert f["after"] == "sha256:" + sha(text(THREE))


def test_file_changed_before_the_commit_is_kept_and_not_committed(feat, monkeypatch):
    monkeypatch.setattr(LW, "_before_commit", lambda w: put(feat, REL, b"theirs"))
    tip = rev(feat)
    e = err(feat)
    assert (e["code"], e["details"]["reason"], e["details"]["cause"]) == ("CONFLICT", "file-kept", "changed-before-commit")
    assert rev(feat) == tip and disk(feat) == b"theirs" and git(feat, "status", "--porcelain").split() == ["??", REL]


def test_file_taken_by_an_agents_commit_is_left_alone(feat, monkeypatch):
    ok(feat)
    monkeypatch.setattr(LW, "_before_commit", lambda w: git(feat, "commit", "-q", "-am", "agent takes it"))
    e = err(feat, **ROLLBACK["M"])
    assert (e["code"], e["details"]["reason"], e["retryable"]) == ("CONFLICT", "taken-by-other-commit", False)
    assert e["details"]["takenByCommit"] == rev(feat) and disk(feat) == text(THREE)
    assert git(feat, "log", "-1", "--format=%s") == "agent takes it" and git(feat, "status", "--porcelain") == ""


@pytest.mark.parametrize("kind", ["M", "D"])
def test_a_staged_change_of_someone_else_is_not_swept_in(feat, monkeypatch, kind):
    """S0 probe ②: `commit --only` of a changed and of a deleted file leaves what an agent staged meanwhile alone."""
    ok(feat)

    def stage(w):
        put(feat, "docs/x.md", "staged\n")
        git(feat, "add", "--", "docs/x.md")
    monkeypatch.setattr(LW, "_before_commit", stage)
    r = ok(feat, **ROLLBACK[kind])
    assert r["commit"] == rev(feat) and git(feat, "diff", "--name-only", "HEAD^", "HEAD") == REL
    assert git(feat, "diff", "--cached", "--name-only") == "docs/x.md"


# ---------------------------------------------------------------- arguments, paths, the view

@pytest.mark.parametrize("change, reason", [
    (lambda o: o["nodes"][P + "quotation"].update(x=1.0), "layout-schema"),
    (lambda o: o["nodes"][P + "quotation"].update(x=True), "layout-schema"),
    (lambda o: o["nodes"][P + "quotation"].update(x=-1), "layout-schema"),
    (lambda o: o["nodes"][P + "quotation"].update(x=20001), "layout-schema"),
    (lambda o: o["nodes"][P + "quotation"].update(color="red"), "layout-schema"),
    (lambda o: o["nodes"].update({"not an iri": {"x": 0, "y": 0, "w": 0, "h": 0}}), "layout-schema"),
    (lambda o: o.update(format="aisep-layout/2"), "layout-schema"),
    (lambda o: o.update(note="free text"), "layout-schema"),
    (lambda o: o.update(view=CVIEW), "view-mismatch")])
def test_layout_argument(feat, change, reason):
    lay = obj(TWO)
    change(lay)
    refused(feat, "INVALID_ARGUMENT", reason, layout=lay)


@pytest.mark.parametrize("m", ["", "A" * 64, "0" * 63, "absent\n", "unsafe", "0" * 64 + "\n"])
def test_if_match_shape(feat, m):
    before = state(feat)
    assert err(feat, ifMatch=m)["code"] == "INVALID_ARGUMENT"
    assert state(feat) == before


def test_view_argument(feat):
    before = state(feat)
    for v in (P + "quotation", P + "View-x", "https://x.example/view-a", "procurement:view-quote-approval-app-usage",
              P + "view-Quote", P + "../x/view-a", P + "view-a/../b"):
        e = err(feat, view=v, layout=None)
        assert (e["code"], e["details"]["reason"]) == ("INVALID_ARGUMENT", "view-name-unsupported"), (v, e)
    assert err(feat, view=P + "view-no-such", layout=None)["code"] == "ELEMENT_NOT_FOUND"
    assert state(feat) == before


def test_view_kinds(feat):
    head = ("@prefix skos: <http://www.w3.org/2004/02/skos/core#> .\n@prefix arch: <https://meta.linked.archi/core#> .\n"
            "@prefix umlvp: <https://meta.linked.archi/uml/viewpoints#> .\n"
            "@prefix am4vp: <https://meta.linked.archi/archimate4/viewpoints#> .\n"
            f"@prefix : <{P}> .\n\n")
    from aisep import diagram_uml
    body = ('a arch:Diagram ; arch:inModel <%s> ; arch:viewConformsToViewpoint <%s> ; skos:prefLabel "v"@zh .\n')
    put(feat, "models/procurement/views/uml.ttl", head + ":view-uml " + body % (P, diagram_uml.UMLVP + "ClassDiagram"))
    put(feat, "models/procurement/views/elsewhere.ttl", head + ":view-moved " + body % (P, "https://meta.linked.archi/archimate4/viewpoints#LayeredViewpoint"))
    put(feat, "models/procurement/views/element.ttl",
        head + f':view-element a <https://meta.linked.archi/archimate4/onto#BusinessObject> ; arch:inModel <{P}> ; skos:prefLabel "e"@zh .\n')
    commit_all(feat, "views")
    refused(feat, "INVALID_ARGUMENT", "view-notation-unsupported", view=P + "view-uml", layout=None)
    refused(feat, "INVALID_ARGUMENT", "view-notation-unsupported", view=P + "view-element", layout=None)
    refused(feat, "INVALID_ARGUMENT", "view-name-unsupported", view=P + "view-moved", layout=None)


def test_symlinks_are_refused(feat, tmp_path):
    target = tmp_path / "secret"
    target.write_text("secret-bytes")
    os.symlink(target, os.path.join(feat, REL))
    commit_all(feat, "file symlink")
    e = refused(feat, "INVALID_ARGUMENT", "unsafe-path")
    assert "secret-bytes" not in json.dumps(e) and target.read_text() == "secret-bytes"
    refused(feat, "INVALID_ARGUMENT", "unsafe-path", ifMatch=sha(b"secret-bytes"))


def test_symlinked_views_directory_is_refused(feat):
    os.rename(os.path.join(feat, "models/procurement/views"), os.path.join(feat, "elsewhere"))
    os.symlink("../../elsewhere", os.path.join(feat, "models/procurement/views"))
    commit_all(feat, "directory symlink")
    before = state(feat)
    e = err(feat)
    assert (e["code"], e["details"].get("reason")) == ("INVALID_ARGUMENT", "unsafe-path"), e
    assert state(feat) == before


def test_model_links_out_of_the_repository_do_not_stop_the_write(feat, tmp_path):
    """The tip is read as a snapshot (test_ref_symlinks.py): unrelated links under models/ that leave the repository
    neither fail the write, nor are followed, nor change; the commit holds the one layout file. The target itself
    being a link stays unsafe-path, and a link that is a model file stays PARSE_FAILED."""
    (tmp_path / "outdir").mkdir()
    (tmp_path / "outdir/secret.ttl").write_text("secret-bytes")
    links = {"models/procurement/notes.md": str(tmp_path / "outdir/secret.ttl"),
             "models/procurement/up.md": "../../../outdir/secret.ttl", "models/linkdir": str(tmp_path / "outdir")}
    for rel, to in links.items():
        os.symlink(to, os.path.join(feat, rel))
    commit_all(feat, "links out")
    tip = rev(feat)
    r = ok(feat)
    assert (r["file"], r["commit"], rev(feat), rev(feat, "HEAD^")) == (REL, rev(feat), r["commit"], tip)
    assert git(feat, "diff", "--raw", "--no-renames", "--no-abbrev", tip, "HEAD").split()[:2] == [":000000", "100644"]
    assert git(feat, "diff", "--name-status", "--no-renames", tip, "HEAD") == f"A\t{REL}"
    assert disk(feat) == text(TWO) and git(feat, "status", "--porcelain", "-uall") == ""
    assert {rel: os.readlink(os.path.join(feat, rel)) for rel in links} == links
    assert os.listdir(tmp_path / "outdir") == ["secret.ttl"] and (tmp_path / "outdir/secret.ttl").read_text() == "secret-bytes"
    for code, reason, rel, kw in (("INVALID_ARGUMENT", "unsafe-path", REL, {"ifMatch": r["etag"]}),
                                  ("PARSE_FAILED", None, "models/procurement/zlink.ttl", {"ifMatch": r["etag"], "layout": obj(THREE)})):
        if rel == REL:
            os.remove(os.path.join(feat, rel))
        os.symlink(tmp_path / "outdir/secret.ttl", os.path.join(feat, rel))
        commit_all(feat, "link")
        assert "secret-bytes" not in json.dumps(refused(feat, code, reason, **kw))
        git(feat, "revert", "--no-edit", "HEAD")


def test_executable_file_in_the_tree_is_refused(feat):
    put(feat, REL, text(ONE))
    os.chmod(os.path.join(feat, REL), 0o755)
    commit_all(feat, "executable")
    refused(feat, "INVALID_ARGUMENT", "unsafe-path", ifMatch=sha(text(ONE)))


def test_parse_failure_on_the_branch(feat):
    put(feat, "models/procurement/broken.ttl", "this is not turtle")
    commit_all(feat, "broken")
    before = state(feat)
    assert err(feat)["code"] == "PARSE_FAILED" and state(feat) == before


# ---------------------------------------------------------------- what hides something is refused (Q4)

def test_occluded_member(feat):
    e = refused(feat, "WRITE_REJECTED", "layout-occludes-member",
                layout=obj({"quotation": (100, 100), "procurementManager": (101, 100)}))
    assert sorted(e["details"]["iris"]) == [P + "procurementManager", P + "quotation"]
    lay = obj({"quotation": (100, 100), "procurementManager": (101, 100)})
    lay["nodes"][P + "quotation"].update(w=400, h=300)  # the larger box covers the smaller one: [covered, covering]
    e = refused(feat, "WRITE_REJECTED", "layout-occludes-member", layout=lay)
    assert e["details"]["iris"] == [P + "procurementManager", P + "quotation"]


def test_hidden_relationship_names_its_ends(feat):
    """quoteApproval accesses quotation; the two boxes touch, so the line has no length."""
    e = refused(feat, "WRITE_REJECTED", "layout-hides-relationship",
                layout=obj({"quoteApproval": (100, 100), "quotation": (100, 154)}))
    assert e["details"]["iris"] == [P + "quoteApproval", P + "quotation"]
    assert e["details"]["problems"][0]["relationships"] == [P + "rel-quoteApproval-accesses-quotation"]


def test_sparse_layout(feat):
    e = refused(feat, "WRITE_REJECTED", "layout-too-sparse",
                layout=obj({"quotation": (0, 0), "procurementManager": (20000, 0)}))
    assert e["details"]["iris"] == [P + "procurementManager"] or e["details"]["iris"] == [P + "quotation"]
    assert {i for p in e["details"]["problems"] for i in p["iris"]} == {P + "quotation", P + "procurementManager"}


def test_size_zero_is_judged_at_the_drawn_size(feat):
    lay = obj({"quotation": (100, 100), "procurementManager": (110, 110)})
    for n in lay["nodes"].values():
        n.update(w=0, h=0)
    refused(feat, "WRITE_REJECTED", "layout-occludes-member", layout=lay)


def test_other_geometry_only_warns(feat):
    r = ok(feat, layout=obj({"quotation": (100, 100), "procurementManager": (250, 140)}))
    assert any(w.startswith("[layout-overlap] ") for w in r["warnings"]) and r["commit"]


def test_warnings_and_etag_agree_with_the_gate_and_the_renderer_side(feat):
    r = ok(feat)
    g = S.call(cfg(feat), "model_gate", {"ref": "feat"}).structured_content
    mine = [f["message"] for f in g["findings"] if f["file"] == REL]
    assert sorted(f"[{m.split('] ', 1)[0][1:]}] {m.split(': ', 1)[1]}" for m in mine) == sorted(r["warnings"])
    assert g["result"] == "PASS"
    with T.loaded(cfg(feat), ref="feat") as (_, source):
        info, nodes, _w = L.load(gitio.layout_files(source["repo"], source["commit"]), VIEW)
    assert info["etag"] == r["etag"] and info["source"] == "file" and set(nodes) == set(obj(TWO)["nodes"])


# ---------------------------------------------------------------- T7, T7b, audit

P2_WORKBENCH = {"model_query", "model_findings", "model_gate", "model_impact", "model_diff", "model_branches",
                "model_call_log", "governance_record_approval", "model_list_views", "model_render_view",
                "model_list_actions"}  # the workbench profile before P3, from docs/mcp-interface.md §4


def test_T7_workbench_profile_gains_exactly_this_tool(repo):
    async def listing():
        p = StdioServerParameters(command=PY, args=["-m", "aisep.server", "--transport", "stdio", "--profile", "workbench",
                                                    "--allow-root", str(repo), "--repo", str(repo)], cwd=ROOT,
                                  env=dict(os.environ, PYTHONPATH=ROOT))
        async with Client(p) as c:
            return (await c.list_tools()).tools
    listed = {t.name: t for t in anyio.run(listing)}
    assert set(listed) - P2_WORKBENCH == {"view_set_layout"} and P2_WORKBENCH <= set(listed)
    assert {n for n, t in listed.items() if not t.annotations.read_only_hint} == {"governance_record_approval", "view_set_layout"}
    s = listed["view_set_layout"].input_schema
    assert set(s["properties"]) == {"view", "branch", "layout", "ifMatch", "repo"}
    assert sorted(s["required"]) == ["branch", "ifMatch", "layout", "view"]
    assert "view_set_layout" in S.listed("agent")


def test_error_codes_are_existing_ones(repo):
    enum = set(S.TOOLS["view_set_layout"][3]["oneOf"][1]["properties"]["error"]["properties"]["code"]["enum"])
    assert enum == set(errors.LAYOUT_CODES) and enum <= S.BASE_CODES


def test_T7b_repo_outside_the_servers_repository(feat, tmp_path, template):
    other = tmp_path / "other"
    shutil.copytree(template, other)
    init_repo(other)
    commit_all(other, "o")
    git(other, "switch", "-q", "-c", "feat")
    before = state(other)
    refused(feat, "INVALID_ARGUMENT", "repo-outside-server", repo=str(other))
    assert state(other) == before


def test_audit_one_line_per_call_and_no_free_text(feat):
    n = len(lines(feat))
    r = ok(feat)
    ok(feat, ifMatch=r["etag"])                                     # unchanged
    err(feat, layout=obj(THREE))                                    # CONFLICT
    err(feat, branch="main")                                        # INVALID_ARGUMENT before a worktree is known
    err(feat, layout=obj({"quotation": (100, 100), "procurementManager": (101, 100)}), ifMatch=r["etag"])
    r5 = ok(feat, layout=None, ifMatch=r["etag"])
    got = [x["measured"] for x in lines(feat)[n:]]
    assert [m["outcome"] for m in got] == ["ok", "ok", "CONFLICT", "INVALID_ARGUMENT", "WRITE_REJECTED", "ok"]
    assert all(m["tool"] == "view_set_layout" and m["request"]["dryRun"] is None and m["request"]["planDigestGiven"] is None
               and m["request"]["iris"] == [VIEW] and "approval" not in m for m in got)
    assert got[0]["files"] == [{"path": REL, "before": None, "after": "sha256:" + sha(text(TWO))}]
    assert [m["files"] for m in got[1:5]] == [[]] * 4 and got[3]["target"] is None
    assert got[0]["target"] == {"worktree": str(os.path.realpath(feat)), "branch": "feat", "head": r["commit"]}
    assert got[5]["files"] == [{"path": REL, "before": "sha256:" + sha(text(TWO)), "after": None}]
    assert got[5]["target"]["head"] == r5["commit"]
    assert "view_set_layout" in calllog.AUDITED and "view_set_layout" not in calllog.DRY_RUN_TOOLS


def test_never_an_approval(feat):
    r = ok(feat)
    assert "AISEP-Evidence" not in git(feat, "log", "-1", "--format=%B", r["commit"])
    with open(os.path.join(ROOT, "aisep", "layout_write.py"), encoding="utf-8") as f:
        assert "governance_record_approval" not in f.read()
    assert approval._adds_only(str(feat), r["commit"], os.path.basename(REL)) is False


# ---------------------------------------------------------------- an unlistable file set; an unreadable file

needs_permissions = pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
VIEWS, PROC = "models/procurement/views", "models/procurement"
NTTL = "@prefix : <https://aisep.example/model/procurement/> .\n"


def _dir_mode(rel, mode, layout_rel=REL):
    """rel gets `mode`; layout_rel (None: none) is committed first; ifMatch is REL's etag."""
    def setup(f, tmp_path, monkeypatch):
        if layout_rel:
            put(f, layout_rel, text(ONE, VIEW if layout_rel == REL else CVIEW))
            commit_all(f, "layout")
        return sha(text(ONE)) if layout_rel == REL else "absent", [(os.path.join(f, rel), mode)]
    return setup


def _sub(mode, tracked):
    def setup(f, tmp_path, monkeypatch):
        put(f, PROC + "/sub/n.ttl", NTTL)
        if tracked:
            commit_all(f, "sub")
        return "absent", [(os.path.join(f, PROC, "sub"), mode)]
    return setup


def _other_views_0600(f, tmp_path, monkeypatch):  # only a committed layout file: the .ttl set is complete
    put(f, "models/other/views/a.layout.json", "not json")
    commit_all(f, "other")
    return "absent", [(os.path.join(f, "models/other/views"), 0o600)]


def _gitignore_000(f, tmp_path, monkeypatch):  # committed and in effect: ign.ttl is ignored until git cannot read it
    put(f, PROC + "/ign.ttl", NTTL)
    put(f, PROC + "/.gitignore", "ign.ttl\n")
    git(f, "add", "--", PROC + "/.gitignore")
    git(f, "commit", "-q", "-m", "ignore")
    return "absent", [(os.path.join(f, PROC, ".gitignore"), 0)]


def _global_ignore_dir_000(f, tmp_path, monkeypatch):  # no file is ignored by it: git still warns, the set is refused
    home = tmp_path / "home"
    (home / ".config" / "git").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    for k in ("XDG_CONFIG_HOME", "GIT_CONFIG_GLOBAL"):
        monkeypatch.delenv(k, raising=False)
    return "absent", [(str(home / ".config"), 0)]


# case -> (setup, details expected): on the target's path (it would read the file through a directory it cannot read),
# elsewhere under models/ (#270: it wrote), and a rule file
UNLISTABLE = {
    "views-000-layout": (_dir_mode(VIEWS, 0), (VIEWS + "/", "directory")),
    "views-0600-layout": (_dir_mode(VIEWS, 0o600), (VIEWS + "/procurement-platform-containers.ttl", "path")),
    "views-0311-layout": (_dir_mode(VIEWS, 0o311), (VIEWS + "/", "directory")),
    "views-000-no-layout": (_dir_mode(VIEWS, 0, None), (VIEWS + "/", "directory")),
    "views-0600-no-layout": (_dir_mode(VIEWS, 0o600, None), (VIEWS + "/procurement-platform-containers.ttl", "path")),
    "views-0311-no-layout": (_dir_mode(VIEWS, 0o311, None), (VIEWS + "/", "directory")),
    # a layout file sorted before the first .ttl of views/: the .ttl set is refused first, as model_render_view does
    "views-0600-layout-sorted-first": (_dir_mode(VIEWS, 0o600, CREL), (VIEWS + "/procurement-platform-containers.ttl",
                                                                        "path")),
    "procurement-000": (_dir_mode(PROC, 0), (PROC + "/", "directory")),
    "procurement-0600": (_dir_mode(PROC, 0o600), (PROC + "/.gitignore", "rule-file")),
    "procurement-0311": (_dir_mode(PROC, 0o311), (PROC + "/", "directory")),
    "sub-0311-untracked": (_sub(0o311, False), (PROC + "/sub/", "directory")),
    "sub-000-tracked": (_sub(0, True), (PROC + "/sub/", "directory")),
    "other-views-0600": (_other_views_0600, ("models/other/views/a.layout.json", "path")),
    "gitignore-000": (_gitignore_000, (PROC + "/.gitignore", "rule-file")),
    "global-ignore-dir-000": (_global_ignore_dir_000, ("{home}/.config/git/ignore", "rule-file")),
}


def _broken(f, tmp_path, monkeypatch, setup):
    """(ifMatch, state with every permission in place, chmod back): the state is taken before the permissions go, as
    state() under them would see a partial tree."""
    good, modes = setup(f, tmp_path, monkeypatch)
    before = state(f)
    for p, mode in modes:
        os.chmod(p, mode)

    def back():
        for p, _ in modes:
            os.chmod(p, 0o755 if os.path.isdir(p) else 0o644)
    return good, before, back


@needs_permissions
@pytest.mark.parametrize("case", list(UNLISTABLE))
def test_an_unlistable_workspace_is_refused_as_model_render_view_refuses_it(feat, tmp_path, monkeypatch, case):
    """§3.3: PARSE_FAILED unlistable, the whole error (message, details, hint) the same as model_render_view's in the
    same state; nothing written (refs, status, every file's bytes, taken with the permissions back); and with the
    permissions back the same call writes (or, where the directory hid an untracked file, is DIRTY_WORKTREE), so the
    refusal came from them."""
    setup, (file, source) = UNLISTABLE[case]
    good, before, back = _broken(feat, tmp_path, monkeypatch, setup)
    try:
        render = S.logged_call(cfg(feat), RUN, "model_render_view", {"view": VIEW})
        e = err(feat, ifMatch=good)
    finally:
        back()
    assert state(feat) == before
    assert render.is_error and e == render.structured_content["error"]
    assert (e["code"], e["details"]) == ("PARSE_FAILED", {"file": file.replace("{home}", str(tmp_path / "home")),
                                                          "reason": "unlistable", "error": "EACCES", "source": source})
    if case == "sub-0311-untracked":  # what the directory hid: an untracked file, which git status sees once it can
        e = refused(feat, "DIRTY_WORKTREE", "dirty-worktree", ifMatch=good)
        assert e["details"]["paths"] == [PROC + "/sub/n.ttl"]
        return
    r = ok(feat, ifMatch=good)
    assert r["commit"] == rev(feat) and git(feat, "diff", "--name-only", "HEAD^", "HEAD") == REL


def _views_loop(f):  # views/ replaced by a link to itself: its tracked files cannot be lstat'ed (ELOOP)
    shutil.rmtree(os.path.join(f, VIEWS))
    os.symlink("views", os.path.join(f, VIEWS))
    return VIEWS + "/procurement-platform-containers.ttl", "path"


def _linked_gitignore(f):  # git reads a directory's .gitignore without following a symlink (ELOOP)
    put(f, "rules", "ign.ttl\n")
    put(f, PROC + "/ign.ttl", NTTL)
    os.symlink("../../rules", os.path.join(f, PROC, ".gitignore"))
    return PROC + "/.gitignore", "rule-file"


@pytest.mark.parametrize("setup", [_views_loop, _linked_gitignore], ids=["views-loop", "linked-gitignore"])
def test_an_eloop_workspace_is_refused_as_model_render_view_refuses_it(feat, setup):
    """Another errno than EACCES, no permission involved: the same whole error as model_render_view's (each state is
    also an uncommitted change, DIRTY_WORKTREE before)."""
    file, source = setup(feat)
    render = S.logged_call(cfg(feat), RUN, "model_render_view", {"view": VIEW})
    e = refused(feat, "PARSE_FAILED", "unlistable")
    assert render.is_error and e == render.structured_content["error"]
    assert e["details"] == {"file": file, "reason": "unlistable", "error": "ELOOP", "source": source}


@needs_permissions
def test_the_ttl_set_is_refused_before_the_layout_files(feat):
    """Both sets cannot be known in full (sub/ for the .ttl set, other/views for a layout file only): the .ttl set's
    refusal comes first, as in model_render_view and gate."""
    _sub(0o311, False)(feat, None, None)
    _other_views_0600(feat, None, None)
    modes = [(os.path.join(feat, PROC, "sub"), 0o311), (os.path.join(feat, "models/other/views"), 0o600)]
    for p, mode in modes:
        os.chmod(p, mode)
    try:
        render = S.logged_call(cfg(feat), RUN, "model_render_view", {"view": VIEW})
        gate = S.logged_call(cfg(feat), RUN, "model_gate", {})
        e = err(feat)
    finally:
        for p, _ in modes:
            os.chmod(p, 0o755)
    assert e == render.structured_content["error"] == gate.structured_content["error"]
    assert e["details"] == {"file": PROC + "/sub/", "reason": "unlistable", "error": "EACCES", "source": "directory"}


@needs_permissions
def test_a_parse_failure_does_not_come_before_an_unlistable_layout_file(feat):
    """Limit of "the same as model_render_view": with a .ttl that does not parse and only a layout file that cannot be
    told, model_render_view answers the parse failure (it parses before it lists the layout files); view_set_layout
    answers the unlistable layout file, as gate does."""
    put(feat, PROC + "/broken.ttl", "this is not turtle")
    commit_all(feat, "broken")
    _other_views_0600(feat, None, None)
    d = os.path.join(feat, "models/other/views")
    os.chmod(d, 0o600)
    try:
        render = S.logged_call(cfg(feat), RUN, "model_render_view", {"view": VIEW})
        gate = S.logged_call(cfg(feat), RUN, "model_gate", {})
        e = err(feat)
    finally:
        os.chmod(d, 0o755)
    r = render.structured_content["error"]
    assert (r["code"], r["details"]["files"]) == ("PARSE_FAILED", [PROC + "/broken.ttl"])
    assert e == gate.structured_content["error"]
    assert e["details"] == {"file": "models/other/views/a.layout.json", "reason": "unlistable", "error": "EACCES",
                            "source": "path"}


@needs_permissions
def test_an_unlistable_workspace_comes_before_a_dirty_one(feat):
    """§5.20 step 4: the file sets are listed first: with an untracked file and an index flag as well, the answer is
    still PARSE_FAILED unlistable (each of the two alone is DIRTY_WORKTREE, the intermediate values)."""
    put(feat, "docs/new.md", "n\n")
    assert refused(feat, "DIRTY_WORKTREE", "dirty-worktree")["details"]["paths"] == ["docs/new.md"]
    os.remove(os.path.join(feat, "docs/new.md"))
    git(feat, "update-index", "--skip-worktree", "docs/x.md")
    assert refused(feat, "DIRTY_WORKTREE", "index-flags")["details"]["paths"] == ["docs/x.md"]
    put(feat, "docs/new.md", "n\n")
    before = state(feat)
    os.chmod(os.path.join(feat, VIEWS), 0)
    try:
        e = err(feat)
    finally:
        os.chmod(os.path.join(feat, VIEWS), 0o755)
    assert state(feat) == before
    assert (e["code"], e["details"]) == ("PARSE_FAILED", {"file": VIEWS + "/", "reason": "unlistable", "error": "EACCES",
                                                          "source": "directory"})


@needs_permissions
@pytest.mark.parametrize("tracked", [False, True], ids=["0311-untracked", "000-tracked"])
def test_outside_models_an_unreadable_directory_does_not_stop_the_write(feat, tracked):
    """Limit (§5.20 step 4): only the file sets under models/ are checked; git status exits 0 on docs/sub and only
    warns, so the write goes on and commits the one layout file (docs/sub is left as it is)."""
    put(feat, "docs/sub/n.md", "x\n")
    if tracked:
        commit_all(feat, "docs sub")
    d = os.path.join(feat, "docs/sub")
    os.chmod(d, 0 if tracked else 0o311)
    try:
        warned = gitio.git(str(feat), "status", "--porcelain", "-uall", env=gitio._c_locale())
        gitio.model_files(str(feat))  # the intermediate value: the check this case passes
        tip = rev(feat)
        r = ok(feat)
    finally:
        os.chmod(d, 0o755)
    assert warned[0] == 0 and ("could not open directory 'docs/sub/'" if not tracked else "docs/sub/n.md") in warned[2]
    assert r["commit"] == rev(feat) and rev(feat, "HEAD^") == tip
    assert git(feat, "diff", "--name-status", "HEAD^", "HEAD") == f"A\t{REL}"
    assert git(feat, "status", "--porcelain", "-uall") == ("" if tracked else "?? docs/sub/n.md")


@needs_permissions
@pytest.mark.parametrize("mode", [0o444, None], ids=["0444", "644"])
def test_a_readable_target_is_written(feat, mode):
    """Controls of the refusals above: a committed target that is read-only, or plain, is written as before."""
    put(feat, REL, text(ONE))
    commit_all(feat, "layout")
    if mode is not None:
        os.chmod(os.path.join(feat, REL), mode)
    r = ok(feat, ifMatch=sha(text(ONE)))
    assert r["commit"] == rev(feat) and disk(feat) == text(TWO) and git(feat, "status", "--porcelain") == ""


UNSAFE_MESSAGE = (REL + "：出图时它不是 100644 的普通文件或读不了（etag 为 \"unsafe\"），拒绝写入",
                  "把它换成普通文件或删掉、恢复读权限后，重新出图取新的 layout.etag")


@needs_permissions
@pytest.mark.parametrize("target", ["absent", "regular", "000"])
def test_if_match_unsafe_is_refused_without_saying_what_the_file_is_now(feat, target):
    """ifMatch "unsafe" (ADR-032: model_render_view's etag of a file that is not a regular one, or cannot be read) is
    refused before the worktree is read: the message says what the render saw, whatever the file is now (no file, a
    regular one that a plain etag would write, one with mode 000)."""
    if target != "absent":
        put(feat, REL, text(ONE))
        commit_all(feat, "layout")
    before = state(feat)  # taken while the file can be read
    if target == "000":
        os.chmod(os.path.join(feat, REL), 0)
    try:
        e = err(feat, ifMatch="unsafe")
    finally:
        if target == "000":
            os.chmod(os.path.join(feat, REL), 0o644)
    assert state(feat) == before
    assert (e["code"], e["message"], e["hint"]) == ("INVALID_ARGUMENT", *UNSAFE_MESSAGE)
    assert e["details"] == {"rejectedFields": ["view"], "reason": "unsafe-path", "file": REL}
    if target == "regular":  # kept at the argument stage (ADR-032): a plain etag writes the same file
        assert ok(feat, ifMatch=sha(text(ONE)))["commit"] == rev(feat)


@needs_permissions
@pytest.mark.parametrize("hidden", ["ignored", "trustctime-false"])
def test_a_target_without_read_permission_git_status_does_not_see_is_unreadable(feat, hidden):
    """The target itself mode 000 where git status does not see it (an ignored target; a committed one with
    core.trustctime false, index stat data that still match and not racily clean): PARSE_FAILED unreadable, not
    INTERNAL; nothing written."""
    if hidden == "ignored":
        with open(os.path.join(feat, ".gitignore"), "a") as f:
            f.write("*.layout.json\n")
        commit_all(feat, "ignore")
        put(feat, REL, text(ONE))
    else:
        git(feat, "config", "core.trustctime", "false")
        put(feat, REL, text(ONE))
        past = os.stat(os.path.join(feat, REL)).st_mtime - 10  # older than the index: not racily clean
        os.utime(os.path.join(feat, REL), (past, past))
        commit_all(feat, "layout")
    before = state(feat)
    os.chmod(os.path.join(feat, REL), 0)
    try:
        seen = git(feat, "status", "--porcelain", "-uall")  # the intermediate value: git status sees nothing
        e = err(feat, ifMatch=sha(text(ONE)))
    finally:
        os.chmod(os.path.join(feat, REL), 0o644)
    assert seen == "" and state(feat) == before
    assert (e["code"], e["hint"]) == ("PARSE_FAILED", "恢复权限后重试")
    assert e["details"] == {"file": REL, "reason": "unreadable", "error": "EACCES"}


def _read_fails(monkeypatch, site, exc):
    """gitio.read_file of REL raises exc when _disk calls it from `site` (not replaced as a whole: write_files and the
    file-set listing read through the real one); returns the list of hits."""
    real, hits = gitio.read_file, []

    def read_file(root, relpath):
        if relpath == REL and sys._getframe(1).f_code.co_name == "_disk" and sys._getframe(2).f_code.co_name == site:
            hits.append(site)
            raise exc
        return real(root, relpath)
    monkeypatch.setattr(gitio, "read_file", read_file)
    return hits


@pytest.mark.parametrize("exc, name, remedy", [(PermissionError(13, "Permission denied"), "EACCES", "恢复权限后重试"),
                                               (OSError(5, "I/O"), "EIO", "检查这个路径后重试"),
                                               (OSError(24, "Too many open files"), "EMFILE",
                                                "打开的文件数到了上限，调高打开文件数上限（如 ulimit -n）后重试"),
                                               (OSError("no errno"), "OSError", "检查这个路径后重试")],
                         ids=["EACCES", "EIO", "EMFILE", "no-errno"])
def test_an_unreadable_target_is_parse_failed_not_internal(feat, monkeypatch, exc, name, remedy):
    """_disk: an OSError other than FileNotFoundError (e.g. permissions changed after the file set was listed) ->
    PARSE_FAILED {file, reason: "unreadable", error: errno name, else the exception class}, the hint the remedy for
    that error (gitio._REMEDY); nothing written."""
    ok(feat)
    hits = _read_fails(monkeypatch, "_clean", exc)
    e = refused(feat, "PARSE_FAILED", "unreadable", **ROLLBACK["M"])
    assert hits == ["_clean"]
    assert (e["message"], e["hint"], e["details"], e["retryable"]) == (
        f"{REL} 读不了（{name}），不写布局", remedy, {"file": REL, "reason": "unreadable", "error": name}, False)


@needs_permissions
@pytest.mark.parametrize("case", ["committed", "untracked", "racily-clean", "ctime-later-second"])
def test_a_target_without_read_permission_is_a_change_git_status_sees(feat, case):
    """The target itself mode 000, with the right ifMatch, and git status sees it: DIRTY_WORKTREE before it is read.
    untracked; committed just before (racily clean, or core.trustctime true and the ctime changed in a later second:
    either way git rereads it and cannot); with core.trustctime false and racily clean (the index file's mtime set to
    the file's); not racily clean (10 s older than the index) and the mode changed in a later second than the ctime the
    index has, core.trustctime left true."""
    p = os.path.join(feat, REL)
    put(feat, REL, text(ONE))
    if case == "racily-clean":
        git(feat, "config", "core.trustctime", "false")
    if case == "ctime-later-second":
        past = os.stat(p).st_mtime - 10  # older than the index: not racily clean
        os.utime(p, (past, past))
    if case != "untracked":
        commit_all(feat, "layout")
    before = state(feat)  # a plain git status: it may write the index, so the index's mtime is set after it
    if case == "racily-clean":
        m = os.stat(p).st_mtime_ns
        os.utime(os.path.join(feat, ".git", "index"), ns=(m, m))
    if case == "ctime-later-second":  # git compares whole seconds (git 2.54.0, Apple Git-157): wait for the next one
        time.sleep(max(0.0, os.stat(p).st_ctime_ns // 10**9 + 1.05 - time.time()))  # already past it: no wait
    os.chmod(p, 0)
    try:
        e = err(feat, ifMatch=sha(text(ONE)))
    finally:
        os.chmod(os.path.join(feat, REL), 0o644)
    assert state(feat) == before
    assert (e["code"], e["details"]) == ("DIRTY_WORKTREE", {"reason": "dirty-worktree", "paths": [REL], "pathCount": 1})


def test_unreadable_when_deleting_is_parse_failed(feat, monkeypatch):
    ok(feat)
    hits = _read_fails(monkeypatch, "_write", PermissionError(13, "Permission denied"))
    refused(feat, "PARSE_FAILED", "unreadable", **ROLLBACK["D"])
    assert hits == ["_write"]


def test_unreadable_before_the_commit_rolls_back(feat, monkeypatch):
    """The look before the commit cannot read the file once: CONFLICT changed-before-commit, rolled back (not INTERNAL
    with the file left written)."""
    ok(feat)
    tip = rev(feat)
    hits = _read_fails(monkeypatch, "view_set_layout", PermissionError(13, "Permission denied"))
    e = err(feat, **ROLLBACK["M"])
    assert hits == ["view_set_layout"]
    assert (e["code"], e["details"].get("reason"), e["retryable"]) == ("CONFLICT", "changed-before-commit", True), e
    assert rev(feat) == tip and disk(feat) == text(TWO) and git(feat, "status", "--porcelain") == ""


@needs_permissions
def test_target_made_unreadable_before_the_commit_is_kept(feat, monkeypatch):
    """The same with mode 000 for real: the rollback cannot read it either, so it is left alone (CONFLICT file-kept,
    index back) and nothing is committed."""
    tip = rev(feat)
    monkeypatch.setattr(LW, "_before_commit", lambda w: os.chmod(os.path.join(feat, REL), 0))
    try:
        e = err(feat)
    finally:
        os.chmod(os.path.join(feat, REL), 0o644)
    assert (e["code"], e["details"]["reason"], e["details"]["cause"], e["retryable"]) == (
        "CONFLICT", "file-kept", "changed-before-commit", False), e
    assert rev(feat) == tip and disk(feat) == text(TWO) and git(feat, "status", "--porcelain").split() == ["??", REL]


def test_unreadable_during_the_rollback_is_kept(feat, monkeypatch):
    ok(feat)
    hook(feat, "exit 1\n")
    hits = _read_fails(monkeypatch, "_undo", PermissionError(13, "Permission denied"))
    e = err(feat, **ROLLBACK["M"])
    assert hits == ["_undo"]
    assert (e["code"], e["details"]["reason"], e["retryable"]) == ("CONFLICT", "file-kept", False), e
    assert disk(feat) == text(THREE) and git(feat, "status", "--porcelain").split() == ["M", REL]

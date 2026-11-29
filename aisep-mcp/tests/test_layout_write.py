"""ADR-032 P3 S3: view_set_layout (design P3 §3.1, §6; exits ①②⑦ = T1, T2, T7, rollback and audit cases).

Every file content expected here is hand-written from the format description and compared byte by byte; every refusal
is checked against the repository itself (all refs, git status, index flags and every file's bytes), not against the tool's answer.
Calls go through server.logged_call, what on_call_tool runs. Approval records in these repos are written by plain git,
never by the approval tool."""
import hashlib, json, os, shutil, subprocess, sys, textwrap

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

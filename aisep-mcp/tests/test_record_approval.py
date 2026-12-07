"""S5 governance_record_approval — acceptance tests written BEFORE the implementation (docs/mcp-interface.md §5.9 as
amended by the 第四轮 review / ADR-016; §11 T21, T22, T23, T24, T25, T26, T28, and the record_approval side of T39, T40,
T43).

Fixtures: fixtures.topology.Topo (tmp repo + local bare origin; nothing is pushed to GitHub). Calls go through
fixtures.pending: while `aisep.approval` is missing the test still builds every fixture and ends as XFAIL ("实现未写").

Entry point (style of aisep/tools.py):

    aisep.approval.governance_record_approval(cfg, model, gate, decision, approvedBy, approves, branch, headCommit, *,
        expectedBaseCommit=None, slug=None, prefLabel=None, activity=None, mainRef=None, repo=None, now=None)
        gate: "GateArchitecture" …; decision: "Approved" | "Rejected"; approvedBy / approves: full IRIs or slug:local;
        branch: short name only (refs/heads/… → INVALID_ARGUMENT, G4-5); activity: {agent, sessionRef, startedAt,
        endedAt?, branch?, label?}; now: injected clock (aware UTC datetime) for generatedAtTime, the seconds in the
        record / activity IRIs (R4-7) and the default endedAt. Extra keyword arguments (evidence, generatedAt,
        baseCommit …) → INVALID_ARGUMENT with details.rejectedFields.
        → {approval: {iri, file}, activity: {iri, reused} | None, evidence, baseCommit, commit, branch, duplicate,
           gate: {result, summary}, derivedApprovalState: [{iri, before, after}], findings}

The approval-commit criterion itself (aisep.mergecheck.approval_commit_problems) is tested directly in
test_merge_check_negatives.py; here it is exercised only through record_approval (T23).

Not covered here: the concurrent-commit window of step 7 (needs an injection point between re-validation and commit),
`.git/worktrees/<n>/gitdir` pointing into another repository, two models on one branch (R2-18: the fixture has one model),
the replay "after a lost response" beyond a plain second call (the server cannot tell them apart by design).
"""
import errno, os, subprocess
from datetime import datetime, timezone

import pytest

from aisep import tools as T
from fixtures.pending import _missing, call, error, pending, wrap_module
from fixtures.topology import AM4, GOV, M, PREFIXES, Topo, git, record_ttl

A = "aisep.approval"
F = "governance_record_approval"
NOW = datetime(2026, 11, 20, 11, 0, 0, tzinfo=timezone.utc)
MAIN = "refs/heads/main"
BOSS = M + "chiefArchitect"
BOT = M + "codingBot"


@pytest.fixture
def t(template, tmp_path):
    return Topo(template, tmp_path)


def cfg(t):
    return T.Config(allow_roots=(str(t.tmp),))


def kw(t, gate="GateArchitecture", decision="Approved", approves=("newThing",), branch="feat/x", head=None, **extra):
    d = dict(model="procurement", gate=gate, decision=decision, approvedBy=BOSS,
             approves=[a if a.startswith("http") else M + a for a in approves], branch=branch,
             headCommit=head or t.rev(f"refs/heads/{branch}"),
             repo=str(t.root), now=NOW)
    d.update(extra)
    return d


def ra(t, **k):
    return call(A, F, cfg(t), **kw(t, **k))


def ra_err(code, t, **k):
    return error(code, A, F, cfg(t), **kw(t, **k))


def activity(session="s1", agent=BOT, **extra):
    return dict(agent=agent, sessionRef=session, startedAt="2026-11-20T09:00:00Z", **extra)


def commits(t):
    return t.git("rev-list", "--all", "--count")


def feature(t, branch="feat/x", element="newThing", label="新东西"):
    t.checkout("main", new=branch)
    return t.add_element(element, label)


def added_files(t, c):
    return t.git("show", "--format=", "--name-status", c).splitlines()


def gov_listing(t, ref):
    return sorted(t.git("ls-tree", "--name-only", f"{ref}:{GOV}").splitlines())


# ================================================================== T21 atomic commit, fields

def test_T21_one_commit_one_new_file_fields(t):
    h = feature(t)
    gov_ttl = t.git("rev-parse", f"{h}:models/procurement/governance.ttl")
    n = commits(t)
    r = ra(t, activity=activity())
    if pending(r):
        return
    local = f"approval-20261120110000-architecture-{h[:7]}"
    assert int(commits(t)) == int(n) + 1 and r["commit"] == t.rev("refs/heads/feat/x") and t.rev(f"{r['commit']}^") == h
    assert added_files(t, r["commit"]) == [f"A\t{GOV}/{local}.ttl"]
    assert r["approval"] == {"iri": M + local, "file": f"{GOV}/{local}.ttl"}
    assert t.git("rev-parse", f"{r['commit']}:models/procurement/governance.ttl") == gov_ttl
    body = t.git("show", f"{r['commit']}:{GOV}/{local}.ttl")
    act = M + f"activity-20261120110000-{h[:7]}"
    assert r["activity"] == {"iri": act, "reused": False}
    assert body.count(" a aisep:ApprovalRecord") == 1 and body.count(" a aisep:AgentActivity") == 1
    assert r["evidence"] == h and f'aisep:headCommit "{h}"' in body and f'aisep:evidence "{h}"' in body
    assert r["baseCommit"] == t.merge_base(h, MAIN) and f'aisep:baseCommit "{r["baseCommit"]}"' in body
    assert '"2026-11-20T11:00:00Z"^^xsd:dateTime' in body  # injected clock, UTC, Z
    assert t.git("log", "-1", "--format=%(trailers:key=AISEP-Evidence,valueonly)", r["commit"]).strip() == h
    assert {"iri": M + "newThing", "before": "Proposed", "after": "Approved"} in r["derivedApprovalState"]


def test_T21_record_iri_uses_seconds_and_differs_by_second(t):
    """R4-7: two branches approve the same object at the same gate a second apart → different local names."""
    h = feature(t)
    t.checkout(h, new="feat/y")
    w2 = t.tmp / "w-feat-y"
    t.checkout("feat/x")
    t.git("worktree", "add", "-q", str(w2), "feat/y")
    r1 = ra(t)
    r2 = call(A, F, cfg(t), **{**kw(t, branch="feat/y", head=h), "now": datetime(2026, 11, 20, 11, 0, 1, tzinfo=timezone.utc)})
    if not pending(r2):
        assert r1["approval"]["iri"].endswith(f"approval-20261120110000-architecture-{h[:7]}")
        assert r2["approval"]["iri"].endswith(f"approval-20261120110001-architecture-{h[:7]}")


# ================================================================== T22 approvals do not count as element changes

def test_T22_diff_element_count_unchanged_governance_plus_two(t):
    from aisep.diff import model_diff
    feature(t)
    before = model_diff(cfg(t), head="refs/heads/feat/x", base=MAIN, repo=str(t.root))
    r = ra(t, activity=activity())
    after = model_diff(cfg(t), head="refs/heads/feat/x", base=MAIN, repo=str(t.root))
    if not pending(r):
        assert after["changedElementCount"] == before["changedElementCount"]
        assert after["counts"]["governance"]["added"] == before["counts"]["governance"]["added"] + 2


# ================================================================== T23 branch-head check (via record_approval)

def _after_head(t, h, kind):
    """One commit after headCommit h on feat/x, of the given shape."""
    from fixtures.topology import activity_ttl
    if kind == "code":
        return t.relabel("newThing", "新东西改")
    if kind == "stakeholder-file":
        t.write(f"{GOV}/people.ttl", PREFIXES + "\n:fakeBoss a arch:Stakeholder ;\n    arch:inModel <" + M +
                "> ;\n    skos:prefLabel \"假人\"@zh .\n")
        return t.commit_all("add a person", trailers=[f"AISEP-Evidence: {h}"])
    if kind == "append-governance-ttl":
        t.write("models/procurement/governance.ttl", record_ttl("approval-20261120100000-x", "GateDesign",
                                                                ["newThing"], h), "a")
        return t.commit_all("append a record", trailers=[f"AISEP-Evidence: {h}"])
    if kind == "add-then-delete":
        t.write("src/tmp.py", "print(1)\n"); t.commit_all("add code")
        os.remove(t.path("src/tmp.py"))
        return t.commit_all("remove code")
    if kind == "merge":
        t.checkout("main"); t.relabel("supplier", "供应商V2")
        t.checkout("feat/x"); t.git("merge", "-q", "--no-ff", "-m", "merge main", "main")
        return t.rev()
    opts = {"forged-trailer": dict(trailer="0" * 40), "non-ttl": dict(path=f"{GOV}/a.txt"),
            "subdir": dict(path=f"{GOV}/sub/a.ttl"), "symlink": dict(symlink=True),
            "two-records": dict(extra_ttl=record_ttl("approval-extra", "GateDesign", ["newThing"], h)),
            "copied-record": dict(extra_ttl=t.record_block(f"{GOV}/approval-20261119120000-architecture-audittrail.ttl")),
            "filename-mismatch": dict(path=f"{GOV}/approval-renamed.ttl")}[kind]
    return t.approve("GateArchitecture", ["newThing"], evidence=h, **opts)[0]


STALE = ["code", "stakeholder-file", "append-governance-ttl", "forged-trailer", "non-ttl", "subdir", "symlink",
         "two-records", "add-then-delete", "merge", "copied-record", "filename-mismatch"]


@pytest.mark.parametrize("kind", STALE)
def test_T23_stale_head(t, kind):
    h = feature(t)
    tip = _after_head(t, h, kind)
    assert t.rev("refs/heads/feat/x") == tip != h
    n = commits(t)
    e = ra_err("STALE_HEAD", t, gate="GateDesign", head=h)
    assert commits(t) == n and t.rev("refs/heads/feat/x") == tip
    if not pending(e):
        assert e.details.get("tip") == tip


def test_T23_two_trailers_stale_head(t):
    h = feature(t)
    t.write(f"{GOV}/approval-20261120100000-x.ttl", PREFIXES + record_ttl("approval-20261120100000-x",
                                                                          "GateArchitecture", ["newThing"], h))
    c = t.commit_all("two trailers", trailers=[f"AISEP-Evidence: {h}", f"AISEP-Evidence: {h}"])
    assert t.trailer_count(c) == 2  # the fixture really carries two trailers
    n = commits(t)
    ra_err("STALE_HEAD", t, gate="GateDesign", head=h)
    assert commits(t) == n


def test_T23_second_gate_after_approval_commit_reuses_activity(t):
    """Positive twin: after headCommit only an approval commit → the next gate succeeds; same (sessionRef, headCommit,
    branch) → the activity is reused (1 activity, 2 records)."""
    h = feature(t)
    r1 = ra(t, activity=activity())
    r2 = ra(t, gate="GateDesign", head=h, activity=activity())
    if pending(r2):
        return
    assert r2["activity"] == {"iri": r1["activity"]["iri"], "reused": True}
    tree = "\n".join(t.git("show", f"{r2['commit']}:{GOV}/{f}") for f in gov_listing(t, r2["commit"]))
    assert tree.count(" a aisep:AgentActivity") == 2  # the baseline's + this session's
    assert tree.count(" a aisep:ApprovalRecord") == 4  # baseline 2 + 2


def test_T23_activity_reuse_key_includes_branch(t):
    """第四轮复查: same sessionRef and headCommit on another branch → a new activity whose aisep:branch is that branch."""
    h = feature(t)
    r1 = ra(t, activity=activity())
    t.git("branch", "feat/y", h)
    t.git("worktree", "add", "-q", str(t.tmp / "w-feat-y"), "feat/y")
    r2 = call(A, F, cfg(t), **{**kw(t, branch="feat/y", head=h), "activity": activity()})
    if pending(r2):
        return
    assert r2["activity"]["reused"] is False and r2["activity"]["iri"] != r1["activity"]["iri"]
    assert 'aisep:branch "feat/y"' in t.git("show", f"{r2['commit']}:{r2['approval']['file']}")


def test_T23_expected_base(t):
    h = feature(t)
    n = commits(t)
    ra_err("STALE_BASE", t, expectedBaseCommit=t.c0)
    assert commits(t) == n and t.merge_base(h, MAIN) != t.c0
    ra(t, expectedBaseCommit=t.merge_base(h, MAIN))  # positive twin


@pytest.mark.parametrize("branch,reason", [("main", "protected-branch"), ("refs/heads/feat/x", None),
                                           ("release/20261120-x", None), ("feat/x~1", None)])
def test_T23_branch_must_be_a_short_branch_name(t, branch, reason):
    h = feature(t)
    t.git("tag", "release/20261120-x", h)
    n = commits(t)
    e = error("INVALID_ARGUMENT", A, F, cfg(t), **kw(t, branch=branch, head=h))
    assert commits(t) == n
    if reason and not pending(e):
        assert e.details.get("reason") == reason
    ra(t, head=h)  # positive twin: the short name


def test_T23_branch_not_checked_out_or_outside_root(t, tmp_path_factory):
    h = feature(t)
    t.git("branch", "feat/z", h)
    n = commits(t)
    ra_err("BRANCH_NOT_CHECKED_OUT", t, branch="feat/z", head=h)
    outside = tmp_path_factory.mktemp("elsewhere") / "w"
    t.git("worktree", "add", "-q", str(outside), "feat/z")
    ra_err("PATH_OUTSIDE_ROOT", t, branch="feat/z", head=h)
    assert commits(t) == n and t.rev("refs/heads/feat/z") == h


# ================================================================== T24 gate threshold

@pytest.mark.parametrize("decision", ["Approved", "Rejected"])
def test_T24_gate_failed_only_for_approved(t, decision):
    feature(t)
    t.write("models/procurement/legacy.ttl", PREFIXES + "\n:quoteApproval am4:accesses :quotation .\n")
    h = t.commit_all("legacy direct triple (--no-verify)")
    assert T.model_gate(cfg(t), repo=str(t.root))["result"] == "FAIL"
    n = commits(t)
    if decision == "Approved":
        ra_err("GATE_FAILED", t, head=h)
        assert commits(t) == n
    else:
        r = ra(t, decision="Rejected", head=h)
        if not pending(r):
            assert int(commits(t)) == int(n) + 1


# ================================================================== T25 dedupe, refused fields

@pytest.mark.parametrize("with_activity", [False, True])
def test_T25_replay_is_duplicate(t, with_activity):
    h = feature(t)
    extra = {"activity": activity()} if with_activity else {}
    r1 = ra(t, **extra)
    n = commits(t)
    r2 = ra(t, head=h, **extra)
    assert commits(t) == n or pending(r2)
    if not pending(r2):
        assert r2["duplicate"] is True and r2["approval"] == r1["approval"]


@pytest.mark.parametrize("field,value", [("evidence", "0" * 40), ("baseCommit", "0" * 40),
                                         ("generatedAt", "2026-11-20T00:00:00Z")])
def test_T25_refused_fields(t, field, value):
    feature(t)
    n = commits(t)
    e = ra_err("INVALID_ARGUMENT", t, **{field: value})
    assert commits(t) == n
    if not pending(e):
        assert field in e.details["rejectedFields"]


# ================================================================== T26 rollback

def _hook(t, body):
    d = t.tmp / "hooks"
    d.mkdir(exist_ok=True)
    (d / "pre-commit").write_text("#!/bin/sh\n" + body + "\n")
    os.chmod(d / "pre-commit", 0o755)
    t.git("config", "core.hooksPath", str(d))


def test_T26_failing_hook_commit_failed_clean(t):
    h = feature(t)
    _hook(t, "echo refused by hook >&2; exit 1")
    ra_err("COMMIT_FAILED", t)
    assert t.git("status", "--porcelain") == "" and t.rev("refs/heads/feat/x") == h
    t.git("config", "--unset", "core.hooksPath")
    ra(t)  # positive twin


def test_T26_hook_rewrites_record_conflict_keeps_file(t):
    h = feature(t)
    _hook(t, f'for f in {GOV}/approval-20261120110000-*.ttl; do echo "# hook" >> "$f"; done; exit 1')
    ra_err("CONFLICT", t)
    files = [f for f in os.listdir(t.path(GOV)) if f.startswith("approval-20261120110000-")]
    assert t.rev("refs/heads/feat/x") == h
    if files:  # exists only once the implementation wrote it
        assert open(t.path(f"{GOV}/{files[0]}"), encoding="utf-8").read().endswith("# hook\n")
        assert t.git("ls-files", "--", f"{GOV}/{files[0]}") == ""


def test_T26_dirty_models(t):
    h = feature(t)
    t.write(AM4, "\n# uncommitted\n", "a")
    n = commits(t)
    ra_err("DIRTY_WORKTREE", t, head=h)
    assert commits(t) == n


def test_adr032_dirty_check_ignores_non_ttl(t):
    """ADR-032 第 7 款②（PR #179 评审 B6）：approval._dirty 只比对 models/ 下的 .ttl 与 models/ 下的暂存，看不见
    未提交的 views/*.layout.json，也看不见 models/ 以外的改动；所以 view_set_layout 不能直接复用它作干净检查，
    须按整个 worktree 的 git status 判。本测试钉住这条现状，P3 实现时干净检查另写。"""
    from aisep import approval
    h = feature(t)
    t.write("models/procurement/views/v1.layout.json", '{"format":"aisep-layout/1"}\n')
    t.write("README.md", "\n# uncommitted\n", "a")
    assert approval._dirty(str(t.root), h) is None
    status = t.git("status", "--porcelain", "--untracked-files=all")
    assert "models/procurement/views/v1.layout.json" in status and "README.md" in status, status


@pytest.mark.parametrize("staged", [False, True])
def test_T26_orphan_record_file(t, staged):
    h = feature(t)
    rel = f"{GOV}/approval-20261120100000-architecture-{h[:7]}.ttl"
    t.write(rel, PREFIXES + record_ttl(f"approval-20261120100000-architecture-{h[:7]}", "GateArchitecture",
                                       ["newThing"], h))
    if staged:
        t.git("add", "--", rel)
    e = ra_err("DIRTY_WORKTREE", t, head=h)
    if not pending(e):
        assert e.details.get("orphanApproval") is True


# step 7 when a model file cannot be read (parseneg 第 8 格): still DIRTY_WORKTREE, never an uncaught OSError (→ INTERNAL)

def _read_fault(monkeypatch, t, rel, kind):
    """Make reading `rel` from the worktree fail the way `kind` says; other files read as usual."""
    from aisep import gitio
    if kind == "mode000":
        if os.geteuid() == 0:
            pytest.skip("root 不受文件权限限制，权限 000 造不出读失败")
        os.chmod(t.path(rel), 0)
        return
    orig = gitio.read_file

    def read_file(root, relpath):
        if relpath == rel and os.path.realpath(root) == os.path.realpath(t.root):
            if kind == "vanished":  # deleted between listing (model_files) and reading
                os.remove(os.path.join(root, relpath))
            else:
                raise OSError(errno.EIO, "Input/output error", relpath)
        return orig(root, relpath)
    monkeypatch.setattr(gitio, "read_file", read_file)


READ_FAULTS = [("mode000", {"reason": "unreadable", "errno": "EACCES"}), ("vanished", {"reason": "vanished"}),
               ("eio", {"reason": "unreadable", "errno": "EIO"})]


@pytest.mark.parametrize("kind,reason", READ_FAULTS)
def test_T26_dirty_committed_ttl_unreadable(t, monkeypatch, kind, reason):
    from aisep import approval
    from aisep.errors import AisepError
    h = feature(t)
    _read_fault(monkeypatch, t, AM4, kind)
    try:
        d = approval._dirty(str(t.root), h)
    finally:
        if kind == "mode000":
            os.chmod(t.path(AM4), 0o644)
    assert d == {"files": [AM4], "readErrors": [{"file": AM4, **reason}]}
    if kind == "vanished":
        git(t.root, "checkout", "-q", "--", AM4)
    _read_fault(monkeypatch, t, AM4, kind)
    n = commits(t)
    try:
        with pytest.raises(AisepError) as ei:
            approval.governance_record_approval(cfg(t), **kw(t, head=h))
    finally:
        if kind == "mode000":
            os.chmod(t.path(AM4), 0o644)
    assert ei.value.code == "DIRTY_WORKTREE", ei.value
    assert ei.value.details == {"files": [AM4], "readErrors": [{"file": AM4, **reason}]}
    assert "details.readErrors" in ei.value.hint, ei.value.hint
    assert commits(t) == n
    assert t.git("status", "--porcelain", "--untracked-files=all", "--", GOV) == ""


# step 7 when the worktree's file set cannot be listed in full (gitio.model_files): PARSE_FAILED naming the directory
# (or the ignore file git cannot read), never DIRTY_WORKTREE with the files left out, taken as deleted or counted in
# though ignored; nothing is written

def _unlistable_dir(t, kind):
    if kind == "000-tracked":  # views/ holds tracked .ttl files
        d = t.path("models/procurement/views")
        os.chmod(d, 0)
        return d, "models/procurement/views/"
    if kind == "gitignore-000":  # an untracked file its rule ignores: counted in (dirty) when the rule is not read
        with open(t.path("models/procurement/ign.ttl"), "w") as f:
            f.write(PREFIXES)
        d = t.path("models/procurement/.gitignore")
        with open(d, "w") as f:
            f.write("ign.ttl\n")
        os.chmod(d, 0)
        return d, "models/procurement/.gitignore"
    d = t.path("models/procurement/sub")  # only an untracked new file, the directory without read permission
    os.mkdir(d)
    with open(os.path.join(d, "n.ttl"), "w") as f:
        f.write(PREFIXES)
    os.chmod(d, 0o311)
    return d, "models/procurement/sub/"


# details.source of each kind: which refusal it is (gitio._unlistable)
SOURCE = {"000-tracked": "directory", "0311-untracked": "directory", "gitignore-000": "rule-file"}


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
@pytest.mark.parametrize("kind", ["000-tracked", "0311-untracked", "gitignore-000"])
def test_T26_unlistable_file_set_is_parse_failed(t, kind):
    from aisep import approval
    from aisep.errors import AisepError
    h = feature(t)
    n = commits(t)
    d, file = _unlistable_dir(t, kind)
    try:
        with pytest.raises(AisepError) as e7:
            approval._dirty(str(t.root), h)
        with pytest.raises(AisepError) as ei:
            approval.governance_record_approval(cfg(t), **kw(t, head=h))
    finally:
        os.chmod(d, 0o755)
    for e in (e7.value, ei.value):
        assert (e.code, e.details) == ("PARSE_FAILED", {"file": file, "reason": "unlistable", "error": "EACCES",
                                                        "source": SOURCE[kind]}), e
        assert "恢复权限后重试" in e.message
    assert commits(t) == n
    assert t.git("status", "--porcelain", "--untracked-files=all", "--", GOV) == ""


@pytest.mark.parametrize("kind,reason", READ_FAULTS)
def test_T26_dirty_unreadable_mcp_not_internal(t, monkeypatch, kind, reason):
    """The same through the MCP shell (server.call wraps any uncaught exception as INTERNAL): DIRTY_WORKTREE, and the
    readErrors detail shows the refusal came from the read failure, not from an ordinary difference."""
    from aisep import server
    h = feature(t)
    _read_fault(monkeypatch, t, AM4, kind)
    args = {k: v for k, v in kw(t, head=h).items() if k != "now"}
    n = commits(t)
    try:
        r = server.call(cfg(t), F, args)
    finally:
        if kind == "mode000":
            os.chmod(t.path(AM4), 0o644)
    assert r.is_error, r.structured_content
    err = r.structured_content["error"]
    assert err["code"] == "DIRTY_WORKTREE", err
    assert err["details"]["readErrors"] == [{"file": AM4, **reason}], err
    assert commits(t) == n


@pytest.mark.parametrize("kind,reason", READ_FAULTS)
def test_T26_dirty_unreadable_plus_other_change_hint(t, monkeypatch, kind, reason):
    """A read failure together with an ordinary uncommitted change: both files are in details.files, and the hint
    names both remedies (restore the file, commit or clean the rest), so one retry after following it can pass."""
    from aisep import approval
    from aisep.errors import AisepError
    h = feature(t)
    other = "models/procurement/governance.ttl"
    t.write(other, "\n# uncommitted\n", "a")
    _read_fault(monkeypatch, t, AM4, kind)
    n = commits(t)
    try:
        with pytest.raises(AisepError) as ei:
            approval.governance_record_approval(cfg(t), **kw(t, head=h))
    finally:
        if kind == "mode000":
            os.chmod(t.path(AM4), 0o644)
    assert ei.value.code == "DIRTY_WORKTREE", ei.value
    assert ei.value.details == {"files": sorted([AM4, other]), "readErrors": [{"file": AM4, **reason}]}
    assert "details.readErrors" in ei.value.hint and "先提交或清理" in ei.value.hint and "details.files" in ei.value.hint, \
        ei.value.hint
    assert commits(t) == n


@pytest.mark.parametrize("kind,reason", READ_FAULTS)
def test_T26_dirty_untracked_ttl_unreadable_still_refused(t, monkeypatch, kind, reason):
    """Design choice: an untracked .ttl that cannot be read is refused too; when it vanished between listing and
    reading it is in neither HEAD nor the disk map, yet the call is still refused (no read failure is taken as
    "clean"); dropping the readErrors check makes the vanished case pass."""
    from aisep import approval
    h = feature(t)
    rel = "models/procurement/extra.ttl"
    t.write(rel, PREFIXES)
    _read_fault(monkeypatch, t, rel, kind)
    try:
        d = approval._dirty(str(t.root), h)
    finally:
        if kind == "mode000":
            os.chmod(t.path(rel), 0o644)
    assert d == {"files": [rel], "readErrors": [{"file": rel, **reason}]}
    assert os.path.lexists(t.path(rel)) == (kind != "vanished")


def test_T26_dirty_symlinked_ttl_unchanged_shape(t):
    """Kept as before: a model file that is a symlink (gitio.UnsafeFile, itself an OSError) is a plain difference with
    no readErrors entry; the new OSError branches must not swallow it."""
    from aisep import approval
    h = feature(t)
    t.write("models/procurement/am4-copy.txt", t.read(AM4))
    os.remove(t.path(AM4))
    os.symlink("am4-copy.txt", t.path(AM4))
    assert approval._dirty(str(t.root), h) == {"files": [AM4]}


# step 7 when HEAD's model file is itself a symlink (ADR-019 2026-12-07 补记, 第 7 步符号链接目标): both sides
# being links is not enough, the link targets are compared too (HEAD: the 120000 blob; W: readlink, never followed)

LINK = "models/procurement/link.ttl"


def _linked_feature(t):
    """feat/x whose head commits LINK -> x.txt (a link .ttl next to two plain text targets)."""
    feature(t)
    t.write("models/procurement/x.txt", "x\n")
    t.write("models/procurement/y.txt", "y\n")
    os.symlink("x.txt", t.path(LINK))
    return t.commit_all("a model file that is a symlink")


def _relink(t, target):
    os.remove(t.path(LINK))
    os.symlink(target, t.path(LINK))


def test_T26_dirty_link_retargeted_unstaged(t):
    """The case of #279: the link now points elsewhere, not staged; git status shows it (M) and step 7 refuses it."""
    from aisep import approval
    h = _linked_feature(t)
    _relink(t, "y.txt")
    assert t.git("diff", "--name-status", "--", "models/") == f"M\t{LINK}"  # git status: " M"
    assert t.git("diff", "--cached", "--name-only", h, "--", "models/") == ""  # nothing staged: only the new comparison
    assert approval._dirty(str(t.root), h) == {"files": [LINK]}


@pytest.mark.parametrize("target", ["./x.txt", "/etc/hosts", "nosuch.txt", "x.txt/"])
def test_T26_dirty_link_target_text_compared_bytewise(t, target):
    """Compared as link text, like git status: same landing written differently, outside the worktree, dangling, or a
    trailing slash all differ from the committed "x.txt"."""
    from aisep import approval
    h = _linked_feature(t)
    _relink(t, target)
    assert t.git("diff", "--name-status", "--", "models/") == f"M\t{LINK}"
    assert approval._dirty(str(t.root), h) == {"files": [LINK]}


def test_T26_dirty_link_retargeted_among_five(t):
    """Only the retargeted links are listed, wherever they sit among unchanged ones (first, middle, last of five)."""
    from aisep import approval
    feature(t)
    links = [f"models/procurement/l{i}.ttl" for i in range(5)]
    for i, rel in enumerate(links):
        t.write(f"models/procurement/t{i}.txt", f"{i}\n")
        os.symlink(f"t{i}.txt", t.path(rel))
    h = t.commit_all("five links")
    assert approval._dirty(str(t.root), h) is None
    for i in (0, 2, 4):
        os.remove(t.path(links[i]))
        os.symlink(f"t{(i + 1) % 5}.txt", t.path(links[i]))
    assert approval._dirty(str(t.root), h) == {"files": [links[0], links[2], links[4]]}


def test_T26_dirty_link_parent_dir_replaced_by_link(t):
    """W's directory of the link is itself a symlink to a directory outside models/ holding an ordinary a.ttl: read_file
    says "symlink" for it as for HEAD's link, but the link cannot be read without following another one, so it differs
    (before this check _dirty returned None: nothing else in models/ changed)."""
    from aisep import approval
    feature(t)
    rel = "models/procurement/sub/a.ttl"
    t.write("models/procurement/x.txt", "x\n")
    os.makedirs(t.path("models/procurement/sub"))
    os.symlink("../x.txt", t.path(rel))
    h = t.commit_all("a link alone in its directory")
    outside = t.tmp / "outside"
    outside.mkdir()
    (outside / "a.ttl").write_text("not turtle\n")
    os.remove(t.path(rel))
    os.rmdir(t.path("models/procurement/sub"))
    os.symlink(str(outside), t.path("models/procurement/sub"))
    from aisep import gitio
    assert rel in gitio.model_files(str(t.root))  # still listed (index + lexists through the parent link)
    assert approval._dirty(str(t.root), h) == {"files": [rel]}


@pytest.mark.parametrize("change", ["link-to-regular", "regular-to-link"])
def test_T26_dirty_link_kind_change_still_refused(t, change):
    from aisep import approval
    if change == "link-to-regular":
        h = _linked_feature(t)
        os.remove(t.path(LINK))
        t.write(LINK, "x\n")
    else:
        feature(t)
        t.write("models/procurement/x.txt", "x\n")
        t.write(LINK, "x\n")
        h = t.commit_all("a plain model file")
        os.remove(t.path(LINK))
        os.symlink("x.txt", t.path(LINK))
    assert t.git("diff", "--name-status", "--", "models/") == f"T\t{LINK}"
    assert approval._dirty(str(t.root), h) == {"files": [LINK]}


@pytest.mark.parametrize("w_kind", ["empty-dir", "fifo"])
def test_T26_dirty_not_regular_both_sides_still_kind_only(t, w_kind):
    """Deliberately not done (only links get the target comparison): HEAD's .ttl is a gitlink and W's is a directory
    or a FIFO; both read as "not-regular" and still count as equal, even when git status shows T (the FIFO)."""
    from aisep import approval, gitio
    feature(t)
    c = t.rev()
    rel = "models/procurement/g.ttl"
    t.git("update-index", "--add", "--cacheinfo", f"160000,{c},{rel}")
    t.git("commit", "-q", "-m", "a gitlink .ttl")
    h = t.rev()
    if w_kind == "empty-dir":
        os.makedirs(t.path(rel), exist_ok=True)
    else:
        os.mkfifo(t.path(rel))
    assert gitio.commit_files(str(t.root), h)[rel] == "not-regular"
    assert t.git("status", "--porcelain", "--", "models/") == ("" if w_kind == "empty-dir" else f"T {rel}")
    assert approval._dirty(str(t.root), h) is None


@pytest.mark.parametrize("fault,reason", [("vanished", {"reason": "vanished"}),
                                          ("eio", {"reason": "unreadable", "errno": "EIO"}),
                                          ("einval", {"reason": "unreadable", "errno": "EINVAL"})])
def test_T26_dirty_link_unreadable_target(t, monkeypatch, fault, reason):
    """readlink failing after the link was listed and read as a link follows the readErrors rules of reading a file:
    gone → vanished; any other OSError (EINVAL: no longer a link) → unreadable with its errno name."""
    from aisep import approval
    h = _linked_feature(t)
    orig = os.readlink

    def readlink(path, *, dir_fd=None):
        if path == os.fsencode("link.ttl") and dir_fd is not None:
            raise {"vanished": FileNotFoundError(errno.ENOENT, "gone"), "eio": OSError(errno.EIO, "I/O"),
                   "einval": OSError(errno.EINVAL, "not a link")}[fault]
        return orig(path, dir_fd=dir_fd)
    monkeypatch.setattr(os, "readlink", readlink)
    assert approval._dirty(str(t.root), h) == {"files": [LINK], "readErrors": [{"file": LINK, **reason}]}


def test_T26_link_record_approval_whole_call(t):
    """Whole call, in this test's temporary repository (no record is ever written with a link .ttl in W). A committed
    link .ttl fails the gate of step 3, so Approved stops there (GATE_FAILED) and never reaches step 7; Rejected needs
    no PASS and does: retargeting the link (not staged) is now DIRTY_WORKTREE at step 7 (before: passed step 7 and was
    refused later, PATH_OUTSIDE_ROOT from step 6's read of W); the link left alone passes step 7 (_dirty is None) and
    is still refused by step 6, unchanged."""
    from aisep import approval
    from aisep.errors import AisepError
    h = _linked_feature(t)
    _relink(t, "y.txt")
    n, st = commits(t), t.git("status", "--porcelain")
    with pytest.raises(AisepError) as ei:
        approval.governance_record_approval(cfg(t), **kw(t, head=h))
    assert ei.value.code == "GATE_FAILED", ei.value
    with pytest.raises(AisepError) as ei:
        approval.governance_record_approval(cfg(t), **kw(t, head=h, decision="Rejected"))
    assert ei.value.code == "DIRTY_WORKTREE" and ei.value.details == {"files": [LINK]}, ei.value
    assert commits(t) == n and t.git("status", "--porcelain") == st
    _relink(t, "x.txt")
    assert approval._dirty(str(t.root), h) is None
    with pytest.raises(AisepError) as ei:
        approval.governance_record_approval(cfg(t), **kw(t, head=h, decision="Rejected"))
    assert ei.value.code == "PATH_OUTSIDE_ROOT" and ei.value.details == {"file": LINK}, ei.value
    assert commits(t) == n and t.git("status", "--porcelain", "--", "models/") == ""


def test_T26_link_retargeted_duplicate_now_dirty(t):
    """The one whole-call result that was a success before: the same Rejected record is already on the branch, so the
    call returned duplicate: true (nothing written) before reaching step 6. With the link retargeted it is now
    DIRTY_WORKTREE at step 7; with the link left alone it is still the duplicate answer."""
    from aisep import approval
    from aisep.errors import AisepError
    h = _linked_feature(t)
    t.approve("GateArchitecture", ["newThing"], evidence=h, decision="Rejected")
    _relink(t, "y.txt")
    n = commits(t)
    with pytest.raises(AisepError) as ei:
        approval.governance_record_approval(cfg(t), **kw(t, head=h, decision="Rejected"))
    assert ei.value.code == "DIRTY_WORKTREE" and ei.value.details == {"files": [LINK]}, ei.value
    _relink(t, "x.txt")
    r = approval.governance_record_approval(cfg(t), **kw(t, head=h, decision="Rejected"))
    assert r["duplicate"] is True and commits(t) == n


# ================================================================== refusals of the input table (no commit, no file)

@pytest.mark.parametrize("over,code", [
    (dict(model="nosuch"), "MODEL_NOT_FOUND"),
    (dict(gate="GateFoo"), "GATE_UNKNOWN"),
    (dict(approves=("notThere",)), "ELEMENT_NOT_FOUND"),
    (dict(activity=dict(agent=BOT, sessionRef="s1", startedAt="yesterday")), "INVALID_DATETIME"),
    (dict(activity=dict(agent=BOT, sessionRef="s1", startedAt="2026-11-20T12:00:00Z", endedAt="2026-11-20T10:00:00Z")),
     "ACTIVITY_TIME_ORDER"),
    (dict(activity=dict(agent=BOT, sessionRef="s1", startedAt="2026-11-20T09:00:00Z", branch="feat/other")),
     "INVALID_ARGUMENT"),
])
def test_input_refusals_write_nothing(t, over, code):
    feature(t)
    n, st = commits(t), t.git("status", "--porcelain")
    ra_err(code, t, **over)
    assert commits(t) == n and t.git("status", "--porcelain") == st


# ================================================================== T28 PROV minimal stub (module side)

def test_T28_ai_agent_associated_ok_but_not_approver(t):
    """Q4-C: an activity may be associated with an aisep:AIAgent; an AIAgent may not approve (APPROVER_NOT_ALLOWED)."""
    declared = subprocess.run(["grep", "-rqE", r"^aisep:AIAgent\s+a\s", str(t.root / "modules")]).returncode == 0
    t.write("models/procurement/governance.ttl", "\n:claudeBot a aisep:AIAgent ;\n    arch:inModel <" + M +
            "> ;\n    skos:prefLabel \"Claude 代理\"@zh .\n", "a")
    t.commit_all("an AI agent")
    feature(t)
    if not declared:
        _missing.append("实现未写：PROV 最小桩（模块未声明 aisep:AIAgent，T28）")
        return
    assert T.model_gate(cfg(t), repo=str(t.root))["result"] == "PASS"
    ra(t, activity=activity(agent=M + "claudeBot"))
    error("APPROVER_NOT_ALLOWED", A, F, cfg(t), **{**kw(t, gate="GateDesign"), "approvedBy": M + "claudeBot"})


# ================================================================== T39 / T40 record_approval side (U4①)

def _release_branch(t, r):
    name = f"approval/release-{r[:7]}-20261120110000"
    t.git("worktree", "add", "-q", "-b", name, str(t.tmp / "w-release"), r)
    return name


def test_T40_release_success_evidence_r_no_activity(t):
    r = t.rev(MAIN)
    name = _release_branch(t, r)
    res = call(A, F, cfg(t), **kw(t, gate="GateRelease", approves=("quoteApproval",), branch=name, head=r))
    if pending(res):
        return
    assert res["evidence"] == r and res["activity"] is None
    assert "AgentActivity" not in t.git("show", f"{res['commit']}:{res['approval']['file']}")


@pytest.mark.parametrize("case", ["gate-architecture", "gate-architecture-with-activity", "release-with-activity"])
def test_T40_mainline_head_rules(t, case):
    r = t.rev(MAIN)
    name = _release_branch(t, r)
    gate = "GateRelease" if case == "release-with-activity" else "GateArchitecture"
    extra = {"activity": activity()} if "activity" in case else {}
    n = commits(t)
    e = error("INVALID_ARGUMENT", A, F, cfg(t), **kw(t, gate=gate, approves=("quoteApproval",), branch=name, head=r),
              **extra)
    assert commits(t) == n
    if not pending(e):
        if case == "release-with-activity":
            assert "activity" in e.details["rejectedFields"]
        else:
            assert e.details["reason"] == "mainline-head-gate-not-release"


def test_T40_release_head_only_on_feature(t):
    h = feature(t)
    n = commits(t)
    e = ra_err("INVALID_ARGUMENT", t, gate="GateRelease", head=h)
    assert commits(t) == n
    if not pending(e):
        assert e.details["reason"] == "release-head-not-on-main"


def test_T39_gate_architecture_on_release_approval_commit(t):
    """核对轮 4: headCommit = A (the release approval commit, effective content commit R) → still mainline."""
    r = t.rev(MAIN)
    name = _release_branch(t, r)
    w = t.tmp / "w-release"
    git(w, "config", "user.name", "t"); git(w, "config", "user.email", "t@example.invalid")
    from fixtures.topology import PREFIXES as P
    local = f"approval-20261120100000-release-{r[:7]}"
    (w / GOV / f"{local}.ttl").write_text(P + record_ttl(local, "GateRelease", ["quoteApproval"], r), encoding="utf-8")
    git(w, "add", "-A"); git(w, "commit", "-q", "-m", "release approval", "--trailer", f"AISEP-Evidence: {r}")
    a = git(w, "rev-parse", "HEAD")
    e = error("INVALID_ARGUMENT", A, F, cfg(t), **kw(t, approves=("quoteApproval",), branch=name, head=a))
    if not pending(e):
        assert e.details["reason"] == "mainline-head-gate-not-release"


def test_T39_branch_from_latest_main_with_old_r_stale(t):
    r = t.rev(MAIN)
    t.checkout("main"); m = t.add_element("later", "之后的提交")
    name = _release_branch(t, m)
    n = commits(t)
    ra_err("STALE_HEAD", t, gate="GateRelease", approves=("quoteApproval",), branch=name, head=r)
    assert commits(t) == n


# ================================================================== T43 one record per file (record_approval side)

def test_T43_two_branches_each_one_file_merge_clean(t):
    h = feature(t, "feat/a", "thingA", "甲")
    t.checkout("main", new="feat/b")
    hb = t.relabel("supplier", "供应商V2")
    t.checkout("feat/a")
    t.git("worktree", "add", "-q", str(t.tmp / "w-feat-b"), "feat/b")
    ra_ = call(A, F, cfg(t), **kw(t, approves=("thingA",), branch="feat/a", head=h))
    rb = call(A, F, cfg(t), **{**kw(t, approves=("supplier",), branch="feat/b", head=hb),
                               "now": datetime(2026, 11, 20, 11, 0, 5, tzinfo=timezone.utc)})
    if pending(rb):
        return
    for res in (ra_, rb):
        assert len(added_files(t, res["commit"])) == 1 and added_files(t, res["commit"])[0].startswith(f"A\t{GOV}/")
    t.checkout("main")
    t.git("merge", "-q", "--no-ff", "-m", "Merge feat/a", "feat/a")
    t.git("merge", "-q", "--no-ff", "-m", "Merge feat/b", "feat/b")
    assert os.path.isfile(t.path(ra_["approval"]["file"])) and os.path.isfile(t.path(rb["approval"]["file"]))


wrap_module(globals())

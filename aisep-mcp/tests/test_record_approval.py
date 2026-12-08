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


# ================================================================== step 3 = model_gate, layout files included
# ADR-019 2026-12-07 补记（批准第 3 步补布局校验）: step 3 runs tools.gate_findings, the checks of model_gate, on the
# whole repository like mergecheck's evidence gate (model_gate without `model`). Before, it skipped layout.check:
# a layout file that is a link or not JSON left Approved writing its record with gate PASS when no other check reported
# a Violation.

VIEWS = "models/procurement/views/"
DECL = VIEWS + "procurement-platform-containers.layout.json"  # its view .ttl is in the fixture
UNDECL = VIEWS + "a.layout.json"  # no a.ttl: a layout file without a view
OTHER = "models/other/views/a.layout.json"  # outside the approved model: still in the whole-repository gate


def _layout_text(view_path):
    """A layout file in normal form, no boxes, for the view the path `view_path` names."""
    from aisep import layout
    return layout.dumps({"format": layout.FORMAT, "view": layout.view_for_path(view_path), "nodes": {}}).decode("ascii")


def _put_layout(t, rel, kind):
    """kind: symlink (to ../uml.ttl), not-json, bad-format (JSON, not aisep-layout/1), executable (a valid file, mode
    100755), wrong-view (a valid file naming another path's view), valid."""
    if kind == "symlink":
        os.makedirs(os.path.dirname(t.path(rel)), exist_ok=True)
        os.symlink("../uml.ttl", t.path(rel))
        return
    t.write(rel, "not json\n" if kind == "not-json" else '{"format": "x"}\n' if kind == "bad-format" else
            _layout_text(UNDECL if kind == "wrong-view" else rel))
    if kind == "executable":
        os.chmod(t.path(rel), 0o755)


def _strict_gate(t, h):
    import dataclasses
    return T.model_gate(dataclasses.replace(cfg(t), strict_links=True), repo=str(t.root), ref=h)


def _no_seconds(g):
    return {"result": g["result"], "summary": {k: v for k, v in g["summary"].items() if k != "seconds"}}


def _gate_failed_message(h, count):
    """The whole message of step 3's GATE_FAILED. The count comes only from the gate summary, which is not in
    details (details carry the findings), so a finding dropped from the summary alone is seen only here."""
    return f"{h[:7]} 上 gate FAIL（{count} 个违规），不能批准"


BAD_LAYOUTS = [  # (files and kinds, the Violation rules model_gate reports, N in step 3's GATE_FAILED message)
    # N is written out, not taken from a call: the feature branch has no Violation of its own and each bad file here
    # reports exactly one Violation, so N is the number of bad files (1, or 2 in the last two rows)
    ([(DECL, "symlink")], ["layout-file-mode"], 1),
    ([(UNDECL, "symlink")], ["layout-file-mode"], 1),
    ([(DECL, "not-json")], ["layout-json"], 1),
    ([(UNDECL, "not-json")], ["layout-json"], 1),
    ([(DECL, "bad-format")], ["layout-format"], 1),
    ([(VIEWS + "X.layout.json", "not-json")], ["layout-view"], 1),  # the path names no view: checked first
    ([(DECL, "executable")], ["layout-file-mode"], 1),
    ([(DECL, "wrong-view")], ["layout-view"], 1),
    ([(OTHER, "not-json")], ["layout-json"], 1),
    ([(DECL, "symlink"), (UNDECL, "not-json")], ["layout-file-mode", "layout-json"], 2),
    # two Violations of one rule: N counts Violations, not distinct rules
    ([(DECL, "symlink"), (UNDECL, "symlink")], ["layout-file-mode", "layout-file-mode"], 2),
]
BAD_IDS = ["decl-symlink", "undecl-symlink", "decl-not-json", "undecl-not-json", "decl-bad-format", "upper-stem",
           "decl-executable", "decl-wrong-view", "other-model-not-json", "decl-symlink+undecl-not-json",
           "decl+undecl-symlink"]


@pytest.mark.parametrize("decision", ["Approved", "Rejected"])
@pytest.mark.parametrize("files,rules,count", BAD_LAYOUTS, ids=BAD_IDS)
def test_step3_layout_violation_is_gate_fail(t, files, rules, count, decision):
    feature(t)
    for rel, kind in files:
        _put_layout(t, rel, kind)
    h = t.commit_all("bad layout file")
    mg = _strict_gate(t, h)
    viol = [f for f in mg["findings"] if f["severity"] == "Violation"]
    assert mg["result"] == "FAIL" and sorted(f["rule"] for f in viol) == rules, viol
    n = commits(t)
    if decision == "Approved":
        e = ra_err("GATE_FAILED", t, head=h)
        assert commits(t) == n
        assert e.details["findings"] == viol
        assert e.message == _gate_failed_message(h, count)
    else:
        r = ra(t, decision="Rejected", head=h)
        assert int(commits(t)) == int(n) + 1
        assert r["gate"] == _no_seconds(mg)


@pytest.mark.parametrize("files", [[(DECL, "valid")], [(UNDECL, "valid")], [(DECL, "valid"), (UNDECL, "valid")]],
                         ids=["decl-valid", "undecl-valid", "both-valid"])
def test_step3_valid_layout_passes_with_model_gate_summary(t, files):
    feature(t)
    for rel, kind in files:
        _put_layout(t, rel, kind)
    h = t.commit_all("valid layout file")
    mg = _strict_gate(t, h)
    # the layout check ran and reported its Warnings (layout-incomplete for a declared view, layout-orphan otherwise)
    assert mg["result"] == "PASS" and any(f["rule"].startswith("layout-") for f in mg["findings"]), mg["findings"]
    n = commits(t)
    r = ra(t, head=h)
    assert int(commits(t)) == int(n) + 1 and r["duplicate"] is False
    assert r["gate"] == _no_seconds(mg)


@pytest.mark.parametrize("committed", ["bad", "good"])
def test_step3_layout_is_read_from_head_not_the_worktree(t, committed):
    """Step 3 checks the layout files of headCommit (like model_gate(ref)), not the files on disk: a bad layout
    committed and then fixed on disk still fails; a good one committed and then broken on disk (uncommitted) passes.
    The dirty check of step 7 does not look at layout files (test_adr032_dirty_check_ignores_non_ttl)."""
    feature(t)
    _put_layout(t, DECL, "not-json" if committed == "bad" else "valid")
    h = t.commit_all("layout file")
    if committed == "bad":
        os.remove(t.path(DECL))
    else:
        _put_layout(t, UNDECL, "symlink")
    n = commits(t)
    if committed == "bad":
        e = ra_err("GATE_FAILED", t, head=h)
        assert commits(t) == n
        assert e.message == _gate_failed_message(h, 1)  # the one bad file of headCommit, not the fixed one on disk
    else:
        r = ra(t, head=h)
        assert int(commits(t)) == int(n) + 1 and r["gate"] == _no_seconds(_strict_gate(t, h))


def test_step3_replay_on_bad_layout_head_is_gate_failed_not_duplicate(t):
    """A record already on the branch for a head whose layout file is a link (written before this check, or by hand):
    the replay stops at step 3 with GATE_FAILED; it no longer returns that record as a duplicate."""
    feature(t)
    _put_layout(t, DECL, "symlink")
    h = t.commit_all("layout link")
    t.approve("GateArchitecture", ["newThing"], evidence=h)
    n = commits(t)
    e = ra_err("GATE_FAILED", t, head=h)
    assert commits(t) == n
    assert e.message == _gate_failed_message(h, 1)  # the link's layout-file-mode; the feature branch has no other


# Another check already reports a Violation (ADR-019, the 补记 on step 3's layout check): the three calls were
# GATE_FAILED / GATE_FAILED / FAIL before and still are; the Violation list and the gate summary also count the layout
# file's Violation. not-turtle is an L0 failure: gate_findings skips L1-L4 and runs layout.check with model_ok=False
# (its file checks only); direct-triple keeps L0 passing. model_gate and step 3 share gate_findings, so comparing them
# would not see a layout finding dropped from both: the rules and the counts per layer are written out.
OTHER_VIOLATION = {"not-turtle": ("this is not turtle\n", ("L0", None), {"L0": 1, "L1": 1}),
                   "direct-triple": (PREFIXES + "\n:quoteApproval am4:accesses :quotation .\n", ("L1", None), {"L1": 2})}
LAYOUT_RULE = {"symlink": "layout-file-mode", "not-json": "layout-json"}


@pytest.mark.parametrize("decision", ["Approved", "replay", "Rejected"])
@pytest.mark.parametrize("kind", list(LAYOUT_RULE))
@pytest.mark.parametrize("other", list(OTHER_VIOLATION))
def test_step3_other_violation_and_bad_layout_both_counted(t, other, kind, decision):
    text, other_finding, by_layer = OTHER_VIOLATION[other]
    feature(t)
    t.write("models/procurement/legacy.ttl", text)
    _put_layout(t, DECL, kind)
    h = t.commit_all("another Violation and a bad layout file")
    mg = _strict_gate(t, h)
    viol = [f for f in mg["findings"] if f["severity"] == "Violation"]
    want = sorted([other_finding, ("L1", LAYOUT_RULE[kind])], key=repr)
    assert mg["result"] == "FAIL" and sorted(((f["layer"], f["rule"]) for f in viol), key=repr) == want, viol
    assert {k: v for k, v in mg["summary"]["violationsByLayer"].items() if v} == by_layer
    if decision == "replay":  # a record already on the branch for this head: no longer returned as a duplicate
        t.approve("GateArchitecture", ["newThing"], evidence=h)
    n = commits(t)
    if decision == "Rejected":
        r = ra(t, decision="Rejected", head=h)
        assert int(commits(t)) == int(n) + 1
        assert r["gate"]["result"] == "FAIL" and r["gate"]["summary"]["violations"] == 2
        assert {k: v for k, v in r["gate"]["summary"]["violationsByLayer"].items() if v} == by_layer
        assert r["gate"] == _no_seconds(mg)
    else:
        e = ra_err("GATE_FAILED", t, head=h)
        assert commits(t) == n
        assert sorted(((f["layer"], f["rule"]) for f in e.details["findings"]), key=repr) == want
        assert e.details["findings"] == viol
        # 2 = the other check's Violation + the layout file's (the sum of by_layer in both rows), also model_gate's count
        assert mg["summary"]["violations"] == 2
        assert e.message == _gate_failed_message(h, 2)


wrap_module(globals())

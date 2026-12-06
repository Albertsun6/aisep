"""S3: model_diff (docs/mcp-interface.md §5.8). Acceptance: T14, T15, T16, T19, T20 (diff part), T35, T36."""
import builtins, errno, os, re, shutil, tracemalloc
from datetime import datetime, timezone

import pyoxigraph as ox
import pytest

from conftest import commit_all, git, init_repo
from fixtures.topology import Topo
from aisep import diff, gitio, mergecheck
from aisep.errors import AisepError
from aisep.tools import Config

CFG = Config()
M = "https://aisep.example/model/procurement/"
SKOS_PREF = "http://www.w3.org/2004/02/skos/core#prefLabel"
HDR = """@prefix skos:  <http://www.w3.org/2004/02/skos/core#> .
@prefix rdfs:  <http://www.w3.org/2000/01/rdf-schema#> .
@prefix arch:  <https://meta.linked.archi/core#> .
@prefix am4:   <https://meta.linked.archi/archimate4/onto#> .
@prefix aisep: <https://aisep.example/ont/aisep#> .
@prefix :      <https://aisep.example/model/procurement/> .
"""
CODE_SUBJECTS = {M + s for s in ("quotationCode", "rel-quotationCode-implements-quotationBC", "quotationPackage",
                                 "rel-quotationPackage-realizes-quotationBC")}


def el(local, label="新元素", typ="am4:BusinessObject"):
    return f'\n:{local} a {typ} ;\n    arch:inModel <{M}> ;\n    skos:prefLabel "{label}"@zh .\n'


def add(root, text, f="am4.ttl"):
    with open(os.path.join(str(root), "models/procurement", f), "a") as fh:
        fh.write(text)


def edit(root, f, old, new):
    p = os.path.join(str(root), "models/procurement", f)
    s = open(p).read()
    assert s.count(old) == 1, old
    open(p, "w").write(s.replace(old, new))


def raises(code, fn, *a, **kw):
    with pytest.raises(AisepError) as e:
        fn(*a, **kw)
    assert e.value.code == code, (e.value.code, e.value.message)
    return e.value


def d(repo, head, **kw):
    return diff.model_diff(CFG, head, repo=str(repo), **kw)


def changes(r):
    return {(i["iri"].replace(M, ""), i["change"]) for i in r["items"]}


def status(root):
    return git(root, "status", "--porcelain", "--untracked-files=all")


# ---------------------------------------------------------------- T14: merge-base start

def test_T14_merge_base_not_main_tip(repo):
    git(repo, "branch", "feat")
    add(repo, el("mainX"))
    commit_all(repo, "main adds X")
    git(repo, "checkout", "-q", "feat")
    add(repo, el("featY"))
    commit_all(repo, "feat adds Y")
    r = d(repo, "feat", detail="items")
    assert changes(r) == {("featY", "added")} and r["base"]["viaMergeBase"] is True
    assert r["counts"]["element"] == {"added": 1, "modified": 0, "removed": 0} and r["changedElementCount"] == 1


def test_T14_stale_local_main_uses_remote_tracking(repo, tmp_path):
    b = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(repo), str(b))
    git(b, "config", "user.name", "t")
    git(b, "config", "user.email", "t@example.invalid")
    add(repo, el("teammateZ"))  # a teammate's work lands on origin/main
    commit_all(repo, "Z")
    git(b, "fetch", "-q")
    git(b, "checkout", "-q", "-b", "feat", "origin/main")
    add(b, el("featY"))
    commit_all(b, "Y")
    r = d(b, "feat", detail="items")
    assert changes(r) == {("featY", "added")} and r["base"]["mainRef"] == "refs/remotes/origin/main"
    stale = d(b, "feat", detail="items", mainRef="refs/heads/main")  # what a stale local main would have said
    assert ("teammateZ", "added") in changes(stale)


# ---------------------------------------------------------------- T15: semantics (Git ref mode, base = c0)

def _commit_case(repo, fn):
    c0 = git(repo, "rev-parse", "HEAD")
    fn(repo)
    return c0, commit_all(repo, "case")


def test_T15_added_and_label_only(repo):
    c0, c1 = _commit_case(repo, lambda r: (add(r, el("newBO")), edit(r, "am4.ttl", '"供应商"@zh', '"供货商"@zh')))
    r = d(repo, c1, base=c0, detail="triples")
    assert changes(r) == {("newBO", "added"), ("supplier", "modified")}
    sup = next(i for i in r["items"] if i["iri"] == M + "supplier")
    assert sup["changedPredicates"] == [SKOS_PREF] and "typeChanged" not in sup
    assert sup["triples"] == {"added": [[SKOS_PREF, '"供货商"@zh']], "removed": [[SKOS_PREF, '"供应商"@zh']]}


def test_T15_relationship_type_change_per_8_2_and_type_only(repo):
    c0, c1 = _commit_case(repo, lambda r: (
        edit(r, "am4.ttl", ":rel-supplier-assigned-submitQuotation a am4:Assignment",
             ":rel-supplier-serves-submitQuotation a am4:Serving"),
        edit(r, "am4.ttl", ":supplier a am4:Role", ":supplier a am4:BusinessActor")))
    r = d(repo, c1, base=c0, detail="items")
    assert r["counts"]["relationship"] == {"added": 1, "modified": 0, "removed": 1}
    rel = next(i for i in r["items"] if i["change"] == "added")
    assert rel["source"] == {"iri": M + "supplier", "label": "供应商"} and rel["target"]["iri"] == M + "submitQuotation"
    sup = next(i for i in r["items"] if i["iri"] == M + "supplier")
    assert sup["change"] == "modified" and sup["typeChanged"] is True
    assert r["touchedElementCount"] == 2  # supplier (modified) + submitQuotation (endpoint)


def test_T15_move_and_comment_prefix_only(repo):
    def move(r):
        p = os.path.join(str(r), "models/procurement/am4.ttl")
        s = open(p).read()
        block = re.search(r":supplier a am4:Role ;.*?\"Supplier\"@en \.\n", s, re.S).group(0)
        open(p, "w").write(s.replace(block, "").replace("@prefix :", "# a comment\n@prefix unused: <urn:unused#> .\n@prefix :"))
        open(os.path.join(str(r), "models/procurement/moved.ttl"), "w").write(HDR + block)
    c0, c1 = _commit_case(repo, move)
    r = d(repo, c1, base=c0, detail="items")
    assert r["items"] == [] and all(v == {"added": 0, "modified": 0, "removed": 0} for v in r["counts"].values())
    assert r["moves"] == [{"iri": M + "supplier", "files": {"base": ["models/procurement/am4.ttl"],
                                                            "head": ["models/procurement/moved.ttl"]}}]


def test_T15_view_membership_and_custom_view_subclass(repo):
    add(repo, "\n:v1 a arch:Diagram ;\n    arch:inModel <" + M + "> ;\n    skos:prefLabel \"视图\"@zh .\n")
    c0 = commit_all(repo, "view")
    add(repo, "\n:supplier arch:inView :v1 .\n:MyView rdfs:subClassOf arch:Diagram .\n"
              ":v2 a :MyView ;\n    arch:inModel <" + M + "> ;\n    skos:prefLabel \"自定义视图\"@zh .\n")
    edit(repo, "am4.ttl", "@prefix :", "@prefix rdfs:  <http://www.w3.org/2000/01/rdf-schema#> .\n@prefix :")
    c1 = commit_all(repo, "membership")
    r = d(repo, c1, base=c0, detail="items")
    kinds = {i["iri"].replace(M, ""): (i["kind"], i["change"]) for i in r["items"]}
    assert kinds == {"v1": ("view", "modified"), "v2": ("view", "added"), "MyView": ("schema", "added")}
    assert r["counts"]["element"]["modified"] == 0 and r["changedElementCount"] == 0
    assert next(i for i in r["items"] if i["iri"] == M + "v1")["changedPredicates"] == ["https://meta.linked.archi/core#inView"]


@pytest.mark.parametrize("ttl,reason", [
    ("_:a skos:related _:b .\n_:b skos:related _:a .\n", "cycle"),
    (":supplier skos:related _:s .\n:procurementManager skos:related _:s .\n_:s skos:note \"x\" .\n", "shared"),
    ("_:u skos:related :supplier .\n", "unreferenced")])
def test_T15_bnode_unsupported(repo, ttl, reason):
    c0, c1 = _commit_case(repo, lambda r: add(r, "\n" + ttl))
    e = raises("DIFF_BNODE_UNSUPPORTED", d, repo, c1, base=c0)
    assert e.details["reason"] == reason and e.details["file"] == "models/procurement/am4.ttl"


def test_T15_tree_bnode_value_change(repo):
    add(repo, "\n:supplier skos:related [ skos:note \"a\" ; skos:related [ skos:note \"deep\" ] ] .\n")
    c0 = commit_all(repo, "tree bnode")
    edit(repo, "am4.ttl", 'skos:note "deep"', 'skos:note "deeper"')
    c1 = commit_all(repo, "change inside")
    r = d(repo, c1, base=c0, detail="items")
    assert changes(r) == {("supplier", "modified")}
    assert r["items"][0]["changedPredicates"] == ["http://www.w3.org/2004/02/skos/core#related"]
    assert d(repo, c0, base=c0)["changedElementCount"] == 0


def test_T15_tree_bnode_canonical_string(repo):
    """The canonical string of a tree blank node: its "<p> o" pairs sorted (not in triple order), "; "-joined in [ ];
    a blank node without triples of its own is [] (inside a tree and as a direct value)."""
    c0 = git(repo, "rev-parse", "HEAD")
    add(repo, '\n:supplier skos:related [ skos:note "z" ; skos:altLabel "a" ; skos:related _:leaf ] , _:leaf2 .\n')
    c1 = commit_all(repo, "tree")
    skos = diff.core.SKOS
    tree = f'[<{skos}altLabel> "a"; <{skos}note> "z"; <{skos}related> []]'
    r = d(repo, c1, base=c0, detail="triples")
    assert r["items"][0]["triples"] == {"added": [[skos + "related", tree], [skos + "related", "[]"]], "removed": []}


# ---------------------------------------------------------------- T16: Git ref mode only sees commits

def test_T16_ref_mode_ignores_worktree_and_is_location_independent(repo, tmp_path):
    git(repo, "checkout", "-q", "-b", "feat")
    add(repo, el("committedY"))
    commit_all(repo, "Y")
    add(repo, el("uncommittedZ"))                 # uncommitted: must not show
    before = status(repo)
    r1 = d(repo, "feat", detail="items")
    other = tmp_path / "other"
    git(repo, "worktree", "add", "-q", "--detach", str(other), "main")
    r2 = diff.model_diff(CFG, "feat", repo=str(other), detail="items")
    assert changes(r1) == changes(r2) == {("committedY", "added")}
    assert status(repo) == before


# ---------------------------------------------------------------- T19: fast paths

def test_T19_code_only_branch_parses_nothing(repo):
    git(repo, "checkout", "-q", "-b", "feat")
    open(repo / "README.md", "w").write("code change\n")
    commit_all(repo, "code")
    n = diff.PARSE_CALLS
    r = d(repo, "feat")
    assert diff.PARSE_CALLS == n and r["changedElementCount"] == 0 and r["baseHasModels"] and r["headHasModels"]


def test_T19_no_models_either_side(tmp_path):
    r = init_repo(tmp_path / "plain")
    open(r / "README.md", "w").write("x")
    commit_all(r)
    git(r, "checkout", "-q", "-b", "feat")
    open(r / "x.py", "w").write("x")
    commit_all(r)
    res = diff.model_diff(CFG, "feat", repo=str(r))
    assert (res["baseHasModels"], res["headHasModels"]) == (False, False) and res["changedElementCount"] == 0


def test_T19_head_deletes_models(repo):
    c0 = git(repo, "rev-parse", "HEAD")
    git(repo, "rm", "-r", "-q", "models")
    c1 = commit_all(repo, "rm models")
    r = d(repo, c1, base=c0, detail="items")
    assert (r["baseHasModels"], r["headHasModels"]) == (True, False)
    assert r["items"] and all(i["change"] == "removed" for i in r["items"])
    assert r["counts"]["element"]["removed"] > 0 and r["counts"]["relationship"]["removed"] > 0


# ---------------------------------------------------------------- T20 (diff part): errors

def test_T20_diff_errors(repo, tmp_path):
    raises("REF_NOT_FOUND", d, repo, "no-such-branch")
    target = tmp_path / "x"
    raises("INVALID_ARGUMENT", d, repo, f"--output={target}")
    assert not target.exists()
    raises("INVALID_ARGUMENT", d, repo, "main", base={"worktree": "main"})
    raises("INVALID_ARGUMENT", d, repo, "main", detail="all")
    git(repo, "checkout", "-q", "--orphan", "lonely")
    commit_all(repo, "orphan")
    raises("NO_MERGE_BASE", d, repo, "lonely")


def test_T20_ambiguous_merge_base(repo):
    git(repo, "branch", "a")
    git(repo, "branch", "b")
    for br, f in (("a", "a.txt"), ("b", "b.txt")):
        git(repo, "checkout", "-q", br)
        open(repo / f, "w").write(br)
        commit_all(repo, br)
    a1, b1 = git(repo, "rev-parse", "a"), git(repo, "rev-parse", "b")
    git(repo, "checkout", "-q", "a")
    git(repo, "merge", "-q", "--no-ff", "-m", "a<-b", b1)
    git(repo, "checkout", "-q", "b")
    git(repo, "merge", "-q", "--no-ff", "-m", "b<-a", a1)
    e = raises("AMBIGUOUS_MERGE_BASE", d, repo, "a", mainRef="b")
    assert sorted(e.details["candidates"]) == sorted([a1, b1])


# ---------------------------------------------------------------- T35: worktree mode content

@pytest.fixture
def wt(repo, tmp_path):
    """feat-x checked out in its own worktree, one committed element on it; main moved on afterwards."""
    w = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "-b", "feat-x", str(w))
    add(w, el("branchY"))
    commit_all(w, "Y on branch")
    add(repo, el("mainX"))
    commit_all(repo, "X on main later")
    return w


def W(repo, **kw):
    return d(repo, {"worktree": "feat-x"}, detail="items", **kw)


def test_T35_content_rules(repo, wt):
    edit(wt, "am4.ttl", '"供应商"@zh', '"供货商"@zh')                          # (a) tracked, modified
    open(wt / "models/procurement/extra.ttl", "w").write(HDR + el("extraE"))   # (b) untracked new file
    os.remove(wt / "models/procurement/uml.ttl")                               # (c) tracked, deleted, unstaged
    open(wt / ".gitignore", "w").write("models/procurement/ignored.ttl\n")
    open(wt / "models/procurement/ignored.ttl", "w").write(HDR + el("ignoredI"))
    open(wt / "models/procurement/staged.ttl", "w").write(HDR + el("stagedS"))
    git(wt, "add", "models/procurement/staged.ttl")                            # staged, not committed
    nested = init_repo(wt / "models/nested")
    open(nested / "n.ttl", "w").write(HDR + el("nestedN"))
    commit_all(nested)
    index = git(wt, "rev-parse", "--path-format=absolute", "--git-path", "index")
    before, index_before = status(wt), open(index, "rb").read()
    r = W(repo)
    got = changes(r)
    assert ("supplier", "modified") in got and ("extraE", "added") in got and ("stagedS", "added") in got
    assert {("QuotationEntity", "removed"), ("rel-QuotationEntity-refines-quotationAggregate", "removed")} <= got
    assert ("branchY", "added") in got                                          # committed on the branch
    assert not any(n in ("mainX", "ignoredI", "nestedN") for n, _ in got)        # merge-base; ignored; nested repo
    sup = next(i for i in r["items"] if i["iri"] == M + "supplier")
    assert sup["changedPredicates"] == [SKOS_PREF]
    assert r["head"] == {"kind": "worktree", "branch": "feat-x", "headCommit": git(wt, "rev-parse", "HEAD"), "dirty": True}
    assert r["incomplete"] is False
    assert status(wt) == before                                                 # read-only, index untouched
    assert open(index, "rb").read() == index_before
    ref = d(repo, "feat-x", detail="items")                                     # Git ref mode: committed only
    assert changes(ref) == {("branchY", "added")}


def test_T35_broken_file_makes_removals_indeterminate(repo, wt):
    edit(wt, "am4.ttl", '"供应商"@zh', '"供货商"@zh')
    os.remove(wt / "models/procurement/uml.ttl")
    open(wt / "models/procurement/broken.ttl", "w").write(HDR + ":half a am4:BusinessObject ;\n")
    r = W(repo)
    assert r["incomplete"] is True and [f["file"] for f in r["failedFiles"]] == ["models/procurement/broken.ttl"]
    assert ("supplier", "modified") in changes(r)
    # R2-14: with a failed file, nothing committed-but-unseen is reported removed (the deletion becomes undecidable)
    assert not [i for i in r["items"] if i["change"] == "removed"]
    assert {M + "QuotationEntity", M + "rel-QuotationEntity-refines-quotationAggregate"} <= set(r["indeterminate"])


def test_T35_truncated_tracked_file(repo, wt):
    p = wt / "models/procurement/code.ttl"
    s = open(p).read()
    open(p, "w").write(s[: len(s) // 2])
    r = W(repo)
    assert r["incomplete"] is True and CODE_SUBJECTS <= set(r["indeterminate"])
    assert changes(r) == {("branchY", "added")}  # nothing of code.ttl is reported, least of all as removed


def test_T35_renamed_then_truncated(repo, wt):
    git(wt, "mv", "models/procurement/code.ttl", "models/procurement/code2.ttl")
    p = wt / "models/procurement/code2.ttl"
    s = open(p).read()
    open(p, "w").write(s[: len(s) // 2])
    r = W(repo)
    assert CODE_SUBJECTS <= set(r["indeterminate"]) and not [i for i in r["items"] if i["change"] == "removed"]


def test_T35_symlinks_and_fifo(repo, wt, tmp_path):
    os.symlink("/etc/hosts", wt / "models/procurement/hosts.ttl")
    p = wt / "models/procurement/pipe.ttl"
    open(p, "w").write("")
    commit_all(wt, "pipe")
    os.remove(p)
    os.mkfifo(p)
    r = W(repo)
    errs = {f["file"]: f["error"] for f in r["failedFiles"]}
    assert errs == {"models/procurement/hosts.ttl": "symlink", "models/procurement/pipe.ttl": "not-regular"}


def test_T35_parent_dir_symlink_outside(repo, wt, tmp_path):
    outside = tmp_path / "outside"
    shutil.copytree(wt / "models/procurement", outside)
    with open(outside / "am4.ttl", "a") as f:
        f.write(":SECRET_FROM_OUTSIDE a am4:BusinessObject .\n")
    shutil.rmtree(wt / "models/procurement")
    os.symlink(outside, wt / "models/procurement")
    r = W(repo)
    assert r["incomplete"] is True and {f["error"] for f in r["failedFiles"]} == {"symlink"}
    assert "SECRET_FROM_OUTSIDE" not in repr(r)


def test_T35_assume_unchanged_and_skip_worktree(repo, wt):
    edit(wt, "am4.ttl", '"供应商"@zh', '"供货商"@zh')
    git(wt, "update-index", "--assume-unchanged", "models/procurement/am4.ttl")
    assert status(wt) == ""                       # git status is silent about it ...
    assert ("supplier", "modified") in changes(W(repo))   # ... the diff is not
    git(wt, "update-index", "--no-assume-unchanged", "models/procurement/am4.ttl")
    git(wt, "checkout", "-q", "--", "models/procurement/am4.ttl")
    git(wt, "update-index", "--skip-worktree", "models/procurement/uml.ttl")
    os.remove(wt / "models/procurement/uml.ttl")
    r = W(repo)
    assert not [i for i in r["items"] if i["change"] == "removed"] and r["incomplete"] is False


def test_T35_clean_worktree_equals_ref_and_fast_path(repo, wt, tmp_path):
    r = W(repo)
    ref = d(repo, git(wt, "rev-parse", "HEAD"), detail="items")
    assert r["head"]["dirty"] is False and r["items"] == ref["items"] and r["counts"] == ref["counts"]
    w2 = tmp_path / "wt2"
    git(repo, "worktree", "add", "-q", "-b", "feat-clean", str(w2))
    n = diff.PARSE_CALLS
    r = d(repo, {"worktree": "feat-clean"})
    assert diff.PARSE_CALLS == n and r["changedElementCount"] == 0 and r["head"]["dirty"] is False


def test_T35_reread_until_stable(repo, wt, monkeypatch):
    edit(wt, "am4.ttl", '"供应商"@zh', '"供货商"@zh')  # dirty, so the files are really read (no fast path)
    p = os.path.join(str(wt), "models/procurement/am4.ttl")
    real, calls = gitio.read_file, []

    def flaky(root, rel):  # the first read of am4.ttl races with one save; later reads are stable
        data = real(root, rel)
        if rel.endswith("am4.ttl") and not calls:
            calls.append(1)
            with open(p, "a") as f:
                f.write(el("savedDuringRead"))
        return data
    monkeypatch.setattr(gitio, "read_file", flaky)
    assert ("savedDuringRead", "added") in changes(W(repo))

    def always(root, rel):
        data = real(root, rel)
        if rel.endswith("am4.ttl"):
            with open(p, "a") as f:
                f.write("\n# keeps changing\n")
        return data
    monkeypatch.setattr(gitio, "read_file", always)
    e = raises("WORKTREE_CHANGED", W, repo)
    assert e.retryable is True


# ---------------------------------------------------------------- T36: worktree location and refusal

def test_T36_refusals_open_nothing(repo, wt, tmp_path, monkeypatch):
    opened = []
    real_open, real_os_open = builtins.open, os.open
    monkeypatch.setattr(builtins, "open", lambda f, *a, **k: opened.append(str(f)) or real_open(f, *a, **k))
    monkeypatch.setattr(os, "open", lambda f, *a, **k: opened.append(str(f)) or real_os_open(f, *a, **k))
    for bad in ("/etc", str(wt), "../x", f"--output={tmp_path / 'x'}", "refs/heads/feat-x", "@{-1}", "a\\b", ""):
        raises("INVALID_ARGUMENT", d, repo, {"worktree": bad})
    e = raises("INVALID_ARGUMENT", d, repo, {"worktree": "feat-x", "path": "/etc"})
    assert e.details["rejectedFields"] == ["path"]
    assert raises("WORKTREE_NOT_FOUND", d, repo, {"worktree": "nope"}).details["branchExists"] is False
    git(repo, "branch", "parked")
    assert raises("WORKTREE_NOT_FOUND", d, repo, {"worktree": "parked"}).details["branchExists"] is True
    assert opened == [] and not (tmp_path / "x").exists()


def test_T36_pruned_outside_root_and_foreign_gitdir(repo, tmp_path):
    w = tmp_path / "gone"
    git(repo, "worktree", "add", "-q", "-b", "gone", str(w))
    shutil.rmtree(w)
    raises("WORKTREE_NOT_FOUND", d, repo, {"worktree": "gone"})
    out = tmp_path / "elsewhere" / "wt"
    git(repo, "worktree", "add", "-q", "-b", "far", str(out))
    cfg = Config(allow_roots=(str(repo),))
    raises("PATH_OUTSIDE_ROOT", diff.model_diff, cfg, {"worktree": "far"}, repo=str(repo))
    foreign = init_repo(tmp_path / "foreign")
    open(foreign / "f", "w").write("x")
    commit_all(foreign)
    w2 = tmp_path / "w2"
    git(repo, "worktree", "add", "-q", "-b", "hijack", str(w2))
    gd = os.path.join(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"), "worktrees", "w2", "gitdir")
    open(gd, "w").write(str(foreign / ".git") + "\n")
    raises("WORKTREE_NOT_FOUND", d, repo, {"worktree": "hijack"})


def test_T35_status_does_not_rewrite_index(repo, wt):
    """A touched (mtime only) tracked file makes a plain `git status` refresh and rewrite .git/index; the diff must not."""
    index = git(wt, "rev-parse", "--path-format=absolute", "--git-path", "index")
    git(wt, "status")  # settle the index first
    before = open(index, "rb").read()
    p = wt / "models/procurement/am4.ttl"
    os.utime(p, (os.stat(p).st_atime + 100, os.stat(p).st_mtime + 100))
    r = W(repo)
    assert r["head"]["dirty"] is False and open(index, "rb").read() == before


# ---------------------------------------------------------------- T35: a view whose membership may be in a failed file
# §5.8 step 4, by file (Albert 2026-12-05, replacing the by-member rule of #261): a view is undecidable when it already
# is (a failed file's committed subject, or the R2-14 fallback), when a failed file's base or headCommit version has a
# membership triple pointing to it, or when a membership the base or headCommit has is in no parsed worktree file and a
# failed file's worktree text names the view (it may have been moved there; LEX-A, see the section after these).
# A member's other triples may be in another file than its membership triple.
IN_VIEW = "https://meta.linked.archi/core#inView"
VT = M + "vt"
VIEW_BASE = {
    "views/vt.ttl": f':vt a arch:Diagram ;\n    arch:inModel <{M}> ;\n    skos:prefLabel "成员测试视图"@zh .\n',
    "vm.ttl": el("vmA") + "\n:vmA arch:inView :vt .\n",       # the membership lives in the member's own file
    "other.ttl": el("vmOther"),                                 # not a member of :vt
    "rel.ttl": f'\n:rel-vmOther-assoc-vmA a am4:Association ;\n    arch:inModel <{M}> ;\n'
               '    arch:source :vmOther ;\n    arch:target :vmA .\n',
}
REL = M + "rel-vmOther-assoc-vmA"


def _put(root, f, text):
    p = os.path.join(str(root), "models/procurement", f)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").write(HDR + text)


def _break(root, f):
    add(root, "\n:half a am4:BusinessObject ;\n", f)  # an unfinished statement: the whole file fails to parse


@pytest.fixture
def vwt(repo, tmp_path):
    """VIEW_BASE committed on main (= the base), then feat-v checked out in its own worktree."""
    for f, text in VIEW_BASE.items():
        _put(repo, f, text)
    commit_all(repo, "view base")
    w = tmp_path / "vwt"
    git(repo, "worktree", "add", "-q", "-b", "feat-v", str(w))
    return w


def VW(repo):
    return d(repo, {"worktree": "feat-v"}, detail="items")


def _iris(r):
    return {i["iri"] for i in r["items"]}


def test_T35_view_member_file_broken_makes_the_view_indeterminate(repo, vwt):
    """(a) the failed file vm.ttl has `:vmA arch:inView :vt` in its base and headCommit versions."""
    _break(vwt, "vm.ttl")
    r = VW(repo)
    assert [f["file"] for f in r["failedFiles"]] == ["models/procurement/vm.ttl"]
    assert M + "vmA" in r["indeterminate"]                          # the member itself (the failed file's subject)
    assert VT in r["indeterminate"] and VT not in _iris(r)          # not "modified: member removed"


def test_T35_view_member_committed_after_base_then_broken(repo, vwt):
    """(a), headCommit only: :vmNew and its membership were committed on the branch in nb.ttl, then nb.ttl broken."""
    _put(vwt, "nb.ttl", el("vmNew") + "\n:vmNew arch:inView :vt .\n")
    commit_all(vwt, "vmNew joins vt")
    _break(vwt, "nb.ttl")
    r = VW(repo)
    assert M + "vmNew" in r["indeterminate"]
    assert VT in r["indeterminate"] and VT not in _iris(r)          # base and worktree sides alone would say "unchanged"


def test_T35_failed_file_committed_membership_counts_even_if_a_sound_file_repeats_it(repo, vwt):
    """(a), headCommit only, by file: nb.ttl's committed version has `:vmNew arch:inView :vt`, and so does the sound
    views/vt.ttl. headCommit and the worktree both have the membership (the supplementary rule does not fire); the
    failed file's committed copy alone makes :vt undecidable."""
    _put(vwt, "nb.ttl", el("vmNew") + "\n:vmNew arch:inView :vt .\n")
    add(vwt, "\n:vmNew arch:inView :vt .\n", "views/vt.ttl")
    commit_all(vwt, "vmNew joins vt, written twice")
    _break(vwt, "nb.ttl")
    r = VW(repo)
    assert VT in r["indeterminate"] and VT not in _iris(r)


def test_T35_view_member_left_after_base_then_broken(repo, vwt):
    """(a), base only: the branch took :vmA out of :vt in vm.ttl (a commit), then vm.ttl was broken on disk (the
    worktree may have written it back)."""
    edit(vwt, "vm.ttl", "\n:vmA arch:inView :vt .\n", "\n")
    commit_all(vwt, "vmA leaves vt")
    _break(vwt, "vm.ttl")
    r = VW(repo)
    assert M + "vmA" in r["indeterminate"]
    assert VT in r["indeterminate"] and VT not in _iris(r)


def _view(r, iri=VT):
    return next(i for i in r["items"] if i["iri"] == iri)


def test_T35_member_broken_membership_added_in_a_sound_view_file_is_reported(repo, vwt):
    """(b) the member's own file is broken, its new membership is in the view file, which parses: the view's signature
    is decidable, so the real change is reported (#261 put the view in indeterminate here)."""
    add(vwt, "\n:vmOther arch:inView :vt .\n", "views/vt.ttl")
    _break(vwt, "other.ttl")
    r = VW(repo)
    assert M + "vmOther" in r["indeterminate"]                      # the member is undecidable (intermediate)
    assert VT not in r["indeterminate"]
    assert (_view(r)["change"], _view(r)["changedPredicates"]) == ("modified", [IN_VIEW])


def test_T35_member_undecidable_through_rename_membership_in_a_sound_file_is_reported(repo, vwt):
    """(b), mixed: the membership is in the view file (committed on the branch, so the base lacks it), and the member is
    undecidable only by the R2-14 fallback (its file renamed, then broken: no committed version at the new path)."""
    add(vwt, "\n:vmOther arch:inView :vt .\n", "views/vt.ttl")
    commit_all(vwt, "vmOther joins vt")
    git(vwt, "mv", "models/procurement/other.ttl", "models/procurement/other2.ttl")
    _break(vwt, "other2.ttl")
    r = VW(repo)
    assert [f["file"] for f in r["failedFiles"]] == ["models/procurement/other2.ttl"]
    assert M + "vmOther" in r["indeterminate"]
    assert VT not in r["indeterminate"]
    assert (_view(r)["change"], _view(r)["changedPredicates"]) == ("modified", [IN_VIEW])


def test_T35_member_broken_unchanged_membership_in_a_sound_file_is_neither(repo, vwt):
    """(b), nothing changed: the membership is in the view file on both sides, the member's own file is broken -> the
    view is neither reported nor indeterminate (base = the branch commit that added the membership)."""
    add(vwt, "\n:vmOther arch:inView :vt .\n", "views/vt.ttl")
    commit_all(vwt, "vmOther joins vt")
    _break(vwt, "other.ttl")
    r = d(repo, {"worktree": "feat-v"}, base="feat-v", detail="items")
    assert r["indeterminate"] == [M + "vmOther"]                    # the failure path ran; only the member is undecidable
    assert VT not in _iris(r)


def test_T35_view_membership_change_beside_an_unrelated_broken_file(repo, vwt):
    """(c) control: a sound new member, an unrelated broken file -> the view is reported modified, as without it."""
    _put(vwt, "nc.ttl", el("vmC") + "\n:vmC arch:inView :vt .\n")
    _break(vwt, "other.ttl")
    r = VW(repo)
    assert r["incomplete"] is True and M + "vmOther" in r["indeterminate"]   # the failure path did run
    assert VT not in r["indeterminate"]
    v = next(i for i in r["items"] if i["iri"] == VT)
    assert (v["kind"], v["change"], v["changedPredicates"]) == ("view", "modified", [IN_VIEW])
    assert (M + "vmC", "added") in {(i["iri"], i["change"]) for i in r["items"]}


def test_T35_only_membership_propagates_to_the_view(repo, vwt):
    """(d) control: the broken file has nothing to do with :vt; a relationship whose arch:source is the undecidable
    :vmOther is still reported (arch:source is not a membership), and :vt is neither reported nor indeterminate."""
    edit(vwt, "rel.ttl", "arch:target :vmA .", 'arch:target :vmA ;\n    skos:prefLabel "关联"@zh .')
    _break(vwt, "other.ttl")
    r = VW(repo)
    assert r["indeterminate"] == [M + "vmOther"]                    # the failure path ran; nothing else is undecidable
    assert (REL, "modified") in {(i["iri"], i["change"]) for i in r["items"]}
    assert VT not in r["indeterminate"] and VT not in _iris(r)


def test_T35_view_is_not_made_indeterminate_through_an_elaboration(repo, vwt):
    """(e) a specification that is undecidable only because its elaboration's file is broken: its own membership
    triple is in a sound file, so the view's signature is decidable and its real change is still reported."""
    _put(vwt, "spec.ttl", el("vsS", "规格", "aisep:Specification") + el("vrR", "需求", "am4:Requirement")
         + "\n:vsS arch:inView :vt .\n")
    _put(vwt, "elab.ttl", f"\n:elabV a aisep:Elaboration ;\n    arch:inModel <{M}> ;\n"
                          "    arch:source :vrR ;\n    arch:target :vsS .\n")
    commit_all(vwt, "spec in vt, elaborated")
    _put(vwt, "nc.ttl", el("vmC") + "\n:vmC arch:inView :vt .\n")
    _break(vwt, "elab.ttl")
    r = VW(repo)
    assert {M + "elabV", M + "vsS"} <= set(r["indeterminate"])     # the elaboration step did run
    assert VT not in r["indeterminate"]
    v = next(i for i in r["items"] if i["iri"] == VT)
    assert (v["change"], v["changedPredicates"]) == ("modified", [IN_VIEW])


def test_T35_membership_moved_into_a_failed_file_makes_the_view_indeterminate(repo, vwt):
    """(c) the supplementary rule: `:vmA arch:inView :vt` leaves the sound vm.ttl and is written into other.ttl, which is
    then broken. headCommit has it, no parsed worktree file does: not "member removed", but undecidable."""
    edit(vwt, "vm.ttl", "\n:vmA arch:inView :vt .\n", "\n")
    add(vwt, "\n:vmA arch:inView :vt .\n", "other.ttl")
    _break(vwt, "other.ttl")
    r = VW(repo)
    assert M + "vmA" not in r["indeterminate"]                      # the member itself is decidable (vm.ttl parses)
    assert VT in r["indeterminate"] and VT not in _iris(r)


def test_T35_one_membership_moved_into_a_failed_file_while_another_member_stays(repo, vwt):
    """(c), per membership, not per view: :vt keeps a sound member (:vmOther, committed in views/vt.ttl) while
    `:vmA arch:inView :vt` is moved, uncommitted, into a new file that is then broken. That one membership is in no
    parsed worktree file, so :vt is undecidable even though the worktree still shows it with a member."""
    add(vwt, "\n:vmOther arch:inView :vt .\n", "views/vt.ttl")
    commit_all(vwt, "vmOther joins vt")
    edit(vwt, "vm.ttl", "\n:vmA arch:inView :vt .\n", "\n")
    _put(vwt, "newf.ttl", "\n:vmA arch:inView :vt .\n")
    _break(vwt, "newf.ttl")
    r = VW(repo)
    assert [f["file"] for f in r["failedFiles"]] == ["models/procurement/newf.ttl"]
    assert r["indeterminate"] == [VT]                               # both members are decidable; only :vt is not
    assert VT not in _iris(r)


def test_T35_membership_removed_by_a_commit_beside_a_broken_file_is_reported(repo, vwt):
    """(c), the other side of the supplementary rule: a membership only the base has was removed by a commit; with an
    unrelated broken file that does not name :vt, the view is still reported modified."""
    edit(vwt, "vm.ttl", "\n:vmA arch:inView :vt .\n", "\n")
    commit_all(vwt, "vmA leaves vt")
    _break(vwt, "other.ttl")
    r = VW(repo)
    assert r["indeterminate"] == [M + "vmOther"]                    # the failure path ran
    assert (_view(r)["change"], _view(r)["changedPredicates"]) == ("modified", [IN_VIEW])


def test_T35_failed_file_membership_of_another_view_leaves_this_view_alone(repo, vwt):
    """(d) the failed file x.ttl has `:vmA arch:inView :vt2` (committed): :vt2 is undecidable, and so is :vmA (a subject
    of x.ttl), but :vt's membership of :vmA is in the sound vm.ttl, so :vt's own real change is reported."""
    _put(vwt, "views/vt2.ttl", f':vt2 a arch:Diagram ;\n    arch:inModel <{M}> ;\n    skos:prefLabel "另一张视图"@zh .\n')
    _put(vwt, "x.ttl", "\n:vmA arch:inView :vt2 .\n")
    commit_all(vwt, "vmA also in vt2")
    _put(vwt, "nc.ttl", el("vmC") + "\n:vmC arch:inView :vt .\n")
    _break(vwt, "x.ttl")
    r = VW(repo)
    assert {M + "vmA", M + "vt2"} <= set(r["indeterminate"])
    assert VT not in r["indeterminate"]
    assert (_view(r)["change"], _view(r)["changedPredicates"]) == ("modified", [IN_VIEW])


def test_T35_broken_view_file_keeps_the_view_indeterminate(repo, vwt):
    """(i) views/vt.ttl has no membership triple (:vt's membership is in vm.ttl); broken, :vt is undecidable as the
    failed file's committed subject, not "own triples removed"."""
    _break(vwt, "views/vt.ttl")
    r = VW(repo)
    assert r["indeterminate"] == [VT] and VT not in _iris(r)


def test_T35_views_do_not_cascade(repo, vwt):
    """Not done on purpose: :vt is undecidable (its file broken), and :vt is a member of :vt2 through a triple in the
    sound views/vt2.ttl; :vt2 is not made undecidable, and its own label change is reported."""
    _put(vwt, "views/vt2.ttl", f':vt2 a arch:Diagram ;\n    arch:inModel <{M}> ;\n    skos:prefLabel "上层视图"@zh .\n'
                               "\n:vt arch:inView :vt2 .\n")
    commit_all(vwt, "vt in vt2")
    edit(vwt, "views/vt2.ttl", '"上层视图"@zh', '"上层视图（改）"@zh')
    _break(vwt, "views/vt.ttl")
    r = d(repo, {"worktree": "feat-v"}, base="feat-v", detail="items")  # base = the commit that has :vt2
    assert r["indeterminate"] == [VT]
    v2 = _view(r, M + "vt2")
    assert (v2["change"], v2["changedPredicates"]) == ("modified", [SKOS_PREF])


# ---------------------------------------------------------------- T35: (iii) LEX-A, a failed file that names the view
# Albert 2026-12-05: a membership the base or headCommit has and no parsed worktree file has makes :vt undecidable only
# when a failed file's worktree text names :vt as a whole word (`<…vt>`, or `:vt` / `p:vt` not followed by a character
# that continues a Turtle local name); otherwise the membership is compared with the base as usual: one the base has is
# reported (member removed), one only headCommit has is no change of the view.
A_VT = "\n:vmA arch:inView :vt .\n"


def test_T35_lex_committed_removal_written_back_into_a_broken_file(repo, vwt):
    """P1: a commit removed `:vmA arch:inView :vt`; the worktree writes it back into other.ttl, which is then broken.
    Relative to the base nothing was removed, so :vt is undecidable, not "member removed"."""
    edit(vwt, "vm.ttl", A_VT, "\n")
    commit_all(vwt, "vmA leaves vt")
    add(vwt, A_VT, "other.ttl")
    _break(vwt, "other.ttl")
    r = VW(repo)
    assert r["indeterminate"] == [M + "vmOther", VT]                 # vmA's file parses: only (iii) can put :vt here


def test_T35_lex_committed_removal_written_back_into_a_new_broken_file(repo, vwt):
    """P1b: as above, written back into a new file (no committed version, so (ii) cannot see it)."""
    edit(vwt, "vm.ttl", A_VT, "\n")
    commit_all(vwt, "vmA leaves vt")
    _put(vwt, "newf.ttl", A_VT)
    _break(vwt, "newf.ttl")
    r = VW(repo)
    assert r["indeterminate"] == [VT]


def test_T35_lex_full_iri_names_the_view(repo, vwt):
    """P1b with the membership written back with full IRIs only (`<…vmA> <…inView> <…vt>`): the angle-bracket form
    counts too."""
    edit(vwt, "vm.ttl", A_VT, "\n")
    commit_all(vwt, "vmA leaves vt")
    _put(vwt, "newf.ttl", f"\n<{M}vmA> <{IN_VIEW}> <{VT}> .\n")
    _break(vwt, "newf.ttl")
    assert ":vt" not in open(vwt / "models/procurement/newf.ttl").read()
    r = VW(repo)
    assert r["indeterminate"] == [VT]


def test_T35_lex_uncommitted_removal_beside_an_unrelated_broken_file_is_reported(repo, vwt):
    """V4: `:vmA arch:inView :vt` removed, not committed; the broken other.ttl does not name :vt -> the real removal is
    reported (only looking at headCommit hid it)."""
    edit(vwt, "vm.ttl", A_VT, "\n")
    _break(vwt, "other.ttl")
    r = VW(repo)
    assert r["indeterminate"] == [M + "vmOther"]                    # the failure path ran
    assert (_view(r)["change"], _view(r)["changedPredicates"]) == ("modified", [IN_VIEW])


def test_T35_lex_a_mention_in_a_comment_counts(repo, vwt):
    """The text match does not parse: :vt named only in a comment of the broken file still makes :vt undecidable (the
    safe direction); the same removal without the comment is reported (previous test)."""
    edit(vwt, "vm.ttl", A_VT, "\n")
    add(vwt, "\n# 视图 :vt 的成员待补\n", "other.ttl")
    _break(vwt, "other.ttl")
    r = VW(repo)
    assert r["indeterminate"] == [M + "vmOther", VT]


def test_T35_lex_an_unreadable_failed_file_names_every_view(repo, vwt):
    """A failed file that cannot be read (a symlink) is taken to name every view: the uncommitted removal beside it is
    undecidable, not reported (its content is unknown)."""
    edit(vwt, "vm.ttl", A_VT, "\n")
    os.symlink("other.ttl", vwt / "models/procurement/link.ttl")
    r = VW(repo)
    assert {f["file"]: f["error"] for f in r["failedFiles"]} == {"models/procurement/link.ttl": "symlink"}
    assert r["indeterminate"] == [VT]


def _with_vt2(vwt):
    """Commit :vt2 (with member :vmB, whose own file is vb.ttl) on the branch; tests then diff against feat-v."""
    _put(vwt, "views/vt2.ttl", f':vt2 a arch:Diagram ;\n    arch:inModel <{M}> ;\n    skos:prefLabel "另一张视图"@zh .\n'
                               "\n:vmB arch:inView :vt2 .\n")
    _put(vwt, "vb.ttl", el("vmB"))
    commit_all(vwt, "vt2 with vmB")


@pytest.mark.parametrize("case", ["R1", "R4", "R6"])
def test_T35_lex_retarget_beside_a_broken_file_reports_both_halves(repo, vwt, case):
    """Retarget, not committed: `:vmA arch:inView :vt` becomes `:vmA arch:inView :vt2` (R1: in views/vt2.ttl; R4: in a
    new sound file; R6: in views/vt2.ttl, and the broken file is vt2's other member's). No failed file names :vt, so
    both "vmA left vt" and "vmA joined vt2" are reported."""
    _with_vt2(vwt)
    edit(vwt, "vm.ttl", A_VT, "\n")
    if case == "R4":
        _put(vwt, "nv.ttl", "\n:vmA arch:inView :vt2 .\n")
    else:
        add(vwt, "\n:vmA arch:inView :vt2 .\n", "views/vt2.ttl")
    broken = "vb.ttl" if case == "R6" else "other.ttl"
    _break(vwt, broken)
    r = d(repo, {"worktree": "feat-v"}, base="feat-v", detail="items")
    assert r["indeterminate"] == [M + ("vmB" if case == "R6" else "vmOther")]
    for v in (VT, M + "vt2"):
        assert (_view(r, v)["change"], _view(r, v)["changedPredicates"]) == ("modified", [IN_VIEW])


def test_T35_lex_whole_word_vt_is_not_named_by_vt2(repo, vwt):
    """R8: retarget as above, and views/vt2.ttl (holding the new membership) is broken. Its text has `:vt2` but no
    `:vt`: :vt2 is undecidable ((i)/(ii)), :vt reports the removal (a substring match would hide it)."""
    _with_vt2(vwt)
    edit(vwt, "vm.ttl", A_VT, "\n")
    add(vwt, "\n:vmA arch:inView :vt2 .\n", "views/vt2.ttl")
    _break(vwt, "views/vt2.ttl")
    r = d(repo, {"worktree": "feat-v"}, base="feat-v", detail="items")
    assert r["indeterminate"] == [M + "vmB", M + "vt2"]
    assert (_view(r)["change"], _view(r)["changedPredicates"]) == ("modified", [IN_VIEW])


def test_T35_lex_a_dotted_local_name_continues_the_word(repo, vwt):
    """`:vt.old` is another local name (a '.' followed by a name character continues it): the broken file names :vt.old,
    not :vt, so the uncommitted removal from :vt is reported."""
    edit(vwt, "vm.ttl", A_VT, "\n")
    _put(vwt, "newf.ttl", "\n:vmA arch:inView :vt.old .\n")
    _break(vwt, "newf.ttl")
    r = VW(repo)
    assert [f["file"] for f in r["failedFiles"]] == ["models/procurement/newf.ttl"] and r["indeterminate"] == []
    assert (_view(r)["change"], _view(r)["changedPredicates"]) == ("modified", [IN_VIEW])


def test_T35_lex_the_local_name_counts_only_after_a_colon(repo, vwt):
    """`<https://other.example/x/vt>` ends with `vt` but has neither `:vt` nor `<…procurement/vt>`: the broken file does
    not name :vt, so the uncommitted removal from :vt is reported."""
    edit(vwt, "vm.ttl", A_VT, "\n")
    _put(vwt, "newf.ttl", "\n:vmA arch:inView <https://other.example/x/vt> .\n")
    _break(vwt, "newf.ttl")
    r = VW(repo)
    assert [f["file"] for f in r["failedFiles"]] == ["models/procurement/newf.ttl"] and r["indeterminate"] == []
    assert (_view(r)["change"], _view(r)["changedPredicates"]) == ("modified", [IN_VIEW])


def test_T35_lex_another_prefix_with_the_same_local_name_counts(repo, vwt):
    """`proc:vt` under another prefix label for the same namespace is named (only the local name after ':' is looked
    at)."""
    edit(vwt, "vm.ttl", A_VT, "\n")
    _put(vwt, "newf.ttl", f"@prefix proc: <{M}> .\n\n:vmA arch:inView proc:vt .\n")
    _break(vwt, "newf.ttl")
    r = VW(repo)
    assert r["indeterminate"] == [VT]


def test_T35_lex_a_prefix_that_splits_the_iri_elsewhere_is_missed(repo, vwt):
    """Limit: `pv:t` with `@prefix pv: <…/procurement/v>` is the same IRI as :vt, but the text has neither `:vt` nor
    `<…vt>`; :vt is reported as before (member removed). Intermediate: the failure path ran on the moved membership."""
    edit(vwt, "vm.ttl", A_VT, "\n")
    _put(vwt, "newf.ttl", f"@prefix pv: <{M}v> .\n\n:vmA arch:inView pv:t .\n")
    _break(vwt, "newf.ttl")
    r = VW(repo)
    assert [f["file"] for f in r["failedFiles"]] == ["models/procurement/newf.ttl"] and r["indeterminate"] == []
    assert (_view(r)["change"], _view(r)["changedPredicates"]) == ("modified", [IN_VIEW])


def _escaped_view(vwt, local, written):
    """Commit a view whose local name needs care in Turtle, with :vmOther as its member (in views/ve.ttl)."""
    _put(vwt, "views/ve.ttl", f':{written} a arch:Diagram ;\n    arch:inModel <{M}> ;\n    skos:prefLabel "转义视图"@zh .\n'
                              f"\n:vmOther arch:inView :{written} .\n")
    commit_all(vwt, "escaped view")
    edit(vwt, "views/ve.ttl", f"\n:vmOther arch:inView :{written} .\n", "\n")
    _put(vwt, "newf.ttl", f"\n:vmOther arch:inView :{written} .\n")
    _break(vwt, "newf.ttl")
    return M + local


def test_T35_lex_a_percent_escape_is_matched_as_written(repo, vwt):
    """`%41` stays in the IRI as written (Turtle does not decode it), so `:ve%41x` is the local name and is named."""
    v = _escaped_view(vwt, "ve%41x", "ve%41x")
    r = d(repo, {"worktree": "feat-v"}, base="feat-v", detail="items")
    assert r["indeterminate"] == [v]


def test_T35_lex_a_backslash_escape_is_missed(repo, vwt):
    """Limit: the IRI …/ve~x is written `:ve\\~x`; the text does not contain the local name `ve~x`, so the moved
    membership is reported as removed (the old behaviour)."""
    v = _escaped_view(vwt, "ve~x", "ve\\~x")
    r = d(repo, {"worktree": "feat-v"}, base="feat-v", detail="items")
    assert r["indeterminate"] == []
    assert (_view(r, v)["change"], _view(r, v)["changedPredicates"]) == ("modified", [IN_VIEW])


# Each row of the PR's "whole word" table: a name that only starts like :vt (or <…vt>) is another name, so the broken
# file does not name :vt and the uncommitted removal from :vt is reported, not hidden.
@pytest.mark.parametrize("written", [
    pytest.param(":vt%41", id="pct"), pytest.param(":vt\\~x", id="esc"), pytest.param(":vt:x", id="colon"),
    pytest.param(":vt-x", id="dash"), pytest.param(":vt_x", id="underscore"),
    pytest.param(":vté", id="e-acute"), pytest.param(":vt·", id="middot"),
    pytest.param(":vt́", id="combining"), pytest.param(":vt视图", id="cjk"),
    pytest.param(f"<{M}vt2>", id="full-iri-vt2"), pytest.param(":VT", id="upper")])
def test_T35_lex_a_name_that_continues_vt_does_not_name_it(repo, vwt, written):
    edit(vwt, "vm.ttl", A_VT, "\n")
    _put(vwt, "newf.ttl", f"\n:vmA arch:inView {written} .\n")
    _break(vwt, "newf.ttl")
    r = VW(repo)
    assert [f["file"] for f in r["failedFiles"]] == ["models/procurement/newf.ttl"] and r["indeterminate"] == []
    assert (_view(r)["change"], _view(r)["changedPredicates"]) == ("modified", [IN_VIEW])


def test_T35_lex_a_final_dot_ends_the_word(repo, vwt):
    """`:vt.` at the end of a statement (no space before the '.') is :vt: a local name cannot end with '.'."""
    edit(vwt, "vm.ttl", A_VT, "\n")
    _put(vwt, "newf.ttl", "\n:vmA arch:inView :vt.\n")
    _break(vwt, "newf.ttl")
    r = VW(repo)
    assert r["indeterminate"] == [VT]


def test_T35_lex_the_local_name_is_cut_at_a_hash(repo, vwt):
    """A view in a `…#` namespace (`h:hv`, `@prefix h: <…/procurement/ns#>`): its local name is what follows the '#'."""
    hv, h = "\n:vmOther arch:inView h:hv .\n", f"@prefix h: <{M}ns#> .\n"
    _put(vwt, "views/vh.ttl", h + f'\nh:hv a arch:Diagram ;\n    arch:inModel <{M}> ;\n    skos:prefLabel "井号视图"@zh .\n'
                              + hv)
    commit_all(vwt, "hash view")
    edit(vwt, "views/vh.ttl", hv, "\n")
    _put(vwt, "newf.ttl", h + hv)
    _break(vwt, "newf.ttl")
    r = d(repo, {"worktree": "feat-v"}, base="feat-v", detail="items")
    assert r["indeterminate"] == [M + "ns#hv"]


def test_T35_lex_a_membership_only_headcommit_has_counts(repo, vwt):
    """(iii) reads headCommit too: the branch commits `:vmOther arch:inView :vt` in other.ttl, the worktree moves it,
    uncommitted, into a new broken file. The base never had it, (ii) cannot see a new file: only headCommit's copy
    puts :vt here."""
    add(vwt, "\n:vmOther arch:inView :vt .\n", "other.ttl")
    commit_all(vwt, "vmOther joins vt")
    edit(vwt, "other.ttl", "\n:vmOther arch:inView :vt .\n", "\n")
    _put(vwt, "newf.ttl", "\n:vmOther arch:inView :vt .\n")
    _break(vwt, "newf.ttl")
    r = VW(repo)
    assert [f["file"] for f in r["failedFiles"]] == ["models/procurement/newf.ttl"]
    assert r["indeterminate"] == [VT] and r["items"] == []


# A membership only headCommit has (the branch commits `:vmOther arch:inView :vt` in other.ttl; the base never had it),
# then removed from other.ttl in the worktree, uncommitted: relative to the base nothing about :vt changed. Deleted
# beside an unrelated broken file, or moved into a new broken file the text match misses (cut at `:v`), the view is not
# reported (no "member removed"); moved into a new broken file that names :vt, :vt is undecidable.
@pytest.mark.parametrize("how", ["delete", "move-cut", "move-named"])
def test_T35_lex_a_membership_only_headcommit_has_is_no_change_when_missed(repo, vwt, how):
    t = "\n:vmOther arch:inView :vt .\n"
    add(vwt, t, "other.ttl")
    commit_all(vwt, "vmOther joins vt")
    assert t.strip() in git(vwt, "show", "HEAD:models/procurement/other.ttl")       # headCommit has it ...
    assert t.strip() not in git(repo, "show", "main:models/procurement/other.ttl")  # ... the base does not
    edit(vwt, "other.ttl", t, "\n")
    if how == "delete":
        _break(vwt, "rel.ttl")                                    # unrelated: rel.ttl does not mention :vt
    elif how == "move-cut":
        _put(vwt, "newf.ttl", "\n:vmOther arch:inView :v")        # cut inside the view's name
    else:
        _put(vwt, "newf.ttl", t)
        _break(vwt, "newf.ttl")
    r = VW(repo)
    failed = "rel.ttl" if how == "delete" else "newf.ttl"
    assert [f["file"] for f in r["failedFiles"]] == ["models/procurement/" + failed]   # the failure path ran
    named = diff._names([open(vwt / "models/procurement" / failed, encoding="utf-8").read()], VT)
    assert named is (how == "move-named")
    assert r["indeterminate"] == {"delete": [REL], "move-cut": [], "move-named": [VT]}[how]
    assert r["items"] == []


@pytest.mark.parametrize("text,brk", [
    pytest.param("\n:vmA arch:inV", False, id="cut-before-the-name"),
    pytest.param("\n:vmA arch:inView :v", False, id="cut-inside-the-name"),
    pytest.param(f"\n@base <{M}> .\n:vmA arch:inView <vt> .\n", True, id="base-relative-iri")])
def test_T35_lex_a_failed_file_without_the_whole_word_is_missed(repo, vwt, text, brk):
    """Limit: the membership moved, uncommitted, into a new file that stops before or inside the view's name (written
    half-way), or names it as a relative IRI under @base: the text has neither `:vt` nor `<…vt>`, so :vt is reported as
    before (member removed)."""
    edit(vwt, "vm.ttl", A_VT, "\n")
    _put(vwt, "newf.ttl", text)
    if brk:
        _break(vwt, "newf.ttl")
    r = VW(repo)
    assert [f["file"] for f in r["failedFiles"]] == ["models/procurement/newf.ttl"] and r["indeterminate"] == []
    assert (_view(r)["change"], _view(r)["changedPredicates"]) == ("modified", [IN_VIEW])


def test_T35_lex_a_membership_only_the_worktree_has_never_counts(repo, vwt):
    """Not done on purpose: (iii) looks at memberships the base or headCommit has, not at new ones. The broken newf.ttl
    names :vt (a new membership only there, invisible), and a sound nc.ttl adds :vmC to :vt: :vt reports vmC joining."""
    _put(vwt, "newf.ttl", "\n:vmOther arch:inView :vt .\n")
    _break(vwt, "newf.ttl")
    _put(vwt, "nc.ttl", el("vmC") + "\n:vmC arch:inView :vt .\n")
    r = VW(repo)
    assert [f["file"] for f in r["failedFiles"]] == ["models/procurement/newf.ttl"] and r["indeterminate"] == []
    assert (_view(r)["change"], _view(r)["changedPredicates"]) == ("modified", [IN_VIEW])


def test_T35_lex_move_plus_add_keeps_the_view_indeterminate(repo, vwt):
    """Limit (MOVE+add): `:vmA arch:inView :vt` moved into a new broken file while a sound nc.ttl adds :vmC to :vt. The
    view is undecidable as a whole, so vmC joining is not reported either (the element :vmC is still added)."""
    edit(vwt, "vm.ttl", A_VT, "\n")
    _put(vwt, "newf.ttl", A_VT)
    _break(vwt, "newf.ttl")
    _put(vwt, "nc.ttl", el("vmC") + "\n:vmC arch:inView :vt .\n")
    r = VW(repo)
    assert r["indeterminate"] == [VT] and VT not in _iris(r)
    assert (M + "vmC", "added") in {(i["iri"], i["change"]) for i in r["items"]}


# ---------------------------------------------------------------- deep blank nodes and unreadable files (parseneg A, C)

RDF = diff.core.NS["rdf"]
SEE_ALSO = diff.core.NS["rdfs"] + "seeAlso"
SKOS_RELATED = diff.core.NS["skos"] + "related"
DEEP_FILE = "models/procurement/deep.ttl"
SHAPES = [("list", 500), ("list", 5000), ("nested", 5000)]


def _deep(shape, n):
    """(Turtle object, its canonical string built here independently of diff.py): a flat RDF list of n items
    (n blank nodes deep), or n blank nodes nested through skos:related."""
    if shape == "list":
        ttl, want = "( " + " ".join([":supplier"] * n) + " )", f"<{RDF}nil>"
        for _ in range(n):
            want = f"[<{RDF}first> <{M}supplier>; <{RDF}rest> {want}]"
    else:
        ttl, want = "[ skos:related " * n + ":supplier" + " ]" * n, f"<{M}supplier>"
        for _ in range(n):
            want = f"[<{SKOS_RELATED}> {want}]"
    return ttl, want


def _deep_ttl(local, shape, n):
    ttl, want = _deep(shape, n)
    return HDR + f"\n:{local} rdfs:seeAlso {ttl} .\n", want


@pytest.mark.parametrize("shape,n", SHAPES)
def test_deep_blank_nodes_ref_mode(repo, shape, n):
    """parseneg A: a flat list of 500 items was already deep enough for the recursive canonicalisation (RecursionError
    -> INTERNAL). The whole list is one canonical string, the same one the recursive version wrote."""
    c0 = git(repo, "rev-parse", "HEAD")
    text, want = _deep_ttl("supplier", shape, n)
    open(os.path.join(str(repo), DEEP_FILE), "w").write(text)
    c1 = commit_all(repo, "deep")
    r = d(repo, c1, base=c0, detail="triples")
    assert changes(r) == {("supplier", "modified")}
    assert r["items"][0]["triples"] == {"added": [[SEE_ALSO, want]], "removed": []}


@pytest.mark.parametrize("shape,n", SHAPES)
def test_deep_blank_nodes_worktree_mode(repo, wt, shape, n):
    text, want = _deep_ttl("supplier", shape, n)
    open(os.path.join(str(wt), DEEP_FILE), "w").write(text)
    r = d(repo, {"worktree": "feat-x"}, detail="triples")
    assert r["incomplete"] is False and changes(r) == {("supplier", "modified"), ("branchY", "added")}
    sup = next(i for i in r["items"] if i["iri"] == M + "supplier")
    assert sup["triples"] == {"added": [[SEE_ALSO, want]], "removed": []}


@pytest.mark.parametrize("shape,n", SHAPES)
def test_deep_blank_nodes_merge_check_side(repo, shape, n):
    """mergecheck._side (merge_check, release-check) builds the same diff.Side."""
    text, want = _deep_ttl("supplier", shape, n)
    open(os.path.join(str(repo), DEEP_FILE), "w").write(text)
    side = mergecheck._side(str(repo), commit_all(repo, "deep"))
    assert (SEE_ALSO, want) in side.sig[M + "supplier"]


@pytest.mark.parametrize("shape,n", SHAPES)
def test_deep_blank_nodes_merge_check(template, tmp_path, shape, n):
    """merge_check end to end: a deep value added to the approved :auditTrail is seen as a change to it (the same
    verdict as any other new property), not an uncaught RecursionError; the one on the new :newBO is not."""
    t = Topo(template, tmp_path)
    t.checkout("main", new="feat/deep")
    t.write(DEEP_FILE, _deep_ttl("auditTrail", shape, n)[0] + el("newBO")
            + f"\n:newBO rdfs:seeAlso {_deep(shape, n)[0]} .\n")
    problems = mergecheck.merge_check(str(t.root), t.commit_all("deep"), "refs/heads/main", head_ref="feat/deep",
                                      now=datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc))
    assert [(p["reason"], p.get("iri")) for p in problems] == [  # the gate refuses blank nodes in model files
        ("merge-result-gate-failed", None), ("unapproved-change-to-approved", M + "auditTrail")], problems


def test_deep_blank_node_cycle_is_still_refused(repo):
    """A cycle of 5000 blank nodes (only referenced by each other) -> DIFF_BNODE_UNSUPPORTED, reason cycle, naming the
    first blank node of the cycle in triple order, as before."""
    c0 = git(repo, "rev-parse", "HEAD")
    open(os.path.join(str(repo), DEEP_FILE), "w").write(
        HDR + "".join(f"_:b{i} skos:related _:b{(i + 1) % 5000} .\n" for i in range(5000)))
    c1 = commit_all(repo, "cycle")
    e = raises("DIFF_BNODE_UNSUPPORTED", d, repo, c1, base=c0)
    assert e.details["reason"] == "cycle" and e.details["file"] == DEEP_FILE and e.details["bnode"].startswith("_:")


def test_deep_list_canonicalisation_keeps_one_string_per_open_level():
    """A child's string is dropped once its referrer has it: a 5000-item list stays far below the ~1.6 GB that keeping
    every level's string would take."""
    quads = list(ox.parse(_deep_ttl("supplier", "list", 5000)[0], format=ox.RdfFormat.TURTLE))
    tracemalloc.start()
    try:
        diff._bnode_canon(DEEP_FILE, quads)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 64 * 2**20, peak


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file of mode 000, so the unreadable case cannot be built")
@pytest.mark.parametrize("what", ["tracked", "untracked"])
def test_T35_unreadable_file_is_a_failed_file(repo, wt, what):
    """parseneg C: a model file that cannot be opened (mode 000) is a failed file like a symlink (incomplete,
    failedFiles with the reason, its committed subjects undecidable), not INTERNAL PermissionError."""
    proc = wt / "models/procurement"
    if what == "untracked":
        open(proc / "new.ttl", "w").write(HDR + el("extraE"))
    target = proc / ("code.ttl" if what == "tracked" else "new.ttl")
    mode = os.stat(target).st_mode
    os.chmod(target, 0)
    try:
        r = W(repo)
    finally:
        os.chmod(target, mode)
    errs = {f["file"]: f["error"] for f in r["failedFiles"]}
    assert r["incomplete"] is True and set(errs.values()) == {"unreadable: EACCES"}
    assert set(errs) == {f"models/procurement/{target.name}"}
    assert (CODE_SUBJECTS <= set(r["indeterminate"])) is (what == "tracked")
    assert changes(r) == {("branchY", "added")}  # nothing of the unreadable file, least of all as removed


def test_T35_a_file_deleted_while_read_is_reread_not_unreadable(repo, wt, monkeypatch):
    """FileNotFoundError is not the unreadable case: a file deleted between listing and reading makes the pass differ
    and the worktree is read again (here: the deletion is then seen as one); a file that keeps vanishing while still
    listed ends in WORKTREE_CHANGED, never in failedFiles."""
    edit(wt, "am4.ttl", '"供应商"@zh', '"供货商"@zh')
    p = os.path.join(str(wt), "models/procurement/code.ttl")
    real = gitio.read_file

    def deleted_once(root, rel):
        if rel.endswith("code.ttl") and os.path.exists(p):
            os.remove(p)
        return real(root, rel)
    monkeypatch.setattr(gitio, "read_file", deleted_once)
    r = W(repo)
    assert r["incomplete"] is False and r["failedFiles"] == []
    assert {(s.replace(M, ""), "removed") for s in CODE_SUBJECTS} <= changes(r)

    def vanishing(root, rel):
        if rel.endswith("am4.ttl"):
            raise FileNotFoundError(2, "No such file or directory")
        return real(root, rel)
    monkeypatch.setattr(gitio, "read_file", vanishing)
    assert raises("WORKTREE_CHANGED", W, repo).retryable is True


def test_T35_unreadable_reason_names_the_errno(repo, wt, monkeypatch):
    """The reason is "unreadable: " + the errno name (EIO here), or the exception class when the OSError has no errno;
    two unreadable files beside a sound edit: both are failed files, the edit is still reported."""
    edit(wt, "am4.ttl", '"供应商"@zh', '"供货商"@zh')
    real = gitio.read_file

    def failing(root, rel):
        if rel.endswith("code.ttl"):
            raise OSError(errno.EIO, "Input/output error")
        if rel.endswith("uml.ttl"):
            raise OSError("no errno")
        return real(root, rel)
    monkeypatch.setattr(gitio, "read_file", failing)
    r = W(repo)
    assert {f["file"]: f["error"] for f in r["failedFiles"]} == {"models/procurement/code.ttl": "unreadable: EIO",
                                                                 "models/procurement/uml.ttl": "unreadable: OSError"}
    assert ("supplier", "modified") in changes(r) and CODE_SUBJECTS <= set(r["indeterminate"])


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
@pytest.mark.parametrize("mode", [0o311, 0o000], ids=["0311", "000"])
def test_T35_directory_without_permission(repo, wt, mode):
    """A sub directory with search but no read permission (0311: git cannot list its untracked new file) or without
    search permission (000: its tracked file cannot be told present or deleted): the worktree's file set cannot be
    known in full, so the whole call is refused with PARSE_FAILED naming the directory, not a partial result (no
    stagedS removed, no extraE left out silently with incomplete false)."""
    sub = wt / "models/procurement/sub"
    os.mkdir(sub)
    open(sub / "s.ttl", "w").write(HDR + el("stagedS"))
    base = commit_all(wt, "sub")
    open(sub / "n.ttl", "w").write(HDR + el("extraE"))
    edit(wt, "am4.ttl", '"供应商"@zh', '"供货商"@zh')
    os.chmod(sub, mode)
    try:
        e = raises("PARSE_FAILED", d, repo, {"worktree": "feat-x"}, base=base, detail="items")
    finally:
        os.chmod(sub, 0o755)
    assert e.details == {"file": "models/procurement/sub/", "reason": "unlistable", "error": "EACCES",
                         "source": "directory"}
    assert "恢复权限后重试" in e.message
    r = d(repo, {"worktree": "feat-x"}, base=base, detail="items")  # permissions back: the full result
    assert r["incomplete"] is False and changes(r) == {("supplier", "modified"), ("extraE", "added")}

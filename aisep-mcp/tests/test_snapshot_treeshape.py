"""Trees no normal git commit writes (docs/mcp-interface.md §3.3, §5.9): under models/ modules/ vendor/, an entry
named "", "." or "..", or holding a "/", an entry named like one before it in its tree, and an entry not sorted after
the one before it (in those trees and the root tree) refuse the whole ref-mode read with PARSE_FAILED, details {file,
reason: "malformed-tree", problem}, before any blob is read or written (gitio.check_tree_shape, after the
path-collision check, which refuses the same name twice first). Read off the raw tree objects as git fsck reads them
(fsck.c: hasEmptyName, hasDot, hasDotdot, fullPathname, duplicateEntries, treeNotSorted / verify_ordered).

Before, such a tree let one entry land on another path of the snapshot: a link modules/w -> ../models/procurement
plus an entry named "w/uml.ttl", or an entry vendor/../models/procurement/uml.ttl, overwrote the committed (bad)
models/procurement/uml.ttl with good bytes, and model_gate(ref), the read tools and record_approval step 3 said PASS;
other shapes (a parent that is a self link or a file, an unsorted tree) ended in a bare OSError / RecursionError
(INTERNAL). mergecheck now checks the PR head's own tree (and the new head after a merge), so a malformed subtree
cannot reach the target branch first and then be kept by git merge's cache-tree in a later PR's merge result.

The trees are built with git plumbing (hash-object --literally -t tree): the commits are the same on every platform
and no checkout ever holds them."""
import json, os, subprocess, sys, tempfile
from datetime import datetime, timezone

import jsonschema
import pytest

from conftest import git
from fixtures.topology import M, Topo
from aisep import approval, gitio, mergecheck, server, tools
from aisep.errors import AisepError

CFG = tools.Config()
NOW = datetime(2026, 11, 20, 12, tzinfo=timezone.utc)
UML = "models/procurement/uml.ttl"
VIEW = M + "view-procurement-platform-containers"


# ---------------------------------------------------------------- building trees with git plumbing

def _run(repo, *args, data=None):
    return subprocess.run(["git", "-C", str(repo), *args], input=data, capture_output=True, check=True).stdout


def blob(repo, data):
    return _run(repo, "hash-object", "-w", "--stdin", data=data).decode().strip()


def ents(repo, tree):
    out = []
    for rec in _run(repo, "ls-tree", "-z", tree).split(b"\0"):
        if rec:
            meta, name = rec.split(b"\t", 1)
            mode, _, oid = meta.decode().split(" ")
            out.append((mode.lstrip("0"), name, oid))
    return out


def tree(repo, es, sort=True):
    """A tree object of exactly these entries; sort=False keeps the given order (git fsck: treeNotSorted)."""
    if sort:
        es = sorted(es, key=lambda e: e[1] + (b"/" if e[0] == "40000" else b""))
    raw = b"".join(m.encode() + b" " + n + b"\0" + bytes.fromhex(o) for m, n, o in es)
    return _run(repo, "hash-object", "--literally", "-t", "tree", "-w", "--stdin", data=raw).decode().strip()


def put(repo, t, *adds, sort=True):
    """t's entries, those named like an added one replaced, plus adds: (mode, name, oid)."""
    names = {n for _, n, _ in adds}
    return tree(repo, [e for e in ents(repo, t) if e[1] not in names] + list(adds), sort=sort)


def sub(repo, t, name):
    return next(o for _, n, o in ents(repo, t) if n == name)


def L(repo, name, text):
    return ("120000", name, blob(repo, text.encode()))


def F(repo, name, data):
    return ("100644", name, blob(repo, data))


def T(name, oid):
    return ("40000", name, oid)


class Base:
    """Trees of `c` (main's commit) and the bytes of models/procurement/uml.ttl: GOOD as committed, BAD not Turtle."""

    def __init__(self, repo, c):
        self.repo, self.c = repo, c
        self.root = git(repo, "rev-parse", f"{c}^{{tree}}")
        self.models, self.modules, self.vendor = (sub(repo, self.root, n) for n in (b"models", b"modules", b"vendor"))
        self.proc = sub(repo, self.models, b"procurement")
        self.good = _run(repo, "cat-file", "blob", f"{c}:{UML}")
        self.bad = self.good + b"\nthis is not turtle at all .\n"
        self.models_bad = put(repo, self.models, T(b"procurement", put(repo, self.proc, F(repo, b"uml.ttl", self.bad))))

    def commit(self, models=None, modules=None, vendor=None, root=None, parent=None, msg="shape"):
        r = self.repo
        rt = root or put(r, self.root, T(b"models", models or self.models), T(b"modules", modules or self.modules),
                         T(b"vendor", vendor or self.vendor))
        return git(r, "commit-tree", rt, "-p", parent or self.c, "-m", msg)


# Each shape: (commit, file, problem, overwrites). overwrites: the committed models/procurement/uml.ttl is BAD and the
# malformed entry brings GOOD bytes onto that path of the snapshot (a gate bypass before); otherwise the models are
# as on main and the shape only made the read crash (or passed unnoticed).

def _modules_link(b):  # the two-step bypass of the finding: modules/w -> ../models/procurement, entry "w/uml.ttl"
    r = b.repo
    md = put(r, b.modules, L(r, b"w", "../models/procurement"), F(r, b"w/uml.ttl", b.good))
    return b.commit(models=b.models_bad, modules=md), "modules/w/uml.ttl", "slash-in-name", True


def _vendor_link(b):
    r = b.repo
    v = put(r, b.vendor, L(r, b"w", "../models/procurement"), F(r, b"w/uml.ttl", b.good))
    return b.commit(models=b.models_bad, vendor=v), "vendor/w/uml.ttl", "slash-in-name", True


def _modules_chain(b):  # modules/zb -> za -> ../models, entry "zb/procurement/uml.ttl"
    r = b.repo
    md = put(r, b.modules, L(r, b"zb", "za"), L(r, b"za", "../models"), F(r, b"zb/procurement/uml.ttl", b.good))
    return b.commit(models=b.models_bad, modules=md), "modules/zb/procurement/uml.ttl", "slash-in-name", True


def _chain_link_first(b):  # za -> zb written before zb -> ../models exists (FileNotFoundError before)
    r = b.repo
    md = put(r, b.modules, L(r, b"za", "zb"), L(r, b"zb", "../models"), F(r, b"za/procurement/uml.ttl", b.good))
    return b.commit(models=b.models_bad, modules=md), "modules/za/procurement/uml.ttl", "slash-in-name", True


def _vendor_dotdot_name(b):  # no link: one entry named "../models/procurement/uml.ttl"
    r = b.repo
    v = put(r, b.vendor, F(r, b"../models/procurement/uml.ttl", b.good))
    return b.commit(models=b.models_bad, vendor=v), "vendor/../models/procurement/uml.ttl", "slash-in-name", True


def _vendor_dotdot_tree(b):  # no link, no "/" in a name: a subtree named ".." holding models/procurement/uml.ttl
    r = b.repo
    up = tree(r, [T(b"models", tree(r, [T(b"procurement", tree(r, [F(r, b"uml.ttl", b.good)]))]))])
    return b.commit(models=b.models_bad, vendor=put(r, b.vendor, T(b"..", up))), "vendor/..", "dot-name", True


def _models_dot_tree(b):  # a subtree named "." of models/ holding procurement/uml.ttl
    r = b.repo
    dot = tree(r, [T(b"procurement", tree(r, [F(r, b"uml.ttl", b.good)]))])
    return b.commit(models=put(r, b.models_bad, T(b".", dot))), "models/.", "dot-name", True


def _modules_dot_tree(b):  # "." elsewhere: modules/./x (lands on modules/x, a new file, no overwrite)
    r = b.repo
    return b.commit(modules=put(r, b.modules, T(b".", tree(r, [F(r, b"zz-x.md", b"x\n")])))), "modules/.", "dot-name", \
        False


def _A_self_link_parent(b):  # models/p -> p, entry "p/x.ttl" (OSError ELOOP before)
    r = b.repo
    m = put(r, b.models, L(r, b"p", "p"), F(r, b"p/x.ttl", b"# x\n"))
    return b.commit(models=m), "models/p/x.ttl", "slash-in-name", False


def _B_file_parent(b):  # models/p a file, entry "p/x.ttl" (NotADirectoryError before)
    r = b.repo
    m = put(r, b.models, F(r, b"p", b"plain\n"), F(r, b"p/x.ttl", b"# x\n"))
    return b.commit(models=m), "models/p/x.ttl", "slash-in-name", False


def _C_unsorted_self_link(b):  # unsorted: link "p/zb" stored before p -> p (RecursionError before)
    r = b.repo
    m = tree(r, ents(r, b.models) + [L(r, b"p/zb", "zz"), L(r, b"p", "p")], sort=False)
    return b.commit(models=m), "models/p/zb", "slash-in-name", False


def _D_self_link_then_link(b):  # p -> p, link "p/zb" after it (PATH_OUTSIDE_ROOT before)
    r = b.repo
    m = put(r, b.models, L(r, b"p", "p"), L(r, b"p/zb", "zz"))
    return b.commit(models=m), "models/p/zb", "slash-in-name", False


def _E_link_to_dir(b):  # models/zz -> procurement, entry "zz/x.ttl"
    r = b.repo
    m = put(r, b.models, L(r, b"zz", "procurement"), F(r, b"zz/x.ttl", b"# x\n"))
    return b.commit(models=m), "models/zz/x.ttl", "slash-in-name", False


def _gitlink_parent(b):  # models/g a gitlink, entry "g/x.ttl"
    r = b.repo
    m = put(r, b.models, ("160000", b"g", b.c), F(r, b"g/x.ttl", b"# x\n"))
    return b.commit(models=m), "models/g/x.ttl", "slash-in-name", False


def _dfdrop(b):  # models/procurement/evil.ttl (not Turtle) and an entry "procurement/evil.ttl/x" of models/
    r = b.repo
    p = put(r, b.proc, F(r, b"evil.ttl", b"this is not turtle\n"))
    m = put(r, b.models, T(b"procurement", p), F(r, b"procurement/evil.ttl/x", b"x"))
    return b.commit(models=m), "models/procurement/evil.ttl/x", "slash-in-name", False


def _empty_name(b):  # a subtree named "" of vendor/ (git ls-tree -r dies on it: INTERNAL before)
    r = b.repo
    return b.commit(vendor=put(r, b.vendor, T(b"", tree(r, [F(r, b"x", b"x")])))), "vendor/", "empty-name", False


def _unsorted_only(b):  # two plain files of models/procurement stored the wrong way round, nothing else odd
    r = b.repo
    p = tree(r, ents(r, b.proc) + [F(r, b"zz-b.md", b"b"), F(r, b"zz-a.md", b"a")], sort=False)
    return b.commit(models=put(r, b.models, T(b"procurement", p))), "models/procurement/zz-a.md", "unsorted", False


def _unsorted_dir_vs_file(b):  # a tree "zq" then a file "zq-" (the tree sorts as "zq/", after "zq-")
    r = b.repo
    p = tree(r, ents(r, b.proc) + [T(b"zq", tree(r, [F(r, b"x", b"x")])), F(r, b"zq-", b"y")], sort=False)
    return b.commit(models=put(r, b.models, T(b"procurement", p))), "models/procurement/zq-", "unsorted", False


def _root_vendor_before_models(b):  # unsorted root: vendor stored before models; ls-tree -- models/ lists nothing
    r = b.repo
    es = [e for e in ents(r, b.root) if e[1] != b"models"] + [T(b"models", b.models_bad)]
    return b.commit(root=tree(r, es, sort=False)), "models", "unsorted", True


SHAPES = {"modules-link": _modules_link, "vendor-link": _vendor_link, "modules-chain": _modules_chain,
          "chain-link-first": _chain_link_first, "vendor-dotdot-name": _vendor_dotdot_name,
          "vendor-dotdot-tree": _vendor_dotdot_tree, "models-dot-tree": _models_dot_tree,
          "modules-dot-tree": _modules_dot_tree, "A-self-link-parent": _A_self_link_parent,
          "B-file-parent": _B_file_parent, "C-unsorted-self-link": _C_unsorted_self_link,
          "D-self-link-then-link": _D_self_link_then_link, "E-link-to-dir": _E_link_to_dir,
          "gitlink-parent": _gitlink_parent, "dfdrop": _dfdrop, "empty-name": _empty_name,
          "unsorted-only": _unsorted_only, "unsorted-dir-vs-file": _unsorted_dir_vs_file,
          "root-vendor-before-models": _root_vendor_before_models}
OVERWRITES = ["modules-link", "vendor-link", "modules-chain", "chain-link-first", "vendor-dotdot-name",
              "vendor-dotdot-tree", "models-dot-tree", "root-vendor-before-models"]


def shape(repo, name):
    return SHAPES[name](Base(repo, git(repo, "rev-parse", "main")))


def refusal(file, problem):
    return {"code": "PARSE_FAILED", "details": {"file": file, "reason": "malformed-tree", "problem": problem}}


def as_raised(e):
    return {"code": e.value.code, "details": e.value.details}


WHAT = {"empty-name": ("名字为空的树项", "hasEmptyName"), "dot-name": ("名为 . 或 .. 的树项", "hasDot / hasDotdot"),
        "slash-in-name": ("名字里带 / 的树项", "fullPathname"),
        "duplicate-name": ("与同一棵树里前面一项同名的树项", "duplicateEntries"),
        "unsorted": ("没按 git 的顺序排在前一项之后的树项", "treeNotSorted")}


def message(c, file, problem):
    what, msgid = WHAT[problem]
    return f"提交 {c[:7]} 的树里 {file} 是{what}（git fsck 报 {msgid}），git 正常提交写不出这样的树，拒绝读取这个提交"


def test_shapes_are_what_they_claim(repo):
    """The fixture proves itself: BAD at models/procurement/uml.ttl in a well-formed commit is a gate FAIL, and every
    overwriting shape commits exactly those BAD bytes at that path (git fsck --strict flagging each shape is checked
    outside the suite: every shape's objects share one repository here)."""
    b = Base(repo, git(repo, "rev-parse", "main"))
    ctrl = b.commit(models=b.models_bad)
    assert tools.model_gate(mergecheck.CFG, repo=str(repo), ref=ctrl)["result"] == "FAIL"
    for name in OVERWRITES:
        c, *_ = shape(repo, name)
        models = sub(repo, git(repo, "rev-parse", f"{c}^{{tree}}"), b"models")
        assert sub(repo, sub(repo, models, b"procurement"), b"uml.ttl") == blob(repo, b.bad), name


# ---------------------------------------------------------------- the snapshot itself

@pytest.mark.parametrize("inert", [True, False], ids=["inert", "strict"])
@pytest.mark.parametrize("name", SHAPES)
def test_snapshot_refuses_malformed_trees(repo, name, inert):
    c, file, problem, _ = shape(repo, name)
    with pytest.raises(AisepError) as e:
        with gitio.snapshot(str(repo), c, inert_links=inert):
            pass
    assert as_raised(e) == refusal(file, problem)
    assert e.value.message == message(c, file, problem)
    assert e.value.hint == "用 git 正常提交重建这棵树（检出后重新 git add、git commit），不要用 git 底层命令拼树"


@pytest.mark.parametrize("name", ["modules-link", "vendor-dotdot-tree", "C-unsorted-self-link", "unsorted-only",
                                  "root-vendor-before-models"])
def test_refused_before_any_blob_is_read_or_written(repo, monkeypatch, name):
    """Tree objects are read (cat-file --batch, once per check), never a blob; no temp dir, no extraction."""
    c, file, problem, _ = shape(repo, name)
    seen, run, popen, mkdtemp = [], subprocess.run, subprocess.Popen, tempfile.mkdtemp
    monkeypatch.setattr(gitio.subprocess, "run", lambda args, *a, **k: (seen.append(("run", list(args), k.get("input"))),
                                                                       run(args, *a, **k))[1])

    class Spy(popen):
        def __init__(self, args, *a, **k):
            seen.append(("popen", list(args), None))
            super().__init__(args, *a, **k)
    monkeypatch.setattr(gitio.subprocess, "Popen", Spy)
    monkeypatch.setattr(gitio.tempfile, "mkdtemp", lambda *a, **k: (seen.append("mkdtemp"), mkdtemp(*a, **k))[1])
    with pytest.raises(AisepError) as e:
        with gitio.snapshot(str(repo), c):
            pass
    assert as_raised(e) == refusal(file, problem)
    assert "mkdtemp" not in seen
    assert [x for x in seen if x[0] == "run" and "cat-file" in x[1]] == [], seen
    assert len([x for x in seen if x[0] == "popen" and "cat-file" in x[1]]) == 1, seen


# ---------------------------------------------------------------- every way in

def _cfg(repo):
    return tools.Config(allow_roots=(str(repo.parent),), repo=str(repo))


@pytest.mark.parametrize("name", SHAPES)
def test_model_gate_tool_answers_parse_failed_not_internal(repo, name):
    c, file, problem, _ = shape(repo, name)
    r = server.call(_cfg(repo), "model_gate", {"ref": c})
    jsonschema.validate(r.structured_content, server.TOOLS["model_gate"][3])
    assert r.is_error and r.structured_content["error"]["code"] == "PARSE_FAILED", r.structured_content
    assert r.structured_content["error"]["details"] == refusal(file, problem)["details"]
    assert "服务器内部错误" not in r.content[0].text


@pytest.mark.parametrize("name", SHAPES)
def test_strict_gate_and_approval_step3_load_refuse(repo, name):
    """mergecheck._gate's model_gate(mergecheck.CFG) and the load of record_approval step 3 (strict links)."""
    c, file, problem, _ = shape(repo, name)
    with pytest.raises(AisepError) as e:
        tools.model_gate(mergecheck.CFG, repo=str(repo), ref=c)
    assert as_raised(e) == refusal(file, problem)
    with pytest.raises(AisepError) as e:
        with tools.loaded(mergecheck.CFG, repo=str(repo), ref=c, check=True):
            pass
    assert as_raised(e) == refusal(file, problem)


READ_TOOLS = {"model_check": ("model_check", {}), "model_validate": ("model_validate", {}),
              "model_findings": ("model_findings", {}), "model_query": ("model_query", {"sparql": "ASK { ?s ?p ?o }"}),
              "model_impact": ("model_impact", {"focus": M + "procurementPlatform"}),
              "model_list_views": ("model_list_views", {}), "model_render_view": ("model_render_view", {"view": VIEW})}


@pytest.mark.parametrize("tool,args", READ_TOOLS.values(), ids=READ_TOOLS)
def test_the_other_ref_tools_answer_parse_failed(repo, tool, args):
    c, file, problem, _ = shape(repo, "modules-link")
    r = server.call(_cfg(repo), tool, {**args, "ref": c})
    jsonschema.validate(r.structured_content, server.TOOLS[tool][3])
    assert r.is_error and r.structured_content["error"]["code"] == "PARSE_FAILED", r.structured_content
    assert r.structured_content["error"]["details"] == refusal(file, problem)["details"]


def test_view_set_layout_answers_parse_failed_before_writing(repo, monkeypatch):
    """The layout write loads its branch tip as a snapshot before writing (layout_write.py)."""
    tip, file, problem, _ = shape(repo, "modules-link")
    git(repo, "update-ref", "refs/heads/feat", tip)
    git(repo, "symbolic-ref", "HEAD", "refs/heads/feat")
    from aisep import layout_write
    monkeypatch.setattr(layout_write, "_status", lambda w: [])
    run = {"pid": 0, "profile": "all", "transport": "test", "allowRoots": [], "repo": None}
    lay = {"view": VIEW, "format": "aisep-layout/1", "nodes": {}}
    r = server.logged_call(_cfg(repo), run, "view_set_layout", {"view": VIEW, "branch": "feat", "layout": lay,
                                                               "ifMatch": "absent"})
    assert r.is_error and r.structured_content["error"]["code"] == "PARSE_FAILED", r.structured_content
    assert r.structured_content["error"]["details"] == refusal(file, problem)["details"]
    assert git(repo, "rev-parse", "feat") == tip


@pytest.mark.parametrize("decision", ["Approved", "Rejected"])
@pytest.mark.parametrize("name", ["modules-link", "vendor-dotdot-tree", "A-self-link-parent", "C-unsorted-self-link"])
def test_record_approval_refuses_at_step3_and_records_nothing(template, tmp_path, name, decision):
    """governance_record_approval at function level on a pytest temp repo (never through MCP, never a real repo)."""
    t = Topo(template, tmp_path)
    t.checkout("main", new="feat/x")
    h0 = t.add_element("newThing", "新东西")
    h, file, problem, _ = SHAPES[name](Base(t.root, h0))
    t.git("update-ref", "refs/heads/feat/x", h)
    n, refs = t.git("rev-list", "--all", "--count"), t.git("for-each-ref")
    with pytest.raises(AisepError) as e:
        approval.governance_record_approval(
            tools.Config(allow_roots=(str(t.tmp),)), model="procurement", gate="GateArchitecture", decision=decision,
            approvedBy=M + "chiefArchitect", approves=[M + "newThing"], branch="feat/x", headCommit=h,
            repo=str(t.root), now=NOW)
    assert as_raised(e) == refusal(file, problem)
    assert (t.git("rev-list", "--all", "--count"), t.git("for-each-ref")) == (n, refs)


# ---------------------------------------------------------------- mergecheck: the PR head's own tree

def _cli(repo, *args):
    return subprocess.run([sys.executable, "-P", os.path.join(str(repo), "tools", "pyrun.py"), "aisep.mergecheck",
                           "--repo", str(repo), "--head-ref", "feat", "--now", "2026-11-20T12:00:00Z", *args],
                          cwd=str(repo), capture_output=True, text=True)


def _problems(p):
    assert "Traceback" not in p.stderr, p.stderr
    return json.loads(p.stdout)["problems"]


def malformed(c, file, problem):
    return {"reason": "malformed-tree", "offendingCommit": c,
            "message": f"{c[:7]} 的树畸形（{problem}）：{message(c, file, problem)}"}


@pytest.mark.parametrize("name", SHAPES)
def test_mergecheck_cli_refuses_a_malformed_pr_head(repo, name):
    h, file, problem, _ = shape(repo, name)
    p = _cli(repo, "--pr-head", h, "--target", git(repo, "rev-parse", "main"))
    assert p.returncode == 1 and _problems(p) == [malformed(h, file, problem)], p.stdout
    assert json.loads(p.stdout)["classification"] is None  # nothing past the head's own tree is read


def _two_step(repo):
    """PR1 brings only the malformed modules subtree (models untouched); T2 = main after PR1 (fast-forward); PR2 on T2
    only makes the committed models/procurement/uml.ttl bad. Before, both were rc=0: git merge kept T2's modules
    subtree in M (cache-tree), whose snapshot read the good bytes."""
    b = Base(repo, git(repo, "rev-parse", "main"))
    md = put(repo, b.modules, L(repo, b"w", "../models/procurement"), F(repo, b"w/uml.ttl", b.good))
    h1 = b.commit(modules=md, msg="PR1")
    h2 = Base(repo, h1).commit(models=b.models_bad, parent=h1, msg="PR2")
    return b, h1, h2


def test_mergecheck_two_step_both_prs_refused(repo):
    b, h1, h2 = _two_step(repo)
    p1 = _cli(repo, "--pr-head", h1, "--target", b.c)
    assert p1.returncode == 1 and _problems(p1) == [malformed(h1, "modules/w/uml.ttl", "slash-in-name")]
    p2 = _cli(repo, "--pr-head", h2, "--target", h1)
    assert p2.returncode == 1 and _problems(p2) == [malformed(h2, "modules/w/uml.ttl", "slash-in-name")]


@pytest.mark.parametrize("form", ["merge-commit", "squash", "slow-path"])
def test_mergecheck_post_merge_refuses_the_two_step_head(repo, form):
    """merge-commit: parents [T2, H2], the path that returned [] at once before; squash: one parent T2; slow-path:
    T moved (the T used is not the first parent)."""
    b, h1, h2 = _two_step(repo)
    tree_h2 = git(repo, "rev-parse", f"{h2}^{{tree}}")
    if form == "merge-commit":
        m, t_used = git(repo, "commit-tree", tree_h2, "-p", h1, "-p", h2, "-m", "merge"), h1
    elif form == "squash":
        m, t_used = git(repo, "commit-tree", tree_h2, "-p", h1, "-m", "squash"), h1
    else:
        moved = Base(repo, h1).commit(parent=h1, msg="main moves")
        m, t_used = git(repo, "commit-tree", tree_h2, "-p", moved, "-p", h2, "-m", "merge"), h1
    p = _cli(repo, "--pr-head", h2, "--post-merge", m, "--t-used", t_used)
    want = [malformed(h2, "modules/w/uml.ttl", "slash-in-name"), malformed(m, "modules/w/uml.ttl", "slash-in-name")]
    assert p.returncode == 1 and _problems(p) == want, p.stdout


@pytest.mark.parametrize("decision", ["Approved", "Rejected"])
def test_mergecheck_malformed_only_in_evidence_is_evidence_gate_failed(template, tmp_path, decision):
    """The evidence commit holds the malformed tree, the next commit drops it again (so H, T and M are well formed):
    an Approved record's evidence gate reads it through the same snapshot check; a Rejected record's evidence is
    never gated (check 3), so nothing reads that tree."""
    t = Topo(template, tmp_path)
    t.checkout("main", new="feat/x")
    base = t.rev()
    h, file, problem, _ = SHAPES["modules-link"](Base(t.root, base))
    back = git(t.root, "commit-tree", f"{base}^{{tree}}", "-p", h, "-m", "drop the malformed tree")
    t.git("update-ref", "refs/heads/feat/x", back)
    assert t.git("status", "--porcelain") == ""
    a, _, _ = t.approve("GateArchitecture", ["auditTrail"], evidence=h, decision=decision)
    problems = mergecheck.merge_check(str(t.root), a, "refs/heads/main", head_ref="feat/x", now=NOW)
    gate = [p for p in problems if p["reason"] == "evidence-gate-failed"]
    if decision == "Approved":
        assert len(gate) == 1 and gate[0]["message"] == f"evidence {h[:7]} 跑不了 gate：{message(h, file, problem)}", \
            problems
    else:
        assert gate == [], problems
    assert not {"check-error", "malformed-tree"} & {p["reason"] for p in problems}, problems


def test_malformed_target_is_one_check_error(repo):
    """A target branch that already holds a malformed tree (none does: every commit of main was rescanned) is read
    through the snapshot as before: one check-error, no traceback, when the PR head itself is well formed (here it
    drops the malformed subtree again, so the merge result does not hold it either)."""
    b, h1, _ = _two_step(repo)
    h = git(repo, "commit-tree", b.root, "-p", h1, "-m", "back to main's tree")
    p = _cli(repo, "--pr-head", h, "--target", h1)
    problems = _problems(p)
    assert p.returncode == 1 and [x["reason"] for x in problems] == ["check-error"], problems
    assert problems[0]["message"] == f"PARSE_FAILED：{message(h1, 'modules/w/uml.ttl', 'slash-in-name')}"


# ---------------------------------------------------------------- order: which problem is reported

def test_collision_is_reported_before_a_malformed_entry(repo):
    """path-collision (and path-unassigned-code-point) are checked first, whichever comes first in tree order: a
    tree of models/ with procurement (BAD uml.ttl) and an entry "procurement/uml.ttl" is the path-collision of #276
    in the snapshot; mergecheck, which does not run the collision check on the PR head, calls it malformed."""
    b = Base(repo, git(repo, "rev-parse", "main"))
    for models, vendor in ((put(repo, b.models_bad, F(repo, b"procurement/uml.ttl", b.good)), None),
                           (put(repo, b.models, T(b".", tree(repo, [F(repo, b"zz", b"z")]))),
                            put(repo, b.vendor, F(repo, b"A", b"1"), F(repo, b"a", b"2")))):
        c = b.commit(models=models, vendor=vendor)
        with pytest.raises(AisepError) as e:
            with gitio.snapshot(str(repo), c):
                pass
        assert e.value.code == "PARSE_FAILED" and e.value.details["reason"] == "path-collision", e.value.details
    c = b.commit(models=put(repo, b.models_bad, F(repo, b"procurement/uml.ttl", b.good)))
    p = _cli(repo, "--pr-head", c, "--target", b.c)
    assert p.returncode == 1 and _problems(p) == [malformed(c, "models/procurement/uml.ttl", "slash-in-name")]


@pytest.mark.parametrize("stored,want", [((b"..", b"w/uml.ttl"), ("vendor/..", "dot-name")),
                                         ((b"w/uml.ttl", b".."), ("vendor/w/uml.ttl", "slash-in-name"))],
                         ids=["dotdot-first", "slash-first"])
def test_first_malformed_entry_in_stored_order(repo, stored, want):
    b = Base(repo, git(repo, "rev-parse", "main"))
    es = {b"..": T(b"..", tree(repo, [F(repo, b"x", b"x")])), b"w/uml.ttl": F(repo, b"w/uml.ttl", b.good)}
    v = tree(repo, ents(repo, b.vendor) + [es[n] for n in stored], sort=False)
    c = b.commit(vendor=v)
    with pytest.raises(AisepError) as e:
        with gitio.snapshot(str(repo), c):
            pass
    assert as_raised(e) == refusal(*want)


def test_root_entry_after_the_tree_it_names_is_unsorted(repo):
    """A tree models and then a root entry models/x: git sorts the tree as "models/", so they tie on "models/" and fsck's
    verify_ordered calls it unordered; the root's names are not checked, so only the order catches it (git ls-tree --
    models lists no root entry named models/x, so no path-collision either)."""
    b = Base(repo, git(repo, "rev-parse", "main"))
    c = b.commit(root=put(repo, b.root, F(repo, b"models/x", b"x")))
    with pytest.raises(AisepError) as e:
        with gitio.snapshot(str(repo), c):
            pass
    assert as_raised(e) == refusal("models/x", "unsorted")


@pytest.mark.parametrize("kind", ["missing", "a-blob"])
def test_a_missing_tree_object_is_internal_not_malformed(repo, kind):
    """A tree the object store does not hold (or an entry of mode 40000 naming a blob) is not a malformed tree:
    INTERNAL; mergecheck records it as a git-error (as when git merge fails on it, before this check), so the CLI
    classifies nothing and prints no traceback."""
    b = Base(repo, git(repo, "rev-parse", "main"))
    oid = "1" * 40 if kind == "missing" else blob(repo, b"not a tree")
    c = b.commit(models=put(repo, b.models, T(b"zodd", oid)))
    with pytest.raises(AisepError) as e:
        gitio.check_tree_shape(str(repo), c)
    assert e.value.code == "INTERNAL" and e.value.details == {"commit": c}
    assert e.value.message == f"读不了提交 {c[:7]} 的树对象 {oid}"
    with pytest.raises(mergecheck._GitError) as g:
        mergecheck._malformed(str(repo), c)
    assert str(g.value) == f"读不了 {c[:7]} 的树：{e.value}"
    p = _cli(repo, "--pr-head", c, "--target", b.c)
    assert p.returncode == 1 and _problems(p) == [{"reason": "git-error", "message": f"git 命令失败，按失败处理：{g.value}"}]
    assert json.loads(p.stdout)["classification"] is None


# ---------------------------------------------------------------- what is not refused

def test_main_is_read_as_before(repo):
    assert tools.model_gate(mergecheck.CFG, repo=str(repo), ref="main")["result"] == "PASS"
    gitio.check_tree_shape(str(repo), git(repo, "rev-parse", "main"))


WELL_FORMED = {
    # names git sorts in a way a plain byte sort would not: a tree sorts as if its name ended in "/"
    "tree-sorts-with-slash": lambda r, b: put(r, b.proc, F(r, b"q-", b"y"), T(b"q", tree(r, [F(r, b"x", b"x")]))),
    "dots-inside-names": lambda r, b: put(r, b.proc, F(r, b"..x", b"1"), F(r, b".x.", b"2"), F(r, b"a..b", b"3")),
    "prefix-names": lambda r, b: put(r, b.proc, F(r, b"d", b"d"), F(r, b"d.x", b"x"), T(b"dd", tree(r, [F(r, b"x", b"x")]))),
    "link-to-dir-no-entry-through-it": lambda r, b: put(r, b.proc, L(r, b"zz", ".")),
    # git fsck's hasDotgit is not this check's: nothing runs git inside a snapshot
    "dotgit-tree": lambda r, b: put(r, b.proc, T(b".git", tree(r, [F(r, b"config", b"[core]\n")]))),
}


@pytest.mark.parametrize("inert", [True, False], ids=["inert", "strict"])
@pytest.mark.parametrize("name", WELL_FORMED)
def test_well_formed_trees_are_read(repo, name, inert):
    b = Base(repo, git(repo, "rev-parse", "main"))
    c = b.commit(models=put(repo, b.models, T(b"procurement", WELL_FORMED[name](repo, b))))
    gitio.check_tree_shape(str(repo), c)
    with gitio.snapshot(str(repo), c, inert_links=inert) as (snap, files):
        assert os.path.isfile(os.path.join(snap, UML)) and "models/procurement/uml.ttl" in files


# ---------------------------------------------------------------- the same name twice (git fsck: duplicateEntries)
# git's index keeps one entry per path (the last), so git merge, write-tree and checkout read another tree than the
# commit's own: mergecheck's merge result held one of the two, and git show <commit>:<path> gives the first. Before,
# mergecheck passed such a PR head (rc=0, also after the merge); snapshot refused it as a path-collision, as it does now.

def _dup_link_and_tree(b):  # a link w and a tree w of modules/ (next to each other; no "/" in a name)
    r = b.repo
    md = put(r, b.modules, L(r, b"w", "../models/procurement"))
    md = tree(r, ents(r, md) + [T(b"w", tree(r, [F(r, b"uml.ttl", b.good)]))])
    return b.commit(models=b.models_bad, modules=md), "modules/w"


def _dup_blobs(first, second):
    def build(b):
        r = b.repo
        es = [e for e in ents(r, b.proc) if e[1] != b"uml.ttl"]
        proc = tree(r, es + [F(r, b"uml.ttl", first(b)), F(r, b"uml.ttl", second(b))])  # sorted() keeps their order
        return b.commit(models=put(r, b.models, T(b"procurement", proc))), "models/procurement/uml.ttl"
    return build


def _dup_not_adjacent(b):  # uml.ttl, uml.ttl.x, uml.ttl/ is git's order: the two of the same name are not neighbours
    r = b.repo
    es = [e for e in ents(r, b.proc) if e[1] != b"uml.ttl"]
    proc = tree(r, es + [F(r, b"uml.ttl", b.bad), F(r, b"uml.ttl.x", b"x"),
                         T(b"uml.ttl", tree(r, [F(r, b"y", b"y")]))])
    return b.commit(models=put(r, b.models, T(b"procurement", proc))), "models/procurement/uml.ttl"


def _dup_root_models(b):  # models (BAD uml.ttl) then models (as on main) in the root tree
    r = b.repo
    rt = tree(r, [e for e in ents(r, b.root) if e[1] != b"models"] + [T(b"models", b.models_bad),
                                                                         T(b"models", b.models)])
    return b.commit(root=rt), "models"


DUPS = {"link-and-tree": _dup_link_and_tree, "blobs-bad-then-good": _dup_blobs(lambda b: b.bad, lambda b: b.good),
        "blobs-good-then-bad": _dup_blobs(lambda b: b.good, lambda b: b.bad), "not-adjacent": _dup_not_adjacent,
        "root-models-twice": _dup_root_models}


@pytest.mark.parametrize("name", DUPS)
def test_same_name_twice_is_a_path_collision_in_the_snapshot_and_malformed_on_the_pr_head(repo, name):
    b = Base(repo, git(repo, "rev-parse", "main"))
    c, file = DUPS[name](b)
    for inert in (True, False):
        with pytest.raises(AisepError) as e:
            with gitio.snapshot(str(repo), c, inert_links=inert):
                pass
        assert e.value.code == "PARSE_FAILED" and e.value.details["reason"] == "path-collision", e.value.details
    with pytest.raises(AisepError) as e:
        gitio.check_tree_shape(str(repo), c)
    assert as_raised(e) == refusal(file, "duplicate-name")
    p = _cli(repo, "--pr-head", c, "--target", b.c)
    assert p.returncode == 1 and _problems(p) == [malformed(c, file, "duplicate-name")], p.stdout


def test_same_name_twice_two_step_and_after_the_merge(repo):
    """PR1 brings only the link w and tree w of modules/ (rc=0 before, and every later read of main refused); a PR head
    whose models/procurement holds BAD then GOOD uml.ttl, merged the way git merge-tree (ort) merges it, keeps both
    entries in M (git show M:<path> gives BAD, a checkout GOOD): --post-merge was rc=0 before."""
    b = Base(repo, git(repo, "rev-parse", "main"))
    md = put(repo, b.modules, L(repo, b"w", "../models/procurement"))
    md = tree(repo, ents(repo, md) + [T(b"w", tree(repo, [F(repo, b"uml.ttl", b.good)]))])
    h1 = b.commit(modules=md, msg="PR1")
    p1 = _cli(repo, "--pr-head", h1, "--target", b.c)
    assert p1.returncode == 1 and _problems(p1) == [malformed(h1, "modules/w", "duplicate-name")]
    h, file = DUPS["blobs-bad-then-good"](b)
    m_tree = git(repo, "merge-tree", "--write-tree", b.c, h)
    kept = [x for x in git(repo, "ls-tree", f"{m_tree}:models/procurement").splitlines() if x.endswith("\tuml.ttl")]
    assert len(kept) == 2, kept  # merge-tree keeps both entries
    m = git(repo, "commit-tree", m_tree, "-p", b.c, "-p", h, "-m", "merge")
    assert _run(repo, "show", f"{m}:{UML}") == b.bad
    p = _cli(repo, "--pr-head", h, "--post-merge", m, "--t-used", b.c)
    assert p.returncode == 1 and _problems(p) == [malformed(h, file, "duplicate-name"),
                                                  malformed(m, file, "duplicate-name")], p.stdout


def test_root_names_outside_the_three_dirs_are_not_checked(repo):
    """Of the root tree only the order and models, modules, vendor twice are checked: a root entry named "zz/x" or "."
    (git fsck: fullPathname, hasDot), or zz twice (duplicateEntries), is no path ls-tree -- models modules vendor
    lists, so it is never written to the snapshot."""
    b = Base(repo, git(repo, "rev-parse", "main"))
    rt = put(repo, b.root, F(repo, b"zz/x", b"x"), T(b".", tree(repo, [F(repo, b"y", b"y")])))
    rt = tree(repo, ents(repo, rt) + [F(repo, b"zz", b"1"), F(repo, b"zz", b"2")])  # the same root name twice, too
    c = b.commit(root=rt)
    gitio.check_tree_shape(str(repo), c)
    with gitio.snapshot(str(repo), c) as (snap, files):
        assert "models/procurement/uml.ttl" in files and not os.path.exists(os.path.join(snap, "zz"))


# ---------------------------------------------------------------- tree objects git cannot read, non-UTF-8 names

CORRUPT = {"garbage": b"garbage", "mode-not-octal": b"10x644 x\0" + b"\1" * 20, "no-nul": b"100644 x",
           "short-oid": b"100644 x\0" + b"\1" * 5, "empty-mode": b" x\0" + b"\1" * 20,
           "mode-0o": b"0o644 x\0" + b"\1" * 20, "mode-plus": b"+100644 x\0" + b"\1" * 20,
           "good-then-garbage": b"100644 a\0" + b"\1" * 20 + b"zz"}


def _corrupt(repo, kind):
    return _run(repo, "hash-object", "--literally", "-t", "tree", "-w", "--stdin", data=CORRUPT[kind]).decode().strip()


@pytest.mark.parametrize("kind", CORRUPT)
def test_a_tree_object_not_in_git_format_is_internal_not_a_traceback(repo, kind):
    """A tree object git's own parser (decode_tree_entry) refuses (git fsck: badTree; hash-object --literally writes
    one): before, git ls-tree failed and the read tools said INTERNAL, mergecheck a git-error. check_tree_shape keeps
    that (INTERNAL; mergecheck: git-error, the CLI classifies nothing), never a bare ValueError or a traceback, also
    after the merge (parents [T, H], the path that returned [] at once before this check)."""
    b = Base(repo, git(repo, "rev-parse", "main"))
    bad = _corrupt(repo, kind)
    c = b.commit(modules=put(repo, b.modules, T(b"zbad", bad)))
    want = f"读不了提交 {c[:7]} 的树对象 {bad}（modules/zbad）：不是 git 的树格式（git fsck 报 badTree）"
    with pytest.raises(AisepError) as e:
        gitio.check_tree_shape(str(repo), c)
    assert (e.value.code, e.value.details, e.value.message) == ("INTERNAL", {"commit": c}, want)
    for inert in (True, False):
        with pytest.raises(AisepError) as e:
            with gitio.snapshot(str(repo), c, inert_links=inert):
                pass
        assert e.value.code == "INTERNAL", e.value
    r = server.call(_cfg(repo), "model_gate", {"ref": c})
    assert r.is_error and r.structured_content["error"]["code"] == "INTERNAL", r.structured_content
    git_error = {"reason": "git-error", "message": f"git 命令失败，按失败处理：读不了 {c[:7]} 的树：{want}"}
    p = _cli(repo, "--pr-head", c, "--target", b.c)
    assert p.returncode == 1 and _problems(p) == [git_error] and json.loads(p.stdout)["classification"] is None
    m = git(repo, "commit-tree", f"{c}^{{tree}}", "-p", b.c, "-p", c, "-m", "merge")
    p = _cli(repo, "--pr-head", c, "--post-merge", m, "--t-used", b.c)
    assert p.returncode == 1 and _problems(p) == [git_error], p.stdout


def test_a_root_tree_not_in_git_format(repo):
    """The root tree itself: the snapshot's first git ls-tree fails (REF_NOT_FOUND, as before); mergecheck reads the
    PR head's root first, a git-error naming the root tree."""
    b = Base(repo, git(repo, "rev-parse", "main"))
    c = git(repo, "commit-tree", _corrupt(repo, "garbage"), "-p", b.c, "-m", "corrupt root")
    with pytest.raises(AisepError) as e:
        with gitio.snapshot(str(repo), c):
            pass
    assert e.value.code == "REF_NOT_FOUND"
    p = _cli(repo, "--pr-head", c, "--target", b.c)
    want = f"读不了提交 {c[:7]} 的树对象 {c}^{{tree}}（根树）：不是 git 的树格式（git fsck 报 badTree）"
    assert p.returncode == 1 and _problems(p) == [
        {"reason": "git-error", "message": f"git 命令失败，按失败处理：读不了 {c[:7]} 的树：{want}"}]


@pytest.mark.parametrize("where", ["models-blob", "deep-tree"])
def test_an_empty_name_anywhere_in_the_three_dirs(repo, where):
    """git ls-tree -r dies on an empty name under models/ modules/ vendor/ at any depth: refused as empty-name."""
    b = Base(repo, git(repo, "rev-parse", "main"))
    if where == "models-blob":
        c, file = b.commit(models=put(repo, b.models, F(repo, b"", b"x"))), "models/"
    else:
        proc = put(repo, b.proc, T(b"q", tree(repo, [T(b"", tree(repo, [F(repo, b"x", b"x")]))])))
        c, file = b.commit(models=put(repo, b.models, T(b"procurement", proc))), "models/procurement/q/"
    with pytest.raises(AisepError) as e:
        with gitio.snapshot(str(repo), c):
            pass
    assert as_raised(e) == refusal(file, "empty-name")
    p = _cli(repo, "--pr-head", c, "--target", b.c)
    assert p.returncode == 1 and _problems(p) == [malformed(c, file, "empty-name")]


@pytest.mark.parametrize("kind", ["blob", "tree"])
def test_an_empty_name_in_the_root_is_not_this_check(repo, kind):
    """Root names are not checked: an entry named "" of the root makes the snapshot's first git ls-tree fail
    (REF_NOT_FOUND, as before) and mergecheck's git merge fail (git-error, as before); both fail closed."""
    b = Base(repo, git(repo, "rev-parse", "main"))
    e0 = F(repo, b"", b"x") if kind == "blob" else T(b"", tree(repo, [F(repo, b"x", b"x")]))
    c = b.commit(root=put(repo, b.root, e0))
    gitio.check_tree_shape(str(repo), c)
    for inert in (True, False):
        with pytest.raises(AisepError) as e:
            with gitio.snapshot(str(repo), c, inert_links=inert):
                pass
        assert e.value.code == "REF_NOT_FOUND"
    r = server.call(_cfg(repo), "model_gate", {"ref": c})
    assert r.is_error and r.structured_content["error"]["code"] == "REF_NOT_FOUND", r.structured_content
    p = _cli(repo, "--pr-head", c, "--target", b.c)
    assert p.returncode == 1 and [x["reason"] for x in _problems(p)] == ["git-error"]


@pytest.mark.parametrize("decision", ["Approved", "Rejected"])
@pytest.mark.parametrize("where", ["head", "parent"])
@pytest.mark.parametrize("name", ["empty-name", "not-git-format"])
def test_record_approval_trees_git_cannot_list(template, tmp_path, name, where, decision):
    """An empty name of vendor/ and a tree object not in git's format. Brought by headCommit itself, step 1's git
    diff-tree (mergecheck._effective_content) reads it and fails first: a mergecheck._GitError (INTERNAL through
    server.call's wrapper), as before this check. Brought by its parent and left alone by headCommit, step 1 does not
    read it and step 3's snapshot refuses: empty-name (INTERNAL before), INTERNAL. Nothing is recorded either way."""
    t = Topo(template, tmp_path)
    t.checkout("main", new="feat/x")
    b = Base(t.root, t.add_element("newThing", "新东西"))
    h = SHAPES["empty-name"](b)[0] if name == "empty-name" else b.commit(
        modules=put(t.root, b.modules, T(b"zbad", _corrupt(t.root, "garbage"))))
    if where == "parent":
        b1 = Base(t.root, h)
        h = b1.commit(models=put(t.root, b1.models, T(b"procurement", put(t.root, b1.proc, F(t.root, b"zz.md", b"z")))),
                      parent=h)
    t.git("update-ref", "refs/heads/feat/x", h)
    n, refs = t.git("rev-list", "--all", "--count"), t.git("for-each-ref")
    want = (mergecheck._GitError if where == "head" else AisepError)
    with pytest.raises(want) as e:
        approval.governance_record_approval(
            tools.Config(allow_roots=(str(t.tmp),)), model="procurement", gate="GateArchitecture", decision=decision,
            approvedBy=M + "chiefArchitect", approves=[M + "newThing"], branch="feat/x", headCommit=h,
            repo=str(t.root), now=NOW)
    if where == "head":
        assert "git diff-tree" in str(e.value)
    elif name == "empty-name":
        assert as_raised(e) == refusal("vendor/", "empty-name")
    else:
        assert e.value.code == "INTERNAL"
    assert (t.git("rev-list", "--all", "--count"), t.git("for-each-ref")) == (n, refs)


def _cli_bytes(repo, io, *args):
    env = dict(os.environ, PYTHONIOENCODING=io)
    return subprocess.run([sys.executable, "-P", os.path.join(str(repo), "tools", "pyrun.py"), "aisep.mergecheck",
                           "--repo", str(repo), "--head-ref", "feat", "--now", "2026-11-20T12:00:00Z", *args],
                          cwd=str(repo), capture_output=True, env=env)


@pytest.mark.parametrize("io", ["utf-8:strict", "utf-8:surrogateescape"])
def test_a_non_utf8_name_prints_valid_utf8(repo, io):
    """A name holding byte 0xff (os.fsdecode: U+DCFF) in a problem message: the CLI's stdout is valid UTF-8 whatever
    the stream's error handler (strict raised UnicodeEncodeError, a traceback; surrogateescape wrote the raw byte),
    the JSON escape \\udcff, which json.loads reads back to the same path; on the PR head, after the merge, and a
    target whose snapshot is refused (an unsorted pair of empty trees: git worktree add checks out no file of that
    name, which APFS would refuse; a checkout that fails on such a name raises in _git's text decoding of git's stderr,
    as before this PR), and a --target naming the byte (git rev-parse cannot resolve it: the git-error quotes it)."""
    b = Base(repo, git(repo, "rev-parse", "main"))
    md = put(repo, b.modules, L(repo, b"w\xff", "../models/procurement"), F(repo, b"w\xff/uml.ttl", b.good))
    h = b.commit(models=b.models_bad, modules=md)
    file = "modules/w\udcff/uml.ttl"
    p2 = tree(repo, ents(repo, b.proc) + [T(b"zz-\xffb", tree(repo, [])), T(b"zz-\xffa", tree(repo, []))], sort=False)
    t2 = b.commit(models=put(repo, b.models, T(b"procurement", p2)))
    back = git(repo, "commit-tree", b.root, "-p", t2, "-m", "back to main's tree")
    m = git(repo, "commit-tree", f"{h}^{{tree}}", "-p", b.c, "-p", h, "-m", "merge")
    for args, want in ((("--pr-head", h, "--target", b.c), [malformed(h, file, "slash-in-name")]),
                       (("--pr-head", back, "--target", t2), [{"reason": "check-error", "message": "PARSE_FAILED："
                         + message(t2, "models/procurement/zz-\udcffa", "unsorted")}]),
                       (("--pr-head", h, "--post-merge", m, "--t-used", b.c),
                        [malformed(h, file, "slash-in-name"), malformed(m, file, "slash-in-name")]),
                      (("--pr-head", h, "--target", "refs/heads/\udcff"), ["git-error"])):  # a target git cannot resolve
        p = _cli_bytes(repo, io, *args)
        assert b"Traceback" not in p.stderr, p.stderr.decode(errors="replace")
        out = p.stdout.decode("utf-8")  # strict: raises on the raw byte
        got = json.loads(out)["problems"]
        assert p.returncode == 1 and (got if isinstance(want[0], dict) else [x["reason"] for x in got]) == want, out
        assert "\\udcff" in out

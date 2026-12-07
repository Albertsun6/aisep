"""Paths of a commit that a file system may take for one (docs/mcp-interface.md §3.3): two paths under models/,
modules/ or vendor/ (trees included) differing only in case or Unicode normalisation, or the same name twice, refuse the
whole ref-mode read with PARSE_FAILED, details {file: the later one in tree order, reason: "path-collision",
collidesWith: the earlier one}, before any blob is read or written. Before, a case- or normalisation-insensitive TMPDIR
(macOS by default) wrote both to one place: a bare OSError (INTERNAL, a mergecheck traceback), or a snapshot holding
bytes never committed at that path, which the gate, mergecheck and record_approval step 3 then judged.

The trees are built with git plumbing (mktree -z, paths on stdin), so the commits are the same on every platform and
no checkout ever holds them; each tree is first checked to hold both spellings (the fixture proves itself).

A path holding a code point the running Python's Unicode data calls unassigned (Cn) is refused the same way, with
details {file, reason: "path-unassigned-code-point", codePoint}: _fold cannot know what it folds with (the last
section)."""
import dataclasses, json, os, subprocess, sys, tempfile, unicodedata
from datetime import datetime, timezone

import jsonschema
import pytest

from conftest import git
from fixtures.topology import M, Topo
from aisep import gitio, mergecheck, server, tools, views
from aisep.errors import AisepError

CFG = tools.Config()
STRICT = dataclasses.replace(CFG, strict_links=True)
NOW = datetime(2026, 11, 20, 12, tzinfo=timezone.utc)
P = "models/procurement/"
AM4 = P + "am4.ttl"
BAD = b"this is not turtle @@@\n"
GOOD = b"@prefix x: <urn:x#> .\n"  # parses, adds nothing: the gate stays PASS
NFC, NFD = "café.ttl", "café.ttl"
VIEW = M + "view-procurement-platform-containers"


# ---------------------------------------------------------------- building trees with git plumbing

def _ls(repo, tree):
    out = subprocess.run(["git", "-C", str(repo), "ls-tree", "-z", tree], capture_output=True, check=True).stdout
    return [[*rec.split(b"\t", 1)[0].decode().split(" "), rec.split(b"\t", 1)[1]] for rec in out.split(b"\0") if rec]


def _mktree(repo, ents):
    data = b"".join(f"{m} {t} {o}\t".encode() + n + b"\0" for m, t, o, n in ents)
    return subprocess.run(["git", "-C", str(repo), "mktree", "-z"], input=data, capture_output=True,
                          check=True).stdout.decode().strip()


def _blob(repo, data):
    return subprocess.run(["git", "-C", str(repo), "hash-object", "-w", "--stdin"], input=data, capture_output=True,
                          check=True).stdout.decode().strip()


def _edit(repo, tree, puts):
    """puts: [(name parts as bytes, mode, oid)]. A leaf replaces a non-tree entry of exactly its name; a deeper path
    goes into the tree of exactly that name, or a new one (so a tree `d` next to a link `d` is a second `d`)."""
    ents = _ls(repo, tree) if tree else []
    deeper = {}
    for parts, mode, oid in puts:
        if len(parts) == 1:
            ents = [e for e in ents if not (e[3] == parts[0] and e[1] != "tree")]
            ents.append([mode, "blob", oid, parts[0]])
        else:
            deeper.setdefault(parts[0], []).append((parts[1:], mode, oid))
    for name, sub in deeper.items():
        old = [e for e in ents if e[3] == name and e[1] == "tree"]
        ents = [e for e in ents if e not in old]
        ents.append(["040000", "tree", _edit(repo, old[0][2] if old else None, sub), name])
    return _mktree(repo, ents)


def build(repo, base, spec, msg="tree"):
    """A commit on top of `base` whose tree is base's with spec's entries: {path: ("link", target) | ("file", bytes)}
    or a list of (path, kind, value) pairs, which can repeat a path."""
    items = spec.items() if isinstance(spec, dict) else [(p, (k, v)) for p, k, v in spec]
    puts = []
    for path, (kind, value) in items:
        data = value.encode() if isinstance(value, str) else value
        puts.append((path.encode().split(b"/"), "120000" if kind == "link" else "100644", _blob(repo, data)))
    tree = _edit(repo, git(repo, "rev-parse", f"{base}^{{tree}}"), puts)
    return git(repo, "commit-tree", tree, "-p", base, "-m", msg)


def tree_paths(repo, c):
    out = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", "-t", "-z", "--name-only", c, "--", "models",
                          "modules", "vendor"], capture_output=True, check=True).stdout
    return [p.decode() for p in out.split(b"\0") if p]


def blob_at(repo, c, path):
    """By the tree listing, not `c:path` on the command line (macOS git precomposes an NFD path given in argv)."""
    out = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", "-z", c], capture_output=True, check=True).stdout
    oid, = [rec.split(b"\t", 1)[0].split(b" ")[2].decode() for rec in out.split(b"\0")
            if rec and rec.split(b"\t", 1)[1] == path.encode()]
    return subprocess.run(["git", "-C", str(repo), "cat-file", "blob", oid], capture_output=True, check=True).stdout


# ---------------------------------------------------------------- the trees (cf. the v1–v12 shapes of the finding)

def _fake(repo, base):
    return blob_at(repo, base, AM4) + b"\n# not committed at this path\n"


def v1(repo, b):  # a link D -> d and a file under d/
    return {P + "D": ("link", "d"), P + "d/x.ttl": ("file", GOOD)}, (P + "d", P + "D")


def v3(repo, b):  # vendor/D -> the model dir, and vendor/d/am4.ttl: the snapshot's am4.ttl was the vendor blob
    return {"vendor/D": ("link", "../models/procurement"), "vendor/d/am4.ttl": ("file", _fake(repo, b))}, \
        ("vendor/d", "vendor/D")


def v9(repo, b):  # AM4.ttl (not Turtle) next to am4.ttl: the gate read am4.ttl's bytes twice and said PASS
    return {P + "AM4.ttl": ("file", BAD)}, (AM4, P + "AM4.ttl")


def v10(repo, b):  # café.ttl twice, NFD (not Turtle) and NFC: APFS does not tell them apart even when case-sensitive
    return {P + NFD: ("file", BAD), P + NFC: ("file", GOOD)}, (P + NFC, P + NFD)


def v11(repo, b):  # the same name twice (git fsck: duplicateEntries); no file system tells them apart
    return [("vendor/d", "link", "../models/procurement"), ("vendor/d/am4.ttl", "file", _fake(repo, b))], \
        ("vendor/d", "vendor/d")


def v12(repo, b):  # the committed am4.ttl is not Turtle, the good bytes come in through vendor/d/: the gate said PASS
    return {AM4: ("file", BAD), "vendor/D": ("link", "../models/procurement"),
            "vendor/d/am4.ttl": ("file", blob_at(repo, b, AM4))}, ("vendor/d", "vendor/D")


SIX = {"v1": v1, "v3": v3, "v9": v9, "v10": v10, "v11": v11, "v12": v12}

# every root, every pair of entry kinds, a parent or a leaf, the order of kinds both ways, and the three of #276
MORE = {
    "modules-tree-tree": lambda r, b: ({"modules/AM4/x.ttl": ("file", GOOD)}, ("modules/am4", "modules/AM4")),
    "vendor-tree-tree": lambda r, b: ({"vendor/A/x": ("file", b"1"), "vendor/a/y": ("file", b"2")},
                                      ("vendor/a", "vendor/A")),
    "file-then-tree": lambda r, b: ({P + "D": ("file", b"plain"), P + "d/x.ttl": ("file", GOOD)}, (P + "d", P + "D")),
    "tree-then-link": lambda r, b: ({P + "d": ("link", "x"), P + "D/x.ttl": ("file", GOOD)}, (P + "d", P + "D")),
    "case-and-nfd": lambda r, b: ({P + "CAFÉ.ttl": ("file", BAD), P + NFD: ("file", GOOD)},
                                  (P + NFD, P + "CAFÉ.ttl")),
    # canonically equivalent mark orders (NFD reorders them by combining class before folding: ypogegrammeni folds to
    # a base letter, iota, and the acute would land on a different letter without the inner NFD)
    "nfd-mark-order": lambda r, b: ({P + "\u03b1\u0345\u0301.ttl": ("file", BAD),
                                     P + "\u03b1\u0301\u0345.ttl": ("file", GOOD)},
                                    (P + "\u03b1\u0345\u0301.ttl", P + "\u03b1\u0301\u0345.ttl")),
    "three-ways": lambda r, b: ({P + "FOO.ttl": ("file", GOOD), P + "Foo.ttl": ("file", GOOD),
                                 P + "foo.ttl": ("file", GOOD)}, (P + "Foo.ttl", P + "FOO.ttl")),
    "bad-first": lambda r, b: ({P + "Zq.ttl": ("file", BAD), P + "zq.ttl": ("file", GOOD)}, (P + "zq.ttl", P + "Zq.ttl")),
    "bad-second": lambda r, b: ({P + "Zq.ttl": ("file", GOOD), P + "zq.ttl": ("file", BAD)}, (P + "zq.ttl", P + "Zq.ttl")),
    "276-D-to-D": lambda r, b: ({"vendor/D": ("link", "D"), "vendor/d/x": ("file", b"x")}, ("vendor/d", "vendor/D")),
    "276-D-to-dir": lambda r, b: ({"vendor/zdir/y": ("file", b"y"), "vendor/D": ("link", "zdir"),
                                   "vendor/d/x": ("file", b"x")}, ("vendor/d", "vendor/D")),
    "276-D-to-modules": lambda r, b: ({"vendor/D": ("link", "../modules"),
                                       "vendor/d/aisep-core/align.ttl": ("file", b"# overwritten\n")},
                                      ("vendor/d", "vendor/D")),
}
ALL = {**SIX, **MORE}


def collide(repo, shape):
    """The commit of `shape` on top of HEAD, after checking its tree really holds both colliding paths."""
    base = git(repo, "rev-parse", "HEAD")
    spec, (file, earlier) = ALL[shape](repo, base)
    c = build(repo, base, spec, shape)
    paths = tree_paths(repo, c)
    assert file in paths and earlier in paths and (file != earlier or paths.count(file) == 2), paths
    return c, file, earlier


def refusal(file, earlier):
    return {"code": "PARSE_FAILED", "details": {"file": file, "reason": "path-collision", "collidesWith": earlier}}


def message(c, file, earlier):
    return (f"提交 {c[:7]} 里 {file} 与 {earlier} 只差大小写或 Unicode 规范化（或完全同名），"
            "在不区分这些的文件系统上会落到同一处，拒绝读取这个提交")


def as_raised(e):
    return {"code": e.value.code, "details": e.value.details}


# ---------------------------------------------------------------- the snapshot itself

@pytest.mark.parametrize("inert", [True, False], ids=["inert", "strict"])
@pytest.mark.parametrize("shape", ALL)
def test_snapshot_refuses_colliding_paths(repo, shape, inert):
    c, file, earlier = collide(repo, shape)
    with pytest.raises(AisepError) as e:
        with gitio.snapshot(str(repo), c, inert_links=inert):
            pass
    assert as_raised(e) == refusal(file, earlier)
    assert e.value.message == message(c, file, earlier)
    assert e.value.hint == "把其中一条改名或删掉，去掉只差大小写或 Unicode 规范化的路径后再提交"


@pytest.mark.parametrize("shape", SIX)
def test_refused_before_any_blob_is_read_or_written(repo, monkeypatch, shape):
    """Checked on the tree listing alone: no cat-file, no temp dir, no extraction (where the bytes got mixed up)."""
    c, file, earlier = collide(repo, shape)
    seen, run, mkdtemp = [], subprocess.run, tempfile.mkdtemp
    monkeypatch.setattr(gitio.subprocess, "run", lambda args, *a, **k: (seen.append(list(args)), run(args, *a, **k))[1])
    monkeypatch.setattr(gitio.tempfile, "mkdtemp", lambda *a, **k: (seen.append("mkdtemp"), mkdtemp(*a, **k))[1])
    with pytest.raises(AisepError) as e:
        with gitio.snapshot(str(repo), c):
            pass
    assert as_raised(e) == refusal(file, earlier)
    assert seen and not [x for x in seen if x == "mkdtemp" or "cat-file" in x], seen


# ---------------------------------------------------------------- every way in: read tools, gate, mergecheck, step 3

def _cfg(repo):
    return tools.Config(allow_roots=(str(repo.parent),), repo=str(repo))


@pytest.mark.parametrize("tool,args", [("model_check", {}), ("model_query", {"sparql": "ASK { ?s ?p ?o }"})])
@pytest.mark.parametrize("shape", SIX)
def test_read_tools_answer_parse_failed_not_internal(repo, shape, tool, args):
    c, file, earlier = collide(repo, shape)
    r = server.call(_cfg(repo), tool, {**args, "ref": c})
    jsonschema.validate(r.structured_content, server.TOOLS[tool][3])  # the code is in the tool's own enum
    assert r.is_error and r.structured_content["error"]["code"] == "PARSE_FAILED", r.structured_content
    assert r.structured_content["error"]["details"] == refusal(file, earlier)["details"]
    assert "服务器内部错误" not in r.content[0].text


READ_TOOLS = {"model_validate": ("model_validate", {}), "model_findings": ("model_findings", {}),
              "model_gate": ("model_gate", {}), "model_impact": ("model_impact", {"focus": M + "procurementPlatform"}),
              "model_impact-allowInvalid": ("model_impact", {"focus": M + "procurementPlatform", "allowInvalid": True}),
              "model_query-allowPartial": ("model_query", {"sparql": "ASK { ?s ?p ?o }", "allowPartial": True}),
              "model_list_views": ("model_list_views", {}), "model_render_view": ("model_render_view", {"view": VIEW})}


@pytest.mark.parametrize("tool,args", READ_TOOLS.values(), ids=READ_TOOLS)
@pytest.mark.parametrize("shape", ["v9", "garay-bad-first"])
def test_the_other_ref_tools_answer_parse_failed(repo, shape, tool, args):
    if shape in UNKNOWN:
        c, want = unknown_commit(repo, shape), expect(shape)["details"]
    else:
        c, file, earlier = collide(repo, shape)
        want = refusal(file, earlier)["details"]
    r = server.call(_cfg(repo), tool, {**args, "ref": c})
    jsonschema.validate(r.structured_content, server.TOOLS[tool][3])
    assert r.is_error and r.structured_content["error"]["code"] == "PARSE_FAILED", r.structured_content
    assert r.structured_content["error"]["details"] == want


@pytest.mark.parametrize("shape", SIX)
def test_mergecheck_gate_and_approval_step3_refuse(repo, shape):
    """mergecheck._gate's model_gate(mergecheck.CFG), and record_approval step 3 as it loads the headCommit
    (approval.py, strict links), run at function level: nothing is recorded."""
    c, file, earlier = collide(repo, shape)
    with pytest.raises(AisepError) as e:
        tools.model_gate(mergecheck.CFG, repo=str(repo), ref=c)
    assert as_raised(e) == refusal(file, earlier)
    with pytest.raises(AisepError) as e:
        with tools.loaded(STRICT, repo=str(repo), ref=c, check=True):
            pass
    assert as_raised(e) == refusal(file, earlier)


def _cli(repo, head):
    return subprocess.run([sys.executable, "-P", os.path.join(str(repo), "tools", "pyrun.py"), "aisep.mergecheck",
                           "--repo", str(repo), "--pr-head", head, "--head-ref", "feat", "--target", "refs/heads/main",
                           "--now", "2026-11-20T12:00:00Z"], cwd=str(repo), capture_output=True, text=True)


# git merge writes the tree of the merge result M without the second `d` of v11, so M has no collision; mergecheck
# reads T and M (never H itself), and v11 reaches it only as an evidence commit (below)
MERGED = [s for s in SIX if s != "v11"]


@pytest.mark.parametrize("shape", MERGED)
def test_mergecheck_cli_is_one_check_error_without_a_traceback(repo, shape):
    h, file, earlier = collide(repo, shape)
    git(repo, "update-ref", "refs/heads/feat", h)
    p = _cli(repo, h)
    assert p.returncode == 1 and "Traceback" not in p.stderr, p.stderr
    problems = json.loads(p.stdout)["problems"]
    assert [x["reason"] for x in problems] == ["check-error"], problems
    assert problems[0]["message"].startswith("PARSE_FAILED：提交 ") and \
        problems[0]["message"].endswith(f" 里 {file} 与 {earlier} 只差大小写或 Unicode 规范化（或完全同名），"
                                        "在不区分这些的文件系统上会落到同一处，拒绝读取这个提交")


def test_mergecheck_cli_v11_merge_result_drops_the_duplicate(repo):
    """The other side of MERGED: M's tree has one `d`, so M is read without a path-collision; H's own duplicate is never
    read through a snapshot by mergecheck, but its tree-shape check on H (§5.9 check 12) refuses it as malformed-tree
    (problem "duplicate-name"), since git's index keeps only one of the two (test_snapshot_treeshape)."""
    h, _, _ = collide(repo, "v11")
    git(repo, "update-ref", "refs/heads/feat", h)
    with mergecheck._merged(str(repo), git(repo, "rev-parse", "main"), h) as m:
        assert tree_paths(repo, m).count("vendor/d") == 1
    p = _cli(repo, h)
    assert "Traceback" not in p.stderr and "path-collision" not in p.stdout, p.stderr
    assert [(x["reason"], x["offendingCommit"]) for x in json.loads(p.stdout)["problems"]] == [("malformed-tree", h)]


@pytest.mark.parametrize("shape", SIX)
def test_collision_only_in_evidence_is_evidence_gate_failed(template, tmp_path, shape):
    """As test_merge_check_evidence_gate_refusal_is_evidence_gate_failed: the evidence commit h holds the collision,
    the next commit drops it again, so the target and the merge result do not."""
    t = Topo(template, tmp_path)
    t.checkout("main", new="feat/x")
    base = t.rev()
    h, file, earlier = collide(t.root, shape)
    back = git(t.root, "commit-tree", f"{base}^{{tree}}", "-p", h, "-m", "drop the collision")
    t.git("update-ref", "refs/heads/feat/x", back)  # the index and the worktree already hold this tree
    assert t.git("status", "--porcelain") == ""
    a, _, _ = t.approve("GateArchitecture", ["auditTrail"], evidence=h)
    problems = mergecheck.merge_check(str(t.root), a, "refs/heads/main", head_ref="feat/x", now=NOW)
    gate = [p for p in problems if p["reason"] == "evidence-gate-failed"]
    assert len(gate) == 1 and gate[0]["message"] == f"evidence {h[:7]} 跑不了 gate：{message(h, file, earlier)}", problems
    assert "check-error" not in [p["reason"] for p in problems]


def test_post_merge_verify_is_check_error(repo):
    """post_merge_verify on its slow path (T moved after the check) reads T and M as merge_check does."""
    b = git(repo, "rev-parse", "HEAD")
    h, file, earlier = collide(repo, "v9")
    t = build(repo, b, {P + "zz-main.md": ("file", b"m")}, "main moves")
    m = git(repo, "commit-tree", f"{build(repo, t, {P + 'AM4.ttl': ('file', BAD)})}^{{tree}}", "-p", t, "-p", h,
            "-m", "merge")
    problems = mergecheck.post_merge_verify(str(repo), m, b, h, head_ref="feat", now=NOW)
    assert [p["reason"] for p in problems] == ["check-error"], problems
    assert problems[0]["message"] == f"PARSE_FAILED：{message(m, file, earlier)}"


@pytest.mark.parametrize("shape", ["v9", "garay-bad-first"])
def test_view_set_layout_answers_parse_failed_before_writing(repo, monkeypatch, shape):
    """The layout write loads its branch tip as a snapshot before writing (layout_write.py). No checkout can hold the
    tip's tree on a case-insensitive disk, so the worktree's own cleanliness check is stubbed: the tip is what matters."""
    if shape in UNKNOWN:
        tip, want = unknown_commit(repo, shape), expect(shape)["details"]
    else:
        tip, file, earlier = collide(repo, shape)
        want = refusal(file, earlier)["details"]
    git(repo, "update-ref", "refs/heads/feat", tip)
    git(repo, "symbolic-ref", "HEAD", "refs/heads/feat")
    from aisep import layout_write
    monkeypatch.setattr(layout_write, "_status", lambda w: [])
    run = {"pid": 0, "profile": "all", "transport": "test", "allowRoots": [], "repo": None}
    lay = {"view": VIEW, "format": "aisep-layout/1", "nodes": {}}
    r = server.logged_call(_cfg(repo), run, "view_set_layout", {"view": VIEW, "branch": "feat", "layout": lay,
                                                               "ifMatch": "absent"})
    jsonschema.validate(r.structured_content, server.TOOLS["view_set_layout"][3])
    assert r.is_error and r.structured_content["error"]["code"] == "PARSE_FAILED", r.structured_content
    assert r.structured_content["error"]["details"] == want
    assert git(repo, "rev-parse", "feat") == tip


# ---------------------------------------------------------------- what is not refused

def test_main_and_a_bad_file_without_a_twin_are_read_as_before(repo):
    """v9c: the same unparsable file under a name with no twin is a gate FAIL naming it, as before."""
    assert tools.model_gate(mergecheck.CFG, repo=str(repo), ref="HEAD")["result"] == "PASS"
    c = build(repo, "HEAD", {P + "AM4x.ttl": ("file", BAD)})
    g = tools.model_gate(mergecheck.CFG, repo=str(repo), ref=c)
    assert g["result"] == "FAIL"
    assert [f["file"] for f in g["findings"] if f["severity"] == "Violation" and
            f["message"].startswith(f"cannot parse {P}AM4x.ttl")] == [P + "AM4x.ttl"]


NO_TWIN = {
    "different-letters": {P + "A.ttl": ("file", GOOD), P + "B.ttl": ("file", GOOD)},
    "prefix-names": {"vendor/d": ("file", b"d"), "vendor/dd/x": ("file", b"x"), "vendor/d.x": ("file", b"y"),
                     P + "am4.ttl.d/x": ("file", b"x")},
    "same-name-other-dir": {"vendor/x/MANIFEST.json": ("file", b"{}"), "modules/am4/zz/am4.ttl": ("file", b"# z\n")},
    "accent-is-not-case": {P + "cafe.ttl": ("file", GOOD), P + NFC: ("file", GOOD)},
}


@pytest.mark.parametrize("inert", [True, False], ids=["inert", "strict"])
@pytest.mark.parametrize("shape", NO_TWIN)
def test_paths_without_a_twin_are_read_byte_for_byte(repo, shape, inert):
    c = build(repo, "HEAD", NO_TWIN[shape])
    with gitio.snapshot(str(repo), c, inert_links=inert) as (snap, _):
        for path in NO_TWIN[shape]:
            with open(os.path.join(snap, path), "rb") as f:  # the snapshot really was written: not refused early
                assert f.read() == blob_at(repo, c, path)


def test_full_case_folding_also_refuses_sharp_s_and_ss(repo):
    """Full case folding: ß and ss share a key (a case-insensitive APFS takes them for one too; a case-sensitive disk
    keeps them apart, and is refused all the same)."""
    c = build(repo, "HEAD", {P + "straße.ttl": ("file", GOOD), P + "strasse.ttl": ("file", GOOD)})
    with pytest.raises(AisepError) as e:
        with gitio.snapshot(str(repo), c):
            pass
    assert as_raised(e) == refusal(P + "straße.ttl", P + "strasse.ttl")


# ---------------------------------------------------------------- code points the running Python does not know

# _fold only knows the running Python's Unicode data (3.12: 15.0). A newer disk folds newer pairs: macOS APFS takes
# U+10D50 and U+10D70 (Garay, Unicode 16) for one file, and U+0264 with U+A7CB (16) too, while 15.0 folds neither.
# So a path with a code point that data calls unassigned (Cn) is refused before its _fold key. Each shape gives the
# answer under such data (`cn`) and under data that knows the code point (`known`: what _fold itself then says,
# None = read): the commits are the same, the expected answer follows unicodedata, so a newer Python stays checked.
G0, G1, EXT_I = "\U00010d50", "\U00010d70", "\U0002ebf0"  # Garay small/capital (16.0); a CJK Ext I ideograph (15.1)


def unassigned(file, cp):
    return {"code": "PARSE_FAILED", "details": {"file": file, "reason": "path-unassigned-code-point", "codePoint": cp}}


def unassigned_message(c, file, cp):
    return (f"提交 {c[:7]} 里 {file} 含字符 {cp}，它在运行时 Python 的 Unicode 数据（{unicodedata.unidata_version}）"
            "里未分配，判断不了它会不会与别的路径只差大小写或 Unicode 规范化，拒绝读取这个提交")


UNKNOWN = {  # shape: (spec, the code point that decides, answer if it is Cn, answer if it is known)
    "garay-bad-first": ({P + G0 + ".ttl": ("file", BAD), P + G1 + ".ttl": ("file", GOOD)}, G0,
                        unassigned(P + G0 + ".ttl", "U+10D50"), refusal(P + G1 + ".ttl", P + G0 + ".ttl")),
    "garay-bad-second": ({P + G0 + ".ttl": ("file", GOOD), P + G1 + ".ttl": ("file", BAD)}, G0,
                         unassigned(P + G0 + ".ttl", "U+10D50"), refusal(P + G1 + ".ttl", P + G0 + ".ttl")),
    # the old one sorts first and is read as known; the new one is refused at its own entry
    "old-and-new-code-point": ({P + "\u0264.ttl": ("file", BAD), P + "\ua7cb.ttl": ("file", GOOD)}, "\ua7cb",
                               unassigned(P + "\ua7cb.ttl", "U+A7CB"), refusal(P + "\ua7cb.ttl", P + "\u0264.ttl")),
    "in-a-directory": ({P + G0 + "/x.ttl": ("file", BAD), P + G1 + "/x.ttl": ("file", GOOD)}, G0,
                       unassigned(P + G0, "U+10D50"), refusal(P + G1, P + G0)),
    # tree order decides which is reported: a plain collision sorting before the unknown code point, or after it
    "collision-sorts-first": ({P + "AM4.ttl": ("file", BAD), P + "zz" + G0 + ".ttl": ("file", GOOD)}, G0,
                              refusal(AM4, P + "AM4.ttl"), refusal(AM4, P + "AM4.ttl")),
    "collision-sorts-later": ({P + "0" + G0 + ".ttl": ("file", GOOD), P + "AM4.ttl": ("file", BAD)}, G0,
                              unassigned(P + "0" + G0 + ".ttl", "U+10D50"), refusal(AM4, P + "AM4.ttl")),
    # no twin at all: refused while the data does not know it (a stricter answer than a disk needs), read once it does
    "no-twin": ({P + EXT_I + ".ttl": ("file", GOOD)}, EXT_I, unassigned(P + EXT_I + ".ttl", "U+2EBF0"), None),
    # a noncharacter is Cn in every version: always refused, and codePoint is the first unknown one of the path
    "noncharacter": ({"vendor/x\ufdd0" + G0: ("file", b"x")}, "\ufdd0", unassigned("vendor/x\ufdd0" + G0, "U+FDD0"),
                     None),
}


def expect(shape):
    spec, ch, cn, known = UNKNOWN[shape]
    return cn if unicodedata.category(ch) == "Cn" else known


def unknown_commit(repo, shape):
    c = build(repo, "HEAD", UNKNOWN[shape][0], shape)
    paths = tree_paths(repo, c)
    assert all(p in paths for p in UNKNOWN[shape][0]), paths
    return c


@pytest.mark.parametrize("inert", [True, False], ids=["inert", "strict"])
@pytest.mark.parametrize("shape", UNKNOWN)
def test_snapshot_refuses_code_points_its_unicode_data_does_not_know(repo, shape, inert):
    c, want = unknown_commit(repo, shape), expect(shape)
    if want is None:
        with gitio.snapshot(str(repo), c, inert_links=inert) as (snap, _):
            for path in UNKNOWN[shape][0]:
                with open(os.path.join(snap, path), "rb") as f:
                    assert f.read() == blob_at(repo, c, path)
        return
    with pytest.raises(AisepError) as e:
        with gitio.snapshot(str(repo), c, inert_links=inert):
            pass
    assert as_raised(e) == want
    d = want["details"]
    if d["reason"] == "path-unassigned-code-point":
        assert e.value.message == unassigned_message(c, d["file"], d["codePoint"])
        assert e.value.hint == (f"把这条路径改名、去掉 {d['codePoint']} 后再提交；它若是更新版本 Unicode 才分配的字符，"
                                "也可以换用 Unicode 数据里已有它的 Python 运行服务")
    else:
        assert e.value.message == message(c, d["file"], d["collidesWith"])


def test_unknown_code_point_refused_before_any_blob_is_read_or_written(repo, monkeypatch):
    c, want = unknown_commit(repo, "garay-bad-first"), expect("garay-bad-first")
    seen, run, mkdtemp = [], subprocess.run, tempfile.mkdtemp
    monkeypatch.setattr(gitio.subprocess, "run", lambda args, *a, **k: (seen.append(list(args)), run(args, *a, **k))[1])
    monkeypatch.setattr(gitio.tempfile, "mkdtemp", lambda *a, **k: (seen.append("mkdtemp"), mkdtemp(*a, **k))[1])
    with pytest.raises(AisepError) as e:
        with gitio.snapshot(str(repo), c):
            pass
    assert as_raised(e) == want
    assert seen and not [x for x in seen if x == "mkdtemp" or "cat-file" in x], seen


@pytest.mark.parametrize("shape", ["garay-bad-first", "garay-bad-second"])
def test_garay_twins_refused_by_gate_step3_read_tools_and_mergecheck(repo, shape):
    """The finding's case end to end: before, a case-insensitive APFS wrote both Garay names to one file, the gate,
    record_approval step 3 (function level), model_check and model_query read it and mergecheck said rc=0."""
    c, want = unknown_commit(repo, shape), expect(shape)
    with pytest.raises(AisepError) as e:
        tools.model_gate(mergecheck.CFG, repo=str(repo), ref=c)
    assert as_raised(e) == want
    with pytest.raises(AisepError) as e:
        with tools.loaded(STRICT, repo=str(repo), ref=c, check=True):
            pass
    assert as_raised(e) == want
    for tool, args in [("model_check", {}), ("model_query", {"sparql": "ASK { ?s ?p ?o }"})]:
        r = server.call(_cfg(repo), tool, {**args, "ref": c})
        jsonschema.validate(r.structured_content, server.TOOLS[tool][3])
        assert r.is_error and r.structured_content["error"]["code"] == "PARSE_FAILED", r.structured_content
        assert r.structured_content["error"]["details"] == want["details"]
    git(repo, "update-ref", "refs/heads/feat", c)
    p = _cli(repo, c)
    assert p.returncode == 1 and "Traceback" not in p.stderr, p.stderr
    problems = json.loads(p.stdout)["problems"]
    assert [x["reason"] for x in problems] == ["check-error"], problems
    assert problems[0]["message"].startswith("PARSE_FAILED：提交 ")


def test_unknown_code_point_only_in_evidence_is_evidence_gate_failed(template, tmp_path):
    """As test_collision_only_in_evidence_is_evidence_gate_failed, with the Garay twins in the evidence commit."""
    t = Topo(template, tmp_path)
    t.checkout("main", new="feat/x")
    base = t.rev()
    h = unknown_commit(t.root, "garay-bad-first")
    want = expect("garay-bad-first")["details"]
    back = git(t.root, "commit-tree", f"{base}^{{tree}}", "-p", h, "-m", "drop the twins")
    t.git("update-ref", "refs/heads/feat/x", back)
    assert t.git("status", "--porcelain") == ""
    a, _, _ = t.approve("GateArchitecture", ["auditTrail"], evidence=h)
    problems = mergecheck.merge_check(str(t.root), a, "refs/heads/main", head_ref="feat/x", now=NOW)
    gate = [p for p in problems if p["reason"] == "evidence-gate-failed"]
    text = unassigned_message(h, want["file"], want["codePoint"]) if want["reason"] == "path-unassigned-code-point" \
        else message(h, want["file"], want["collidesWith"])
    assert len(gate) == 1 and gate[0]["message"] == f"evidence {h[:7]} 跑不了 gate：{text}", problems
    assert "check-error" not in [p["reason"] for p in problems]

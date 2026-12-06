"""S1: Git access and workspace reading (docs/mcp-interface.md §3.3). Acceptance: T10, T14 (main-branch resolution),
T19 (MODULES_NOT_IN_REF), T20 (ref errors), and the §3.3 file-set / safe-open rules (R2-10, R2-12, R2-16)."""
import errno, glob, os, re, shutil, signal, subprocess, sys, time

import pyoxigraph as ox
import pytest

from conftest import ROOT, commit_all, git, init_repo, run_cli
from aisep import core, gitio
from aisep.errors import AisepError

VIOLATION = "\n:quoteApproval am4:accesses :quotation .\n"  # a direct triple: L1 Violation (as in test_review_g7_g10)


def gate_lines(root, files, read):
    """[sev] layer text lines of a gate run in-process — the same set the CLI prints."""
    ctx = core.Ctx(core.discover(str(root)), [os.path.join(str(root), f) for f in files], read=read)
    if not any(p[1] == "L0" for p in ctx.problems):
        core.run_check(ctx)
        core.l3(ctx)
        core.l4(ctx)
    return {f"[{s}] {l} {t}" for s, l, t in ctx.problems}


def cli_lines(out):
    return {line for line in out.splitlines() if line.startswith("[")}


def raises(code, fn, *a, **kw):
    with pytest.raises(AisepError) as e:
        fn(*a, **kw)
    assert e.value.code == code, (e.value.code, e.value.message)
    return e.value


# ---------------------------------------------------------------- T10: gate at a commit = gate on that commit's checkout

def test_T10_snapshot_gate_equals_checkout_gate(repo, tmp_path):
    c1 = git(repo, "rev-parse", "HEAD")
    with open(repo / "models/procurement/am4.ttl", "a") as f:  # uncommitted violation in the working tree
        f.write(VIOLATION)
    rc_wt, out_wt, _ = run_cli(repo, "gate")
    assert rc_wt == 1 and "direct triple written in source models/procurement/am4.ttl" in out_wt

    co = tmp_path / "checkout"
    git(repo, "worktree", "add", "-q", "--detach", str(co), c1)
    rc_co, out_co, _ = run_cli(co, "gate")

    t = time.time()
    with gitio.snapshot(str(repo), gitio.resolve_commit(str(repo), c1)) as (snap, files):
        snap_lines = gate_lines(snap, files, lambda f: gitio.read_file(snap, os.path.relpath(f, snap)))
    print(f"T10 snapshot+gate seconds={time.time() - t:.2f}")
    assert rc_co == 0 and "result=PASS" in out_co
    assert snap_lines == cli_lines(out_co)
    assert not any(line.startswith("[Violation]") for line in snap_lines)


def test_T10_snapshot_sees_committed_violation(repo):
    with open(repo / "models/procurement/am4.ttl", "a") as f:
        f.write(VIOLATION)
    c2 = commit_all(repo, "violation")
    rc, out, _ = run_cli(repo, "gate")
    with gitio.snapshot(str(repo), c2) as (snap, files):
        lines = gate_lines(snap, files, lambda f: gitio.read_file(snap, os.path.relpath(f, snap)))
    assert rc == 1 and lines == cli_lines(out)
    assert any("direct triple" in line for line in lines)


def test_snapshot_is_removed(repo):
    c = git(repo, "rev-parse", "HEAD")
    with gitio.snapshot(str(repo), c) as (snap, files):
        # recursive: declared views live in the models/<slug>/views/ subdirectory (ADR-032); .ttl only, like model_files
        assert files == sorted(os.path.relpath(p, repo) for p in glob.glob(str(repo / "models/procurement/**/*.ttl"), recursive=True))
    assert not os.path.exists(snap)
    with pytest.raises(RuntimeError):
        with gitio.snapshot(str(repo), c) as (snap2, _):
            raise RuntimeError
    assert not os.path.exists(snap2)


# ---------------------------------------------------------------- T19: MODULES_NOT_IN_REF, no models/

def test_T19_modules_not_in_ref(tmp_path):
    r = init_repo(tmp_path / "r")
    os.makedirs(r / "models/p")
    (r / "models/p/a.ttl").write_text("")
    c = commit_all(r)
    e = raises("MODULES_NOT_IN_REF", lambda: gitio.snapshot(str(r), c).__enter__())
    assert e.details["missing"] == ["modules", "vendor"]


def test_T19_commit_without_models(repo):
    git(repo, "rm", "-r", "-q", "models")
    c = commit_all(repo, "drop models")
    with gitio.snapshot(str(repo), c) as (snap, files):
        # recursive: declared views live in the models/<slug>/views/ subdirectory (ADR-032); .ttl only, like model_files
        assert files == [] and os.path.isdir(os.path.join(snap, "modules"))


# ---------------------------------------------------------------- T20: ref errors

def test_T20_ref_errors(repo, tmp_path):
    target = tmp_path / "x"
    raises("INVALID_ARGUMENT", gitio.resolve_commit, str(repo), f"--output={target}")
    assert not target.exists()
    raises("REF_NOT_FOUND", gitio.resolve_commit, str(repo), "no-such-branch")
    raises("REF_NOT_FOUND", gitio.resolve_commit, str(repo), "HEAD:models")  # a tree, not a commit
    assert gitio.resolve_commit(str(repo), "main") == git(repo, "rev-parse", "HEAD")


# ---------------------------------------------------------------- T14 (second half): main branch resolution

def test_T14_main_prefers_remote_tracking(tmp_path):
    a = init_repo(tmp_path / "a")
    (a / "f").write_text("1")
    commit_all(a)
    b = tmp_path / "b"
    git(tmp_path, "clone", "-q", str(a), str(b))
    (a / "f").write_text("2")
    c2 = commit_all(a)
    git(b, "fetch", "-q")
    assert git(b, "rev-parse", "main") != c2  # local main is behind origin/main
    assert gitio.resolve_main(str(b), "main") == ("refs/remotes/origin/main", c2)


def test_T14_main_uses_tracking_remote(tmp_path):
    a = init_repo(tmp_path / "a")
    (a / "f").write_text("1")
    commit_all(a)
    b = tmp_path / "b"
    git(tmp_path, "clone", "-q", str(a), str(b))
    git(b, "remote", "add", "up", str(a))
    (a / "f").write_text("2")
    c2 = commit_all(a)
    git(b, "fetch", "-q", "up")
    git(b, "config", "branch.main.remote", "up")
    assert gitio.resolve_main(str(b), "main") == ("refs/remotes/up/main", c2)


def test_T14_main_local_and_errors(repo):
    assert gitio.resolve_main(str(repo), "main") == ("refs/heads/main", git(repo, "rev-parse", "HEAD"))
    raises("REF_NOT_FOUND", gitio.resolve_main, str(repo), "trunk")
    raises("INVALID_ARGUMENT", gitio.resolve_main, str(repo), "--output=x")


# ---------------------------------------------------------------- §3.3: repo location

def test_locate_repo(repo, tmp_path):
    sub = repo / "models" / "procurement"
    assert gitio.locate_repo(str(sub), allow_roots=[str(tmp_path)]) == os.path.realpath(repo)
    raises("PATH_OUTSIDE_ROOT", gitio.locate_repo, str(repo), allow_roots=[str(tmp_path / "elsewhere")])
    plain = tmp_path / "plain"
    plain.mkdir()
    raises("NOT_A_GIT_REPO", gitio.locate_repo, str(plain))


# ---------------------------------------------------------------- §3.3 (R2-16): the one workspace file set

def test_file_set(repo, tmp_path):
    p = repo / "models/procurement"
    os.makedirs(p / "governance")
    (p / "governance/approval-x.ttl").write_text("")        # untracked, in a subdirectory: in
    (repo / ".gitignore").write_text("models/procurement/ignored.ttl\n")
    (p / "ignored.ttl").write_text("")                        # ignored: out
    (p / "notes.md").write_text("")                           # not .ttl: out
    nested = init_repo(repo / "models/nested")                # nested repository: out
    (nested / "x.ttl").write_text("")
    commit_all(nested)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "z.ttl").write_text("")
    os.symlink(outside, repo / "models/link")                 # untracked directory symlink: out
    files = gitio.model_files(str(repo))
    assert "models/procurement/governance/approval-x.ttl" in files
    assert "models/procurement/am4.ttl" in files
    assert not [f for f in files if "ignored" in f or "nested" in f or "link" in f or not f.endswith(".ttl")]


def test_deleted_tracked_file_is_not_in_the_set(repo):
    os.remove(repo / "models/procurement/uml.ttl")
    assert "models/procurement/uml.ttl" not in gitio.model_files(str(repo))
    rc, out, _ = run_cli(repo, "check")
    assert "files=9 " in out and "cannot parse" not in out


def test_cli_default_uses_file_set(repo):
    (repo / ".gitignore").write_text("models/procurement/ignored.ttl\n")
    (repo / "models/procurement/ignored.ttl").write_text("this is not turtle")
    rc, out, _ = run_cli(repo, "check")
    assert rc == 0 and "files=10" in out, out
    rc, out, _ = run_cli(repo, "check", "models/procurement/ignored.ttl")  # an explicit argument is still read
    assert rc == 1 and "cannot parse models/procurement/ignored.ttl" in out


# ---------------------------------------------------------------- §3.3 (R2-10, R2-12): safe open

def test_parent_directory_symlink_is_not_followed(repo, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "am4.ttl").write_text("@prefix x: <urn:outside#> .\nx:secret x:p x:o .\n")
    shutil.rmtree(repo / "models/procurement")
    os.symlink(outside, repo / "models/procurement")
    files = gitio.model_files(str(repo))
    assert "models/procurement/am4.ttl" in files  # still listed from the index
    with pytest.raises(gitio.UnsafeFile, match="symlink"):
        gitio.read_file(str(repo), "models/procurement/am4.ttl")
    rc, out, _ = run_cli(repo, "check")
    assert rc == 1 and "[Violation] L0 cannot parse models/procurement/am4.ttl: symlink" in out
    assert "urn:outside" not in out


def test_file_symlink_and_fifo(repo, tmp_path):
    secret = tmp_path / "secret.ttl"
    secret.write_text("")
    os.symlink(secret, repo / "models/procurement/link.ttl")
    (repo / "models/procurement/pipe.ttl").write_text("")  # tracked, then replaced by a FIFO (git lists the index path;
    commit_all(repo, "pipe")                                # an untracked FIFO is never listed)
    os.remove(repo / "models/procurement/pipe.ttl")
    os.mkfifo(repo / "models/procurement/pipe.ttl")
    files = gitio.model_files(str(repo))
    assert {"models/procurement/link.ttl", "models/procurement/pipe.ttl"} <= set(files)
    with pytest.raises(gitio.UnsafeFile, match="symlink"):
        gitio.read_file(str(repo), "models/procurement/link.ttl")
    signal.alarm(5)  # a blocking open on the FIFO would hang the test; fail instead
    try:
        with pytest.raises(gitio.UnsafeFile, match="not-regular"):
            gitio.read_file(str(repo), "models/procurement/pipe.ttl")
    finally:
        signal.alarm(0)


def test_safe_read_parses_like_path_read(tmp_path):
    # recursive .ttl glob: views/ is a subdirectory (ADR-032); a non-.ttl file added here would not be listed
    files = sorted(os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, "models/procurement/**/*.ttl"), recursive=True))
    for f in files:
        by_path = list(ox.parse(path=os.path.join(ROOT, f), format=ox.RdfFormat.TURTLE))
        by_fd = list(ox.parse(gitio.read_file(ROOT, f), format=ox.RdfFormat.TURTLE))
        assert by_path == by_fd, f
    bad = tmp_path / "bad.ttl"
    bad.write_text("@prefix x: <urn:x#> .\nx:a x:b \n")
    mods = core.discover()
    a = core.Ctx(mods, [str(bad)], root=str(tmp_path)).problems
    b = core.Ctx(mods, [str(bad)], root=str(tmp_path), read=lambda f: open(f, "rb").read()).problems
    assert a == b and "(bad.ttl, line 3)" in a[0][2]


# ---------------------------------------------------------------- snapshot: every file is the committed blob, byte for byte

BODY = "# $Format:%H$\n# a\n"


def snapshot_bytes(repo, commit):
    """{path: bytes} of every regular file of the snapshot; a file the tree has and the snapshot has not is missing."""
    with gitio.snapshot(str(repo), commit) as (snap, _):
        return {os.path.relpath(p, snap): open(p, "rb").read() for p in glob.glob(snap + "/**", recursive=True, include_hidden=True)
                if os.path.isfile(p)}


def committed_bytes(repo, commit):
    paths = [p for p in git(repo, "ls-tree", "-r", "--name-only", commit, "models", "modules", "vendor").splitlines()]
    return {p: subprocess.run(["git", "-C", str(repo), "cat-file", "blob", f"{commit}:{p}"], capture_output=True, check=True).stdout
            for p in paths}


@pytest.mark.parametrize("rel, attr", [
    ("models/procurement/zz.ttl", "export-subst"), ("models/procurement/governance.ttl", "export-subst"),
    ("modules/ext-governance/zz.ttl", "export-ignore"), ("models/procurement/am4.ttl", "text eol=crlf")])
def test_snapshot_ignores_attributes(repo, rel, attr):
    with open(repo / rel, "a") as f:
        f.write(BODY)
    commit_all(repo, "content")
    (repo / ".gitattributes").write_text(f"{rel} {attr}\n")
    c1 = commit_all(repo, "attribute")
    with open(repo / "models/procurement/am4.ttl", "a") as f:  # a later commit on top of the attribute
        f.write(BODY)
    c2 = commit_all(repo, "later")
    for c in (c1, c2):
        assert snapshot_bytes(repo, c) == committed_bytes(repo, c)


def test_snapshot_keeps_modes_links_and_names(repo):
    os.symlink("am4.ttl", repo / "models/procurement/link.ttl")
    (repo / "models/procurement/空 格\t名.ttl").write_text("")
    (repo / "modules/run.sh").write_text("x")
    os.chmod(repo / "modules/run.sh", 0o755)
    with gitio.snapshot(str(repo), commit_all(repo, "odd")) as (snap, files):
        assert os.readlink(os.path.join(snap, "models/procurement/link.ttl")) == "am4.ttl"
        assert os.access(os.path.join(snap, "modules/run.sh"), os.X_OK)
        assert os.path.exists(os.path.join(snap, "models/procurement/空 格\t名.ttl")) and "models/procurement/空 格\t名.ttl" in files


def test_snapshot_missing_object_names_the_file(repo):
    (repo / "models/procurement/zz.ttl").write_text("# only here\n")
    c = commit_all(repo, "c")
    oid = git(repo, "rev-parse", f"{c}:models/procurement/zz.ttl")
    os.remove(repo / ".git/objects" / oid[:2] / oid[2:])
    e = raises("INTERNAL", lambda: gitio.snapshot(str(repo), c).__enter__())
    assert "models/procurement/zz.ttl" in e.message and oid in e.message and e.details["object"] == oid


@pytest.mark.parametrize("keep", [20, 200000])
def test_snapshot_refuses_a_truncated_last_object(repo, keep):
    (repo / "vendor/zzzz.bin").write_bytes(os.urandom(400000))
    c = commit_all(repo, "c")
    oid = git(repo, "rev-parse", f"{c}:vendor/zzzz.bin")
    obj = repo / ".git/objects" / oid[:2] / oid[2:]
    data = obj.read_bytes()
    obj.chmod(0o644)
    obj.write_bytes(data[:keep])
    raises("INTERNAL", lambda: gitio.snapshot(str(repo), c).__enter__())


# ---------------------------------------------------------------- §3.3: a file set that cannot be known in full
# model_files and layout_files' workspace branch share one listing (gitio._workspace_files): a directory git cannot open
# under models/, or a listed path whose lstat fails other than ENOENT / ENOTDIR -> PARSE_FAILED for the whole call, never
# "deleted" and never a silently shorter set. Directories git does not walk (ignored, nested repositories, gitlinks) are
# not refused. Real permissions are skipped for root; the monkeypatch / wrapper cases below hold for root as well.

NOROOT = pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
FULL = ["models/procurement/" + f for f in ("am4.ttl", "bpmn.ttl", "c4.ttl", "code.ttl", "ddd.ttl", "governance.ttl",
                                            "uml.ttl", "verification.ttl", "views/procurement-platform-containers.ttl",
                                            "views/quote-approval-app-usage.ttl")]
LAYOUTS = [f"models/procurement/views/{s}.layout.json" for s in ("a", "b", "c", "d", "e")]


def unlistable(file, error="EACCES", *, source):
    """details of the refusal; source written out at each call ("directory", "rule-file", "path"), never derived from
    the shape of file."""
    return {"file": file, "reason": "unlistable", "error": error, "source": source}


# The message's remedy follows details.error (gitio._unlistable); its first half follows which warning refused: a rule
# file git cannot access ("unable to access") or a directory / path. Written out here, never read from gitio.
REMEDY = {"EACCES": "恢复权限后重试", "EPERM": "恢复权限后重试",
          "ELOOP": "路径上的符号链接绕成了环，或这个 .gitignore 本身是符号链接（git 不跟随），去掉环或换成普通文件后重试",
          "EMFILE": "打开的文件数到了上限，调高打开文件数上限（如 ulimit -n）后重试",
          "ENFILE": "整机打开的文件数到了上限，关掉别的程序或调高系统上限后重试",
          "ENOENT": "列的过程中它被删掉或换成了别的，等改动停下后重试",
          "ENOTDIR": "列的过程中它被删掉或换成了别的，等改动停下后重试"}


def message(file, error="EACCES", rules=False):
    what = (f"{file} 这份规则文件读不了（{error}；也可能是它所在的某级目录进不去，它本身不一定存在），判断不了哪些文件该列"
            if rules else f"{file} 列不出来或判断不了在不在（{error}）")
    return f"{what}，工作区的模型文件集合不完整，不往下算；{REMEDY.get(error, '检查这个路径后重试')}"


def _refusal(fn, repo):
    """(details, message) of fn's PARSE_FAILED on repo."""
    e = raises("PARSE_FAILED", fn, str(repo))
    return e.details, e.message


DIR_TAIL = "，工作区的模型文件集合不完整，不往下算；"
RULES_HEAD = "这份规则文件读不了（"
RULES_MID = "；也可能是它所在的某级目录进不去，它本身不一定存在），判断不了哪些文件该列"
# (id, file, error, source, the whole message): each remedy at least once, the default for an errno name, "unknown" and
# an exception class name; each first half with several file shapes (a directory, a listed path, an in-tree .gitignore,
# info/exclude, an absolute global ignore file, info/sparse-checkout, a directory path cut without its trailing "/").
MESSAGES = [
    ("EACCES-dir", "models/a/", "EACCES", "directory",
     "models/a/ 列不出来或判断不了在不在（EACCES）" + DIR_TAIL + "恢复权限后重试"),
    ("EACCES-path", "models/p/views/v.ttl", "EACCES", "path",
     "models/p/views/v.ttl 列不出来或判断不了在不在（EACCES）" + DIR_TAIL + "恢复权限后重试"),
    ("EPERM-dir", "models/a/", "EPERM", "directory",
     "models/a/ 列不出来或判断不了在不在（EPERM）" + DIR_TAIL + "恢复权限后重试"),
    ("ELOOP-path", "models/p/views/v.ttl", "ELOOP", "path",
     "models/p/views/v.ttl 列不出来或判断不了在不在（ELOOP）" + DIR_TAIL +
     "路径上的符号链接绕成了环，或这个 .gitignore 本身是符号链接（git 不跟随），去掉环或换成普通文件后重试"),
    ("ELOOP-rules", "models/p/.gitignore", "ELOOP", "rule-file",
     "models/p/.gitignore " + RULES_HEAD + "ELOOP" + RULES_MID + DIR_TAIL +
     "路径上的符号链接绕成了环，或这个 .gitignore 本身是符号链接（git 不跟随），去掉环或换成普通文件后重试"),
    ("EMFILE-dir", "models/d/d/", "EMFILE", "directory",
     "models/d/d/ 列不出来或判断不了在不在（EMFILE）" + DIR_TAIL + "打开的文件数到了上限，调高打开文件数上限（如 ulimit -n）后重试"),
    ("EMFILE-rules", "models/d/d/.gitignore", "EMFILE", "rule-file",
     "models/d/d/.gitignore " + RULES_HEAD + "EMFILE" + RULES_MID + DIR_TAIL +
     "打开的文件数到了上限，调高打开文件数上限（如 ulimit -n）后重试"),
    ("ENFILE-dir", "models/a/", "ENFILE", "directory",
     "models/a/ 列不出来或判断不了在不在（ENFILE）" + DIR_TAIL + "整机打开的文件数到了上限，关掉别的程序或调高系统上限后重试"),
    ("ENOENT-dir", "models/a/", "ENOENT", "directory",
     "models/a/ 列不出来或判断不了在不在（ENOENT）" + DIR_TAIL + "列的过程中它被删掉或换成了别的，等改动停下后重试"),
    ("ENOTDIR-dir", "models/a/", "ENOTDIR", "directory",
     "models/a/ 列不出来或判断不了在不在（ENOTDIR）" + DIR_TAIL + "列的过程中它被删掉或换成了别的，等改动停下后重试"),
    ("EACCES-rules-missing", "models/p/views/.gitignore", "EACCES", "rule-file",
     "models/p/views/.gitignore " + RULES_HEAD + "EACCES" + RULES_MID + DIR_TAIL + "恢复权限后重试"),
    ("EACCES-rules-exclude", ".git/info/exclude", "EACCES", "rule-file",
     ".git/info/exclude " + RULES_HEAD + "EACCES" + RULES_MID + DIR_TAIL + "恢复权限后重试"),
    ("EACCES-rules-absolute", "/h/.config/git/ignore", "EACCES", "rule-file",
     "/h/.config/git/ignore " + RULES_HEAD + "EACCES" + RULES_MID + DIR_TAIL + "恢复权限后重试"),
    ("EACCES-rules-sparse", ".git/info/sparse-checkout", "EACCES", "rule-file",
     ".git/info/sparse-checkout " + RULES_HEAD + "EACCES" + RULES_MID + DIR_TAIL + "恢复权限后重试"),
    ("default-EIO-path", "models/p/v.ttl", "EIO", "path",
     "models/p/v.ttl 列不出来或判断不了在不在（EIO）" + DIR_TAIL + "检查这个路径后重试"),
    ("default-unknown-cut-dir", "models/a", "unknown", "directory",
     "models/a 列不出来或判断不了在不在（unknown）" + DIR_TAIL + "检查这个路径后重试"),
    ("default-unknown-rules", ".git/info/exclude", "unknown", "rule-file",
     ".git/info/exclude " + RULES_HEAD + "unknown" + RULES_MID + DIR_TAIL + "检查这个路径后重试"),
    ("default-class-path", "models/p/v.ttl", "OSError", "path",
     "models/p/v.ttl 列不出来或判断不了在不在（OSError）" + DIR_TAIL + "检查这个路径后重试"),
    ("default-ENAMETOOLONG-rules", "/h/x/ignore", "ENAMETOOLONG", "rule-file",
     "/h/x/ignore " + RULES_HEAD + "ENAMETOOLONG" + RULES_MID + DIR_TAIL + "检查这个路径后重试"),
]


@pytest.mark.parametrize("file, error, source, whole", [c[1:] for c in MESSAGES], ids=[c[0] for c in MESSAGES])
def test_unlistable_message_gives_the_remedy_for_its_error(file, error, source, whole):
    """The whole message, word for word; details are file, reason, error and source only, whatever the message says.
    The first half is the rule file's for "rule-file" alone, the same for "directory" and "path"."""
    e = gitio._unlistable(file, error, source)
    assert (e.code, e.message, e.details) == ("PARSE_FAILED", whole, unlistable(file, error, source=source))
    assert whole == message(file, error, source == "rule-file")  # the helper the file-set tests below use says the same


@NOROOT
@pytest.mark.parametrize("rel, mode, content, file", [
    ("models", 0o000, None, "models/"),                                          # models/ itself
    ("models", 0o311, None, "models/"),
    ("models/procurement", 0o000, None, "models/procurement/"),                  # first level, tracked files inside
    ("models/new", 0o311, "untracked", "models/new/"),                           # first level, only an untracked new file
    ("models/procurement/views", 0o000, None, "models/procurement/views/"),      # second level, tracked
    ("models/procurement/sub", 0o311, "untracked", "models/procurement/sub/"),   # second level, untracked only
    ("models/procurement/empty", 0o000, "empty", "models/procurement/empty/"),   # empty: that it is empty cannot be told
    ("models/procurement/it's x", 0o311, "untracked", "models/procurement/it's x/"),  # a quote in the name
    ("models/procurement/q': x", 0o311, "untracked", "models/procurement/q': x/"),    # the separator inside the name
    ("models/procurement/a\nb", 0o311, "untracked", "models/procurement/a\nb/"),      # a newline inside the name
    ("models/procurement/z': Permission denied", 0o311, "untracked",                  # separator + strerror inside
     "models/procurement/z': Permission denied/"),
    ("models/procurement/中文 目录", 0o311, "untracked", "models/procurement/中文 目录/"),  # not ASCII
], ids=["models-000", "models-0311", "l1-tracked-000", "l1-untracked-0311", "l2-tracked-000", "l2-untracked-0311",
        "empty-000", "quote-0311", "separator-0311", "newline-0311", "strerror-0311", "chinese-0311"])
def test_unopenable_directory_refuses_both_file_sets(repo, rel, mode, content, file):
    d = repo / rel
    if content:
        d.mkdir()
        if content == "untracked":
            (d / "n.ttl").write_text("")
    os.chmod(d, mode)
    try:
        for fn in (gitio.model_files, gitio.layout_files):
            e = raises("PARSE_FAILED", fn, str(repo))
            assert (e.details, e.message) == (unlistable(file, source="directory"), message(file))
    finally:
        os.chmod(d, 0o755)
    assert ("models/new/n.ttl" in gitio.model_files(str(repo))) == (rel == "models/new")  # listed again afterwards


@NOROOT
def test_two_unopenable_directories_name_one_of_them_whole(repo):
    """Two warnings in one stderr, each name holding the separator "': ": details.file is one whole directory name,
    never a piece of one or a span across both warnings."""
    names = ["models/procurement/x': 1", "models/procurement/y': 2"]
    for n in names:
        (repo / n).mkdir()
        (repo / n / "n.ttl").write_text("")
        os.chmod(repo / n, 0o311)
    try:
        e = raises("PARSE_FAILED", gitio.model_files, str(repo))
    finally:
        for n in names:
            os.chmod(repo / n, 0o755)
    assert e.details in [unlistable(n + "/", source="directory") for n in names]


@NOROOT
def test_directory_without_search_permission_refuses_at_the_file(repo):
    """0600, tracked files only: git reads the names and looks for no .gitignore there (no warning), the listed paths
    cannot be lstat'ed. The .ttl set and the layout set are refused each only for their own paths: views/ without a
    layout file leaves layout_files complete, a tracked layout file alone leaves model_files complete."""
    v = repo / "models/procurement/views"
    os.chmod(v, 0o600)
    try:
        err = _others_stderr(repo)
        e = raises("PARSE_FAILED", gitio.model_files, str(repo))
        layouts = gitio.layout_files(str(repo))
    finally:
        os.chmod(v, 0o755)
    assert err == ""  # the intermediate value: no warning
    assert e.details == unlistable("models/procurement/views/procurement-platform-containers.ttl", source="path")
    assert layouts == []
    o = repo / "models/other/views"
    o.mkdir(parents=True)
    (o / "a.layout.json").write_text("{}")
    git(repo, "add", "--", "models/other/views/a.layout.json")
    os.chmod(o, 0o600)
    try:
        err, files = _others_stderr(repo), gitio.model_files(str(repo))
        e = raises("PARSE_FAILED", gitio.layout_files, str(repo))
    finally:
        os.chmod(o, 0o755)
    assert err == "" and files == FULL
    assert e.details == unlistable("models/other/views/a.layout.json", source="path")


@NOROOT
def test_directory_without_search_permission_with_an_untracked_entry_refuses_at_its_gitignore(repo):
    """0600 with an untracked entry: git checks it against the directory's ignore rules but cannot tell whether a
    .gitignore is there (it warns "unable to access '<dir>/.gitignore'", there being none), so both file sets are
    refused naming that .gitignore, whichever kind the untracked entry is. Before, the .ttl set went on when the entry
    was a layout file. An empty 0600 directory is not refused: git looks for no .gitignore there (no warning)."""
    v = repo / "models/procurement/views"
    gi = unlistable("models/procurement/views/.gitignore", source="rule-file")
    assert not os.path.lexists(v / ".gitignore")
    for name in ("a.layout.json", "n.ttl", "sub/n.ttl"):
        _rules(v / name, "{}")
        os.chmod(v, 0o600)
        try:
            err = _others_stderr(repo)
            es = [_refusal(fn, repo) for fn in (gitio.model_files, gitio.layout_files)]
        finally:
            os.chmod(v, 0o755)
        assert err.startswith("warning: unable to access 'models/procurement/views/.gitignore': Permission denied\n")
        assert es == [(gi, message(gi["file"], rules=True))] * 2, name  # a rule file that is not there
        top = v / name.split("/")[0]
        shutil.rmtree(top) if top.is_dir() else top.unlink()
    e = repo / "models/procurement/empty"
    e.mkdir()
    os.chmod(e, 0o600)
    try:
        err, files = _others_stderr(repo), gitio.model_files(str(repo))
    finally:
        os.chmod(e, 0o755)
    assert err == "" and files == FULL


def _with_tracked(repo, *paths):
    for p in paths:
        if not os.path.lexists(repo / p):
            _rules(repo / p, "")
    git(repo, "add", "--", *paths)
    git(repo, "commit", "-q", "-m", "tracked")


def _subdir_shape(case, repo):
    """-> (the 0600 directory, its warning lines in order) for a directory without untracked entries."""
    if case == "tracked-subdir":  # the real shape: tracked .ttl files and the tracked views/
        return "models/procurement", ["unable to access 'models/procurement/.gitignore'",
                                      "could not open directory 'models/procurement/views/'"]
    if case == "ignored-tracked-subdir":  # checked against the rules, then not walked
        _with_tracked(repo, "models/other/a.ttl", "models/other/sub/b.ttl")
        _rules(repo / ".git/info/exclude", "models/other/sub/\n", append=True)
        return "models/other", ["unable to access 'models/other/.gitignore'"]
    os.makedirs(repo / "models/other")  # a tracked symlink to a directory is no subdirectory
    os.symlink("../procurement/views", repo / "models/other/ld")
    _with_tracked(repo, "models/other/a.ttl", "models/other/ld")
    return "models/other", []


@NOROOT
@pytest.mark.parametrize("case", ["tracked-subdir", "ignored-tracked-subdir", "tracked-symlink-to-a-directory"])
def test_directory_without_search_permission_with_a_subdirectory_refuses_at_its_gitignore(repo, case):
    """0600 without untracked entries but with a subdirectory, tracked or ignored alike: git checks the subdirectory
    against the directory's ignore rules, warns about <dir>/.gitignore (there being none) before the subdirectory it
    then cannot open, and both file sets are refused naming that .gitignore. Before, the subdirectory was named, or,
    an ignored one, the .ttl set was refused at its first file and the layout set went on. A tracked symlink to a
    directory is no subdirectory: no warning, refused at the first file by lstat, the layout set complete."""
    d, lines = _subdir_shape(case, repo)
    os.chmod(repo / d, 0o600)
    try:
        err = _others_stderr(repo)
        got = [_try(fn, repo) for fn in (gitio.model_files, gitio.layout_files)]
    finally:
        os.chmod(repo / d, 0o755)
    assert err == "".join(f"warning: {x}: Permission denied\n" for x in lines)  # the intermediate value
    if lines:
        assert got == [unlistable(d + "/.gitignore", source="rule-file")] * 2
    else:
        assert got == [unlistable(d + "/a.ttl", source="path"), []]


def _try(fn, repo):
    try:
        return fn(str(repo))
    except AisepError as e:
        assert e.code == "PARSE_FAILED"
        return e.details


@NOROOT
def test_unopenable_directories_git_does_not_walk_are_not_refused(repo):
    """An ignored directory, a nested repository's sub directory and an uninitialised gitlink, all mode 000: git never
    opens them, so the set is complete and nothing is refused; the same mode on a plain sibling is (control)."""
    with open(repo / ".gitignore", "a") as f:
        f.write("models/procurement/ign/\n")
    ign = repo / "models/procurement/ign"
    ign.mkdir()
    (ign / "z.ttl").write_text("")
    nested = init_repo(repo / "models/nested")
    (nested / "sub").mkdir()
    (nested / "sub/y.ttl").write_text("")
    (repo / "models/link").mkdir()
    git(repo, "update-index", "--add", "--cacheinfo", "160000," + "1" * 40 + ",models/link")
    dirs = [ign, nested / "sub", repo / "models/link"]
    for d in dirs:
        os.chmod(d, 0)
    try:
        for d in dirs:  # they are unopenable indeed
            with pytest.raises(PermissionError):
                os.listdir(d)
        files, layouts = gitio.model_files(str(repo)), gitio.layout_files(str(repo))
        ctl = repo / "models/procurement/ctl"
        ctl.mkdir()
        os.chmod(ctl, 0)
        try:
            e = raises("PARSE_FAILED", gitio.model_files, str(repo))
        finally:
            os.chmod(ctl, 0o755)
    finally:
        for d in dirs:
            os.chmod(d, 0o755)
    assert files == FULL and layouts == []
    assert e.details == unlistable("models/procurement/ctl/", source="directory")


@NOROOT
def test_tracked_file_in_an_ignored_directory(repo):
    """git does not walk an ignored directory, but a tracked file in it is still listed from the index: without search
    permission (000) it cannot be told present -> PARSE_FAILED naming the file; with search but no read permission
    (0311) it is listed and only the safe open fails (each entry's read-time rule)."""
    (repo / ".gitignore").write_text("models/procurement/views/\n")
    v = repo / "models/procurement/views"
    os.chmod(v, 0)
    try:
        e = raises("PARSE_FAILED", gitio.model_files, str(repo))
    finally:
        os.chmod(v, 0o755)
    assert e.details == unlistable(FULL[-2], source="path")
    os.chmod(v, 0o311)
    try:
        files = gitio.model_files(str(repo))
        with pytest.raises(PermissionError):
            gitio.read_file(str(repo), FULL[-1])
    finally:
        os.chmod(v, 0o755)
    assert files == FULL


def test_parent_no_longer_a_directory_is_deleted_a_link_loop_is_refused(repo):
    """ENOTDIR (views/ replaced by a file): its tracked files are deleted, as ENOENT. ELOOP (views/ replaced by a link
    to itself): whether they are there cannot be told -> PARSE_FAILED, not deleted. Real, so root runs it too."""
    v = repo / "models/procurement/views"
    (repo / LAYOUTS[0]).write_text("{}")
    commit_all(repo, "a tracked layout file")
    assert [e["path"] for e in gitio.layout_files(str(repo))] == LAYOUTS[:1]
    shutil.rmtree(v)
    v.write_text("")
    assert gitio.model_files(str(repo)) == FULL[:-2] and gitio.layout_files(str(repo)) == []
    os.remove(v)
    os.symlink("views", v)
    assert _refusal(gitio.model_files, repo) == (unlistable(FULL[-2], "ELOOP", source="path"),
                                                 message(FULL[-2], "ELOOP"))
    assert (raises("PARSE_FAILED", gitio.layout_files, str(repo)).details ==
            unlistable(LAYOUTS[0], "ELOOP", source="path"))


def _lstat_fails(monkeypatch, path, exc):
    """lstat of `path` alone raises exc; every other lstat (os.path.lexists' included) is the real one."""
    real = os.lstat

    def lstat(p, *a, **kw):
        if p == path:
            raise exc
        return real(p, *a, **kw)
    monkeypatch.setattr(gitio.os, "lstat", lstat)


LSTAT_ERRORS = [(PermissionError(errno.EACCES, "denied"), "EACCES"), (OSError(errno.ELOOP, "loop"), "ELOOP"),
                (OSError(errno.EIO, "I/O error"), "EIO"), (OSError("no errno"), "OSError"),
                (FileNotFoundError(errno.ENOENT, "gone"), None), (NotADirectoryError(errno.ENOTDIR, "not dir"), None)]


@pytest.mark.parametrize("exc, name", LSTAT_ERRORS, ids=[n or type(e).__name__ for e, n in LSTAT_ERRORS])
def test_model_files_lstat_error_by_path(repo, monkeypatch, exc, name):
    """The failing file is in the middle of the sorted set (3 before it, 6 after): ENOENT / ENOTDIR drop it alone and
    keep every file after it; any other OSError refuses the whole set naming it."""
    mid = "models/procurement/code.ttl"
    assert FULL.index(mid) == 3
    _lstat_fails(monkeypatch, os.path.join(str(repo), mid), exc)
    if name is None:
        assert gitio.model_files(str(repo)) == [f for f in FULL if f != mid]
    else:
        assert _refusal(gitio.model_files, repo) == (unlistable(mid, name, source="path"), message(mid, name))


@pytest.mark.parametrize("exc, name", LSTAT_ERRORS, ids=[n or type(e).__name__ for e, n in LSTAT_ERRORS])
def test_layout_files_lstat_error_by_path(repo, monkeypatch, exc, name):
    """Five layout files, the middle one failing at the listing's lstat (its own later lstat is never reached)."""
    for i, rel in enumerate(LAYOUTS):
        (repo / rel).write_text("{}")
        if i % 2:
            git(repo, "add", "--", rel)  # tracked and untracked alike
    mid = LAYOUTS[2]
    _lstat_fails(monkeypatch, os.path.join(str(repo), mid), exc)
    if name is None:
        assert [e["path"] for e in gitio.layout_files(str(repo))] == [r for r in LAYOUTS if r != mid]
    else:
        assert _refusal(gitio.layout_files, repo) == (unlistable(mid, name, source="path"), message(mid, name))


def test_unopenable_directory_is_found_whatever_the_language(repo, tmp_path, monkeypatch):
    """git translates its warning; the --others listing runs with LC_ALL=C and no LANGUAGE. A git wrapper stands in for
    a translated git (and for an unopenable directory, so root runs it too): it warns in German unless the call has
    LC_ALL=C and no LANGUAGE, after another stderr line (the warning is found on any line)."""
    real = shutil.which("git")
    (tmp_path / "bin").mkdir()
    wrapper = tmp_path / "bin" / "git"
    wrapper.write_text(f"""#!/bin/sh
"{real}" "$@"; rc=$?
case " $* " in *" --others "*)
  echo "hint: an unrelated line first" >&2
  if [ "$LC_ALL" = C ] && [ -z "$LANGUAGE" ]; then
    echo "warning: could not open directory 'models/x/': Permission denied" >&2
  else
    echo "Warnung: konnte Verzeichnis 'models/x/' nicht öffnen: Keine Berechtigung" >&2
  fi;;
esac
exit $rc
""")
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    for k, v in (("LANGUAGE", "de"), ("LC_ALL", "de_DE.UTF-8"), ("LANG", "de_DE.UTF-8")):
        monkeypatch.setenv(k, v)
    plain = subprocess.run(["git", "-C", str(repo), "ls-files", "--others", "--", "models/"], capture_output=True, text=True)
    assert "\nWarnung:" in plain.stderr and "warning:" not in plain.stderr  # the wrapper is the git found, translating
    for fn in (gitio.model_files, gitio.layout_files):
        assert raises("PARSE_FAILED", fn, str(repo)).details == unlistable("models/x/", source="directory")


# Any errno, any wording: git prints the warning whenever opendir fails (dir.c open_cached_dir), or an ignore file
# cannot be read for any errno but ENOENT / ENOTDIR (wrapper.c warn_on_inaccessible), so every line starting with
# "warning: could not open directory '" or "warning: unable to access '" refuses the call, the first one naming the
# file. A strerror text Python knows names the errno; any other text (another libc, a translated os.strerror, a line
# git cut at 4096 bytes) still refuses, with error "unknown".

def _git_wrapper(tmp_path, monkeypatch, others):
    """Put a `git` first on PATH that runs `others` (sh, the real git as "$GIT") for the --others listing, the real git
    for every other call."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    wrapper = tmp_path / "bin" / "git"
    wrapper.write_text(f'#!/bin/sh\nGIT="{shutil.which("git")}"\ncase " $* " in *" --others "*)\n{others}\n;;\nesac\n'
                       'exec "$GIT" "$@"\n')
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")


def _cat_after(tmp_path, monkeypatch, err):
    """The --others listing runs the real git, then prints `err` on stderr."""
    (tmp_path / "stderr.txt").write_text(err)
    _git_wrapper(tmp_path, monkeypatch, f'"$GIT" "$@"; rc=$?; cat "{tmp_path / 'stderr.txt'}" >&2; exit $rc')


def _others_stderr(repo):
    """The --others listing's stderr as gitio's own call gets it (the wrapper included): the intermediate value."""
    return gitio.git(str(repo), "ls-files", "-z", "--others", "--exclude-standard", "--", "models/",
                     env=gitio._c_locale())[2]


WARN = "warning: could not open directory '"
LONG = "models/" + "d" * 200 + "/"
ACCESS = "warning: unable to access '"
GITIGNORE = ACCESS + "models/z/.gitignore': Permission denied\n"
STDERR_CASES = [
    ("EMFILE", WARN + "models/x/': Too many open files\n", ("models/x/", "EMFILE")),
    ("ENOTDIR", WARN + "models/x/': Not a directory\n", ("models/x/", "ENOTDIR")),
    ("ENOENT", WARN + "models/x/': No such file or directory\n", ("models/x/", "ENOENT")),
    ("EPERM", WARN + "models/x/': Operation not permitted\n", ("models/x/", "EPERM")),
    ("ENFILE", WARN + "models/x/': Too many open files in system\n", ("models/x/", "ENFILE")),
    ("unknown", WARN + "models/x/': Zugriff verweigert\n", ("models/x/", "unknown")),
    ("unknown-separator", WARN + "models/q': x/': Zugriff verweigert\n", ("models/q': x/", "unknown")),
    ("unknown-chinese", WARN + "models/中文 目录/': 权限不够\n", ("models/中文 目录/", "unknown")),
    ("unknown-newline", WARN + "models/a\nb/': Zugriff verweigert\n", ("models/a", "unknown")),   # cut at the newline
    ("cut-line", WARN + LONG[:150] + "\n", (LONG[:150], "unknown")),                               # no "': " at all
    ("unknown-then-known", "hint: x\n" + WARN + "models/a/': Zugriff verweigert\n" + WARN + "models/b/': Permission denied\n",
     ("models/a/", "unknown")),
    ("known-then-unknown", "hint: x\n" + WARN + "models/b/': Permission denied\n" + WARN + "models/a/': Zugriff verweigert\n",
     ("models/b/", "EACCES")),
    # A known text found only past a later line that starts with one of git's message prefixes is not the path's end
    # (here an unable-to-access warning, itself refusing: the first of the two names the file). Both orders, then each
    # prefix.
    ("unknown-then-other-warning", WARN + "models/m/': No file descriptors available\n" + GITIGNORE, ("models/m/", "unknown")),
    ("other-warning-then-unknown", GITIGNORE + WARN + "models/m/': No file descriptors available\n",
     ("models/z/.gitignore", "EACCES")),
    ("unknown-then-error", WARN + "models/m/': Zugriff verweigert\nerror: x 'y': Permission denied\n", ("models/m/", "unknown")),
    ("unknown-then-hint", WARN + "models/m/': Zugriff verweigert\nhint: x 'y': Permission denied\n", ("models/m/", "unknown")),
    ("unknown-then-fatal", WARN + "models/m/': Zugriff verweigert\nfatal: x 'y': Permission denied\n", ("models/m/", "unknown")),
    # Limits, pinned: a later line with no such prefix is taken as part of the path (it may be: paths are printed raw);
    # a path whose second line starts with a prefix is cut there.
    ("unknown-then-unprefixed", WARN + "models/m/': Zugriff verweigert\nx 'y': Permission denied\n",
     ("models/m/': Zugriff verweigert\nx 'y", "EACCES")),
    ("unknown-then-two-unprefixed", WARN + "models/m/': Zugriff verweigert\na': No such file or directory\nb': Permission denied\n",
     ("models/m/': Zugriff verweigert\na", "ENOENT")),                                          # the first such line
    ("newline-path-prefixed", WARN + "models/a\nwarning: b/': Permission denied\n", ("models/a", "unknown")),
    ("newline-path-unprefixed", WARN + "models/a\nwarnings b/': Permission denied\n", ("models/a\nwarnings b/", "EACCES")),
    ("prefix-inside-path", WARN + "models/a error: b/': Permission denied\n", ("models/a error: b/", "EACCES")),
    # An ignore file git cannot read: the same parse (any errno, any wording, any path git prints), the first line of
    # either kind naming the file.
    ("access-EACCES", GITIGNORE, ("models/z/.gitignore", "EACCES")),
    ("access-ELOOP", ACCESS + "models/z/.gitignore': Too many levels of symbolic links\n", ("models/z/.gitignore", "ELOOP")),
    ("access-EMFILE", ACCESS + ".gitignore': Too many open files\n", (".gitignore", "EMFILE")),
    ("access-unknown", ACCESS + ".git/info/exclude': Zugriff verweigert\n", (".git/info/exclude", "unknown")),
    ("access-absolute", ACCESS + "/h/.config/git/ignore': Permission denied\n", ("/h/.config/git/ignore", "EACCES")),
    ("access-separator", ACCESS + "models/q': x/.gitignore': Permission denied\n", ("models/q': x/.gitignore", "EACCES")),
    ("access-then-unopened", "hint: x\n" + GITIGNORE + WARN + "models/b/': Permission denied\n" + GITIGNORE.replace("z", "y"),
     ("models/z/.gitignore", "EACCES")),
    ("unopened-then-access", "hint: x\n" + WARN + "models/b/': Permission denied\n" + GITIGNORE + WARN + "models/c/': x\n",
     ("models/b/", "EACCES")),
]


# the cases whose first refusing line is an unable-to-access warning: the message's first half names a rule file and
# source is "rule-file"; "directory" for the rest, whatever the shape of file (unknown-newline, cut-line: no trailing
# "/"; unknown-then-unprefixed: a span across two lines)
RULES_FIRST = {"other-warning-then-unknown", "access-EACCES", "access-ELOOP", "access-EMFILE", "access-unknown",
               "access-absolute", "access-separator", "access-then-unopened"}


@pytest.mark.parametrize("case, err, expected", STDERR_CASES, ids=[c[0] for c in STDERR_CASES])
def test_unopenable_directory_any_errno_any_wording_refuses(repo, tmp_path, monkeypatch, case, err, expected):
    """Both file sets, details and message exactly; the wrapper's stderr reaches gitio unchanged (checked first). The
    message's first half and details.source follow the first refusing warning, not the shape of file (unknown-newline,
    cut-line: a directory whose path lost its trailing "/")."""
    _cat_after(tmp_path, monkeypatch, err)
    assert _others_stderr(repo) == err
    for fn in (gitio.model_files, gitio.layout_files):
        e = raises("PARSE_FAILED", fn, str(repo))
        source = "rule-file" if case in RULES_FIRST else "directory"
        assert (e.details, e.message) == (unlistable(*expected, source=source),
                                          message(*expected, rules=case in RULES_FIRST))


OTHER_WARNINGS = [
    ("other-warning", "warning: ignoring broken ref refs/heads/x\n"),
    ("prefix-mid-line", "hint: warning: could not open directory 'models/x/': Permission denied\n"),
    ("access-prefix-mid-line", "hint: warning: unable to access 'models/x/.gitignore': Permission denied\n"),
    # a limit, pinned: a .gitignore over 100 MiB is dropped with this warning (dir.c add_patterns), not refused
    ("large-pattern-file", "warning: ignoring excessively large pattern file: models/x/.gitignore\n"),
]


@pytest.mark.parametrize("err", [c[1] for c in OTHER_WARNINGS], ids=[c[0] for c in OTHER_WARNINGS])
def test_other_warnings_are_not_refused(repo, tmp_path, monkeypatch, err):
    """No line starts with either prefix: nothing refused, the full set. The stderr did reach gitio."""
    _cat_after(tmp_path, monkeypatch, err)
    assert _others_stderr(repo) == err and gitio._unopened(err) is None
    assert gitio.model_files(str(repo)) == FULL and gitio.layout_files(str(repo)) == []


def test_too_many_open_files_is_refused(repo, tmp_path, monkeypatch):
    """A real EMFILE: the --others listing runs under a low open-files limit (git keeps each level's directory open
    while it walks the next, 40 levels deep); an untracked file at the bottom would be left out silently. git 2.54.0
    first fails to open a level's .gitignore (its rules unread), then the next level: the first warning names the file."""
    deep = repo / "models" / "/".join(["d"] * 40)
    deep.mkdir(parents=True)
    (deep / "n.ttl").write_text("")
    _git_wrapper(tmp_path, monkeypatch, 'ulimit -n 16; exec "$GIT" "$@"')
    err = _others_stderr(repo)
    first = re.search(r"^warning: (?:could not open directory|unable to access) '(.*)': (.*)$", err, re.M)
    assert first and first[2] == "Too many open files", err  # git 2.54.0: a .gitignore, then the next level's directory
    m = gitio._unopened(err)
    assert m == (first[1], "EMFILE") and m[0].startswith("models/d/") and m[0].endswith(("/", "/.gitignore"))
    source = "rule-file" if first[0].startswith("warning: unable to access") else "directory"  # by the warning's kind
    for fn in (gitio.model_files, gitio.layout_files):
        assert _refusal(fn, repo) == (unlistable(m[0], "EMFILE", source=source),
                                      message(m[0], "EMFILE", rules=m[0].endswith("/.gitignore")))


@NOROOT
@pytest.mark.skipif(sys.platform != "linux", reason="needs a relative path near 4096 bytes (PATH_MAX 1024 elsewhere)")
def test_line_cut_at_4096_bytes_is_refused(repo):
    """A real cut line: git formats the warning into 4096 bytes (usage.c vfreportf), so for an unopenable directory
    whose path is 4075 bytes the line ends inside the path, with neither "': " nor a strerror text. Still refused: file
    is a leading part of the path, error "unknown"."""
    names = ["d" * 250] * 16 + ["e" * (4075 - len("models/") - 16 * 251 - 1)]
    rel = "models/" + "/".join(names) + "/"
    assert len(rel) == 4075
    fd = os.open(repo / "models", os.O_RDONLY | os.O_DIRECTORY)
    for n in names:  # one level at a time: the absolute path is longer than PATH_MAX
        os.mkdir(n, dir_fd=fd)
        parent, fd = fd, os.open(n, os.O_RDONLY | os.O_DIRECTORY, dir_fd=fd)
        if n != names[-1]:
            os.close(parent)
    os.close(os.open("n.ttl", os.O_WRONLY | os.O_CREAT, dir_fd=fd))  # an untracked file in the deepest directory
    os.close(fd)
    os.chmod(names[-1], 0o311, dir_fd=parent)
    try:
        err = _others_stderr(repo)
        m = gitio._unopened(err)
        es = [raises("PARSE_FAILED", fn, str(repo)).details for fn in (gitio.model_files, gitio.layout_files)]
    finally:
        os.chmod(names[-1], 0o755, dir_fd=parent)
        os.close(parent)
    line = err[err.index("warning: could not open directory '"):].split("\n", 1)[0]
    assert "': " not in line and len(line.encode()) < 4096  # the intermediate value: git cut the line
    assert m and m[1] == "unknown" and 3000 < len(m[0]) < len(rel) and rel.startswith(m[0])
    assert es == [unlistable(m[0], "unknown", source="directory")] * 2


# ---------------------------------------------------------------- ignore files git cannot read (§3.3)
# git lists without an ignore file it cannot read (wrapper.c warn_on_inaccessible: one warning, exit code 0): files it
# ignores are counted in, files it takes back with "!" are left out. Every source refuses the whole call naming the
# file as git prints it.

def _home(tmp_path, monkeypatch):
    """A fresh HOME, no XDG_CONFIG_HOME, no GIT_CONFIG_GLOBAL: the user's own git configuration is never read."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for k in ("XDG_CONFIG_HOME", "GIT_CONFIG_GLOBAL"):
        monkeypatch.delenv(k, raising=False)
    return home


def _listed(repo):
    """(untracked paths, stderr) of gitio's own --others call: the intermediate value."""
    rc, out, err = gitio.git(str(repo), "ls-files", "-z", "--others", "--exclude-standard", "--", "models/",
                             env=gitio._c_locale())
    assert rc == 0
    return {p for p in out.split("\0") if p}, err


def _rules(path, text, append=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a" if append else "w") as f:
        f.write(text)
    return path


IGN = "models/procurement/ign.ttl"
# case -> setup(repo, home, tmp_path, monkeypatch) -> (the rule file, details.file, the path it decides, ignored?)
IGNORE_FILES = {
    "models-gitignore": lambda r, h, t, m: (_rules(r / "models/procurement/.gitignore", "ign.ttl\n"),
                                            "models/procurement/.gitignore", IGN, True),
    "models-top-gitignore": lambda r, h, t, m: (_rules(r / "models/.gitignore", "ign.ttl\n"), "models/.gitignore", IGN,
                                                True),
    "root-gitignore": lambda r, h, t, m: (_rules(r / ".gitignore", "ign.ttl\n", append=True), ".gitignore", IGN, True),
    "info-exclude": lambda r, h, t, m: (_rules(r / ".git/info/exclude", "ign.ttl\n", append=True), ".git/info/exclude",
                                        IGN, True),
    "xdg-default": lambda r, h, t, m: (_rules(h / ".config/git/ignore", "ign.ttl\n"), str(h / ".config/git/ignore"), IGN,
                                       True),
    "core-excludesFile": lambda r, h, t, m: (
        m.setenv("GIT_CONFIG_GLOBAL", str(_rules(t / "gc", f"[core]\n\texcludesFile = {t / 'mine'}\n"))) or
        _rules(t / "mine", "ign.ttl\n"), str(t / "mine"), IGN, True),
    "untracked-dir-gitignore": lambda r, h, t, m: (
        _rules(r / "models/procurement/u/n.ttl", "") and _rules(r / "models/procurement/u/.gitignore", "n.ttl\n"),
        "models/procurement/u/.gitignore", "models/procurement/u/n.ttl", True),
    # left out: the rule that takes it back is lost
    "negation": lambda r, h, t, m: (
        _rules(r / ".git/info/exclude", "models/procurement/ign*.ttl\n", append=True) and
        _rules(r / "models/procurement/.gitignore", "!ign.ttl\n"), "models/procurement/.gitignore", IGN, False),
}


@NOROOT
@pytest.mark.parametrize("case", list(IGNORE_FILES))
def test_unreadable_ignore_file_refuses_both_file_sets(repo, tmp_path, monkeypatch, case):
    home = _home(tmp_path, monkeypatch)
    (repo / IGN).write_text("")
    rule, file, path, ignored = IGNORE_FILES[case](repo, home, tmp_path, monkeypatch)
    good, good_err = _listed(repo)
    assert (path in gitio.model_files(str(repo))) is not ignored and good_err == ""  # the rule is in effect
    os.chmod(rule, 0)
    try:
        bad, err = _listed(repo)
        es = [_refusal(fn, repo) for fn in (gitio.model_files, gitio.layout_files)]
    finally:
        os.chmod(rule, 0o644)
    assert err == f"warning: unable to access '{file}': Permission denied\n"
    assert (path in bad) is ignored and bad - {path} == good - {path}  # counted in (left out) only for want of the rule
    assert es == [(unlistable(file, source="rule-file"), message(file, rules=True))] * 2


def test_linked_gitignore_is_refused(repo):
    """git reads a directory's .gitignore without following a symlink (dir.c prep_exclude, PATTERN_NOFOLLOW): a linked
    one warns with ELOOP and its rules are not used. Refused like any other unreadable ignore file. Real, so root runs
    it too."""
    (repo / "rules").write_text("ign.ttl\n")
    (repo / IGN).write_text("")
    os.symlink("../../rules", repo / "models/procurement/.gitignore")
    listed, err = _listed(repo)
    assert IGN in listed  # the intermediate value: its rule is not used
    assert err == "warning: unable to access 'models/procurement/.gitignore': Too many levels of symbolic links\n"
    for fn in (gitio.model_files, gitio.layout_files):
        assert _refusal(fn, repo) == (unlistable("models/procurement/.gitignore", "ELOOP", source="rule-file"),
                                      message("models/procurement/.gitignore", "ELOOP", rules=True))


@NOROOT
def test_unreadable_sparse_checkout_file_is_refused_though_nothing_is_left_out(repo):
    """A limit, pinned: with a cone-mode sparse checkout and index.sparse git reads info/sparse-checkout while it loads
    the index (sparse-index.c is_sparse_index_allowed) and warns the same way when it cannot; the listing is complete,
    refused all the same."""
    for k, v in (("core.sparseCheckout", "true"), ("core.sparseCheckoutCone", "true"), ("index.sparse", "true")):
        git(repo, "config", k, v)
    rule = _rules(repo / ".git/info/sparse-checkout", "/*\n!/*/\n/models/\n")
    (repo / IGN).write_text("")
    os.chmod(rule, 0)
    try:
        listed, err = _listed(repo)
        es = [_refusal(fn, repo) for fn in (gitio.model_files, gitio.layout_files)]
    finally:
        os.chmod(rule, 0o644)
    assert IGN in listed and err == "warning: unable to access '.git/info/sparse-checkout': Permission denied\n"
    assert es == [(unlistable(".git/info/sparse-checkout", source="rule-file"),
                   message(".git/info/sparse-checkout", rules=True))] * 2


@NOROOT
def test_unreadable_info_exclude_of_a_linked_worktree_is_named_absolute(repo, tmp_path):
    """In a linked worktree info/exclude lies in the common git directory: git prints its absolute path."""
    w = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "--detach", str(w))
    common = git(w, "rev-parse", "--path-format=absolute", "--git-common-dir")
    rule = _rules(repo / ".git/info/exclude", "ign.ttl\n", append=True)
    os.chmod(rule, 0)
    try:
        e = raises("PARSE_FAILED", gitio.model_files, str(w))
    finally:
        os.chmod(rule, 0o644)
    assert e.details == unlistable(os.path.join(common, "info/exclude"), source="rule-file")


def _setup_not_read(case, repo, home, tmp_path, monkeypatch):
    """-> (what git skips, the intermediate value: a condition showing it is there to skip)."""
    if case == "home-missing":
        monkeypatch.setenv("HOME", str(home / "nope"))
        return lambda: not os.path.exists(os.environ["HOME"])
    if case in ("excludesFile-ENOENT", "excludesFile-ENOTDIR"):
        (tmp_path / "f").write_text("")
        target = tmp_path / ("nope" if case.endswith("ENOENT") else "f/x")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(_rules(tmp_path / "gc", f"[core]\n\texcludesFile = {target}\n")))
        return lambda: git(repo, "config", "core.excludesFile") == str(target) and not os.path.lexists(target)
    if case == "gitconfig-000":  # a limit: the core.excludesFile it sets is not used, and nothing tells
        rule = _rules(tmp_path / "mine", "ign.ttl\n")
        cfg = _rules(home / ".gitconfig", f"[core]\n\texcludesFile = {rule}\n")
        os.chmod(cfg, 0)
        return lambda: IGN in _listed(repo)[0]  # its rule is not in effect
    paths = {"ignored-dir-gitignore-000": ("models/procurement/i/", "models/procurement/i/.gitignore"),
             "outside-pathspec-gitignore-000": (None, "other/.gitignore")}
    ignore, rel = paths[case]
    if ignore:
        _rules(repo / ".git/info/exclude", ignore + "\n", append=True)
    rule = _rules(repo / rel, "x\n")
    _rules(repo / os.path.dirname(rel) / "x.ttl", "")
    os.chmod(rule, 0)
    return lambda: not os.access(rule, os.R_OK)


NOT_READ = ["home-missing", "excludesFile-ENOENT", "excludesFile-ENOTDIR",
            pytest.param("gitconfig-000", marks=NOROOT), pytest.param("ignored-dir-gitignore-000", marks=NOROOT),
            pytest.param("outside-pathspec-gitignore-000", marks=NOROOT)]


@pytest.mark.parametrize("case", NOT_READ)
def test_ignore_files_git_skips_or_does_not_read_are_not_refused(repo, tmp_path, monkeypatch, case):
    """No warning, nothing refused, the full set: a missing HOME or ignore file (ENOENT, ENOTDIR are not warned about),
    a global config git cannot read (skipped without a warning: a limit), the .gitignore of an ignored directory or of
    one outside models/ (git never walks there)."""
    home = _home(tmp_path, monkeypatch)
    (repo / IGN).write_text("")
    there = _setup_not_read(case, repo, home, tmp_path, monkeypatch)
    try:
        assert there()
        listed, err = _listed(repo)
        files, layouts = gitio.model_files(str(repo)), gitio.layout_files(str(repo))
    finally:
        for p in (home / ".gitconfig", repo / "models/procurement/i/.gitignore", repo / "other/.gitignore"):
            if os.path.lexists(p):
                os.chmod(p, 0o644)
    assert err == "" and files == sorted(FULL + [IGN]) and layouts == []


@NOROOT
@pytest.mark.parametrize("var, sub, mode, refused", [
    ("HOME", "", 0o000, True), ("HOME", "", 0o600, True), ("HOME", ".config", 0o000, True),
    ("XDG_CONFIG_HOME", "", 0o000, True), ("XDG_CONFIG_HOME", "git", 0o600, True),
    ("HOME", "", 0o311, False),  # search permission without read: git learns the file is missing (ENOENT)
], ids=["HOME-000", "HOME-0600", "dot-config-000", "XDG-000", "XDG-git-0600", "HOME-0311"])
def test_unsearchable_directory_above_the_default_global_ignore_file_is_refused(repo, tmp_path, monkeypatch, var,
                                                                                 sub, mode, refused):
    """Unlike a missing HOME (home-missing above: ENOENT, not warned about), a directory on the way to the default
    global ignore file without search permission is EACCES: git warns about that file, which need not exist, and the
    whole call is refused naming it, absolute. Setting core.excludesFile in the repository's config (~/.gitconfig
    itself cannot be read then) to a path git can reach means the default is not read: no warning, the full set."""
    home = _home(tmp_path, monkeypatch)
    top = home
    if var == "XDG_CONFIG_HOME":
        top = tmp_path / "xdg"
        top.mkdir()
        monkeypatch.setenv(var, str(top))
    d = top / sub
    d.mkdir(exist_ok=True)
    file = str(top / ("git/ignore" if var == "XDG_CONFIG_HOME" else ".config/git/ignore"))
    os.chmod(d, mode)
    try:
        err = _listed(repo)[1]
        got = [_try(fn, repo) for fn in (gitio.model_files, gitio.layout_files)]
        git(repo, "config", "core.excludesFile", str(tmp_path / "nope"))
        fixed = _listed(repo)[1], gitio.model_files(str(repo))
    finally:
        os.chmod(d, 0o755)
    if refused:
        assert err == f"warning: unable to access '{file}': Permission denied\n"
        assert got == [unlistable(file, source="rule-file")] * 2
    else:
        assert err == "" and got == [FULL, []]
    assert fixed == ("", FULL)


@NOROOT
def test_unreadable_gitignore_and_unopenable_directory_in_one_walk(repo):
    """Both warnings in one stderr, in the order git walks (directory order, not sorted): the first one names the file
    (both orders are pinned exactly with the wrapper, STDERR_CASES access-then-unopened / unopened-then-access)."""
    rule = _rules(repo / "models/procurement/.gitignore", "ign.ttl\n")
    sub = repo / "models/procurement/sub"
    _rules(sub / "n.ttl", "")
    os.chmod(rule, 0)
    os.chmod(sub, 0o311)
    try:
        err = _listed(repo)[1]
        e = raises("PARSE_FAILED", gitio.model_files, str(repo))
    finally:
        os.chmod(rule, 0o644)
        os.chmod(sub, 0o755)
    lines = err.splitlines()
    assert sorted(lines) == ["warning: could not open directory 'models/procurement/sub/': Permission denied",
                             "warning: unable to access 'models/procurement/.gitignore': Permission denied"]
    first = re.match(r"warning: ([a-z ]+) '(.*)': ", lines[0])
    assert e.details == unlistable(first[2], source={"unable to access": "rule-file",
                                                     "could not open directory": "directory"}[first[1]])


@NOROOT
def test_untracked_cache_does_not_hide_an_unopenable_directory(repo, tmp_path):
    """ls-files never uses the untracked cache (git v2.54.0: builtin/ls-files.c never sets dir.untracked, and dir.c
    validate_untracked_cache returns NULL without it), so a directory the cache holds is opened, and warned about, all
    the same. The control shows the cache filled and in effect: git status, which uses it, skips the same 000 directory
    without a warning (trace2: no opendir at all)."""
    git(repo, "config", "core.untrackedCache", "true")
    git(repo, "config", "core.trustctime", "false")  # chmod changes only the ctime: the cached directory stays valid
    git(repo, "update-index", "--untracked-cache")
    u = repo / "models/procurement/u"
    _rules(u / "n.ttl", "")
    past = time.time() - 100  # nothing racily clean: every directory older than the index git status writes
    for d, dirs, _ in os.walk(repo):
        dirs[:] = [x for x in dirs if x != ".git"]
        os.utime(d, (past, past))
    trace = tmp_path / "trace2"

    def status():
        if trace.exists():
            trace.unlink()
        p = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True,
                           env=dict(os.environ, LC_ALL="C", GIT_TRACE2_PERF=str(trace)))
        return p.stdout, p.stderr, re.findall(r"\bopendir:(\d+)", trace.read_text())

    for _ in range(5):  # filled once the run opens no directory
        if status()[2] == ["0"]:
            break
    assert b"UNTR" in (repo / ".git/index").read_bytes()
    os.chmod(u, 0)
    try:
        st = status()
        err = _listed(repo)[1]
        es = [raises("PARSE_FAILED", fn, str(repo)).details for fn in (gitio.model_files, gitio.layout_files)]
    finally:
        os.chmod(u, 0o755)
    assert st == ("?? models/procurement/u/\n", "", ["0"])  # the control: the cache hides the directory from status
    assert err == "warning: could not open directory 'models/procurement/u/': Permission denied\n"
    assert es == [unlistable("models/procurement/u/", source="directory")] * 2

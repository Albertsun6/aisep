"""工作区文件集合列不全 → 整次拒绝（docs/mcp-interface.md §3.3「工作区文件集合只有一个口径」）：models/ 下有 git 进不去的
目录，git 读不了忽略规则文件，或列出的路径判断不了在不在（lstat 报 ENOENT、ENOTDIR 以外的错），读工作区的每个入口都回 PARSE_FAILED
（details {file, reason: "unlistable", error, source}），命令行不打回溯、退出码 1、stderr 写明路径、error 与按 error 给的补救（这四种
都是 EACCES：「恢复权限后重试」；别的 error 的补救见本文件末尾两种 ELOOP 与 test_gitio.py 的 MESSAGES）。
不把已跟踪文件当作已删除，不静默漏掉未跟踪的新文件，也不给部分结果。

四种情形：
- 000-tracked：views/ 里有已跟踪的 .ttl，目录没有搜索权限（改前：这些文件被当作已删除）；
- 0311-untracked：新目录里只有未跟踪的新文件，目录有搜索、没有读权限（改前：git 只打 warning，新文件被静默漏掉）；
- 0600-layout：另一个模型目录的 views/ 里只有已提交的布局文件，目录有读、没有搜索权限（git 列得出名字，目录里
  没有未跟踪的文件，git 不找它的 .gitignore，lstat 判断不了在不在；改前：布局文件被当作不存在，gate 照常 PASS）。.ttl
  集合不受影响，只有读布局文件的入口拒绝；不读布局文件的入口与同一仓库权限全部正常时的同一调用结果逐项相同（耗时字段
  除外），落盘效果也相同。布局文件未跟踪时 git 要按这个目录的 .gitignore 判断它，读不了（EACCES），所有入口都拒绝，
  file 是 models/other/views/.gitignore（test_gitio.py 的 0600 用例）；
- gitignore-000：models/procurement/.gitignore 写着 ign.ttl、没有读权限，ign.ttl 未跟踪（git 只打 warning、不用这份
  规则；改前：本该被忽略的 ign.ttl 被算进模型）。
批准（§5.9 第 7 步脏检查）的同类用例在 test_record_approval.py。"""
import os, re, shutil, stat, subprocess, sys

import pytest

from aisep import server as S, tools as T
from conftest import ROOT, git, run_cli

pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")

M = "https://aisep.example/model/procurement/"
CONTAINERS = M + "view-procurement-platform-containers"
LAYOUT = "models/other/views/a.layout.json"


def _tracked_000(repo):
    os.chmod(repo / "models/procurement/views", 0)
    return repo / "models/procurement/views", "models/procurement/views/"


def _untracked_0311(repo):
    d = repo / "models/procurement/sub"
    d.mkdir()
    (d / "n.ttl").write_text("@prefix : <https://aisep.example/model/procurement/> .\n")
    os.chmod(d, 0o311)
    return d, "models/procurement/sub/"


def _layout_0600(repo):
    d = repo / "models/other/views"
    d.mkdir(parents=True)
    (d / "a.layout.json").write_text("not json")
    git(repo, "add", "--", LAYOUT)  # committed: git looks for no .gitignore in views/ (no untracked entry, no subdirectory)
    git(repo, "commit", "-q", "-m", "layout")
    os.chmod(d, 0o600)
    return d, LAYOUT


def _gitignore_000(repo):
    (repo / "models/procurement/ign.ttl").write_text("@prefix : <https://aisep.example/model/procurement/> .\n")
    rule = repo / "models/procurement/.gitignore"
    rule.write_text("ign.ttl\n")
    os.chmod(rule, 0)
    return rule, "models/procurement/.gitignore"


KINDS = {"000-tracked": _tracked_000, "0311-untracked": _untracked_0311, "0600-layout": _layout_0600,
         "gitignore-000": _gitignore_000}
# details.source of each kind: git could not open a directory, lstat could not tell a listed path, git could not read a
# rule file (gitio._unlistable)
SOURCE = {"000-tracked": "directory", "0311-untracked": "directory", "0600-layout": "path", "gitignore-000": "rule-file"}


TAIL = "，工作区的模型文件集合不完整，不往下算；恢复权限后重试"
# the whole message each kind is refused with (EACCES throughout; the rule file's first half differs)
MESSAGE = {"000-tracked": "models/procurement/views/ 列不出来或判断不了在不在（EACCES）" + TAIL,
           "0311-untracked": "models/procurement/sub/ 列不出来或判断不了在不在（EACCES）" + TAIL,
           "0600-layout": LAYOUT + " 列不出来或判断不了在不在（EACCES）" + TAIL,
           "gitignore-000": "models/procurement/.gitignore 这份规则文件读不了（EACCES；也可能是它所在的某级目录进不去，"
                            "它本身不一定存在），判断不了哪些文件该列" + TAIL}


@pytest.fixture(params=list(KINDS))
def broken(request, repo):
    """(kind, repo, details expected); the directory gets its permissions back afterwards."""
    d, file = KINDS[request.param](repo)
    yield request.param, repo, {"file": file, "reason": "unlistable", "error": "EACCES", "source": SOURCE[request.param]}
    os.chmod(d, 0o755)


def cfg(repo):
    return T.Config(allow_roots=(str(repo.parent),), repo=str(repo))


ADD = {"model": "procurement", "type": "am4:BusinessObject", "prefLabel": "发票", "slug": "invoice"}
# (tool, arguments, reads layout files only): the .ttl set is fine in 0600-layout, so only the last kind of entry refuses
MCP = {
    "model_check": ("model_check", {}, False),
    "model_validate": ("model_validate", {}, False),
    "model_findings": ("model_findings", {}, False),
    "model_query": ("model_query", {"sparql": "SELECT ?s WHERE { ?s ?p ?o } LIMIT 1"}, False),
    "model_query_allowPartial": ("model_query", {"sparql": "SELECT ?s WHERE { ?s ?p ?o } LIMIT 1", "allowPartial": True},
                                 False),
    "model_impact": ("model_impact", {"focus": M + "supplier"}, False),
    "model_list_views": ("model_list_views", {}, False),
    "model_diff": ("model_diff", {"head": {"worktree": "main"}}, False),
    "model_add_element_dryRun": ("model_add_element", dict(ADD, dryRun=True), False),
    "model_add_element": ("model_add_element", ADD, False),
    "model_set_labels": ("model_set_labels", {"iri": M + "supplier", "prefLabel": "供货商"}, False),
    # the other five write tools, dryRun: each reads the workspace through writer.transaction like the two above
    "model_add_relationship_dryRun": ("model_add_relationship", {"type": "am4:Assignment", "source": "procurement:supplier",
                                                                 "target": "procurement:quoteApproval", "dryRun": True}, False),
    "model_set_attributes_dryRun": ("model_set_attributes", {"iri": M + "supplier", "unset": ["skos:definition"],
                                                             "dryRun": True}, False),
    "model_remove_dryRun": ("model_remove", {"iri": M + "supplier", "dryRun": True}, False),
    "model_add_view_dryRun": ("model_add_view", {"model": "procurement", "slug": "quoteUsage", "viewpoint":
                                                 "am4vp:ApplicationUsageViewpoint", "prefLabel": "报价使用", "dryRun": True},
                              False),
    "model_update_view_members_dryRun": ("model_update_view_members", {"view": CONTAINERS, "add": [M + "supplier"],
                                                                       "dryRun": True}, False),
    # model_apply_action also reads the workspace through writer.transaction; without planDigest a destructive action
    # is PLAN_REQUIRED when the file set is fine, so the second entry shows the refusal comes first
    "model_apply_action_dryRun": ("model_apply_action", {"action": "remove-element", "params": {"iri": M + "supplier"},
                                                         "dryRun": True}, False),
    "model_apply_action": ("model_apply_action", {"action": "remove-element", "params": {"iri": M + "supplier"}}, False),
    "model_gate": ("model_gate", {}, True),
    "model_render_view": ("model_render_view", {"view": CONTAINERS}, True),
}
# the entries whose call with every permission in place writes: the formal (not dryRun) calls of the two write tools
WRITES = ("model_add_element", "model_set_labels")


def _state(repo):
    return (subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout,
            subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=all"],
                           capture_output=True, text=True).stdout)


def _effect(repo):
    """What a call left in the repo: HEAD, status, and the content of every change to a tracked file. Taken with the
    0600-layout directory searchable for the moment: git would take its committed layout file for a deleted one."""
    d = repo / os.path.dirname(LAYOUT)
    mode = stat.S_IMODE(os.stat(d).st_mode) if d.is_dir() else None
    if mode is not None:
        os.chmod(d, 0o755)
    try:
        return _state(repo), subprocess.run(["git", "-C", str(repo), "diff", "HEAD"], capture_output=True,
                                            text=True).stdout
    finally:
        if mode is not None:
            os.chmod(d, mode)


def _with_permissions(repo, run):
    """(run(), _effect before it, _effect after it) with every permission in place on the 0600-layout directory; then the
    repo is put back at the same path exactly as it was before run() (a copy taken first) and the directory loses its
    search permission again, so the call under test starts from the same state as this control call."""
    d = repo / os.path.dirname(LAYOUT)
    os.chmod(d, 0o755)
    snap = repo.parent / "snap"
    shutil.copytree(repo, snap, symlinks=True)
    before = _effect(repo)
    out = run()
    effect = _effect(repo)
    shutil.rmtree(repo)
    os.rename(snap, repo)
    os.chmod(d, 0o600)
    return out, before, effect


def _stable(sc):
    """structured_content without the fields that differ between two runs of the same call on the same repo:
    summary.seconds — wall-clock time of the call (tools._summary; model_check, model_validate, model_findings)."""
    sc = dict(sc)
    if "summary" in sc:
        sc["summary"] = {k: v for k, v in sc["summary"].items() if k != "seconds"}
    return sc


@pytest.mark.parametrize("entry", list(MCP))
def test_mcp_entry_refuses_an_unlistable_workspace(broken, entry):
    kind, repo, details = broken
    tool, args, layouts = MCP[entry]
    if kind == "0600-layout" and not layouts:  # the .ttl set is complete: this entry does not read layout files
        ok, ok_before, ok_effect = _with_permissions(repo, lambda: S.call(cfg(repo), tool, args))
        if entry in WRITES:
            assert ok_effect != ok_before  # the control call wrote am4.ttl
        else:  # reads, dryRun, PLAN_REQUIRED: the control call itself left the repo as it was
            assert ok_effect == ok_before
        assert _effect(repo) == ok_before  # both calls start from the same repo state
        r = S.call(cfg(repo), tool, args)
        assert r.is_error == ok.is_error, (r.structured_content, ok.structured_content)
        if r.is_error:
            assert r.structured_content["error"]["code"] == ok.structured_content["error"]["code"]
        assert _stable(r.structured_content) == _stable(ok.structured_content)
        assert _effect(repo) == ok_effect  # written (or not) exactly as with every permission in place
        return
    before = _state(repo)
    r = S.call(cfg(repo), tool, args)
    assert r.is_error, r.structured_content
    e = r.structured_content["error"]
    assert (e["code"], e["details"]) == ("PARSE_FAILED", details), e
    assert e["message"] == MESSAGE[kind]
    assert _state(repo) == before  # a write tool wrote nothing


def _lifecycle(repo):
    with open(os.path.join(ROOT, "docs", "lifecycle.md"), encoding="utf-8") as f:
        (repo / "docs").mkdir(exist_ok=True)
        (repo / "docs" / "lifecycle.md").write_text(f.read(), encoding="utf-8")
    p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "lifecycle.py"), "--repo", str(repo), "check"],
                       capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


CLI = {  # (run, reads layout files)
    "aisep.py gate": (lambda repo, tmp: run_cli(repo, "gate"), True),
    "aisep.py check": (lambda repo, tmp: run_cli(repo, "check"), False),
    "aisep.py validate": (lambda repo, tmp: run_cli(repo, "validate"), False),
    "aisep.py findings": (lambda repo, tmp: run_cli(repo, "findings"), False),
    "aisep.py build": (lambda repo, tmp: run_cli(repo, "build"), False),
    "aisep.py query": (lambda repo, tmp: run_cli(repo, "query", "SELECT ?s WHERE { ?s ?p ?o } LIMIT 1"), False),
    "aisep.py impact": (lambda repo, tmp: run_cli(repo, "impact", M + "supplier"), False),
    "aisep.py adm": (lambda repo, tmp: run_cli(repo, "adm", "01-vision", "--model", "procurement"), False),
    "aisep.py diagram": (lambda repo, tmp: run_cli(repo, "diagram", "--view", CONTAINERS, "-o", str(tmp / "c.svg")), True),
    "lifecycle.py check": (lambda repo, tmp: _lifecycle(repo), False),
}


def _stable_out(out):
    """stdout without the wall-clock time of the run: the trailing seconds= of the SUMMARY line of check and validate."""
    return re.sub(r"^(SUMMARY (?:check|validate) .*) seconds=\d+\.\d\d$", r"\1", out, flags=re.M)


@pytest.mark.parametrize("entry", list(CLI))
def test_cli_entry_refuses_without_a_traceback(broken, entry, tmp_path):
    kind, repo, details = broken
    run, layouts = CLI[entry]
    if kind == "0600-layout" and not layouts:  # same exit code and output as with every permission in place
        (ok_rc, ok_out, ok_err), _, ok_effect = _with_permissions(repo, lambda: run(repo, tmp_path))
        rc, out, err = run(repo, tmp_path)
        assert "Traceback" not in err, err
        assert (rc, _stable_out(out), err) == (ok_rc, _stable_out(ok_out), ok_err)
        assert _effect(repo) == ok_effect
        return
    rc, out, err = run(repo, tmp_path)
    assert "Traceback" not in err, err
    assert rc == 1, (rc, out, err)
    assert err == ("PARSE_FAILED：" if entry == "lifecycle.py check" else "") + MESSAGE[kind] + "\n", err


# Two errors other than EACCES, real (so no permissions are needed), end to end: the remedy follows details.error.
LOOP = "，工作区的模型文件集合不完整，不往下算；路径上的符号链接绕成了环，或这个 .gitignore 本身是符号链接（git 不跟随），去掉环或换成普通文件后重试"


def _linked_gitignore(repo):  # git reads a directory's .gitignore without following a symlink: ELOOP
    (repo / "rules").write_text("ign.ttl\n")
    (repo / "models/procurement/ign.ttl").write_text("@prefix : <https://aisep.example/model/procurement/> .\n")
    os.symlink("../../rules", repo / "models/procurement/.gitignore")
    return ({"file": "models/procurement/.gitignore", "reason": "unlistable", "error": "ELOOP", "source": "rule-file"},
            "models/procurement/.gitignore 这份规则文件读不了（ELOOP；也可能是它所在的某级目录进不去，它本身不一定存在），"
            "判断不了哪些文件该列" + LOOP)


def _views_loop(repo):  # views/ replaced by a link to itself: its tracked files cannot be lstat'ed (ELOOP)
    v = repo / "models/procurement/views"
    shutil.rmtree(v)
    os.symlink("views", v)
    f = "models/procurement/views/procurement-platform-containers.ttl"
    return ({"file": f, "reason": "unlistable", "error": "ELOOP", "source": "path"},
            f + " 列不出来或判断不了在不在（ELOOP）" + LOOP)


@pytest.mark.parametrize("via", ["mcp model_check", "cli aisep.py check"])
@pytest.mark.parametrize("setup", [_linked_gitignore, _views_loop], ids=["linked-gitignore", "views-loop"])
def test_eloop_reaches_mcp_and_cli_with_its_remedy(repo, setup, via):
    details, whole = setup(repo)
    if via.startswith("mcp"):
        r = S.call(cfg(repo), "model_check", {})
        assert r.is_error
        e = r.structured_content["error"]
        assert (e["code"], e["details"], e["message"]) == ("PARSE_FAILED", details, whole)
    else:
        assert run_cli(repo, "check") == (1, "", whole + "\n")


# details.source end to end (MCP model_check): which refusal it is, told by git's warning or by lstat, never by the
# shape of file. The cases a client cannot tell from file alone are here: a rule file under models/ that is no
# .gitignore (a relative core.excludesFile), and a directory whose path, cut at a newline, ends in "/.gitignore".
IGN = "models/procurement/ign.ttl"
DIRTAIL = "，工作区的模型文件集合不完整，不往下算；"


def _rule_in_effect(repo, rule, text="ign.ttl\n"):
    """Write the rule file; the intermediate value: its rule is in effect (ign.ttl left out) before it is made
    unreadable."""
    (repo / IGN).write_text("@prefix : <https://aisep.example/model/procurement/> .\n")
    rule.parent.mkdir(parents=True, exist_ok=True)
    rule.write_text(text)
    from aisep import gitio
    assert IGN not in gitio.model_files(str(repo))
    return rule


def _src_models_gitignore(repo, tmp_path, monkeypatch):
    rule = _rule_in_effect(repo, repo / "models/procurement/.gitignore")
    return rule, 0, "models/procurement/.gitignore", "EACCES", "rule-file"


def _src_global_ignore(repo, tmp_path, monkeypatch):  # the default global ignore file, outside the repo
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for k in ("XDG_CONFIG_HOME", "GIT_CONFIG_GLOBAL"):
        monkeypatch.delenv(k, raising=False)
    rule = _rule_in_effect(repo, home / ".config/git/ignore")
    return rule, 0, str(rule), "EACCES", "rule-file"


def _src_relative_excludes(repo, tmp_path, monkeypatch):  # core.excludesFile relative, under models/, no .gitignore
    git(repo, "config", "core.excludesFile", "models/rules.txt")
    rule = _rule_in_effect(repo, repo / "models/rules.txt")
    return rule, 0, "models/rules.txt", "EACCES", "rule-file"


def _src_directory(repo, tmp_path, monkeypatch):
    d, file = _untracked_0311(repo)
    os.chmod(d, 0o755)
    return d, 0o311, file, "EACCES", "directory"


def _src_path(repo, tmp_path, monkeypatch):  # tracked files only: no warning, lstat cannot tell the first one
    return (repo / "models/procurement/views", 0o600, "models/procurement/views/procurement-platform-containers.ttl",
            "EACCES", "path")


def _src_directory_cut_at_gitignore(repo, tmp_path, monkeypatch):
    """A directory named ".gitignore\\nb" under x/, without read permission, and git's strerror text unknown to Python
    (a git wrapper rewords it, as another libc would): file is cut at the newline, ending in "/.gitignore"."""
    d = repo / "models/procurement/x/.gitignore\nb"
    d.mkdir(parents=True)
    (d / "n.ttl").write_text("")
    (tmp_path / "bin").mkdir()
    wrapper = tmp_path / "bin" / "git"
    wrapper.write_text(f'#!/bin/sh\nGIT="{shutil.which("git")}"\ncase " $* " in *" --others "*)\n'
                       f'"$GIT" "$@" 2>"{tmp_path / "err"}"; rc=$?\n'
                       f'sed "s/Permission denied/Zugriff verweigert/" "{tmp_path / "err"}" >&2; exit $rc;;\nesac\n'
                       'exec "$GIT" "$@"\n')
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    return d, 0o311, "models/procurement/x/.gitignore", "unknown", "directory"


SOURCES = {"rule-file-models-gitignore": _src_models_gitignore, "rule-file-global-ignore": _src_global_ignore,
           "rule-file-relative-excludesFile": _src_relative_excludes, "directory-0311": _src_directory,
           "path-0600": _src_path, "directory-cut-at-gitignore": _src_directory_cut_at_gitignore}
# the stderr of gitio's own --others listing in each case (None: no warning, lstat refuses): the intermediate value
WARNED = {"rule-file-models-gitignore": "warning: unable to access 'models/procurement/.gitignore': Permission denied\n",
          "rule-file-global-ignore": "warning: unable to access '{home}/.config/git/ignore': Permission denied\n",
          "rule-file-relative-excludesFile": "warning: unable to access 'models/rules.txt': Permission denied\n",
          "directory-0311": "warning: could not open directory 'models/procurement/sub/': Permission denied\n",
          "path-0600": None,
          "directory-cut-at-gitignore": "warning: could not open directory 'models/procurement/x/.gitignore\nb/': "
                                        "Zugriff verweigert\n"}


@pytest.mark.parametrize("case", list(SOURCES))
def test_mcp_details_source_names_the_refusal(repo, tmp_path, monkeypatch, case):
    from aisep import gitio
    target, mode, file, error, source = SOURCES[case](repo, tmp_path, monkeypatch)
    os.chmod(target, mode)
    try:
        err = gitio.git(str(repo), "ls-files", "-z", "--others", "--exclude-standard", "--", "models/",
                        env=gitio._c_locale())[2]
        r = S.call(cfg(repo), "model_check", {})
    finally:
        os.chmod(target, 0o755 if target.is_dir() else 0o644)
    assert err == (WARNED[case] or "").replace("{home}", str(tmp_path / "home"))
    assert r.is_error
    e = r.structured_content["error"]
    assert (e["code"], e["details"]) == ("PARSE_FAILED", {"file": file, "reason": "unlistable", "error": error,
                                                          "source": source})
    half = ("这份规则文件读不了（" if source == "rule-file" else "列不出来或判断不了在不在（") + error
    assert e["message"].startswith(f"{file} {half}") and DIRTAIL in e["message"]

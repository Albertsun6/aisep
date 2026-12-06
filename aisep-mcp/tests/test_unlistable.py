"""工作区文件集合列不全 → 整次拒绝（docs/mcp-interface.md §3.3「工作区文件集合只有一个口径」）：models/ 下有 git 进不去的
目录，或列出的路径判断不了在不在（lstat 报 ENOENT、ENOTDIR 以外的错），读工作区的每个入口都回 PARSE_FAILED
（details {file, reason: "unlistable", error}），命令行不打回溯、退出码 1、stderr 写明目录与「恢复权限后重试」。
不把已跟踪文件当作已删除，不静默漏掉未跟踪的新文件，也不给部分结果。

三种情形：
- 000-tracked：views/ 里有已跟踪的 .ttl，目录没有搜索权限（改前：这些文件被当作已删除）；
- 0311-untracked：新目录里只有未跟踪的新文件，目录有搜索、没有读权限（改前：git 只打 warning，新文件被静默漏掉）；
- 0600-layout：另一个模型目录的 views/ 里只有布局文件，目录有读、没有搜索权限（git 列得出名字，lstat 判断不了在不在；
  改前：布局文件被当作不存在，gate 照常 PASS）。.ttl 集合不受影响，只有读布局文件的入口拒绝；不读布局文件的入口
  与同一仓库权限全部正常时的同一调用结果逐项相同（耗时字段除外），落盘效果也相同。
批准（§5.9 第 7 步脏检查）的同类用例在 test_record_approval.py。"""
import os, re, shutil, subprocess, sys

import pytest

from aisep import server as S, tools as T
from conftest import ROOT, run_cli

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
    os.chmod(d, 0o600)
    return d, LAYOUT


KINDS = {"000-tracked": _tracked_000, "0311-untracked": _untracked_0311, "0600-layout": _layout_0600}


@pytest.fixture(params=list(KINDS))
def broken(request, repo):
    """(kind, repo, details expected); the directory gets its permissions back afterwards."""
    d, file = KINDS[request.param](repo)
    yield request.param, repo, {"file": file, "reason": "unlistable", "error": "EACCES"}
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
    """What a call left in the repo: HEAD, status, and the content of every change to a tracked file."""
    return _state(repo), subprocess.run(["git", "-C", str(repo), "diff", "HEAD"], capture_output=True, text=True).stdout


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
    assert "恢复权限后重试" in e["message"] and details["file"] in e["message"]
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
    assert details["file"] in err and "恢复权限后重试" in err, err
    assert "列不出来或判断不了在不在（EACCES）" in err, err

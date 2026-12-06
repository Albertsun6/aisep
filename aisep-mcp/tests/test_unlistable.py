"""工作区文件集合列不全 → 整次拒绝（docs/mcp-interface.md §3.3「工作区文件集合只有一个口径」）：models/ 下有 git 进不去的
目录，或列出的路径判断不了在不在（lstat 报 ENOENT、ENOTDIR 以外的错），读工作区的每个入口都回 PARSE_FAILED
（details {file, reason: "unlistable", error}），命令行不打回溯、退出码 1、stderr 写明目录与「恢复权限后重试」。
不把已跟踪文件当作已删除，不静默漏掉未跟踪的新文件，也不给部分结果。

三种情形：
- 000-tracked：views/ 里有已跟踪的 .ttl，目录没有搜索权限（改前：这些文件被当作已删除）；
- 0311-untracked：新目录里只有未跟踪的新文件，目录有搜索、没有读权限（改前：git 只打 warning，新文件被静默漏掉）；
- 0600-layout：另一个模型目录的 views/ 里只有布局文件，目录有读、没有搜索权限（git 列得出名字，lstat 判断不了在不在；
  改前：布局文件被当作不存在，gate 照常 PASS）。.ttl 集合不受影响，只有读布局文件的入口拒绝。
批准（§5.9 第 7 步脏检查）的同类用例在 test_record_approval.py。"""
import os, subprocess, sys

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


def _state(repo):
    return (subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout,
            subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=all"],
                           capture_output=True, text=True).stdout)


@pytest.mark.parametrize("entry", list(MCP))
def test_mcp_entry_refuses_an_unlistable_workspace(broken, entry):
    kind, repo, details = broken
    tool, args, layouts = MCP[entry]
    before = _state(repo)
    r = S.call(cfg(repo), tool, args)
    if kind == "0600-layout" and not layouts:  # the .ttl set is complete: this entry does not read layout files
        assert not r.is_error or r.structured_content["error"]["code"] != "PARSE_FAILED", r.structured_content
        return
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


@pytest.mark.parametrize("entry", list(CLI))
def test_cli_entry_refuses_without_a_traceback(broken, entry, tmp_path):
    kind, repo, details = broken
    run, layouts = CLI[entry]
    rc, out, err = run(repo, tmp_path)
    assert "Traceback" not in err, err
    if kind == "0600-layout" and not layouts:
        assert "unlistable" not in err and "恢复权限后重试" not in err, err
        return
    assert rc == 1, (rc, out, err)
    assert details["file"] in err and "恢复权限后重试" in err, err
    assert "列不出来或判断不了在不在（EACCES）" in err, err

"""同一个 Ctx 的两次 shape_hits 共用一个无网络子进程（querybox.Session）：隔离、两轮次序、收尾、与一次性子进程结果一致。"""
import os
import re
import signal
import subprocess
import sys

import pyoxigraph as ox
import pytest

from aisep import core, querybox, writer
from aisep import tools as T
from aisep.errors import AisepError
from conftest import commit_all
from test_l4b_entry_validation import cfg, listener
from test_module_sparql_no_network import SELECT, SHAPES, _plant
from test_query_no_network import _spy_popen

pytestmark = pytest.mark.skipif(sys.platform not in querybox._KILLED_BY, reason="只在 Linux 与 macOS 上有无网络子进程")


@pytest.fixture
def children(monkeypatch):
    """本测试起过的查询子进程（Popen 对象），收尾断言一个都没剩（已被 wait 过）。"""
    procs, real = [], subprocess.Popen

    class Spy(real):
        def __init__(self, args, *a, **kw):
            super().__init__(args, *a, **kw)
            if list(args[:3]) == [sys.executable, "-I", querybox.__file__]:
                procs.append(self)
    monkeypatch.setattr(querybox.subprocess, "Popen", Spy)
    yield procs
    assert procs
    _all_gone(procs)


def _all_gone(procs):
    assert all(p.returncode is not None for p in procs), "留下了没收尾的查询子进程"
    for p in procs:
        with pytest.raises(ProcessLookupError):
            os.kill(p.pid, 0)
        assert all(f is None or f.closed for f in (p.stdin, p.stdout, p.stderr))


def _ws_ctx(repo, session=None):
    return writer.Workspace(str(repo)).ctx(session=session)


def _result(ctx):
    core.run_check(ctx)
    return sorted(ctx.problems), sorted(map(repr, ctx.instances)), sorted(map(str, ctx.built))


BLANK_REC = '''
[] a aisep:ApprovalRecord ; arch:inModel <https://aisep.example/model/procurement/> ; skos:prefLabel "空白节点记录"@zh .
'''


def _add_violations(repo):
    """批准形状与其它形状各有命中，批准记录的焦点是空白节点（绑定要与父进程的图对得上）。"""
    d = repo / "models" / "procurement" / "governance"
    d.mkdir(exist_ok=True)
    (d / "blank.ttl").write_text("".join(f"@prefix {k}: <{v}> .\n" for k, v in core.NS.items()) + BLANK_REC, encoding="utf-8")


def test_two_rounds_one_child_same_result(repo, children):
    _add_violations(repo)
    once = _result(_ws_ctx(repo))
    assert len(children) == 2
    with querybox.Session() as s:
        both = _result(_ws_ctx(repo, s))
        assert s.done and len(children) == 3  # 第二轮（最后一轮）一完就收尾，不等离开 with
        _all_gone(children)
    assert both == once and any("AISEP" in p[2] for p in both[0])


def test_second_round_sees_built_triples_and_comes_after_the_derivation(repo, children, monkeypatch):
    """第一轮只有批准形状的查询；第二轮发出时批准状态已推导完，且带上构建三元组（合到同一张图里，空白节点标签相连）。"""
    rounds, real = [], querybox.Session.run

    def spy(self, store, queries, prefixes, added=(), last=False):
        rounds.append((len(queries), len(added), last, len(store)))
        return real(self, store, queries, prefixes, added, last)
    monkeypatch.setattr(querybox.Session, "run", spy)
    with querybox.Session() as s:
        ctx = _ws_ctx(repo, s)
        assert [r[2] for r in rounds] == [False] and ctx._approval_problems is not None
        core.run_check(ctx)
    n_app = sum(shp == core.APPROVAL_SHAPE for shp, *_ in core.sparql_constraints(str(repo / SHAPES)))
    (q1, a1, _, n1), (q2, a2, last, n2) = rounds
    assert 0 < n_app == q1 < q2 and last and a1 == 0 and a2 == len(ctx.built_quads) > 0 and n2 == n1 + a2


def test_rounds_join_on_blank_nodes(children):
    EX = "http://e.x/"
    st, b = ox.Store(), ox.BlankNode()
    st.add(ox.Quad(b, ox.NamedNode(EX + "p"), ox.Literal("1")))
    q = f"SELECT ?s WHERE {{ ?s <{EX}p> ?x ; <{EX}q> ?y }}"
    with querybox.Session() as s:
        assert s.run(st, [q], {})[0]["rows"] == []
        added = [ox.Quad(b, ox.NamedNode(EX + "q"), ox.Literal("2"), ox.NamedNode(EX + "g"))]
        st.extend(added)
        assert s.run(st, [q], {}, added=added, last=True)[0]["rows"] == [{"s": {"type": "bnode", "value": b.value}}]
    with querybox.Session() as s:  # 两轮之间父进程的图另有变化：报错，不拿旧图的结果
        s.run(st, [q], {})
        st.add(ox.Quad(b, ox.NamedNode(EX + "r"), ox.Literal("3")))
        with pytest.raises(RuntimeError):
            s.run(st, [q], {}, last=True)
        assert s.done


def test_entries_start_one_child_per_check(repo, children):
    T.model_check(cfg(repo))
    assert len(children) == 1
    T.model_gate(cfg(repo))
    assert len(children) == 2
    T.model_findings(cfg(repo))
    assert len(children) == 3
    T.model_impact(cfg(repo), "procurement:supplier")
    assert len(children) == 4
    with T.loaded(cfg(repo)) as _:  # 不跑 run_check 的入口不起会话
        assert len(children) == 5
        _all_gone(children)


def test_write_starts_one_child_for_base_and_one_for_candidate(repo, children):
    """一次写事务：base 与 cand 各一个会话，共 2 个子进程（不走会话是 4 个）。"""
    from aisep import write_tools as W
    r = W.model_set_labels(cfg(repo), "procurement:supplier", prefLabel="供应商甲", dryRun=True)
    assert r["changed"] is True and len(children) == 2  # 前提：真走到了候选检查，不是提前返回


def test_action_starts_one_child_per_check(repo, children, monkeypatch):
    """两步动作 dryRun：base、第一步之后的中间结果、cand 各一个会话，共 3 个子进程（不走会话是 6 个；守卫的一次性子进程不算）。"""
    from aisep import actions
    started, real = [], querybox.Session._start
    monkeypatch.setattr(querybox.Session, "_start", lambda self: (started.append(self), real(self)))
    r = actions.model_apply_action(cfg(repo), "register-acceptance-criterion",
                                   {"requirement": "https://aisep.example/model/procurement/reqTwoLevelApproval",
                                    "prefLabel": "探针验收标准", "slug": "acProbe", "gherkin": "Given a"}, dryRun=True)
    assert r["changed"] is True and [s["changed"] for s in r["steps"]] == [True, True]  # 前提：中间检查真跑了
    assert len(started) == 3


def test_no_child_left_when_l1_never_runs(repo, children):
    """要了会话却没跑到 l1（例如 L0 失败）：离开 with 就收掉，不靠垃圾回收。"""
    with T.loaded(cfg(repo), check=True) as (ctx, _):
        assert children[0].poll() is None  # 前提：第一轮之后子进程确实还在
    assert ctx.session.done
    _all_gone(children)
    core.run_check(ctx)  # 会话已收：回落一次性子进程
    assert len(children) == 2


@pytest.mark.parametrize("exc", [ValueError, KeyboardInterrupt])
def test_no_child_left_after_an_exception(repo, children, exc):
    with pytest.raises(exc):
        with writer.Workspace(str(repo)).check_ctx():
            assert children[0].poll() is None
            raise exc()
    _all_gone(children)


def test_no_child_left_when_the_context_fails_to_build(repo, children, monkeypatch):
    def boom(self):
        raise ValueError("after the first round")
    monkeypatch.setattr(core.Ctx, "derive_approval_state", lambda self, *a: (self.approval_problems(), boom(self)))
    with pytest.raises(ValueError, match="after the first round"):
        with writer.Workspace(str(repo)).check_ctx():
            pass
    assert len(children) == 1


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL, signal.SIGSYS])
def test_child_killed_between_rounds_is_not_an_empty_result(repo, children, sig):
    with T.loaded(cfg(repo), check=True) as (ctx, _):
        os.kill(children[0].pid, sig)
        children[0].wait(30)
        with pytest.raises((AisepError, RuntimeError)) as ei:
            core.run_check(ctx)
    if sig == querybox._KILLED_BY[sys.platform]:
        assert ei.value.code == "QUERY_NOT_READONLY"
    else:
        assert "异常退出" in str(ei.value)


FAKE = "import sys, json; sys.stdin.buffer.readline(); "


@pytest.mark.parametrize("code, why", [
    ("pass", "没有给出结果"),
    (FAKE + "sys.stdout.write('{\"result\"')", "没有给出结果"),
    (FAKE + "import os; sys.stdin.buffer.read(); print(json.dumps({'result': []}), flush=True); os._exit(7)", "异常退出（7）"),
])
def test_last_round_needs_a_whole_answer_and_a_normal_exit(monkeypatch, code, why):
    """最后一轮：没有答复、只有半行、答复完整但退出码不为 0，都报错，不当成结果。"""
    _spy_popen(monkeypatch, lambda n: code)
    with pytest.raises(RuntimeError, match=re.escape(why)):
        querybox.run_batch(ox.Store(), ["ASK {}"], {})


def test_a_failing_query_ends_the_session(children):
    with querybox.Session() as s:
        with pytest.raises(SyntaxError):
            s.run(ox.Store(), ["SELECT * WHERE {"], {})
        assert s.done
        _all_gone(children)
        with pytest.raises(RuntimeError):
            s.run(ox.Store(), ["ASK {}"], {})


def test_total_time_limit_covers_every_round(children):
    slow = "SELECT (COUNT(*) AS ?n) WHERE { ?a ?b ?c . ?d ?e ?f . ?g ?h ?i . ?j ?k ?l . ?m ?o ?p }"
    st = ox.Store()
    st.extend(ox.Quad(ox.NamedNode(f"http://e.x/{i}"), ox.NamedNode("http://e.x/p"), ox.Literal(str(i))) for i in range(300))
    with querybox.Session(timeout_s=3) as s:
        assert s.run(st, ["ASK { ?s ?p ?o }"], {})[0]["value"] is True
        with pytest.raises(querybox.Timeout):
            s.run(st, [slow], {}, last=True)
    _all_gone(children)
    with pytest.raises(querybox.Timeout):
        querybox.run_batch(st, [slow], {}, timeout_s=1)


def test_child_stderr_does_not_block_the_answer(monkeypatch):
    """子进程往 stderr 写满管道缓冲区也不互相等死。"""
    code = FAKE + ("sys.stdin.buffer.read(); sys.stderr.write('x' * 1000000); sys.stderr.flush(); "
                   "print(json.dumps({'result': []}), flush=True)")
    _spy_popen(monkeypatch, lambda n: code)
    assert querybox.run_batch(ox.Store(), [], {}, timeout_s=60) == []


@pytest.mark.parametrize("name", sorted(SELECT))
@pytest.mark.parametrize("where", ["第一轮", "第二轮"])
def test_service_in_either_round_is_killed_without_connecting(children, name, where):
    st = ox.Store()
    with listener() as (port, hits), querybox.Session() as s:
        bad = re.sub(r"\$this\b", "?this", SELECT[name].replace("{port}", str(port)))
        if where == "第二轮":
            s.run(st, ["ASK {}"], {})
        with pytest.raises(querybox.NetworkAttempt):
            s.run(st, [bad], {}, last=where == "第二轮")
        _all_gone(children)
    assert not hits and len(children) == 1


@pytest.mark.parametrize("name", sorted(SELECT))
def test_write_with_service_constraint_fails_without_connecting(repo, children, name):
    from aisep import write_tools as W
    with listener() as (port, hits):
        _plant(repo, name, port)
        before = {f: f.read_bytes() for f in (repo / "models").rglob("*.ttl")}
        with pytest.raises(AisepError) as ei:
            W.model_set_labels(cfg(repo), "procurement:supplier", prefLabel="供应商甲")
    assert ei.value.code == "QUERY_NOT_READONLY", ei.value.to_dict()
    assert not hits and before == {f: f.read_bytes() for f in (repo / "models").rglob("*.ttl")}


def test_session_child_fails_closed_when_confinement_is_unavailable(monkeypatch):
    """会话的子进程建立不了限制：不读第一轮就退出，Unavailable。"""
    code = f"import runpy, sys; sys.platform = 'sunos'; runpy.run_path({querybox.__file__!r}, run_name='__main__')"
    with listener() as (port, hits):
        _spy_popen(monkeypatch, lambda n: code)
        with querybox.Session() as s, pytest.raises(querybox.Unavailable):
            s.run(ox.Store(), [f"SELECT * WHERE {{ SERVICE <http://127.0.0.1:{port}/q> {{ ?a ?b ?c }} }}"], {})
    assert not hits

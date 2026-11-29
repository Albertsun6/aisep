"""gate.yml 的 no-network-x86 job 不能漏列断网隔离用例：测试分片跑在 arm 上，querybox.py 的 x86_64 seccomp 规则只有那个 job
碰得到，而它的清单是手写的。这里按机制（不按文件名）扫全部 pytest 文件：凡提到断网子进程或 SERVICE 的文件，要么整文件在清单里，
要么命中的每个顶层定义都按用例名在清单里，要么登记在 EXCEPTIONS 里并写明理由。反方向（清单里的名字已不存在）由 pytest 自己报错。
只调 model_query 等、没提到这些词的用例查不到：那是顺带走子进程，不是断言隔离。"""
import ast, glob, os, re

from conftest import ROOT

TESTS = os.path.join(ROOT, "aisep-mcp", "tests")
MECHANISM = re.compile(r"querybox|NetworkAttempt|SERVICE|no_network|seccomp|SIGSYS|sandbox_init|_confine")
# 路径相对 aisep-mcp/tests；整文件写「文件」，单个顶层定义写「文件::名字」
EXCEPTIONS = {
    "test_actions_invariants.py": "只静态扫 actions.py 的源码，不起子进程，与架构无关",
    "test_actions.py::BAD_DEFS": "坏定义的数据表；带 SERVICE 的那一项已按 test_bad_definition_is_isolated[guard-service] 点名",
}


def job_list(yml):
    """no-network-x86 命令行里的 (文件, 用例名或 None)，参数化后缀 [..] 不计。"""
    job = re.search(r"^  no-network-x86:\n((?:    .*\n|\n)+)", yml, re.M).group(1)
    code = "\n".join(l for l in job.splitlines() if not l.lstrip().startswith("#"))
    return {(f, n or None) for f, n in re.findall(r"([\w./-]*\btest_\w+\.py)(?:::(\w+))?", code)}


def hits(src):
    """源码里命中 MECHANISM 的顶层定义：函数、类或赋值的名字；其余顶层语句（如 import）记「第 N 行」。"""
    if not MECHANISM.search(src):
        return []
    lines, out = src.splitlines(), []
    for node in ast.parse(src).body:
        first = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
        if MECHANISM.search("\n".join(lines[first - 1:node.end_lineno])):
            target = getattr(node, "target", None) or (getattr(node, "targets", None) or [None])[0]
            out.append(getattr(node, "name", None) or getattr(target, "id", None) or f"第 {node.lineno} 行")
    return out


def unlisted(sources, listed, exceptions):
    """sources: {相对路径: 源码} -> 既没列进 job、也没登记例外的「文件::定义」。"""
    return [f"{f}::{n}" for f, src in sorted(sources.items()) if (f, None) not in listed and f not in exceptions
            for n in hits(src) if (f, n) not in listed and f"{f}::{n}" not in exceptions]


def sources():
    files = glob.glob(os.path.join(TESTS, "test_*.py")) + glob.glob(os.path.join(ROOT, "tests", "acceptance", "test_*.py"))
    return {os.path.relpath(f, TESTS): open(f, encoding="utf-8").read() for f in files
            if os.path.abspath(f) != os.path.abspath(__file__)}


def test_every_isolation_test_runs_on_x86():
    with open(os.path.join(ROOT, ".github", "workflows", "gate.yml"), encoding="utf-8") as f:
        listed = job_list(f.read())
    src = sources()
    assert len(src) > 50 and len(listed) > 5, (len(src), len(listed))
    missing = unlisted(src, listed, EXCEPTIONS)
    assert not missing, ("断网隔离用例没列进 gate.yml 的 no-network-x86：加进那里的命令行，"
                         f"确实与架构无关的登记到本文件的 EXCEPTIONS 并写理由：{missing}")
    found = {f"{f}::{n}" for f, text in src.items() for n in hits(text)}
    stale = [e for e in EXCEPTIONS if not any(x == e or x.startswith(e + "::") for x in found)]
    assert not stale, f"EXCEPTIONS 里已不需要的条目：{stale}"


def test_the_guard_reports_unlisted_tests():
    """守门自身的正对照：新文件、已点名文件里的新用例、模块级常量都要报出来；整文件列入、点名、注释里的名字按预期。"""
    yml = ("  no-network-x86:\n    runs-on: ubuntu-latest\n    steps:\n      - run: |\n          python -m pytest -q \\\n"
           "            test_whole.py \"test_part.py::test_a[x]\"\n          # test_commented.py\n\n  # 说明\n  pytest:\n"
           "    steps:\n      - run: pytest test_other.py\n")
    listed = job_list(yml)
    assert listed == {("test_whole.py", None), ("test_part.py", "test_a")}
    src = {"test_whole.py": "from aisep import querybox\n",
           "test_part.py": "def test_a():\n    'SERVICE'\ndef test_b():\n    'NetworkAttempt'\ndef test_c():\n    pass\n",
           "test_new.py": "from aisep import querybox\nQ = 'SERVICE'\n@mark('SERVICE')\ndef test_d():\n    pass\n",
           "test_clean.py": "def test_e():\n    'service'\n"}
    assert unlisted(src, listed, {}) == ["test_new.py::第 1 行", "test_new.py::Q", "test_new.py::test_d", "test_part.py::test_b"]
    assert unlisted(src, listed, {"test_new.py": "x", "test_part.py::test_b": "x"}) == []

"""gate.yml 的 no-network-x86 job 不能漏列断网隔离用例：测试分片跑在 arm 上，querybox.py 的 x86_64 seccomp 规则只有那个 job
碰得到，而它的清单是手写的。这里按机制（不按文件名）扫全部 pytest 文件：凡提到断网子进程或 SERVICE 的文件，要么整文件在清单里，
要么命中的每个顶层定义都按用例名在清单里，要么登记在 EXCEPTIONS 里并写明理由。反方向（清单里的名字已不存在）由 pytest 自己报错。
限度：只认这些词。源码里没有它们、经 model_query 等间接断言隔离的新用例查不到；已知的这类用例写在 REQUIRED 里，从清单删掉会红。"""
import ast, glob, os, re

from conftest import ROOT

TESTS = os.path.join(ROOT, "aisep-mcp", "tests")
MECHANISM = re.compile(r"querybox|NetworkAttempt|SERVICE|no_network|seccomp|SIGSYS|sandbox_init|_confine"
                       r"|(?i:\bservice\s+silent\b|\bservice\s*[<?:{#])")  # SPARQL 关键字不分大小写
# 路径相对 aisep-mcp/tests；整文件写「文件」，单个顶层定义写「文件::名字」
EXCEPTIONS = {
    "test_actions_invariants.py": "只静态扫 actions.py 的源码，不起子进程，与架构无关",
    "test_actions.py::BAD_DEFS": "坏定义的数据表；带 SERVICE 的那一项已按 test_bad_definition_is_isolated[guard-service] 点名（REQUIRED 核对）",
}
# 断言隔离或紧邻其机制、但自身源码里没有上面的词，按机制查不到的用例：必须逐字（含参数）点名
REQUIRED = {
    "test_readtools.py::test_T29_limit_kinds_timeout",
    "test_readtools.py::test_T29_parse_failed_and_allow_partial",
    "test_actions.py::test_bad_definition_is_isolated[guard-service]",
    "test_actions.py::test_B8_guard_meaning_survives_hostile_iri",
    "test_actions.py::test_B8_literal_bound_guard_cannot_be_injected",
    "test_actions.py::test_slow_guard_times_out_without_writing",
}


def job_code(yml):
    """no-network-x86 job 的文本，去掉注释行。"""
    job = re.search(r"^  no-network-x86:\n((?:    .*\n|\n)+)", yml, re.M).group(1)
    return "\n".join(l for l in job.splitlines() if not l.lstrip().startswith("#"))


def job_list(yml):
    """no-network-x86 命令行里的 (文件, 用例名或 None)，参数化后缀 [..] 不计。"""
    return {(f, n or None) for f, n in re.findall(r"([\w./-]*\btest_\w+\.py)(?:::(\w+))?", job_code(yml))}


def dropped(yml, required):
    """required 里没逐字出现在 job 命令行（也没整文件列入）的条目。"""
    words = {w.strip("\"'") for w in job_code(yml).split()}
    return sorted(r for r in required if r not in words and r.split("::")[0] not in words)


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
        yml = f.read()
    listed, src = job_list(yml), sources()
    assert len(src) > 50 and len(listed) > 5, (len(src), len(listed))
    missing = unlisted(src, listed, EXCEPTIONS)
    assert not missing, ("断网隔离用例没列进 gate.yml 的 no-network-x86：加进那里的命令行，"
                         f"确实与架构无关的登记到本文件的 EXCEPTIONS 并写理由：{missing}")
    gone = dropped(yml, REQUIRED)
    assert not gone, f"gate.yml 的 no-network-x86 少了必列用例：{gone}"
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
           "test_lower.py": "def test_f():\n    'select * { service <http://x/> {} }'\ndef test_g():\n    'service silent x:y {}'\n",
           "test_clean.py": "def test_e():\n    'service', 'am4:Service ;'\n"}
    assert unlisted(src, listed, {}) == ["test_lower.py::test_f", "test_lower.py::test_g", "test_new.py::第 1 行", "test_new.py::Q",
                                         "test_new.py::test_d", "test_part.py::test_b"]
    assert unlisted(src, listed, {"test_new.py": "x", "test_lower.py": "x", "test_part.py::test_b": "x"}) == []
    # 必列：参数不同、只在注释里、名字更短都算缺；整文件列入算有
    assert dropped(yml, {"test_part.py::test_a[x]", "test_whole.py::test_z"}) == []
    assert dropped(yml, {"test_part.py::test_a[y]", "test_part.py::test_a", "test_commented.py::test_a"}) == [
        "test_commented.py::test_a", "test_part.py::test_a", "test_part.py::test_a[y]"]

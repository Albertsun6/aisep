"""gate.yml 的 no-network-x86 job 不能漏列断网隔离用例：测试分片跑在 arm 上，querybox.py 的 x86_64 seccomp 规则只有那个 job
碰得到，而它的清单是手写的。这里按机制（不按文件名）扫全部 pytest 文件：凡提到断网子进程或 SERVICE 的文件，要么整文件在清单里，
要么命中的每个顶层定义都按用例名在清单里，要么登记在 EXCEPTIONS 里并写明理由。反方向（清单里的名字已不存在）由 pytest 自己报错。
限度：只认这些词（SPARQL 写成 service ex:p {}、或字符串里用转义换行隔开的小写 service 也不认）。源码里没有它们、经 model_query 等间接断言
隔离的新用例查不到；已知的这类用例写在 REQUIRED 里，从清单删掉会红。
另核对这个 job 真能起作用（weakened）：命令只是 pytest 加清单、没有 continue-on-error 等键、汇总 job `pytest` 要它 success（末步整步核对）。
限度：两个 job 都不核对末步之前的步骤（装依赖等）；不核对 on:、concurrency 等工作流级的键（只查 env、defaults）、同名 job 写两遍、conftest.py、pytest.ini 与用例自身的 skip，
也不核对 tools/check_shards.py。"""
import ast, glob, os, re

from conftest import ROOT

TESTS = os.path.join(ROOT, "aisep-mcp", "tests")
MECHANISM = re.compile(r"querybox|NetworkAttempt|SERVICE|no_network|seccomp|SIGSYS|sandbox_init|_confine"
                       r"|(?i:\bservice\s+silent\b|\bservice\s*[<?$:{#])")  # SPARQL 关键字不分大小写
# 路径相对 aisep-mcp/tests；整文件写「文件」，单个顶层定义写「文件::名字」
EXCEPTIONS = {
    "test_actions_invariants.py": "只静态扫 actions.py 的源码，不起子进程，与架构无关",
    "test_actions.py::BAD_DEFS": "坏定义的数据表；带 SERVICE 的那一项已按 test_bad_definition_is_isolated[guard-service] 点名（REQUIRED 核对）",
}
# 断言隔离或紧邻其机制、但自身源码里没有上面的词，按机制查不到的用例：必须逐字（含参数）点名，或整文件列入
REQUIRED = {
    "test_readtools.py::test_T29_limit_kinds_timeout",
    "test_readtools.py::test_T29_parse_failed_and_allow_partial",
    "test_actions.py::test_bad_definition_is_isolated[guard-service]",
    "test_actions.py::test_B8_guard_meaning_survives_hostile_iri",
    "test_actions.py::test_B8_literal_bound_guard_cannot_be_injected",
    "test_actions.py::test_slow_guard_times_out_without_writing",
}


def job_code(yml, name="no-network-x86"):
    """一个 job 的文本，去掉注释行。"""
    job = re.search(rf"^  {name}:\n((?:    .*\n|\n)+)", yml, re.M).group(1)
    return "\n".join(l for l in job.splitlines() if not l.lstrip().startswith("#"))


def job_list(yml):
    """no-network-x86 命令行里的 (文件, 用例名或 None)，参数化后缀 [..] 不计。"""
    return {(f, n or None) for f, n in re.findall(r"([\w./-]*\btest_\w+\.py)(?:::(\w+))?", job_code(yml))}


def dropped(yml, required):
    """required 里没逐字出现在 job 命令行（也没整文件列入）的条目。"""
    words = {w.strip("\"'") for w in job_code(yml).split()}
    return sorted(r for r in required if r not in words and r.split("::")[0] not in words)


TOTAL_HEAD = """\
          echo "fixtures=$FIXTURES pytest-shard=$SHARDS no-network-x86=$X86"
          ok=0; python3 tools/check_shards.py 5 manifests || ok=$?
"""  # 汇总末步 run 的前两行：前面多一行赋值、exit、trap 或重定义 test 都能让末行白判，所以逐字固定


def weakened(yml):
    """no-network-x86 或汇总 job 被改得挡不住失败的地方（按行文本核对，写法换样也算，要同步改这里）。"""
    def keys(code, indent):
        return re.findall(rf"^ {{{indent - 2}}}(?:-\s+|  )(\S[^:\n]*?)\s*(?::|$)", code, re.M)
    out, x86, total = [], job_code(yml).rstrip() + "\n", job_code(yml, "pytest").rstrip()
    if "PYTEST_ADDOPTS" in yml or re.search(r"^[\"']?(?:env|defaults)\b", yml, re.M):
        out.append("工作流级 env / defaults 或 PYTEST_ADDOPTS")
    if keys(x86, 4) != ["runs-on", "timeout-minutes", "steps"]:
        out.append("no-network-x86 多了会改变结果的键")
    if "    runs-on: ubuntu-latest\n" not in x86:
        out.append("no-network-x86 的 runs-on")
    # 最后一步只有 run 一个键（多了 if、continue-on-error、shell 这里就匹配不上）
    run = re.search(r"^      - run: \|\n((?: {10}.*\n)+)\Z", x86, re.M)
    cmds = [c.strip() for c in re.sub(r"\\\n\s*", "", run.group(1)).splitlines()] if run else []
    if cmds[:-1] != ['test "$(uname -m)" = x86_64', "cd aisep-mcp/tests"] or not re.fullmatch(
            r"python -m pytest(?: -q| -n \w+| -p no:cacheprovider| --durations=\d+)*"
            r"(?: \"?test_\w+\.py(?:::\w+(?:\[[\w-]+\])?)?\"?)+", cmds[-1]):
        out.append("no-network-x86 的命令不只是 pytest 加清单")
    needs = re.search(r"^    needs: \[(.*)\]$", total, re.M)
    if not needs or "no-network-x86" not in needs.group(1).split(", "):
        out.append("pytest 的 needs 里没有 no-network-x86")
    if "    if: ${{ !cancelled() }}\n" not in total or keys(total, 4) != ["if", "needs", "runs-on", "timeout-minutes", "steps"]:
        out.append("pytest 的 if 或 job 级的键")
    # 末步整步核对：env 只取 needs 结果且不重名，run 的前两行逐字固定，最后一行只是用 && 连起来的 test
    step = re.search(r"^      - env:\n((?: {10}\w+: \$\{\{ needs\.[\w-]+\.result \}\}\n)+)        run: \|\n" + re.escape(TOTAL_HEAD)
                     + r' {10}(test "\$\w+" = \w+(?: && test "\$\w+" = \w+)*)\Z', total, re.M)
    names = re.findall(r"^ +(\w+):", step.group(1), re.M) if step else []
    if not step or len(names) != len(set(names)) or "          X86: ${{ needs.no-network-x86.result }}\n" not in step.group(1) \
            or 'test "$X86" = success' not in step.group(2).split(" && "):
        out.append("pytest 最后一步不判 no-network-x86 是否 success")
    return out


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


def gate_yml():
    with open(os.path.join(ROOT, ".github", "workflows", "gate.yml"), encoding="utf-8") as f:
        return f.read()


def test_every_isolation_test_runs_on_x86():
    yml = gate_yml()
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
           "test_var.py": "def test_h():\n    'select * { service $s { ?x ?y ?z } }'\n",
           "test_clean.py": "def test_e():\n    'service', 'am4:Service ;'\n"}
    assert unlisted(src, listed, {}) == ["test_lower.py::test_f", "test_lower.py::test_g", "test_new.py::第 1 行", "test_new.py::Q",
                                         "test_new.py::test_d", "test_part.py::test_b", "test_var.py::test_h"]
    assert unlisted(src, listed, {"test_new.py": "x", "test_lower.py": "x", "test_var.py": "x", "test_part.py::test_b": "x"}) == []
    # 必列：参数不同、只在注释里、名字更短都算缺；整文件列入算有
    assert dropped(yml, {"test_part.py::test_a[x]", "test_whole.py::test_z"}) == []
    assert dropped(yml, {"test_part.py::test_a[y]", "test_part.py::test_a", "test_commented.py::test_a"}) == [
        "test_commented.py::test_a", "test_part.py::test_a", "test_part.py::test_a[y]"]


TAIL = "test_actions.py::test_slow_guard_times_out_without_writing\n"  # 清单最后一条，也是命令的结尾
DURATIONS = "--durations=15 \\\n            test_query_no_network.py"
ECHO = "          echo \"fixtures="
STEP = "      - run: |\n          test \"$(uname -m)\" = x86_64\n"
BYPASSES = {  # 名字: (原文, 改成)
    "|| true": (TAIL, TAIL[:-1] + " || true\n"),
    "; true": (TAIL, TAIL[:-1] + "; true\n"),
    "管道": (TAIL, TAIL[:-1] + " | tee log\n"),
    "后面再加一条命令": (TAIL, TAIL + "          true\n"),
    "后面再加一步": (TAIL, TAIL + "      - run: true\n"),
    "--deselect": (TAIL, TAIL[:-1] + " --deselect test_query_no_network.py\n"),
    "-k": (DURATIONS, "-k readtools " + DURATIONS),
    "--co": (DURATIONS, "--co " + DURATIONS),
    "换成 echo": ("python -m pytest -q -n auto -p no:cacheprovider " + DURATIONS, "echo " + DURATIONS),
    "set +e": (STEP, STEP.replace("          test", "          set +e\n          test")),
    "去掉架构检查": (STEP, "      - run: |\n"),
    "换机型": ("  no-network-x86:\n    runs-on: ubuntu-latest", "  no-network-x86:\n    runs-on: ubuntu-26.04-arm"),
    "job 级 continue-on-error": ("  no-network-x86:\n", "  no-network-x86:\n    continue-on-error: true\n"),
    "带引号的 continue-on-error": ("  no-network-x86:\n", "  no-network-x86:\n    \"continue-on-error\" : true\n"),
    "job 级 if": ("  no-network-x86:\n", "  no-network-x86:\n    if: false\n"),
    "步骤 continue-on-error": (STEP, STEP.replace("run: |", "continue-on-error: true\n        run: |")),
    "步骤 if": (STEP, STEP.replace("run: |", "if: false\n        run: |")),
    "步骤末尾的 continue-on-error": (TAIL, TAIL + "        continue-on-error: true\n"),
    "PYTEST_ADDOPTS": (STEP, "      - run: echo PYTEST_ADDOPTS=--co >> $GITHUB_ENV\n" + STEP),
    "工作流级 defaults": ("\njobs:\n", "\ndefaults: {run: {shell: \"bash -c 'bash {0} || true'\"}}\njobs:\n"),
    "needs 去掉它": ("needs: [fixtures, pytest-shard, no-network-x86]", "needs: [fixtures, pytest-shard]"),
    "汇总不判它": (' && test "$X86" = success', ""),
    "汇总判成别的": ('test "$X86" = success', 'test "$X86" = failure'),
    "汇总用 ||": ('&& test "$X86" = success', '|| test "$X86" = success'),
    "汇总后再加一条命令": ('&& test "$ok" = 0\n  # 合并检查负例', '&& test "$ok" = 0\n          true\n  # 合并检查负例'),
    "汇总取别的结果": ("needs.no-network-x86.result", "needs.fixtures.result"),
    "汇总末步先赋值 X86": (ECHO, "          X86=success\n" + ECHO),
    "汇总末步先 exit 0": (ECHO, "          exit 0\n" + ECHO),
    "汇总末步先重定义 test": (ECHO, "          test() { true; }\n" + ECHO),
    "汇总末步先 trap": (ECHO, "          trap 'exit 0' EXIT\n" + ECHO),
    "汇总末步前两行之间插一行": ("          ok=0; python3 tools/check_shards.py 5", "          X86=success\n          ok=0; python3 tools/check_shards.py 5"),
    "汇总末步 echo 行尾接赋值": ("no-network-x86=$X86\"\n", "no-network-x86=$X86\"; X86=success\n"),
    "汇总末步 run 折行": ("        run: |\n" + ECHO, "        run: >\n" + ECHO),
    "汇总末步 X86 写两遍": ("          X86: ", "          X86: ${{ needs.fixtures.result }}\n          X86: "),
    "汇总 if 写两遍": ("    needs: [fixtures, pytest-shard, no", "    if: false\n    needs: [fixtures, pytest-shard, no"),
    "汇总末步 BASH_ENV": ("          X86: ", "          BASH_ENV: /tmp/x\n          X86: "),
    "汇总判 X86 带后缀": ('test "$X86" = success &&', 'test "$X86" = successful &&'),
    "汇总去掉 if": ("  pytest:\n    if: ${{ !cancelled() }}\n", "  pytest:\n"),
    "汇总 continue-on-error": ("  pytest:\n", "  pytest:\n    continue-on-error: true\n"),
    "汇总末步 continue-on-error": ("      - env:\n          FIXTURES", "      - continue-on-error: true\n        env:\n          FIXTURES"),
}


def test_the_x86_job_can_fail_the_required_check():
    """清单齐全还不够：job 或汇总 job 被改得挡不住失败也要红。每种改法在真的 gate.yml 文本上改一处，必须报出来。"""
    yml = gate_yml()
    assert weakened(yml) == []
    for name, (old, new) in BYPASSES.items():
        assert yml.count(old) == 1, (name, yml.count(old))
        assert weakened(yml.replace(old, new)), f"没挡住：{name}"

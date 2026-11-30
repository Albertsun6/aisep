"""全生命周期骨架的本机命令（docs/lifecycle.md）。只读仓库，不写模型、不打标签、不推送；不是合并检查，绕开它仍能发布。

  lifecycle.py check [--release IRI]        骨架有没有断档、部署标签格式对不对、发布单元查到哪些能力；--release 的那个必须查得到
  lifecycle.py release-check --release IRI [--at 提交]
                                            在 --at（缺省 HEAD）的干净检出上查发布缺口，并检出版本里的提交真跑应用测试
  lifecycle.py old-tags                     每个 release/* 标签：用当时的规则必须过，用今天的规则只报告
  lifecycle.py selftest                     A1–A7、apps/quote、部署与状态（tools/deploy.py）的正反例（pytest 两个文件）

--repo DIR 换一个仓库（缺省本仓库）。有缺口退出码 1。
"""
import os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if __name__ == "__main__":  # 和 tools/aisep.py 一样：只从源码加载 aisep/，检出目录不进 sys.path
    pyrun = sys.modules["pyrun"] = type(sys)("pyrun")
    pyrun.__file__ = os.path.join(ROOT, "tools", "pyrun.py")
    with open(pyrun.__file__, encoding="utf-8") as _f:
        exec(compile(_f.read(), pyrun.__file__, "exec"), pyrun.__dict__)

import argparse, contextlib, re, subprocess, tempfile  # noqa: E402
from datetime import datetime  # noqa: E402

from aisep import core, gitio  # noqa: E402
from aisep.errors import AisepError  # noqa: E402

PHASES = ("战略与组合", "需求", "架构与设计", "编码与测试", "发布与部署", "运行与反馈", "演进与退役")
PARTS = ("位置", "连法", "证据", "关口", "产物模板", "出口", "主线步")
STEPS = range(1, 12)
# 版本能真跑测试的写法：pkg:github/<所有者>/<仓库>@<40 位提交>#<应用目录>
PURL = re.compile(r"pkg:github/[^@#?]+@([0-9a-f]{40})#([^?#]+)")
DEPLOY_TAG = re.compile(r"deploy/([0-9]{8}T[0-9]{6}Z)-[a-z][a-z0-9-]*")
DEPLOY_LINE = re.compile(r"action=(?P<action>deploy|rollback|disable|resume) result=(?P<result>ok|fail) release=(?P<release>[^ ]+) "
                         r"commit=(?P<commit>[0-9a-f]{40})")


def skeleton_problems(text):
    """docs/lifecycle.md 第 1 节那张表：七个阶段一行不少、按序，每格有内容，留空要写触发条件，主线 11 步都有格子。"""
    rows, head = [], None
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.startswith("|") else None
        if cells is None:
            if head:
                break
        elif head is None:
            head = cells if cells == ["阶段", *PARTS] else None
        elif not set(cells[0]) <= set("-: "):
            rows.append(cells)
    out, steps = [], set()
    if [r[0] for r in rows] != list(PHASES):
        out.append(f"断档：阶段应为 {'、'.join(PHASES)}，实为 {'、'.join(r[0] for r in rows) or '（找不到表）'}")
    for r in rows:
        for part, cell in zip(PARTS, r[1:] + [""] * len(PARTS)):
            if not cell:
                out.append(f"断档：「{r[0]}」的「{part}」是空的")
            elif cell.startswith("留") and "触发" not in cell:
                out.append(f"断档：「{r[0]}」的「{part}」留空但没写触发条件")
        steps |= {int(n) for n in re.findall(r"\d+", r[len(PARTS)])} if len(r) > len(PARTS) else set()
    missing = [str(n) for n in STEPS if n not in steps]
    return out + ([f"断档：主线第 {'、'.join(missing)} 步没有对应的阶段"] if missing else [])


def _git(repo, *args):
    rc, out, err = gitio.git(repo, *args)
    if rc:
        raise AisepError("INTERNAL", f"git {' '.join(args)}：{err.strip()}")
    return out


def deploy_tag_problems(repo):
    """部署标签 deploy/<UTC 时间 Z>-<环境>：带说明，说明只有一行，里面的提交就是标签指的提交。"""
    out = []
    for name in _git(repo, "for-each-ref", "--format=%(refname:strip=2)", "refs/tags/deploy/").split():
        kind, commit, message = _git(repo, "for-each-ref", "--format=%(objecttype)%0a%(*objectname)%0a%(contents)",
                                     f"refs/tags/{name}").split("\n", 2)
        m, line = DEPLOY_TAG.fullmatch(name), DEPLOY_LINE.fullmatch(message.strip())
        try:
            when = m and datetime.strptime(m.group(1), "%Y%m%dT%H%M%SZ")
        except ValueError:
            when = None
        if not when:
            out.append(f"{name}：名字须为 deploy/<yyyymmddThhmmssZ>-<环境>，时间用 UTC 带 Z")
        elif kind != "tag":
            out.append(f"{name}：不是带说明的标签")
        elif not line:
            out.append(f"{name}：说明须是一行 action=… result=… release=… commit=…")
        elif line["commit"] != commit:
            out.append(f"{name}：说明里的提交 {line["commit"][:7]} 不是标签指的 {commit[:7]}")
    return out


def load(top):
    """top 里工作区模型的上下文（规则用本仓库的）；解析失败报错。"""
    ctx = core.Ctx(core.discover(), [os.path.join(top, f) for f in gitio.model_files(top)], root=top,
                   read=lambda f: gitio.read_file(top, os.path.relpath(f, top)))
    bad = [t for _, layer, t in ctx.problems if layer == "L0"]
    if bad:
        raise AisepError("PARSE_FAILED", bad[0])
    return ctx


def query(ctx, name, release=None):
    """docs/queries/<name> 的行；release 只留这个发布单元的。"""
    with open(os.path.join(ROOT, "docs", "queries", name), encoding="utf-8") as f:
        rows = [[v.value for v in r] for r in ctx.store.query(f.read(), use_default_graph_as_union=True)]
    return [r for r in rows if release in (None, r[0])]


@contextlib.contextmanager
def clean_checkout(repo, commit):
    """commit 的干净检出（临时克隆，不跑钩子），用完删。"""
    with tempfile.TemporaryDirectory(prefix="aisep-lifecycle-") as tmp:
        top = os.path.join(os.path.realpath(tmp), "c")
        _git(repo, "clone", "-q", "--shared", "--no-checkout", repo, top)
        _git(top, "-c", "core.hooksPath=/dev/null", "checkout", "-q", "--detach", commit)
        yield top


def run_tests(top, subpath):
    """在检出 top 的应用目录里跑 unittest；没有测试、跳过、预期失败、失败都算缺口。"""
    path = os.path.realpath(os.path.join(top, subpath))
    if not path.startswith(top + os.sep) or not os.path.isdir(path):
        return [f"这个提交里没有应用目录 {subpath}"]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GIT_"))}
    p = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover"], cwd=path, env=env, capture_output=True, text=True,
                       timeout=600)
    ran = re.search(r"^Ran (\d+) tests? ", p.stderr, re.M)
    if p.returncode or not ran or ran.group(1) == "0" or "skipped=" in p.stderr or "expected failures=" in p.stderr:
        return [f"应用测试没有真过（退出码 {p.returncode}）：{(p.stderr.strip().splitlines() or ['没有输出'])[-1]}"]
    return []


def release_problems(repo, release, at="HEAD"):
    with clean_checkout(repo, gitio.resolve_commit(repo, at)) as top:
        ctx = load(top)
        release = core.expand(ctx, release)
        purl = ctx.rows(f"SELECT ?p WHERE {{ <{release}> aisep:packageUrl ?p }}")
        out = [f"{gap}：{core.short(what)}" for _, gap, what in query(ctx, "release-gaps.rq", release)]
        if not purl:
            return out + [f"模型里没有发布单元 {release}"]
        m = PURL.fullmatch(purl[0][0])
        if not m:
            return out + [f"版本没有可真跑的提交与应用目录：{purl[0][0]}"]
    commit, subpath = m.groups()
    try:
        with clean_checkout(repo, gitio.resolve_commit(repo, commit)) as top:
            return out + run_tests(top, subpath)
    except AisepError as e:
        return out + [f"读不到版本里的提交：{e.message}"]


def old_tags(repo):
    """[(标签, 当时的规则过没过, 今天的规则过没过, 今天的第一条问题)]"""
    out = []
    for tag in _git(repo, "tag", "-l", "release/*").split():
        with clean_checkout(repo, gitio.resolve_commit(repo, f"refs/tags/{tag}")) as top:
            gate = lambda root, *files: subprocess.run([sys.executable, os.path.join(root, "tools", "aisep.py"), "gate", *files],
                                                       cwd=root, capture_output=True, text=True)
            then = gate(top)
            now = gate(repo, *(os.path.join(top, f) for f in gitio.model_files(top)))
            bad = [line for line in now.stdout.splitlines() if line.startswith("[Violation]")]
            out.append((tag, then.returncode == 0, now.returncode == 0, bad[0] if bad else now.stderr.strip()[-200:]))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools/lifecycle.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=ROOT)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").add_argument("--release")
    rc = sub.add_parser("release-check")
    rc.add_argument("--release", required=True)
    rc.add_argument("--at", default="HEAD")
    sub.add_parser("old-tags")
    sub.add_parser("selftest")
    a = ap.parse_args(argv)
    if a.cmd == "selftest":
        return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                               *(os.path.join(ROOT, "aisep-mcp", "tests", f) for f in ("test_lifecycle.py", "test_deploy.py"))], cwd=ROOT).returncode
    repo = gitio.locate_repo(a.repo)
    if a.cmd == "old-tags":
        rows = old_tags(repo)
        for tag, then, now, why in rows:
            print(f"{tag}：当时的规则 {'PASS' if then else 'FAIL'}；今天的规则 {'PASS' if now else f'FAIL（只报告）{why}'}")
        print(f"SUMMARY old-tags tags={len(rows)} result={'PASS' if all(r[1] for r in rows) else 'FAIL'}")
        return 0 if all(r[1] for r in rows) else 1
    if a.cmd == "release-check":
        problems = release_problems(repo, a.release, a.at)
    else:
        with open(os.path.join(repo, "docs", "lifecycle.md"), encoding="utf-8") as f:
            problems = skeleton_problems(f.read()) + deploy_tag_problems(repo)
        ctx = load(repo)
        for r in query(ctx, "release-to-capability.rq"):
            print("\t".join(core.short(v) for v in r))
        if a.release and not query(ctx, "release-to-capability.rq", core.expand(ctx, a.release)):
            problems.append(f"{a.release} 查不到能力")
    for p in problems:
        print(f"[缺口] {p}")
    print(f"SUMMARY {a.cmd} gaps={len(problems)} result={'FAIL' if problems else 'PASS'}")
    return 1 if problems else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AisepError as e:
        sys.exit(f"{e.code}：{e.message}")

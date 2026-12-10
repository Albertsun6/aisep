"""全生命周期骨架的本机命令（docs/lifecycle.md）。除 release 外只读仓库；不写模型，不是合并检查，绕开它仍能发布。

  lifecycle.py check [--release IRI] [--at 提交]
                                            骨架有没有断档、部署标签格式对不对、发布单元查到哪些能力；--release 的那个必须查得到；
                                            --at 时按那个提交的模型查能力
  lifecycle.py release-check --release IRI [--at 提交]
                                            在 --at（缺省 HEAD）的干净检出上查发布缺口、需求与架构关口批了没，并检出版本里的提交真跑应用测试
  lifecycle.py release --release IRI [--worktree DIR]
                                            发布准备：在远端主分支上先 release-check，过了才 aisep.release prepare
  lifecycle.py release --release IRI --branch approval/release-…
                                            人点完之后：先 release-check，并核对批的就是这一个版本，过了才 aisep.release publish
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

import argparse, contextlib, json, re, subprocess, tempfile  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

from aisep import core, gitio, mergecheck as mc, release as release_gate  # noqa: E402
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
    """docs/lifecycle.md 第 1 节那张表：七个阶段一行不少、按序，每行格数等于表头，每格有内容，留空要写触发条件，
    主线 11 步都有格子。格数不对的行只报格数，不拿错位的格子判空、取步骤号；有这种行时不报缺哪几步。"""
    rows, head = [], None
    for line in text.splitlines():
        # 首尾各去一根「|」：行尾多写一根（「||」）也算多一格
        cells = [c.strip() for c in line.strip()[1:].removesuffix("|").split("|")] if line.startswith("|") else None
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
    misaligned = [r for r in rows if len(r) != len(head)]
    for r in rows:
        if r in misaligned:
            out.append(f"断档：「{r[0]}」这一行有 {len(r)} 格，表头有 {len(head)} 格")
            continue
        for part, cell in zip(PARTS, r[1:], strict=True):
            if not cell:
                out.append(f"断档：「{r[0]}」的「{part}」是空的")
            elif cell.startswith("留") and "触发" not in cell:
                out.append(f"断档：「{r[0]}」的「{part}」留空但没写触发条件")
        steps |= {int(n) for n in re.findall(r"\d+", r[len(PARTS)])}
    missing = [str(n) for n in STEPS if n not in steps]
    return out + ([f"断档：主线第 {'、'.join(missing)} 步没有对应的阶段"] if missing and not misaligned else [])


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


def unapproved(repo, commit, ctx, release):
    """主链上没批的，分两个关口：需求和它们的验收标准归需求关口，三条路上的应用、角色、功能、服务、数据对象、业务对象、流程和能力
    （docs/queries/release-architecture.rq）归架构关口。commit 的模型里，列了它或它所在整个模型的、同一关口的记录，最新的要是批准，
    且被批的提交里它就是现在这份内容（整模型批准之后新加的、批后又改的都不算）。别的关口的记录不算。
    主链上的连线（docs/queries/release-chain-links.rq）：两端同属一个关口的，两端各自按上面取到的最新批准，被批的提交里都要已有
    这条连线、且就是现在这份内容；两端分属需求、架构两个关口的（如服务到需求的实现），只看架构那一端。端点自己没批过的已报端点，
    不再另报连线；发布单元那一端归发布关口，不在这里查。
    从 release 出发的第一条线（release-chain-links.rq 的 ?first：到应用或数据对象的实现）的目标那一端，架构关口批过这个版本
    连出去的线，就一直归架构关口（照上面查）；从没批过的才归发布关口（#294 写法 k）。归发布关口要同时满足：
    （甲）目标最新架构批准的每一个被批提交里，都既没有这条线，也没有 release；
    （乙）没有哪条架构关口的批准记录（结论是批准、被批的提交是 commit 的祖先），在它被批的提交里有以 release 为源的关系
    （不限种类），而关系的目标或目标所在的模型（按被批的提交里的归属）列在这条记录里。
    归发布关口之后看 release 的发布批准：commit 的模型里发布关口逐个列出 release 的记录（只列整个模型的不算）取最新的、同一时刻的
    全部，都是批准且被批的提交都是 commit 的祖先才算有。没有的不报，等这一次发布批准连同被批的提交一起钉住；有的，每个被批的
    提交里都要已有这条线、且就是现在这份内容，否则照报连线。别的连线、这条线的源那一端（release 自己又是主链元素时）照旧。
    合并检查按 ADR-016 G4-4 不拦只改连线的，拦在这里。"""
    reqs = {r[2] for r in query(ctx, "release-to-capability.rq", release)}
    objs = reqs | {ac for (ac,) in ctx.rows(f"""SELECT DISTINCT ?ac WHERE {{ VALUES ?req {{ {" ".join(f"<{r}>" for r in reqs)} }}
        ?g a/rdfs:subClassOf* am4:Aggregation ; arch:source ?req ; arch:target ?ac . ?ac a/rdfs:subClassOf* aisep:AcceptanceCriterion }}""")}
    arch = {el for _, el in query(ctx, "release-architecture.rq", release)}
    first = {l for (l,) in ctx.rows(f"""SELECT DISTINCT ?l WHERE {{ ?l a/rdfs:subClassOf* am4:Realization ; arch:source <{release}> ; arch:target ?x .
        {{ ?x a/rdfs:subClassOf* am4:ApplicationComponent }} UNION {{ ?x a/rdfs:subClassOf* am4:DataObject }} }}""")}
    side, classes, bad, out = mc._side(repo, commit), mc._subclasses(mc.RECORD, ctx), ctx.approval_problems(), []
    recs = [mc._record(side, i) for i in side.sig if mc._has_type(side, i, mc.RECORD, classes) and i not in bad]
    released = [r for r in recs if r["gate"] == mc.GATE_RELEASE and release in r["approves"]]  # 只列整个模型的不算
    recs = [r for r in recs if r["gate"] in (core.AISEP + "GateRequirements", core.AISEP + "GateArchitecture")]
    # 被批的提交 -> 那里的模型；每个提交只解析一次，发布批准的被批提交用到时才补进来
    seen = {ev: mc._side(repo, ev) for ev in {r["evidence"] for r in recs} if mc._is_commit(repo, ev) and mc._is_ancestor(repo, ev, commit)}

    def approved(gate, x):
        """x 在 gate 上最新的记录都是批准、被批的提交都是 commit 的祖先时，那些提交的签名表；否则 None。"""
        mine = [r for r in recs if r["gate"] == core.AISEP + gate and {x, *mc._named(side, x, mc.IN_MODEL)} & set(r["approves"])]
        newest = [r for r in mine if r["time"] == max(m["time"] for m in mine)]
        if not newest or any(r["decision"] != mc.APPROVED or r["evidence"] not in seen for r in newest):
            return None
        return [seen[r["evidence"]].sig for r in newest]

    def arch_took():
        """（乙）不成立：架构关口批过 release 连出去的线。"""
        for r in recs:
            if r["gate"] != core.AISEP + "GateArchitecture" or r["decision"] != mc.APPROVED or r["evidence"] not in seen:
                continue
            then = seen[r["evidence"]]
            if any({x, *mc._named(then, x, mc.IN_MODEL)} & set(r["approves"])
                   for k in then.sig if release in mc._named(then, k, mc.SOURCE) for x in mc._named(then, k, mc.TARGET)):
                return True
        return False

    def pinned(rel):
        """release 没有发布批准，或发布批准的每个被批提交里都已有连线 rel 现在这份内容。"""
        newest = [r for r in released if r["time"] == max(m["time"] for m in released)]
        for ev in {r["evidence"] for r in newest} - set(seen):
            if mc._is_commit(repo, ev) and mc._is_ancestor(repo, ev, commit):
                seen[ev] = mc._side(repo, ev)
        if not newest or any(r["decision"] != mc.APPROVED or r["evidence"] not in seen for r in newest):
            return True
        return same([seen[r["evidence"]].sig for r in newest], rel)

    same = lambda sigs, x: sigs is not None and x in side.sig and all(s.get(x) == side.sig[x] for s in sigs)
    ok = {}  # 自己批过的端点 -> 它最新批准的那些被批提交的签名表
    for gate, name, xs in (("GateRequirements", "需求关口", objs), ("GateArchitecture", "架构关口", arch)):
        for x in sorted(xs):
            sigs = approved(gate, x)
            if same(sigs, x):
                ok[x] = sigs
            else:
                out.append(f"{name}没批过现在这份内容：{core.short(x)}")
    # 端点自己没批过的上面已报，这里不重复；要看的端点批过的，都要带着这条连线现在这份内容
    for _, rel, s, t in query(ctx, "release-chain-links.rq", release):
        ends = [e for e in (s, t) if e in objs or e in arch]
        if len({e in arch for e in ends}) == 2:  # 一端需求关口、一端架构关口：只看架构端
            ends = [e for e in ends if e in arch]
        # 第一条线的目标端：架构关口从没批过这个版本连出去的线（甲、乙），这一端改由发布关口管
        if rel in first and t in ok and all(rel not in sig and release not in sig for sig in ok[t]) and not arch_took() and pinned(rel):
            ends = [e for e in ends if e != t]
        if not all(same(ok[e], rel) for e in ends if e in ok):
            out.append(f"连线没批过现在这份内容：{core.short(rel)}（{core.short(s)} → {core.short(t)}）")
    return out


def release_problems(repo, release, at="HEAD", approves=None):
    at = gitio.resolve_commit(repo, at)
    with clean_checkout(repo, at) as top:
        ctx = load(top)
        release = core.expand(ctx, release)
        purl = ctx.rows(f"SELECT ?p WHERE {{ <{release}> aisep:packageUrl ?p }}")
        out = [f"{gap}：{core.short(what)}" for _, gap, what in query(ctx, "release-gaps.rq", release)]
        out += unapproved(repo, at, ctx, release)
        if approves not in (None, [release]):
            out.append(f"批准记录批的不是这一个版本：{'、'.join(map(core.short, approves))}")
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


def release_step(repo, release, branch, worktree):
    """调用 aisep.release 的 prepare（没给分支）或 publish（给了分支）；两步在动手前都先跑 release_problems（在 aisep.release 里，
    直接调它也一样），有缺口就逐条返回。驳回的记录照样 publish：不打标签。"""
    now = datetime.now(timezone.utc)
    try:
        if branch:
            out = release_gate.publish(repo, branch, now=now, release=release, gh=os.environ.get("AISEP_GH", "gh"))
        else:
            out = release_gate.prepare(repo, now=now, release=release, worktree=worktree)
    except release_gate.ReleaseError as e:
        if e.problems:
            return e.problems
        raise
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return []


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
    ck = sub.add_parser("check")
    ck.add_argument("--release")
    ck.add_argument("--at")
    rc = sub.add_parser("release-check")
    rc.add_argument("--release", required=True)
    rc.add_argument("--at", default="HEAD")
    rs = sub.add_parser("release")
    rs.add_argument("--release", required=True)
    step = rs.add_mutually_exclusive_group()
    step.add_argument("--worktree", help="准备发布分支时放哪，缺省在 .claude/worktrees 下")
    step.add_argument("--branch", help="人点完批准或驳回的发布分支")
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
    elif a.cmd == "release":
        try:
            problems = release_step(repo, a.release, a.branch, a.worktree)
        except release_gate.ReleaseError as e:
            problems = [f"{e.reason}：{e.message}"]
    else:
        with open(os.path.join(repo, "docs", "lifecycle.md"), encoding="utf-8") as f:
            problems = skeleton_problems(f.read()) + deploy_tag_problems(repo)
        with clean_checkout(repo, gitio.resolve_commit(repo, a.at)) if a.at else contextlib.nullcontext(repo) as top:
            ctx = load(top)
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

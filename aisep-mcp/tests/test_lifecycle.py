"""全生命周期骨架 A1–A7 与报价小应用 F4 的正反例（docs/lifecycle.md；一条命令：tools/lifecycle.py selftest）。
反例共 15 条，名字以 _bad 结尾（参数化的一个参数算一条；A2 按三条路算三条，同一条路的几种形态一起查）。
模型夹具写在这里，不动 models/；仓库夹具都在 tmp_path 里。"""
import importlib.util, os, re, shutil, subprocess, sys
from datetime import datetime, timezone

import pytest

from conftest import ROOT, commit_all, git, init_repo
from fixtures.topology import AM4, M, Topo, element_ttl

from aisep import core, mergecheck

_spec = importlib.util.spec_from_file_location("lifecycle", os.path.join(ROOT, "tools", "lifecycle.py"))
lifecycle = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lifecycle)

BASE = core.MODEL_BASE + "lifecycle-fixture/"
C, OTHER = "c" * 40, "d" * 40
QUOTE = os.path.join(ROOT, "apps", "quote")

# 形态 -> (发布单元的 packageUrl, 主链的连线 [(关系类, 源, 目标)])；r 是发布单元，req / cap 是需求与能力
DIRECT = [("am4:Realization", "r", "bc"), ("am4:Realization", "bc", "req"), ("ddd:SubdomainImplementation", "bc", "cap")]
LAYERED = [("am4:Realization", "r", "app"), ("am4:Assignment", "app", "role"), ("am4:Assignment", "role", "fun"),
           ("am4:Realization", "fun", "svc"), ("am4:Realization", "svc", "req"), ("am4:Realization", "svc", "cap")]
PROCESS = [("am4:Realization", "r", "data"), ("am4:Realization", "data", "bo"), ("am4:Access", "proc", "bo"),
           ("am4:Realization", "proc", "req"), ("am4:Realization", "proc", "cap")]
PURL = f"pkg:github/example/repo@{C}#"
SHAPES = {"自建直连": (PURL + "apps/a", DIRECT), "自建分层": (PURL + "apps/b", LAYERED),
          "镜像": ("pkg:oci/crm@sha256:" + "e" * 64, DIRECT), "云服务": (PURL + "config/hr", LAYERED),
          "流程": (PURL + "procedures/p.md", PROCESS)}
TYPES = {"r": "aisep:Deployable", "req": "am4:Requirement", "cap": "ddd:Subdomain", "bc": "ddd:BoundedContext",
         "app": "am4:ApplicationComponent", "role": "am4:Role", "fun": "am4:Function", "svc": "am4:Service",
         "data": "am4:DataObject", "bo": "am4:BusinessObject", "proc": "am4:Process", "ac": "aisep:AcceptanceCriterion",
         "tc": "aisep:TestCase", "tr": "aisep:TestResult"}


def fixture_model(shapes=SHAPES, base=BASE, commit=C):
    """每种形态一套元素（本地名加序号），都带验收标准、测试用例和在 commit 上通过的结果。"""
    ns = {k: core.NS[k] for k in ("skos", "xsd", "prov", "arch", "am4", "aisep", "ddd")}
    out = ["".join(f"@prefix {k}: <{v}> .\n" for k, v in ns.items()) + f"@prefix : <{base}> .\n"
           f"<{base}> a arch:Model ; skos:prefLabel \"夹具\"@zh .\n"]
    for i, (name, (purl, links)) in enumerate(shapes.items()):
        extra = {"r": f"; aisep:packageUrl \"{purl}\"", "ac": "; aisep:priority aisep:Must",
                 "tr": f"; aisep:resultOf :tc{i} ; aisep:verdict aisep:VerdictPassed ; aisep:testedCommit \"{commit}\" ; "
                       "prov:generatedAtTime \"2026-11-30T10:00:00Z\"^^xsd:dateTime"}
        rels = links + [("am4:Aggregation", "req", "ac"), ("aisep:Verification", "tc", "ac")]
        for e in dict.fromkeys([x for _, s, t in links for x in (s, t)] + ["ac", "tc", "tr"]):
            out.append(f":{e}{i} a {TYPES[e]} ; arch:inModel <{base}> ; skos:prefLabel \"{name} {e}\"@zh {extra.get(e, '')} .\n")
        out += [f":rel-{s}{i}-{t}{i} a {c} ; arch:inModel <{base}> ; arch:source :{s}{i} ; arch:target :{t}{i} .\n"
                for c, s, t in rels]
    return "".join(out)


def ctx_of(tmp_path, *texts):
    files = []
    for n, text in enumerate(texts):
        files.append(str(tmp_path / f"m{n}.ttl"))
        with open(files[-1], "w", encoding="utf-8") as f:
            f.write(text)
    return core.Ctx(core.discover(), files)


def violations(ctx):
    core.run_check(ctx)
    core.l3(ctx)
    return [t for s, _, t in ctx.problems if s == "Violation"]


def capabilities(ctx, i):
    return {cap for _, _, _, cap in lifecycle.query(ctx, "release-to-capability.rq", f"{BASE}r{i}")}


def gaps(ctx, i=0):
    return [g for _, g, _ in lifecycle.query(ctx, "release-gaps.rq", f"{BASE}r{i}")]


# ---------------------------------------------------------------- A1 编号与模型划分

def test_a1_one_model_gate_ok(tmp_path):
    ctx = ctx_of(tmp_path, fixture_model())
    assert violations(ctx) == []
    assert not [t for s, layer, t in ctx.problems if s == "Warning" and layer == "L2"], "主链的连法在关系表里都是可直接画的"


def test_a1_split_models_checked_alone_bad(tmp_path):
    """一个企业拆成两个模型，只查其中一个：连到另一个模型的线就悬空。"""
    other = core.MODEL_BASE + "lifecycle-other/"
    text = fixture_model().replace("arch:target :req0 .", f"arch:target <{other}req0> .")
    assert any("req0" in v for v in violations(ctx_of(tmp_path, text)))


# ---------------------------------------------------------------- A2 主链

def test_a2_five_shapes_reach_capability(tmp_path):
    ctx = ctx_of(tmp_path, fixture_model())
    for i, name in enumerate(SHAPES):
        assert capabilities(ctx, i) == {f"{BASE}cap{i}"}, name


@pytest.mark.parametrize("route", [DIRECT, LAYERED, PROCESS], ids=["直连", "分层", "流程"])
def test_a2_any_link_removed_bad(tmp_path, route):
    """走这条路的每种形态，主链上任删一条连线，能力都变 0，发布缺口也报出来。"""
    ctx = ctx_of(tmp_path, fixture_model())
    for i, (name, (_, links)) in enumerate(SHAPES.items()):
        for _, s, t in links if links is route else ():
            quads = list(ctx.store.quads_for_pattern(core.ox.NamedNode(f"{BASE}rel-{s}{i}-{t}{i}"), None, None, None))
            for q in quads:
                ctx.store.remove(q)
            assert quads and capabilities(ctx, i) == set(), (name, s, t)
            assert gaps(ctx, i) == ["需求没有连到能力" if t == "cap" else "追不到需求"], (name, s, t)
            ctx.store.extend(quads)
        assert capabilities(ctx, i), name


# ---------------------------------------------------------------- A3 发布单元与批后事实

@pytest.fixture
def approved(template, tmp_path):
    """main 上需求与发布单元 1.0 已批；停在从 main 拉出的 feat 分支。"""
    t = Topo(template, tmp_path)
    t.write(AM4, element_ttl("reqQuote", "超十万进二级审批", "am4:Requirement") +
            element_ttl("quote10", "报价审批 1.0", "aisep:Deployable").replace(" .\n", f" ;\n    aisep:packageUrl \"{PURL}apps/quote\" .\n"), "a")
    t.approve("GateRequirements", ["reqQuote", "quote10"], t.commit_all("1.0"))
    t.push("main")
    t.checkout("main", new="feat")
    return t


def merge_reasons(t):
    return [p["reason"] for p in mergecheck.merge_check(str(t.root), t.rev(), "refs/heads/main", head_ref="feat",
                                                        now=datetime(2026, 11, 20, 12, tzinfo=timezone.utc))]


def test_a3_facts_after_approval_ok(approved):
    """批后的测试结果与反馈各自新增一条，指向已批的版本，不用重批。"""
    t = approved
    ns = "".join(f"@prefix {k}: <{core.NS[k]}> .\n" for k in ("skos", "xsd", "prov", "arch", "am4", "aisep"))
    t.write("models/procurement/facts.ttl", ns + f"@prefix : <{M}> .\n" + "".join(
        f":{local} a {typ} ; arch:inModel <{M}> {rest} .\n" for local, typ, rest in (
            ("tcQuote", "aisep:TestCase", "; skos:prefLabel \"边界测试\"@zh"),
            ("rel-tcQuote-verifies-reqQuote", "aisep:Verification", "; arch:source :tcQuote ; arch:target :reqQuote"),
            ("trQuote", "aisep:TestResult", "; skos:prefLabel \"边界测试 结果\"@zh ; aisep:resultOf :tcQuote ; aisep:verdict "
             f"aisep:VerdictPassed ; aisep:testedCommit \"{C}\" ; prov:generatedAtTime \"2026-11-20T10:00:00Z\"^^xsd:dateTime"),
            ("feedback1", "am4:Assessment", "; skos:prefLabel \"反馈：十万太高\"@zh"),
            ("rel-feedback1-about-quote10", "am4:Association", "; arch:source :feedback1 ; arch:target :quote10"))))
    t.commit_all("批后事实")
    assert merge_reasons(t) == []


def test_a3_edit_approved_requirement_bad(approved):
    approved.relabel("reqQuote", "超二十万进二级审批")
    assert merge_reasons(approved) == ["unapproved-change-to-approved"]


# ---------------------------------------------------------------- A4 证据对同一份代码

ONE = {"自建直连": SHAPES["自建直连"]}
RESULT = re.compile(r":tr0 a [^\n]*\n")


def failed(text, i, at):
    """第 i 个用例在同一提交上另一次失败的结果，时间是 at。"""
    line = re.search(rf":tr{i} a [^\n]*\n", text).group()
    return line.replace(f":tr{i} a", f":tr{i}b a").replace("VerdictPassed", "VerdictFailed").replace("2026-11-30T10:00:00Z", at)


def test_a4_no_gaps(tmp_path):
    """第二个应用有缺口不误伤第一个；后来补过的失败不算缺口，时间带时区也比得对；镜像没有提交号，总报缺口。"""
    text = fixture_model()
    text += failed(text, 0, "2026-11-30T17:59:00+08:00")  # 比 10:00Z 早，按字符串比会反过来
    text = text.replace("aisep:resultOf :tc1 ; aisep:verdict aisep:VerdictPassed",
                        "aisep:resultOf :tc1 ; aisep:verdict aisep:VerdictFailed")
    ctx = ctx_of(tmp_path, text)
    assert violations(ctx) == []
    assert [gaps(ctx, i) for i in range(5)] == [[], ["最近一次测试结果不是通过"], ["版本没有提交号"], [], []]


@pytest.mark.parametrize("change, gap", [
    (lambda s: s + failed(s, 0, "2026-11-30T10:00:01Z"), "最近一次测试结果不是通过"),
    (lambda s: s.replace(f"aisep:testedCommit \"{C}\"", f"aisep:testedCommit \"{OTHER}\""), "这个提交没有测试结果"),
    (lambda s: RESULT.sub("", s), "这个提交没有测试结果"),
    (lambda s: s.replace("aisep:Must", "aisep:Should"), "验收标准不是必须项"),
    (lambda s: re.sub(r":rel-req0-ac0 [^\n]*\n", "", s), "需求没有验收标准"),
], ids=["失败", "别的提交", "没跑", "全降级", "漏验收"])
def test_a4_gap_bad(tmp_path, change, gap):
    text = fixture_model(ONE)
    assert change(text) != text
    assert gaps(ctx_of(tmp_path, change(text))) == [gap]


def quote_copy(path, threshold="100000"):
    shutil.copytree(QUOTE, path, ignore=shutil.ignore_patterns("__pycache__"))
    src = (path / "quote.py").read_text(encoding="utf-8")
    assert 'Decimal("100000")' in src
    (path / "quote.py").write_text(src.replace('Decimal("100000")', f'Decimal("{threshold}")'), encoding="utf-8")


def release_check(tmp_path, threshold):
    """先提交代码，再提交手写「在那个提交上通过」的模型（同时把代码改好）；工作区随后弄脏。检查只看版本里的提交。"""
    repo = tmp_path / "r"
    init_repo(repo)
    quote_copy(repo / "apps" / "quote", threshold)
    code = commit_all(repo, "code")
    shutil.rmtree(repo / "apps")
    quote_copy(repo / "apps" / "quote")
    (repo / "models" / "fx").mkdir(parents=True)
    (repo / "models" / "fx" / "m.ttl").write_text(
        fixture_model({"自建直连": (f"pkg:github/example/repo@{code}#apps/quote", DIRECT)}, commit=code), encoding="utf-8")
    commit_all(repo, "model")
    (repo / "apps" / "quote" / "quote.py").write_text("raise SystemExit(1)\n")
    (repo / "models" / "fx" / "m.ttl").write_text("", encoding="utf-8")
    return subprocess.run([sys.executable, os.path.join(ROOT, "tools", "lifecycle.py"), "--repo", str(repo), "release-check",
                           "--release", BASE + "r0"], capture_output=True, text=True)


def test_a4_release_check_ok(tmp_path):
    p = release_check(tmp_path, "100000")
    assert p.returncode == 0, p.stdout + p.stderr


def test_a4_hand_written_pass_but_broken_bad(tmp_path):
    p = release_check(tmp_path, "200000")
    assert p.returncode == 1 and "gaps=1 " in p.stdout and "应用测试没有真过" in p.stdout, p.stdout + p.stderr
    # 只要有一条预期失败就算缺口（下面直接测判据，不依赖某条用例恰好失败）
    d = tmp_path / "app"
    d.mkdir()
    (d / "test_x.py").write_text("import unittest\n\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n\n    @unittest.expectedFailure\n"
                                 "    def test_bad(self):\n        self.fail()\n", encoding="utf-8")
    assert lifecycle.run_tests(os.path.realpath(tmp_path), "app"), "预期失败也要算缺口"


# ---------------------------------------------------------------- A5 骨架不断档

def skeleton():
    with open(os.path.join(ROOT, "docs", "lifecycle.md"), encoding="utf-8") as f:
        return f.read()


def test_a5_skeleton_ok():
    assert lifecycle.skeleton_problems(skeleton()) == []


def test_a5_phase_removed_bad():
    for phase in lifecycle.PHASES:
        text, n = re.subn(rf"(?m)^\| {phase} \|.*\n", "", skeleton())
        assert n == 1 and lifecycle.skeleton_problems(text)[0].startswith("断档：阶段应为"), phase


# ---------------------------------------------------------------- A6 部署记录的格式

def test_a6_deploy_tags_survive_reclone(tmp_path):
    repo, far, again = tmp_path / "r", tmp_path / "far.git", tmp_path / "again"
    init_repo(repo)
    (repo / "x").write_text("x")
    c = commit_all(repo, "c")
    git(tmp_path, "init", "-q", "--bare", str(far))
    for name, what in (("deploy/20261130T100000Z-local", "action=deploy result=ok"),
                       ("deploy/20261130T110000Z-local", "action=rollback result=fail")):
        git(repo, "tag", "-a", "-m", f"{what} release={BASE}r0 commit={c}", name, c)
        git(repo, "push", "-q", str(far), f"refs/tags/{name}")
    git(tmp_path, "clone", "-q", str(far), str(again))
    assert lifecycle.deploy_tag_problems(str(again)) == []
    assert len(git(again, "tag", "-l", "deploy/*").split()) == 2 and git(again, "cat-file", "-t", c) == "commit"


def test_a6_offset_time_bad(tmp_path):
    repo = tmp_path / "r"
    init_repo(repo)
    (repo / "x").write_text("x")
    c = commit_all(repo, "c")
    git(repo, "tag", "-a", "-m", f"action=deploy result=ok release={BASE}r0 commit={c}", "deploy/20261130T180000+0800-local")
    assert "UTC" in lifecycle.deploy_tag_problems(str(repo))[0]


# ---------------------------------------------------------------- A7 旧标签读得回

def test_a7_old_tag_passes_then_rules(repo):
    git(repo, "tag", "release/20261130-aaaaaaa")
    assert [r[:3] for r in lifecycle.old_tags(str(repo))] == [("release/20261130-aaaaaaa", True, True)]


def test_a7_tightened_today_bad(repo):
    """今天把规则改严：旧标签按当时的规则仍过，按今天的规则变红（只报告）。"""
    git(repo, "tag", "release/20261130-aaaaaaa")
    shapes = repo / "modules" / "ext-code" / "shapes.ttl"
    old = "sh:path aisep:symbol ;\n"
    text = shapes.read_text(encoding="utf-8")
    assert old in text
    shapes.write_text(text.replace(old, old + "        sh:minCount 1 ;\n"), encoding="utf-8")
    [(_, then, now, why)] = lifecycle.old_tags(str(repo))
    assert (then, now) == (True, False) and "EC3" in why


# ---------------------------------------------------------------- F4 报价小应用

def test_f4_quote_tests_pass():
    assert lifecycle.run_tests(ROOT, "apps/quote") == []


def test_f4_threshold_changed_bad(tmp_path):
    quote_copy(tmp_path / "q", "200000")
    assert "FAILED" in lifecycle.run_tests(os.path.realpath(tmp_path), "q")[0]

"""全生命周期骨架 A1–A7 与报价小应用 F4 的正反例（docs/lifecycle.md；一条命令：tools/lifecycle.py selftest）。
反例共 52 条，名字以 _bad 结尾（参数化的一个参数算一条；A2 按三条路算三条，同一条路的几种形态一起查）。
模型夹具写在这里，不动 models/；仓库夹具都在 tmp_path 里。"""
import copy, importlib.util, json, math, os, re, shutil, subprocess, sys, tomllib
from datetime import datetime, timezone

import pytest

from conftest import ROOT, commit_all, git, init_repo
from fixtures.topology import AM4, M, Topo, element_ttl

from aisep import core, mergecheck, release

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
# 每条路上归架构关口的元素（发布单元、需求、验收标准之外的）
ARCH = {"直连": ["bc", "cap"], "分层": ["app", "role", "fun", "svc", "cap"], "流程": ["data", "bo", "proc", "cap"]}
ROUTES = {"直连": DIRECT, "分层": LAYERED, "流程": PROCESS}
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


def arch_elements(ctx, i):
    return {el for _, el in lifecycle.query(ctx, "release-architecture.rq", f"{BASE}r{i}")}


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


def test_a2_architecture_elements(tmp_path):
    """归架构关口的元素按路取全：直连的应用和能力，分层的应用、角色、功能、服务和能力，流程的数据对象、业务对象、流程和能力；
    发布单元、需求、验收标准不在里面。断一条连线，这条路上的元素一个都不取。"""
    ctx = ctx_of(tmp_path, fixture_model())
    for i, (name, (_, links)) in enumerate(SHAPES.items()):
        route = next(k for k, v in ROUTES.items() if v is links)
        assert arch_elements(ctx, i) == {f"{BASE}{e}{i}" for e in ARCH[route]}, name
    quads = list(ctx.store.quads_for_pattern(core.ox.NamedNode(f"{BASE}rel-svc1-cap1"), None, None, None))
    for q in quads:
        ctx.store.remove(q)
    assert quads and arch_elements(ctx, 1) == set()


def test_a2_chain_links(tmp_path):
    """主链连线按路取全，外加需求到验收标准的聚合；验证（测试用例到验收标准）不在里面。"""
    ctx = ctx_of(tmp_path, fixture_model())
    for i, (name, (_, links)) in enumerate(SHAPES.items()):
        rows = lifecycle.query(ctx, "release-chain-links.rq", f"{BASE}r{i}")
        assert sorted(rows) == sorted([f"{BASE}r{i}", f"{BASE}rel-{s}{i}-{t}{i}", f"{BASE}{s}{i}", f"{BASE}{t}{i}"]
                                      for _, s, t in links + [("", "req", "ac")]), name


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


ARCH0 = [BASE + "bc0", BASE + "cap0"]


def approve_requirements(repo, evidence, what=(BASE + "req0", BASE + "ac0"), gate="GateRequirements", decision="Approved", hour=10):
    """样例人员的一条批准记录，另成一个提交。"""
    (repo / "models" / "fx" / f"rec{hour}.ttl").write_text("".join(f"@prefix {k}: <{core.NS[k]}> .\n" for k in ("skos", "xsd", "prov", "arch", "aisep")) +
        f"""@prefix : <{BASE}> .
:lead a arch:Stakeholder ; arch:inModel <{BASE}> ; skos:prefLabel "样例人员"@zh .
:rec{hour} a aisep:ApprovalRecord ; arch:inModel <{BASE}> ; skos:prefLabel "样例批准"@zh ; aisep:gate aisep:{gate} ;
    aisep:decision aisep:Decision{decision} ; aisep:approvedBy :lead ; aisep:approves {" , ".join(f"<{x}>" for x in what)} ;
    aisep:evidence "{evidence}" ; prov:generatedAtTime "2026-11-30T{hour}:00:00Z"^^xsd:dateTime .
""", encoding="utf-8")
    return commit_all(repo, "approve")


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
    ev = commit_all(repo, "model")
    approve_requirements(repo, ev)
    approve_requirements(repo, ev, ARCH0, gate="GateArchitecture", hour=11)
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


def test_a4_requirements_approved(tmp_path, monkeypatch):
    """需求关口、架构关口逐个列了，或列了整个模型，都算批了。反例见下一条。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    for n, (what, arch) in enumerate((([BASE + "req0", BASE + "ac0"], ARCH0), ([BASE], [BASE]))):
        repo, ev = model_repo(tmp_path / str(n))
        approve_requirements(repo, ev, what)
        approve_requirements(repo, ev, arch, gate="GateArchitecture", hour=11)
        assert lifecycle.release_problems(str(repo), BASE + "r0") == [], what


def model_repo(path, links=DIRECT):
    """(仓库, 模型那次提交)：一个版本，测试结果齐全，需求和架构都还没批。"""
    init_repo(path)
    (path / "x").write_text("x")
    code = commit_all(path, "code")
    (path / "models" / "fx").mkdir(parents=True)
    (path / "models" / "fx" / "m.ttl").write_text(
        fixture_model({"夹具": (f"pkg:github/example/repo@{code}#apps/quote", links)}, commit=code), encoding="utf-8")
    return path, commit_all(path, "model")


def arch_gaps(*names):
    return [f"架构关口没批过现在这份内容：lifecycle-fixture:{x}0" for x in names]


def link_gaps(*links):
    """[(连线本地名, 源, 目标)] -> 连线缺口文案"""
    return [f"连线没批过现在这份内容：lifecycle-fixture:{r}（lifecycle-fixture:{s} → lifecycle-fixture:{t}）" for r, s, t in links]


def test_a4_requirements_not_approved_bad(tmp_path, monkeypatch):
    """没批、只过架构关口、后来被驳回、批后又改、整模型批准之后新加的，都是缺口；按被查的提交看，不看工作区。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, ev = model_repo(tmp_path / "r")
    check = lambda at="HEAD": lifecycle.release_problems(str(repo), BASE + "r0", at)
    both = [f"需求关口没批过现在这份内容：lifecycle-fixture:{x}0" for x in ("ac", "req")]
    approve_requirements(repo, ev, [BASE + "req0", BASE + "ac0", *ARCH0], gate="GateArchitecture", hour=11)
    assert check(ev) == both + arch_gaps("bc", "cap") and check() == both
    ok = approve_requirements(repo, ev, [BASE], hour=12)
    m = repo / "models" / "fx" / "m.ttl"
    text = m.read_text(encoding="utf-8")
    m.write_text(text.replace('"夹具 ac"', '"改过的 ac"'), encoding="utf-8")
    assert check() == [], "没提交的改动不看"
    commit_all(repo, "批后改验收标准")
    assert check() == both[:1]
    m.write_text(text + f""":acNew a aisep:AcceptanceCriterion ; arch:inModel <{BASE}> ; skos:prefLabel "新加"@zh ; aisep:priority aisep:Must .
:agNew a am4:Aggregation ; arch:inModel <{BASE}> ; arch:source :req0 ; arch:target :acNew .
:vNew a aisep:Verification ; arch:inModel <{BASE}> ; arch:source :tc0 ; arch:target :acNew .
""", encoding="utf-8")
    commit_all(repo, "整模型批准之后新加")
    assert check() == ["需求关口没批过现在这份内容：lifecycle-fixture:acNew", *link_gaps(("agNew", "req0", "acNew"))] and check(ok) == []
    m.write_text(text, encoding="utf-8")
    approve_requirements(repo, ev, [BASE + "req0"], decision="Rejected", hour=13)
    assert check() == both[1:]


@pytest.mark.parametrize("route", ARCH, ids=list(ARCH))
def test_a4_architecture_approved_each_route(tmp_path, monkeypatch, route):
    """三条路各一例：需求关口与架构关口都逐个批了才没有缺口；架构关口的记录少列哪一个元素，就恰好报那一个。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, ev = model_repo(tmp_path / "r", ROUTES[route])
    req = approve_requirements(repo, ev)
    check = lambda: lifecycle.release_problems(str(repo), BASE + "r0")
    assert check() == arch_gaps(*sorted(ARCH[route]))
    for e in ARCH[route]:
        git(repo, "checkout", "-q", "--detach", req)
        approve_requirements(repo, ev, [BASE + x + "0" for x in ARCH[route] if x != e], gate="GateArchitecture", hour=11)
        assert check() == arch_gaps(e), e
    git(repo, "checkout", "-q", "--detach", req)
    approve_requirements(repo, ev, [BASE + x + "0" for x in ARCH[route]], gate="GateArchitecture", hour=11)
    assert check() == []


def test_a4_only_requirements_approved_bad(tmp_path, monkeypatch):
    """只批需求关口、没批架构关口：应用和能力都是缺口。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, ev = model_repo(tmp_path / "r")
    approve_requirements(repo, ev)
    assert lifecycle.release_problems(str(repo), BASE + "r0") == arch_gaps("bc", "cap")


def test_a4_requirements_record_not_architecture_bad(tmp_path, monkeypatch):
    """需求关口的记录列了应用和能力（逐个列，或列整个模型），不能顶架构关口；反过来见 test_a4_requirements_not_approved_bad。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    for n, what in enumerate(([BASE + "req0", BASE + "ac0", *ARCH0], [BASE])):
        repo, ev = model_repo(tmp_path / str(n))
        approve_requirements(repo, ev, what)
        assert lifecycle.release_problems(str(repo), BASE + "r0") == arch_gaps("bc", "cap"), what


def test_a4_architecture_changed_after_approval_bad(tmp_path, monkeypatch):
    """架构关口批了应用和能力，之后改了应用：应用是缺口，能力不是；没提交的改动不看。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, ev = model_repo(tmp_path / "r")
    approve_requirements(repo, ev)
    approve_requirements(repo, ev, ARCH0, gate="GateArchitecture", hour=11)
    check = lambda: lifecycle.release_problems(str(repo), BASE + "r0")
    assert check() == []
    m = repo / "models" / "fx" / "m.ttl"
    m.write_text(m.read_text(encoding="utf-8").replace('"夹具 bc"', '"改过的应用"'), encoding="utf-8")
    assert check() == []
    commit_all(repo, "批后改应用")
    assert check() == arch_gaps("bc")


def test_a4_specification_rehung_after_approval_bad(tmp_path, monkeypatch):
    """应用直接实现的是一条规格（req0 改成 aisep:Specification，由组织层需求 :orgA 经 aisep:Elaboration 具体化），两个关口都批了；
    之后把具体化换到 :orgB：release-check 与合并检查共用签名，具体化算进规格（ADR-016 2026-12-05 补记），所以报规格；
    只改具体化的标签不报，同一关口在新提交上重批规格后不报。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, _ = model_repo(tmp_path / "r")
    m = repo / "models" / "fx" / "m.ttl"
    text = m.read_text(encoding="utf-8")
    assert text.count(":req0 a am4:Requirement ;") == 1
    m.write_text(text.replace(":req0 a am4:Requirement ;", ":req0 a aisep:Specification ;") + "".join(
        f":{x} a am4:Requirement ; arch:inModel <{BASE}> ; skos:prefLabel \"组织层需求 {x}\"@zh .\n" for x in ("orgA", "orgB"))
        + f":elab0 a aisep:Elaboration ; arch:inModel <{BASE}> ; arch:source :orgA ; arch:target :req0 .\n", encoding="utf-8")
    ev = commit_all(repo, "应用实现的是规格")
    approve_requirements(repo, ev)
    approve_requirements(repo, ev, ARCH0, gate="GateArchitecture", hour=11)
    check = lambda: lifecycle.release_problems(str(repo), BASE + "r0")
    assert check() == []
    text = m.read_text(encoding="utf-8")
    assert text.count("arch:source :orgA ; arch:target :req0 .") == 1
    m.write_text(text.replace("arch:source :orgA ; arch:target :req0 .",
                              "arch:source :orgA ; arch:target :req0 ; skos:prefLabel \"具体化\"@zh ."), encoding="utf-8")
    commit_all(repo, "批后只改具体化的标签")
    assert check() == []
    m.write_text(m.read_text(encoding="utf-8").replace("arch:source :orgA ; arch:target :req0", "arch:source :orgB ; arch:target :req0"),
                 encoding="utf-8")
    rehung = commit_all(repo, "批后把规格换挂到 :orgB")
    assert check() == ["需求关口没批过现在这份内容：lifecycle-fixture:req0"]
    approve_requirements(repo, rehung, hour=12)
    assert check() == []


def test_a4_architecture_new_service_after_model_approval_bad(tmp_path, monkeypatch):
    """架构关口批了整个模型，之后在分层路上新加一个服务：新服务是缺口，原来的元素不是。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, ev = model_repo(tmp_path / "r", LAYERED)
    approve_requirements(repo, ev)
    approve_requirements(repo, ev, [BASE], gate="GateArchitecture", hour=11)
    check = lambda: lifecycle.release_problems(str(repo), BASE + "r0")
    assert check() == []
    m = repo / "models" / "fx" / "m.ttl"
    m.write_text(m.read_text(encoding="utf-8") + "".join(
        f":{local} a {typ} ; arch:inModel <{BASE}> {rest} .\n" for local, typ, rest in (
            ("svcNew", "am4:Service", '; skos:prefLabel "新服务"@zh'),
            ("rel-fun0-svcNew", "am4:Realization", "; arch:source :fun0 ; arch:target :svcNew"),
            ("rel-svcNew-req0", "am4:Realization", "; arch:source :svcNew ; arch:target :req0"),
            ("rel-svcNew-cap0", "am4:Realization", "; arch:source :svcNew ; arch:target :cap0"))), encoding="utf-8")
    commit_all(repo, "整模型批准之后新加服务")
    # svcNew → req0 跨需求、架构两个关口，只看架构端 svcNew，它没批过只报端点
    assert check() == ["架构关口没批过现在这份内容：lifecycle-fixture:svcNew",
                       *link_gaps(("rel-fun0-svcNew", "fun0", "svcNew"), ("rel-svcNew-cap0", "svcNew", "cap0"))]


def test_a4_architecture_rejected_after_approval_bad(tmp_path, monkeypatch):
    """架构关口先批了应用和能力，后来一条更新的记录驳回应用：应用是缺口，能力不是。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, ev = model_repo(tmp_path / "r")
    approve_requirements(repo, ev)
    approve_requirements(repo, ev, ARCH0, gate="GateArchitecture", hour=11)
    check = lambda: lifecycle.release_problems(str(repo), BASE + "r0")
    assert check() == []
    approve_requirements(repo, ev, [BASE + "bc0"], gate="GateArchitecture", decision="Rejected", hour=12)
    assert check() == arch_gaps("bc")


def test_a4_architecture_evidence_not_ancestor_bad(tmp_path, monkeypatch):
    """架构关口记录的被批提交在另一条分支上（模型内容与被查的提交相同，但不是它的祖先）：不算批了；改指向祖先提交才算。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, ev = model_repo(tmp_path / "r")
    approve_requirements(repo, ev)
    head = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "side", ev + "^")
    git(repo, "checkout", "-q", ev, "--", "models/fx/m.ttl")
    side = commit_all(repo, "另一条分支上内容相同的模型")
    assert git(repo, "rev-parse", f"{side}:models/fx/m.ttl") == git(repo, "rev-parse", f"{ev}:models/fx/m.ttl")
    git(repo, "checkout", "-q", "main")
    assert git(repo, "rev-parse", "HEAD") == head
    check = lambda: lifecycle.release_problems(str(repo), BASE + "r0")
    approve_requirements(repo, side, ARCH0, gate="GateArchitecture", hour=11)
    assert check() == arch_gaps("bc", "cap")
    approve_requirements(repo, ev, ARCH0, gate="GateArchitecture", hour=12)
    assert check() == []


# 主链连线：合并检查按 ADR-016 G4-4 不拦只改连线的，release-check 拦（docs/lifecycle.md 第 8 节「批了没的口径」）

@pytest.mark.parametrize("route", ARCH, ids=list(ARCH))
def test_a4_each_chain_link_changed_bad(tmp_path, monkeypatch, route):
    """三条路各一例：两个关口逐个全批（被批的提交里含连线）没有缺口；批后任改主链上的一条连线（含发布单元出发的第一条、
    需求到验收标准的聚合），恰好报那一条；改回来又没有缺口。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, ev = model_repo(tmp_path / "r", ROUTES[route])
    approve_requirements(repo, ev)
    approve_requirements(repo, ev, [BASE + x + "0" for x in ARCH[route]], gate="GateArchitecture", hour=11)
    check = lambda: lifecycle.release_problems(str(repo), BASE + "r0")
    assert check() == []
    m = repo / "models" / "fx" / "m.ttl"
    text = m.read_text(encoding="utf-8")
    for _, s, t in ROUTES[route] + [("am4:Aggregation", "req", "ac")]:
        old = f"arch:source :{s}0 ; arch:target :{t}0 ."
        assert text.count(old) == 1, (s, t)
        m.write_text(text.replace(old, old[:-1] + '; skos:prefLabel "批后改过"@zh .'), encoding="utf-8")
        commit_all(repo, f"批后改连线 {s}-{t}")
        assert check() == link_gaps((f"rel-{s}0-{t}0", f"{s}0", f"{t}0")), (s, t)
    m.write_text(text, encoding="utf-8")
    commit_all(repo, "改回来")
    assert check() == []


# 分层一例另带一个能力 capX、一条需求 reqX（与 req0 共用验收标准），都还没连上主链
EXTRA = f""":capX a ddd:Subdomain ; arch:inModel <{BASE}> ; skos:prefLabel "另一个能力"@zh .
:reqX a am4:Requirement ; arch:inModel <{BASE}> ; skos:prefLabel "另一条需求"@zh .
:agX a am4:Aggregation ; arch:inModel <{BASE}> ; arch:source :reqX ; arch:target :ac0 .
"""
REQX = [BASE + x for x in ("req0", "ac0", "reqX")]
ARCHX = [BASE + x for x in ("app0", "role0", "fun0", "svc0", "cap0", "capX")]
TO_CAP = "arch:source :svc0 ; arch:target :cap0 ."
TO_REQ = "arch:source :svc0 ; arch:target :req0 ."
TO_AC = "arch:source :req0 ; arch:target :ac0 ."


def relink_repo(path):
    """(仓库, 模型文件, 被批的提交)：被批的提交里已有 capX、reqX。"""
    repo, _ = model_repo(path, LAYERED)
    m = repo / "models" / "fx" / "m.ttl"
    m.write_text(m.read_text(encoding="utf-8") + EXTRA, encoding="utf-8")
    return repo, m, commit_all(repo, "另有 capX、reqX")


def edit(m, old, new):
    text = m.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    m.write_text(text.replace(old, new), encoding="utf-8")


@pytest.mark.parametrize("old, new, link", [
    (TO_CAP, TO_CAP.replace("cap0", "capX"), ("rel-svc0-cap0", "svc0", "capX")),
    ("arch:source :svc0 ; arch:target :req0 .", "arch:source :svc0 ; arch:target :reqX .", ("rel-svc0-req0", "svc0", "reqX")),
    (f":rel-svc0-cap0 a am4:Realization ; arch:inModel <{BASE}> ; {TO_CAP}\n",
     f":rel-svc0-capX a am4:Realization ; arch:inModel <{BASE}> ; {TO_CAP.replace('cap0', 'capX')}\n", ("rel-svc0-capX", "svc0", "capX")),
], ids=["改指已批能力", "改指已批需求", "删旧关系新IRI"])
@pytest.mark.parametrize("whole", [False, True], ids=["逐个批", "整模型批"])
def test_a4_link_retargeted_after_approval_bad(tmp_path, monkeypatch, old, new, link, whole):
    """两端元素都批过（逐个批，或两个关口都批整个模型），批后只改连线指向另一个已批的元素，或删掉旧关系用新 IRI 连过去：
    元素都没变，合并检查按 G4-4 放行，发布检查报这条连线。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, m, ev = relink_repo(tmp_path / "r")
    approve_requirements(repo, ev, [BASE] if whole else REQX)
    approve_requirements(repo, ev, [BASE] if whole else ARCHX, gate="GateArchitecture", hour=11)
    check = lambda: lifecycle.release_problems(str(repo), BASE + "r0")
    assert check() == []
    edit(m, old, new)
    commit_all(repo, "批后只改连线")
    assert check() == link_gaps(link)


def test_a4_link_only_new_end_approved_bad(tmp_path, monkeypatch):
    """先改连线、再只单批新的一端 capX：另一端 svc0 的批准里没有这份连线，仍报；svc0 也重批之后才没有缺口。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, m, ev = relink_repo(tmp_path / "r")
    approve_requirements(repo, ev, REQX)
    approve_requirements(repo, ev, ARCHX[:-1], gate="GateArchitecture", hour=11)
    check = lambda: lifecycle.release_problems(str(repo), BASE + "r0")
    edit(m, TO_CAP, TO_CAP.replace("cap0", "capX"))
    c2 = commit_all(repo, "改连线")
    assert check() == ["架构关口没批过现在这份内容：lifecycle-fixture:capX", *link_gaps(("rel-svc0-cap0", "svc0", "capX"))]
    approve_requirements(repo, c2, [BASE + "capX"], gate="GateArchitecture", hour=12)
    assert check() == link_gaps(("rel-svc0-cap0", "svc0", "capX"))
    approve_requirements(repo, c2, [BASE + "svc0"], gate="GateArchitecture", hour=13)
    assert check() == []


@pytest.mark.parametrize("old, new, link, first, then", [
    (TO_REQ, TO_REQ[:-1] + '; skos:prefLabel "批后改过"@zh .', ("rel-svc0-req0", "svc0", "req0"), ("GateRequirements", "req0"),
     ("GateArchitecture", "svc0")),
    (TO_REQ, TO_REQ.replace("req0", "reqX"), ("rel-svc0-req0", "svc0", "reqX"), ("GateRequirements", "reqX"), ("GateArchitecture", "svc0")),
    (TO_AC, TO_AC[:-1] + '; skos:prefLabel "批后改过"@zh .', ("rel-req0-ac0", "req0", "ac0"), ("GateRequirements", "ac0"),
     ("GateRequirements", "req0")),
], ids=["跨关口批后改连线", "跨关口改指需求", "同关口聚合批后改"])
def test_a4_link_reapproved_one_end_bad(tmp_path, monkeypatch, old, new, link, first, then):
    """两个关口都批过之后改一条连线，先只在 first 重批一端，仍报这条连线；then 那一端也重批才没有缺口。
    跨需求、架构两个关口的连线（服务到需求的实现，含改指另一条已批需求 reqX）只看架构端：只在需求关口重批需求端不算；
    同一关口的连线（需求到验收标准的聚合）两端都要：只重批验收标准不算。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, m, ev = relink_repo(tmp_path / "r")
    approve_requirements(repo, ev, REQX)
    approve_requirements(repo, ev, ARCHX, gate="GateArchitecture", hour=11)
    check = lambda: lifecycle.release_problems(str(repo), BASE + "r0")
    assert check() == []
    edit(m, old, new)
    c2 = commit_all(repo, "批后改连线")
    assert check() == link_gaps(link)
    for hour, (gate, x) in enumerate((first, then), 12):
        approve_requirements(repo, c2, [BASE + x], gate=gate, hour=hour)
        assert check() == ([] if hour == 13 else link_gaps(link)), (gate, x)


def split_repo(path):
    """docs/lifecycle.md 的 1.0 三个 PR 里前两个：(仓库, PR1 的提交, PR2 的提交)。PR1 只有需求和验收标准（与测试用例、结果），
    PR2 补上发布单元、应用、能力和三条连线；两个都还没批。"""
    init_repo(path)
    (path / "x").write_text("x")
    code = commit_all(path, "code")
    (path / "models" / "fx").mkdir(parents=True)
    m = path / "models" / "fx" / "m.ttl"
    full = fixture_model({"夹具": (f"pkg:github/example/repo@{code}#apps/quote", DIRECT)}, commit=code)
    later = (":r0 ", ":bc0 ", ":cap0 ", "rel-r0-bc0", "rel-bc0-req0", "rel-bc0-cap0")
    pr1_text = "".join(line for line in full.splitlines(True) if not any(x in line for x in later))
    assert ":req0 " in pr1_text and ":ac0 " in pr1_text and "rel-bc0-req0" not in pr1_text
    m.write_text(pr1_text, encoding="utf-8")
    pr1 = commit_all(path, "PR1 需求")
    m.write_text(full, encoding="utf-8")
    return path, pr1, commit_all(path, "PR2 架构")


def test_a4_split_requirements_then_architecture(tmp_path, monkeypatch):
    """docs/lifecycle.md 的 1.0 三个 PR 各点一次：在 PR1 上点需求关口，在 PR2 上点架构关口，就没有缺口。应用到需求的实现连线
    跨两个关口，只看架构端，需求那一端在 PR1 上批时还没有这条连线也不报。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, pr1, pr2 = split_repo(tmp_path / "r")
    approve_requirements(repo, pr1)
    approve_requirements(repo, pr2, ARCH0, gate="GateArchitecture", hour=11)
    assert lifecycle.release_problems(str(repo), BASE + "r0") == []


def test_a4_split_architecture_not_approved_bad(tmp_path, monkeypatch):
    """1.0 拆 PR，PR2 上没点架构关口、只在 PR2 上再点需求关口：应用和能力是缺口；需求端批过、含这条实现连线也不顶架构端。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, pr1, pr2 = split_repo(tmp_path / "r")
    approve_requirements(repo, pr1)
    approve_requirements(repo, pr2, hour=11)
    assert lifecycle.release_problems(str(repo), BASE + "r0") == arch_gaps("bc", "cap")


def test_a4_facts_after_approval_links_ok(tmp_path, monkeypatch):
    """两个关口都批过之后补测试结果、反馈（连到发布单元）、新的测试用例（验证连到已批的验收标准）：不在主链连线里，不用重批。"""
    monkeypatch.setattr(lifecycle, "run_tests", lambda *a: [])
    repo, ev = model_repo(tmp_path / "r")
    approve_requirements(repo, ev)
    approve_requirements(repo, ev, ARCH0, gate="GateArchitecture", hour=11)
    m = repo / "models" / "fx" / "m.ttl"
    text = m.read_text(encoding="utf-8")
    again = re.search(r":tr0 a [^\n]*\n", text).group().replace(":tr0 a", ":tr0b a").replace("2026-11-30T10:00:00Z", "2026-11-30T11:00:00Z")
    again += again.replace(":tr0b a", ":trNew a").replace(":tc0 ;", ":tcNew ;")
    m.write_text(text + again + "".join(f":{local} a {typ} ; arch:inModel <{BASE}> {rest} .\n" for local, typ, rest in (
        ("feedback1", "am4:Assessment", '; skos:prefLabel "反馈：十万太高"@zh'),
        ("rel-feedback1-about-r0", "am4:Association", "; arch:source :feedback1 ; arch:target :r0"),
        ("tcNew", "aisep:TestCase", '; skos:prefLabel "新测试"@zh'),
        ("rel-tcNew-ac0", "aisep:Verification", "; arch:source :tcNew ; arch:target :ac0"))), encoding="utf-8")
    commit_all(repo, "批后事实")
    assert lifecycle.release_problems(str(repo), BASE + "r0") == []


@pytest.fixture
def ready(template, tmp_path, monkeypatch):
    """main 上一个版本，需求与架构已批，代码能过测试；origin 是裸仓库，gh 是假的。"""
    t = Topo(template, tmp_path)
    quote_copy(t.root / "apps" / "quote")
    code = t.commit_all("code")
    t.write("models/fx/m.ttl", fixture_model({"自建直连": (f"pkg:github/example/repo@{code}#apps/quote", DIRECT)}, commit=code))
    ev = t.commit_all("model")
    t.approve("GateRequirements", [f"<{BASE}req0>", f"<{BASE}ac0>"], ev)
    t.approve("GateArchitecture", [f"<{x}>" for x in ARCH0], ev)
    t.push("main")
    gh = tmp_path / "gh"
    gh.write_text("#!/bin/sh\necho https://example.invalid/pr/1\n")
    gh.chmod(0o755)
    monkeypatch.setenv("AISEP_GH", str(gh))
    return t


def release_cmd(t, *args):
    p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "lifecycle.py"), "--repo", str(t.root), "release", "--release", BASE + "r0", *args],
                       capture_output=True, text=True)
    assert "Traceback" not in p.stderr, p.stderr
    return p.returncode, p.stdout + p.stderr


def approve_release(t, what):
    """在 prepare 出来的 worktree 里由样例人员批准；返回发布分支名。"""
    w = copy.copy(t)
    w.root = t.tmp / "wt"
    w.approve("GateRelease", [f"<{x}>" for x in what], at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    return w.git("rev-parse", "--abbrev-ref", "HEAD")


def test_a4_release_step(ready):
    """过了检查才准备分支；样例人员批的就是这个版本，才打标签。"""
    rc, out = release_cmd(ready, "--worktree", str(ready.tmp / "wt"))
    assert rc == 0, out
    rc, out = release_cmd(ready, "--branch", approve_release(ready, [BASE + "r0"]))
    assert rc == 0 and "release/" in ready.git("ls-remote", "--tags", "origin"), out


def test_a4_release_step_bad(ready):
    """批的不是这个版本：不打标签、不推送；主分支上测试没过、架构没批：不准备发布分支，缺口逐条一行打印，gaps= 等于条数。"""
    t = ready
    rc, out = release_cmd(t, "--worktree", str(t.tmp / "wt"))
    assert rc == 0, out
    before = t.git("ls-remote", "origin")
    rc, out = release_cmd(t, "--branch", approve_release(t, [BASE]))
    assert rc == 1 and "批的不是这一个版本" in out and t.git("ls-remote", "origin") == before, out
    break_main(t, "测试没过")
    break_main(t, "架构没批")
    gaps = lifecycle.release_problems(str(t.root), BASE + "r0")
    assert len(gaps) >= 2 and any("最近一次测试结果不是通过" in g for g in gaps) and arch_gaps("bc")[0] in gaps, gaps
    was = t.git("branch", "--list", "approval/*")
    rc, out = release_cmd(t, "--worktree", str(t.tmp / "wt2"))
    assert rc == 1 and t.git("branch", "--list", "approval/*") == was and not (t.tmp / "wt2").exists(), out
    lines = [line for line in out.splitlines() if line.startswith(("[缺口]", "SUMMARY"))]
    assert lines == [f"[缺口] {g}" for g in gaps] + [f"SUMMARY release gaps={len(gaps)} result=FAIL"], out
    assert "release-check-failed" not in out, out



# 直接调 aisep.release（不经 lifecycle.py release）：prepare、publish 动手前同样跑 release-check

def recording_gh(t):
    """记下参数的假 gh：(路径, 参数文件)。"""
    log, p = t.tmp / "gh-args.json", t.tmp / "gh-rec"
    p.write_text(f"#!{sys.executable}\nimport json, sys\njson.dump(sys.argv[1:], open({str(log)!r}, 'w'))\n"
                 "print('https://example.invalid/pr/1')\n")
    p.chmod(0o755)
    return str(p), log


def break_main(t, case):
    """在 ready 的主分支上弄出一处缺口并推送；返回应报的那一条（测试没过只取文案里的一段）。"""
    m = "models/fx/m.ttl"
    if case == "测试没过":
        t.write(m, t.read(m).replace("VerdictPassed", "VerdictFailed"))
        t.commit_all(case)
        want = "最近一次测试结果不是通过"
    elif case == "架构没批":  # 更新的一条架构关口记录驳回了 bc0
        t.approve("GateArchitecture", [f"<{BASE}bc0>"], t.rev(), decision="Rejected", at="2026-11-20T12:00:00Z")
        want = arch_gaps("bc")[0]
    else:  # 批后改了主链上的一条连线
        old = "arch:source :bc0 ; arch:target :cap0 ."
        text = t.read(m)
        assert text.count(old) == 1
        t.write(m, text.replace(old, old[:-1] + '; skos:prefLabel "批后改过"@zh .'))
        t.commit_all(case)
        want = link_gaps(("rel-bc0-cap0", "bc0", "cap0"))[0]
    t.push("main")
    return want


def release_branch_at_main(t):
    """不经 prepare，在远端主分支头上拉发布批准分支，由样例人员批 r0；返回分支名。"""
    r = t.rev("refs/heads/main")
    name = f"approval/release-{r[:7]}-20261202000000"
    t.git("worktree", "add", "-q", "-b", name, str(t.tmp / "wt"), r)
    assert approve_release(t, [BASE + "r0"]) == name
    return name


def checklist_labels():
    """docs/lifecycle.md 第 6 节模板里的各项（冒号前的部分）。"""
    block = skeleton().split("## 6 发布清单模板", 1)[1].split("```", 2)[1]
    return [line.rstrip("：") for line in block.strip().splitlines()]


def test_a4_direct_release_step(ready):
    """数据合规时直接调 aisep.release：prepare 拉分支；批的就是这个版本，publish 打标签、推送；PR 说明带第 6 节的发布清单，
    发布单元（含包地址）、提交、release-check 的 SUMMARY 行已填。"""
    t = ready
    gh, log = recording_gh(t)
    prep = release.prepare(str(t.root), now=datetime.now(timezone.utc), release=BASE + "r0", worktree=str(t.tmp / "wt"))
    r = prep["evidence"]
    assert approve_release(t, [BASE + "r0"]) == prep["branch"]
    out = release.publish(str(t.root), prep["branch"], now=datetime.now(timezone.utc), gh=gh)
    assert out["tagCreated"] and out["tag"] in t.git("ls-remote", "--tags", "origin")
    args = json.loads(log.read_text())
    body = args[args.index("--body") + 1]
    labels = checklist_labels()
    assert len(labels) == 7 and all(f"\n{label}：" in body for label in labels), body
    purl = t.read("models/fx/m.ttl").split('aisep:packageUrl "', 1)[1].split('"', 1)[0]
    assert f"版本与发布单元：`{BASE}r0`（`{purl}`）\n" in body and f"提交（40 位）：{r}\n" in body, body
    assert "release-check 的 SUMMARY 行：`SUMMARY release-check gaps=0 result=PASS`" in body, body


@pytest.mark.parametrize("case", ["测试没过", "架构没批", "连线没批"])
@pytest.mark.parametrize("step", ["prepare", "publish"])
def test_a4_direct_release_step_bad(ready, step, case):
    """不经 lifecycle.py release、直接调 aisep.release：测试没过、架构没批、连线没批，prepare 不拉分支，
    publish 不打标签、不推送、不开 PR。"""
    t = ready
    want = break_main(t, case)
    gh, log = recording_gh(t)
    name = release_branch_at_main(t) if step == "publish" else None
    before, branches = t.git("ls-remote", "origin"), t.git("branch", "--list", "approval/*")
    with pytest.raises(release.ReleaseError) as e:
        if step == "prepare":
            release.prepare(str(t.root), now=datetime.now(timezone.utc), release=BASE + "r0", worktree=str(t.tmp / "wt"))
        else:
            release.publish(str(t.root), name, now=datetime.now(timezone.utc), gh=gh)
    assert e.value.reason == "release-check-failed" and any(want in p for p in e.value.problems), e.value.message
    assert t.git("ls-remote", "origin") == before and t.git("tag", "-l", "release/*") == "" and not log.exists()
    assert t.git("branch", "--list", "approval/*") == branches
    assert step == "publish" or not (t.tmp / "wt").exists()


def test_a4_direct_release_checklist_error_bad(ready, monkeypatch):
    """publish 的 PR 说明（含发布清单）在打标签、推送之前算好：算清单时出错，不打标签、不推送、不开 PR。
    打桩打在 aisep.release 上（它用 exec 另加载一份 lifecycle，与本文件的 lifecycle 不是同一个模块对象）。"""
    t = ready
    gh, log = recording_gh(t)
    name = release_branch_at_main(t)
    before = t.git("ls-remote", "origin")

    class Boom(Exception):
        pass

    def boom(*a, **k):
        raise Boom("清单算不出来")

    monkeypatch.setattr(release, "_checklist", boom)
    with pytest.raises(Boom):
        release.publish(str(t.root), name, now=datetime.now(timezone.utc), gh=gh)
    assert t.git("ls-remote", "origin") == before and t.git("tag", "-l", "release/*") == "" and not log.exists()

# ---------------------------------------------------------------- 密钥扫描规则（.gitleaks.toml）；样例拆开拼接，免得扫描器对这个文件误报

FAKE = "Zx8" + "kQ2" + "mW7"
SECRETS = ["密" + "码：" + FAKE, "数据库口" + "令是 " + FAKE, "postgres" + "://admin:" + FAKE + "@db.example.invalid/app",
           "redis" + "://:p@" + FAKE + "@127.0.0.1:6379"]
PLAIN = ["密码：由用户自己输入", "口令是 abababab", "postgres" + "://admin:${DB_PASSWORD}@db/app", "http" + "://127.0.0.1:8780/a@b",
         "https" + "://example.invalid/x:y@z"]


def secret_hits(text):
    """.gitleaks.toml 自己的两条规则命中的规则名（正则、取值、占位、熵按 gitleaks 的算法）。"""
    with open(os.path.join(ROOT, ".gitleaks.toml"), "rb") as f:
        rules = tomllib.load(f)["rules"]
    entropy = lambda s: -sum(s.count(c) / len(s) * math.log2(s.count(c) / len(s)) for c in set(s))
    return [r["id"] for r in rules for m in re.finditer(r["regex"], text)
            if any(k in text.lower() for k in r["keywords"]) and entropy(m[r["secretGroup"]]) > r.get("entropy", 0)
            and not any(re.search(p, m[r["secretGroup"]]) for al in r.get("allowlists", ()) for p in al["regexes"])]


def gitleaks_rc(tmp_path, text):
    (tmp_path / "s.txt").write_text(text + "\n", encoding="utf-8")
    return subprocess.run(["gitleaks", "dir", "--no-banner", "--redact=100", "--config", os.path.join(ROOT, ".gitleaks.toml"), str(tmp_path / "s.txt")],
                          capture_output=True).returncode


def test_secret_rules_plain_text(tmp_path):
    for text in PLAIN:
        assert secret_hits(text) == [] and not (shutil.which("gitleaks") and gitleaks_rc(tmp_path, text)), text


def test_secret_rules_bad(tmp_path):
    """中文口令、连接串里的口令：两条规则各自抓得到（CI 没装 gitleaks，按规则的正则查；本机装了就再真跑一遍）。"""
    for text in SECRETS:
        assert len(secret_hits(text)) == 1 and (not shutil.which("gitleaks") or gitleaks_rc(tmp_path, text) == 1), text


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


def phase_row(phase, edit):
    """把第 1 节表里「phase」那一行交给 edit 改，返回整份文本；断言只命中一行。"""
    text, n = re.subn(rf"(?m)^\| {phase} \|.*$", lambda m: edit(m.group(0)), skeleton())
    assert n == 1, phase
    return text


@pytest.mark.parametrize("phase", ["战略与组合", "架构与设计", "演进与退役"])
def test_a5_extra_cell_bad(phase):
    """某行多一根「|」：阶段名后多出一个空格子（其后各格全错位）、行尾多写一根，都只报这一行的格数，
    不再拿错位的格子判空、取步骤号（否则空格子会被当成「位置」是空的）。"""
    want = [f"断档：「{phase}」这一行有 9 格，表头有 8 格"]
    middle = phase_row(phase, lambda row: row.replace(" | ", " |  | ", 1))
    assert lifecycle.skeleton_problems(middle) == want
    assert lifecycle.skeleton_problems(phase_row(phase, lambda row: row + "|")) == want


@pytest.mark.parametrize("phase", ["需求", "编码与测试", "演进与退役"])
def test_a5_missing_cell_bad(phase):
    """某行少一格（去掉末格「主线步」、或去掉中间的「证据」）：只报格数，不报「是空的」，也不报主线缺哪几步。"""
    want = [f"断档：「{phase}」这一行有 7 格，表头有 8 格"]
    no_last = phase_row(phase, lambda row: row.rstrip().removesuffix("|").rsplit("|", 1)[0] + "|")
    no_middle = phase_row(phase, lambda row: "|".join(c for i, c in enumerate(row.split("|")) if i != 4))
    assert lifecycle.skeleton_problems(no_last) == want
    assert lifecycle.skeleton_problems(no_middle) == want


def test_a5_separator_width_not_counted():
    """表头下的分隔行格数和表头不同（GFM 要求相同，这里不查），不算断档。"""
    text, n = re.subn(r"(?m)^\| 阶段 \|.*\n\|---\|.*$", lambda m: m.group(0).split("\n")[0] + "\n|---|---|", skeleton())
    assert n == 1 and lifecycle.skeleton_problems(text) == []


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

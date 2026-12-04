"""ADM 向导（docs/specs/adm-wizard.md 第 4 节出口标准 E1–E6）。模型文件复制到 tmp_path 后再改，真实检出只读。"""
import glob, os, shutil, subprocess

import pytest

from conftest import PY, ROOT
from aisep import adm
from aisep.errors import AisepError

WB = "https://aisep.example/model/workbench/"


def copy_models(tmp_path):
    dst = tmp_path / "models"
    shutil.copytree(os.path.join(ROOT, "models"), dst)
    return dst


def files(models_dir):
    return sorted(glob.glob(os.path.join(models_dir, "**", "*.ttl"), recursive=True))


def append(path, ttl):
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n" + ttl)


def sections(result):
    return {s.split(" ", 1)[0]: (inv, gaps) for s, inv, gaps in result["sections"]}


def elements(rows):
    return {r["element"] for r in rows or []}


def gap_rows(result):
    return {(c["file"], r["element"]) for _, _, gaps in result["sections"] for c, rows in gaps for r in rows}


def test_e1_business_inventory_on_workbench(tmp_path):
    r = adm.run("02-business", "workbench", files(copy_models(tmp_path)))
    s = sections(r)
    assert "workbench:governanceSubdomain" in elements(s["1."][0])  # ddd:Subdomain 算能力
    assert elements(s["4."][0]) == {"workbench:gateApprovalFlow"}  # BPMN 流程不算 am4 流程
    assert elements(s["3."][0]) == {"workbench:approverRole"}
    assert s["2."][0] == []  # 价值流：空节


def test_e2_adding_missing_realization_removes_exactly_that_gap(tmp_path):
    m = copy_models(tmp_path)
    before = gap_rows(adm.run("02-business", "workbench", files(m)))
    gap = ("02-business-11-capability-no-requirement.rq", "workbench:governanceSubdomain")
    assert gap in before
    append(m / "workbench" / "am4.ttl", f"""
<{WB}rel-governanceSubdomain-realizes-reqApprovalProgress> a <https://meta.linked.archi/archimate4/onto#Realization> ;
    <https://meta.linked.archi/core#inModel> <{WB}> ;
    <https://meta.linked.archi/core#source> <{WB}governanceSubdomain> ;
    <https://meta.linked.archi/core#target> <{WB}reqApprovalProgress> .
""")
    after = gap_rows(adm.run("02-business", "workbench", files(m)))
    assert after == before - {gap}


def test_e3_adding_value_stream_fills_empty_section(tmp_path):
    m = copy_models(tmp_path)
    append(m / "workbench" / "am4.ttl", f"""
<{WB}vsApproval> a <https://meta.linked.archi/archimate4/onto#ValueStream> ;
    <https://meta.linked.archi/core#inModel> <{WB}> ;
    <http://www.w3.org/2004/02/skos/core#prefLabel> "从改动到合入"@zh .
""")
    s = sections(adm.run("02-business", "workbench", files(m)))
    assert elements(s["2."][0]) == {"workbench:vsApproval"}


def test_e4_cli_is_deterministic_and_writes_nothing():
    status = lambda: subprocess.run(["git", "-C", ROOT, "status", "--porcelain"], capture_output=True, text=True).stdout
    cmd = [PY, os.path.join(ROOT, "tools", "aisep.py"), "adm", "02-business", "--model", "workbench", "--deliverable"]
    s0 = status()
    a, b = (subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True) for _ in range(2))
    assert a.returncode == b.returncode == 0, a.stdout + a.stderr
    assert a.stdout == b.stdout
    assert "## 6. 待决问题与风险" in a.stdout and "<!-- 人工填写" in a.stdout  # 交付物带人写节的占位
    assert status() == s0


def test_e5_roadmap_on_workbench_is_empty_and_exits_zero(tmp_path):
    s = sections(adm.run("05-roadmap", "workbench", files(copy_models(tmp_path))))
    assert s["3."][0] == s["4."][0] == s["5."][0] == []
    p = subprocess.run([PY, os.path.join(ROOT, "tools", "aisep.py"), "adm", "05-roadmap", "--model", "workbench"],
                       cwd=ROOT, capture_output=True, text=True)
    assert p.returncode == 0 and "空节 3 个" in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("slug", ["workbench", "procurement"])
def test_e6_every_phase_runs(tmp_path, slug):
    fs = files(copy_models(tmp_path))
    for phase in adm.PHASES:
        r = adm.run(phase, slug, fs)
        assert r["problems"] == [] and r["sections"], phase
        adm.render(phase, slug, r, deliverable=True)
    assert all(c["source"] for c in adm.load_checks() if c["kind"] == "gap")
    assert {c["phase"] for c in adm.load_checks()} == set(adm.PHASES)


def test_failed_latest_result_shows_as_governance_gap(tmp_path):
    m = copy_models(tmp_path)
    key = ("governance-31-must-not-passed.rq", "workbench:acApprovedReleasePushed")
    assert key not in gap_rows(adm.run("governance", "workbench", files(m)))
    append(m / "workbench" / "verification.ttl", f"""
<{WB}trReleaseEndToEndProbe> a <https://aisep.example/ont/aisep#TestResult> ;
    <https://meta.linked.archi/core#inModel> <{WB}> ;
    <http://www.w3.org/2004/02/skos/core#prefLabel> "探针：更晚的一次失败"@zh ;
    <https://aisep.example/ont/aisep#resultOf> <{WB}tcReleaseEndToEnd> ;
    <https://aisep.example/ont/aisep#verdict> <https://aisep.example/ont/aisep#VerdictFailed> ;
    <http://www.w3.org/ns/prov#generatedAtTime> "2026-12-01T00:00:00Z"^^<http://www.w3.org/2001/XMLSchema#dateTime> .
""")
    assert key in gap_rows(adm.run("governance", "workbench", files(m)))


def test_aligned_subclasses_of_other_notations_are_not_gaps(tmp_path):
    """评审发现：bpmn:DataObject ⊑ am4:BusinessObject、ddd:Team ⊑ am4:BusinessActor，不能被当成 am4 元素报缺口。"""
    m = copy_models(tmp_path)
    append(m / "workbench" / "bpmn.ttl", f"""
<{WB}doProbe> a <https://meta.linked.archi/bpmn/onto#DataObject> ;
    <https://meta.linked.archi/core#inModel> <{WB}> ;
    <http://www.w3.org/2004/02/skos/core#prefLabel> "探针数据对象"@zh .
""")
    append(m / "workbench" / "ddd.ttl", f"""
<{WB}teamProbe> a <https://aisep.example/ont/ddd#Team> ;
    <https://meta.linked.archi/core#inModel> <{WB}> ;
    <http://www.w3.org/2004/02/skos/core#prefLabel> "探针团队"@zh .
""")
    fs = files(m)
    got = gap_rows(adm.run("03-data", "workbench", fs)) | gap_rows(adm.run("02-business", "workbench", fs))
    assert not {e for _, e in got} & {"workbench:doProbe", "workbench:teamProbe"}
    s = sections(adm.run("02-business", "workbench", fs))
    assert "workbench:teamProbe" not in elements(s["3."][0]) and "workbench:doProbe" not in elements(s["5."][0])


def test_unknown_model_and_malformed_check_are_errors(tmp_path):
    with pytest.raises(AisepError):
        adm.run("02-business", "no-such-model", files(copy_models(tmp_path)))
    d = tmp_path / "root" / "docs" / "queries" / "adm"
    d.mkdir(parents=True)
    (d / "02-business-99-bad.rq").write_text("# adm-phase: 02-business\n# section: 1. x\n# kind: gap\n# title: t\n"
                                             "SELECT ?element WHERE { VALUES ?model { <urn:x> } }\n", encoding="utf-8")
    with pytest.raises(AisepError):  # gap 缺 source
        adm.load_checks(str(tmp_path / "root"))


def test_out_refuses_models_via_symlink_or_case(tmp_path):
    """--out 不能经符号链接或改大小写写进 models/（PR #108 评审遗留）。"""
    link = tmp_path / "link"
    link.symlink_to(os.path.join(ROOT, "models"))
    base = [PY, os.path.join(ROOT, "tools", "aisep.py"), "adm", "05-roadmap", "--model", "workbench", "--out"]
    probe = os.path.join(ROOT, "models", "probe.md")
    assert not os.path.exists(probe), "开跑前 models/probe.md 已存在，先手工删掉"
    try:
        for target in (str(link / "probe.md"), os.path.join(ROOT, "Models", "probe.md")):
            p = subprocess.run(base + [target], cwd=ROOT, capture_output=True, text=True)
            assert p.returncode == 2, target + p.stdout + p.stderr
            assert not os.path.exists(probe)
    finally:  # 拦截失效时别把探针文件留在仓库里（issue #129）
        if os.path.exists(probe):
            os.remove(probe)
    ok = tmp_path / "out.md"
    p = subprocess.run(base + [str(ok)], cwd=ROOT, capture_output=True, text=True)
    assert p.returncode == 0 and ok.read_text(encoding="utf-8").startswith("# 路线图"), p.stdout + p.stderr


def test_check_option_runs_only_the_given_files(tmp_path):
    """--check 只跑给出的检查项文件，可在 docs/queries/adm/ 之外；阶段不符报错（issue #128）。"""
    base = [PY, os.path.join(ROOT, "tools", "aisep.py"), "adm", "02-business", "--model", "workbench"]
    src = os.path.join(ROOT, "docs", "queries", "adm", "02-business-11-capability-no-requirement.rq")
    probe = tmp_path / "02-business-98-probe.rq"
    probe.write_text(open(src, encoding="utf-8").read().replace("# title:", "# title: 探针", 1), encoding="utf-8")
    p = subprocess.run(base + ["--check", str(probe)], cwd=ROOT, capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "只跑了指定的检查项：`02-business-98-probe.rq`" in p.stdout
    assert "缺口：探针" in p.stdout and "workbench:governanceSubdomain" in p.stdout
    assert p.stdout.count("缺口：") == 1 and "已有" not in p.stdout  # 别的检查项（含清单查询）都没跑
    r = adm.run("02-business", "workbench", files(copy_models(tmp_path)), check_files=[src, str(probe)])
    assert r["only"] == ["02-business-11-capability-no-requirement.rq", "02-business-98-probe.rq"]
    assert len([c for _, _, gaps in r["sections"] for c, _ in gaps]) == 2
    other = os.path.join(ROOT, "docs", "queries", "adm", "01-vision-10-stakeholders.rq")
    p = subprocess.run(base + ["--check", other], cwd=ROOT, capture_output=True, text=True)
    assert p.returncode != 0 and "adm-phase 不是 02-business" in p.stderr, p.stdout + p.stderr


AM4, AISEP, ARCH = ("https://meta.linked.archi/archimate4/onto#", "https://aisep.example/ont/aisep#",
                    "https://meta.linked.archi/core#")


def _el(local, cls, label=None, priority=None):
    return (f"<{WB}{local}> a <{cls}> ; <{ARCH}inModel> <{WB}>"
            + (f' ; <http://www.w3.org/2004/02/skos/core#prefLabel> "{label}"@zh' if label else "")
            + (f" ; <{AISEP}priority> <{AISEP}{priority}>" if priority else "") + " .\n")


def _rel(local, cls, source, target):
    return f"<{WB}{local}> a <{cls}> ; <{ARCH}inModel> <{WB}> ; <{ARCH}source> <{WB}{source}> ; <{ARCH}target> <{WB}{target}> .\n"


def test_specifications_section_and_must_spec_gap(tmp_path):
    """规格（aisep:Specification 及模型自定子类）单列一节；Must 规格只认以它为源、以验收标准为目标的聚合（walkthrough 工具缺口 5）。"""
    m = copy_models(tmp_path)
    append(m / "workbench" / "verification.ttl",
           f"<{WB}SecuritySpecProbe> <http://www.w3.org/2000/01/rdf-schema#subClassOf> <{AISEP}Specification> .\n"
           + _el("reqOrgProbe", AM4 + "Requirement", "组织层需求探针", "Should")
           + _el("reqPlainProbe", AM4 + "Requirement", "别的需求探针", "Should")
           + _el("specAProbe", AISEP + "Specification", "规格甲", "Must")
           + _el("specBProbe", AISEP + "Specification", "规格乙", "Must")
           + _el("specCProbe", WB + "SecuritySpecProbe", "规格丙", "Must")
           + _el("acAProbe", AISEP + "AcceptanceCriterion", "验收甲", "Must")
           + _el("acBProbe", AISEP + "AcceptanceCriterion", "验收乙", "Must")
           + "".join(_rel(f"elab{s}Probe", AISEP + "Elaboration", "reqOrgProbe", f"spec{s}Probe") for s in "ABC")
           + _rel("aggAProbe", AM4 + "Aggregation", "specAProbe", "acAProbe")
           # 乙、丙只有别的关系连到验收标准：关联、验证、从验收标准指来的具体化与聚合、聚合到不是验收标准的需求
           + _rel("assocBProbe", AM4 + "Association", "specBProbe", "acBProbe")
           + _rel("verBProbe", AISEP + "Verification", "specBProbe", "acBProbe")
           + _rel("elabFromAcBProbe", AISEP + "Elaboration", "acBProbe", "specBProbe")
           + _rel("aggFromAcCProbe", AM4 + "Aggregation", "acBProbe", "specCProbe")
           + _rel("aggToReqCProbe", AM4 + "Aggregation", "specCProbe", "reqPlainProbe"))
    r = adm.run("requirements", "workbench", files(m))
    by = {s: (inv, gaps) for s, inv, gaps in r["sections"]}
    assert [s for s, _, _ in r["sections"]] == ["3. 需求", "3. 规格", "3. 验收标准"]
    specs = by["3. 规格"][0]
    assert [(x["element"], x["type"], x["具体化它的组织层需求"], x["优先级"]) for x in specs] == [
        ("workbench:specCProbe", "workbench:SecuritySpecProbe", "workbench:reqOrgProbe", "aisep:Must"),
        ("workbench:specAProbe", "aisep:Specification", "workbench:reqOrgProbe", "aisep:Must"),
        ("workbench:specBProbe", "aisep:Specification", "workbench:reqOrgProbe", "aisep:Must")]
    gaps = {c["file"]: elements(rows) for c, rows in by["3. 规格"][1]}
    assert gaps == {"requirements-16-must-spec-no-criterion.rq": {"workbench:specBProbe", "workbench:specCProbe"}}
    probes = {"workbench:specAProbe", "workbench:specBProbe", "workbench:specCProbe"}
    assert not elements(by["3. 需求"][0]) & probes and not elements(by["3. 验收标准"][0]) & probes  # 旧过滤没放宽
    assert "workbench:reqOrgProbe" in elements(by["3. 需求"][0])
    assert not {e for _, e in gap_rows(r) if e in probes} - {"workbench:specBProbe", "workbench:specCProbe"}
    vision = {s: inv for s, inv, _ in adm.run("01-vision", "workbench", files(m))["sections"]}
    assert not elements(vision["7. 高层需求"]) & probes
    lines = adm.render("requirements", "workbench", r).splitlines()
    i = lines.index("## 3. 规格")
    assert lines[i + 2:i + 9] == [
        "已有 3 个：", "",
        "| 元素 | 名称 | 类型 | 具体化它的组织层需求 | 优先级 |", "|---|---|---|---|---|",
        "| `workbench:specCProbe` | 规格丙 | `workbench:SecuritySpecProbe` | workbench:reqOrgProbe | aisep:Must |",
        "| `workbench:specAProbe` | 规格甲 | `aisep:Specification` | workbench:reqOrgProbe | aisep:Must |",
        "| `workbench:specBProbe` | 规格乙 | `aisep:Specification` | workbench:reqOrgProbe | aisep:Must |"]
    assert lines[i + 10:i + 13] == ["缺口：Must 规格没有聚合验收标准（requirements/template.md 第 4 节 规格—验收标准）",
                                    "- `workbench:specBProbe` 规格乙", "- `workbench:specCProbe` 规格丙"]


def test_specification_columns_are_as_is(tmp_path):
    """具体化列照实列：没有组织层需求具体化的规格照样列出、该列为空（由 EV15 报）；多条具体化并成一行；非 Must 不报缺口；
    聚合、验收标准、具体化都含子类；别的模型的规格不进本模型的清单与缺口。"""
    m = copy_models(tmp_path)
    append(m / "workbench" / "verification.ttl",
           _el("reqOrg1Probe", AM4 + "Requirement", "组织层一")
           + _el("reqOrg2Probe", AM4 + "Requirement", "组织层二")
           + _el("specDProbe", AISEP + "Specification", "规格丁")
           + _el("specEProbe", AISEP + "Specification", "规格戊", "Should")
           + _el("specFProbe", AISEP + "Specification", "规格己", "Could")
           + _el("acDProbe", AISEP + "AcceptanceCriterion", "验收丁", "Must")
           + _rel("elabDProbe", AISEP + "Elaboration", "acDProbe", "specDProbe")  # 源是验收标准：不算组织层需求
           + _rel("elabFDProbe", AISEP + "Elaboration", "specFProbe", "specDProbe")  # 源是规格：同上
           + _rel("assocDProbe", AM4 + "Association", "reqOrg1Probe", "specDProbe")  # 只认具体化，关联、普通聚合不算
           + _rel("aggDProbe", AM4 + "Aggregation", "reqOrg2Probe", "specDProbe")
           + _rel("elabE1Probe", AISEP + "Elaboration", "reqOrg2Probe", "specEProbe")
           + _rel("elabE2Probe", AISEP + "Elaboration", "reqOrg1Probe", "specEProbe")
           # 「含子类」：G 经 am4:Composition、H 经模型自定的聚合子类、I 聚合到模型自定的验收标准子类，都算已聚合，不报
           + "".join(f"<{WB}{c}Probe> <http://www.w3.org/2000/01/rdf-schema#subClassOf> <{p}> .\n" for c, p in (
               ("Aggregation", AM4 + "Aggregation"), ("Criterion", AISEP + "AcceptanceCriterion"),
               ("Elaboration", AISEP + "Elaboration")))
           + _el("acGProbe", WB + "CriterionProbe", "验收 I", "Must")
           + "".join(_el(f"spec{s}Probe", AISEP + "Specification", f"规格{s}", "Must") for s in "GHI")
           + _rel("compGProbe", AM4 + "Composition", "specGProbe", "acDProbe")
           + _rel("aggHProbe", WB + "AggregationProbe", "specHProbe", "acDProbe")
           + _rel("aggIProbe", AM4 + "Aggregation", "specIProbe", "acGProbe")
           # J 只被 Goal 具体化（源不是需求）：该列为空；K 经模型自定的具体化子类：算具体化；L 没有任何入边：该列为空
           + _el("goalProbe", AM4 + "Goal", "目标探针")
           + "".join(_el(f"spec{s}Probe", AISEP + "Specification", f"规格{s}") for s in "JKL")
           + _rel("elabJProbe", AISEP + "Elaboration", "goalProbe", "specJProbe")
           + _rel("elabKProbe", WB + "ElaborationProbe", "reqOrg1Probe", "specKProbe"))
    # 别的模型里的 Must 规格：不进 workbench 的清单与缺口
    append(m / "procurement" / "verification.ttl",
           "<https://aisep.example/model/procurement/specOtherProbe> a <https://aisep.example/ont/aisep#Specification> ;"
           " <https://meta.linked.archi/core#inModel> <https://aisep.example/model/procurement/> ;"
           " <https://aisep.example/ont/aisep#priority> <https://aisep.example/ont/aisep#Must> .\n")
    r = adm.run("requirements", "workbench", files(m))
    by = {s: (inv, gaps) for s, inv, gaps in r["sections"]}
    assert [(x["element"], x["具体化它的组织层需求"], x["优先级"]) for x in by["3. 规格"][0]] == [
        ("workbench:specDProbe", "", ""),
        ("workbench:specEProbe", "workbench:reqOrg1Probe、workbench:reqOrg2Probe", "aisep:Should"),
        ("workbench:specFProbe", "", "aisep:Could"),
        ("workbench:specGProbe", "", "aisep:Must"), ("workbench:specHProbe", "", "aisep:Must"),
        ("workbench:specIProbe", "", "aisep:Must"), ("workbench:specJProbe", "", ""),
        ("workbench:specKProbe", "workbench:reqOrg1Probe", ""), ("workbench:specLProbe", "", "")]
    assert [rows for _, rows in by["3. 规格"][1]] == [[]]
    assert "| `workbench:specDProbe` | 规格丁 | `aisep:Specification` |  |  |" in \
        adm.render("requirements", "workbench", r).splitlines()

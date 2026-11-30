"""ADR-036: the root of a model is configurable (models/roots.json); an IRI under no registered root is a Violation, and
a PR may not move or drop the root of a model the target branch uses. Every model here is a throwaway copy."""
import json, os
from datetime import datetime, timezone

import pytest

from conftest import commit_all, git, init_repo, run_cli
from fixtures.topology import GOV, Topo
from aisep import actions, approval, core, diff, gitio, layout, layout_write, mergecheck, roots, tools, views, write_tools as W
from aisep.errors import AisepError

ROOT = "https://example.org/models/"
E = ROOT + "ent/"
OLD = "https://aisep.example/model/procurement/"
MAIN = "refs/heads/main"
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
PFX = """@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix arch: <https://meta.linked.archi/core#> .
@prefix am4: <https://meta.linked.archi/archimate4/onto#> .
@prefix am4vp: <https://meta.linked.archi/archimate4/viewpoints#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix aisep: <https://aisep.example/ont/aisep#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix prov: <http://www.w3.org/ns/prov#> .
"""


def ent(base=E):
    return PFX + f"""@prefix : <{base}> .
<{base}> a arch:Model ; skos:prefLabel "样例企业"@zh .
:g a am4:Goal ; arch:inModel <{base}> ; skos:prefLabel "目标"@zh .
:boss a arch:Stakeholder ; arch:inModel <{base}> ; skos:prefLabel "样例人员（假）"@zh .
"""


def config(**models):
    return json.dumps({"models": {s: {"root": r, "purpose": "测试"} for s, r in models.items()}})


def put(root, rel, text):
    os.makedirs(os.path.dirname(os.path.join(str(root), rel)), exist_ok=True)
    with open(os.path.join(str(root), rel), "w", encoding="utf-8") as f:
        f.write(text)


@pytest.fixture
def mixed(repo):
    put(repo, roots.FILE, config(ent=ROOT))
    put(repo, "models/ent/am4.ttl", ent())
    commit_all(repo, "ent")
    return repo


def cfg(repo):
    return tools.Config(allow_roots=(str(repo.parent),), repo=str(repo))


def red(repo, ref=None):
    g = tools.model_gate(cfg(repo), ref=ref)
    return [f["message"] for f in g["findings"] if f["severity"] == "Violation"]


# ---------------------------------------------------------------- gate

@pytest.mark.parametrize("ref", [None, "HEAD"])
def test_old_and_new_root_together_pass_the_gate(mixed, ref):
    assert red(mixed, ref) == []
    rc, out, _ = run_cli(mixed, "gate")
    assert rc == 0 and "result=PASS" in out


def add(repo, text):
    put(repo, "models/ent/x.ttl", PFX + f"@prefix : <{E}> .\n" + text)
    return red(repo)


@pytest.mark.parametrize("text, want", [
    (f'<https://example.org/other/ent/x> a am4:Goal ; arch:inModel <{E}> ; skos:prefLabel "外根"@zh .', "IRI is not under a registered"),
    (f'<{ROOT}crm/x> a am4:Goal ; arch:inModel <{E}> ; skos:prefLabel "没登记的模型"@zh .', "IRI is not under a registered"),
    (f'<https://aisep.example/model/ent/x> a am4:Goal ; arch:inModel <{E}> ; skos:prefLabel "走回旧根"@zh .', "IRI is not under a registered"),
    (f':x a am4:Goal ; arch:inModel <{ROOT}crm/> ; skos:prefLabel "所属模型没登记"@zh .', f"{ROOT}crm/: IRI is not under"),
    (':x a am4:Goal ; skos:prefLabel "缺所属模型"@zh .', "has no arch:inModel"),
    (f':Own a owl:Class . :x a :Own ; arch:inModel <{E}> ; skos:prefLabel "自造类型"@zh .', "exactly one declared element class"),
], ids=["other-root", "other-slug", "default-root", "in-model", "missing-in-model", "own-type"])
def test_gate_refuses(mixed, text, want):
    assert any(want in m for m in add(mixed, text))


def test_gate_refuses_an_unregistered_root_without_a_config_file(repo):
    put(repo, "models/ent/am4.ttl", ent())
    put(repo, "models/procurement/x.ttl", PFX + f'<{E}x> a am4:Goal ; skos:prefLabel "缺所属模型"@zh .')
    bad = red(repo)
    assert all(any(m.startswith(f"{E}{x}: IRI is not under") for m in bad) for x in ("", "g", "x"))


@pytest.mark.parametrize("text", [
    '{"models": {}, "models": {}}', '{"default": "https://example.org/"}', config(ent="http://example.org/models/"),
    config(ent=ROOT, crm=ROOT + "ent/"), "[" * 100000,
], ids=["duplicate", "key", "http", "inside-other", "deep"])
def test_bad_config_is_refused(mixed, text):
    put(mixed, roots.FILE, text)
    assert any(m.startswith(roots.FILE) for m in red(mixed))


def test_config_as_symlink_is_refused(mixed):
    os.remove(mixed / roots.FILE)
    (mixed.parent / "outside.json").write_text(config(ent=ROOT))
    os.symlink(mixed.parent / "outside.json", mixed / roots.FILE)
    c = commit_all(mixed, "link")
    assert any(m.startswith(roots.FILE) for m in red(mixed))
    with pytest.raises(AisepError):
        roots.at(str(mixed), c)


# ---------------------------------------------------------------- every reader and writer that used the constant

def test_read_tools_on_a_registered_root(mixed):
    c = cfg(mixed)
    for model in ("ent", E, E[:-1]):
        assert tools.model_gate(c, model=model, ref="HEAD")["result"] == "PASS"
        assert [m["slug"] for m in views.model_list_views(c, model=model)["models"]] == ["ent"]
        assert diff.model_diff(c, "HEAD", base="HEAD~1", model=model)["changedElementCount"] == 2  # :g, :boss
    assert [m["model"] for m in views.model_list_views(c)["models"]] == [OLD, E]
    assert tools.model_impact(c, "ent:g")["focus"]["iri"] == E + "g"
    with tools.loaded(c) as (ctx, _):
        assert core.short(E + "g") == "ent:g" and core.expand(ctx, "procurement:supplier") == OLD + "supplier"
    with pytest.raises(AisepError) as e:
        tools.model_gate(c, model=ROOT + "crm/")
    assert e.value.code == "INVALID_ARGUMENT"
    rc, out, _ = run_cli(mixed, "adm", "01-vision", "--model", "ent")
    assert rc == 0 and "ent:g" in out
    rc, out, _ = run_cli(mixed, "diagram", "--uml", "list", "--model", "ent")
    assert rc == 0 and "SUMMARY" in out


def test_write_tools_mint_under_the_registered_root(mixed):
    c = cfg(mixed)
    git(mixed, "checkout", "-q", "-b", "feat")
    r = W.model_add_element(c, E, "am4:Goal", "新目标", slug="g2")
    assert r["iri"] == E + "g2" and r["file"].startswith("models/ent/")
    assert W.model_add_relationship(c, "am4:Influence", E + "g2", E + "g")["iri"].startswith(E + "rel-")
    W.model_set_labels(c, E + "g2", definition="说明")
    W.model_set_attributes(c, E + "g2", set=[{"predicate": "skos:note", "value": {"value": "备注", "lang": "zh"}}])
    W.model_add_view(c, "ent", "goals", "am4vp:MotivationViewpoint", "目标视图", members=[E + "g"])
    W.model_update_view_members(c, E + "view-goals", add=[E + "g2"])
    W.model_remove(c, E + "boss")
    assert red(mixed) == []
    commit_all(mixed, "written")
    text = {"format": layout.FORMAT, "view": E + "view-goals", "nodes": {E + "g": {"x": 0, "y": 0, "w": 168, "h": 54}}}
    layout_write.view_set_layout(c, E + "view-goals", "feat", text, "absent")
    with tools.loaded(c) as (ctx, source):
        assert views._layout_of(ctx, source, E + "view-goals")[0]["source"] == "file"
    g = tools.model_gate(c)
    assert g["result"] == "PASS" and any(f["rule"] == "layout-incomplete" for f in g["findings"])  # read, not orphaned
    assert W.model_add_element(c, "procurement", "am4:Goal", "旧根目标", slug="g9")["iri"] == OLD + "g9"


def test_action_iri_parameter_on_a_registered_root(mixed):
    git(mixed, "checkout", "-q", "-b", "feat")
    with pytest.raises(AisepError) as e:
        actions.model_apply_action(cfg(mixed), "remove-element", {"iri": ROOT + "crm/x"}, dryRun=True)
    assert e.value.details["rejectedFields"] == ["params.iri"]
    assert E + "boss" in json.dumps(actions.model_apply_action(cfg(mixed), "remove-element", {"iri": E + "boss"}, dryRun=True))


# ---------------------------------------------------------------- merge check

@pytest.fixture
def t(template, tmp_path):
    topo = Topo(template, tmp_path)
    topo.write(roots.FILE, config(ent=ROOT))
    topo.write("models/ent/am4.ttl", ent())
    topo.base = topo.commit_all("ent on main")
    topo.checkout("main", new="feat/x")
    return topo


def reasons(t, h):
    return [p["reason"] for p in mergecheck.merge_check(str(t.root), h, MAIN, head_ref="feat/x", now=NOW)]


def test_merge_check_accepts_a_new_root_with_its_model(t):
    t.write(roots.FILE, config(ent=ROOT, crm="https://example.org/crm/"))
    t.write("models/crm/am4.ttl", ent("https://example.org/crm/crm/"))
    assert reasons(t, t.commit_all("register crm")) == []


def _drop(t):
    os.remove(t.path(roots.FILE))


def _on_main(t, change):
    t.checkout("main")
    change()
    t.commit_all("main moves on")
    t.git("checkout", "-q", "-B", "feat/x")


def _drop_with_model(t):  # on main the model has no member yet: "in use" is also its files under models/<slug>/
    _on_main(t, lambda: t.write("models/ent/am4.ttl", ent().split(":g a ")[0]))
    _drop(t)
    t.git("rm", "-rq", "models/ent")


def _move(t):
    t.write(roots.FILE, config(ent="https://example.org/moved/"))
    t.write("models/ent/am4.ttl", ent("https://example.org/moved/ent/"))


def _move_dir(t):  # on main the files of model ent are in models/ent2/: "in use" is also what arch:inModel names
    _on_main(t, lambda: t.git("mv", "models/ent", "models/ent2"))
    _move(t)
    t.git("rm", "-qf", "models/ent2/am4.ttl")


def _register_a_default_model(t):
    t.write(roots.FILE, config(ent=ROOT, procurement=ROOT))


@pytest.mark.parametrize("change, gate_red", [(_drop, True), (_drop_with_model, False), (_move, False), (_move_dir, False),
                                              (_register_a_default_model, True)])
def test_merge_check_refuses_changing_a_root_in_use(t, change, gate_red):
    change(t)
    rs = reasons(t, t.commit_all("change"))
    assert "model-root-changed" in rs and ("merge-result-gate-failed" in rs) == gate_red


def test_post_merge_verify_refuses_changing_a_root_in_use(t):
    _on_main(t, lambda: t.write("models/procurement/extra.ttl", ""))  # the parents are not [T, H]: the full analysis runs
    _move(t)
    h = t.commit_all("change")
    t.git("checkout", "-q", "main")
    t.git("merge", "-q", "--no-ff", "-m", "merge", h)
    m = t.git("rev-parse", "HEAD").strip()
    rs = [p["reason"] for p in mergecheck.post_merge_verify(str(t.root), m, t.base, h, head_ref="feat/x", now=NOW)]
    assert "model-root-changed" in rs


@pytest.mark.parametrize("name", ["Roots.json", "ROOTS.JSON"])
def test_config_under_another_case_is_not_the_config(repo, name):
    put(repo, f"models/{name}", config(ent=ROOT))
    assert roots.load(str(repo)).models == {}


def record(t, base, evidence):
    local = f"approval-20261120110000-architecture-{evidence[:7]}"
    t.write(f"models/ent/governance/{local}.ttl", PFX + f"""@prefix : <{base}> .
:{local} a aisep:ApprovalRecord ; arch:inModel <{E}> ; skos:prefLabel "样例批准（假人员）"@zh ;
    aisep:gate aisep:GateArchitecture ; aisep:decision aisep:DecisionApproved ; aisep:approvedBy <{E}boss> ;
    aisep:approves <{E}g> ; aisep:evidence "{evidence}" ; prov:generatedAtTime "2026-11-20T11:00:00Z"^^xsd:dateTime .
""")
    return t.commit_all("record", trailers=[f"AISEP-Evidence: {evidence}"])


def test_approval_commit_shape_uses_the_root_of_its_own_commit(t):
    t.write("models/ent/am4.ttl", ent().replace("目标", "新目标"))
    ev = t.commit_all("content")
    ok = record(t, E, ev)
    assert mergecheck.approval_commit_problems(str(t.root), ev, ok) == [] and reasons(t, ok) == []
    t.write("models/ent/am4.ttl", ent().replace("目标", "偷改"))
    t.commit_all("merge it, then change an approved element without approval")
    t.git("update-ref", MAIN, ok)
    assert reasons(t, t.rev()) == ["unapproved-change-to-approved"]


def test_approval_commit_with_the_record_under_the_default_root_is_refused(t):
    t.write("models/ent/am4.ttl", ent().replace("目标", "新目标"))
    ev = t.commit_all("content")
    bad = record(t, "https://aisep.example/model/ent/", ev)
    assert [p["reason"] for p in mergecheck.approval_commit_problems(str(t.root), ev, bad)] == ["not-approval-commit"]


def test_record_approval_names_the_record_under_the_registered_root(t):
    t.write("models/ent/am4.ttl", ent().replace("目标", "新目标"))
    head = t.commit_all("content")
    r = approval.governance_record_approval(
        tools.Config(allow_roots=(str(t.tmp),)), model=E, gate="GateArchitecture", decision="Approved", approvedBy=E + "boss",
        approves=[E + "g"], branch="feat/x", headCommit=head, repo=str(t.root), now=NOW)
    assert r["approval"]["iri"].startswith(E + "approval-") and r["approval"]["file"].startswith("models/ent/governance/")
    assert reasons(t, r["commit"]) == []

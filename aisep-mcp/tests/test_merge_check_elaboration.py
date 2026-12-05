"""The G4-4 exception for aisep:Elaboration (Albert 2026-12-05; ADR-016 and ADR-019 补记; docs/mcp-interface.md §5.8
step 6, §5.9 "对象的比较范围"): an elaboration is part of what its target specification means, so it is folded into
the specification's signature. Re-sourcing it, deleting it and adding a new one from another requirement, or adding a
second one makes an Approved specification "modified" — merge_check wants it re-approved (check 6) and an approval
whose evidence predates such a change on main drifts (check 7). Every other relationship stays under G4-4: changing a
specification's aggregation of its acceptance criteria or an association of it still needs no re-approval.

Baseline (on main, after Topo's own baseline): two organizational requirements, specification :specX elaborated by
:reqOrgA (:elabX), aggregating :acX; :acY under :reqOrgB; :assocX from :reqOrgB to :specX (the specification is a
target of a relationship that is not an elaboration); :specX Approved on main."""
from datetime import datetime, timezone

import pytest

from fixtures.topology import M, PREFIXES, Topo

from aisep import diff, mergecheck
from aisep.tools import Config

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
MAIN = "refs/heads/main"
SPEC = "models/procurement/spec.ttl"
ELAB = "models/procurement/elab.ttl"
ELABORATION = "https://aisep.example/ont/aisep#Elaboration"
SPEC_X = M + "specX"


def _el(local, typ, label, extra=""):
    return f"\n:{local} a {typ} ;\n    arch:inModel <{M}> ;\n    skos:prefLabel \"{label}\"@zh{extra} .\n"


def _rel(local, typ, src, tgt, extra=""):
    return f"\n:{local} a {typ} ;\n    arch:inModel <{M}> ;\n    arch:source :{src} ; arch:target :{tgt}{extra} .\n"


SPEC_TTL = (PREFIXES
            + _el("reqOrgA", "am4:Requirement", "组织层需求甲") + _el("reqOrgB", "am4:Requirement", "组织层需求乙")
            + _el("specX", "aisep:Specification", "规格X", " ;\n    aisep:priority aisep:Should")
            + _el("acX", "aisep:AcceptanceCriterion", "验收X") + _el("acY", "aisep:AcceptanceCriterion", "验收Y")
            + _rel("aggX", "am4:Aggregation", "specX", "acX") + _rel("aggY", "am4:Aggregation", "reqOrgB", "acY")
            + _rel("assocX", "am4:Association", "reqOrgB", "specX"))


def _baseline(t, elab_type="aisep:Elaboration", schema="", module=None, approve=("specX",)):
    """Write the baseline on main (the elaboration in its own file) and approve `approve` there. Returns its commit."""
    t.checkout("main")
    t.write(SPEC, SPEC_TTL + schema)
    t.write(ELAB, PREFIXES + _rel("elabX", elab_type, "reqOrgA", "specX"))
    if module:
        t.write(*module, "a")
    e = t.commit_all("specification :specX elaborated by :reqOrgA")
    if approve:
        t.approve("GateRequirements", list(approve), evidence=e, at="2026-11-19T14:00:00Z",
                  local="approval-20261119140000-requirements-spec")
    t.checkout("main", new="feat/x")
    return e


def _edit(t, rel, old, new, msg):
    txt = t.read(rel)
    assert txt.count(old) == 1, (rel, old)
    t.write(rel, txt.replace(old, new))
    return t.commit_all(msg)


def check(t, head):
    return mergecheck.merge_check(str(t.root), head, MAIN, head_ref="feat/x", now=NOW)


def hits(problems, reason, iri=SPEC_X):
    return [p for p in problems if p["reason"] == reason and p.get("iri") == iri]


# the three ways of moving or adding what a specification answers to
CHANGES = {
    "resource-source": lambda t: _edit(t, ELAB, "arch:source :reqOrgA", "arch:source :reqOrgB", "re-source :elabX"),
    "delete-and-add": lambda t: (t.write(ELAB, PREFIXES + _rel("elabX2", "aisep:Elaboration", "reqOrgB", "specX")),
                                 t.commit_all("replace :elabX by :elabX2 from :reqOrgB"))[1],
    "second-elaboration": lambda t: (t.write(ELAB, _rel("elabX2", "aisep:Elaboration", "reqOrgB", "specX"), "a"),
                                     t.commit_all("add :elabX2 from :reqOrgB"))[1],
    # the same requirement once more: "one more elaboration" counts even when the set of requirements is unchanged
    "second-from-same-source": lambda t: (t.write(ELAB, _rel("elabX3", "aisep:Elaboration", "reqOrgA", "specX"), "a"),
                                          t.commit_all("add :elabX3, again from :reqOrgA"))[1],
}


@pytest.fixture
def t(template, tmp_path):
    return Topo(template, tmp_path)


@pytest.mark.parametrize("change", sorted(CHANGES))
def test_elaboration_change_needs_reapproval_of_the_specification(t, change):
    _baseline(t)
    h = CHANGES[change](t)
    p = check(t, h)
    assert hits(p, "unapproved-change-to-approved"), p
    assert {x["reason"] for x in p} == {"unapproved-change-to-approved"}, p  # nothing else wrong with the fixture


@pytest.mark.parametrize("change", sorted(CHANGES))
def test_elaboration_change_with_covering_record_passes(t, change):
    _baseline(t)
    h = CHANGES[change](t)
    a, _, _ = t.approve("GateRequirements", ["specX"], evidence=h)
    assert check(t, a) == []


def test_reapproving_the_requirement_does_not_cover_the_specification(t):
    """The covering record must name the specification: approving the new source requirement alone is not enough."""
    _baseline(t)
    h = CHANGES["resource-source"](t)
    a, _, _ = t.approve("GateRequirements", ["reqOrgB"], evidence=h)
    assert hits(check(t, a), "unapproved-change-to-approved")


# G4-4 unchanged for every other relationship that has the specification as an endpoint
OTHER = {
    "aggregation-replaced": lambda t: _edit(t, SPEC, ":aggX a am4:Aggregation", ":aggX2 a am4:Aggregation",
                                            "replace :aggX by :aggX2"),
    "aggregation-added": lambda t: (t.write(SPEC, _rel("aggX3", "am4:Aggregation", "specX", "acY"), "a"),
                                    t.commit_all("add :aggX3 from :specX to :acY"))[1],
    "association-resourced": lambda t: _edit(t, SPEC, "arch:source :reqOrgB ; arch:target :specX",
                                             "arch:source :reqOrgA ; arch:target :specX", "re-source :assocX"),
    "association-retargeted": lambda t: _edit(t, SPEC, "arch:source :reqOrgB ; arch:target :specX",
                                              "arch:source :reqOrgB ; arch:target :acY", "move :assocX off :specX"),
    "requirement-aggregation-added": lambda t: (t.write(SPEC, _rel("aggR", "am4:Aggregation", "reqOrgB", "specX"), "a"),
                                                t.commit_all("add a plain aggregation :reqOrgB -> :specX"))[1],
    "association-replaced": lambda t: _edit(t, SPEC, ":assocX a am4:Association", ":assocX2 a am4:Association",
                                            "replace :assocX by :assocX2"),
    "elaboration-relabelled": lambda t: _edit(t, ELAB, "arch:target :specX .",
                                              "arch:target :specX ;\n    skos:prefLabel \"具体化X\"@zh .",
                                              "label :elabX"),
}


@pytest.mark.parametrize("change", sorted(OTHER))
def test_other_relationships_of_the_specification_stay_under_g4_4(t, change):
    _baseline(t)
    h = OTHER[change](t)
    assert check(t, h) == []


def test_model_file_subclass_of_elaboration_counts(t):
    _baseline(t, elab_type=":OrgElaboration",
              schema="\n:OrgElaboration <http://www.w3.org/2000/01/rdf-schema#subClassOf> aisep:Elaboration ;\n"
                     "    skos:prefLabel \"组织具体化\"@zh .\n")
    h = CHANGES["resource-source"](t)
    assert hits(check(t, h), "unapproved-change-to-approved")


def test_module_subclass_of_elaboration_counts(t):
    """A subclass declared in a module is only known to the merge check's class closure (model_diff does not load the
    ontology); the merge check must still fold it."""
    mod = ("modules/ext-verification/onto.ttl",
           "\naisep:ProbeElaboration rdfs:subClassOf aisep:Elaboration ;\n"
           "    skos:prefLabel \"探针具体化\"@zh , \"Probe elaboration\"@en .\n")
    _baseline(t, elab_type="aisep:ProbeElaboration", module=mod)
    h = CHANGES["resource-source"](t)
    assert hits(check(t, h), "unapproved-change-to-approved")
    # covered: the evidence snapshot is folded with the same closure as M, so the approval does not drift (check 7)
    a, _, _ = t.approve("GateRequirements", ["specX"], evidence=h)
    assert not [p for p in check(t, a) if p["reason"] in ("unapproved-change-to-approved", "approved-content-drifted")]


def test_module_subclass_declared_only_in_the_pr_counts(t):
    """The subclass is declared by the PR itself (only M's closure knows it) and used for a second elaboration of the
    Approved :specX: the merge check folds it by the closure of T and M, not T alone."""
    _baseline(t)
    t.write("modules/ext-verification/onto.ttl",
            "\naisep:LateElaboration rdfs:subClassOf aisep:Elaboration ;\n"
            "    skos:prefLabel \"后加具体化\"@zh , \"Late elaboration\"@en .\n", "a")
    t.write(ELAB, _rel("elabLate", "aisep:LateElaboration", "reqOrgB", "specX"), "a")
    h = t.commit_all("declare aisep:LateElaboration and hang :specX under :reqOrgB with it")
    p = check(t, h)
    assert hits(p, "unapproved-change-to-approved"), p
    assert {x["reason"] for x in p} == {"unapproved-change-to-approved"}, p


def test_fold_goes_into_the_target_only(t):
    """Both source requirements are Approved too: re-sourcing :elabX changes :specX only, so a record covering :specX
    alone is enough (G4-4 still holds for the requirements at the source end)."""
    _baseline(t, approve=("reqOrgA", "reqOrgB", "specX"))
    h = CHANGES["resource-source"](t)
    assert {x.get("iri") for x in check(t, h)} == {SPEC_X}
    a, _, _ = t.approve("GateRequirements", ["specX"], evidence=h)
    assert check(t, a) == []


def test_whole_model_approval_still_reports_the_model(t):
    _baseline(t, approve=(f"<{M}>",))
    h = CHANGES["resource-source"](t)
    assert hits(check(t, h), "unapproved-change-to-approved", iri=M)


@pytest.mark.parametrize("main_touches", ["source", "label"])
def test_approved_specification_drifts_when_main_re_sources_its_elaboration(t, main_touches):
    """Check 7: the PR approves :specX (unchanged on the branch); main then re-sources :elabX → the evidence snapshot
    and M differ for :specX. Positive twin: main only labels :elabX."""
    _baseline(t)
    h = t.add_element("newThing", "新东西")
    a, _, _ = t.approve("GateRequirements", ["specX", "newThing"], evidence=h)
    t.checkout("main")
    if main_touches == "source":
        _edit(t, ELAB, "arch:source :reqOrgA", "arch:source :reqOrgB", "main re-sources :elabX")
    else:
        OTHER["elaboration-relabelled"](t)
    t.checkout("feat/x")
    p = check(t, a)
    if main_touches == "source":
        assert hits(p, "approved-content-drifted"), p
    else:
        assert p == [], p


# ------------------------------------------------------------------ model_diff

def _diff(t, head, **kw):
    return diff.model_diff(Config(allow_roots=(str(t.root),)), head, base=t.rev(MAIN), detail="items",
                           repo=str(t.root), **kw)


def _item(r, iri=SPEC_X):
    return next((i for i in r["items"] if i["iri"] == iri), None)


@pytest.mark.parametrize("change", sorted(CHANGES))
def test_model_diff_reports_the_specification_modified(t, change):
    _baseline(t, approve=())
    h = CHANGES[change](t)
    it = _item(_diff(t, h))
    assert it and it["change"] == "modified" and it["kind"] == "element", it
    assert it["changedPredicates"] == [ELABORATION], it
    assert it["files"]["head"] == [SPEC], it  # the specification's own file: the gate page groups by it


def test_model_diff_re_sourcing_changes_only_the_elaboration_and_its_target(t):
    _baseline(t, approve=())
    r = _diff(t, CHANGES["resource-source"](t))
    assert sorted(i["iri"] for i in r["items"]) == [M + "elabX", SPEC_X], r["items"]


def test_model_diff_follows_the_model_file_subclass_chain(t):
    """Two-level chain declared in the model file (:DeepElab ⊑ :OrgElab ⊑ aisep:Elaboration): model_diff does not load
    the ontology, so only the model-file chain (diff.Side.chain) makes :DeepElab an elaboration there."""
    _baseline(t, elab_type=":DeepElab", approve=(),
              schema="\n:OrgElab <http://www.w3.org/2000/01/rdf-schema#subClassOf> aisep:Elaboration ;\n"
                     "    skos:prefLabel \"组织具体化\"@zh .\n"
                     "\n:DeepElab <http://www.w3.org/2000/01/rdf-schema#subClassOf> :OrgElab ;\n"
                     "    skos:prefLabel \"深一层具体化\"@zh .\n")
    it = _item(_diff(t, CHANGES["resource-source"](t)))
    assert it and it["change"] == "modified" and it["changedPredicates"] == [ELABORATION], it


def test_model_diff_triples_name_the_elaboration_and_its_source(t):
    _baseline(t, approve=())
    h = CHANGES["resource-source"](t)
    r = diff.model_diff(Config(allow_roots=(str(t.root),)), h, base=t.rev(MAIN), detail="triples", repo=str(t.root))
    tr = _item(r)["triples"]
    assert tr == {"added": [["^" + ELABORATION, f"<{M}elabX> <{M}reqOrgB>"]],
                  "removed": [["^" + ELABORATION, f"<{M}elabX> <{M}reqOrgA>"]]}, tr


@pytest.mark.parametrize("change", sorted(OTHER))
def test_model_diff_leaves_the_specification_alone_for_other_relationships(t, change):
    _baseline(t, approve=())
    assert _item(_diff(t, OTHER[change](t))) is None


def test_model_diff_target_moved_away_changes_the_old_target(t):
    """Re-targeting :elabX from :specX to a new :specY: :specX loses the item (modified), :specY gains it."""
    _baseline(t, approve=())
    t.write(SPEC, _el("specY", "aisep:Specification", "规格Y"), "a")
    t.commit_all("add :specY")
    t.write(ELAB, PREFIXES + _rel("elabX", "aisep:Elaboration", "reqOrgA", "specY")
            + _rel("elabY", "aisep:Elaboration", "reqOrgB", "specX"))
    h = t.commit_all("move :elabX to :specY, :specX now from :reqOrgB")
    r = _diff(t, h)
    assert _item(r)["changedPredicates"] == [ELABORATION]
    assert _item(r, M + "specY")["change"] == "added"


ELAB2 = "models/procurement/elab2.ttl"


@pytest.mark.parametrize("committed_on", ["base", "branch"])
def test_model_diff_broken_elaboration_file_makes_the_specification_indeterminate(t, committed_on):
    """Worktree mode, an elaboration's file is broken on disk: the specification's signature cannot be decided, so it
    is indeterminate (not reported). base: :elabX (in the base) is in the broken file; branch: a second elaboration
    :elabX2, committed only on the branch in its own file, is in the broken file and :elabX is intact."""
    _baseline(t, approve=())
    broken = ELAB
    if committed_on == "branch":
        t.write(ELAB2, PREFIXES + _rel("elabX2", "aisep:Elaboration", "reqOrgB", "specX"))
        t.commit_all("add :elabX2 in its own file")
        broken = ELAB2
    t.write(broken, t.read(broken)[:-20])  # cut mid-statement
    r = _diff(t, {"worktree": "feat/x"})
    assert r["incomplete"] is True and [f["file"] for f in r["failedFiles"]] == [broken], r
    assert SPEC_X in r["indeterminate"], r
    assert _item(r) is None


# ------------------------------------------------------------------ an elaboration pointing at an IRI with no triples

def _point_at_ghost(t):
    return _edit(t, ELAB, "arch:target :specX .", "arch:target :ghost .", "point :elabX at :ghost (no triples)")


def test_model_diff_dangling_elaboration_target_is_not_made_a_subject(t):
    _baseline(t, approve=())
    r = _diff(t, _point_at_ghost(t))
    assert sorted(i["iri"] for i in r["items"]) == [M + "elabX", SPEC_X], r["items"]


def test_record_naming_an_iri_only_an_elaboration_points_at_is_missing_at_evidence(t):
    """Check 3: the fold must not make :ghost exist in the evidence snapshot (a Rejected record: no evidence gate)."""
    _baseline(t)
    h = _point_at_ghost(t)
    a, _, _ = t.approve("GateRequirements", ["ghost"], evidence=h, decision="Rejected")
    assert hits(check(t, a), "approves-missing-at-evidence", iri=M + "ghost")

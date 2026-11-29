"""ADR-032 P2: view semantic writes (docs/mcp-interface.md §5.18 model_add_view, §5.19 model_update_view_members,
and the view rules of §5.2 / §5.12). Contract tests of the implementation PR; the exits' own expected values come from
the reviewer's independent probes (ADR-032 P2 exits, design 2026-11-28 §7), not from these tests.

Every case works in conftest's `repo` (a `git init` copy of the procurement example); the real checkout is never
touched. A refused write must leave models/ byte-identical and nothing staged."""
import hashlib, json, os, subprocess

import pyoxigraph as ox
import pytest

from conftest import commit_all, git
from aisep import calllog, server, tools as T, write_tools as W
from aisep.errors import AisepError

M = "https://aisep.example/model/procurement/"
OTHER = "https://aisep.example/model/other/"
ARCH = "https://meta.linked.archi/core#"
AM4VP = "https://meta.linked.archi/archimate4/viewpoints#"
C4VP = "https://meta.linked.archi/c4/viewpoints#"
UMLVP = "https://meta.linked.archi/uml/viewpoints#"
USAGE = "am4vp:ApplicationUsageViewpoint"
AM4 = "models/procurement/am4.ttl"
REL = M + "rel-supplier-assigned-quoteApproval"
RUN = {"pid": 0, "profile": "all", "transport": "test", "allowRoots": [], "repo": None}

C4_TTL = f"""@prefix skos:  <http://www.w3.org/2004/02/skos/core#> .
@prefix arch:  <https://meta.linked.archi/core#> .
@prefix c4:    <https://meta.linked.archi/c4/onto#> .
@prefix :      <{M}> .

:platform a c4:SoftwareSystem ;
    arch:inModel <{M}> ;
    skos:prefLabel "采购平台"@zh .

:buyer a c4:Person ;
    arch:inModel <{M}> ;
    skos:prefLabel "采购员"@zh .

:rel-buyer-uses-platform a c4:Using ;
    arch:inModel <{M}> ;
    arch:source :buyer ;
    arch:target :platform .
"""


# ------------------------------------------------------------------ helpers

def cfg(repo):
    return T.Config(allow_roots=(str(repo.parent),))


def snap(repo):
    out = {}
    for d, _, fs in os.walk(os.path.join(str(repo), "models")):
        for f in fs:
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, str(repo))] = hashlib.sha256(fh.read()).hexdigest()
    return out


def write(repo, rel, text):
    p = os.path.join(str(repo), rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def read(repo, rel):
    with open(os.path.join(str(repo), rel), encoding="utf-8") as f:
        return f.read()


def ask(repo, sparql):
    return T.model_query(cfg(repo), sparql, repo=str(repo))


def rows(repo, sparql):
    r = ask(repo, sparql)
    return sorted(tuple(row[k]["value"] for k in r["variables"]) for row in r["rows"])


def members(repo, view):
    return {r[0] for r in rows(repo, f"SELECT ?x WHERE {{ ?x <{ARCH}inView> <{view}> }}")}


def refused(repo, code, fn, *args, served=False, **kw):
    """served: the server's own repo is this one too (model_apply_action reads the catalogue it serves)."""
    s, head, staged = snap(repo), git(repo, "rev-parse", "HEAD"), git(repo, "diff", "--cached", "--name-only")
    with pytest.raises(AisepError) as e:
        fn(T.Config(allow_roots=(str(repo.parent),), repo=str(repo)) if served else cfg(repo), *args, repo=str(repo), **kw)
    assert e.value.code == code, (e.value.code, e.value.message, e.value.details)
    assert snap(repo) == s, "被拒绝的写入改了文件"
    assert (git(repo, "rev-parse", "HEAD"), git(repo, "diff", "--cached", "--name-only")) == (head, staged)
    return e.value


def add_view(repo, slug="quoteUsage", viewpoint=USAGE, members=None, **kw):
    return W.model_add_view(cfg(repo), "procurement", slug, viewpoint, kw.pop("prefLabel", "报价使用"),
                            members=members, repo=str(repo), **kw)


def upd(repo, view, **kw):
    return W.model_update_view_members(cfg(repo), view, repo=str(repo), **kw)


def status(repo):
    return sorted(l.split(maxsplit=1)[1] for l in git(repo, "status", "--porcelain", "--untracked-files=all").splitlines())


def violations(repo):
    return sum(1 for f in T.model_check(cfg(repo), repo=str(repo))["findings"] if f["severity"] == "Violation")


@pytest.fixture
def c4repo(repo):
    write(repo, "models/procurement/c4test.ttl", C4_TTL)  # not c4.ttl: main's procurement may have one
    commit_all(repo, "c4 elements")
    return repo


def hand_view(repo, local, extra, rel=None, vp=f"<{AM4VP}ApplicationUsageViewpoint>", model=f"<{M}>"):
    """A hand-written view file (what P1a writes by hand) committed to the repo."""
    inmodel = "".join(f"    arch:inModel {m} ;\n" for m in ([model] if isinstance(model, str) else model))
    vps = "".join(f"    arch:viewConformsToViewpoint {v} ;\n" for v in ([vp] if isinstance(vp, str) else vp))
    write(repo, rel or f"models/procurement/views/{local}.ttl",
          f"@prefix skos: <http://www.w3.org/2004/02/skos/core#> .\n@prefix arch: <{ARCH}> .\n@prefix : <{M}> .\n\n"
          f":{local} a arch:Diagram ;\n{inmodel}{vps}    skos:prefLabel \"手写视图\"@zh .\n{extra}")
    commit_all(repo, "hand view")
    return M + local


def other_model(repo):
    write(repo, "models/other/am4.ttl",
          f"@prefix skos: <http://www.w3.org/2004/02/skos/core#> .\n@prefix arch: <{ARCH}> .\n"
          f"@prefix am4: <https://meta.linked.archi/archimate4/onto#> .\n@prefix : <{OTHER}> .\n\n"
          f"<{OTHER}> a arch:Model ;\n    skos:prefLabel \"其他\"@zh .\n\n"
          f":vendorRole a am4:Role ;\n    arch:inModel <{OTHER}> ;\n    skos:prefLabel \"供应方\"@zh .\n")
    commit_all(repo, "other model")
    return OTHER + "vendorRole"


# ------------------------------------------------------------------ model_add_view (S3: E1, E1b, E1c)

def test_add_view_writes_exactly_one_new_view_file(repo):
    r = add_view(repo, members=["procurement:supplier", M + "quoteApproval", REL])
    v = M + "view-quoteUsage"
    assert r["changed"] is True and r["iri"] == v and r["file"] == "models/procurement/views/quoteUsage.ttl"
    assert r["added"] == sorted([M + "supplier", M + "quoteApproval", REL])
    assert status(repo) == ["models/procurement/views/quoteUsage.ttl"]
    assert rows(repo, f"SELECT ?m WHERE {{ <{v}> <{ARCH}inModel> ?m }}") == [(M,)]
    assert rows(repo, f"SELECT ?p WHERE {{ <{v}> <{ARCH}viewConformsToViewpoint> ?p }}") == [(AM4VP + "ApplicationUsageViewpoint",)]
    assert members(repo, v) == set(r["added"])
    assert violations(repo) == 0
    assert git(repo, "diff", "--cached", "--name-only") == ""


def test_add_view_creates_the_views_dir_and_dry_run_does_not(repo):
    other_model(repo)  # a model without views/ (procurement may already have one)
    assert not os.path.exists(os.path.join(str(repo), "models/other/views"))
    s = snap(repo)
    r = W.model_add_view(cfg(repo), "other", "v", USAGE, "视图", dryRun=True, repo=str(repo))
    assert r["changed"] is True and r["dryRun"] is True and snap(repo) == s
    assert not os.path.exists(os.path.join(str(repo), "models/other/views"))
    r = W.model_add_view(cfg(repo), "other", "v", USAGE, "视图", members=[OTHER + "vendorRole"], repo=str(repo))
    assert r["file"] == "models/other/views/v.ttl" and status(repo) == ["models/other/views/v.ttl"]


def test_add_view_replay_is_iri_exists_and_remove_then_recreate_works(repo):
    add_view(repo)
    commit_all(repo, "view")
    e = refused(repo, "IRI_EXISTS", W.model_add_view, "procurement", "quoteUsage", USAGE, "报价使用")
    assert e.details["existing"]["file"] == "models/procurement/views/quoteUsage.ttl"
    assert e.details["existing"]["viewpoint"] == [AM4VP + "ApplicationUsageViewpoint"]
    v = M + "view-quoteUsage"
    W.model_remove(cfg(repo), v, repo=str(repo))
    assert rows(repo, f"SELECT ?p WHERE {{ <{v}> ?p ?o }}") == []
    assert os.path.exists(os.path.join(str(repo), "models/procurement/views/quoteUsage.ttl"))  # only prefixes left
    r = add_view(repo, members=["procurement:supplier"])
    assert r["changed"] is True and members(repo, v) == {M + "supplier"}


def test_add_view_on_a_leftover_file_with_triples_is_edit_unsafe(repo):
    write(repo, "models/procurement/views/quoteUsage.ttl",
          f"@prefix arch: <{ARCH}> .\n<{M}supplier> arch:inView <{M}view-other> .\n")
    commit_all(repo, "leftover")
    e = refused(repo, "EDIT_UNSAFE", W.model_add_view, "procurement", "quoteUsage", USAGE, "报价使用")
    assert e.details["file"] == "models/procurement/views/quoteUsage.ttl"


@pytest.mark.parametrize("vp", ["c4vp:C4Deployment", UMLVP + "ClassDiagram", "am4vp:ApplicationUsageViewpiont",
                                "procurement:supplier"])
def test_add_view_viewpoint_outside_the_whitelist_is_refused(repo, vp):
    e = refused(repo, "INVALID_ARGUMENT", W.model_add_view, "procurement", "x", vp, "视图")
    assert e.details["rejectedFields"] == ["viewpoint"] and "c4vp:SystemContext" in e.details["allowed"]
    assert "am4vp:ApplicationUsageViewpoint" in e.details["allowed"] and "c4vp:C4Deployment" not in e.details["allowed"]


@pytest.mark.parametrize("kw, field", [({"slug": "view-x"}, "slug"), ({"slug": "1x"}, "slug"),
                                       ({"prefLabel": "a\nb"}, "prefLabel"), ({"members": ["x"] * 201}, "members")])
def test_add_view_argument_errors(repo, kw, field):
    args = dict({"slug": "x", "prefLabel": "视图"}, **kw)
    e = refused(repo, "INVALID_ARGUMENT", W.model_add_view, "procurement", args.pop("slug"), USAGE, args.pop("prefLabel"),
                **args)
    assert e.details["rejectedFields"] == [field]


def test_add_view_member_must_be_a_model_member_and_not_a_view(repo):
    e = refused(repo, "ELEMENT_NOT_FOUND", W.model_add_view, "procurement", "x", USAGE, "视图", members=["procurement:nope"])
    assert e.details["rejectedFields"] == ["members"]
    hand_view(repo, "v1", "")
    e = refused(repo, "INVALID_ARGUMENT", W.model_add_view, "procurement", "x", USAGE, "视图", members=[M + "v1"])
    assert e.details["rejectedFields"] == ["members"]
    refused(repo, "MODEL_NOT_FOUND", W.model_add_view, "nomodel", "x", USAGE, "视图")


def test_add_view_c4(c4repo):
    r = add_view(c4repo, "platformContext", "c4vp:SystemContext", [M + "platform", M + "buyer", M + "rel-buyer-uses-platform"])
    assert r["changed"] is True
    assert "@prefix c4vp: <https://meta.linked.archi/c4/viewpoints#> ." in read(c4repo, r["file"])


def test_add_view_with_wrong_notation_member_is_write_rejected(c4repo):
    e = refused(c4repo, "WRITE_REJECTED", W.model_add_view, "procurement", "x", "c4vp:SystemContext", "视图",
                members=[M + "platform", M + "supplier"])
    assert [(p["rule"], p["member"]) for p in e.details["viewProblems"]] == [("view-member-notation", M + "supplier")]


# ------------------------------------------------------------------ model_update_view_members (S2)

def test_update_touches_only_the_view_file_and_replay_is_a_no_op(repo):
    """E2, E9: one add+remove changes only the view file; the same call again is changed:false, not a byte written."""
    v = hand_view(repo, "v1", f"\n:supplier arch:inView :v1 .\n")
    s0 = snap(repo)
    r = upd(repo, v, add=[M + "quoteApproval", "procurement:quotation"], remove=[M + "supplier"])
    assert r["changed"] is True and r["added"] == [M + "quotation", M + "quoteApproval"] and r["removed"] == [M + "supplier"]
    assert status(repo) == ["models/procurement/views/v1.ttl"]
    s1 = snap(repo)
    assert {f for f in s1 if s1[f] != s0[f]} == {"models/procurement/views/v1.ttl"}
    assert members(repo, v) == {M + "quoteApproval", M + "quotation"}
    r2 = upd(repo, v, add=[M + "quoteApproval", M + "quotation"], remove=[M + "supplier"])
    assert r2["changed"] is False and snap(repo) == s1
    assert r2["unchanged"] == sorted([M + "quoteApproval", M + "quotation", M + "supplier"])


def test_update_argument_errors(repo):
    v = hand_view(repo, "v1", "")
    refused(repo, "INVALID_ARGUMENT", W.model_update_view_members, v)
    refused(repo, "INVALID_ARGUMENT", W.model_update_view_members, v, add=[M + "supplier"], remove=[M + "supplier"])
    refused(repo, "INVALID_ARGUMENT", W.model_update_view_members, v, add=["x"] * 150, remove=["y"] * 51)
    assert refused(repo, "ELEMENT_NOT_FOUND", W.model_update_view_members, v,
                   add=["procurement:nope"]).details["rejectedFields"] == ["add"]
    refused(repo, "ELEMENT_NOT_FOUND", W.model_update_view_members, M + "supplier", add=[M + "quotation"])
    refused(repo, "ELEMENT_NOT_FOUND", W.model_update_view_members, M + "noView", add=[M + "quotation"])


def test_update_cross_model_member_is_write_rejected(repo):
    """E3-b: a member of another model."""
    x = other_model(repo)
    v = hand_view(repo, "v1", "")
    e = refused(repo, "WRITE_REJECTED", W.model_update_view_members, v, add=[x])
    assert [(p["rule"], p["member"]) for p in e.details["viewProblems"]] == [("view-member-model", x)]


def test_update_am4_member_into_c4_view_is_write_rejected(c4repo):
    """E3-c."""
    v = hand_view(c4repo, "v1", "\n:platform arch:inView :v1 .\n", vp=f"<{C4VP}SystemContext>")
    e = refused(c4repo, "WRITE_REJECTED", W.model_update_view_members, v, add=[M + "supplier"])
    assert [(p["rule"], p["member"], p["viewpoint"]) for p in e.details["viewProblems"]] == \
        [("view-member-notation", M + "supplier", C4VP + "SystemContext")]
    assert upd(c4repo, v, add=[M + "buyer", M + "rel-buyer-uses-platform"])["changed"] is True


@pytest.mark.parametrize("model", [[], [f"<{M}>", f"<{OTHER}>"]], ids=["no-inModel", "two-inModel"])
def test_update_view_without_exactly_one_inmodel_is_write_rejected(repo, model):
    """E3-a: hard view-level check (not ELEMENT_NOT_FOUND, not "only new")."""
    v = hand_view(repo, "v1", "", model=model)
    e = refused(repo, "WRITE_REJECTED", W.model_update_view_members, v, add=[M + "supplier"])
    assert e.details["viewProblems"][0]["rule"] == "view-in-model"


@pytest.mark.parametrize("vp", [f"<{UMLVP}ClassDiagram>", f"<{M}supplier>", [], [f"<{AM4VP}ApplicationUsageViewpoint>",
                                                                            f"<{C4VP}SystemContext>"]],
                         ids=["umlvp", "garbage", "none", "two"])
def test_update_view_with_unwritable_viewpoint_is_refused(repo, vp):
    """E3-f: a hand-written view whose viewpoint is not exactly one whitelisted one cannot be edited at all."""
    v = hand_view(repo, "v1", "", vp=vp)
    e = refused(repo, "INVALID_ARGUMENT", W.model_update_view_members, v, add=[M + "supplier"])
    assert e.details["reason"] == "view-not-editable" and e.details["rejectedFields"] == ["view"]


def test_update_catalog_view_is_not_editable(repo):
    write(repo, "models/procurement/views/c1.ttl", f"@prefix skos: <http://www.w3.org/2004/02/skos/core#> .\n"
          f"@prefix arch: <{ARCH}> .\n@prefix : <{M}> .\n\n:c1 a arch:Catalog ;\n    arch:inModel <{M}> ;\n"
          f"    skos:prefLabel \"目录\"@zh .\n")
    commit_all(repo, "catalog")
    assert refused(repo, "INVALID_ARGUMENT", W.model_update_view_members, M + "c1",
                   add=[M + "supplier"]).details["reason"] == "view-not-editable"


def test_relationship_endpoints_and_cascade(repo):
    """E10: a relationship without its ends is refused, `missing` names them; removing an end cascades."""
    v = hand_view(repo, "v1", "")
    e = refused(repo, "WRITE_REJECTED", W.model_update_view_members, v, add=[REL])
    assert sorted(p["missing"] for p in e.details["viewProblems"]) == [M + "quoteApproval", M + "supplier"]
    assert upd(repo, v, add=[REL, M + "supplier", M + "quoteApproval"])["changed"] is True
    r = upd(repo, v, remove=[M + "supplier"])
    assert r["removed"] == [M + "supplier"] and r["cascaded"] == [REL]
    dangling = rows(repo, f"SELECT ?r WHERE {{ ?r <{ARCH}inView> <{v}> ; <{ARCH}source>|<{ARCH}target> ?e "
                          f"FILTER NOT EXISTS {{ ?e <{ARCH}inView> <{v}> }} }}")
    assert dangling == [] and members(repo, v) == {M + "quoteApproval"}


def test_preexisting_member_problem_does_not_block_other_edits(repo):
    """E11: a hand-written cross-model member stays a preexisting problem; other edits go through."""
    x = other_model(repo)
    v = hand_view(repo, "v1", f"\n<{x}> arch:inView :v1 .\n\n:supplier arch:inView :v1 .\n")
    r = upd(repo, v, remove=[M + "supplier"])
    assert r["changed"] is True
    assert [(p["rule"], p["member"]) for p in r["preexistingViewProblems"]] == [("view-member-model", x)]
    r = upd(repo, v, remove=[x])  # the repair itself
    assert r["changed"] is True and r["preexistingViewProblems"] == [] and members(repo, v) == set()


def test_remove_in_another_models_directory_is_protected(repo):
    """E12."""
    other_model(repo)
    v = hand_view(repo, "v1", "\n:supplier arch:inView :v1 .\n")
    with open(os.path.join(str(repo), "models/other/am4.ttl"), "a", encoding="utf-8") as f:
        f.write(f"\n<{M}quotation> arch:inView <{v}> .\n")
    commit_all(repo, "foreign inView")
    e = refused(repo, "PROTECTED_RESOURCE", W.model_update_view_members, v, remove=[M + "quotation"])
    assert e.details["file"] == "models/other/am4.ttl"


def test_add_into_a_view_outside_views_dir_is_edit_unsafe(repo):
    with open(os.path.join(str(repo), AM4), "a", encoding="utf-8") as f:
        f.write(f"\n:v1 a arch:Diagram ;\n    arch:inModel <{M}> ;\n    skos:prefLabel \"视图\"@zh ;\n"
                f"    arch:viewConformsToViewpoint <{AM4VP}ApplicationUsageViewpoint> .\n")
    commit_all(repo, "view in am4.ttl")
    assert refused(repo, "EDIT_UNSAFE", W.model_update_view_members, M + "v1",
                   add=[M + "supplier"]).details["file"] == AM4


def test_members_stay_editable_by_other_tools(repo):
    """E16: after a member goes into a view, set_labels / set_attributes / model_remove on it are not blocked."""
    v = hand_view(repo, "v1", "")
    upd(repo, v, add=[M + "quotation"])
    commit_all(repo, "member")
    assert W.model_set_labels(cfg(repo), M + "quotation", prefLabel="报价单据", repo=str(repo))["changed"] is True
    assert W.model_set_attributes(cfg(repo), M + "quotation", set=[{"predicate": "skos:note", "value": {"value": "n"}}],
                                  repo=str(repo))["changed"] is True
    plan = W.model_remove(cfg(repo), M + "quotation", dryRun=True, cascade=True, repo=str(repo))
    r = W.model_remove(cfg(repo), M + "quotation", cascade=True, planDigest=plan["planDigest"], repo=str(repo))
    assert r["changed"] is True and members(repo, v) == set()


# ------------------------------------------------------------------ existing tools (S4)

VP_SET = lambda iri: [{"predicate": "arch:viewConformsToViewpoint", "value": {"iri": iri}}]


def test_set_attributes_viewpoint_change_rechecks_members(c4repo):
    """E3-d: changing a view with an am4 member to a C4 viewpoint is refused; a same-notation change is fine."""
    v = hand_view(c4repo, "v1", "\n:supplier arch:inView :v1 .\n")
    e = refused(c4repo, "WRITE_REJECTED", W.model_set_attributes, v, set=VP_SET(C4VP + "SystemContext"))
    assert [(p["rule"], p["member"]) for p in e.details["viewProblems"]] == [("view-member-notation", M + "supplier")]
    r = W.model_set_attributes(cfg(c4repo), v, set=VP_SET(AM4VP + "ApplicationCooperationViewpoint"), repo=str(c4repo))
    assert r["changed"] is True and r["preexistingViewProblems"] == []


def test_set_attributes_viewpoint_change_via_action_is_rechecked_too(c4repo):
    """E3-e: the same change through a BasicSetAttributes step (actions.py must carry viewCheck into the merged plan)."""
    from test_actions import act, add_actions, b, sp
    from aisep import actions
    add_actions(c4repo, act("ActionTestSetViewpoint", "test-set-viewpoint",
                            [("s", "BasicSetAttributes", [b("iri", "fromParameter", "ap:iri"),
                                                          b("set", "constant", f"<{C4VP}SystemContext>",
                                                            pred=f"<{ARCH}viewConformsToViewpoint>")])],
                            params=[sp("iri", iri=True)]))
    v = hand_view(c4repo, "v1", "\n:supplier arch:inView :v1 .\n")
    e = refused(c4repo, "WRITE_REJECTED", actions.model_apply_action, "test-set-viewpoint", {"iri": v},
                served=True)
    assert e.details["viewProblems"][0]["rule"] == "view-member-notation"


def test_set_attributes_viewpoint_rules(repo):
    """E3-g: a viewpoint outside the whitelist; a viewpoint on a non-view subject."""
    v = hand_view(repo, "v1", "")
    e = refused(repo, "INVALID_ARGUMENT", W.model_set_attributes, v, set=VP_SET(M + "supplier"))
    assert e.details["rejectedFields"] == ["set"] and e.details["allowed"]
    assert refused(repo, "INVALID_ARGUMENT", W.model_set_attributes, M + "supplier",
                   set=VP_SET(AM4VP + "ApplicationUsageViewpoint")).details["rejectedFields"] == ["set"]
    assert refused(repo, "INVALID_ARGUMENT", W.model_set_attributes, M + "supplier",
                   unset=["arch:viewConformsToViewpoint"]).details["rejectedFields"] == ["unset"]
    refused(repo, "WRITE_REJECTED", W.model_set_attributes, v, unset=["arch:viewConformsToViewpoint"])  # existing L1 rule
    assert W.model_set_attributes(cfg(repo), v, set=[{"predicate": "skos:note", "value": {"value": "n"}}],
                                  repo=str(repo))["changed"] is True


@pytest.mark.parametrize("model", [[], [f"<{M}>", f"<{OTHER}>"]], ids=["no-inModel", "two-inModel"])
def test_set_attributes_viewpoint_on_view_without_exactly_one_inmodel_is_write_rejected(repo, model):
    """ADR-032 point 4 case one: 0 arch:inModel is WRITE_REJECTED too, not ELEMENT_NOT_FOUND."""
    v = hand_view(repo, "v1", "", model=model)
    e = refused(repo, "WRITE_REJECTED", W.model_set_attributes, v, set=VP_SET(AM4VP + "ApplicationCooperationViewpoint"))
    assert e.details["viewProblems"][0]["rule"] == "view-in-model"


@pytest.mark.parametrize("typ", ["arch:Diagram", "arch:Catalog", "arch:Matrix"])
def test_add_element_cannot_make_a_view(repo, typ):
    """E5c (decision 32 Q2)."""
    e = refused(repo, "INVALID_ARGUMENT", W.model_add_element, "procurement", typ, "视图", slug="viewX")
    assert e.details["rejectedFields"] == ["type"] and "model_add_view" in e.hint


def test_inview_through_generic_tools_stays_refused(repo):
    """E5a, E5b: arch:inView by name, the deprecated sub-property by L1, view files through `file`."""
    hand_view(repo, "v1", "")
    inview = [{"predicate": "arch:inView", "value": {"iri": M + "v1"}}]
    e = refused(repo, "INVALID_ARGUMENT", W.model_add_element, "procurement", "am4:Role", "角色", slug="r1", attributes=inview)
    assert "model_update_view_members" in e.message
    assert "model_update_view_members" in refused(repo, "INVALID_ARGUMENT", W.model_set_attributes, M + "supplier",
                                                  set=inview).message
    refused(repo, "WRITE_REJECTED", W.model_set_attributes, M + "supplier",
            set=[{"predicate": "arch:exposedInView", "value": {"iri": M + "v1"}}])
    refused(repo, "INVALID_ARGUMENT", W.model_add_element, "procurement", "am4:Role", "角色", slug="r1",
            file="models/procurement/views/x.ttl")
    refused(repo, "INVALID_ARGUMENT", W.model_add_relationship, "am4:Assignment", M + "procurementManager", M + "submitQuotation",
            file="models/procurement/views/v1.ttl")


def test_remove_view_leaves_no_inview(repo):
    """E4."""
    v = hand_view(repo, "v1", "\n:supplier arch:inView :v1 .\n\n:quotation arch:inView :v1 .\n")
    with pytest.raises(AisepError) as e:
        W.model_remove(cfg(repo), v, repo=str(repo))
    assert e.value.code == "CASCADE_REQUIRED"
    W.model_remove(cfg(repo), v, cascade=True, planDigest=e.value.details["planDigest"], repo=str(repo))
    assert ask(repo, f"ASK {{ ?x <{ARCH}inView> <{v}> }}")["value"] is False
    assert ask(repo, f"ASK {{ <{v}> ?p ?o }}")["value"] is False


# ------------------------------------------------------------------ audit and profiles (S5)

def _log(repo):
    p = os.path.join(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"), "aisep", calllog.LOG)
    with open(p, encoding="utf-8") as f:
        return [json.loads(x) for x in f.read().splitlines()]


def test_call_log_has_view_and_member_iris_for_refused_and_cascaded_calls(repo):
    """E6: one line per call; a call refused at argument check still carries the view and member IRIs."""
    v = hand_view(repo, "v1", "")
    c = T.Config(repo=str(repo))
    r1 = server.logged_call(c, RUN, "model_update_view_members", {"view": v, "add": [M + "supplier"], "remove": [M + "supplier"]})
    r2 = server.logged_call(c, RUN, "model_update_view_members", {"view": v, "add": [REL, M + "supplier", M + "quoteApproval"]})
    r3 = server.logged_call(c, RUN, "model_update_view_members", {"view": v, "remove": [M + "supplier"]})
    r4 = server.logged_call(c, RUN, "model_add_view", {"model": "procurement", "slug": "x", "viewpoint": "c4vp:C4Deployment",
                                                      "prefLabel": "视图", "members": [M + "quotation"]})
    assert [r.is_error for r in (r1, r2, r3, r4)] == [True, False, False, True]
    log = _log(repo)
    assert [x["measured"]["tool"] for x in log] == ["model_update_view_members"] * 3 + ["model_add_view"]
    iris = [set(x["measured"]["request"]["iris"]) for x in log]
    assert iris[0] == {v, M + "supplier"}
    assert iris[1] == {v, REL, M + "supplier", M + "quoteApproval"}
    assert iris[2] == {v, M + "supplier", REL}  # REL was cascaded
    assert M + "quotation" in iris[3]


def test_agent_profile_lists_the_two_view_tools_and_workbench_does_not():
    """E13 (the stdio listing is test_server.py's T2)."""
    agent, wb = set(server.listed("agent")), set(server.listed("workbench"))
    assert {"model_add_view", "model_update_view_members"} <= agent
    assert not {"model_add_view", "model_update_view_members"} & wb


def test_add_element_cannot_write_a_viewpoint(repo):
    """Same stand as model_set_attributes (E3-g): the subject of model_add_element is never a view."""
    e = refused(repo, "INVALID_ARGUMENT", W.model_add_element, "procurement", "am4:Role", "角色", slug="r1",
                attributes=VP_SET(AM4VP + "ApplicationUsageViewpoint"))
    assert e.details["rejectedFields"] == ["attributes"]


def test_update_add_remove_overlap_is_judged_before_the_view(repo):
    """§5.19 step 1 comes before locating the view."""
    refused(repo, "INVALID_ARGUMENT", W.model_update_view_members, M + "noView", add=["procurement:supplier"],
            remove=[M + "supplier"])


def test_add_then_remove_gives_back_the_same_bytes(repo):
    v = hand_view(repo, "v1", "\n:quotation arch:inView :v1 .\n")
    before = read(repo, "models/procurement/views/v1.ttl")
    upd(repo, v, add=[M + "supplier"])
    assert read(repo, "models/procurement/views/v1.ttl") != before
    upd(repo, v, remove=[M + "supplier"])
    assert read(repo, "models/procurement/views/v1.ttl") == before and status(repo) == []


@pytest.mark.parametrize("extra", ["", "\n:quotation arch:inView :v1 .\n"], ids=["bare-view", "after-a-member"])
def test_add_several_then_remove_them_in_one_call_gives_back_the_same_bytes(repo, extra):
    v, new = hand_view(repo, "v1", extra), [M + "procurementManager", M + "quoteApproval", M + "supplier"]
    before = read(repo, "models/procurement/views/v1.ttl")
    upd(repo, v, add=new)
    upd(repo, v, remove=new)
    assert read(repo, "models/procurement/views/v1.ttl") == before and status(repo) == []


@pytest.mark.parametrize("body, want", [
    (":supplier arch:inView :v1 .\n\n:quotation arch:inView :v1 .\n", ":quotation arch:inView :v1 .\n"),  # blank line after
    (":supplier arch:inView :v1 .\n:quotation arch:inView :v1 .\n", ":quotation arch:inView :v1 .\n"),  # a statement after
    (":supplier arch:inView :v1 .\n# kept\n:quotation arch:inView :v1 .\n", "# kept\n:quotation arch:inView :v1 .\n"),
    (":supplier arch:inView :v1 .\n\n:quoteApproval arch:inView :v1 .\n:quotation arch:inView :v1 .\n",
     ":quotation arch:inView :v1 .\n"),  # two dropped, a statement right after
    (":supplier arch:inView :v1 .\n:quoteApproval arch:inView :v1 .\n\n:quotation arch:inView :v1 .\n",
     ":quotation arch:inView :v1 .\n"),  # two dropped on adjacent lines
    (":quotation arch:inView :v1 .\n:supplier arch:inView :v1 .\n\n# kept\n", ":quotation arch:inView :v1 .\n\n# kept\n"),
], ids=["blank-after", "statement-after", "comment-after", "two-statement-after", "two-adjacent", "no-blank-before"])
def test_removing_members_keeps_one_blank_line_before_what_follows(repo, body, want):
    """The blank line before a dropped statement goes only when a blank line (or the end of the file) follows."""
    v = hand_view(repo, "v1", "\n" + body)
    head = read(repo, "models/procurement/views/v1.ttl")[:-len(body)]
    assert head.endswith(" .\n\n")
    upd(repo, v, remove=[M + "supplier", M + "quoteApproval"])
    assert read(repo, "models/procurement/views/v1.ttl") == head + want


def test_add_view_reports_dangling_members_it_adopts(repo):
    """A `<x> arch:inView <new view>` already in the repo (e.g. left by a merge) is reported in `adopted`."""
    write(repo, "models/procurement/dangling.ttl", f"@prefix arch: <{ARCH}> .\n@prefix : <{M}> .\n\n"
          ":supplier arch:inView :view-ghost .\n")
    commit_all(repo, "dangling")
    r = add_view(repo, slug="ghost", members=[M + "quotation"], dryRun=True)
    assert r["added"] == [M + "quotation"] and r["adopted"] == [M + "supplier"]


def test_only_the_views_dir_may_be_created(repo):
    """writer.VIEWS_DIR: models/<slug>/views is the one directory a write creates; nothing else (M11)."""
    from aisep import writer
    for d in ("models/procurement/other", "models/procurement/views/deeper", "models/nope/views"):
        with pytest.raises(AisepError) as e:
            writer._open_dir(str(repo), d)
        assert e.value.code == "MODEL_NOT_FOUND", d
        assert not os.path.exists(os.path.join(str(repo), d))
    os.close(writer._open_dir(str(repo), "models/procurement/views"))
    assert os.path.isdir(os.path.join(str(repo), "models/procurement/views"))

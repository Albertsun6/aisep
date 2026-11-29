"""Relationship classes without an impact direction (issue #181): model_impact never traverses them, so a model using one
loses impact silently. The known ones are listed here; a new one in modules/ or vendor/, or a model in the live models/
that uses one, turns this file red until a direction is decided (spec §9, the module's impact.ttl)."""
import glob, os, shutil

from conftest import ROOT
from aisep import core

QR = core.ARCH + "QualifiedRelationship"
LA = "https://meta.linked.archi/"
TODO = "先定方向（#181 有方向建议表）"
UNDECLARED = {LA + ns + c for ns, names in {
    "arch-decision#": """AddsConcept AffectsConcept AppliedInOption AssociatedIssue CausedBy ComplementaryForce
        ConflictsWith DependsOn ForceInfluence HasIssue ImpendingInfluence InfluencingForce IssueCausedBy IssueOwner
        IssueReportedBy MakesUseConcept ModifiesConcept OpposingForce RealizeRequirement RelatedDecision RemovesConcept
        RequestedByStakeholder SupersededBy SupportedByStakeholder SupportingInfluence""",
    "bpmn/onto#": """Association ConversationAssociation ConversationLink DataAssociation DataInputAssociation
        DataOutputAssociation LinkEventDefinition MessageFlowAssociation ParticipantAssociation Relationship""",
    "core#": "Association",
    "uml/onto#": "Transition",
}.items() for c in names.split()}


def declared(ctx):
    return dict(ctx.rows(f"SELECT ?c ?d WHERE {{ GRAPH ?g {{ ?c aisep:dependency ?d }} {ctx.onto_graph_filter()} }}"))


def undeclared_classes(root):
    """Relationship classes of the loaded modules whose nearest class with a direction does not exist (root class aside)."""
    ctx = core.Ctx(core.discover(str(root)), [], root=str(root))
    dep = declared(ctx)
    return {c for c in ctx.supers if c != QR and QR in ctx.ancestors(c) and ctx.nearest(c, dep) is None}


def uses_of_undeclared(root, models):
    """[(file, subject, class)] of the instances in models/**/*.ttl whose most specific type is a relationship class
    without a direction: one of the listed classes or a model's own specialisation of one."""
    files = sorted(glob.glob(os.path.join(str(models), "**", "*.ttl"), recursive=True))
    assert files
    ctx = core.Ctx(core.discover(str(root)), files, root=str(root))
    dep, types, where = declared(ctx), {}, {}
    for f, quads in ctx.src_quads.items():
        for q in quads:
            if q.predicate.value == core.A:
                types.setdefault(str(q.subject), set()).add(q.object.value)
                where[str(q.subject), q.object.value] = os.path.basename(f)
    out = []
    for x, ts in types.items():
        for t in ts:
            if any(u != t and t in ctx.ancestors(u) for u in ts):
                continue  # a redundant asserted superclass (spec §4 D6)
            if QR in ctx.ancestors(t) and ctx.nearest(t, dep) is None:
                out.append((where[x, t], x, core.short(t)))
    return sorted(out)


def test_undeclared_classes_are_exactly_the_listed_ones():
    assert len(UNDECLARED) == 37
    got = undeclared_classes(ROOT)
    assert got == UNDECLARED, (f"没有影响方向的关系类变了：{TODO}，再改这里的清单。新增 {sorted(got - UNDECLARED)}，"
                               f"不再缺方向 {sorted(UNDECLARED - got)}")


def test_live_models_use_no_undeclared_class():
    used = uses_of_undeclared(ROOT, os.path.join(ROOT, "models"))
    assert not used, f"models/ 用到没有影响方向的关系类，model_impact 会漏算：{TODO}。{used}"


def test_undeclared_class_check_turns_red_on_a_new_class(repo):
    assert undeclared_classes(repo) == UNDECLARED
    with open(repo / "modules/ext-governance/onto.ttl", "a", encoding="utf-8") as f:
        f.write("\n<https://aisep.example/ont/aisep#NewRel> a <http://www.w3.org/2002/07/owl#Class> ;\n"
                f"    <http://www.w3.org/2000/01/rdf-schema#subClassOf> <{QR}> .\n")
    assert undeclared_classes(repo) - UNDECLARED == {core.AISEP + "NewRel"}


def test_live_model_check_turns_red_on_an_undeclared_relationship(tmp_path):
    """A copy of the live models/ plus relationships of undeclared classes (a listed class, and a model's specialisation of
    one); a redundant undeclared superclass next to a declared class is not a use."""
    models = tmp_path / "models"
    shutil.copytree(os.path.join(ROOT, "models"), models)
    (models / "t").mkdir()
    head = "".join(f"@prefix {p}: <{iri}> .\n" for p, iri in (
        ("arch", core.ARCH), ("ad", LA + "arch-decision#"), ("uml", LA + "uml/onto#"), ("am4", core.NS["am4"]),
        ("rdfs", core.NS["rdfs"]), ("", "https://aisep.example/model/t/")))
    ends = "arch:inModel :t ; arch:source :a ; arch:target :b .\n"
    ok = f":ok a am4:Serving , arch:QualifiedRelationship ; {ends}:ok2 a ad:HasSelectedOption ; {ends}"
    (models / "t/x.ttl").write_text(head + ok, encoding="utf-8")
    base = uses_of_undeclared(ROOT, models)
    (models / "t/x.ttl").write_text(head + ok + f":dep a ad:DependsOn ; {ends}:Jump rdfs:subClassOf uml:Transition .\n"
                                    f":jump a :Jump ; {ends}", encoding="utf-8")
    new = [u for u in uses_of_undeclared(ROOT, models) if u not in base]
    assert [(f, x.rsplit("/", 1)[1].rstrip(">")) for f, x, _ in new] == [("x.ttl", "dep"), ("x.ttl", "jump")], new
    assert new[0][2] == "ad:DependsOn" and not [u for u in base if u[0] == "x.ttl"]

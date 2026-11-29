"""空白节点的违规报文必须跨解析稳定（§5.1 第 5 步的实例键含报文）。

空白节点的标签每次解析都换一个随机号。报文里若写出它，工作区里已有的这种违规在写入前后两次解析里键不同，于是每次写入都会被
WRITE_REJECTED「会新增 1 个违规」。反过来，键按多重集计数，真正新增的同类违规（哪怕三元组一模一样）仍要被拒。
"""
import collections, re

import pyoxigraph as ox
import pytest

from aisep import core, writer
from aisep.errors import AisepError
from test_write_tools import AM4, M, UNDECLARED, add_invoice, append, cfg, check_violations, snap, violations, wt_err

U = f"<{UNDECLARED}>"
PREFIXES = """
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix prov: <http://www.w3.org/ns/prov#> .
@prefix bpmn: <https://meta.linked.archi/bpmn/onto#> .
"""
BLANK_USE = f':supplier {U} [ {U} "x" ] .\n'  # two violations: one on :supplier, one on the blank node
RANDOM_ID = re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{24,32}(?![0-9a-fA-F])")  # pyoxigraph: up to 32 hex digits

IN = f"arch:inModel <{M}>"
CASES = {  # name: (turtle, text that some L1-L2 finding of the case must contain)
    "undeclared": (BLANK_USE, f"'x' ]: undeclared predicate <{UNDECLARED}>"),
    "undeclared-unreferenced": (f'[] {U} "x" .', "]: undeclared predicate"),
    "undeclared-cycle": (f"_:b {U} [ {U} _:b ] .", "]: undeclared predicate"),
    "direct-subject": ("[] am4:accesses :quotation .", "]: direct triple written"),
    "direct-object": (":quoteApproval am4:accesses [] .", "am4:accesses models/"),
    "state-subject": ("[] arch:approvalState arch:Approved .", "]: hand-written arch:approvalState"),
    "state-object": (':supplier arch:approvalState [ skos:note "x" ] .', "hand-written arch:approvalState models/"),
    "shape-binding": (':supplier arch:approvalState [ skos:note "x" ] .', "AISEP: arch:approvalState models/"),
    "shape-focus": (f":rr a arch:Association ; arch:source :supplier ; arch:target [] ; {IN} .",
                    "blank node [  ]: AISEP: relationship endpoint"),
    "replaced-by": (":supplier dcterms:isReplacedBy [] .", "dcterms:isReplacedBy models/"),
    "replaced-by-subject": ('[] dcterms:isReplacedBy "x" .', "does not supersede models/"),
    "schema-type": (":supplier skos:note [ a owl:Restriction ] .", "] is declared a owl:Restriction"),
    "schema-axiom": ("[] owl:sameAs [] .", "schema axiom models/"),
    "schema-subclass": (":X rdfs:subClassOf [ a owl:Restriction ] .", "parent models/"),
    # six different parents: without sorting them by text, two parses agree by chance only once in 720
    "schema-subclasses": (f":X rdfs:subClassOf {', '.join(f'[ skos:note {chr(34)}{c}{chr(34)} ]' for c in 'abcdef')} .",
                          "parents (models/"),
    "schema-meta-predicate": ("[] arch:unqualifiedForm arch:x .", "arch:unqualifiedForm on models/"),
    "schema-meta-term": ("am4:Role skos:note [] .", "(am4:Role skos:note models/"),
    "schema-class-note": (":X rdfs:subClassOf am4:Role ; skos:note [] .", "carries skos:note models/"),
    "schema-scheme": ("[] skos:inScheme aisep:Gates .", "] skos:inScheme aisep:Gates adds"),
    "link": (f"[] a am4:Role ; {IN} ; bpmn:participants :supplier .", "]: element-to-element link"),
    "notation": (f"[] a am4:Role, bpmn:Task ; {IN} .", "]: one notation per element"),
    "mixing-core": (f"[] a arch:Association ; arch:source :bpmnReview ; arch:target :supplier ; {IN} .",
                    "]: notation mixing — core relationship"),
    "mixing-hub": (f"[] a am4:Assignment ; arch:source :bpmnReview ; arch:target :supplier ; {IN} .",
                   "]: notation mixing — hub relationship"),
    "mixing-endpoint": (f":rr a am4:Assignment ; arch:source [ a bpmn:Task ; {IN} ] ; arch:target :supplier ; {IN} .",
                        "has endpoint models/"),
    "mixing-core-endpoint": (f":rr a arch:Association ; arch:source [ a bpmn:Task ; {IN} ] ; arch:target :supplier ; {IN} .",
                             "core relationship arch:Association connects models/"),
    "mixing-own": (f"[] a bpmn:SequenceFlow ; arch:source :bpmnStart ; arch:target [ a am4:Role ; {IN} ] ; {IN} .",
                   "]: notation mixing — bpmn relationship"),
    "mixing-own-endpoint": (f":rr a bpmn:SequenceFlow ; arch:source :bpmnStart ; arch:target [ a am4:Role ; {IN} ] ; {IN} .",
                            "bpmn relationship bpmn:SequenceFlow has endpoint models/"),
    "refines-neutral": (f"[] a arch:Refines ; arch:source :chiefArchitect ; arch:target :supplier ; {IN} .",
                        "]: arch:Refines endpoint notation"),
    "refines-level": (f"[] a arch:Refines ; arch:source [ a am4:Role ; {IN} ] ; arch:target [ a bpmn:Task ; {IN} ] ; {IN} .",
                      "]: arch:Refines must point"),
    "refines-level-ends": (f":rr a arch:Refines ; arch:source [ a am4:Role ; {IN} ] ; arch:target [ a bpmn:Task ; {IN} ] ; "
                           f"{IN} .", "] is bpmn ("),
    "refines-anchors": (f"_:b a bpmn:Task ; {IN} . [] a arch:Refines ; arch:source _:b ; arch:target :supplier ; {IN} . "
                        f"[] a arch:Refines ; arch:source _:b ; arch:target [ a am4:Role ; {IN} ] ; {IN} .",
                        "]: refines more than one am4 node (models/"),
    "l2-derived": (f"[] a am4:Realization ; arch:source :procurementSystem ; arch:target :quoteManagementService ; {IN} .",
                   "]: derived-only relationship"),
    "refines": (f"[] a arch:Refines ; arch:source :quotation ; arch:target :supplier ; {IN} .", "]: arch:Refines within"),
    "refines-ends": (f":rr a arch:Refines ; arch:source [ a am4:Role ; {IN} ] ; arch:target [ a am4:Role ; {IN} ] ; {IN} .",
                     "within one notation (am4: models/"),
    "l2": (f"[] a am4:Assignment ; arch:source :quotation ; arch:target :supplier ; {IN} .", "]: illegal by ArchiMate"),
    "l2-source": (f":rr a am4:Assignment ; arch:source [ a am4:BusinessObject ; {IN} ] ; arch:target :supplier ; {IN} .",
                  "(am4rt:permitsAssignment): models/"),
    "l2-target": (f":rr a am4:Assignment ; arch:source :quotation ; arch:target [ a am4:Role ; {IN} ] ; {IN} .",
                  "-[am4:Assignment]-> models/"),
    "l2-derived-ends": (f":rr a am4:Realization ; arch:source [ a am4:ApplicationComponent ; {IN} ] ; "
                        f"arch:target [ a am4:Service ; {IN} ] ; {IN} .", "table permits models/"),
    "l2-derived-target": (f":rr a am4:Realization ; arch:source :procurementSystem ; arch:target [ a am4:Service ; {IN} ] ; "
                          f"{IN} .", "-[am4:Realization]-> models/"),
    "record": (":rec a aisep:ApprovalRecord ; aisep:approves :supplier ; aisep:gate [] ; aisep:approvedBy [] ; "
               "prov:generatedAtTime [] .", "aisep:gate models/"),
    "record-approver": (":rec a aisep:ApprovalRecord ; aisep:approvedBy [] .", "aisep:approvedBy models/"),
    "record-time": (":rec a aisep:ApprovalRecord ; prov:generatedAtTime [] .", "prov:generatedAtTime models/"),
    "record-approves": (":rec a aisep:ApprovalRecord ; aisep:approves [ skos:note \"x\" ] .", "aisep:approves models/"),
    "activity-agent": (":act a aisep:AgentActivity ; prov:wasAssociatedWith [] .", "prov:wasAssociatedWith models/"),
    "activity-time": (":act a aisep:AgentActivity ; prov:startedAtTime [] .", "prov:startedAtTime models/"),
}


def checked(ws, text=None):
    ctx = ws.ctx({AM4: text.encode("utf-8")} if text is not None else None)
    assert not [p for p in ctx.problems if p[1] == "L0"], ctx.problems
    core.run_check(ctx)
    return ctx


def test_every_violation_naming_a_blank_node_has_the_same_key_on_every_parse(repo):
    ws = writer.Workspace(str(repo))
    src = ws.text(AM4)
    bad = {}
    for name, (ttl, marker) in CASES.items():
        a, b = (collections.Counter(k for k, _ in writer._instances(checked(ws, src + PREFIXES + ttl + "\n"))) for _ in (0, 1))
        msgs = [k[4] for k in a]
        if not any(marker in m for m in msgs):
            bad[name] = ("not exercised", msgs)
        elif a != b:
            bad[name] = ("unstable", sorted((a - b) + (b - a), key=str))
        elif any(RANDOM_ID.search(str(k)) for k in a):
            bad[name] = ("random id", [k for k in a if RANDOM_ID.search(str(k))])
    assert not bad, bad


def test_preexisting_blank_node_violation_does_not_block_a_write(repo):
    append(repo, AM4, "\n" + BLANK_USE)
    assert check_violations(repo) == 2
    before = snap(repo)
    r = add_invoice(repo, dryRun=True)
    assert snap(repo) == before
    assert r["preexistingViolations"] == 2
    v = violations(r["findings"])
    assert [f["preexisting"] for f in v] == [True, True] and {f["focus"] for f in v} == {M + "supplier"}
    wt_err("WRITE_REJECTED", "model_add_element", repo, "procurement", "am4:BusinessObject", "收据", slug="receipt",
           attributes=[{"predicate": UNDECLARED, "value": {"value": "x"}}])  # the same rule on a new object is still new
    assert snap(repo) == before


def add_turtle(repo, ttl):
    """One write transaction appending ttl to AM4 (the write tools themselves never write a blank node)."""
    def build(ws, base):
        old = ws.text(AM4)
        new = old + "\n" + ttl
        own = [l for l in old.splitlines() if l.startswith("@prefix")]
        return {"result": {}, "edits": {AM4: new},
                "added": {AM4: list(writer.parse("\n".join(own) + "\n" + ttl))}}
    return writer.transaction(cfg(repo), str(repo), build, dry_run=True)


# a new blank node with the same triples under the same referrer, under another one, unreferenced; with other triples
@pytest.mark.parametrize("ttl,new", [
    (f':supplier {U} [ {U} "x" ] .\n', 1),
    (f':quotation {U} [ {U} "x" ] .\n', 2),  # :quotation's own use and the blank node's
    (f'[] {U} "x" .\n', 1),
    (f':supplier {U} [ {U} "y" ] .\n', 1),
], ids=["same", "other-referrer", "unreferenced", "other-triples"])
def test_a_new_blank_node_violation_is_still_refused(repo, ttl, new):
    append(repo, AM4, "\n" + BLANK_USE)
    with pytest.raises(AisepError) as e:
        add_turtle(repo, ttl)
    assert e.value.code == "WRITE_REJECTED" and f"新增 {new} 个违规" in str(e.value)
    v = violations(e.value.details["findings"])
    assert [f["preexisting"] for f in v].count(True) == 2 and [f["preexisting"] for f in v].count(False) == new


def test_clean_blank_node_beside_the_old_violation_is_written(repo):  # positive twin of the test above
    append(repo, AM4, "\n" + BLANK_USE)
    assert add_turtle(repo, ':supplier skos:note [ skos:note "x" ] .\n')["preexistingViolations"] == 2


def test_identical_blank_nodes_are_counted_one_by_one(repo):
    ws = writer.Workspace(str(repo))
    src = ws.text(AM4) + "\n"
    one, two = checked(ws, src + BLANK_USE), checked(ws, src + BLANK_USE + BLANK_USE)
    blank = lambda ctx: [k for k, _ in writer._instances(ctx) if "blank node" in k[4]]
    assert len(blank(one)) == 1 and len(blank(two)) == 2 and set(blank(one)) == set(blank(two))
    assert len(writer.judge(one, two)[1]) == 1   # a second one is new
    assert writer.judge(two, one)[1] == []       # taking one away is not


REC, ACT = ":rec a aisep:ApprovalRecord", ":act a aisep:AgentActivity"


@pytest.mark.parametrize("head,pred", [
    (REC, "aisep:gate"), (REC, "aisep:approvedBy"), (REC, "aisep:approves"), (REC, "prov:generatedAtTime"),
    (ACT, "prov:wasAssociatedWith"), (ACT, "prov:startedAtTime"), (ACT, "prov:endedAtTime"),
])
def test_identical_blank_values_of_one_record_or_activity_are_counted_one_by_one(repo, head, pred):
    ws = writer.Workspace(str(repo))
    src = ws.text(AM4) + PREFIXES
    ctxs = [checked(ws, f"{src}{head} ; {pred} {', '.join(['[]'] * n)} .\n") for n in (1, 2, 3)]
    own = lambda ms: [m for m in ms if f"AISEP: {pred} models/" in m]
    for n, ctx in enumerate(ctxs, 1):
        assert len(own(k[4] for k, _ in writer._instances(ctx) if k[1] == "L1")) == n
    for a, b in zip(ctxs, ctxs[1:]):
        assert len(own(f["message"] for f in writer.judge(a, b)[1])) == 1  # one more is new
        assert writer.judge(b, a)[1] == []                                # one fewer is not
    if head == REC:  # the build warning about the ignored record joins all its messages, identical ones included
        warned = [[t for s, l, t in ctx.problems if l == "build" and "approval record ignored" in t] for ctx in ctxs]
        assert [[t.count(f"AISEP: {pred} models/") for t in ws_] for ws_ in warned] == [[1], [2], [3]]


@pytest.mark.parametrize("value", ["_:same", '"bad"'])
def test_one_value_written_twice_is_one_violation(repo, value):
    ws = writer.Workspace(str(repo))
    ctx = checked(ws, ws.text(AM4) + PREFIXES + f"{REC} ; prov:generatedAtTime {value} .\n:rec prov:generatedAtTime {value} .\n"
                  f"{ACT} ; prov:startedAtTime {value} .\n:act prov:startedAtTime {value} .\n")
    msgs = [k[4] for k, _ in writer._instances(ctx) if k[1] == "L1"]
    assert [sum(t in m for m in msgs) for t in ("generatedAtTime models/", "generatedAtTime 'bad'",
                                                "startedAtTime models/", "startedAtTime 'bad'")] == \
        ([1, 0, 1, 0] if value[0] == "_" else [0, 1, 0, 1])


def test_named_parents_keep_their_order(repo):
    ws = writer.Workspace(str(repo))
    ctx = checked(ws, ws.text(AM4) + PREFIXES + ":X rdfs:subClassOf am4:Role, skos:Concept .\n")
    assert [t for _, _, t in ctx.problems if "parents (skos:Concept, am4:Role)" in t]  # by full IRI


def test_literal_equal_to_a_blank_node_label_is_shown_as_written(repo):
    """A label written in the file (_:b1) is kept by the parser; the literal "b1" is not that node."""
    ws = writer.Workspace(str(repo))
    ctx = checked(ws, ws.text(AM4) + '\n:supplier skos:note _:b1 . _:b1 skos:note "x" . :quoteApproval am4:accesses "b1" .\n')
    assert [t for s, l, t in ctx.problems if "quoteApproval am4:accesses b1 " in t]
    assert ctx.display(ox.BlankNode("b1")).endswith("blank node [ skos:note 'x' ]")

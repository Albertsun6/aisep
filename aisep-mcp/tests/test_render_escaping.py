"""Model text is data in every renderer output (ADR-032 P2 review item: the prefLabel an agent writes with
model_add_view, and every other model text a renderer draws, must be escaped in the ArchiMate, C4, UML and DDD SVG and
in the BPMN XML).

One repository holds hostile text in each place a renderer reads model text from: view prefLabel/altLabel/definition
(written through model_add_view for the ArchiMate and C4 views, by hand for UML), element and relationship prefLabel and
skos:definition, a viewpoint the model declares (its name is the ArchiMate subtitle), C4 technology, UML feature names
and default values, DDD context and aggregate names, exposed aggregates and the notation and name of up/downstream
roles, BPMN process, node and flow names, processType and isInterrupting. Each output must parse as strict XML, carry no active markup (script, foreignObject, event handler
or href attribute), and hold every hostile string verbatim as a text node or an attribute value — so it was neither
dropped nor let through as markup. (No renderer draws a view's altLabel or definition, nor an ArchiMate
relationship's prefLabel; they are written anyway, so a renderer that starts drawing them is covered. The C4, UML and
DDD subtitles name the viewpoint from the renderer's own table, not from the model. BPMN gatewayDirection and
isExecutable go through the same attribute writer as isInterrupting and processType.) Rendering needs elkjs (`npm ci --prefix tools/elk --ignore-scripts`)."""
import re
from xml.etree import ElementTree

import pytest

from conftest import commit_all
from aisep import server as S, tools as T, write_tools as W

P = "https://aisep.example/model/procurement/"
H = "<script>alert(1)</script>\" onload=\"alert(2)' onmouseover='alert(3)]]>&amp;<foreignObject><iframe/>"
ACTIVE_TAGS = {"script", "foreignObject", "iframe", "img", "a", "use", "image", "animate", "set", "object", "embed"}


def h(where):
    return f"{H}#{where}"


def ttl(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"@zh'


PREFIXES = f"""@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix arch: <https://meta.linked.archi/core#> .
@prefix am4: <https://meta.linked.archi/archimate4/onto#> .
@prefix c4: <https://meta.linked.archi/c4/onto#> .
@prefix uml: <https://meta.linked.archi/uml/onto#> .
@prefix bpmn: <https://meta.linked.archi/bpmn/onto#> .
@prefix ddd: <https://aisep.example/ont/ddd#> .
@prefix : <{P}> .
"""
IN = f"arch:inModel <{P}>"
HOSTILE_TTL = PREFIXES + f"""
:evilRole a am4:Role ; {IN} ; skos:prefLabel {ttl(h("am4-elem"))} ; skos:definition {ttl(h("am4-def"))} .
:rel-evilRole-assigned-quoteApproval a am4:Assignment ; {IN} ; arch:source :evilRole ; arch:target :quoteApproval ;
    skos:prefLabel {ttl(h("am4-rel"))} .
:view-evilVp a arch:Diagram ; {IN} ; skos:prefLabel {ttl(h("am4-vpview"))} ; arch:viewConformsToViewpoint :evilVp .
:evilVp skos:prefLabel {ttl(h("am4-vp"))} .  # a viewpoint the model declares: its name is the SVG subtitle
:evilRole arch:inView :view-evilVp .

:evilContainer a c4:Container ; {IN} ; skos:prefLabel {ttl(h("c4-elem"))} ; skos:definition {ttl(h("c4-def"))} ;
    c4:technology {ttl(h("c4-tech"))} .
:rel-procurementPlatform-hasContainer-evilContainer a c4:ContainerContainment ; {IN} ;
    arch:source :procurementPlatform ; arch:target :evilContainer .
:evilComponent a c4:Component ; {IN} ; skos:prefLabel {ttl(h("c4-comp"))} ; c4:technology {ttl(h("c4-comptech"))} .
:rel-evilContainer-hasComponent-evilComponent a c4:ComponentContainment ; {IN} ;
    arch:source :evilContainer ; arch:target :evilComponent .
:rel-procurementManagerUser-uses-evilContainer a c4:Using ; {IN} ; arch:source :procurementManagerUser ;
    arch:target :evilContainer ; skos:prefLabel {ttl(h("c4-rel"))} ; c4:technology {ttl(h("c4-reltech"))} .

:EvilPackage a uml:Package ; {IN} ; skos:prefLabel {ttl(h("uml-pkg"))} .
:EvilClass a uml:Class ; {IN} ; skos:prefLabel {ttl(h("uml-class"))} .
:EvilClass-attr a uml:Property ; {IN} ; skos:prefLabel {ttl(h("uml-attr"))} ; uml:defaultValue {ttl(h("uml-default"))} .
:EvilClass-op a uml:Operation ; {IN} ; skos:prefLabel {ttl(h("uml-op"))} .
:has-EvilPackage-EvilClass a arch:HasPart ; {IN} ; arch:source :EvilPackage ; arch:target :EvilClass .
:has-EvilClass-attr a arch:HasPart ; {IN} ; arch:source :EvilClass ; arch:target :EvilClass-attr .
:has-EvilClass-op a arch:HasPart ; {IN} ; arch:source :EvilClass ; arch:target :EvilClass-op .
:rel-EvilClass-assoc-QuotationEntity a uml:Association ; {IN} ; arch:source :EvilClass ; arch:target :QuotationEntity ;
    skos:prefLabel {ttl(h("uml-rel"))} .
:view-evilUml a arch:Diagram ; {IN} ; skos:prefLabel {ttl(h("uml-view"))} ;
    arch:viewConformsToViewpoint <https://meta.linked.archi/uml/viewpoints#ClassDiagram> .
:EvilClass arch:inView :view-evilUml . :QuotationEntity arch:inView :view-evilUml .

:evilBC a ddd:BoundedContext ; {IN} ; skos:prefLabel {ttl(h("ddd-bc"))} .
:evilAggregate a ddd:Aggregate ; {IN} ; skos:prefLabel {ttl(h("ddd-agg"))} .
:rel-evilBC-owns-evilAggregate a ddd:Ownership ; {IN} ; arch:source :evilBC ; arch:target :evilAggregate .
:rel-evilBC-partner-quotationBC a ddd:Partnership ; {IN} ; arch:source :evilBC ; arch:target :quotationBC .
:rel-evilBC-ud-quotationBC a ddd:UpstreamDownstream ; {IN} ; arch:source :evilBC ; arch:target :quotationBC ;
    ddd:exposedAggregate :evilAggregate ; ddd:upstreamRole :evilUpRole ; ddd:downstreamRole :evilDownRole .
:rel-evilBC-cs-quotationBC a ddd:CustomerSupplier ; {IN} ; arch:source :evilBC ; arch:target :quotationBC ;
    ddd:exposedAggregate :evilAggregate .
:evilUpRole skos:inScheme ddd:UpstreamRoleScheme ; skos:notation {ttl(h("ddd-upnote"))} ;
    skos:prefLabel {ttl(h("ddd-uprole"))} .
:evilDownRole skos:inScheme ddd:DownstreamRoleScheme ; skos:notation {ttl(h("ddd-downnote"))} ;
    skos:prefLabel {ttl(h("ddd-downrole"))} .

:bpmnEvil a bpmn:Process ; {IN} ; skos:prefLabel {ttl(h("bpmn-process"))} ; bpmn:processType {ttl(h("bpmn-ptype"))} ;
    bpmn:flowElements :evilStart , :evilTask , :evilSf .
:evilStart a bpmn:StartEvent ; {IN} ; skos:prefLabel {ttl(h("bpmn-start"))} ; bpmn:isInterrupting {ttl(h("bpmn-interrupt"))} .
:evilTask a bpmn:UserTask ; {IN} ; skos:prefLabel {ttl(h("bpmn-task"))} .
:evilSf a bpmn:SequenceFlow ; {IN} ; arch:source :evilStart ; arch:target :evilTask ; skos:prefLabel {ttl(h("bpmn-flow"))} .
"""


def cfg(repo):
    return T.Config(allow_roots=(str(repo.parent),), repo=str(repo))


@pytest.fixture
def erepo(repo):
    with open(repo / "models" / "procurement" / "evil.ttl", "w", encoding="utf-8") as fh:
        fh.write(HOSTILE_TTL)
    commit_all(repo, "hostile text")
    # the view text an agent writes: model_add_view, for both viewpoint families it accepts
    W.model_add_view(cfg(repo), "procurement", "evilAm4", "am4vp:LayeredViewpoint", h("am4-view"), altLabel=h("am4-alt"),
                     definition=h("am4-viewdef"), members=["procurement:evilRole", "procurement:quoteApproval",
                                                           "procurement:rel-evilRole-assigned-quoteApproval"],
                     repo=str(repo))
    W.model_add_view(cfg(repo), "procurement", "evilC4", "c4vp:ContainerDiagram", h("c4-view"), altLabel=h("c4-alt"),
                     definition=h("c4-viewdef"), members=["procurement:procurementPlatform", "procurement:evilContainer",
                                                          "procurement:procurementManagerUser",
                                                          "procurement:rel-procurementManagerUser-uses-evilContainer"],
                     repo=str(repo))
    commit_all(repo, "hostile views")
    return repo


def render(repo, **args):
    r = S.call(cfg(repo), "model_render_view", args)
    assert not r.is_error, r.structured_content
    return r.structured_content


def assert_inert(xml, expected):
    """Strict parse; no active element or attribute; every expected string verbatim in one text
    node, one attribute value, or (whitespace aside) the run of text nodes a wrapped label is split into."""
    assert H not in xml and "<script" not in xml and "<foreignObject" not in xml and "<iframe" not in xml
    root = ElementTree.fromstring(xml.encode("utf-8"))
    values = []
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        assert tag not in ACTIVE_TAGS, tag
        for k, v in el.attrib.items():
            k = k.rsplit("}", 1)[-1].lower()
            assert not k.startswith("on") and k != "href", (tag, k)
            values.append(v)
        values += [el.text or "", el.tail or ""]
    # a long label is wrapped over consecutive <text> lines, the break taking the space it falls on
    run = re.sub(r"\s", "", "".join(el.text or "" for el in root.iter()))
    missing = [e for e in expected if not any(e in v for v in values) and re.sub(r"\s", "", e) not in run]
    assert not missing, missing


CASES = [
    ("archimate", {"view": "procurement:view-evilAm4"}, "svg", "am4-view", ["am4-view", "am4-elem", "am4-def"]),
    ("archimate-vp", {"view": "procurement:view-evilVp"}, "svg", "am4-vpview", ["am4-vpview", "am4-vp", "am4-elem"]),
    ("c4-view", {"view": "procurement:view-evilC4"}, "svg", "c4-view", ["c4-view", "c4-elem", "c4-def", "c4-tech", "c4-rel"]),
    ("c4-scope", {"c4viewpoint": "ContainerDiagram", "of": "procurement:procurementPlatform"}, "svg", None,
     ["c4-elem", "c4-tech", "c4-rel"]),
    ("c4-boundary", {"c4viewpoint": "ComponentDiagram", "of": "procurement:evilContainer"}, "svg", "c4-elem",
     ["c4-elem", "c4-tech", "c4-comp", "c4-comptech"]),  # the container is a boundary here: its title line carries tech
    ("uml", {"view": "procurement:view-evilUml"}, "svg", "uml-view",
     ["uml-view", "uml-pkg", "uml-class", "uml-attr", "uml-default", "uml-op", "uml-rel"]),
    ("ddd-map", {"dddviewpoint": "ContextMap", "model": "procurement"}, "svg", None, ["ddd-bc", "ddd-agg", "ddd-upnote", "ddd-uprole",
                                                                                "ddd-downnote", "ddd-downrole"]),
    ("ddd-aggregate", {"dddviewpoint": "AggregateDiagram", "of": "procurement:evilBC"}, "svg", "ddd-bc",
     ["ddd-bc", "ddd-agg"]),
    ("bpmn", {"process": "procurement:bpmnEvil"}, "content", "bpmn-process",
     ["bpmn-process", "bpmn-ptype", "bpmn-start", "bpmn-interrupt", "bpmn-task", "bpmn-flow"]),
]


@pytest.mark.parametrize("name, args, key, title, expected", CASES, ids=[c[0] for c in CASES])
def test_model_text_is_escaped_in_every_output(erepo, name, args, key, title, expected):
    r = render(erepo, **args)
    if title:
        assert h(title) in r["title"]  # the JSON title is the raw text; only the XML escapes it
    assert_inert(r[key], [h(e) for e in expected])


def test_view_text_from_model_add_view_is_listed_raw(erepo):
    # the listing is JSON, not XML: the text an agent wrote comes back unchanged (escaping is the renderer's job)
    m = S.call(cfg(erepo), "model_list_views", {"model": "procurement"}).structured_content["models"][0]
    views = {v["iri"]: v for v in m["views"]}
    assert views[P + "view-evilAm4"]["label"] == h("am4-view"), views[P + "view-evilAm4"]
    assert views[P + "view-evilC4"]["label"] == h("c4-view"), views[P + "view-evilC4"]


# ── IRIs are data too ──────────────────────────────────────────────────────────────────────────────────────────────
# A Turtle IRIREF may hold & and ' (it excludes only <>"{}|^`\ and space), so a local name can carry them into the
# data-iri, data-source, data-target, data-parent, data-for and data-via attributes. The tail mixes a bare & (unescaped,
# the SVG no longer parses), an &amp; (unescaped, it parses but reads back as a different IRI) and a ' (would end a
# single-quoted attribute). The model is self-contained: it draws no element of the procurement example.
Q = "&amp;'&x"


def q(name):
    return f"{P}{name}{Q}"


def iri(name):
    return f"<{q(name)}>"


IRI_TTL = PREFIXES + f"""
{iri("qRole")} a am4:Role ; {IN} ; skos:prefLabel "q role"@en ; arch:inView {iri("view-qAm4")} .
{iri("qProcess")} a am4:Process ; {IN} ; skos:prefLabel "q process"@en ; arch:inView {iri("view-qAm4")} .
{iri("rel-qRole-assigned-qProcess")} a am4:Assignment ; {IN} ; arch:source {iri("qRole")} ; arch:target {iri("qProcess")} ;
    arch:inView {iri("view-qAm4")} .
{iri("view-qAm4")} a arch:Diagram ; {IN} ; skos:prefLabel "q am4 view"@en ;
    arch:viewConformsToViewpoint <https://meta.linked.archi/archimate4/viewpoints#LayeredViewpoint> .

{iri("qSystem")} a c4:SoftwareSystem ; {IN} ; skos:prefLabel "q system"@en .
{iri("qContainer")} a c4:Container ; {IN} ; skos:prefLabel "q container"@en .
{iri("qComponent")} a c4:Component ; {IN} ; skos:prefLabel "q component"@en .
{iri("qPerson")} a c4:Person ; {IN} ; skos:prefLabel "q person"@en .
{iri("rel-qSystem-hasContainer-qContainer")} a c4:ContainerContainment ; {IN} ;
    arch:source {iri("qSystem")} ; arch:target {iri("qContainer")} .
{iri("rel-qContainer-hasComponent-qComponent")} a c4:ComponentContainment ; {IN} ;
    arch:source {iri("qContainer")} ; arch:target {iri("qComponent")} .
{iri("rel-qPerson-uses-qContainer")} a c4:Using ; {IN} ; arch:source {iri("qPerson")} ; arch:target {iri("qContainer")} ;
    skos:prefLabel "q uses"@en .

{iri("QPackage")} a uml:Package ; {IN} ; skos:prefLabel "q package"@en .
{iri("QClass")} a uml:Class ; {IN} ; skos:prefLabel "q class"@en ; arch:inView {iri("view-qUml")} .
{iri("QOther")} a uml:Class ; {IN} ; skos:prefLabel "q other"@en ; arch:inView {iri("view-qUml")} .
{iri("QClass-attr")} a uml:Property ; {IN} ; skos:prefLabel "q attr"@en .
{iri("QSubPackage")} a uml:Package ; {IN} ; skos:prefLabel "q sub package"@en .
{iri("has-QPackage-QSubPackage")} a arch:HasPart ; {IN} ; arch:source {iri("QPackage")} ; arch:target {iri("QSubPackage")} .
{iri("has-QSubPackage-QClass")} a arch:HasPart ; {IN} ; arch:source {iri("QSubPackage")} ; arch:target {iri("QClass")} .
{iri("has-QClass-attr")} a arch:HasPart ; {IN} ; arch:source {iri("QClass")} ; arch:target {iri("QClass-attr")} .
{iri("rel-QClass-assoc-QOther")} a uml:Association ; {IN} ; arch:source {iri("QClass")} ; arch:target {iri("QOther")} .
{iri("view-qUml")} a arch:Diagram ; {IN} ; skos:prefLabel "q uml view"@en ;
    arch:viewConformsToViewpoint <https://meta.linked.archi/uml/viewpoints#ClassDiagram> .

{iri("qBC")} a ddd:BoundedContext ; {IN} ; skos:prefLabel "q context"@en .
{iri("qOtherBC")} a ddd:BoundedContext ; {IN} ; skos:prefLabel "q other context"@en .
{iri("qAggregate")} a ddd:Aggregate ; {IN} ; skos:prefLabel "q aggregate"@en .
{iri("rel-qBC-owns-qAggregate")} a ddd:Ownership ; {IN} ; arch:source {iri("qBC")} ; arch:target {iri("qAggregate")} .
{iri("rel-qBC-partner-qOtherBC")} a ddd:Partnership ; {IN} ; arch:source {iri("qBC")} ; arch:target {iri("qOtherBC")} .

{iri("qBpmn")} a bpmn:Process ; {IN} ; skos:prefLabel "q process"@en ;
    bpmn:flowElements {iri("qStart")} , {iri("qTask")} , {iri("qSf")} .
{iri("qStart")} a bpmn:StartEvent ; {IN} ; skos:prefLabel "q start"@en .
{iri("qTask")} a bpmn:UserTask ; {IN} ; skos:prefLabel "q task"@en .
{iri("qSf")} a bpmn:SequenceFlow ; {IN} ; arch:source {iri("qStart")} ; arch:target {iri("qTask")} .
"""


@pytest.fixture
def qrepo(repo):
    with open(repo / "models" / "procurement" / "iri.ttl", "w", encoding="utf-8") as fh:
        fh.write(IRI_TTL)
    commit_all(repo, "IRIs with & and '")
    return repo


def attrs(svg):
    """(data-kind, attribute, value) for every data-iri / -source / -target / -parent / -for / -via, read by a strict parse."""
    root = ElementTree.fromstring(svg.encode("utf-8"))
    return {(el.get("data-kind"), k, v) for el in root.iter() for k, v in el.attrib.items()
            if k in ("data-iri", "data-source", "data-target", "data-parent", "data-for", "data-via")}


E, R = "element", "relationship"
IRI_CASES = [
    ("archimate", {"view": q("view-qAm4")},
     {(E, "data-iri", q("qRole")), (E, "data-iri", q("qProcess")), (R, "data-iri", q("rel-qRole-assigned-qProcess")),
      (R, "data-source", q("qRole")), (R, "data-target", q("qProcess"))}),
    ("c4-container", {"c4viewpoint": "ContainerDiagram", "of": q("qSystem")},
     {(E, "data-iri", q("qContainer")), (E, "data-iri", q("qPerson")), (R, "data-iri", q("rel-qPerson-uses-qContainer")),
      (R, "data-source", q("qPerson")), (R, "data-target", q("qContainer"))}),
    ("c4-component", {"c4viewpoint": "ComponentDiagram", "of": q("qContainer")},
     {(E, "data-iri", q("qComponent")), (E, "data-parent", q("qContainer"))}),
    ("uml", {"view": q("view-qUml")},
     {(E, "data-iri", q("QClass")), (E, "data-parent", q("QSubPackage")), ("package", "data-iri", q("QPackage")),
      ("package", "data-iri", q("QSubPackage")), ("package", "data-parent", q("QPackage")),
      ("feature", "data-iri", q("QClass-attr")), (R, "data-iri", q("rel-QClass-assoc-QOther")),
      (R, "data-source", q("QClass")), (R, "data-target", q("QOther"))}),
    ("ddd-map", {"dddviewpoint": "ContextMap", "model": "procurement"},
     {(E, "data-iri", q("qBC")), (E, "data-iri", q("qOtherBC")), (R, "data-iri", q("rel-qBC-partner-qOtherBC")),
      (R, "data-source", q("qBC")), (R, "data-target", q("qOtherBC")),
      ("edge-label", "data-for", q("rel-qBC-partner-qOtherBC"))}),
    ("ddd-aggregate", {"dddviewpoint": "AggregateDiagram", "of": q("qBC")},
     {("aggregate", "data-iri", q("qAggregate")), ("aggregate", "data-parent", q("qBC")),
      ("aggregate", "data-via", q("rel-qBC-owns-qAggregate"))}),
]


@pytest.mark.parametrize("name, args, expected", IRI_CASES, ids=[c[0] for c in IRI_CASES])
def test_iris_are_escaped_in_every_svg(qrepo, name, args, expected):
    svg = render(qrepo, **args)["svg"]
    assert Q not in svg  # every & of the IRI is written as &amp;
    got = attrs(svg)  # strict XML: an unescaped & is a parse error
    missing = expected - got
    assert not missing, (missing, sorted(v for v in got if Q in v[2]))


def test_bpmn_refuses_an_iri_that_is_not_an_id(qrepo):
    # BPMN element ids are the local names, and an id must be an ASCII NCName bpmn-js can load (docs/specs/bpmn-view.md
    # §3): a local name with & or ' is refused, not escaped
    r = S.call(cfg(qrepo), "model_render_view", {"process": q("qBpmn")})
    assert r.is_error
    e = r.structured_content["error"]
    assert e["code"] == "INVALID_ARGUMENT" and e["details"]["rejectedFields"] == ["process"], e
    assert "NCName" in e["message"] and "qBpmn" in e["message"], e  # refused for its ids, not for anything else

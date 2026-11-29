"""#167 (#137 follow-up F8): write tools and actions never add, change or remove an instance of a governance type
(aisep:ApprovalRecord, aisep:AgentActivity, aisep:AIAgent and their subclasses). models/<slug>/governance.ttl cannot be
refused by path (it is the default file for ordinary elements), so the guard sits on the type, in writer.transaction,
the one door every write tool and action goes through. Also: a write through a symlink into governance/ is refused,
and refusals say why in details.reason (error codes unchanged)."""
import hashlib, os, re

import pyoxigraph as ox
import pytest

from conftest import commit_all, git
from aisep import tools as T, write_tools as W, writer
from aisep.errors import AisepError

M = "https://aisep.example/model/procurement/"
GOVTTL = "models/procurement/governance.ttl"
GOVDIR = "models/procurement/governance"
REC = M + "approval-20261119-arch-baseline"
PREF = "http://www.w3.org/2004/02/skos/core#prefLabel"
BOT = ("\n:bot a aisep:AIAgent ;\n    arch:inModel <https://aisep.example/model/procurement/> ;\n"
       "    skos:prefLabel \"编码代理\"@zh .\n")
SUBCLASS = ("\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
            ":CodingAgent rdfs:subClassOf aisep:AIAgent ; skos:prefLabel \"编码代理类\"@zh .\n")


def cfg(repo):
    return T.Config(allow_roots=(str(repo.parent),))


def snap(repo):
    out = {}
    for d, _, fs in os.walk(repo / "models"):
        for f in fs:
            p = os.path.join(d, f)
            out[os.path.relpath(p, repo)] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return out


def refused(code, fn, repo, *a, **kw):
    before = snap(repo)
    with pytest.raises(AisepError) as ei:
        fn(cfg(repo), *a, repo=str(repo), **kw)
    assert ei.value.code == code, (ei.value.code, ei.value.args, ei.value.details)
    assert snap(repo) == before
    return ei.value


def append_commit(repo, rel, text):
    with open(repo / rel, "a", encoding="utf-8") as f:
        f.write(text)
    commit_all(repo, "fixture")


# ------------------------------------------------------------------ type-level guard

def test_add_ai_agent_refused(repo):
    e = refused("PROTECTED_RESOURCE", W.model_add_element, repo, "procurement", "aisep:AIAgent", "代理", slug="bot")
    assert e.details["reason"] == "governance-type" and e.details["iri"] == M + "bot", e.details
    assert e.details["types"] == ["aisep:AIAgent"]


def test_add_instance_of_model_subclass_of_ai_agent_refused(repo):
    """A model-level specialisation (G6) of aisep:AIAgent is a governance type too."""
    append_commit(repo, GOVTTL, SUBCLASS)
    e = refused("PROTECTED_RESOURCE", W.model_add_element, repo, "procurement", M + "CodingAgent", "代理", slug="bot")
    assert e.details["reason"] == "governance-type" and e.details["iri"] == M + "bot", e.details


@pytest.mark.parametrize("op", ["labels", "remove"])
def test_change_or_remove_ai_agent_refused(repo, op):
    append_commit(repo, GOVTTL, BOT)
    if op == "labels":
        e = refused("PROTECTED_RESOURCE", W.model_set_labels, repo, M + "bot", prefLabel="改名")
    else:
        e = refused("PROTECTED_RESOURCE", W.model_remove, repo, M + "bot")
    assert e.details["reason"] == "governance-type" and e.details["iri"] == M + "bot", e.details


def test_transaction_refuses_edit_of_approval_record(repo):
    """The guard is in writer.transaction itself, not only at each tool's entry: a plan that changes a record's label
    in governance.ttl (a path check_paths lets through) is refused before anything is written."""
    old = ox.Literal("报价审批流程架构基线批准", language="zh")
    new = ox.Literal("改过的批准", language="zh")
    text = (repo / GOVTTL).read_text(encoding="utf-8")
    assert f'"{old.value}"@zh' in text

    def build(ws, ctx):
        return {"result": {}, "edits": {GOVTTL: text.replace(old.value, new.value)},
                "removed": {GOVTTL: {(REC, PREF, old)}},
                "added": {GOVTTL: [ox.Triple(ox.NamedNode(REC), ox.NamedNode(PREF), new)]}}

    before = snap(repo)
    with pytest.raises(AisepError) as ei:
        writer.transaction(cfg(repo), str(repo), build)
    assert ei.value.code == "PROTECTED_RESOURCE" and ei.value.details["reason"] == "governance-type"
    assert ei.value.details["iri"] == REC and ei.value.details["types"] == ["aisep:ApprovalRecord"]
    assert snap(repo) == before


def test_ordinary_writes_to_governance_ttl_still_work(repo):
    """Positive twin: governance.ttl stays writable for elements that are not governance records."""
    r = W.model_add_element(cfg(repo), "procurement", "arch:Stakeholder", "采购经理", slug="buyer", repo=str(repo))
    assert r["changed"] and r["file"] == GOVTTL
    r = W.model_set_labels(cfg(repo), M + "buyer", prefLabel="采购主管", repo=str(repo))
    assert r["changed"]


# ------------------------------------------------------------------ records already written as a blank node

IN = f"arch:inModel <{M}>"
RECORD = f'a aisep:ApprovalRecord ; {IN} ; skos:prefLabel "记录"@zh ; aisep:approves :quoteApproval'
ACTIVITY = f'a aisep:AgentActivity ; {IN} ; skos:prefLabel "活动"@zh'
AGENT = f'a aisep:AIAgent ; {IN} ; skos:prefLabel "代理"@zh'
KINDS = {"aisep:ApprovalRecord": "记录", "aisep:AgentActivity": "活动", "aisep:AIAgent": "代理"}
RANDOM_ID = re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{24,32}(?![0-9a-fA-F])")  # a pyoxigraph blank node label
ANON = {  # every write is refused while one of these is in the workspace: turtle, types of the node
    "record": (f"[] {RECORD} .", "aisep:ApprovalRecord"),
    "activity": (f"[] {ACTIVITY} .", "aisep:AgentActivity"),
    "agent": (f"[] {AGENT} .", "aisep:AIAgent"),
    "nested": (f":supplier skos:note [ {AGENT} ] .", "aisep:AIAgent"),
    "subclass": (f"[] a :CodingAgent ; {IN} ; skos:prefLabel \"代理\"@zh .{SUBCLASS}", "aisep:AIAgent"),
}
FREE = {  # no refusal: the node compares equal before and after, or is not a model member
    "named-record": f":rec {RECORD} .",
    "named-activity": f":act {ACTIVITY} .",
    "named-agent": f":bot {AGENT} .",
    "fixed-label": f"_:b {RECORD} .",
    "no-inModel": '[] a aisep:AIAgent ; skos:prefLabel "代理"@zh .',
}


def blocked(repo, fn=W.model_set_labels, *a, **kw):
    """An unrelated write, refused twice with the same report and no random label in it."""
    a, kw = a or (M + "supplier",), kw or {"prefLabel": "改名"}
    e, again = (refused("PROTECTED_RESOURCE", fn, repo, *a, **kw) for _ in (0, 1))
    for k in ("message", "hint", "details"):
        assert getattr(e, k) == getattr(again, k), k
        assert not RANDOM_ID.search(str(getattr(e, k))), (k, getattr(e, k))
    assert e.details["reason"] == "governance-type"
    return e


@pytest.mark.parametrize("case", ANON)
def test_anonymous_record_refusal_names_file_and_content(repo, case):
    ttl, kind = ANON[case]
    append_commit(repo, GOVTTL, "\n" + ttl + "\n")
    e = blocked(repo)
    node = e.details["iri"]
    assert node.startswith(f"{GOVTTL}: blank node [ ") and f"skos:prefLabel '{KINDS[kind]}'" in node
    assert f"arch:inModel {M} ; " in node and ("aisep:approves procurement:quoteApproval" in node) == (case == "record")
    assert e.message.startswith(f"{node} 是用空白节点写的治理记录（{kind}）"), e.message
    for part in ("写入前后无法比对", "判断不了这次写入有没有动到它", "所以它在工作区里时 model_* 写工具与动作的改动一律拒绝"):
        assert part in e.message, e.message
    for part in (GOVTTL, "命名 IRI", "删掉", "governance_record_approval"):
        assert part in e.hint, e.hint
    assert e.details["types"] == [kind] and e.details["iris"] == [node]
    assert e.details["blankNodes"] == [{"file": GOVTTL, "node": node, "types": [kind]}]


@pytest.mark.parametrize("case", FREE)
def test_named_fixed_or_non_member_record_does_not_block(repo, case):
    append_commit(repo, GOVTTL, "\n" + FREE[case] + "\n")
    r = W.model_set_labels(cfg(repo), M + "supplier", prefLabel="改名", repo=str(repo), dryRun=True)
    assert r["changed"]


def test_several_anonymous_records_all_listed_in_a_stable_order(repo):
    """Six different ones (order must not come from the random labels) and one written twice word for word (two nodes)."""
    append_commit(repo, GOVTTL, "".join(f'\n[] a aisep:AIAgent ; {IN} ; skos:prefLabel "代理{c}"@zh .' for c in "fbadcea") + "\n")
    e = blocked(repo)
    nodes = [n["node"] for n in e.details["blankNodes"]]
    assert [n.split("'代理")[1][0] for n in nodes] == list("aabcdef")
    assert e.details["iris"] == nodes[1:] and "另有 6 处" in e.message and e.details["iri"] == nodes[0]


def test_write_that_also_touches_a_named_record(repo):
    """The anonymous record comes first; the record this very write would add is listed too, by its IRI."""
    append_commit(repo, GOVTTL, "\n" + ANON["agent"][0] + "\n")
    e = blocked(repo, W.model_add_element, "procurement", "aisep:AIAgent", "代理", slug="bot")
    assert e.details["iris"] == [e.details["iri"], M + "bot"] and len(e.details["blankNodes"]) == 1


@pytest.mark.parametrize("into", ["added", "removed"])
def test_anonymous_record_the_write_itself_adds_or_removes(repo, into):
    """Really added or removed by the plan: shown the same way, without the reason about nodes that cannot be compared."""
    with_it = {GOVTTL: ((repo / GOVTTL).read_text(encoding="utf-8") + f"\n[] {AGENT} .\n").encode("utf-8")}
    ws = writer.Workspace(str(repo))
    base, cand = (ws.ctx(), ws.ctx(with_it)) if into == "added" else (ws.ctx(with_it), ws.ctx())
    with pytest.raises(AisepError) as ei:
        writer.check_governance(base, cand, {}, {})
    e = ei.value
    assert e.details["iri"].startswith(f"{GOVTTL}: blank node [ ") and e.details["types"] == ["aisep:AIAgent"]
    assert "无法比对" not in e.message and len(e.details["blankNodes"]) == 1


def test_changing_a_fixed_label_record_is_not_called_anonymous(repo):
    """A write whose plan really edits a record written `_:b`: shown by file and content, without the reason that only
    holds for anonymous nodes."""
    append_commit(repo, GOVTTL, f"\n_:b {AGENT} .\n")
    text = (repo / GOVTTL).read_text(encoding="utf-8")
    old, new = ox.Literal("代理", language="zh"), ox.Literal("改过", language="zh")

    base = writer.Workspace(str(repo)).ctx()
    cand = writer.Workspace(str(repo)).ctx({GOVTTL: text.replace('"代理"@zh', '"改过"@zh').encode("utf-8")})
    with pytest.raises(AisepError) as ei:
        writer.check_governance(base, cand, {GOVTTL: {("b", PREF, old)}},
                                {GOVTTL: [ox.Triple(ox.BlankNode("b"), ox.NamedNode(PREF), new)]})
    e = ei.value
    assert e.details["iri"].startswith(f"{GOVTTL}: blank node [ ") and "skos:prefLabel '代理'" in e.details["iri"]
    assert "无法比对" not in e.message and len(e.details["blankNodes"]) == 1


# ------------------------------------------------------------------ readable reasons on path refusals

@pytest.mark.parametrize("path,reason", [(GOVDIR + "/x.ttl", "governance-directory"),
                                         ("models/procurement/../x.ttl", "path-not-normalised")])
def test_check_paths_reason(path, reason):
    with pytest.raises(AisepError) as ei:
        writer.check_paths({"edits": {path: ""}})
    assert ei.value.code == "INVALID_ARGUMENT" and ei.value.details == {"file": path, "reason": reason}


# ------------------------------------------------------------------ symlinks into governance/

@pytest.fixture
def govrec(repo):
    os.makedirs(repo / GOVDIR)
    (repo / GOVDIR / "rec.ttl").write_text("@prefix : <https://aisep.example/model/procurement/> .\n", encoding="utf-8")
    commit_all(repo, "governance dir")
    return repo / GOVDIR / "rec.ttl"


@pytest.mark.parametrize("ignored", [False, True])
def test_file_symlink_into_governance_refused(repo, govrec, ignored):
    """models/<slug>/linked.ttl -> governance/rec.ttl: a write tool aimed at the link never reaches the record. Seen by
    the workspace scan, or (ignored, so not part of the model) caught when the file is opened for the write."""
    os.symlink("governance/rec.ttl", repo / "models/procurement/linked.ttl")
    if ignored:
        with open(repo / ".git/info/exclude", "a") as f:
            f.write("models/procurement/linked.ttl\n")
    rec = govrec.read_bytes()
    e = refused("PATH_OUTSIDE_ROOT", W.model_add_element, repo, "procurement", "am4:BusinessObject", "发票",
                slug="invoice", file="models/procurement/linked.ttl")
    assert govrec.read_bytes() == rec and os.path.islink(repo / "models/procurement/linked.ttl"), e.details
    assert not [f for f in os.listdir(repo / GOVDIR) if f != "rec.ttl"]


def test_dir_symlink_into_governance_refused(repo, govrec):
    """models/<slug>/gov -> governance/: a plan naming gov/new.ttl passes the path check (gov is not governance) and is
    refused when the directory is opened without following links."""
    os.symlink("governance", repo / "models/procurement/gov")
    target = "models/procurement/gov/new.ttl"
    triple = ox.Triple(ox.NamedNode(M + "x"), ox.NamedNode(PREF), ox.Literal("x", language="zh"))

    def build(ws, ctx):
        return {"result": {}, "edits": {target: f'<{M}x> <{PREF}> "x"@zh .\n'}, "removed": {}, "added": {target: [triple]}}

    before = snap(repo)
    with pytest.raises(AisepError) as ei:
        writer.transaction(cfg(repo), str(repo), build)
    assert ei.value.code == "PATH_OUTSIDE_ROOT", (ei.value.code, ei.value.details)
    assert snap(repo) == before and sorted(os.listdir(repo / GOVDIR)) == ["rec.ttl"]

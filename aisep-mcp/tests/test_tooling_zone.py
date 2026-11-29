"""ADR-030 / issue #169: tool zone (aisep:toolingLoads, Ctx.tool_store) versus domain zone (Ctx.store).

Regression 1: on one snapshot, a Ctx of all modules and one without ext-actions see the same domain (G7 declared
predicates, the write tools' class table, supers, uf, Gates, the impact dependency table, model_query samples,
shape_hits, the L3 domain runs). Regression 2: a wide domain shape (sh:targetSubjectsOf skos:prefLabel) never focuses
an action or catalogue node. Regression 3: model files using tool-zone terms fail L1 with tooling-term-in-model, and
the write tools cannot instantiate aisep:ActionType. (Regression 4, check 9, is in test_merge_check_negatives.py.)
"""
import collections, glob, os, re

import pytest

from aisep import core, tools, write_tools
from aisep.errors import AisepError

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SOURCES = sorted(glob.glob(os.path.join(ROOT, "models", "**", "*.ttl"), recursive=True))
AI = core.AISEP
TOOL_RULE = "tooling-term-in-model"


def full_mods():
    return core.discover(ROOT)


def bare_mods():
    return [m for m in core.discover(ROOT) if m.name != "ext-actions"]


def _norm(v):
    """Blank-node labels differ between two parses: compare them as one placeholder."""
    if isinstance(v, dict):
        return {k: ("_" if isinstance(x, dict) and x.get("type") == "bnode" else _norm(x)) for k, x in v.items()}
    if isinstance(v, list):
        return sorted((_norm(x) for x in v), key=repr)
    return v


QUERIES = ["SELECT (COUNT(*) AS ?n) WHERE { ?s skos:prefLabel ?l }",
           "SELECT (COUNT(DISTINCT ?c) AS ?n) WHERE { ?c a owl:Class }",
           "SELECT ?s ?p WHERE { ?s ?p am4:Aggregation }"]


def domain_view(ctx):
    values = " ".join(f"<{k}>" for k in core.PROPERTY_DECL)
    g7 = {p for (p,) in ctx.rows(f"""SELECT DISTINCT ?p WHERE {{ GRAPH ?g {{ ?p a ?k }} {ctx.onto_graph_filter()}
                                     VALUES ?k {{ {values} }} }}""")}
    gates = {g for (g,) in ctx.rows(f"SELECT DISTINCT ?x WHERE {{ GRAPH ?g {{ ?x skos:inScheme aisep:Gates }} {ctx.onto_graph_filter()} }}")}
    dep = dict(ctx.rows(f"SELECT ?c ?d WHERE {{ GRAPH ?g {{ ?c aisep:dependency ?d }} {ctx.onto_graph_filter()} }}"))
    hits = collections.Counter((s, sev, msg, tuple(sorted((k, "_" if isinstance(v, core.ox.BlankNode) else v.value)
                                                          for k, v in b.items()))) for s, sev, msg, b in ctx.shape_hits())
    iris = lambda xs: collections.Counter(x if ":" in x else "_" for x in xs)  # a blank-node label has no ":"
    return {"g7": iris(g7), "classes": iris(write_tools._classes(ctx)), "supers": {k: frozenset(v) for k, v in ctx.supers.items()},
            "uf": dict(ctx.uf), "gates": iris(gates), "dep": dep, "hits": hits,
            "query": [_norm(tools._run_query(ctx, q, 100000, 60)["rows"]) for q in QUERIES]}


def l3_domain(ctx):
    core.l3(ctx)
    return collections.Counter(p for p in ctx.problems if p[1] == "L3" and not p[2].startswith("[ext-actions]"))


def test_1_domain_is_the_same_with_and_without_ext_actions():
    full, bare = core.Ctx(full_mods(), SOURCES), core.Ctx(bare_mods(), SOURCES)
    ea = next(m for m in full.mods if m.name == "ext-actions")
    assert {os.path.basename(f) for f in ea.tooling} == {"onto.ttl", "catalog.ttl"}  # not vacuous: the zone exists
    assert any(q.object.value == AI + "ActionType" for q in full.tool_store.quads_for_pattern(None, None, None))
    # each tool file is its own graph urn:aisep:tool:<repository path> (#169 item 2; #198 review)
    assert {q.graph_name.value for q in full.tool_store.quads_for_pattern(None, None, None)} == \
        {core.TOOL_G + full.rel(f) for f in ea.tooling}
    assert not set(ea.tooling) & set(core.onto_files(full.mods, "all") + core.onto_files(full.mods, "hub")
                                     + core.onto_files(full.mods, "none"))
    a, b = domain_view(full), domain_view(bare)
    for k in a:
        assert a[k] == b[k], k
    assert l3_domain(full) == l3_domain(bare)


def test_1_onto_files_drops_a_tool_file_a_manifest_also_loads():
    """The tool filter holds even when a manifest lists the same file under aisep:loads too (#198 review)."""
    mods = full_mods()
    ea = next(m for m in mods if m.name == "ext-actions")
    cat = next(f for f in ea.tooling if f.endswith("catalog.ttl"))
    ea.loads = ea.loads + [cat]
    for scope in ("all", "hub", "none"):
        assert cat not in core.onto_files(mods, scope), scope


WIDE = """@prefix sh: <http://www.w3.org/ns/shacl#> . @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
<urn:test:WideProbe> a sh:NodeShape ; sh:targetSubjectsOf skos:prefLabel ;
    sh:property [ sh:path skos:prefLabel ; sh:maxCount 0 ; sh:severity sh:Info ; sh:message "wide-probe" ] .
"""


def test_2_wide_domain_shape_never_focuses_tool_nodes(tmp_path):
    shp = tmp_path / "wide.ttl"
    shp.write_text(WIDE, encoding="utf-8")
    mods = full_mods()
    runs = {"am4+core"} | {m.name for m in mods if m.shapes and m.name not in core.HUB_MODULES and m.name != "ext-actions"}
    assert {"ddd", "ext-governance"} <= runs  # not vacuous: several per-module domain runs
    for m in mods:  # every domain run: the hub run and each per-module run except the one declaring the tool zone
        if m.shapes and m.name != "ext-actions":
            m.shapes = m.shapes + [str(shp)]
    ctx = core.Ctx(mods, SOURCES)
    core.l3(ctx)
    focus = collections.defaultdict(set)
    for _, layer, text in ctx.problems:
        if layer == "L3" and text.endswith("wide-probe"):
            run, f = re.match(r"^\[([^\]]+)\] (\S+)", text).groups()
            focus[run].add(f)
    assert set(focus) == runs, focus
    tool = {core.short(q.subject.value) for q in ctx.tool_store.quads_for_pattern(None, None, None)
            if isinstance(q.subject, core.ox.NamedNode)}
    assert "aisep:ActionRemoveElement" in tool and "aisep:ActionType" in tool
    for run, fs in focus.items():
        assert any(f.startswith("procurement:") for f in fs), run  # the probe did run over the model
        assert not fs & tool, (run, sorted(fs & tool))


HDR = """@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix prov: <http://www.w3.org/ns/prov#> .
@prefix arch: <https://meta.linked.archi/core#> .
@prefix am4:  <https://meta.linked.archi/archimate4/onto#> .
@prefix aisep: <https://aisep.example/ont/aisep#> .
@prefix : <https://aisep.example/model/t/> .
:t a arch:Model ; skos:prefLabel "测试模型"@zh .
:boss a arch:Stakeholder ; arch:inModel :t ; skos:prefLabel "架构师"@zh .
"""
CASES = {
    "subject": ('aisep:ActionRemoveElement skos:prefLabel "伪造"@zh .', None, "subject"),
    "typed-action": (':x a aisep:ActionType ; arch:inModel :t ; skos:prefLabel "伪动作"@zh .', "x", "rdf:type object"),
    "blank-action": ('[] a aisep:ActionType ; aisep:steps [ a aisep:ActionStep ; aisep:invokes aisep:BasicRemove ] .',
                     None, "rdf:type object"),
    "argument-on-element": (':x a am4:ApplicationComponent ; arch:inModel :t ; skos:prefLabel "组件"@zh ; aisep:argument "k" .',
                            "x", "predicate"),
    "approves-action": (''':x a am4:ApplicationComponent ; arch:inModel :t ; skos:prefLabel "组件"@zh .
:recMeta a aisep:ApprovalRecord ; arch:inModel :t ; skos:prefLabel "记录 recMeta"@zh ;
    aisep:gate aisep:GateArchitecture ; aisep:decision aisep:DecisionApproved ; aisep:approvedBy :boss ;
    aisep:approves aisep:ActionRemoveElement ;
    aisep:evidence "89abcdef0123456789abcdef0123456789abcdef" ; prov:generatedAtTime "2026-11-20T12:00:00Z"^^xsd:dateTime .''',
                        "recMeta", "aisep:approves object"),
}


def _l1(tmp_path, body):
    f = tmp_path / "m.ttl"
    f.write_text(HDR + body + "\n", encoding="utf-8")
    ctx = core.Ctx(full_mods(), [str(f)])
    assert not [p for p in ctx.problems if p[1] == "L0"]
    core.run_check(ctx)
    return ctx


def test_3_control_model_has_no_tooling_finding(tmp_path):
    ctx = _l1(tmp_path, ':x a am4:ApplicationComponent ; arch:inModel :t ; skos:prefLabel "组件"@zh .')
    assert not [i for i in ctx.instances if i[0] == "Violation" and i[1] == "L1"], ctx.problems


@pytest.mark.parametrize("case", sorted(CASES))
def test_3_model_using_tool_terms_fails_l1_by_rule(tmp_path, case):
    body, who, where = CASES[case]
    ctx = _l1(tmp_path, body)
    hits = [i for i in ctx.instances if i[0] == "Violation" and i[1] == "L1" and i[4] == TOOL_RULE]
    assert hits and all(TOOL_RULE in i[2] for i in hits), ctx.problems
    assert any(f"used as {where}" in i[2] for i in hits), [i[2] for i in hits]
    if who:  # focus is the model subject using the term (a stable instance key for the write tools)
        assert any(i[3] == "https://aisep.example/model/t/" + who for i in hits if f"used as {where}" in i[2]), hits


def test_3_tool_term_the_domain_also_declares_is_not_a_tooling_term(tmp_path):
    """A tool-zone IRI that the domain zone declares too is a domain term: using it in a model is no
    tooling-term-in-model finding (#198 review). Twin: the same model without the domain declaration is one."""
    body = CASES["argument-on-element"][0]
    f = tmp_path / "m.ttl"
    f.write_text(HDR + body + "\n", encoding="utf-8")
    for declared in (True, False):
        ctx = core.Ctx(full_mods(), [str(f)])
        if declared:
            ctx.store.add(core.ox.Quad(core.ox.NamedNode(AI + "argument"), core.ox.NamedNode(core.A),
                                       core.ox.NamedNode(core.NS["owl"] + "DatatypeProperty"),
                                       core.ox.NamedNode(core.ONTO_G + "modules/aisep-core/onto.ttl")))
        core.run_check(ctx)
        hits = [i for i in ctx.instances if i[1] == "L1" and i[4] == TOOL_RULE]
        assert bool(hits) != declared, (declared, hits)


def test_3_write_tools_cannot_instantiate_action_type():
    ctx = core.Ctx(full_mods(), SOURCES)
    assert AI + "ActionType" not in write_tools._classes(ctx)
    with pytest.raises(AisepError) as e:
        write_tools._resolve_class(ctx, "aisep:ActionType")
    assert e.value.code == "UNKNOWN_TYPE"


def _mod_with_tooling(tmp_path, *paths):
    """A module 'foo' whose manifest lists paths in aisep:toolingLoads; sibling module 'bar' and vendor/ also exist."""
    for d in ("modules/foo/sub", "modules/bar", "modules/foobar", "vendor"):
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    for f in ("modules/foo/a.ttl", "modules/foo/sub/b.ttl", "modules/bar/c.ttl", "modules/foobar/x.ttl", "vendor/v.ttl"):
        (tmp_path / f).write_text("")
    return core.Module("foo", str(tmp_path / "modules" / "foo"), "urn:test:foo",
                       {AI + "toolingLoads": list(paths)}, str(tmp_path))


def test_4_tooling_loads_inside_own_module_dir_is_accepted(tmp_path):
    m = _mod_with_tooling(tmp_path, "a.ttl", "sub/b.ttl", "modules/foo/a.ttl")
    assert [os.path.relpath(f, tmp_path) for f in m.tooling] == ["modules/foo/a.ttl", "modules/foo/a.ttl",
                                                                  "modules/foo/sub/b.ttl"]


@pytest.mark.parametrize("p", ["modules/bar/c.ttl", "vendor/v.ttl", "../bar/c.ttl", "sub/../../bar/c.ttl", "link.ttl",
                               "../foobar/x.ttl", "modules/foobar/x.ttl"])
def test_4_tooling_loads_outside_own_module_dir_is_refused(tmp_path, p):
    """#198 follow-up: aisep:toolingLoads may name only files in the declaring module's own directory."""
    (tmp_path / "modules" / "foo").mkdir(parents=True)
    os.symlink(tmp_path / "modules" / "bar" / "c.ttl", tmp_path / "modules" / "foo" / "link.ttl")
    with pytest.raises(AisepError) as e:
        _mod_with_tooling(tmp_path, p)
    assert e.value.code == "PARSE_FAILED" and "outside the module directory" in e.value.message, e.value.message
    want = p if p.startswith(("modules/", "vendor/")) else os.path.relpath(tmp_path / "modules" / "foo" / p, tmp_path)
    assert e.value.details == {"file": want}, e.value.details  # mcp-interface §5.4: repo-relative path


def test_4_repository_manifests_keep_tooling_loads_in_their_own_module():
    for m in full_mods():
        for f in m.tooling:
            assert os.path.realpath(f).startswith(os.path.realpath(m.dir) + os.sep), (m.name, f)


FILE_PROPS = {"loads": "loads", "toolingLoads": "tooling", "shapesFile": "shapes", "alignmentFile": "align",
              "impactFile": "impact"}


@pytest.mark.parametrize("prop", sorted(FILE_PROPS))
def test_4_manifest_file_references_must_be_relative(tmp_path, prop):
    """G3 #203 follow-up: an absolute path is refused even when it lies inside the module directory, and a relative
    path may not climb out of the repository root with ../ (either would put local directory layout in the manifest)."""
    root = tmp_path / "repo"
    for d in ("modules/foo", "vendor"):
        (root / d).mkdir(parents=True, exist_ok=True)
    (root / "modules" / "foo" / "a.ttl").write_text("")
    (tmp_path / "out.ttl").write_text("")
    (tmp_path / "repo2").mkdir()
    (tmp_path / "repo2" / "x.ttl").write_text("")
    mk = lambda p: core.Module("foo", str(root / "modules" / "foo"), "urn:test:foo", {AI + prop: [p]}, str(root))
    assert [os.path.relpath(f, root) for f in getattr(mk("a.ttl"), FILE_PROPS[prop])] == ["modules/foo/a.ttl"]
    assert [os.path.relpath(f, root) for f in getattr(mk("../foo/a.ttl"), FILE_PROPS[prop])] == ["modules/foo/a.ttl"]
    with pytest.raises(AisepError) as e:
        mk(str(root / "modules" / "foo" / "a.ttl"))
    assert e.value.code == "PARSE_FAILED" and "must be a relative path" in e.value.message, e.value.message
    assert e.value.details == {"file": "modules/foo/a.ttl"}, e.value.details
    # repo2: a sibling directory whose name starts with the root's own name
    for p, want in (("../../../out.ttl", "../out.ttl"), ("vendor/../../out.ttl", "../out.ttl"),
                    ("../../../repo2/x.ttl", "../repo2/x.ttl"), ("vendor/../../repo2/x.ttl", "../repo2/x.ttl")):
        with pytest.raises(AisepError) as e:
            mk(p)
        assert e.value.code == "PARSE_FAILED" and "outside the repository root" in e.value.message, e.value.message
        assert e.value.details == {"file": want}, e.value.details


def _linked_repo(tmp_path):
    """A repository with a module 'foo', and files outside it: out/x.ttl, and repo2/x.ttl (a sibling directory whose name
    starts with the root's own name)."""
    root, foo = tmp_path / "repo", tmp_path / "repo" / "modules" / "foo"
    for d in (foo / "sub", root / "vendor", root / "models", tmp_path / "out" / "mod", tmp_path / "repo2"):
        d.mkdir(parents=True)
    for f in (foo / "a.ttl", foo / "sub" / "b.ttl", tmp_path / "out" / "x.ttl", tmp_path / "out" / "mod" / "x.ttl",
              tmp_path / "repo2" / "x.ttl"):
        f.write_text("")
    return root, foo


# name -> (manifest reference, {link path from the repository root: link target; {tmp} is the directory holding the repository})
LINKS_OUT = {
    "absolute": ("l.ttl", {"modules/foo/l.ttl": "{tmp}/out/x.ttl"}),
    "relative": ("l.ttl", {"modules/foo/l.ttl": "../../../out/x.ttl"}),
    "full-path": ("modules/foo/l.ttl", {"modules/foo/l.ttl": "../../../out/x.ttl"}),
    "directory": ("d/x.ttl", {"modules/foo/d": "../../../out"}),
    "chain": ("l.ttl", {"modules/foo/l.ttl": "m.ttl", "modules/foo/m.ttl": "../../../out/x.ttl"}),
    "sibling-prefix": ("l.ttl", {"modules/foo/l.ttl": "../../../repo2/x.ttl"}),
    "dot-dot-through-a-link": ("d/../x.ttl", {"modules/foo/d": "../../../out/mod"}),  # lexically modules/foo/x.ttl
    "vendor": ("vendor/l.ttl", {"vendor/l.ttl": "../../out/x.ttl"}),
    "vendor-directory": ("vendor/d/x.ttl", {"vendor/d": "{tmp}/out"}),
    "models": ("models/l.ttl", {"models/l.ttl": "../../out/x.ttl"}),
    "module-directory": ("modules/bar/x.ttl", {"modules/bar": "../../out"}),
}


@pytest.mark.parametrize("prop", sorted(FILE_PROPS))
def test_4_manifest_reference_through_a_symlink_out_of_the_repository_is_refused(tmp_path, prop):
    """#207 follow-up: a symlink must not let gate read a file outside the repository; same when the repository root is
    itself reached through a symlink. The report names the reference by its repository path and holds no local path."""
    for case, (p, links) in LINKS_OUT.items():
        root, foo = _linked_repo(tmp_path / case)
        os.symlink(root, tmp_path / case / "rootlink")
        for at, to in links.items():
            os.symlink(to.format(tmp=tmp_path / case), root / at)
        for via in ("repo", "rootlink"):
            base = tmp_path / case / via
            try:
                core.Module("foo", str(base / "modules" / "foo"), "urn:test:foo", {AI + prop: [p]}, str(base))
            except AisepError as e:
                err = e
            else:
                pytest.fail(f"{case} via {via}: accepted")
            assert err.code == "PARSE_FAILED" and "outside the repository root" in err.message, (case, via, err.message)
            want = os.path.normpath(p if p.startswith(("modules/", "vendor/", "models/")) else "modules/foo/" + p)
            assert err.details == {"file": want}, (case, via, err.details)
            assert str(tmp_path) not in err.message and os.path.realpath(tmp_path) not in err.message, (case, via, err.message)


# references that name no readable file, some of which os.path.realpath cannot even resolve -> (reference, links as above)
UNREADABLE = {
    "nul": ("a\0b.ttl", {}),
    "nul-vendor": ("vendor/a\0b.ttl", {}),
    "nul-behind-a-link-out": ("d/a\0b.ttl", {"modules/foo/d": "../../../out"}),
    "long-link-chain": ("c0", {f"modules/foo/c{i}": f"c{i + 1}" if i < 1999 else "a.ttl" for i in range(2000)}),
    "link-loop": ("l.ttl", {"modules/foo/l.ttl": "l.ttl"}),
    "dangling-link-out": ("l.ttl", {"modules/foo/l.ttl": "../../../out/none.ttl"}),
    "link-to-a-directory-out": ("l.ttl", {"modules/foo/l.ttl": "../../../out"}),
}


@pytest.mark.parametrize("prop", sorted(FILE_PROPS))
def test_4_manifest_reference_that_names_no_readable_file_is_a_missing_file(tmp_path, prop):
    """Resolving symlinks must not turn a structured PARSE_FAILED into an uncaught ValueError / RecursionError."""
    for case, (p, links) in UNREADABLE.items():
        root, foo = _linked_repo(tmp_path / case)
        os.symlink(root, tmp_path / case / "rootlink")
        for at, to in links.items():
            os.symlink(to, root / at)
        for via in ("repo", "rootlink"):
            base = tmp_path / case / via
            with pytest.raises(AisepError) as e:
                core.Module("foo", str(base / "modules" / "foo"), "urn:test:foo", {AI + prop: [p]}, str(base))
            err = e.value
            assert err.code == "PARSE_FAILED" and "references missing file" in err.message, (case, via, err.message)
            assert err.details == {"file": p if p.startswith("vendor/") else "modules/foo/" + p}, (case, via, err.details)
            assert str(tmp_path) not in err.message and os.path.realpath(tmp_path) not in err.message, (case, via, err.message)


@pytest.mark.parametrize("prop", sorted(FILE_PROPS))
def test_4_manifest_reference_through_a_symlink_inside_the_repository_is_accepted(tmp_path, prop):
    root, foo = _linked_repo(tmp_path)
    os.symlink(root, tmp_path / "rootlink")
    os.symlink("a.ttl", foo / "rel.ttl")
    os.symlink(root / "modules" / "foo" / "a.ttl", foo / "abs.ttl")
    os.symlink("sub", foo / "d")
    for mdir in (foo, tmp_path / "rootlink" / "modules" / "foo"):
        for p in ("a.ttl", "rel.ttl", "abs.ttl", "d/b.ttl", "modules/foo/rel.ttl"):
            m = core.Module("foo", str(mdir), "urn:test:foo", {AI + prop: [p]}, str(mdir.parent.parent))
            # the path stays as written (graph names and reports are built from it), not the resolved one
            assert getattr(m, FILE_PROPS[prop]) == [str(mdir / p.removeprefix("modules/foo/"))]


@pytest.mark.parametrize("prop", sorted(FILE_PROPS))
def test_4_manifest_reference_written_outside_the_repository_is_refused_even_when_it_links_back(tmp_path, prop):
    root, foo = _linked_repo(tmp_path)
    for at in ("back.ttl", "repo2/back.ttl"):
        os.symlink(foo / "a.ttl", tmp_path / at)
        with pytest.raises(AisepError) as e:
            core.Module("foo", str(foo), "urn:test:foo", {AI + prop: ["../../../" + at]}, str(root))
        assert e.value.code == "PARSE_FAILED" and "outside the repository root" in e.value.message, e.value.message
        assert e.value.details == {"file": "../" + at}, e.value.details


@pytest.mark.parametrize("prop", sorted(FILE_PROPS))
def test_4_discover_reports_a_manifest_reference_with_a_nul_escape(tmp_path, prop):
    """Turtle allows \\u0000 in a literal, so a committed manifest can hold one."""
    root, foo = _linked_repo(tmp_path)
    (foo / "metamodel.ttl").write_text(
        "@prefix arch: <https://meta.linked.archi/core#> . @prefix aisep: <https://aisep.example/ont/aisep#> .\n"
        f'<https://aisep.example/ont/ddd#metamodel> a arch:Metamodel ; aisep:{prop} "a\\u0000b.ttl" .\n')
    with pytest.raises(AisepError) as e:
        core.discover(str(root))
    assert e.value.code == "PARSE_FAILED" and "references missing file" in e.value.message, e.value.message
    assert e.value.details == {"file": "modules/foo/a\0b.ttl"}, e.value.details
    assert str(tmp_path) not in e.value.message, e.value.message


def test_4_discover_refuses_a_module_whose_directory_is_a_symlink_out_of_the_repository(tmp_path):
    root, foo = _linked_repo(tmp_path)
    (tmp_path / "out" / "mod" / "metamodel.ttl").write_text(
        "@prefix arch: <https://meta.linked.archi/core#> . @prefix aisep: <https://aisep.example/ont/aisep#> .\n"
        '<https://aisep.example/ont/ddd#metamodel> a arch:Metamodel ; aisep:loads "x.ttl" .\n')
    os.symlink(tmp_path / "out" / "mod", root / "modules" / "mod")
    with pytest.raises(AisepError) as e:
        core.discover(str(root))
    assert e.value.code == "PARSE_FAILED" and "outside the repository root" in e.value.message, e.value.message
    assert e.value.details == {"file": "modules/mod/x.ttl"}, e.value.details


@pytest.mark.parametrize("prop", sorted(FILE_PROPS))
def test_4_manifest_reference_to_a_missing_file_names_it(tmp_path, prop):
    """mcp-interface §5.4: details.file is the repository-relative path, for both kinds of reference."""
    (tmp_path / "modules" / "foo").mkdir(parents=True)
    for p, want in (("sub/no.ttl", "modules/foo/sub/no.ttl"), ("vendor/no.ttl", "vendor/no.ttl")):
        with pytest.raises(AisepError) as e:
            core.Module("foo", str(tmp_path / "modules" / "foo"), "urn:test:foo", {AI + prop: [p]}, str(tmp_path))
        assert e.value.code == "PARSE_FAILED" and "references missing file" in e.value.message, e.value.message
        assert e.value.details == {"file": want}, e.value.details


def test_4_repository_manifests_use_relative_file_references():
    """Read the manifests as RDF (not by text matching) so each file-reference literal is checked exactly."""
    import pyoxigraph as ox
    preds = {AI + p for p in FILE_PROPS}
    seen = 0
    for mf in glob.glob(os.path.join(core.ROOT, "modules", "*", "metamodel.ttl")):
        for q in ox.parse(path=mf, format=ox.RdfFormat.TURTLE):
            if q.predicate.value in preds:
                v = q.object.value
                assert not os.path.isabs(v), (mf, v)
                seen += 1
    assert seen > 20, seen  # the scan actually reads manifest file references

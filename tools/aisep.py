"""AISEP metamodel CLI (implements docs/module-contract.md / docs/metamodel-spec.md).

Usage (run with $PY = main checkout .venv/bin/python, see AGENTS.md):
  aisep.py build    [model files...]   -> build/graph.nq (sources + generated direct triples + derived aisep:notation and
                                          arch:approvalState, one graph per arch:Model); L3/L4/query/impact see the same
                                          (prints [Warning] build lines for ignored/ambiguous approval records)
  aisep.py check    [model files...]   -> L0 parse, L1 closed world, L2 ArchiMate relationship tables; exit 1 on Violation
  aisep.py validate [model files...]   -> L3 SHACL per module scope (spec §10.2); exit 1 on Violation
  aisep.py findings [model files...]   -> L4 ModelQuestions (trace gaps, refines to deprecated nodes, isolated elements); never fails
  aisep.py gate     [model files...]   -> L0..L4 atomically (check + validate + findings), one combined summary; exit 1 on
                                          any Violation in any layer. THE command CI and pre-commit run (G10).
                                          Without file arguments in a Git checkout it also checks the view layout
                                          files models/*/views/*.layout.json (lines "[Sev] L1 [layout-<rule>] <path>: ...")
  aisep.py query  FILE.rq|'SPARQL' [model files...]   -> over build graph + all ontologies + all alignments
  aisep.py impact <element IRI or prefixed name> [--mode depends|ripple] [--depth N] [--allow-invalid] [model files...]
                                          (spec §9; runs L1+L2 first and refuses an invalid model unless --allow-invalid)
  aisep.py diagram (--view IRI | --viewpoint NAME --model SLUG | --viewpoint C4NAME --of SCOPE |
                    --uml ClassDiagram --model SLUG) [-o OUT.svg] [model files...]
                                       -> ArchiMate 4, C4 or UML view as SVG (default build/views/<model>/<view>.svg; layout by elkjs,
                                          needs Node and `npm ci --prefix tools/elk --ignore-scripts`); a declared
                                          arch:Diagram, every element of the model the am4 viewpoint includes, or a C4 view
                                          (C4NAME: SystemContext|ContainerDiagram --of <system>, ComponentDiagram --of
                                          <container>, C4Deployment --of <environment> [--model SLUG]); --uml: a UML class
                                          diagram of every classifier of the model (build/views/<model>/uml-ClassDiagram.svg),
                                          --view of an arch:Diagram with a umlvp: viewpoint
  aisep.py diagram --uml list [--model SLUG] [model files...]
                                       -> the UML class diagrams that can be drawn
  aisep.py diagram --process IRI [-o OUT.bpmn] [model files...]
                                       -> one bpmn:Process as BPMN 2.0 XML with BPMNDI (default build/views/<model>/<process>.bpmn;
                                          layout by elkjs as above; open it with a BPMN viewer such as bpmn-js); unsupported
                                          parts (lanes, sub-processes, ...) are [Warning] lines, not drawn
  aisep.py diagram --list-processes [model files...]
                                       -> every bpmn:Process that --process can draw: IRI, model, label (tab-separated)
  aisep.py diagram (--viewpoint ContextMap --model SLUG | --viewpoint AggregateDiagram --of <bounded context>)
                   [-o OUT.svg] [model files...]
                                       -> DDD view as SVG (aisep/diagram_ddd.py): the context map of a model (bounded
                                          contexts, subdomains, Context Mapper notation) or the aggregates of one context
                                          (AggregateDiagram takes its model from --of; a --model it is not in is a
                                          usage error, exit 2)
  aisep.py diagram --ddd list --model SLUG [model files...]
                                       -> the DDD views that model can render, one `VIEW <args>` line each
                                          (--view / --viewpoint / --of alongside it are a usage error)
  aisep.py adm [<阶段> --model <slug> [--check FILE.rq]... [--deliverable] [--out FILE]]
                                       -> ADM 向导（docs/specs/adm-wizard.md）：按阶段列出模型里已有的元素和缺口，
                                          --deliverable 生成交付物 Markdown；默认打印，--out 只写这一个文件；有缺口也返回 0；
                                          --check 只跑给出的检查项文件（可重复，adm-phase 须是该阶段），调试单条或新查询用
  aisep.py test [--no-pytest]          -> every modules/*/tests fixture + tests/acceptance/*.py + aisep-mcp/tests (pytest);
                                          exit 1 on failure. --no-pytest skips aisep-mcp/tests (CI runs it in its own job)
Default model files = the workspace file set (gitio.model_files, docs/mcp-interface.md §3.3): .ttl files under models/ that
are tracked or untracked-and-not-ignored; only outside a Git checkout every models/**/*.ttl. Problem lines start with [Violation], [Warning] or [Info].

Engines: pyoxigraph for everything (parse, store, SPARQL, L1/L2/L4, build, impact); pyshacl only for L3.
"""
import os, sys

# Before anything else is imported: tools/pyrun.py takes the checkout off sys.path and exposes only the aisep/ package,
# compiled from .py source (no __pycache__, no extension module). pyrun is run from its source file rather than
# imported: `import pyrun` would also accept a tools/pyrun.*.so or a tools/__pycache__/pyrun.*.pyc. This file is itself
# named aisep, so its own directory leaves sys.path too.
pyrun = sys.modules["pyrun"] = type(sys)("pyrun")
pyrun.__file__ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pyrun.py")
with open(pyrun.__file__, encoding="utf-8") as _f:
    exec(compile(_f.read(), pyrun.__file__, "exec"), pyrun.__dict__)

ROOT = pyrun.ROOT

import glob, re, subprocess, tempfile, time  # noqa: E402
from concurrent.futures import ProcessPoolExecutor  # noqa: E402
from xml.etree import ElementTree  # noqa: E402

import pyoxigraph as ox  # noqa: E402

from aisep.core import (AISEP, ARCH, Ctx, dependencies, discover, expand, impact, l3, l4, rel,  # noqa: E402
                        model_slug, run_check, short, shown)
from aisep import adm, gitio, layout  # noqa: E402
from aisep.errors import AisepError  # noqa: E402


# ------------------------------------------------------------------ commands

def model_files(args):
    """(files, read) for Ctx. Explicit arguments are parsed as given. Default: the workspace file set of §3.3 (tracked
    + untracked-not-ignored .ttl under models/, the same rule as the MCP server), read without following symlinks;
    outside a Git checkout (e.g. an exported tarball) every models/**/*.ttl."""
    if args:
        return [os.path.abspath(a) for a in args], None
    rc, top, _ = gitio.git(ROOT, "rev-parse", "--show-toplevel")
    if rc != 0 or os.path.realpath(top.strip()) != os.path.realpath(ROOT):
        return sorted(glob.glob(os.path.join(ROOT, "models", "**", "*.ttl"), recursive=True)), None
    return [os.path.join(ROOT, f) for f in gitio.model_files(ROOT)], lambda f: gitio.read_file(ROOT, rel(f))


def report_rows(rows):
    for sev, layer, text in rows:
        print(f"[{sev}] {layer} {text}")


def report(ctx, layers):
    rows = shown(ctx.problems, layers)
    report_rows(rows)
    n = lambda s: sum(1 for p in rows if p[0] == s)
    return n("Violation"), n("Warning"), n("Info")


def cmd_check(files, read=None):
    t = time.time()
    ctx = Ctx(discover(), files, read=read)
    if any(p[1] == "L0" for p in ctx.problems):
        v, w, i = report(ctx, ("L0",))
    else:
        run_check(ctx)
        v, w, i = report(ctx, ("L0", "L1", "L2"))
    print(f"SUMMARY check files={len(files)} violations={v} warnings={w} infos={i} seconds={time.time() - t:.2f}")
    return 1 if v else 0


def cmd_validate(files, read=None):
    t = time.time()
    ctx = Ctx(discover(), files, read=read)
    if not any(p[1] == "L0" for p in ctx.problems):
        l3(ctx)
    v, w, i = report(ctx, ("L0", "L3"))
    print(f"SUMMARY validate files={len(files)} violations={v} warnings={w} infos={i} seconds={time.time() - t:.2f}")
    return 1 if v else 0


def tracked_bytecode():
    """Files in the Git index that Python can import in place of source: *.pyc / *.pyo, anything under __pycache__/,
    and extension modules (*.so / *.pyd, which win over a .py of the same name). Empty outside a Git checkout."""
    p = subprocess.run(["git", "-C", ROOT, "ls-files", "-z"], capture_output=True, text=True)
    # case-insensitive: macOS and Windows file systems open aisep/__PYCACHE__/x.PYC as __pycache__/x.pyc; any path
    # component named __pycache__ counts, including a symlink of that name (listed without a trailing slash)
    bad = lambda f: f.endswith((".pyc", ".pyo", ".so", ".pyd")) or "__pycache__" in f.split("/")
    return [f for f in p.stdout.split("\0") if f and bad(f.lower())] if p.returncode == 0 else []


def cmd_gate(files, read=None, layouts=False):
    """G10: the one CI / pre-commit entry point — L0..L4 atomically on one context (check + validate + findings),
    one combined summary, exit 1 if any layer reports a Violation. layouts: also check the workspace's view layout
    files (the default file set in a Git checkout; ADR-032 point 6); their problem lines start with `[<rule>] `."""
    t = time.time()
    ctx = Ctx(discover(), files, read=read)
    ok = not any(p[1] == "L0" for p in ctx.problems)
    if ok:
        run_check(ctx)
        l3(ctx)
        l4(ctx)
    if layouts:
        layout.check(ctx, gitio.layout_files(ROOT), model_ok=ok)
    for f in tracked_bytecode():
        ctx.add("Violation", "L0", f"tracked bytecode / extension module {f}: Python can load it instead of the "
                                   f"reviewed .py source; remove it from Git")
    layers = ("L0", "build", "L1", "L2", "L3", "L4")
    v, w, i = report(ctx, layers)
    per = " ".join(f"{l}={sum(1 for p in set(ctx.problems) if p[1] == l and p[0] == 'Violation')}" for l in layers)
    print(f"SUMMARY gate files={len(files)} violations={v} warnings={w} infos={i} violations_by_layer[{per}] "
          f"result={'FAIL' if v else 'PASS'} seconds={time.time() - t:.2f}")
    return 1 if v else 0


def cmd_build(files, read=None):
    ctx = Ctx(discover(), files, read=read)
    v, _, _ = report(ctx, ("L0", "build"))  # build Warnings: ignored/ambiguous approval records (R3)
    out = os.path.join(ROOT, "build", "graph.nq")
    quads = ctx.write_build(out)
    graphs = {q.graph_name.value for q in quads if isinstance(q.graph_name, ox.NamedNode)}
    kinds = {AISEP + "notation": "notation", ARCH + "approvalState": "approval"}
    n = lambda k: sum(1 for _, p, _, _ in ctx.built if kinds.get(p.value, "direct") == k)
    print(f"SUMMARY build files={len(ctx.src_quads)} source_triples={sum(map(len, ctx.src_quads.values()))} "
          f"direct_triples={n('direct')} notation_triples={n('notation')} approval_state_triples={n('approval')} "
          f"model_graphs={len(graphs)} -> {rel(out)}")
    return 1 if v else 0


def cmd_findings(files, read=None):
    ctx = Ctx(discover(), files, read=read)
    l4(ctx)
    v, w, i = report(ctx, ("L0", "L4"))
    print(f"SUMMARY findings warnings={w} infos={i}")
    return 0


def cmd_query(q, files, read=None):
    if os.path.isfile(q):
        q = open(q, encoding="utf-8").read()
    ctx = Ctx(discover(), files, read=read)
    report(ctx, ("L0",))
    res = ctx.store.query(q, prefixes=ctx.prefixes, use_default_graph_as_union=True)
    if isinstance(res, ox.QueryBoolean) or isinstance(res, bool):
        print(bool(res)); return 0
    if isinstance(res, ox.QueryTriples):
        for tr in res:
            print(f"{short(tr.subject)}\t{short(tr.predicate)}\t{short(tr.object)}")
        return 0
    names = [v.value for v in res.variables]
    print("\t".join(names))
    n = 0
    for sol in res:
        n += 1
        print("\t".join("" if sol[v] is None else short(sol[v]) for v in names))
    print(f"-- rows={n}", file=sys.stderr)
    return 0


def cmd_impact(args):
    depth, mode = 3, "depends"
    allow_invalid = "--allow-invalid" in args
    args = [a for a in args if a != "--allow-invalid"]
    if "--depth" in args:
        i = args.index("--depth")
        depth = int(args[i + 1]); args = args[:i] + args[i + 2:]
    if "--mode" in args:
        i = args.index("--mode")
        mode = args[i + 1]; args = args[:i] + args[i + 2:]
    if not args or mode not in ("depends", "ripple"):
        sys.exit("usage: aisep.py impact <element> [--mode depends|ripple] [--depth N] [--allow-invalid] [model files...]")
    files, read = model_files(args[1:])
    ctx = Ctx(discover(), files, read=read)
    if not any(p[1] == "L0" for p in ctx.problems):
        run_check(ctx)  # G9: impact over an L1/L2-invalid model is refused unless --allow-invalid
    v = sum(1 for p in set(ctx.problems) if p[0] == "Violation")
    if v:
        for sev, layer, text in sorted({p for p in ctx.problems if p[0] == "Violation"}, key=lambda p: (p[1], p[2])):
            print(f"[{sev}] {layer} {text}", file=sys.stderr)
        if not allow_invalid:
            print(f"[Violation] impact refused: the model has {v} L0/L1/L2 violation(s) (above); fix the violations or "
                  f"pass --allow-invalid to compute impact on an invalid model", file=sys.stderr)
            return 1
        print("=" * 78 + f"\n[Warning] IMPACT ON AN INVALID MODEL (--allow-invalid): {v} L0/L1/L2 violation(s); the result "
              "below may be wrong\n" + "=" * 78, file=sys.stderr)
    start = expand(ctx, args[0])
    unknown = not ctx.types(start)
    if unknown:  # exit 1, not 0: "no impact" and "no such element" must not look alike (mcp-interface.md §3.1, F4)
        print(f"[Warning] {short(start)} is not an element of the loaded models", file=sys.stderr)
    rows = impact(ctx, start, depth, mode)
    print("element\tlabel\ttype\tdepth\tpath")
    for d, x, p, note in rows:
        print(f"{short(x)}\t{ctx.label(x)}\t{'+'.join(short(t) for t in ctx.types(x))}\t{d}{note}\t{p}")
    print(f"-- impact ({mode}) of {short(start)} ({ctx.label(start)}): {len(rows)} element(s), depth<={depth}", file=sys.stderr)
    return 1 if unknown else 0


def run_fixture(mods, fixture):
    """Returns (ok, detail) for one test fixture."""
    head = open(fixture, encoding="utf-8").read().splitlines()[:5]
    expect = next((l.split("# expect:", 1)[1].strip() for l in head[:1] if l.startswith("# expect:")), None)
    warn = [l.split(":", 1)[1].strip() for l in head if l.startswith("# expect-warning:")]
    no_warn = [l.split(":", 1)[1].strip() for l in head if l.startswith("# expect-no-warning:")]
    uses = [l.split("# uses:", 1)[1].strip() for l in head if l.startswith("# uses:")]
    files = [fixture] + [f for u in uses for f in sorted(glob.glob(os.path.join(ROOT, u, "**", "*.ttl"), recursive=True))]
    invalid = os.path.basename(os.path.dirname(fixture)) == "invalid"
    if invalid and not expect:
        return False, "invalid fixture lacks a first line '# expect: <substring>'"
    ctx = Ctx(mods, files)
    viol = lambda: [t for s, _, t in ctx.problems if s == "Violation"]
    if not viol():
        run_check(ctx)
    if not viol() or (invalid and not any(expect in v for v in viol())):
        if not any(p[1] == "L0" for p in ctx.problems):
            l3(ctx)
    v = viol()
    if not invalid:
        if not v:
            l4(ctx)  # L4 only adds Warnings/Infos, so expect-warning can name an L4 finding (e.g. R4)
        if v:
            return False, f"{len(v)} violation(s): {v[0][:160]}"
        w = [t for s, _, t in ctx.problems if s == "Warning"]
        miss = [x for x in warn if not any(x in t for t in w)] + [x for x in no_warn if any(x in t for t in w)]
        return not miss, (f"warning expectation failed for: {miss[0]!r}" if miss else
                          "; ".join(t[:100] for t in w if any(x in t for x in warn)))
    hit = [x for x in v if expect in x]
    return bool(hit), (hit[0][:160] if hit else f"expected '{expect}', got: {(v or ['no violation'])[0][:140]}")


def run_pytest(tests_dir):
    """aisep-mcp/tests (pytest, docs/mcp-interface.md §11): one result row per test case, from the JUnit XML report."""
    if not os.path.isdir(tests_dir):
        return []
    with tempfile.TemporaryDirectory() as tmp:
        xml = os.path.join(tmp, "junit.xml")
        try:  # the merge-check negatives take most of the time; CI's `negatives` job prints their real timing
            p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-n", "auto", "-p", "no:cacheprovider", f"--junitxml={xml}",
                                tests_dir], cwd=ROOT, capture_output=True, text=True, timeout=7200)
        except subprocess.TimeoutExpired:
            return [("pytest", os.path.relpath(tests_dir, ROOT), "pytest", False, "timed out after 7200 s")]
        cases = ElementTree.parse(xml).getroot().iter("testcase") if os.path.isfile(xml) else []
        rows = []
        for c in cases:
            bad = c.find("failure") if c.find("failure") is not None else c.find("error")
            detail = (bad.get("message") or "").splitlines()[0][:160] if bad is not None else ""
            skip = c.find("skipped")  # xfail and skip: not a failure, but say so instead of a bare PASS
            if bad is None and skip is not None:
                detail = f"{skip.get('type', 'skipped')}: {(skip.get('message') or '').splitlines()[0][:140] if skip.get('message') else ''}"
            rows.append(("pytest", c.get("name"), "pytest", bad is None, detail))
    if not rows or p.returncode not in (0, 1):  # collection error, usage error, pytest missing
        tail = (p.stdout + p.stderr).strip().splitlines()
        rows.append(("pytest", os.path.relpath(tests_dir, ROOT), "pytest", False, tail[-1][:160] if tail else f"exit {p.returncode}"))
    return rows


def cmd_test(no_pytest=False):
    mods = discover()
    results = []
    t0 = time.time()
    names = {m.name for m in mods}
    rows, jobs = [], []  # rows: a finished result, or the index of the job whose result goes there (keeps the order)
    for m in mods:
        for kind in ("valid", "invalid"):
            for fx in sorted(glob.glob(os.path.join(m.dir, "tests", kind, "*.ttl"))):
                head = open(fx, encoding="utf-8").read().splitlines()[:5]
                uses_all = any(l.startswith("# uses:") for l in head)
                # '# modules: a b' adds those modules (and their dependencies) to the fixture's environment
                extra = [n for l in head if l.startswith("# modules:") for n in l.split(":", 1)[1].split()]
                if set(extra) - names:
                    rows.append((m.name, os.path.basename(fx), kind, False, f"unknown module(s) {sorted(set(extra) - names)}"))
                    continue
                want = {d.name for n in [m.name] + extra for d in dependencies(mods, n)}
                rows.append(len(jobs))
                jobs.append((m.name, fx, kind, mods if uses_all else [d for d in mods if d.name in want]))
    # Fixtures are independent (each builds its own Ctx; the caches are per process), so they run in a process pool;
    # map() yields in submission order, so the report reads the same as a serial run.
    # the CPUs this process may run on (a container or taskset can allow fewer than the machine has); no affinity on macOS
    cpus = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()
    with ProcessPoolExecutor(max_workers=cpus) as pool:
        done = list(pool.map(run_fixture, [j[3] for j in jobs], [j[1] for j in jobs]))
    results += [r if isinstance(r, tuple) else (jobs[r][0], os.path.basename(jobs[r][1]), jobs[r][2], *done[r])
                for r in rows]
    for py in sorted(glob.glob(os.path.join(ROOT, "tests", "acceptance", "*.py"))):
        p = subprocess.run([sys.executable, py], cwd=ROOT, capture_output=True, text=True, timeout=900)
        tail = (p.stdout + p.stderr).strip().splitlines()
        results.append(("acceptance", os.path.basename(py), "script", p.returncode == 0, tail[-1][:160] if tail else ""))
    if not no_pytest:
        results += run_pytest(os.path.join(ROOT, "aisep-mcp", "tests"))
    w = max([len(r[0]) for r in results] + [6]), max([len(r[1]) for r in results] + [7])
    print(f"{'module':<{w[0]}}  {'fixture':<{w[1]}}  kind     result  detail")
    for mod, fx, kind, ok, detail in results:
        print(f"{mod:<{w[0]}}  {fx:<{w[1]}}  {kind:<7}  {'PASS' if ok else 'FAIL':<6}  {detail}")
    failed = sum(1 for r in results if not r[3])
    print(f"SUMMARY test total={len(results)} passed={len(results) - failed} failed={failed} seconds={time.time() - t0:.1f}")
    return 1 if failed else 0


def cmd_diagram(args):
    """ArchiMate 4 / C4 / UML / DDD view -> SVG, BPMN process -> .bpmn (aisep/diagram.py, diagram_c4.py, diagram_uml.py,
    diagram_ddd.py, diagram_bpmn.py). Read-only; not part of gate."""
    from aisep import diagram, diagram_c4, diagram_ddd, diagram_uml
    if "--process" in args or "--list-processes" in args:
        return _diagram_bpmn(args)
    if "--ddd" in args:
        return _list_ddd(args)
    opts = {}
    for k in ("--view", "--viewpoint", "--model", "--of", "--uml", "-o"):
        if k in args:
            i = args.index(k)
            if i + 1 >= len(args):
                print(__doc__); return 2
            opts[k] = args[i + 1]; args = args[:i] + args[i + 2:]
    if "--uml" in opts:
        return _diagram_uml(opts, args)
    c4 = opts.get("--viewpoint") in diagram_c4.VIEWPOINTS
    ddd = opts.get("--viewpoint") in diagram_ddd.VIEWPOINTS
    scoped = c4 or opts.get("--viewpoint") == "AggregateDiagram"
    if ("--view" in opts) == ("--viewpoint" in opts) or ("--of" in opts) != scoped or \
            ("--viewpoint" in opts and "--model" not in opts and not scoped):
        print(__doc__); return 2
    for k in ("--viewpoint", "--model", "--of"):  # SPARQL text or a file name: plain names only
        if k in opts and (k != "--of" or opts.get("--viewpoint") == "C4Deployment") and \
                not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", opts[k]):
            print(f"[Violation] diagram: {k} {opts[k]!r} must be a plain name (letters, digits, _ and -)"); return 1
    files, read = model_files(args)
    ctx = Ctx(discover(), files, read=read)
    if report(ctx, ("L0",))[0]:
        return 1
    if "--view" in opts:
        try:
            view = expand(ctx, opts["--view"])
        except AisepError as e:
            print(f"[Violation] diagram: --view {e.message}"); return 1
        ms = sorted(m for (m,) in ctx.rows(f"SELECT ?m WHERE {{ <{view}> arch:inModel ?m }}"))  # several: the first
        if not ms:
            print(f"[Violation] {opts['--view']}: no arch:inModel, not a view of any model"); return 1
        model, name = ms[0], diagram.local(view)
        vps = sorted(v for (v,) in ctx.rows(f"SELECT ?v WHERE {{ <{view}> arch:viewConformsToViewpoint ?v }}"))
        if vps and vps[0].startswith(diagram_c4.C4VP):
            try:
                sel = diagram_c4.select(ctx, vps[0], None, view=view)
            except ValueError as e:
                print(f"[Violation] diagram: {e}"); return 1
            return _write_c4(sel, model, name, opts, _view_layout(view))
        if vps and vps[0].startswith(diagram_uml.UMLVP):
            kind = vps[0][len(diagram_uml.UMLVP):]
            if kind not in diagram_uml.DIAGRAMS:
                print(f"[Violation] diagram: {opts['--view']} 的视点 umlvp:{kind} 暂不支持（首批只有 "
                      f"{', '.join('umlvp:' + k for k in diagram_uml.DIAGRAMS)}）"); return 1
            return _write_uml(ctx, model, name, opts, view=view, kind=kind)
    elif ddd:
        vp = opts["--viewpoint"]
        if vp == "ContextMap":
            scope, model = None, f"https://aisep.example/model/{opts['--model']}/"
        else:
            try:
                scope, model = expand(ctx, opts["--of"]), None
            except AisepError as e:
                print(f"[Violation] diagram: --of {e.message}"); return 1
            if "--model" in opts and not ctx.rows(f"SELECT ?m WHERE {{ <{scope}> arch:inModel "
                                                  f"<https://aisep.example/model/{opts['--model']}/> }}"):
                print(f"[Violation] diagram: --of {opts['--of']} is not in model {opts['--model']} "
                      f"(AggregateDiagram takes its model from --of; drop --model or name the model --of is in)")
                return 2
        try:
            sel = diagram_ddd.select(ctx, vp, scope, model=model)
        except ValueError as e:
            print(f"[Violation] diagram: {e}"); return 1
        return _write_ddd(sel, vp if vp == "ContextMap" else f"{vp}-{diagram.local(scope)}", opts)
    elif c4:
        vp = opts["--viewpoint"]
        if vp == "C4Deployment":
            scope = opts["--of"]
            model = f"https://aisep.example/model/{opts['--model']}/" if "--model" in opts else None
        else:
            scope = expand(ctx, opts["--of"]); model = None
        try:
            sel = diagram_c4.select(ctx, vp, scope, model=model)
        except ValueError as e:
            print(f"[Violation] diagram: {e}"); return 1
        model = sel[5]
        return _write_c4(sel, model, f"{vp}-{diagram.local(scope) if vp != 'C4Deployment' else scope}", opts)
    else:
        model, name = f"https://aisep.example/model/{opts['--model']}/", opts["--viewpoint"].rsplit("#", 1)[-1]
    try:
        title, sub, elements, rels, warnings = diagram.select(ctx, model, view=opts.get("--view") and view,
                                                              viewpoint=opts.get("--viewpoint"))
    except ValueError as e:
        print(f"[Violation] {e}"); return 1
    stored, notes = _view_layout(view) if "--view" in opts else (None, [])
    warnings = warnings + notes
    for w in warnings:
        print(f"[Warning] diagram {w}")
    if not elements:
        print(f"[Violation] diagram: no element of {model} is in this view (wrong --model or an empty view?)"); return 1
    slug = model.rstrip("/").rsplit("/", 1)[-1]
    out = opts.get("-o") or os.path.join(ROOT, "build", "views", slug, name + ".svg")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    meta = {}
    try:
        svg = diagram.render(title, sub, elements, rels, stored, meta)
    except (RuntimeError, diagram.TextNotXml) as e:  # no layout, or model text XML cannot carry
        print(f"[Violation] diagram: {e}"); return 1
    for rule, _, msg in meta["warnings"]:
        print(f"[Warning] diagram [{rule}] {msg}")
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(svg)
    print(f"SUMMARY diagram model={slug} view={name} elements={len(elements)} relationships={len(rels)} "
          f"warnings={len(warnings)} -> {rel(os.path.abspath(out))}")
    return 0


def _diagram_bpmn(args):
    """bpmn:Process -> BPMN 2.0 XML with BPMNDI (aisep/diagram_bpmn.py). Read-only; not part of gate."""
    from aisep import diagram_bpmn
    listing, opts = "--list-processes" in args, {}
    args = [a for a in args if a != "--list-processes"]
    for k in ("--process", "-o"):
        if k in args:
            i = args.index(k)
            if i + 1 >= len(args):
                print(__doc__); return 2
            opts[k] = args[i + 1]; args = args[:i] + args[i + 2:]
    if listing == ("--process" in opts) or (listing and "-o" in opts) or any(a.startswith("--") for a in args):
        print(__doc__); return 2
    files, read = model_files(args)
    ctx = Ctx(discover(), files, read=read)
    if report(ctx, ("L0",))[0]:
        return 1
    if listing:
        found = diagram_bpmn.processes(ctx)
        for p, label, model in found:
            print(f"{p}\t{model}\t{label}")
        print(f"SUMMARY diagram processes={len(found)}")
        return 0
    try:
        process = expand(ctx, opts["--process"])
    except AisepError as e:
        print(f"[Violation] diagram: --process {e.message}"); return 1
    try:
        sel, warnings = diagram_bpmn.select(ctx, process)
    except ValueError as e:
        print(f"[Violation] diagram: {e}"); return 1
    for w in warnings:
        print(f"[Warning] diagram {w}")
    if not sel["nodes"]:
        print(f"[Violation] diagram: {process} has no flow node that can be drawn"); return 1
    slug = sel["model"].rstrip("/").rsplit("/", 1)[-1]
    name = diagram_bpmn.local(process)
    out = opts.get("-o") or os.path.join(ROOT, "build", "views", slug, name + ".bpmn")
    try:
        xml = diagram_bpmn.render(sel)
    except (RuntimeError, ValueError) as e:
        print(f"[Violation] diagram: {e}"); return 1
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(xml)
    print(f"SUMMARY diagram model={slug} process={name} nodes={len(sel['nodes'])} flows={len(sel['flows'])} "
          f"warnings={len(warnings)} -> {rel(os.path.abspath(out))}")
    return 0


def _view_layout(view):
    """(stored nodes or None, warnings) of a declared view's layout file in this checkout's workspace (the file set of
    gate and the MCP server: tracked + untracked-not-ignored, lstat'd, a symlink never followed). None outside a Git
    checkout and for a view whose IRI has no layout path (not view-<lowercase stem>)."""
    rc, top, _ = gitio.git(ROOT, "rev-parse", "--show-toplevel")
    if rc != 0 or os.path.realpath(top.strip()) != os.path.realpath(ROOT):
        return None, []
    try:
        _, nodes, notes = layout.load(gitio.layout_files(ROOT), view)
    except ValueError:
        return None, []
    return nodes, notes


def _write_c4(sel, model, name, opts, lay=(None, [])):
    from aisep import diagram, diagram_c4
    title, sub, boxes, edges, warnings = sel[:5]
    stored, notes = lay
    warnings = warnings + notes
    for w in warnings:
        print(f"[Warning] diagram {w}")
    n = sum(1 for b in boxes.values() if not b["compound"])
    if not n:
        print(f"[Violation] diagram: no C4 element of {model} is in this view (wrong --of or an empty view?)"); return 1
    slug = model.rstrip("/").rsplit("/", 1)[-1]
    out = opts.get("-o") or os.path.join(ROOT, "build", "views", slug, name + ".svg")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    meta = {}
    try:
        svg = diagram_c4.render(title, sub, boxes, edges, stored, meta)
    except (RuntimeError, diagram.TextNotXml) as e:  # no layout, or model text XML cannot carry
        print(f"[Violation] diagram: {e}"); return 1
    for rule, _, msg in meta["warnings"]:
        print(f"[Warning] diagram [{rule}] {msg}")
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(svg)
    print(f"SUMMARY diagram model={slug} view={name} elements={n} relationships={len(edges)} "
          f"warnings={len(warnings)} -> {rel(os.path.abspath(out))}")
    return 0


def _write_ddd(sel, name, opts):
    from aisep import diagram, diagram_ddd
    title, sub, boxes, edges, warnings, model = sel
    for w in warnings:
        print(f"[Warning] diagram {w}")
    slug = model.rstrip("/").rsplit("/", 1)[-1]
    out = opts.get("-o") or os.path.join(ROOT, "build", "views", slug, name + ".svg")
    try:
        svg = diagram_ddd.render(title, sub, boxes, edges)
    except (RuntimeError, diagram.TextNotXml) as e:  # no layout, or model text XML cannot carry
        print(f"[Violation] diagram: {e}"); return 1
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(svg)
    n_el, n_rel = diagram_ddd.counts(boxes, edges)
    print(f"SUMMARY diagram model={slug} view={name} elements={n_el} relationships={n_rel} "
          f"warnings={len(warnings)} -> {rel(os.path.abspath(out))}")
    return 0


def _list_ddd(args):
    """diagram --ddd list --model SLUG: the DDD views the model can render."""
    from aisep import diagram_ddd
    i = args.index("--ddd")
    if i + 1 >= len(args) or args[i + 1] != "list":
        print("[Violation] diagram: --ddd takes only `list` (diagram --ddd list --model SLUG)"); return 2
    args = args[:i] + args[i + 2:]
    extra = [k for k in ("--view", "--viewpoint", "--of", "-o") if k in args]
    if extra:
        print(f"[Violation] diagram: --ddd list lists views and draws none; {', '.join(extra)} cannot go with it"); return 2
    if "--model" not in args or args.index("--model") + 1 >= len(args):
        print(__doc__); return 2
    i = args.index("--model")
    slug, args = args[i + 1], args[:i] + args[i + 2:]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", slug):
        print(f"[Violation] diagram: --model {slug!r} must be a plain name (letters, digits, _ and -)"); return 1
    files, read = model_files(args)
    ctx = Ctx(discover(), files, read=read)
    if report(ctx, ("L0",))[0]:
        return 1
    found = diagram_ddd.views(ctx, f"https://aisep.example/model/{slug}/")
    for vp, scope, title in found:
        print(f"VIEW --viewpoint {vp} " + (f"--of {scope}" if scope else f"--model {slug}") + f"  # {title}")
    print(f"SUMMARY diagram-list model={slug} views={len(found)}")
    return 0


def _diagram_uml(opts, args):
    """--uml NAME --model SLUG, or --uml list."""
    from aisep import diagram_uml
    kind = opts["--uml"]
    if {"--view", "--viewpoint", "--of"} & set(opts) or (kind != "list" and "--model" not in opts):
        print(__doc__); return 2
    for k in ("--uml", "--model"):
        if k in opts and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", opts[k]):
            print(f"[Violation] diagram: {k} {opts[k]!r} 必须是简单名称（字母、数字、_ 和 -）"); return 1
    if kind != "list" and kind not in diagram_uml.DIAGRAMS:
        print(f"[Violation] diagram: UML 图种 {kind} 暂不支持（首批只有 {', '.join(diagram_uml.DIAGRAMS)}）"); return 1
    files, read = model_files(args)
    ctx = Ctx(discover(), files, read=read)
    if report(ctx, ("L0",))[0]:
        return 1
    if kind != "list":
        return _write_uml(ctx, f"https://aisep.example/model/{opts['--model']}/", f"uml-{kind}", opts, kind=kind)
    models = sorted(m for (m,) in ctx.rows("SELECT DISTINCT ?m WHERE { ?m a arch:Model }"))
    if "--model" in opts:
        models = [m for m in models if m == f"https://aisep.example/model/{opts['--model']}/"]
    n = 0
    for m in models:
        try:
            slug = model_slug(m)
        except AisepError:  # not https://aisep.example/model/<slug>/: --model cannot name it
            slug = None
        for k in diagram_uml.DIAGRAMS:
            nodes = diagram_uml.select(ctx, m, diagram=k)[2]
            if nodes and slug is None:
                print(f"[Warning] diagram {m}: 模型 IRI 不是 https://aisep.example/model/<slug>/ 形式，"
                      f"不能用 --model 出 {k}（{len(nodes)} 个类元）")
            elif nodes:
                n += 1
                print(f"--uml {k} --model {slug}  elements={len(nodes)}")
        for v, vp in sorted(ctx.rows(f"""SELECT ?v ?vp WHERE {{ ?v a arch:Diagram ; arch:inModel <{m}> ;
                                         arch:viewConformsToViewpoint ?vp FILTER(STRSTARTS(STR(?vp), "{diagram_uml.UMLVP}")) }}""")):
            n += 1
            print(f"--view {v}  viewpoint=umlvp:{vp[len(diagram_uml.UMLVP):]}")
    print(f"SUMMARY diagram uml-list views={n}")
    return 0


def _write_uml(ctx, model, name, opts, view=None, kind="ClassDiagram"):
    from aisep import diagram, diagram_uml
    try:
        title, sub, nodes, packages, edges, warnings = diagram_uml.select(ctx, model, view=view, diagram=kind)
    except ValueError as e:
        print(f"[Violation] diagram: {e}"); return 1
    for w in warnings:
        print(f"[Warning] diagram {w}")
    if not nodes:
        print(f"[Violation] diagram: {model} 没有元素在这张图里（--model 写错，或视图为空？）"); return 1
    slug = model.rstrip("/").rsplit("/", 1)[-1]
    out = opts.get("-o") or os.path.join(ROOT, "build", "views", slug, name + ".svg")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    try:
        svg = diagram_uml.render(title, sub, nodes, packages, edges)
    except (RuntimeError, diagram.TextNotXml) as e:  # no layout, or model text XML cannot carry
        print(f"[Violation] diagram: {e}"); return 1
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(svg)
    print(f"SUMMARY diagram model={slug} view={name} elements={len(nodes)} relationships={len(edges)} "
          f"warnings={len(warnings)} -> {rel(os.path.abspath(out))}")
    return 0


def _under(path, directory):
    """path 解析符号链接后是否落在 directory 里；逐级比对已存在的祖先目录用 samefile，不区分大小写的文件系统也拦得住。"""
    p = os.path.realpath(path)
    while True:
        if os.path.exists(p) and os.path.samefile(p, directory):
            return True
        parent = os.path.dirname(p)
        if parent == p:
            return False
        p = parent


def cmd_adm(args):
    if not args:
        print(adm.overview(), end=""); return 0
    phase, rest = args[0], args[1:]
    opts, checks, i = {}, [], 0
    while i < len(rest):
        a = rest[i]
        if a == "--deliverable":
            opts[a] = True; i += 1
        elif a == "--check" and i + 1 < len(rest):
            checks.append(os.path.abspath(rest[i + 1])); i += 2
        elif a in ("--model", "--out") and i + 1 < len(rest):
            opts[a] = rest[i + 1]; i += 2
        else:
            print(__doc__); return 2
    if phase not in adm.PHASES or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", opts.get("--model", "")):
        print(adm.overview(), end=""); return 2
    result = adm.run(phase, opts["--model"], *model_files([]), check_files=checks or None)
    if result["problems"]:
        report_rows(result["problems"]); return 1
    text = adm.render(phase, opts["--model"], result, deliverable=opts.get("--deliverable", False))
    if "--out" in opts:
        if _under(opts["--out"], os.path.join(ROOT, "models")):
            print("--out 不能写到 models/ 下：生成的交付物不提交（docs/specs/adm-wizard.md 3.3）", file=sys.stderr); return 2
        try:
            with open(opts["--out"], "w", encoding="utf-8") as f:
                f.write(text)
        except OSError as e:
            print(f"写不了 {opts['--out']}：{e}", file=sys.stderr); return 2
        print(f"已写 {opts['--out']}")
    else:
        print(text, end="")
    return 0


def main(argv):
    if not argv or argv[0] not in ("build", "check", "validate", "findings", "gate", "query", "impact", "test", "adm",
                                   "diagram"):
        print(__doc__); return 2
    cmd, args = argv[0], argv[1:]
    if cmd == "test":
        if args not in ([], ["--no-pytest"]):
            print(__doc__); return 2
        return cmd_test(no_pytest=bool(args))
    if cmd == "impact":
        return cmd_impact(args)
    if cmd == "adm":
        return cmd_adm(args)
    if cmd == "diagram":
        return cmd_diagram(args)
    if cmd == "query":
        if not args:
            print(__doc__); return 2
        return cmd_query(args[0], *model_files(args[1:]))
    if cmd == "gate":
        files, read = model_files(args)
        return cmd_gate(files, read, layouts=read is not None)  # read is set only for the default set in a checkout
    return {"build": cmd_build, "check": cmd_check, "validate": cmd_validate, "findings": cmd_findings,
            "gate": cmd_gate}[cmd](*model_files(args))


if __name__ == "__main__":
    try:
        code = main(sys.argv[1:])
    except AisepError as e:
        sys.exit(e.message)
    sys.exit(code)

"""view_set_layout (ADR-032 points 6-8, P3; docs/mcp-interface.md §5.20): write one view layout file, as one commit.

One call = at most one commit on `branch` (never the default branch) that adds, changes or deletes exactly one file
models/<slug>/views/<stem>.layout.json. Every check runs under the write lock of the worktree that has `branch` checked
out: that worktree equals its tip (all of it, not only models/), no approval record was added since the merge base, the
drawing hides nothing, and the file still is what the caller saw (`ifMatch`, compared before anything else about the
content). Approval commits are not involved: this module never writes a governance file or an AISEP-Evidence trailer.
The commit, take-back and rollback follow aisep.approval's principles (never `git restore`; compare-and-swap update-ref;
look at refs/heads/<branch>, not at HEAD), written for a file that may be added, changed or deleted."""
import contextlib, errno, hashlib, os, re, subprocess

from aisep import approval, calllog, core, gitio, layout as L, roots, tools, writer
from aisep.errors import AisepError

IF_MATCH = re.compile(r"(?:[0-9a-f]{64}|absent)\Z")
GOVERNANCE_FILE = re.compile(r"models/[^/]+/governance/[^/]+\.ttl\Z")
REFUSED = {"layout-occluded": "layout-occludes-member", "layout-relationship-hidden": "layout-hides-relationship",
           "layout-sparse": "layout-too-sparse"}
MAX_PATHS = 20
_NAMED = re.compile(r"<([^<>]*)>")


def _bad(field, msg, reason, **details):
    return AisepError("INVALID_ARGUMENT", msg, details={"rejectedFields": [field], "reason": reason, **details})


def _sha(data):
    return "absent" if data is None else hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- arguments

def _locate(cfg, repo):
    """Toplevel of the caller's worktree; it must belong to the server's own repository (--repo, else its cwd)."""
    home = gitio.locate_repo(None, cfg.allow_roots, cfg.repo)
    if repo is None:
        return home
    common = gitio._common_dir(repo) if os.path.isdir(repo) else None
    if common is not None and common != gitio._common_dir(home):
        raise _bad("repo", "view_set_layout 只写服务器 --repo 所在的仓库", "repo-outside-server")
    return gitio.locate_repo(repo, cfg.allow_roots, cfg.repo)


def _branch(root, branch, main_full):
    try:
        approval._check_branch(root, branch, main_full)
    except AisepError as e:
        if e.details.get("reason") == "protected-branch":  # the approval tool's hint is about the release gate
            raise AisepError("INVALID_ARGUMENT", f"不能把布局提交到默认分支 {branch}", details=e.details,
                             hint="布局只能写在非默认分支上，请在 ref 里选一个分支") from None
        raise


def _layout_arg(layout, view):
    if layout is None:
        return
    try:
        L.validate(layout)
    except L.LayoutError as e:
        raise _bad("layout", f"layout 不是 {L.FORMAT}：{e}", "layout-schema") from None
    if layout["view"] != view:
        raise _bad("layout", "layout.view 与参数 view 不是同一个 IRI", "view-mismatch")


# ---------------------------------------------------------------- the worktree equals its tip (ADR-032 point 7 ②)

def _status(w):
    """Paths git status reports, the whole worktree: staged, unstaged, untracked (not ignored), submodules."""
    rc, out, err = gitio.git(w, "--no-optional-locks", "-c", "core.untrackedCache=false", "status", "--porcelain=v1", "-z",
                             "--untracked-files=all", "--ignore-submodules=none", "--no-renames", binary=True)
    if rc != 0:
        raise AisepError("INTERNAL", f"git status 失败：{err.decode(errors='replace').strip()[:300]}")
    return [rec[3:].decode("utf-8", "replace") for rec in out.split(b"\0") if rec]


def _dirty(paths, reason, msg):
    return AisepError("DIRTY_WORKTREE", msg, hint="让代理先提交或清理这个工作区的改动，再保存布局",
                      details={"reason": reason, "paths": paths[:MAX_PATHS], "pathCount": len(paths)})


def _unsafe(rel, why):
    return _bad("view", f"{rel} {why}，拒绝写入", "unsafe-path", file=rel)


def _disk(w, rel):
    """The file's bytes (None: no such file), opened without following a link at any level. Any other OSError (the file
    or a directory on its path cannot be read, e.g. its permissions changed after the file set was listed) ->
    PARSE_FAILED {file, reason: "unreadable", error: the errno name, else the exception class}, never INTERNAL; the hint
    is the remedy for that error, as for an unlistable file set (gitio._REMEDY)."""
    try:
        return gitio.read_file(w, rel)
    except FileNotFoundError:
        return None
    except gitio.UnsafeFile as e:
        raise _unsafe(rel, f"的路径不是普通文件（{e}）") from None
    except OSError as e:
        name = errno.errorcode.get(e.errno, type(e).__name__)
        raise AisepError("PARSE_FAILED", f"{rel} 读不了（{name}），不写布局", hint=gitio._REMEDY.get(name, gitio._OTHER),
                         details={"file": rel, "reason": "unreadable", "error": name}) from None


def _blob(w, commit, rel):
    """(mode, bytes) of rel in commit, (None, None) when absent, (mode, None) when not a blob."""
    rc, out, err = gitio.git(w, "ls-tree", "-z", "--full-tree", commit, "--", rel)
    if rc != 0:
        raise AisepError("INTERNAL", f"git ls-tree 失败：{err.strip()[:300]}")
    if not out:
        return None, None
    mode, typ, oid = out.split("\0")[0].partition("\t")[0].split(" ")
    if typ != "blob":
        return mode, None
    rc, data, err = gitio.git(w, "cat-file", "blob", oid, binary=True)
    if rc != 0:
        raise AisepError("INTERNAL", f"读不了 {rel} 的 blob")
    return mode, data


def _clean(w, tip, rel):
    """Raise unless W equals its tip; returns the bytes of rel (None: absent), the same on disk and in the tip.
    git status alone is not enough: it does not see changes behind skip-worktree / assume-unchanged, nor ignored files.
    First the workspace file sets under models/ must be known in full, else PARSE_FAILED unlistable (§3.3): the .ttl
    set, then the layout files, in the order model_render_view and gate list them, so when they refuse an unlistable
    set too the refusal is the same word for word (model_render_view parses the .ttl files before it lists the layout
    files). git status exits 0 on a directory it cannot open and only warns; paths outside models/ are not checked."""
    gitio.model_files(w)
    gitio._workspace_files(w, gitio._layout_path)
    paths = _status(w)
    if paths:
        raise _dirty(paths, "dirty-worktree", "工作区有未提交改动，不写布局（不把别人的改动卷进提交）")
    rc, out, err = gitio.git(w, "ls-files", "-v", "-z", binary=True)
    if rc != 0:
        raise AisepError("INTERNAL", f"git ls-files 失败：{err.decode(errors='replace').strip()[:300]}")
    flagged = [r[2:].decode("utf-8", "replace") for r in out.split(b"\0") if r and (r[:1].islower() or r[:1] == b"S")]
    if flagged:
        raise _dirty(flagged, "index-flags", "有文件设了 skip-worktree 或 assume-unchanged，看不出它们有没有改动，不写布局")
    mode, committed = _blob(w, tip, rel)
    if mode not in (None, "100644"):
        raise _unsafe(rel, f"在分支上不是 100644 的普通文件（mode {mode}）")
    current = _disk(w, rel)
    rc, _, err = gitio.git(w, "check-ignore", "-q", "--no-index", "--", rel)
    if rc == 0:
        raise _unsafe(rel, "被 .gitignore 忽略")
    if rc != 1:
        raise AisepError("INTERNAL", f"git check-ignore 失败：{err.strip()[:300]}")
    if current != committed:
        raise _dirty([rel], "disk-differs-from-tip", f"{rel} 在磁盘上与分支最新提交不同，不写布局")
    return current


# ---------------------------------------------------------------- no approval since the merge base (point 7 ③)

def _no_approval_since(root, tip, main_full):
    """By tree (sees records a merge commit brought in) and by commit, every parent of a merge (sees added-then-deleted
    ones). Any model: a commit on top of any approval commit makes it stale at merge time."""
    base = gitio.merge_base(root, tip, main_full)
    rc, tree, err = gitio.git(root, "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", "--diff-filter=A", base, tip,
                              binary=True)
    rc2, log, err2 = gitio.git(root, "log", "--no-show-signature", "--diff-merges=separate", "--no-ext-diff", "--no-renames",
                               "--diff-filter=A", "--name-only", "-z", "--format=%x01%H", f"{base}..{tip}", binary=True)
    if rc or rc2:
        raise AisepError("INTERNAL", f"查不了 merge-base 之后的批准：{(err or err2).decode(errors='replace').strip()[:300]}")
    paths = {p for p in tree.decode("utf-8", "replace").split("\0") if GOVERNANCE_FILE.match(p)}
    commits, cur = [], None
    for tok in log.decode("utf-8", "replace").split("\0"):
        tok = tok.strip("\n")
        if tok.startswith("\x01"):
            cur = tok[1:41]
        elif GOVERNANCE_FILE.match(tok):
            paths.add(tok)
            if cur not in commits:
                commits.append(cur)
    if paths:
        raise AisepError("WRITE_REJECTED", "这条分支在分叉之后已有批准记录，再提交会让批准在合并时失效",
                         hint="另开一条分支改布局",
                         details={"reason": "approved-after-merge-base", "paths": sorted(paths)[:MAX_PATHS],
                                  "commits": commits[:MAX_PATHS]})


# ---------------------------------------------------------------- the view, its members and the drawing

def _content(ctx, view, rel, layout):
    """(bytes to write or None, dropped keys, warnings) after the checks on the view and on what the layout would draw."""
    if tools._l0_failed(ctx):
        fs = tools._findings(ctx, ("L0",))
        raise AisepError("PARSE_FAILED", "分支上有模型文件解析失败，不写布局", hint="先修好这些文件（gate 同样会报）",
                         details={"files": sorted(f["file"] for f in fs if f["file"]), "findings": fs})
    slug = rel.split("/")[1]
    ttl = rel[:-len(L.SUFFIX)] + ".ttl"
    if not ctx.types(view):
        raise AisepError("ELEMENT_NOT_FOUND", f"分支上没有视图 {core.short(view)}", details={"rejectedFields": ["view"]})
    if not ctx.is_a(view, core.ARCH + "Diagram") or \
            not ctx.rows(f"SELECT ?t WHERE {{ <{view}> arch:inModel <{ctx.roots.model_iri(slug)}> ; a ?t }} LIMIT 1"):
        raise _bad("view", f"{core.short(view)} 不是模型 {slug} 的 arch:Diagram", "view-notation-unsupported")
    files = sorted({ctx.rel(f) for f, qs in ctx.src_quads.items() for q in qs
                    if q.subject.value == view and q.predicate.value == core.NS["rdf"] + "type"})
    if files != [ttl]:
        raise _bad("view", f"{core.short(view)} 不是声明在 {ttl} 里（{'、'.join(files)}），不支持布局", "view-name-unsupported")
    try:
        scene = L.scene(ctx, view)
    except ValueError as e:
        raise _bad("view", f"{core.short(view)} 不是能存布局的 ArchiMate 或 C4 视图：{e}", "view-notation-unsupported") from None
    if layout is None:
        return None, [], []
    kept = {k: v for k, v in layout["nodes"].items() if k in scene["leaves"]}
    obj = {"format": L.FORMAT, "nodes": kept, "view": view}
    found = []  # exactly the gate's findings on the file that would be written
    L._check_view(ctx, lambda sev, rule, path, msg, focus=None: found.append((rule, msg)), rel, obj)
    problems = []
    for rule, msg in found:
        if rule in REFUSED:
            names = _NAMED.findall(msg)  # geometry's messages name their IRIs in a fixed order
            p = {"reason": REFUSED[rule], "iris": names, "message": msg}
            if rule == "layout-relationship-hidden":  # <relationship (C4: several IRIs)>, <source>, <target>
                p.update(iris=names[-2:], relationships=names[0].split(" "))
            problems.append(p)
    if problems:
        order = list(REFUSED.values())
        first = min(problems, key=lambda p: order.index(p["reason"]))
        raise AisepError("WRITE_REJECTED", f"这个布局会把成员或关系藏起来，未写入：{first['message']}",
                         hint="挪开或拉近这些框再保存",
                         details={"reason": first["reason"], "iris": first["iris"], "problems": problems})
    return L.dumps(obj), sorted(set(layout["nodes"]) - set(kept)), [f"[{rule}] {msg}" for rule, msg in found]


# ---------------------------------------------------------------- writing and undoing one file

def _replace(w, rel, data):
    """Create or replace rel with data (bytes), by rename; the parent directory opened without following links."""
    d, name = os.path.split(rel)
    dfd = gitio.open_dir(w, d)
    try:
        tmp = f".{name}.aisep-restore-{os.getpid()}"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644, dir_fd=dfd)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.rename(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
    finally:
        os.close(dfd)


def _unlink(w, rel):
    d, name = os.path.split(rel)
    dfd = gitio.open_dir(w, d)
    try:
        os.unlink(name, dir_fd=dfd)
    finally:
        os.close(dfd)


def _write(w, rel, old, new):
    if new is not None:
        writer.write_files(w, {rel: new.decode("ascii")}, {rel: old})
    else:
        if _disk(w, rel) != old:
            raise AisepError("CONFLICT", f"{rel} 在写入期间被外部修改，未删除", hint="重新出图后再保存", details={"file": rel})
        _unlink(w, rel)
    calllog.note(files=[{"path": rel, "sha256Before": writer.sha(old), "sha256After": writer.sha(new)}])


def _index_back(w, rel, oid):
    """Put rel's index entry back to blob `oid` (None: no entry); False when the index cannot be written."""
    rc, out, _ = gitio.git(w, "ls-files", "-s", "-z", "--", rel)
    have = [r.split("\t")[0].split(" ")[1] for r in out.split("\0") if r]
    if rc == 0 and have == ([] if oid is None else [oid]):
        return True
    if oid is None:
        return gitio.git(w, "rm", "--cached", "-q", "-f", "--ignore-unmatch", "--", rel)[0] == 0
    return gitio.git(w, "update-index", "--add", "--cacheinfo", f"100644,{oid},{rel}")[0] == 0


def _undo(w, rel, old, new):
    """Rollback without `git restore`: "restored" (index and disk as before the call), "kept" (the file was changed by
    someone else: index back, file left alone), "taken" (HEAD's rel is no longer what this call started from, e.g. an
    agent's commit took our file: nothing touched) or "stuck" (the index could not be written: nothing touched)."""
    if _blob(w, "HEAD", rel)[1] != old:
        return "taken"
    if not _index_back(w, rel, None if old is None else approval._blob_id(w, old)):
        return "stuck"
    try:
        now = _disk(w, rel)
    except AisepError:
        return "kept"
    if now != old:
        if now != new:
            return "kept"
        if old is None:
            _unlink(w, rel)
        else:
            _replace(w, rel, old)
    calllog.note(files=[])  # ADR-031: what this call wrote is no longer on disk
    return "restored"


def _undone(w, rel, old, new, code, msg, retryable=None, hint=None, **details):
    """The error after a rollback: `code` when everything is back, else what is left for a human."""
    state = _undo(w, rel, old, new)
    if state == "restored":
        with contextlib.suppress(AisepError):
            left = _status(w)
            if left:  # e.g. changed by a hook; not ours to touch
                details["residualPaths"] = left[:MAX_PATHS]
                retryable = False
        return AisepError(code, f"{msg}，已回滚", hint=hint, details=details, retryable=retryable)
    cause = details.pop("reason", None)
    details.update({"file": rel, "cause": cause} if cause else {"file": rel})
    if state == "stuck":
        return AisepError("COMMIT_FAILED", f"{msg}；回滚未完成：index 写不了，{rel} 留在原处", retryable=False,
                          hint=f"人工检查 {w} 里 {rel} 的 index 与磁盘内容，恢复后再保存",
                          details=dict(details, reason="rollback-stuck"))
    if state == "kept":
        return AisepError("CONFLICT", f"{msg}；{rel} 又被别人改过，保留在磁盘上（index 已复原）", retryable=False,
                          hint=f"人工检查 {rel} 后提交或丢弃，再保存", details=dict(details, reason="file-kept", fileKept=True))
    c = gitio.git(w, "log", "-1", "--no-show-signature", "--format=%H", "HEAD", "--", rel)[1].strip()
    return AisepError("CONFLICT", f"{msg}；{rel} 在 HEAD 上已被另一个提交 {c[:7]} 改过，未回滚（不动 index 和文件）",
                      retryable=False, hint=f"人工检查 git show {c[:7]}，再重新出图、保存",
                      details=dict(details, reason="taken-by-other-commit", takenByCommit=c))


# ---------------------------------------------------------------- finding our commit, taking it back

def _layout_only(root, c, rel, status, blob, msg, view):
    """True when commit c (against its only parent) changes exactly rel, with `status` A/M/D and the written blob, and
    carries this call's subject and AISEP-View trailer."""
    if not c:
        return False
    rc, out, _ = gitio.git(root, "diff-tree", "-r", "--no-renames", "--no-commit-id", "--raw", "--no-abbrev", c)
    lines = out.splitlines()
    if rc != 0 or len(lines) != 1:
        return False
    meta, _, path = lines[0].partition("\t")
    f = meta.split()
    if len(f) != 5 or path != rel or f[4] != status or (status != "D" and (f[1], f[3]) != ("100644", blob)):
        return False
    rc, out, _ = gitio.git(root, "-c", "trailer.separators=:", "log", "-1", "--no-show-signature",
                           "--format=%s%n%(trailers:key=AISEP-Tool,valueonly)%x01%(trailers:key=AISEP-View,valueonly)", c)
    subject, _, rest = out.partition("\n")
    tool, _, views = rest.partition("\x01")
    return rc == 0 and subject == msg and "view_set_layout" in tool.split() and view in views.split()


def _layout_landed(root, branch, *shape):
    """The tip of refs/heads/<branch> when it is this call's commit, else None. Never reads HEAD: plain git, which does
    not take the write lock, may have switched W to another branch before `git commit`."""
    tip = gitio.git(root, "rev-parse", "-q", "--verify", f"refs/heads/{branch}^{{commit}}")[1].strip()
    return tip if _layout_only(root, tip, *shape) else None


def _tips(root):
    return sorted(set(gitio.git(root, "for-each-ref", "--format=%(objectname)", "refs/heads/")[1].split()))


def _our_commit(w, root, branch, tip2, before, *shape):
    """Our commit when it is not the tip of <branch>: W's HEAD, the commit right after tip2 on <branch> or on HEAD (one
    stacked on ours), or the tip of a branch no other worktree has checked out. A commit some branch already reached
    before this call's `git commit` (`before`: those tips) is an earlier save with the same content, never ours."""
    head = gitio.git(w, "rev-parse", "-q", "--verify", "HEAD")[1].strip()
    cands = [head]
    for start in (f"refs/heads/{branch}", head):
        if start:
            cands += gitio.git(root, "rev-list", "--first-parent", "--ancestry-path", "--reverse", f"{tip2}..{start}")[1].split()[:1]
    elsewhere = {e.get("branch") for e in gitio.worktree_entries(root) if gitio._real(e["worktree"]) != gitio._real(w)}
    for rec in gitio.git(root, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads/")[1].splitlines():
        ref, oid = rec.rsplit(" ", 1)
        if ref not in elsewhere:
            cands.append(oid)
    for c in dict.fromkeys(cands):
        if c and _layout_only(root, c, *shape) and gitio.git(root, "rev-list", "-1", c, "--not", *before)[1].strip():
            return c
    return None


def _layout_misplaced(w, root, branch, tip2, before, rel, old, new, *shape):
    """`git commit` moved whatever W had checked out. Take our commit back from the branches that point exactly at it
    (the default branch included, never <branch>) with a compare-and-swap update-ref, then roll the file back."""
    c = _our_commit(w, root, branch, tip2, before, *shape)
    out = gitio.git(root, "for-each-ref", "--format=%(refname)", f"--points-at={c}", "refs/heads/")[1] if c else ""
    wrong = [r for r in out.split() if r != f"refs/heads/{branch}"]
    details = {"reason": "worktree-switched", "worktree": w, "landedOn": wrong, "commit": c}
    if not wrong:
        details["reason"] = "commit-stacked" if c else "commit-not-found"
        return AisepError("CONFLICT", f"布局提交{' ' + c[:7] if c else ''}不是任何分支的顶端"
                          f"（{'之上又有提交，或工作区处于 detached HEAD' if c else '找不到它，可能被钩子改过'}），未自动撤回",
                          retryable=False, hint=f"人工检查 {w} 的 HEAD 与分支历史里 subject 为 {shape[3]!r} 的提交", details=details)
    stuck = [r for r in wrong if gitio.git(root, "update-ref", r, f"{c}^", c)[0] != 0]
    if stuck:
        return AisepError("CONFLICT", f"{w} 在保存期间被切走，布局提交落在 {', '.join(stuck)} 上且未能自动撤回", retryable=False,
                          hint=f"人工检查这些分支，撤回提交 {c[:7]}", details=dict(details, stuckOn=stuck))
    return _undone(w, rel, old, new, "CONFLICT", f"{w} 在保存期间被切到别的分支，落错的布局提交已撤回，{branch} 未改动",
                   retryable=True, **details)


def _on_branch(w, branch):
    """The tip of W's HEAD, which must be refs/heads/<branch>."""
    rc, sym, _ = gitio.git(w, "symbolic-ref", "-q", "HEAD")
    if rc != 0:
        raise AisepError("DETACHED_HEAD", f"{w} 处于 detached HEAD")
    if sym.strip() != f"refs/heads/{branch}":
        raise AisepError("CONFLICT", f"{w} 已不在分支 {branch} 上（现为 {sym.strip()}），未写入", retryable=True,
                         details={"reason": "worktree-switched", "worktree": w, "head": sym.strip(),
                                  "landedOn": []})
    return gitio.git(w, "rev-parse", "--verify", "HEAD^{commit}")[1].strip()


def _before_commit(w):  # test hook (T2-8): runs after the file is written, before `git commit`
    pass


# ---------------------------------------------------------------- the tool

def view_set_layout(cfg, view, branch, layout, ifMatch, repo=None):
    root = _locate(cfg, repo)
    main_full, main_commit = gitio.resolve_main(root, cfg.main_branch)
    _branch(root, branch, main_full)
    try:
        rel = L.path_for_view(view, roots.at(root, gitio.resolve_commit(root, f"refs/heads/{branch}"))
                              if core.foreign_model(view) else roots.Roots())
    except ValueError:
        raise _bad("view", f"{view!r} 不是 {core.MODEL_BASE}<模型>/view-<小写主干>，不支持布局", "view-name-unsupported") from None
    _layout_arg(layout, view)
    if ifMatch == "unsafe":  # model_render_view's etag of a file that is not a regular one, or one that cannot be read
        raise AisepError("INVALID_ARGUMENT", f"{rel}：出图时它不是 100644 的普通文件或读不了（etag 为 \"unsafe\"），拒绝写入",
                         hint="把它换成普通文件或删掉、恢复读权限后，重新出图取新的 layout.etag",
                         details={"rejectedFields": ["view"], "reason": "unsafe-path", "file": rel})
    if not isinstance(ifMatch, str) or not IF_MATCH.match(ifMatch):
        raise _bad("ifMatch", "ifMatch 须为 64 位小写十六进制 sha256 或 \"absent\"（取自 model_render_view 的 layout.etag）",
                   "if-match-shape")
    try:
        w = gitio.locate_worktree(root, branch, cfg.allow_roots)
    except AisepError as e:
        if e.code == "WORKTREE_NOT_FOUND" and e.details.get("branchExists") and not e.details.get("prunable"):
            raise AisepError("BRANCH_NOT_CHECKED_OUT", f"分支 {branch} 没有检出的工作区（布局只在检出的工作区里提交）",
                             hint="git worktree add <目录> " + branch) from None
        raise
    calllog.note(worktree=w)
    with writer.lock(w):
        tip2 = _on_branch(w, branch)
        old = _clean(w, tip2, rel)
        _no_approval_since(root, tip2, main_commit)
        with tools.loaded(cfg, repo=w, ref=tip2) as (ctx, _):
            new, dropped, warnings = _content(ctx, view, rel, layout)
        if _sha(old) != ifMatch:
            raise AisepError("CONFLICT", "布局在你打开之后被改过，未写入", retryable=True,
                             hint="重新出图取新的 layout.etag，再决定载入对方版本还是重新编辑",
                             details={"reason": "if-match-failed", "currentEtag": _sha(old), "file": rel})
        result = {"view": view, "branch": branch, "file": rel, "etag": _sha(new), "etagBefore": _sha(old), "commit": None,
                  "unchanged": True, "dropped": dropped, "warnings": warnings}
        if new == old:
            return result
        if _on_branch(w, branch) != tip2:  # reading the model takes seconds: look again before touching anything
            raise AisepError("STALE_HEAD", "分支在校验期间有新提交，未写入", hint="重新出图后再保存",
                             details={"reason": "concurrent-commit"})

        status = "A" if old is None else "D" if new is None else "M"
        slug, stem = rel.split("/")[1], view.rsplit("/view-", 1)[1]
        msg = f"aisep: layout {slug}/{stem}"
        blob = None if new is None else approval._blob_id(w, new)
        shape = (rel, status, blob, msg, view)
        _write(w, rel, old, new)
        if status == "A":  # i-t-a only, as the approval tool: an agent's plain `git commit` does not take such an entry
            rc, _, err = gitio.git(w, "add", "--intent-to-add", "--", rel)
            if rc != 0:
                raise _undone(w, rel, old, new, "COMMIT_FAILED", "git add 失败", retryable="index.lock" in err,
                              output="\n".join(err.strip().splitlines()[-50:]))
        _before_commit(w)
        try:
            same = _disk(w, rel) == new
        except AisepError:
            same = False
        if not same:
            raise _undone(w, rel, old, new, "CONFLICT", f"{rel} 在提交前又被改动", retryable=True, reason="changed-before-commit")
        before = sorted({*_tips(root), tip2})
        p = subprocess.run([*gitio.GIT, "-C", w, "-c", "trailer.ifexists=add", "-c", "trailer.ifmissing=add",
                            "-c", "trailer.separators=:", "commit", "-q", "--only", "-m", msg,
                            "--trailer", "AISEP-Tool: view_set_layout", "--trailer", f"AISEP-View: {view}", "--", rel],
                           capture_output=True, text=True, errors="replace")
        if p.returncode != 0:
            tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-50:])
            raise _undone(w, rel, old, new, "COMMIT_FAILED", "git commit 失败（钩子拒绝或 index.lock 被占用）",
                          retryable="index.lock" in tail, output=tail)
        c = _layout_landed(root, branch, *shape)
        if c is None:
            raise _layout_misplaced(w, root, branch, tip2, before, rel, old, new, *shape)
        if gitio.git(root, "rev-parse", f"{c}^")[1].strip() != tip2:
            if gitio.git(root, "update-ref", f"refs/heads/{branch}", f"{c}^", c)[0] != 0:
                raise AisepError("CONFLICT", f"布局提交 {c[:7]} 之上又有新提交，未自动撤回", retryable=False,
                                 hint="人工检查分支历史", details={"reason": "commit-stacked", "commit": c})
            raise _undone(w, rel, old, new, "STALE_HEAD", f"提交期间分支有新提交，已撤回布局提交 {c[:7]}",
                          hint="重新出图后再保存", reason="concurrent-commit", commit=c)
        return dict(result, commit=c, unchanged=False)

"""Git access and workspace file reading for the MCP server and the CLI (docs/mcp-interface.md §3.3).

- repo location: `locate_repo` (toplevel, --allow-root check)
- refs: `resolve_commit` (safe rev-parse), `resolve_main` (remote-tracking branch first)
- committed content: `snapshot` materialises models/ modules/ vendor/ of one commit into a temp dir
- working tree: `model_files` (the ONE file-set rule: tracked + untracked-not-ignored .ttl under models/) and
  `read_file` (component-wise O_NOFOLLOW open from the worktree root; symlinks and non-regular files refused)
- view layout files: `layout_files` (workspace or a commit's tree; content only of regular 100644 files)
"""
import contextlib, errno, io, os, re, shutil, stat, subprocess, tarfile, tempfile, unicodedata

from aisep.errors import AisepError


class UnsafeFile(OSError):
    """A workspace file that must not be read: a symlink at any path level, or not a regular file."""


# SEC-3: `repo` may point into a directory planted in a checkout. A directory shaped like a git dir (HEAD, objects/,
# refs/, config) is never discovered as a repository (safe.bareRepository=explicit); any other planted repository or
# worktree is refused by locate_repo (_registered_worktree). core.fsmonitor is also switched off on every call
# (command-line config beats repository config) as a second layer. Every git call of the server goes through GIT.
GIT = ("git", "-c", "safe.bareRepository=explicit", "-c", "core.fsmonitor=false")


def git(cwd, *args, binary=False, env=None):
    p = subprocess.run([*GIT, "-C", cwd, *args], capture_output=True, text=not binary, env=env)
    return p.returncode, p.stdout, p.stderr


def bare_refused(stderr):
    """git refused to discover a bare repository (safe.bareRepository=explicit): the path is a bare repo or a
    directory shaped like one. The key name is not translated, unlike the rest of the message."""
    return "safe.bareRepository" in (stderr or "")


def _real(path):
    return os.path.realpath(path)


def under(path, roots):
    rp = _real(path)
    return any(rp == _real(r) or rp.startswith(_real(r).rstrip(os.sep) + os.sep) for r in roots)


def _registered_worktree(top, allow_roots):
    """SEC-3: `top` must be a worktree its repository registered: the main worktree or one listed by
    `git worktree list` (realpath compare). A .git directory or file planted in a checkout (a nested repository, a
    `gitdir:` file pointing at another planted repository, a forged linked-worktree admin directory whose commondir
    names the real .git) is refused; only `rev-parse` and `worktree list` have run in it, which run no configured
    command. The main worktree must not lie inside the worktree of another repository under an allow-root (a planted
    .git directory is the main worktree of its own planted repository). Submodules are refused too. Without
    --allow-root nothing is checked (like the root check)."""
    if not allow_roots:
        return
    common = _common_dir(top)
    rc, out, _ = git(top, "worktree", "list", "--porcelain")
    lines = out.split("\n") if rc == 0 else []
    paths = [_real(line[len("worktree "):]) for line in lines if line.startswith("worktree ")]
    hint = "repo 传仓库的主工作区或它登记过的 worktree；若 --allow-root 是一个更大的外层仓库，把它收窄到要用的仓库"
    if common is None or not paths or top not in paths:
        raise AisepError("NOT_A_GIT_REPO", f"{top} 不是它所在仓库登记过的工作区，不接受", hint=hint,
                         details={"repo": top, "reason": "unregistered-worktree"})
    d = os.path.dirname(paths[0])
    while under(d, allow_roots):
        rc, out, _ = git(d, "rev-parse", "--show-toplevel")
        if rc == 0:
            if _common_dir(out.strip()) != common:
                raise AisepError("NOT_A_GIT_REPO", f"{top} 所属仓库嵌套在仓库 {_real(out.strip())} 的工作区里，不接受",
                                 hint=hint, details={"repo": top, "reason": "nested-repository"})
            break
        if os.path.dirname(d) == d:
            break
        d = os.path.dirname(d)


def locate_repo(repo=None, allow_roots=(), default=None):
    """Toplevel (realpath) of the worktree containing `repo` (else `default`, else cwd); must lie under an allow-root."""
    path = repo or default or os.getcwd()
    if not os.path.isdir(path):
        raise AisepError("NOT_A_GIT_REPO", f"{path} 不是目录", details={"repo": path})
    rc, out, _ = git(path, "rev-parse", "--show-toplevel")
    if rc != 0:
        raise AisepError("NOT_A_GIT_REPO", f"{path} 不在 Git 仓库里", details={"repo": path})
    top = _real(out.strip())
    if allow_roots and not under(top, allow_roots):
        raise AisepError("PATH_OUTSIDE_ROOT", f"{top} 不在服务器允许的根目录之下",
                         hint="用 --allow-root 启动服务器时把它加进去", details={"repo": top, "allowRoots": list(allow_roots)})
    _registered_worktree(top, allow_roots)
    return top


def resolve_commit(repo, ref):
    """40-hex commit for `ref`; never lets a ref be read as an option."""
    if not isinstance(ref, str) or not ref or ref.startswith("-"):
        raise AisepError("INVALID_ARGUMENT", f"ref {ref!r} 不合法", details={"rejectedFields": ["ref"]})
    rc, out, _ = git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}")
    if rc != 0:
        raise AisepError("REF_NOT_FOUND", f"找不到提交 {ref}", details={"ref": ref})
    return out.strip()


def _ref_exists(repo, full):
    return git(repo, "show-ref", "--verify", "--quiet", full)[0] == 0


def resolve_main(repo, name="main"):
    """(full ref name, commit) of the main branch. A short name <b> resolves to refs/remotes/<upstream>/<b> when it
    exists (upstream = <b>'s tracking remote, else origin), else refs/heads/<b> (§3.3: a stale local main would move
    the merge-base back and count teammates' merged work as this branch's)."""
    if not isinstance(name, str) or not name or name.startswith("-"):
        raise AisepError("INVALID_ARGUMENT", f"mainRef {name!r} 不合法", details={"rejectedFields": ["mainRef"]})
    if name.startswith("refs/"):
        candidates = [name]
    else:
        rc, out, _ = git(repo, "config", "--get", f"branch.{name}.remote")
        remote = out.strip() if rc == 0 and out.strip() and out.strip() != "." else "origin"
        candidates = [f"refs/remotes/{remote}/{name}", f"refs/heads/{name}"]
    for full in candidates:
        if _ref_exists(repo, full):
            return full, resolve_commit(repo, full)
    raise AisepError("REF_NOT_FOUND", f"找不到主分支 {name}", details={"ref": name, "tried": candidates})


# `git ls-files --others --exclude-standard` only warns, with exit code 0, when it cannot read part of what decides the
# file set, and then lists without it:
# - a directory it cannot open (git dir.c, open_cached_dir: warning_errno(_("could not open directory '%s'"), path)
#   whenever opendir fails, whatever the errno; path relative to the top with a trailing "/"): its untracked files are
#   left out;
# - an ignore file it cannot read (git wrapper.c, warn_on_inaccessible: warning_errno(_("unable to access '%s'"), path)
#   for any errno but ENOENT and ENOTDIR): the .gitignore of a directory it walks (dir.c prep_exclude, opened without
#   following a symlink since git 2.32.0, so a linked .gitignore warns with ELOOP), read only when an entry on disk
#   there is checked against the rules: an untracked entry (ignored ones included) or a subdirectory (tracked, ignored,
#   a nested repository or a gitlink alike); with only tracked files and symlinks (one to a directory included) it is
#   not read, nor warned about. A directory with read but no search permission that holds such an entry warns with
#   EACCES whether it holds a .gitignore or not (before the warning for a subdirectory it cannot open);
#   $GIT_DIR/info/exclude, or core.excludesFile (its value, "~" expanded, a relative one as is), by default
#   $XDG_CONFIG_HOME/git/ignore (dir.c setup_standard_excludes; also EACCES, for a file that may not exist, when a
#   directory on the way, such as HOME, has no search permission); the path as git has it, relative to the top or
#   absolute. Its rules are then not applied: files it ignores are listed, files it takes back ("!x") are left out.
#   Two more cases warn the same way, refused all the same (limits: refused though the listing may be complete): a
#   cone-mode sparse checkout with index.sparse reads $GIT_DIR/info/sparse-checkout (sparse-index.c
#   is_sparse_index_allowed, dir.c get_sparse_checkout_patterns), nothing left out; a tracked .gitignore marked
#   skip-worktree that cannot be opened is read from the index instead (dir.c add_patterns,
#   read_skip_worktree_file_from_index), nothing changed while the copy on disk equals the index's.
# warning_errno appends ": " + strerror(errno); usage.c turns control characters other than tab and newline into "?"
# and cuts the whole line at 4096 bytes. ls-files never uses the untracked cache (builtin/ls-files.c never sets
# dir.untracked, so dir.c validate_untracked_cache returns NULL): a cached directory is opened, and warned about, all the
# same. Not seen, so not refused: a .gitignore over 100 MiB (dir.c add_patterns warns "ignoring excessively large
# pattern file" and drops it) and a .gitignore that opens but cannot be read (no warning).
# The messages are translated, so that call runs in the C locale (LANGUAGE dropped as well; the rest of the environment
# as at the call). Every line that starts with either prefix refuses the call, whatever follows (fail closed); with
# several, the first in stderr names the file (info/sparse-checkout first, then the global ignore file, then
# info/exclude, then the walk's order: a directory's .gitignore before its subdirectories, entries in the order the
# directory is read, not sorted). The path is printed raw: it may hold "': " or a newline, so it ends where
# "': " + a strerror text known to Python (os.strerror at import) + the end of the line follow (shortest, never across
# a later line that starts with one of git's message prefixes "warning: ", "error: ", "hint: ", "fatal: "). When no
# known text ends it that way (git's libc words it differently, this process's locale translated os.strerror, a line
# cut at 4096 bytes, or the only known text lies past such a line), the path is the line up to its last "': " (the
# whole rest of the line if none) and the error "unknown". Two limits follow, as a path may hold a newline: a later
# line without those prefixes that ends in "': " + a known text cannot be told from the path's next line, so the path
# runs on to the first such line and the error is its errno; a path whose next line starts with one of the prefixes is
# cut before it, and a known text past it gives "unknown".
_ERRNO_OF = {os.strerror(n): name for n, name in errno.errorcode.items()}
_UNOPENED = re.compile(r"^warning: (?:could not open directory|unable to access) '", re.M)
_KNOWN_TAIL = re.compile(r"(.*?)': (%s)$" % "|".join(map(re.escape, sorted(_ERRNO_OF, key=len, reverse=True))),
                         re.M | re.S)
_GIT_MESSAGE = re.compile(r"^(?:warning|error|hint|fatal): ", re.M)


def _unopened(err):
    """(file, error) for the first line of git's stderr that refuses the listing (a could-not-open-directory or an
    unable-to-access warning), or None when there is none."""
    h = _UNOPENED.search(err)
    if h is None:
        return None
    m = _KNOWN_TAIL.match(err, h.end())
    if m and _GIT_MESSAGE.search(err, h.end(), m.end()) is None:
        return m.group(1), _ERRNO_OF[m.group(2)]
    line = err[h.end():].split("\n", 1)[0]
    head, sep, _ = line.rpartition("': ")
    return (head if sep else line), "unknown"


def _c_locale():
    return {k: v for k, v in os.environ.items() if k != "LANGUAGE"} | {"LC_ALL": "C"}


# The remedy half of the message follows details.error alone (details unchanged, so a client can give the same remedy):
# of the two warnings git gives ENOENT / ENOTDIR only in could-not-open-directory (it does not warn about them for an
# ignore file, lstat takes them as deleted); ELOOP is a symlink loop, or a chain of links past the system's limit, on
# the path (lstat, or a rule file git reads following links: core.excludesFile, info/exclude; info/sparse-checkout
# linked to itself too, which git reads with a cone-mode sparse checkout and index.sparse true), or a directory's
# .gitignore that is itself a symlink (git 2.32.0 on reads it without following one); any other errno name, "unknown"
# and an exception class name take the default. A path holding a newline (git prints it as is) can give any errno
# name, read from the path's own text or from a later line (_unopened), whatever the real cause: then the remedy may
# not fit.
_REMEDY = {"EACCES": "恢复权限后重试", "EPERM": "恢复权限后重试",
           "ELOOP": "路径上的符号链接绕成了环，或这个 .gitignore 本身是符号链接（git 不跟随），去掉环或换成普通文件后重试",
           "EMFILE": "打开的文件数到了上限，调高打开文件数上限（如 ulimit -n）后重试",
           "ENFILE": "整机打开的文件数到了上限，关掉别的程序或调高系统上限后重试",
           "ENOENT": "列的过程中它被删掉或换成了别的，等改动停下后重试",
           "ENOTDIR": "列的过程中它被删掉或换成了别的，等改动停下后重试"}
_OTHER = "检查这个路径后重试"


def _unlistable(path, error, source):
    """PARSE_FAILED for a file set that cannot be known in full; source, kept in details, says which refusal it is:
    "rule-file" git warned it cannot access a rule file (an ignore file, or info/sparse-checkout; it may not exist, a
    directory on the way being unsearchable), "directory" git warned it could not open a directory, "path" lstat could
    not tell a listed path. The first half of the message follows source (a rule file or not), the remedy error alone
    (_REMEDY)."""
    what = (f"{path} 这份规则文件读不了（{error}；也可能是它所在的某级目录进不去，它本身不一定存在），判断不了哪些文件该列"
            if source == "rule-file" else f"{path} 列不出来或判断不了在不在（{error}）")
    return AisepError("PARSE_FAILED", f"{what}，工作区的模型文件集合不完整，不往下算；{_REMEDY.get(error, _OTHER)}",
                      details={"file": path, "reason": "unlistable", "error": error, "source": source})


def _workspace_files(root, keep):
    """The workspace file set of §3.3, sorted: tracked ∪ untracked-and-not-ignored paths under models/ that keep(path)
    accepts, minus tracked files gone from disk (lstat raises FileNotFoundError or NotADirectoryError). Ignored files and
    files of nested repositories are not part of it (git's own walk decides). When the set cannot be known in full the
    whole call is refused with PARSE_FAILED (details {file, reason: "unlistable", error, source}), nothing is taken as
    deleted or left out: git could not open a directory under models/, for any errno (source "directory"; file: the
    directory, with a trailing "/"), or could not read an ignore file (source "rule-file"; file: as git prints it; the
    .gitignore of a directory with read but no search permission that holds an untracked entry or a subdirectory,
    whether there is one or not), the first such warning in git's stderr naming it and its kind giving source (error:
    the errno name, "unknown" when no strerror text Python knows ends the path, _unopened); or a listed path cannot be
    lstat'ed for another reason (source "path"; EACCES on a parent with read but no search permission that holds only
    tracked files and symlinks, or that git does not walk; ELOOP, EIO; file: the path, error: the errno name, else the
    exception class). The message names file and error and gives the remedy for that error (_unlistable)."""
    seen = set()
    for extra in ((), ("--others", "--exclude-standard")):
        rc, out, err = git(root, "ls-files", "-z", *extra, "--", "models/", env=_c_locale() if extra else None)
        if rc != 0:
            raise AisepError("NOT_A_GIT_REPO", f"git ls-files 失败：{err.strip()}", details={"repo": root})
        unopened = _unopened(err)
        if unopened:  # which warning came first (a cut or newline-split directory path need not end in "/")
            rules = _UNOPENED.search(err).group().startswith("warning: unable to access")
            raise _unlistable(*unopened, "rule-file" if rules else "directory")
        seen.update(p for p in out.split("\0") if keep(p))
    present = []
    for p in sorted(seen):
        try:
            os.lstat(os.path.join(root, p))
        except (FileNotFoundError, NotADirectoryError):  # deleted from disk (or a parent is no longer a directory)
            continue
        except OSError as e:  # present or not cannot be told: never taken as deleted
            raise _unlistable(p, errno.errorcode.get(e.errno, type(e).__name__), "path") from None
        present.append(p)
    return present


def model_files(root):
    """Workspace model files, relative to the worktree root, sorted: tracked ∪ untracked-and-not-ignored .ttl under
    models/ (subdirectories included), minus tracked files deleted from disk. Ignored files and files of nested
    repositories are not part of the model. A directory git cannot open, an ignore file git cannot read, or a file whose
    presence cannot be told (lstat fails other than ENOENT / ENOTDIR) -> PARSE_FAILED for the whole call
    (_workspace_files)."""
    return _workspace_files(root, lambda p: p.endswith(".ttl"))


def _layout_path(p):
    parts = p.split("/")
    return len(parts) == 4 and parts[0] == "models" and parts[2] == "views" and parts[3].endswith(".layout.json")


def layout_files(root, commit=None):
    """View layout files `models/*/views/*.layout.json` (ADR-032 point 6), sorted by path: [{path, mode, data}].
    Without commit: the workspace, same rule as model_files (tracked + untracked-not-ignored, present on disk; refused
    with PARSE_FAILED when that set cannot be known in full, _workspace_files); mode is
    from lstat ("100644", "100755", "120000" for a symlink, "other"), data is read with read_file only for "100644";
    a file that is gone by the time it is lstat'ed or read is left out, one that raises another OSError there (mode
    000, an I/O error) has mode "unreadable".
    With commit: the commit's tree (ls-tree, never the extracted snapshot), data read from the blob only for
    "100644". data is None whenever the entry is not a regular 100644 file, so a symlink is never followed."""
    out = []
    if commit is None:
        for p in _workspace_files(root, _layout_path):
            full = os.path.join(root, p)
            try:
                st = os.lstat(full)
                mode = ("120000" if stat.S_ISLNK(st.st_mode) else
                        ("100755" if st.st_mode & 0o111 else "100644") if stat.S_ISREG(st.st_mode) else "other")
                data = None
                if mode == "100644":
                    try:
                        data = read_file(root, p)
                    except UnsafeFile as e:  # a symlinked parent directory
                        mode = "120000" if str(e) == "symlink" else "other"
            except FileNotFoundError:  # gone since it was listed: no file, as when it is not listed
                continue
            except OSError:  # cannot be lstat'ed or read (mode 000, I/O error): not read, refused like "other"
                mode, data = "unreadable", None
            out.append({"path": p, "mode": mode, "data": data})
        return out
    rc, o, err = git(root, "ls-tree", "-r", "-z", "--full-tree", commit, "--", "models/")
    if rc != 0:
        raise AisepError("REF_NOT_FOUND", f"读不了提交 {commit} 的树：{err.strip()}", details={"ref": commit})
    for entry in sorted(e for e in o.split("\0") if e):
        meta, p = entry.split("\t", 1)
        mode, typ, oid = meta.split(" ")
        if not _layout_path(p):
            continue
        data = None
        if mode == "100644" and typ == "blob":
            rc, data, err = git(root, "cat-file", "blob", oid, binary=True)
            if rc != 0:
                raise AisepError("INTERNAL", f"读不了 {p}：{err.decode(errors='replace').strip()}")
        out.append({"path": p, "mode": mode, "data": data})
    return sorted(out, key=lambda e: e["path"])


def read_file(root, relpath):
    """Bytes of root/relpath, opened component by component from the realpath'd root with O_NOFOLLOW. Raises
    UnsafeFile('symlink' | 'not-regular') instead of following a link at any level or blocking on a FIFO."""
    parts = relpath.split("/")
    if any(p in ("", ".", "..") for p in parts):  # never step out of root or name a directory as the file
        raise UnsafeFile("not-normalised")
    dfd = os.open(_real(root), os.O_RDONLY | os.O_DIRECTORY)
    try:
        for i, name in enumerate(parts):
            last = i == len(parts) - 1
            flags = os.O_RDONLY | os.O_NOFOLLOW | (os.O_NONBLOCK if last else os.O_DIRECTORY)
            try:
                fd = os.open(name, flags, dir_fd=dfd)
            except OSError as e:
                if e.errno in (errno.ELOOP, errno.ENOTDIR, errno.EMLINK):
                    st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
                    raise UnsafeFile("symlink" if stat.S_ISLNK(st.st_mode) else "not-regular") from None
                raise
            os.close(dfd)
            dfd = fd
        if not stat.S_ISREG(os.fstat(dfd).st_mode):
            raise UnsafeFile("not-regular")
        with os.fdopen(dfd, "rb") as f:
            dfd = None
            return f.read()
    finally:
        if dfd is not None:
            os.close(dfd)


def _inert_model_links(member, dest):
    """extractall filter: a symlink under models/ is written as a link to itself, whatever its committed target, so
    read_file answers UnsafeFile("symlink") as in the workspace and anything else that opens it gets ELOOP. Every
    other check is _refuse_loops, unchanged: links outside models/ that leave the snapshot are still refused (by
    tarfile's own check or the one after it, see _refuse_loops), and so are those it cannot resolve because the way
    runs into a loop (ELOOP, raised as _LinkLoop): through a link under models/ (each of those now points at itself),
    or through a link pointing at itself or links pointing at each other, all written before it. The data filter writes members in order and resolves with missing parts allowed, so a
    loop alone, and a link written before the loop is complete, are not refused, unless its way also runs through
    another loop link written before it (then refused as above; see _LinkLoop for when that happens)."""
    if member.issym() and member.name.split("/")[0] == "models":
        member = member.replace(linkname=os.path.basename(member.name), deep=False)
    return _refuse_loops(member, dest)


def _refuse_loops(member, dest):
    """extractall filter of the strict snapshot (mergecheck, the approval gate), and the last step of
    _inert_model_links: tarfile's data filter, with two changes. A link it cannot resolve because the way runs into a
    loop of links written before it (ELOOP) is refused as _LinkLoop rather than escaping as a bare OSError. And a link
    it lets through, or fails on with ELOOP, is refused as leaving the snapshot (tarfile.LinkOutsideDestinationError)
    when the text extraction writes (the normpath'd link text), taken from where the link is written, leads out of it.
    Where it is written is the directory of the name the running data filter gives it (CPython 3.12.16 normpaths a
    name holding '..', 3.12.13 keeps the name as committed), taken on disk (its realpath, among the members written so
    far): in a crafted tree (an entry named p/q, '.' or '..', next to a link p -> .) the name runs through a link and
    the link lands elsewhere than its name says (snapshot refuses such trees before extracting since check_tree_shape;
    this check stays as the layer after it). On 3.12.16 these are the start and the text of its own
    _get_filtered_attrs (link_dir of the normpath'd name, normalized), and the outcome is as without this check
    (measured, messages included). 3.12.13 resolves the text as committed, through links already written, and let
    a0 -> sub/deep, b -> a0/../../../x through, written as ../../x; it is refused here. On ELOOP, where the link would
    be written is asked of the data filter as for a regular file (_written_name), and a link whose text leaves from
    there is named as leaving; one whose name itself runs into a loop has no such place and stays the loop. Links in
    the text itself are not followed: each is checked when written.
    Links under models/ keep their target here, so they can be the loop, or the refused link, too."""
    try:
        out = tarfile.data_filter(member, dest)
    except OSError as e:
        if member.issym() and e.errno == errno.ELOOP:
            name = _written_name(member, dest)
            if name is not None:
                _refuse_outside(member, os.path.normpath(member.linkname), dest, name)
            raise _LinkLoop(member) from None
        raise
    if out.issym():
        _refuse_outside(member, out.linkname, dest, out.name)
    return out


def _written_name(member, dest):
    """The name the running data filter would write the link `member` at, though it failed on the link's target:
    asked of it for the member as a regular file (CPython 3.12.16 normpaths a name holding '..', 3.12.13 keeps it).
    None when the way of the name itself runs into a loop: the link has no place to be checked from."""
    as_file = member.replace(linkname="", deep=False)
    as_file.type = tarfile.REGTYPE
    try:
        return tarfile.data_filter(as_file, dest).name
    except OSError:
        return None


def _refuse_outside(member, text, dest, name):
    top = os.path.realpath(dest)
    start = os.path.realpath(os.path.join(top, os.path.dirname(name.rstrip("/" + os.sep))))
    where = os.path.normpath(os.path.join(start, text))
    if os.path.commonpath([where, top]) != top:
        raise tarfile.LinkOutsideDestinationError(member, where)


class _LinkLoop(tarfile.FilterError):
    """A link whose way runs into a loop written before it: a link pointing at itself, links pointing at each other,
    or (inert snapshot) a link under models/, which points at itself there. Outside models/ in the inert snapshot;
    anywhere in the strict one, where links under models/ keep their target. Usually not one of the loop's own links:
    a contrived exception is a0 -> a0, b1 -> a0/../c2, c2 -> b1, where b1 is refused though b1 and c2 point at each
    other, because its way first runs through a0, written before it. That takes a data filter resolving the link text
    as written (CPython 3.12.13); from 3.12.14 it resolves the normpath'd text (c2), and b1, c2 are a plain loop."""

    def __init__(self, tarinfo):
        self.tarinfo = tarinfo
        super().__init__(f"{tarinfo.name!r} leads into a loop of links written before it "
                         "(a link under models/, or links pointing at themselves or at each other)")


def _fold(path):
    """The key two paths share when a file system may take them for one: Unicode's canonical caseless match
    (NFD(casefold(NFD(x))), D145), so case, NFC/NFD and the same name twice all collide, ß and ss too (full case
    folding). On a disk that tells such paths apart (Linux, a case-sensitive APFS) this refuses more than that disk
    needs: deliberately, so every platform judges a commit alike under one unicodedata.unidata_version. The key only
    knows the code points of the running Python's Unicode data; a newer disk may fold a newer pair (macOS APFS takes
    U+10D50 and U+10D70 for one, Python 3.12's Unicode 15.0 does not know them), so snapshot refuses unassigned ones."""
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", path).casefold())


SNAPSHOT_DIRS = (b"models", b"modules", b"vendor")
_MALFORMED = {"empty-name": ("名字为空的树项", "hasEmptyName"), "dot-name": ("名为 . 或 .. 的树项", "hasDot / hasDotdot"),
              "slash-in-name": ("名字里带 / 的树项", "fullPathname"),
              "duplicate-name": ("与同一棵树里前面一项同名的树项", "duplicateEntries"),
              "unsorted": ("没按 git 的顺序排在前一项之后的树项", "treeNotSorted")}


def _unordered(m1, n1, m2, n2):
    """git fsck's verify_ordered (fsck.c) for two neighbouring entries: a tree's name compares as if it ended in "/".
    The same name twice (fsck's duplicateEntries) is not reported here: check_tree_shape looks for it by name."""
    k = min(len(n1), len(n2))
    if n1[:k] != n2[:k]:
        return n1[:k] > n2[:k]
    if len(n1) == len(n2):
        return False
    c1 = n1[k:k + 1] or (b"/" if stat.S_ISDIR(m1) else b"")
    c2 = n2[k:k + 1] or (b"/" if stat.S_ISDIR(m2) else b"")
    return not c1 < c2


def check_tree_shape(repo, commit):
    """Refuse a tree no normal git commit writes, read off the raw tree objects as git fsck reads them (fsck.c
    fsck_tree): under models/ modules/ vendor/, an entry whose name is empty (hasEmptyName), . or .. (hasDot,
    hasDotdot) or holds a / (fullPathname), an entry named like one before it in the same tree, next to it or not
    (duplicateEntries; in the root tree only for models, modules, vendor), and in those trees and the root tree, an
    entry not sorted after the one before it (treeNotSorted, verify_ordered). PARSE_FAILED, details {file, reason:
    "malformed-tree", problem: "empty-name" | "dot-name" | "slash-in-name" | "duplicate-name" | "unsorted"} for the
    first such entry, trees walked depth first in
    stored order (git ls-tree -r's order); file is the entry's path as ls-tree prints it. Such names let one tree
    entry land, through a link or a .. step, on another path of the snapshot (a model file overwritten by bytes not
    committed there), and an unsorted root hides models/ modules/ vendor/ from ls-tree's pathspec; a parent that is
    not a tree only comes from a name holding a /. The same name twice is what git's index keeps one of (the last),
    so git merge and checkout read other bytes than git show; snapshot refuses it as a path-collision first.
    Reads tree objects only, never a blob; the file system plays no part. A tree object it cannot read (missing, not a
    tree, or not in git's tree format as git's decode_tree_entry reads it: fsck's badTree) is INTERNAL, as git ls-tree
    failing on it was before this check."""
    with subprocess.Popen([*GIT, "-C", repo, "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as p:
        def entries(name, path):
            p.stdin.write(name.encode() + b"\n")
            p.stdin.flush()
            head = p.stdout.readline().split()
            if len(head) != 3 or head[1] != b"tree":
                raise AisepError("INTERNAL", f"读不了提交 {commit[:7]} 的树对象 {name}", hint="补齐本仓库的对象（git fetch）后重试",
                                 details={"commit": commit})
            data, size, out, i = p.stdout.read(int(head[2]) + 1)[:-1], len(head[0]) // 2, [], 0
            while i < len(data):
                # git's decode_tree_entry: octal mode digits, a space, the name, a NUL, then exactly one object id
                sp = data.find(b" ", i)
                nul = data.find(b"\0", sp + 1) if sp > i else -1
                if nul < 0 or data[i:sp].strip(b"01234567") or nul + 1 + size > len(data):
                    raise AisepError("INTERNAL", f"读不了提交 {commit[:7]} 的树对象 {name}"
                                     f"（{'根树' if path is None else os.fsdecode(path)}）：不是 git 的树格式（git fsck 报 badTree）",
                                     details={"commit": commit})
                out.append((int(data[i:sp], 8), data[sp + 1:nul], data[nul + 1:nul + 1 + size].hex()))
                i = nul + 1 + size
            return out

        try:
            stack = [(None, iter(entries(f"{commit}^{{tree}}", None)), None, set())]
            while stack:
                path, it, prev, seen = stack[-1]
                ent = next(it, None)
                if ent is None:
                    stack.pop()
                    continue
                mode, name, oid = ent
                where = name if path is None else path + b"/" + name
                problem = (None if path is None else "empty-name" if not name else "dot-name" if name in (b".", b"..")
                           else "slash-in-name" if b"/" in name else None)
                if problem is None and name in seen and (path is not None or name in SNAPSHOT_DIRS):
                    problem = "duplicate-name"
                if problem is None and prev is not None and _unordered(*prev, mode, name):
                    problem = "unsorted"
                if problem:
                    file, (what, msgid) = os.fsdecode(where), _MALFORMED[problem]
                    raise AisepError("PARSE_FAILED", f"提交 {commit[:7]} 的树里 {file} 是{what}（git fsck 报 {msgid}），"
                                     "git 正常提交写不出这样的树，拒绝读取这个提交",
                                     hint="用 git 正常提交重建这棵树（检出后重新 git add、git commit），不要用 git 底层命令拼树",
                                     details={"file": file, "reason": "malformed-tree", "problem": problem})
                seen.add(name)
                stack[-1] = (path, it, (mode, name), seen)
                if stat.S_ISDIR(mode) and (path is not None or name in SNAPSHOT_DIRS):
                    stack.append((where, iter(entries(oid, where)), None, set()))
        finally:
            p.stdin.close()


@contextlib.contextmanager
def snapshot(repo, commit, inert_links=False):
    """Materialise models/ modules/ vendor/ of `commit` into a temp dir (deleted on exit). Yields (dir, model files
    relative to dir). A commit without modules/ or vendor/ cannot be checked with its own metamodel. inert_links:
    symlinks under models/ lose their target instead of making the data filter refuse the whole commit when one
    leaves it (the read tools; mergecheck and the approval gate keep the refusal, tools.Config.strict_links).
    A refused link is PATH_OUTSIDE_ROOT, details {file, reason: "link-outside-snapshot"} (§3.3), in both modes and
    whether tarfile's own check or the one after it refuses it (a link leaving the snapshot as written, _refuse_loops),
    and so is a link whose way runs into a loop of links written before it (_LinkLoop).
    Two paths of the tree (trees included) with one _fold key (differing only in case or Unicode normalisation, or the
    same name twice) refuse the whole commit before any blob is read or written, in both modes: PARSE_FAILED, details
    {file: the later one in tree order, reason: "path-collision", collidesWith: the earlier one} (§3.3). A file system
    that does not tell them apart (macOS by default) writes both to one place: extraction then fails, or the snapshot
    holds bytes not committed at that path. A path holding a code point the running Python's Unicode data calls
    unassigned (category Cn) is refused the same way, at the first such entry in tree order: PARSE_FAILED, details
    {file, reason: "path-unassigned-code-point", codePoint: "U+XXXX"}, since _fold cannot tell what such a code point
    folds with (Unicode's case pair stability policy: two characters of one version that are no case pair never
    become one later); codePoint is the first such code point of that path. The check does not look at the file system: every platform refuses
    alike under one unicodedata.unidata_version.
    When neither is found, a tree no normal git commit writes (check_tree_shape: an entry named "", "." or "..", or
    holding a "/", or not sorted) refuses the whole commit, still before any blob is read or written, in both modes:
    PARSE_FAILED, details {file, reason: "malformed-tree", problem}; so does a tree git ls-tree -r itself cannot list for
    an empty name under models/ modules/ vendor/ (an empty name of the root tree fails the first ls-tree:
    REF_NOT_FOUND, as before; a tree object not in git's format stays INTERNAL). Before, such an entry could land on
    another path of the snapshot (a committed model file overwritten through a link or a .. step) or crash the
    extraction.
    Every file is the blob's bytes as committed: no checkout or export attribute applies."""
    rc, out, err = git(repo, "ls-tree", "-z", "--name-only", commit, "--", "models", "modules", "vendor")
    if rc != 0:
        raise AisepError("REF_NOT_FOUND", f"读不了提交 {commit} 的树：{err.strip()}", details={"ref": commit})
    present = [p for p in out.split("\0") if p]
    missing = [p for p in ("modules", "vendor") if p not in present]
    if missing:
        raise AisepError("MODULES_NOT_IN_REF", f"提交 {commit[:7]} 里没有 {'、'.join(missing)}/，无法用它自己的元模型检查",
                         details={"commit": commit, "missing": missing})
    rc, out, _ = git(repo, "ls-tree", "-r", "-z", "--name-only", commit, "--", "models/")
    files = sorted(p for p in out.split("\0") if p.endswith(".ttl"))
    rc, out, err = git(repo, "ls-tree", "-r", "-t", "-z", commit, "--", *present, binary=True)
    if rc != 0:
        check_tree_shape(repo, commit)  # git ls-tree dies on an empty name: refused as a malformed tree
        raise AisepError("INTERNAL", f"git ls-tree {commit[:7]} 失败：{err.decode(errors='replace').strip()}")
    entries = []
    for rec in out.split(b"\0"):
        if rec:
            meta, path = rec.split(b"\t", 1)
            entries.append((*meta.decode().split(" "), os.fsdecode(path)))
    seen = {}
    for *_, path in entries:
        new = next((ch for ch in path if unicodedata.category(ch) == "Cn"), None)
        if new is not None:
            cp = f"U+{ord(new):04X}"
            raise AisepError("PARSE_FAILED", f"提交 {commit[:7]} 里 {path} 含字符 {cp}，它在运行时 Python 的 Unicode 数据"
                             f"（{unicodedata.unidata_version}）里未分配，判断不了它会不会与别的路径只差大小写或 Unicode 规范化，"
                             "拒绝读取这个提交",
                             hint=f"把这条路径改名、去掉 {cp} 后再提交；它若是更新版本 Unicode 才分配的字符，"
                             "也可以换用 Unicode 数据里已有它的 Python 运行服务",
                             details={"file": path, "reason": "path-unassigned-code-point", "codePoint": cp})
        key = _fold(path)
        if key in seen:
            earlier = seen[key]
            raise AisepError("PARSE_FAILED", f"提交 {commit[:7]} 里 {path} 与 {earlier} 只差大小写或 Unicode 规范化（或完全同名），"
                             "在不区分这些的文件系统上会落到同一处，拒绝读取这个提交",
                             hint="把其中一条改名或删掉，去掉只差大小写或 Unicode 规范化的路径后再提交",
                             details={"file": path, "reason": "path-collision", "collidesWith": earlier})
        seen[key] = path
    check_tree_shape(repo, commit)
    p = subprocess.run([*GIT, "-C", repo, "cat-file", "--batch"], capture_output=True,
                       input="".join(f"{oid}\n" for _, typ, oid, _ in entries if typ == "blob").encode())
    buf, pos, packed = p.stdout, 0, io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as tar:  # unpacked below, so the extraction filters see every member
        for mode, typ, oid, path in entries:
            info = tarfile.TarInfo(path)
            if typ != "blob":  # a directory, or a gitlink (an empty directory)
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(info)
                continue
            nl = buf.find(b"\n", pos)
            head = buf[pos:nl].split() if nl >= 0 else []
            if len(head) != 3 or head[1] != b"blob":
                raise AisepError("INTERNAL", f"提交 {commit[:7]} 的 {path} 缺对象 {oid}，读不了这个提交"
                                 f"{'：' + p.stderr.decode(errors='replace').strip() if p.stderr else ''}",
                                 hint="补齐本仓库的对象（git fetch）后重试", details={"commit": commit, "file": path, "object": oid})
            data, pos = buf[nl + 1:nl + 1 + int(head[2])], nl + 1 + int(head[2]) + 1
            if mode == "120000":
                info.type, info.linkname = tarfile.SYMTYPE, os.fsdecode(data)
                tar.addfile(info)
            else:
                info.mode, info.size = 0o755 if mode == "100755" else 0o644, len(data)
                tar.addfile(info, io.BytesIO(data))
    if p.returncode or pos != len(buf):  # a damaged object: its content is cut short, or git stopped on it
        raise AisepError("INTERNAL", f"git cat-file 读提交 {commit[:7]} 的文件没有读完整（退出码 {p.returncode}）：{p.stderr.decode(errors='replace').strip()}",
                         hint="本仓库的对象可能已损坏，先跑 git fsck", details={"commit": commit})
    packed.seek(0)
    tmp = tempfile.mkdtemp(prefix="aisep-snap-")
    try:
        with tarfile.open(fileobj=packed) as tar:
            try:
                tar.extractall(tmp, filter=_inert_model_links if inert_links else _refuse_loops)
            except tarfile.FilterError as e:  # refused as before; the answer is a structured error, not INTERNAL
                what = ("指向快照外的链接" if not isinstance(e, _LinkLoop) else
                        "要经过成环的链接才到目标的链接（models/ 里的链接在快照里都指向自己；或排在它前面、指向自己或互相指向的链接）"
                        if inert_links else "要经过成环的链接才到目标的链接（排在它前面、指向自己或互相指向的链接）")
                raise AisepError("PATH_OUTSIDE_ROOT", f"提交 {commit[:7]} 的 {e.tarinfo.name} 是{what}，拒绝读取这个提交",
                                 hint="把这个链接换成普通文件或删掉后再提交",
                                 details={"file": e.tarinfo.name, "reason": "link-outside-snapshot"}) from None
        yield tmp, files
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- worktrees, merge-base, committed blobs (§3.3, §5.8)

def validate_branch_name(repo, name):
    """A branch short name only: no path, no refs/…, no @{-1} (check-ref-format --branch must return it unchanged)."""
    if not isinstance(name, str) or not name or name.startswith(("-", "/", "refs/")) or "\\" in name or "\0" in name:
        raise AisepError("INVALID_ARGUMENT", f"只接受分支短名，收到 {name!r}", details={"rejectedFields": ["worktree"]})
    rc, out, _ = git(repo, "check-ref-format", "--branch", name)
    if rc != 0 or out.strip() != name:
        raise AisepError("INVALID_ARGUMENT", f"{name!r} 不是合法的分支短名", details={"rejectedFields": ["worktree"]})


def worktree_entries(repo):
    rc, out, err = git(repo, "worktree", "list", "--porcelain", "-z")
    if rc != 0:
        raise AisepError("NOT_A_GIT_REPO", f"git worktree list 失败：{err.strip()}")
    entries, cur = [], {}
    for field in out.split("\0"):
        if not field:
            if cur:
                entries.append(cur)
            cur = {}
            continue
        k, _, v = field.partition(" ")
        cur[k] = v
    if cur:
        entries.append(cur)
    return entries


def _common_dir(path):
    rc, out, _ = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return _real(out.strip()) if rc == 0 else None


def locate_worktree(repo, branch, allow_roots=()):
    """The worktree W where refs/heads/<branch> is checked out, found only among Git's own registrations, then checked:
    realpath(W) under an allow-root (else PATH_OUTSIDE_ROOT) and W's common dir == repo's (else WORKTREE_NOT_FOUND)."""
    validate_branch_name(repo, branch)
    want = f"refs/heads/{branch}"
    hits = [e for e in worktree_entries(repo) if e.get("branch") == want]
    if not hits:
        raise AisepError("WORKTREE_NOT_FOUND", f"分支 {branch} 没有检出的工作区",
                         hint="改用 Git 引用模式：head 传分支名字符串", details={"branchExists": _ref_exists(repo, want)})
    w = hits[0]["worktree"]
    if "prunable" in hits[0] or not os.path.isdir(w):
        raise AisepError("WORKTREE_NOT_FOUND", f"分支 {branch} 的工作区目录已不存在",
                         details={"branchExists": True, "prunable": True})
    if allow_roots and not under(w, allow_roots):
        raise AisepError("PATH_OUTSIDE_ROOT", f"分支 {branch} 的工作区不在允许的根目录之下", details={"branch": branch})
    if _common_dir(w) != _common_dir(repo):
        raise AisepError("WORKTREE_NOT_FOUND", f"分支 {branch} 登记的工作区不属于本仓库", details={"branchExists": True})
    return _real(w)


def merge_base(repo, a, b):
    rc, out, _ = git(repo, "merge-base", "--all", a, b)
    found = out.split() if rc == 0 else []
    if not found:
        raise AisepError("NO_MERGE_BASE", f"{a[:7]} 与 {b[:7]} 没有共同祖先")
    if len(found) > 1:
        raise AisepError("AMBIGUOUS_MERGE_BASE", f"有 {len(found)} 个 merge-base（交叉合并），无法确定比较起点",
                         hint="显式传 base", details={"candidates": found})
    return found[0]


def tree_entries(repo, commit, path):
    """{path: (mode, type, sha)} of the entries directly under path in commit, keyed by full path ({} if absent)."""
    rc, out, _ = git(repo, "ls-tree", "-z", commit, "--", path.rstrip("/") + "/")
    res = {}
    for rec in out.split("\0") if rc == 0 else ():
        if rec:
            meta, name = rec.split("\t", 1)
            mode, typ, sha = meta.split()
            res[name] = (mode, typ, sha)
    return res


def commit_files(repo, commit, prefixes=("models/",)):
    """{path: bytes | "symlink" | "not-regular"} of the .ttl blobs under the prefixes in commit, read with one
    cat-file --batch. A link (mode 120000) or gitlink is never followed."""
    meta = {}
    for prefix in prefixes:
        rc, out, err = git(repo, "ls-tree", "-r", "-z", commit, "--", prefix)
        if rc != 0:
            raise AisepError("REF_NOT_FOUND", f"读不了提交 {commit} 的树：{err.strip()}", details={"ref": commit})
        for rec in out.split("\0"):
            if rec:
                m, path = rec.split("\t", 1)
                mode, typ, sha = m.split()
                if path.endswith(".ttl"):
                    meta[path] = (mode, typ, sha)
    files = {p: ("symlink" if mode == "120000" else "not-regular") for p, (mode, typ, _) in meta.items()
             if mode == "120000" or typ != "blob"}
    want = [(p, sha) for p, (mode, typ, sha) in sorted(meta.items()) if p not in files]
    if want:
        p = subprocess.run([*GIT, "-C", repo, "cat-file", "--batch"],
                           input="".join(f"{sha}\n" for _, sha in want).encode(), capture_output=True)
        buf, pos = p.stdout, 0
        for path, _ in want:
            nl = buf.index(b"\n", pos)
            size = int(buf[pos:nl].split()[2])
            files[path] = buf[nl + 1:nl + 1 + size]
            pos = nl + 1 + size + 1
    return files


def index_flags(w):
    """{path: tag} from `ls-files -v` under models/: 'S' = skip-worktree, lowercase = assume-unchanged."""
    rc, out, _ = git(w, "ls-files", "-v", "-z", "--", "models/")
    return {rec[2:]: rec[0] for rec in out.split("\0") if rec} if rc == 0 else {}


def sparse_checkout(w):
    rc, out, _ = git(w, "config", "--bool", "core.sparseCheckout")
    return rc == 0 and out.strip() == "true"


def open_dir(root, reldir):
    """fd of root/reldir opened component by component with O_NOFOLLOW (write side of §3.3's safe open): a symlink at
    any level raises UnsafeFile('symlink'); a missing directory raises FileNotFoundError."""
    names = [p for p in reldir.split("/") if p]
    if any(p in (".", "..") for p in names):  # never step out of root
        raise UnsafeFile("not-normalised")
    dfd = os.open(_real(root), os.O_RDONLY | os.O_DIRECTORY)
    for name in names:
        try:
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dfd)
        except OSError as e:
            if e.errno in (errno.ELOOP, errno.ENOTDIR):
                st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
                os.close(dfd)
                raise UnsafeFile("symlink" if stat.S_ISLNK(st.st_mode) else "not-regular") from None
            os.close(dfd)
            raise
        os.close(dfd)
        dfd = fd
    return dfd

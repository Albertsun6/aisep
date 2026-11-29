"""Run one caller-supplied SPARQL query in a child process that cannot use the network (issue #60, mcp-interface §5.6).

pyoxigraph 0.5.13 really sends HTTP for SERVICE and has no switch to turn that off; recognising SERVICE in the query
text never converged (PR #56). So the guarantee does not look at the text: the query runs in a fresh interpreter that
confines itself before it reads the query, and any network attempt ends that process.

- Linux: a seccomp filter (no privileges needed, inherited by every thread and exec) kills the process with SIGSYS on
  socket / socketpair / io_uring_setup; a syscall from any other ABI is killed too. The child holds no socket: its
  stdin, stdout and stderr are pipes and nothing else is inherited (close_fds).
- macOS: sandbox_init with `(deny network* (with send-signal SIGKILL))`: connect / send / bind on any socket family
  (DNS through mDNSResponder included) is denied and the process is killed.
- Anything else, or a confinement that fails or cannot be confirmed: the child exits before reading the query, and
  the caller gets an error. Never falls back to running the query unconfined.

The module's own SHACL-SPARQL constraints run in the same kind of child, as a batch (run_batch) or as several batches on
a growing store (Session).

This file runs as a script in the child (`python -I querybox.py`): stdlib and pyoxigraph only, no aisep imports.
"""
import json
import os
import signal
import subprocess
import sys
import threading

CONFINE_FAILED = 3  # child exit status: confinement could not be established or confirmed; the query was not read
_KILLED_BY = {"linux": signal.SIGSYS, "darwin": signal.SIGKILL}


class NetworkAttempt(Exception):
    """The query tried to open a network connection; the confinement killed it before anything was sent."""


class Timeout(Exception):
    pass


class Unavailable(Exception):
    """No network-less child could be started on this platform; the query was not run."""


# ---------------------------------------------------------------- child

def _confine_linux():
    import ctypes
    import platform
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))  # SIGSYS would otherwise dump core
    audit, nrs = {"x86_64": (0xC000003E, (41, 53, 425)),  # socket, socketpair, io_uring_setup
                  "aarch64": (0xC00000B7, (198, 199, 425))}[platform.machine()]
    ld_abs, jeq, jge, ret = 0x20, 0x15, 0x35, 0x06
    kill, allow = 0x80000000, 0x7FFF0000  # SECCOMP_RET_KILL_PROCESS, SECCOMP_RET_ALLOW
    prog = [(ld_abs, 0, 0, 4), (jeq, 1, 0, audit), (ret, 0, 0, kill), (ld_abs, 0, 0, 0)]
    if audit == 0xC000003E:
        prog += [(jge, 0, 1, 0x40000000), (ret, 0, 0, kill)]  # x32 ABI numbers
    for nr in nrs:
        prog += [(jeq, 0, 1, nr), (ret, 0, 0, kill)]
    prog.append((ret, 0, 0, allow))

    class Filter(ctypes.Structure):
        _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte), ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint)]

    class Prog(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(Filter))]

    insns = (Filter * len(prog))(*(Filter(*i) for i in prog))
    fprog = Prog(len(prog), insns)
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
    if libc.prctl(38, 1, None, 0, 0):  # PR_SET_NO_NEW_PRIVS
        raise OSError(ctypes.get_errno(), "PR_SET_NO_NEW_PRIVS")
    if libc.prctl(22, 2, ctypes.addressof(fprog), 0, 0):  # PR_SET_SECCOMP, SECCOMP_MODE_FILTER
        raise OSError(ctypes.get_errno(), "PR_SET_SECCOMP")
    if libc.prctl(21, 0, None, 0, 0) != 2:  # PR_GET_SECCOMP
        raise OSError("seccomp filter not in effect")


def _confine_darwin():
    import ctypes
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    lib.sandbox_init.argtypes = [ctypes.c_char_p, ctypes.c_uint64, ctypes.POINTER(ctypes.c_char_p)]
    lib.sandbox_check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    err = ctypes.c_char_p()
    if lib.sandbox_init(b"(version 1)(allow default)(deny network* (with send-signal SIGKILL))", 0, ctypes.byref(err)):
        raise OSError(f"sandbox_init: {err.value!r}")
    if lib.sandbox_check(os.getpid(), b"network-outbound", 0) != 1:
        raise OSError("sandbox not in effect")


def _term(v):
    import pyoxigraph as ox
    if isinstance(v, ox.NamedNode):
        return {"type": "iri", "value": v.value}
    if isinstance(v, ox.BlankNode):
        return {"type": "bnode", "value": v.value}
    t = {"type": "literal", "value": v.value}
    if v.language:
        t["lang"] = v.language
    else:
        t["datatype"] = v.datatype.value
    return t


def run_query(store, sparql, prefixes, limit, subs=None):
    """The §5.6 result dict of one query on `store`. subs: {variable name: {"type": "iri"|"literal", "value"}},
    pre-bound (pyoxigraph substitutions), never spliced into the query text."""
    import pyoxigraph as ox
    subs = {ox.Variable(k): (ox.NamedNode if v["type"] == "iri" else ox.Literal)(v["value"]) for k, v in (subs or {}).items()}
    res = store.query(sparql, prefixes=prefixes, use_default_graph_as_union=True, substitutions=subs)
    if isinstance(res, (ox.QueryBoolean, bool)):
        return {"kind": "ask", "value": bool(res)}
    rows = []
    if isinstance(res, ox.QueryTriples):
        for tr in res:
            if len(rows) == limit:
                return {"kind": "triples", "triples": rows, "truncated": True}
            rows.append([_term(tr.subject), _term(tr.predicate), _term(tr.object)])
        return {"kind": "triples", "triples": rows, "truncated": False}
    names = [v.value for v in res.variables]
    for sol in res:
        if len(rows) == limit:
            return {"kind": "select", "variables": names, "rows": rows, "truncated": True}
        rows.append({n: _term(sol[n]) for n in names if sol[n] is not None})
    return {"kind": "select", "variables": names, "rows": rows, "truncated": False}


def _child():
    try:
        {"linux": _confine_linux, "darwin": _confine_darwin}[sys.platform]()
    except Exception as e:  # noqa: BLE001 — any failure, including an unknown platform or CPU: do not run the query
        sys.stderr.write(f"confinement failed: {e!r}\n")
        sys.exit(CONFINE_FAILED)
    import pyoxigraph as ox
    stdin, store = sys.stdin.buffer, ox.Store()
    while line := stdin.readline():
        head = json.loads(line)
        if "batch" in head:  # one round of a Session: keep the blank node labels, so that a later round's data joins up
            # with an earlier one's and Ctx.shape_hits callers can match bindings against the parent's store
            store.extend(ox.parse(stdin.read(head["bytes"]), format=ox.RdfFormat.N_QUADS))
        else:
            store.load(stdin.read(), format=ox.RdfFormat.N_QUADS)
        try:
            if "batch" in head:  # every query, in order, no row limit
                out = {"result": [run_query(store, q, head["prefixes"], None) for q in head["batch"]]}
            else:
                out = {"result": run_query(store, head["sparql"], head["prefixes"], head["limit"], head.get("subs"))}
        except Exception as e:  # noqa: BLE001 — handed to the parent, which maps it as before
            kind = next((c.__name__ for c in _ERRORS.values() if isinstance(e, c)), "Exception")
            out = {"error": {"type": kind, "message": str(e)}}
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()


# ---------------------------------------------------------------- parent

_ERRORS = {c.__name__: c for c in (SyntaxError, OSError, ValueError, RuntimeError)}


def run(store, sparql, prefixes, limit, timeout_s, subs=None):
    """run_query(store, ...) in a network-less child. Raises NetworkAttempt, Timeout, Unavailable, or the query's own
    SyntaxError / OSError / ValueError / RuntimeError (anything else as Exception)."""
    return _spawn({"sparql": sparql, "prefixes": prefixes, "limit": limit, "subs": subs}, store, timeout_s)


def run_batch(store, queries, prefixes, timeout_s=None):
    """[run_query(store, q, prefixes, no limit) for q in queries] in ONE network-less child (issue #66: the module's
    SHACL-SPARQL constraints of Ctx.shape_hits). Raises like run(); the first failing query fails the whole batch."""
    with Session(timeout_s) as s:
        return s.run(store, queries, prefixes, last=True)


class Session:
    """Rounds of run_batch on one growing store in ONE network-less child: the same fresh interpreter as run(), confined
    before it reads the first round, started by that round. Only ever one store: never shared between contexts. A
    context manager: the child is gone when the block is left, however it is left. done: no further round can be run
    (the last one ran, one failed, or the block was left). timeout_s bounds the child's whole life, None: no bound."""

    def __init__(self, timeout_s=None):
        self.done = False
        self._timeout_s, self._timed_out, self._p, self._timer, self._drain, self._err = timeout_s, False, None, None, None, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def run(self, store, queries, prefixes, added=(), last=False):
        """Like run_batch. The first round sends the whole store, a later one only `added`: every quad added to the
        store since the first (anything else done to it in between is an error). last: the child exits after the round,
        and the result is returned only if it exited normally."""
        import pyoxigraph as ox
        if self.done:
            raise RuntimeError("查询会话已结束")
        try:
            if self._p is None:
                self._start()
                self._store, self._size = store, len(store)
                data = store.dump(format=ox.RdfFormat.N_QUADS)
            elif store is not self._store or len(store) != self._size + len(added):
                raise RuntimeError("查询会话的两轮之间数据有出入")
            else:
                data = ox.serialize(added, format=ox.RdfFormat.N_QUADS)
            p = self._p
            try:
                p.stdin.write(json.dumps({"batch": list(queries), "prefixes": prefixes, "bytes": len(data)}).encode() + b"\n")
                p.stdin.write(data)
                p.stdin.close() if last else p.stdin.flush()
            except BrokenPipeError:
                pass  # the child is gone: its exit status says why
            line = p.stdout.readline()
            if last or not line.endswith(b"\n"):
                p.wait()
                self._drain.join()
                if self._timed_out:
                    raise Timeout()
                _check_exit(p.returncode, b"".join(self._err))
            if not line.endswith(b"\n"):
                raise RuntimeError("查询进程没有给出结果就退出了")
            out = json.loads(line)
            if "error" in out:
                raise _ERRORS.get(out["error"]["type"], Exception)(out["error"]["message"])
        except BaseException:
            self.close()
            raise
        if last:
            self.close()
        return out["result"]

    def _start(self):
        self._p = p = subprocess.Popen(**_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self._drain = threading.Thread(target=lambda: self._err.append(p.stderr.read()), daemon=True)
        self._drain.start()  # a full stderr pipe must not block the child while the parent waits for its answer
        if self._timeout_s is not None:
            self._timer = threading.Timer(self._timeout_s, self._expire, (p,))
            self._timer.daemon = True
            self._timer.start()

    def _expire(self, p):
        self._timed_out = True
        p.kill()

    def close(self):
        self.done = True
        if self._timer:
            self._timer.cancel()
        p, self._p = self._p, None
        if p is None:
            return
        p.kill()  # no-op on a child that has been waited for
        p.wait()
        self._drain.join()
        for f in (p.stdin, p.stdout, p.stderr):
            try:
                f.close()
            except BrokenPipeError:  # unsent input of a child that died
                pass


def _command():
    """Popen arguments of the child; Unavailable on a platform without one."""
    if sys.platform not in _KILLED_BY:
        raise Unavailable(f"平台 {sys.platform} 上没有无网络的查询进程")
    return {"args": [sys.executable, "-I", os.path.abspath(__file__)], "close_fds": True,
            "env": {"PATH": os.environ.get("PATH", "")}}


def _check_exit(returncode, stderr):
    if returncode == -_KILLED_BY[sys.platform]:
        raise NetworkAttempt()
    if returncode == CONFINE_FAILED:
        raise Unavailable(stderr.decode(errors="replace").strip())
    if returncode:
        raise RuntimeError(f"查询进程异常退出（{returncode}）：{stderr.decode(errors='replace').strip()[-500:]}")


def _spawn(head, store, timeout_s):
    command = _command()
    head = json.dumps(head).encode() + b"\n"
    data = head + store.dump(format=__import__("pyoxigraph").RdfFormat.N_QUADS)
    try:
        p = subprocess.run(**command, input=data, capture_output=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        raise Timeout() from None
    _check_exit(p.returncode, p.stderr)
    out = json.loads(p.stdout)
    if "error" in out:
        raise _ERRORS.get(out["error"]["type"], Exception)(out["error"]["message"])
    return out["result"]


if __name__ == "__main__":
    _child()

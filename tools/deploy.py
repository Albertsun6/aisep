"""本机部署与状态命令（docs/lifecycle.md 第 5、8 节）。只部署到本机 127.0.0.1；只认发布关口的批准，不做批准。

  deploy.py deploy   --release IRI    从发布标签的提交取干净检出，新版健康才切换；不健康旧版照旧在线
  deploy.py rollback --release IRI    IRI 是当前版本；退到上一个曾成功部署、仍为已批的旧版本；会丢数据就拒绝
  deploy.py stop     --release IRI    停用当前版本
  deploy.py resume   --release IRI    把停用的（或进程没了的）当前版本起回来
  deploy.py status   [--release IRI]  四问：批了没、测试过没、部署在哪一版、是否与批准一致；另列批准后连线变了什么

批准记录、发布标签与模型从主分支（有 origin/main 就用它）读，先自己 git fetch --tags。前四个命令每次成功或失败写一条
deploy/<UTC 时间>-<环境> 标签，--push 才推送；被拒绝（没开始动）不写。失败、拒绝退出码 1。IRI 可写 <模型>:<本地名>。
"""
import os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if __name__ == "__main__":  # 和 tools/lifecycle.py 一样：只从源码加载 aisep/，检出目录不进 sys.path
    pyrun = sys.modules["pyrun"] = type(sys)("pyrun")
    pyrun.__file__ = os.path.join(ROOT, "tools", "pyrun.py")
    with open(pyrun.__file__, encoding="utf-8") as _f:
        exec(compile(_f.read(), pyrun.__file__, "exec"), pyrun.__dict__)

import argparse, contextlib, contextvars, errno, fcntl, http.client, json, re, shutil, signal, socket, subprocess, tempfile, time  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

from aisep import core, gitio, mergecheck as mc  # noqa: E402
from aisep.errors import AisepError  # noqa: E402

lifecycle = type(sys)("lifecycle")  # 同目录的 lifecycle.py，也只从源码加载
lifecycle.__file__ = os.path.join(ROOT, "tools", "lifecycle.py")
with open(lifecycle.__file__, encoding="utf-8") as _f:
    exec(compile(_f.read(), lifecycle.__file__, "exec"), lifecycle.__dict__)

PURL_PRED, DEPLOYABLE = core.AISEP + "packageUrl", core.AISEP + "Deployable"
# 读的时候带时区偏移的也认，按解析后的瞬间排序；写只写 Z（lifecycle.DEPLOY_TAG）
TAG_READ = re.compile(r"deploy/([0-9]{8}T[0-9]{6}(?:Z|[+-][0-9]{4}))-([a-z][a-z0-9-]*)")
SUBPATH = re.compile(r"(?:[A-Za-z0-9_-]+/)*[A-Za-z_][A-Za-z0-9_]*")  # 最后一段就是 <名>.py 的名
DATA_DIR = re.compile(r"[a-z0-9][a-z0-9-]*")


class Refused(Exception):
    """没开始动就拒绝；不写部署记录。"""


# ---------------------------------------------------------------- 批准

def _rev(repo, spec):
    rc, out, _ = gitio.git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", spec)
    return out.strip() if rc == 0 else None


def grant(repo, main, sides, tags, rec, release):
    """一条发布批准记录落到的部署内容；落不下来就拒绝。"""
    r = rec["evidence"] or ""
    if r not in tags:
        raise Refused(f"没有发布标签指向被批的提交 {r[:7]}")
    if not mc._is_ancestor(repo, r, main):
        raise Refused(f"被批的提交 {r[:7]} 不在主分支上")
    if r not in sides:
        sides[r] = mc._side(repo, r)
    m = lifecycle.PURL.fullmatch(mc._literal(sides[r], release, PURL_PRED) or "")
    if not m or not mc._has_type(sides[r], release, DEPLOYABLE):
        raise Refused(f"被批的提交 {r[:7]} 里没有这个发布单元，或它的包地址没有提交与应用目录")
    commit, sub = m.groups()
    if not _rev(repo, f"{commit}^{{commit}}") or not mc._is_ancestor(repo, commit, r):
        raise Refused(f"提交与包地址不符：包地址的提交 {commit[:7]} 不在被批的提交 {r[:7]} 的历史里")
    content = _rev(repo, f"{commit}:{sub}")
    if not content or content != _rev(repo, f"{r}:{sub}"):
        raise Refused(f"提交与包地址不符：{sub} 在被批的提交 {r[:7]} 与包地址的提交 {commit[:7]} 里不是同一份内容")
    return {"release": release, "time": rec["time"], "r": r, "tag": tags[r], "commit": commit, "sub": sub,
            "app": m.group().replace(f"@{commit}", "")}


def approvals(repo, main):
    """{发布单元: {"grants": [曾经的每次有效批准], "log": [(时间, 那条记录的有效批准或 None)], "approved": 最新记录是不是批准, "now": 现在有效的批准或 None, "why": 没有的原因}}。只看 GateRelease
    记录，且记录要逐个列出这个发布单元；最新的一条说了算（时间相同又有不是批准的，按没批）。"""
    sides, tags, recs, out = {main: mc._side(repo, main)}, {}, {}, {}
    for line in lifecycle._git(repo, "for-each-ref", "--format=%(refname:strip=2) %(objectname) %(*objectname)",
                               "refs/tags/release/").splitlines():
        name, *shas = line.split()
        tags[shas[-1]] = name
    for iri in sides[main].sig:
        rec = mc._record(sides[main], iri) if mc._has_type(sides[main], iri, mc.RECORD) else {"gate": None}
        if rec["gate"] == mc.GATE_RELEASE:
            for x in rec["approves"]:
                recs.setdefault(x, []).append(rec)
    for release, rs in recs.items():
        info = out[release] = {"grants": [], "log": [], "approved": False, "now": None, "why": None}
        if any(r["time"] is None for r in rs):
            info["why"] = "有一条记录没有合法的时间"
            continue
        newest = max(r["time"] for r in rs)
        for r in rs:
            approved = r["decision"] == mc.APPROVED and len(mc._named(sides[main], r["iri"], mc.DECISION)) == 1
            if approved:
                try:
                    g = grant(repo, main, sides, tags, r, release)
                    info["grants"].append(g)
                except Refused as e:
                    g, why = None, str(e)
            else:
                g, why = None, f"最新的发布关口记录不是批准（{core.short(r['iri'])}）"
            info["log"].append((r["time"], g))
            if r["time"] == newest and info["why"] is None:
                info["now"], info["why"], info["approved"] = g, None if g else why, approved
        if info["why"]:
            info["now"] = None
    return out


def granted_at(info, when, commit):
    """when 那一刻最新的发布关口记录（同刻的全部）都是这个提交的有效批准。"""
    past = [(t, g) for t, g in info["log"] if t <= when]
    return bool(past) and all(g and g["commit"] == commit for t, g in past if t == max(x for x, _ in past))


# ---------------------------------------------------------------- 部署记录

def deploy_records(repo, env, infos):
    """(按瞬间排序的可信记录, [(标签, 不作数的原因)])。可信：格式对，打标签时那个版本的那个提交已被发布关口批过；
    成功的 deploy、rollback、resume 还要当时没被驳回（停用与失败不要求）。"""
    good, bad = [], []
    for name in lifecycle._git(repo, "for-each-ref", "--format=%(refname:strip=2)", "refs/tags/deploy/").split():
        kind, inner, commit, message = lifecycle._git(repo, "for-each-ref", "--format=%(objecttype)%0a%(tag)%0a%(*objectname)%0a%(contents)",
                                                      f"refs/tags/{name}").split("\n", 3)
        m, line = TAG_READ.fullmatch(name), lifecycle.DEPLOY_LINE.fullmatch(message.strip())
        if m and m.group(2) != env:
            continue
        try:
            when = datetime.strptime(m.group(1), "%Y%m%dT%H%M%S%z") if m else None
        except ValueError:
            when = None
        if not when or kind != "tag" or inner != name or not line or line["commit"] != commit:
            bad.append((name, "格式不对，或说明里的提交不是标签指的提交，或标签换过名"))
            continue
        info = infos.get(line["release"], {"grants": [], "log": []})
        g = next((g for g in info["grants"] if g["commit"] == commit and g["time"] <= when), None)
        if not g:
            bad.append((name, "指向的版本与提交当时没被发布关口批过"))
        elif line["action"] != "disable" and line["result"] == "ok" and not granted_at(info, when, commit):
            bad.append((name, "当时最新的发布关口记录不是这个提交的批准"))
        elif when > datetime.now(timezone.utc) + mc.FUTURE_SLACK:
            bad.append((name, "时间在将来"))
        else:
            good.append({"when": when, "name": name, "app": g["app"], **line.groupdict()})
    return sorted(good, key=lambda r: (r["when"], r["name"])), bad


def current(records, app):
    """记录上的当前版本 {"release", "commit", "online", "name"}；没成功部署过是 None。"""
    cur = None
    for r in records:
        if r["app"] != app or r["result"] != "ok":
            continue
        if r["action"] in ("deploy", "rollback"):
            cur = {"release": r["release"], "commit": r["commit"], "online": True, "name": r["name"]}
        elif cur and r["release"] == cur["release"]:
            cur = {**cur, "online": r["action"] == "resume", "name": r["name"]}
    return cur


def write_record(repo, env, action, ok, g, push):
    """打一条部署标签（打标人缺省为中性身份，设了 GIT_COMMITTER_* 时以它为准），push 时推到 origin；同名被拒就报错。"""
    for _ in range(5):
        name = f"deploy/{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{env}"
        rc, _, err = gitio.git(repo, "-c", "user.name=aisep-deploy", "-c", "user.email=deploy@aisep.invalid", "-c", "tag.gpgSign=false",
                               "tag", "-a", "-m", f"action={action} result={'ok' if ok else 'fail'} release={g['release']} commit={g['commit']}",
                               name, g["commit"])
        if rc == 0:
            break
        if not _rev(repo, f"refs/tags/{name}"):
            raise AisepError("INTERNAL", f"部署记录没写成（{action} {'ok' if ok else 'fail'}）：{err.strip()}")
        time.sleep(1)
    else:
        raise AisepError("INTERNAL", f"部署记录没写成：{name} 一直重名")
    print(f"部署记录：{name}")
    if push:
        rc, _, err = gitio.git(repo, "push", "-q", "origin", f"refs/tags/{name}")
        if rc:
            raise AisepError("INTERNAL", f"部署记录已写在本地，没推上去：{err.strip()}")


# ---------------------------------------------------------------- 进程

def identity(pid):
    """(启动时间, 命令行)；不在或已是僵尸返回 (None, "")。Linux 读 /proc（ps 的秒会跳动），别处用 ps（只精确到秒，所以另看命令行）。"""
    try:
        if os.path.isdir("/proc/self"):
            with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
                fields = f.read().rsplit(")", 1)[1].split()
            with open(f"/proc/{pid}/cmdline", encoding="utf-8", errors="replace") as f:
                command = f.read().rstrip("\0").replace("\0", " ")
            return (None, "") if fields[0] == "Z" else (fields[19], command)
    except OSError:
        return None, ""
    out = subprocess.run(["ps", "-ww", "-o", "stat=", "-o", "lstart=", "-o", "command=", "-p", str(pid)], capture_output=True, text=True,
                         env={**os.environ, "LC_ALL": "C", "TZ": "UTC"}).stdout.split()
    return (None, "") if len(out) < 7 or out[0].startswith("Z") else (" ".join(out[1:6]), " ".join(out[6:]))


def get(port, path):
    """127.0.0.1:port 上 path 的 JSON；没人听、不是 200、不是 JSON 都返回 None。"""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        c.request("GET", path)
        r = c.getresponse()
        body = json.loads(r.read())
        return body if r.status == 200 and isinstance(body, dict) else None
    except (OSError, http.client.HTTPException, ValueError):
        return None
    finally:
        c.close()


def listening(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def held(port):
    """端口还被某个套接字占着：带 SO_REUSEADDR 试绑应用用的 127.0.0.1:<端口>，EADDRINUSE 就算占着。
    不发连接，反复查也不会塞满占用者的接入队列（listening 每次都留一个连接，对方不 accept 时队列满了就连不上、误判为放出来）；
    SO_REUSEADDR 让只剩 TIME_WAIT 连接的端口不算占着。"""
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
        except OSError as e:
            return e.errno == errno.EADDRINUSE  # 别的错（如没权限绑低端口）不算占着，交给调用方随后的 listening 判断
        return False


def unhealthy(port, commit, timeout, proc):
    """等到 /health 是 ok 且 /version 的提交等于被批的；等不到返回原因。"""
    deadline, why = time.monotonic() + timeout, "没有回应"
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return f"进程退出了（退出码 {proc.returncode}）"
        health, version = get(port, "/health"), get(port, "/version")
        if version and version.get("commit") != commit:
            return f"/version 的提交 {str(version.get('commit'))[:7]} 不是被批的 {commit[:7]}"
        if version and health and health.get("status") == "ok":
            return None if proc.poll() is None else "进程退出了"
        why = "/health 不是 ok" if version else why
        time.sleep(0.1)
    return f"{timeout:g} 秒内不健康：{why}"


class Site:
    """一个应用在一个环境里的本机状态：run.json（自己起的进程）、releases/（应用代码）、data/。放用户缓存目录。"""

    def __init__(self, state, env, app):
        self.dir = os.path.join(state, f"{env}-{re.sub(r'[^A-Za-z0-9.]+', '-', app)}")
        self.run_file = os.path.join(self.dir, "run.json")

    @contextlib.contextmanager
    def lock(self):
        os.makedirs(os.path.join(self.dir, "releases"), exist_ok=True)
        with open(os.path.join(self.dir, "lock"), "w") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise Refused("另一个部署命令正在跑") from None
            yield

    def recorded(self):
        try:
            with open(self.run_file, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None
        except ValueError:
            raise AisepError("INTERNAL", f"{self.run_file} 读不懂，可能是写到一半被打断；查清端口上的进程、停掉它再删这个文件") from None

    def port(self):
        """上次在哪个端口起成的（停用后也记得）。"""
        try:
            with open(os.path.join(self.dir, "port"), encoding="utf-8") as f:
                return int(f.read())
        except (OSError, ValueError):
            return None

    def write(self, name, text):
        tmp = os.path.join(self.dir, name + ".new")  # 先写完再换上：读的人看不到一半，被打断也留着原来的
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, os.path.join(self.dir, name))

    def running(self):
        """run.json 里的进程还是当初起的那个就返回它。"""
        run = self.recorded()
        start, command = identity(run["pid"]) if run else (None, "")
        return run if start and start == run["start"] and command.endswith(f"{os.path.basename(run['sub'])}.py --port {run['port']}") else None

    def spawn(self, path, g, port, data):
        name = os.path.basename(g["sub"])
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GIT_"))}
        env |= {f"{name.upper()}_COMMIT": g["commit"], f"{name.upper()}_DATA": data}
        with open(os.path.join(self.dir, "app.log"), "ab") as log:
            return subprocess.Popen([sys.executable, "-B", f"{name}.py", "--port", str(port)], cwd=path, env=env, start_new_session=True,
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=log)

    def launch(self, path, g, port, timeout):
        """在正式端口起 path 里的版本；不健康就停掉并返回原因。"""
        data = os.path.join(self.dir, "data", g["dataDir"] or "none")
        os.makedirs(data, exist_ok=True)
        proc = self.spawn(path, g, port, data)
        try:
            self.write("run.json", json.dumps({**{k: g[k] for k in ("release", "commit", "sub", "dataDir")}, "pid": proc.pid,
                                               "start": identity(proc.pid)[0], "port": port, "path": path}))
            why = unhealthy(port, g["commit"], timeout, proc)
            if not why:
                self.write("port", str(port))
        except BaseException as e:  # 含 Ctrl-C：不留没人管的进程
            why = f"被打断（{type(e).__name__}）"
        if why:
            proc.kill()
            proc.wait()
            with contextlib.suppress(FileNotFoundError):
                os.remove(self.run_file)
        return why

    def stop(self, run):
        """按 PID 停自己起的进程，每次发信号前核对启动时间；停不掉报错。
        进程看着已不在后，再等它的端口放出来（最多约 3 秒，用不发连接的 held 查）：Linux 上进程退出途中先放内存、后关文件，这时 /proc 里命令行已读空，
        监听口却还开着。等不到就照常返回，由调用方按「端口有别的进程在用」处理。"""
        for sig in (signal.SIGTERM, signal.SIGKILL):
            if self.running():
                os.kill(run["pid"], sig)
            for _ in range(50):
                if not self.running():
                    os.remove(self.run_file)
                    for _ in range(30):
                        if not held(run["port"]):
                            break
                        time.sleep(0.1)
                    return
                time.sleep(0.1)
        raise AisepError("INTERNAL", f"进程 {run['pid']} 停不掉")

    def switch(self, repo, g, port, timeout):
        """临时端口起新版，健康才停旧版并在正式端口起新版；正式端口没起好就把旧版起回来。返回没切成的原因。"""
        old = self.running()
        if listening(port) and not (old and old["port"] == port):
            raise Refused(f"端口 {port} 有别的进程在用，不是我起的，不动它")
        path = os.path.join(tempfile.mkdtemp(dir=os.path.join(self.dir, "releases")), os.path.basename(g["sub"]))
        with lifecycle.clean_checkout(repo, g["r"]) as top:
            shutil.copytree(os.path.join(top, g["sub"]), path, symlinks=True)
        with tempfile.TemporaryDirectory() as data, socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            trial = s.getsockname()[1]
            s.close()
            proc = self.spawn(path, g, trial, data)
            try:
                why = unhealthy(trial, g["commit"], timeout, proc)
            finally:
                proc.kill()
                proc.wait()
        if not why:
            stopping = False
            try:
                if old:
                    stopping = True
                    self.stop(old)
                why = self.launch(path, g, port, timeout)
            except BaseException as e:  # 含 Ctrl-C：旧版可能已停，要起回来
                why = f"没切成（{type(e).__name__}：{getattr(e, 'message', e)}）"
                if stopping:  # 旧版可能正在退：等它退完再起回来
                    with contextlib.suppress(AisepError, OSError):
                        self.stop(old)
            now = self.running()
            if why and old and not now:
                try:
                    again = self.launch(old["path"], old, old["port"], timeout)
                except OSError as e:
                    again = str(e)
                why += "；旧版" + (f"也没起回来，现场没有在跑的版本：{again}" if again else "已起回来")
            elif why and old and now["pid"] == old["pid"]:
                why += "；旧版照旧在线"
            elif why and old:
                why += "；在跑的不是旧版，先 stop 再 resume"
        elif old:
            why += "；旧版照旧在线"
        keep = os.path.basename(os.path.dirname(path))
        for d in os.listdir(os.path.join(self.dir, "releases")):
            if (d == keep) == bool(why):  # 成功只留新版，失败只删新版
                shutil.rmtree(os.path.join(self.dir, "releases", d), ignore_errors=True)
        return why


# ---------------------------------------------------------------- 命令

def manifest(repo, g):
    """应用目录里可选的 deploy.json：{"dataDir": 数据目录名, "reads": [还能读的数据目录名]}。没有就是不存数据。"""
    rc, out, _ = gitio.git(repo, "show", f"{g['commit']}:{g['sub']}/deploy.json")
    try:
        d = json.loads(out) if rc == 0 else {}
        own, reads = d.get("dataDir"), d.get("reads", [])
        if not (own is None or DATA_DIR.fullmatch(own)) or not isinstance(reads, list):
            raise ValueError
    except (ValueError, AttributeError, TypeError):
        raise Refused("deploy.json 读不懂") from None
    return own, {own or "none", *reads}


def unreadable(site, reads):
    """非空、而目标版本没声明能读的数据目录。"""
    top = os.path.join(site.dir, "data")
    return sorted(d for d in (os.listdir(top) if os.path.isdir(top) else ()) if os.path.isdir(os.path.join(top, d)) and os.listdir(os.path.join(top, d)) and d not in reads)


def operate(a, repo, main):
    infos = approvals(repo, main)
    if a.release not in infos:  # 短名：先装载主分支的模型，core.short 才认得它登记的根；写全称的不依赖模型能不能装载
        with lifecycle.clean_checkout(repo, main) as top:
            lifecycle.load(top)
    release = next((x for x in infos if a.release in (x, core.short(x))), a.release)
    info = infos.get(release) or {"grants": [], "now": None, "why": "没有列了它的发布关口记录"}
    g = info["now"]
    if a.cmd in ("deploy", "resume") and not g:
        raise Refused(f"{core.short(release)} 未批，不能{'部署' if a.cmd == 'deploy' else '恢复'}：{info['why']}")
    if not info["grants"]:
        raise Refused(f"{core.short(release)} 从没被发布关口批过")
    app = (g or info["grants"][-1])["app"]
    site = Site(a.state, a.env, app)
    with site.lock():
        records, _ = deploy_records(repo, a.env, infos)
        cur, run, raw = current(records, app), site.running(), site.recorded()
        port = a.port or (raw or {}).get("port") or site.port() or 8780
        approved = {x: i["now"] for x, i in infos.items() if i["now"] and i["now"]["app"] == app}
        if a.cmd != "deploy" and (not cur or cur["release"] != release) and not (a.cmd == "stop" and run and run["release"] == release):
            raise Refused(f"{core.short(release)} 不是当前版本，当前是 {core.short(cur['release']) if cur else '（没有部署记录）'}")
        why = None
        if a.cmd == "deploy":
            newer = [x for x, n in approved.items() if n["time"] > g["time"]]
            if newer:
                raise Refused(f"发布关口最新批准的是 {core.short(max(newer, key=lambda x: approved[x]['time']))}，不是它；退到旧版用 rollback")
        elif a.cmd == "resume":
            if run:
                raise Refused(f"{core.short(run['release'])} 已在跑")
            if cur["commit"] != g["commit"]:
                raise Refused("当前版本的提交不是被批的")
        elif a.cmd == "rollback":
            before = max(n["time"] for n in info["grants"])
            seen = [r["release"] for r in reversed(records) if r["app"] == app and r["result"] == "ok" and r["release"] in approved
                    and r["action"] in ("deploy", "rollback") and r["commit"] == approved[r["release"]]["commit"]]
            g = next((approved[x] for x in seen if x != release and approved[x]["time"] < before), None)
            if not g:
                raise Refused("没有曾成功部署、仍为已批的旧版本可退")
        else:
            g = {"release": release, "commit": run["commit"] if run and run["release"] == release else cur["commit"]}
            if run and run["release"] != release:
                raise Refused(f"在跑的是 {core.short(run['release'])}，不是它")
            if not raw and not cur["online"]:
                raise Refused("已经停用了")
        if a.cmd != "stop":
            if not SUBPATH.fullmatch(g["sub"]):
                raise Refused(f"应用目录 {g['sub']} 不能部署：须是 <目录>/<名>，里面有 <名>.py")
            g["dataDir"], reads = manifest(repo, g)
            lost = unreadable(site, reads) if a.cmd in ("deploy", "rollback") else []
            if lost:
                raise Refused(f"会丢数据（{core.short(g['release'])} 没声明能读 {'、'.join(lost)}），不换；只停用（stop）并叫人")
        try:
            if a.cmd != "stop":
                why = site.switch(repo, g, port, a.timeout)
            elif run:
                site.stop(run)
            elif raw:
                print(f"登记的进程 {raw['pid']} 已不在，或已是别的进程，不动它")
                os.remove(site.run_file)
            own = (raw or {}).get("port") or site.port()  # 只看自己用过的端口，不看 --port
            if a.cmd == "stop" and not own:
                why = "没有自己的进程登记也没有端口记录，停没停核不到"
            elif a.cmd == "stop" and listening(own):
                why = f"端口 {own} 还有别的进程在用，不是我起的，不动它"
        except (AisepError, OSError) as e:
            why = getattr(e, "message", str(e))
        print(f"[失败] {why}" if why else f"{core.short(g['release'])} 提交 {g['commit']}" +
              (" 已停用" if a.cmd == "stop" else f" 在线 http://127.0.0.1:{port}"))
        write_record(repo, a.env, "disable" if a.cmd == "stop" else a.cmd, not why, g, a.push)
    print(f"SUMMARY {a.cmd} release={g['release']} result={'FAIL' if why else 'PASS'}")
    return 1 if why else 0


def links(side, release):
    """从发布单元沿连线（加上访问与验证的反向）走得到的关系 {关系 IRI: (类型, 源, 目标)}。"""
    rels = {x: (",".join(side.types(x)), side.endpoint(x, mc.SOURCE), side.endpoint(x, mc.TARGET))
            for x in side.sig if side.kind(x) == "relationship"}
    back = (core.NS["am4"] + "Access", core.AISEP + "Verification")
    seen, grown = {release}, True
    while grown:
        found = {t if s in seen else s for typ, s, t in rels.values() if s in seen or (t in seen and typ.endswith(back))}
        grown = bool(found - seen)
        seen |= found
    return {x: v for x, v in rels.items() if v[1] in seen}


def approved_side(repo, ctx, r, release):
    """(发布缺口数, 主链) 按被批的提交 r 的模型算，不受主分支上后来改的需求影响；批后另补的测试结果（只增不改）从主分支取来一起算。"""
    with lifecycle.clean_checkout(repo, r) as top:
        then = contextvars.copy_context().run(lifecycle.load, top)  # 另开上下文：core.short 照旧按主分支的根显示
    for (x,) in ctx.rows("SELECT DISTINCT ?x WHERE { ?x aisep:resultOf ?tc }"):
        then.store.extend(ctx.store.quads_for_pattern(core.ox.NamedNode(x), None, None, None))
    label = lambda x: next((v for (v,) in then.rows(f"SELECT ?v WHERE {{ <{x}> skos:prefLabel ?v }} ORDER BY lang(?v) ?v")), "")
    return len(lifecycle.query(then, "release-gaps.rq", release)), \
        [f"{core.short(q)} {label(q)} → {core.short(c)} {label(c)}" for _, _, q, c in lifecycle.query(then, "release-to-capability.rq", release)]


def status(a, repo, main):
    infos = approvals(repo, main)
    records, bad = deploy_records(repo, a.env, infos)
    on_main = mc._side(repo, main)  # 连线也和主分支比，不看 --repo 那份检出的 HEAD
    with lifecycle.clean_checkout(repo, main) as top:
        ctx = lifecycle.load(top)
    units = [x for (x,) in ctx.rows("SELECT DISTINCT ?x WHERE { ?x a/rdfs:subClassOf* aisep:Deployable ; aisep:packageUrl ?p }")]
    gaps = lifecycle.query(ctx, "release-gaps.rq")
    chosen = sorted({*units, *infos}) if a.release is None else [x for x in {*units, *infos} if a.release in (x, core.short(x))]
    if a.release and not chosen:
        raise Refused(f"模型和发布关口记录里都没有 {a.release}")
    chosen = [x for x in chosen if a.release or x in units or infos[x]["grants"]]
    agreed = 0
    for x in chosen:
        info = infos.get(x) or {"grants": [], "now": None, "why": "没有列了它的发布关口记录"}
        g = info["now"]
        if g:
            n, chain = approved_side(repo, ctx, g["r"], x)
        else:
            n, chain = sum(1 for r in gaps if r[0] == x), None
        print(f"\n{core.short(x)}")
        print(f"  1 批了没：{f'是，提交 {g['commit']}（{g['tag']}）' if g else ('记录已批，但不能用：' if info.get('approved') else '否：') + info['why']}")
        print(f"  2 测试过没：{'否：主分支模型里没有它' if not g and x not in units else f'否：{n} 个发布缺口' if n else '是，没有发布缺口（读记录，没现跑）'}"
              + (f"，按被批的提交 {g['r'][:7]}" if g else ""))
        for c in chain or ():
            print(f"    主链（被批的提交 {g['r'][:7]}）：{c}")
        app = (g or (info["grants"] or [{"app": None}])[-1])["app"]
        cur, last = current(records, app), [r for r in records if r["release"] == x][-1:]
        mine = cur and cur["release"] == x
        where = "没有作数的部署记录" if not cur else f"不在线，当前是 {core.short(cur['release'])}（{cur['name']}）" if not mine else \
            f"{'已上线' if cur['online'] else '已停用'}，提交 {cur['commit']}（{cur['name']}）"
        print(f"  3 部署在哪一版：{where}" + (f"；它最近一条是 {last[0]['action']} {last[0]['result']}（{last[0]['name']}）" if last else ""))
        if not (mine and cur["online"]):
            print("  4 是否与批准一致：不适用，它不在线")
        else:
            run = Site(a.state, a.env, app).running()
            live = run and get(run["port"], "/version") or {}
            why = [w for w, hit in ((f"已不是已批：{info['why']}", not g), ("记录的提交不是被批的", g and cur["commit"] != g["commit"]),
                                    ("本机没有我起的进程，核不到现场", not run),
                                    ("现场的提交不是被批的", run and live.get("commit") != (g or cur)["commit"]),
                                    ("/health 不是 ok", run and (get(run["port"], "/health") or {}).get("status") != "ok")) if hit]
            agreed += not why
            print(f"  4 是否与批准一致：{'否：' + '；'.join(why) if why else f'是，现场 http://127.0.0.1:{run['port']} 的提交等于被批的'}")
        if g:
            then, now = links(mc._side(repo, g["r"]), x), links(on_main, x)
            show = lambda v: f"{core.short(v[0])} {core.short(v[1])} → {core.short(v[2])}"
            for rel in sorted(then.keys() | now.keys()):
                if then.get(rel) != now.get(rel):
                    print(f"  [批准后连线变了] {core.short(rel)}：{show(then[rel]) if rel in then else '（没有）'} ⇒ {show(now[rel]) if rel in now else '（没有）'}")
    for name, why in bad:
        print(f"[不作数的部署标签] {name}：{why}")
    print(f"\nSUMMARY status releases={len(chosen)} agreed={agreed} ignored-tags={len(bad)} main={main[:7]}")
    return 0


def main(argv=None):
    cache = os.path.expanduser("~/Library/Caches") if sys.platform == "darwin" else os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    ap = argparse.ArgumentParser(prog="tools/deploy.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=ROOT)
    ap.add_argument("--state", default=os.path.join(cache, "aisep-deploy"), help="本机状态目录，缺省在用户缓存目录")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("deploy", "rollback", "stop", "resume", "status"):
        p = sub.add_parser(cmd)
        p.add_argument("--release", required=cmd != "status")
        p.add_argument("--env", default="local", choices=["local"])
        if cmd != "status":
            p.add_argument("--push", action="store_true", help="把部署标签推到 origin")
            p.add_argument("--port", type=int, help="缺省沿用上次的，第一次是 8780")
            p.add_argument("--timeout", type=float, default=15, help="健康检查最多等几秒")
    a = ap.parse_args(argv)
    repo = gitio.locate_repo(a.repo)
    _, tip = gitio.resolve_main(repo)
    try:
        return (status if a.cmd == "status" else operate)(a, repo, tip)
    except Refused as e:
        print(f"[拒绝] {e}\nSUMMARY {a.cmd} result=REFUSED")
        return 1


if __name__ == "__main__":
    try:
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # 和 Ctrl-C 一样收拾：停试跑进程、起回旧版
        sys.exit(main())
    except AisepError as e:
        sys.exit(f"{e.code}：{e.message}")

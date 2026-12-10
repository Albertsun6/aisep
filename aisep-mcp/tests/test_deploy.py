"""部署与状态命令 tools/deploy.py（docs/lifecycle.md 第 8 节）的正反例：临时仓库、裸 origin、样例批准记录，真起 apps/quote。
反例：名字以 _bad 结尾的，加主线里健康失败的 1.1。"""
import http.server, importlib.util, json, os, re, signal, socket, subprocess, sys, threading
from datetime import datetime, timedelta, timezone

import pytest

from conftest import ROOT, git
from fixtures.topology import M, Topo
from test_lifecycle import BASE, DIRECT, fixture_model, quote_copy

_spec = importlib.util.spec_from_file_location("deploy", os.path.join(ROOT, "tools", "deploy.py"))
deploy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(deploy)

R = [f"{BASE}r{i}" for i in range(4)]
APP = "apps/quote/quote.py"
SICK = ('self.reply(200, {"status": "ok"})', 'self.reply(200, {"status": "bad"})')
DAY0 = (datetime.now(timezone.utc) - timedelta(days=2)).replace(hour=9, minute=0, second=0, microsecond=0)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Shop:
    """main 上有 apps/quote 的仓库；release() 加一个版本并（缺省）由样例人员批准、打发布标签。"""

    def __init__(self, t):
        self.t, self.commits, self.evidences, self.state, self.port, self.pids = t, [], [], str(t.tmp / "state"), free_port(), []
        quote_copy(t.root / "apps" / "quote")

    def edit(self, old, new):
        src = self.t.read(APP)
        assert old in src
        self.t.write(APP, src.replace(old, new))

    def release(self, *edits, approve=True, files=(), late=()):
        """改应用、提交，再提交模型（包地址指前一个提交），批准打标签。late：在模型那次提交里才改的。返回被批的提交。"""
        n = len(self.commits)
        self.t.write("apps/quote/RELEASE", f"{n}\n")
        for e in edits:
            self.edit(*e)
        for name, text in files:
            self.t.write(f"apps/quote/{name}", text)
        self.commits.append(self.t.commit_all(f"app {n}"))
        for e in late:
            self.edit(*e)
        text = fixture_model({f"v{i}": (f"pkg:github/example/repo@{c}#apps/quote", DIRECT) for i, c in enumerate(self.commits)})
        for i, c in enumerate(self.commits):
            text = re.sub(rf'(:tr{i} a [^\n]*testedCommit ")[0-9a-f]+', rf"\g<1>{c}", text)
        self.t.write("models/fx/m.ttl", text)
        r = self.t.commit_all(f"model {n}")
        self.evidences.append(r)
        if approve:
            self.decide(n, r)
        self.t.push("main")
        return r

    def evidence(self, n):
        return self.evidences[n]

    def decide(self, n, evidence, decision="Approved", gate="GateRelease", what=None, minute=0, now=False):
        at = datetime.now(timezone.utc) + timedelta(seconds=1) if now else DAY0 + timedelta(hours=n, minutes=minute)
        self.t.approve(gate, [f"<{what or R[n]}>"], evidence, at=at.strftime("%Y-%m-%dT%H:%M:%SZ"), decision=decision)
        if decision == "Approved" and gate == "GateRelease":
            self.t.tag(f"release/{at:%Y%m%d}-{evidence[:7]}", evidence)
        self.t.push("main")

    def run(self, cmd, n=None, *args, repo=None, timeout="30"):
        extra = [] if n is None else ["--release", R[n]]
        if cmd not in ("status",):
            extra += ["--port", str(self.port), "--timeout", timeout]
        p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "deploy.py"), "--repo", str(repo or self.t.root), "--state", self.state,
                            cmd, *extra, *args], capture_output=True, text=True)
        self.pids += [r["pid"] for r in [self.run_json()] if r]
        assert "Traceback" not in p.stderr, p.stderr
        return p

    def ok(self, *a, **kw):
        p = self.run(*a, **kw)
        assert p.returncode == 0, p.stdout + p.stderr
        return p.stdout

    def no(self, *a, **kw):
        p = self.run(*a, **kw)
        assert p.returncode == 1, p.stdout + p.stderr
        return p.stdout + p.stderr

    def site(self):
        return deploy.Site(self.state, "local", "pkg:github/example/repo#apps/quote")

    def run_json(self):
        return self.site().recorded()

    def live(self):
        return (deploy.get(self.port, "/version") or {}).get("commit")

    def tags(self):
        return [self.t.git("for-each-ref", "--format=%(contents:subject)", f"refs/tags/{n}").split(" release=")[0]
                for n in self.t.git("tag", "-l", "deploy/*").split()]

    def stamp(self, what, commit, n, name):
        self.t.git("tag", "-a", "-m", f"action={what} release={R[n]} commit={commit}", name, commit)


@pytest.fixture
def shop(template, tmp_path):
    s = Shop(Topo(template, tmp_path))
    yield s
    for pid in set(s.pids):  # 只杀真是在这个测试的状态目录里跑的
        cmd = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
        if f"quote.py --port {s.port}" in cmd:
            os.kill(pid, signal.SIGKILL)


def test_main_line(shop, tmp_path):
    """部署 1.0 → 健康失败的 1.1 自动保持旧版（反例）→ 好的 1.1 → 退回 → 停用 → 恢复 → 重新克隆读得回。"""
    s = shop
    s.release()
    s.ok("deploy", 0, "--push")
    assert s.live() == s.commits[0]
    out = s.ok("status", 0)
    assert all(x in out for x in ("1 批了没：是", "2 测试过没：是", "3 部署在哪一版：已上线", "4 是否与批准一致：是", "agreed=1")), out

    pid = s.run_json()["pid"]
    s.release(SICK)
    assert "旧版照旧在线" in s.no("deploy", 1, "--push", timeout="3")
    assert (s.live(), s.run_json()["pid"]) == (s.commits[0], pid), "健康失败不切换，旧进程没动"
    assert "不在线" in s.ok("status", 1)

    s.release(SICK[::-1], ('"100000"', '"80000"'))
    s.ok("deploy", 2, "--push")
    assert s.live() == s.commits[2] and deploy.get(s.port, "/level?amount=90000")["level"] == 2
    s.ok("rollback", 2, "--push")
    assert s.live() == s.commits[0], "退到上一个成功部署过的，跳过没部署成的 1.1"
    s.ok("stop", 0, "--push")
    assert s.live() is None and "已停用" in s.ok("status", 0) and "已经停用" in s.no("stop", 0)
    s.ok("resume", 0, "--push")
    assert s.live() == s.commits[0]
    assert s.tags() == ["action=deploy result=ok", "action=deploy result=fail", "action=deploy result=ok",
                        "action=rollback result=ok", "action=disable result=ok", "action=resume result=ok"]

    again = tmp_path / "again"
    git(tmp_path, "clone", "-q", "-b", "main", str(s.t.origin), str(again))
    out = s.ok("status", 0, repo=again)
    assert "已上线" in out and "agreed=1" in out and deploy.lifecycle.deploy_tag_problems(str(again)) == []
    s.ok("deploy", 2, repo=again)
    assert s.live() == s.commits[2], "从重新克隆的仓库也能部署"


def test_unapproved_bad(shop):
    """没记录、只过架构关口、只批了整个模型，都不算批了这个版本。"""
    r = shop.release(approve=False)
    assert "未批" in shop.no("deploy", 0)
    shop.decide(0, r, gate="GateArchitecture")
    shop.decide(0, r, what=M, minute=1)
    assert "未批" in shop.no("deploy", 0) and shop.tags() == [] and "1 批了没：否" in shop.ok("status", 0)


def test_rejected_after_approval_bad(shop):
    r = shop.release()
    shop.ok("deploy", 0)
    shop.decide(0, r, decision="Rejected", now=True)
    assert "不是批准" in shop.no("deploy", 0)
    out = shop.ok("status", 0)
    assert "1 批了没：否" in out and "4 是否与批准一致：否：已不是已批" in out, "在线的版本后来被驳回，要说不一致"


def test_tag_after_rejection_bad(shop):
    """批准后被驳回、从没部署过：驳回之后打的成功标签（含换了名字的旧标签）不算上线。"""
    r = shop.release()
    shop.decide(0, r, decision="Rejected", minute=5)
    d = f"{DAY0:%Y%m%d}"
    shop.stamp("deploy result=ok", shop.commits[0], 0, f"deploy/{d}T100000Z-local")
    shop.stamp("deploy result=ok", shop.commits[0], 0, f"deploy/{d}T090100Z-local")
    out = shop.ok("status", 0)
    assert "ignored-tags=1" in out and f"deploy/{d}T100000Z-local：当时最新" in out, out
    shop.t.git("update-ref", f"refs/tags/deploy/{d}T090200Z-local", shop.t.git("rev-parse", f"refs/tags/deploy/{d}T090100Z-local").strip())
    out = shop.ok("status", 0)
    assert "ignored-tags=2" in out and "标签换过名" in out, out


def test_broken_run_json_bad(shop):
    """run.json 只剩一半：说清楚，不崩；写的时候先写完再换上。"""
    shop.release()
    shop.ok("deploy", 0)
    run = shop.run_json()
    with open(shop.site().run_file, "w") as f:
        f.write('{"pid"')
    for cmd in ("status", "stop"):
        p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "deploy.py"), "--repo", str(shop.t.root), "--state", shop.state, cmd, "--release", R[0]],
                           capture_output=True, text=True)
        assert p.returncode == 1 and "读不懂" in p.stderr and "Traceback" not in p.stderr, p.stderr
    os.kill(run["pid"], signal.SIGKILL)
    os.remove(shop.site().run_file)
    assert not os.path.exists(shop.site().run_file + ".new")


@pytest.mark.parametrize("interrupt", [False, True])
def test_old_version_back_after_failure_midway_bad(shop, monkeypatch, interrupt):
    """旧版停了之后，起新版时抛异常或 Ctrl-C：旧版起回来，新进程不留。"""
    shop.release()
    shop.ok("deploy", 0)
    shop.release(files=[("deploy.json", json.dumps({"dataDir": "quotes", "reads": []}))])
    site, real = shop.site(), deploy.unhealthy
    if interrupt:
        calls = []

        def unhealthy(port, commit, timeout, proc):
            calls.append(port)
            if port == shop.port and commit == shop.commits[1]:
                raise KeyboardInterrupt
            return real(port, commit, timeout, proc)
        monkeypatch.setattr(deploy, "unhealthy", unhealthy)
    else:
        with open(os.path.join(site.dir, "data", "quotes"), "w") as f:  # 数据目录的名字被文件占着
            f.write("1")
    g = {"release": R[1], "commit": shop.commits[1], "sub": "apps/quote", "dataDir": "quotes", "r": shop.evidence(1)}
    why = site.switch(str(shop.t.root), g, shop.port, 20)
    shop.pids += [site.recorded()["pid"]]
    assert "旧版已起回来" in why and shop.live() == shop.commits[0] and site.running()["commit"] == shop.commits[0], why


def test_stop_not_claimed_when_unknown_bad(shop):
    """run.json 被删、状态目录被清：进程还在，停用不能说停成。"""
    shop.release()
    shop.ok("deploy", 0)
    run = shop.run_json()
    os.remove(shop.site().run_file)
    assert "还有别的进程在用" in shop.no("stop", 0) and shop.live() == shop.commits[0]
    assert shop.tags()[-1] == "action=disable result=fail"
    os.remove(os.path.join(shop.site().dir, "port"))
    assert "核不到" in shop.no("stop", 0)
    os.kill(run["pid"], signal.SIGKILL)


def test_old_version_slow_to_exit_interrupted_bad(shop, monkeypatch):
    """旧版收到停止信号要一会儿才退，这时 Ctrl-C：等它退完再起回来，不能谎报在线。"""
    shop.release(("    server = make_server(", "    import signal, time\n    signal.signal(signal.SIGTERM, lambda *_: (time.sleep(2), os._exit(0)))\n    server = make_server("))
    shop.ok("deploy", 0)
    old = shop.run_json()["pid"]
    shop.release()
    site, real, hit = shop.site(), deploy.time.sleep, []

    def sleep(s):
        real(s)
        if s == 0.1 and not hit and site.running() and site.running()["pid"] == old and site.running()["port"] == shop.port and deploy_stop_begun:
            hit.append(1)
            raise KeyboardInterrupt
    deploy_stop_begun = []
    kill = deploy.os.kill
    monkeypatch.setattr(deploy.os, "kill", lambda pid, sig: (deploy_stop_begun.append(pid), kill(pid, sig)))
    monkeypatch.setattr(deploy.time, "sleep", sleep)
    g = {"release": R[1], "commit": shop.commits[1], "sub": "apps/quote", "dataDir": None, "r": shop.evidence(1)}
    why = site.switch(str(shop.t.root), g, shop.port, 20)
    monkeypatch.undo()
    assert hit and "旧版已起回来" in why and shop.live() == shop.commits[0] and site.running()["pid"] != old, why
    shop.pids += [site.recorded()["pid"]]


def test_port_record_failure_bad(shop, monkeypatch):
    """新版已健康，记端口时出错：新版停掉、旧版起回来，不说照旧在线，也不删在用的目录。"""
    shop.release()
    shop.ok("deploy", 0)
    shop.release()
    site, real = shop.site(), deploy.Site.write

    def write(self, name, text):
        if name == "port" and shop.run_json()["commit"] == shop.commits[1]:
            raise OSError("没空间了")
        return real(self, name, text)
    monkeypatch.setattr(deploy.Site, "write", write)
    g = {"release": R[1], "commit": shop.commits[1], "sub": "apps/quote", "dataDir": None, "r": shop.evidence(1)}
    why = site.switch(str(shop.t.root), g, shop.port, 20)
    shop.pids += [site.recorded()["pid"]]
    assert "旧版已起回来" in why and shop.live() == shop.commits[0] and os.path.isdir(site.running()["path"]), why


def test_stray_file_in_data_dir(shop):
    """data/ 下有普通文件（.DS_Store）、没写 deploy.json 的应用写过默认数据目录：都不妨碍部署。"""
    shop.release()
    shop.ok("deploy", 0)
    top = os.path.join(shop.site().dir, "data")
    open(os.path.join(top, ".DS_Store"), "w").close()
    open(os.path.join(top, "none", "x"), "w").close()
    shop.ok("deploy", 0)
    assert shop.live() == shop.commits[0]


def test_port_kept_after_stop(shop):
    """停用后恢复不写 --port：还在原来的端口。"""
    shop.release()
    shop.ok("deploy", 0)
    shop.ok("stop", 0)
    p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "deploy.py"), "--repo", str(shop.t.root), "--state", shop.state, "resume", "--release", R[0]],
                       capture_output=True, text=True)
    shop.pids += [shop.run_json()["pid"]]
    assert p.returncode == 0 and shop.live() == shop.commits[0], p.stdout + p.stderr


@pytest.mark.parametrize("hold", [0.5, 6])
def test_stop_waits_for_port_release(shop, hold):
    """登记的进程已不在、监听口还开着（Linux 上退出途中先放内存后关文件）：短暂的算自己刚停的，等它放出来；
    一直占着的仍报「别的进程在用」（反例）。这里由收到 SIGTERM 的应用 fork 一个继承监听口的子进程、再自己退出来造这个时序；
    子进程不 accept 且把接入队列缩到 1，等待时若每次都发连接，队列很快塞满、连不上，会被误判为端口已放出来。"""
    shop.release(("    server = make_server(", "    import signal, time\n    server = make_server("),
                 ("        server.serve_forever()",
                  f"        signal.signal(signal.SIGTERM, lambda *_: (os.fork() and os._exit(0), server.socket.listen(1), time.sleep({hold}), os._exit(0)))\n"
                  "        server.serve_forever()"))
    shop.ok("deploy", 0)
    if hold < 1:
        assert "已停用" in shop.ok("stop", 0) and not deploy.listening(shop.port)
    else:
        assert "还有别的进程在用" in shop.no("stop", 0) and shop.tags()[-1] == "action=disable result=fail"


def test_code_differs_from_purl_bad(shop):
    """被批的提交里应用目录已不是包地址那个提交的内容。"""
    shop.release(late=[('"100000"', '"90000"')])
    assert "提交与包地址不符" in shop.no("deploy", 0) and shop.tags() == []


def test_wrong_version_commit_bad(shop):
    shop.release(('os.environ.get("QUOTE_COMMIT", "unknown")', '"f" * 40'))
    assert "不是被批的" in shop.no("deploy", 0) and shop.live() is None and shop.tags() == ["action=deploy result=fail"]


def test_fails_only_on_real_port_bad(shop):
    """临时端口健康、正式端口起不来：旧版起回来。"""
    shop.release()
    shop.ok("deploy", 0)
    shop.release(("    server = make_server(", f"    assert ap.parse_args().port != {shop.port}\n    server = make_server("))
    assert "旧版已起回来" in shop.no("deploy", 1) and shop.live() == shop.commits[0]
    assert "agreed=1" in shop.ok("status", 0)


def test_older_version_not_by_deploy_bad(shop):
    """发布关口最新批的是 1.1，就不能用 deploy 把 1.0 弄上线（那会绕过退回的数据核对）。"""
    shop.release()
    shop.release()
    assert "不是它" in shop.no("deploy", 0)


def test_rollback_would_lose_data_bad(shop):
    shop.release()
    shop.ok("deploy", 0)
    shop.release(files=[("deploy.json", json.dumps({"dataDir": "quotes", "reads": []}))])
    shop.ok("deploy", 1)
    with open(os.path.join(shop.site().dir, "data", "quotes", "x"), "w") as f:
        f.write("1")
    assert "会丢数据" in shop.no("rollback", 1) and shop.live() == shop.commits[1]
    shop.decide(1, shop.evidence(1), decision="Rejected", now=True)
    assert "会丢数据" in shop.no("deploy", 0) and shop.live() == shop.commits[1], "1.1 被驳回后，也不能用 deploy 1.0 绕过数据核对"


def test_links_changed_after_approval_bad(shop):
    """批准后改连线：只列不拦。"""
    shop.release()
    assert "连线变了" not in shop.ok("status", 0)
    text = shop.t.read("models/fx/m.ttl")
    line = "arch:source :bc0 ; arch:target :req0 ."
    assert line in text
    shop.t.write("models/fx/m.ttl", text.replace(line, "arch:source :bc0 ; arch:target :ac0 ."))
    shop.t.commit_all("改连线")
    shop.t.push("main")
    out = shop.ok("status", 0)
    assert re.search(r"连线变了\] \S*rel-bc0-req0：.*req0 ⇒ .*ac0", out), out
    shop.ok("deploy", 0)


def repoint(shop):
    """把 bc0 → req0 的实现连线改指 ac0，提交但不推送；返回新提交。"""
    text = shop.t.read("models/fx/m.ttl")
    line = "arch:source :bc0 ; arch:target :req0 ."
    assert line in text
    shop.t.write("models/fx/m.ttl", text.replace(line, "arch:source :bc0 ; arch:target :ac0 ."))
    return shop.t.commit_all("改连线")


def test_links_compared_with_main_not_checkout(shop, tmp_path):
    """检出停在旧提交、主分支已经前进：连线和主分支比。旧检出里还没有的线不列；主分支上真改了的，从旧检出查照样列出。"""
    changed = lambda out: [x for x in out.splitlines() if "连线变了" in x]
    old = tmp_path / "old"
    git(tmp_path, "clone", "-q", "-b", "main", str(shop.t.origin), str(old))  # 停在还没有这个版本的提交
    shop.release()
    git(old, "fetch", "-q", "--tags", "origin")
    at = lambda: [git(old, "rev-parse", r) for r in ("HEAD", "refs/heads/main", "refs/remotes/origin/main")]
    assert at() == [shop.t.base, shop.t.base, shop.t.rev()], "检出和本地 main 都停在旧提交，只有 origin/main 前进了"
    out = shop.ok("status", 0, repo=old)
    assert "1 批了没：是" in out and f"main={shop.t.rev()[:7]}" in out, out
    assert changed(out) == [], out

    repoint(shop)
    shop.t.push("main")
    git(old, "fetch", "-q", "origin")
    assert at() == [shop.t.base, shop.t.base, shop.t.rev()]
    f = "lifecycle-fixture:"  # 改指以后 req0 从发布单元走不到了，它出发的那条聚合跟着列成没有
    assert changed(shop.ok("status", 0, repo=old)) == changed(shop.ok("status", 0)) == [
        f"  [批准后连线变了] {f}rel-bc0-req0：am4:Realization {f}bc0 → {f}req0 ⇒ am4:Realization {f}bc0 → {f}ac0",
        f"  [批准后连线变了] {f}rel-req0-ac0：am4:Aggregation {f}req0 → {f}ac0 ⇒ （没有）"]


def test_links_unpushed_commit_not_listed(shop):
    """检出比主分支新：没推送的提交里改的连线不列（推送进主分支以后才列，见 test_links_changed_after_approval_bad）。"""
    shop.release()
    ahead = repoint(shop)
    assert shop.t.rev("refs/remotes/origin/main") == shop.t.rev("HEAD~1") != ahead == shop.t.rev("refs/heads/main")
    out = shop.ok("status", 0)
    assert "1 批了没：是" in out and f"main={shop.t.rev('HEAD~1')[:7]}" in out, out
    assert "连线变了" not in out, out


def test_status_new_requirement_later_bad(shop):
    """批准后应用接上新需求（新版要做的）：1.0 仍按被批的提交查，不误报缺口；批后补记的失败结果照样算。"""
    shop.release()
    text = shop.t.read("models/fx/m.ttl")
    shop.t.write("models/fx/m.ttl", text + f""":reqNew a am4:Requirement ; arch:inModel <{BASE}> ; skos:prefLabel "新需求"@zh .
:relNew a am4:Realization ; arch:inModel <{BASE}> ; arch:source :bc0 ; arch:target :reqNew .
""")
    shop.t.commit_all("1.1 的需求")
    shop.t.push("main")
    out = shop.ok("status", 0)
    assert "2 测试过没：是" in out and re.search("主链（被批的提交.*req0 ", out) and not re.search("主链.*reqNew", out), out
    shop.t.write("models/fx/m.ttl", shop.t.read("models/fx/m.ttl") + f""":trLater a aisep:TestResult ; arch:inModel <{BASE}> ; skos:prefLabel "重跑"@zh ;
    aisep:resultOf :tc0 ; aisep:verdict aisep:VerdictFailed ; aisep:testedCommit "{shop.commits[0]}" ; prov:generatedAtTime "2026-11-30T11:00:00Z"^^xsd:dateTime .
""")
    shop.t.commit_all("1.0 重跑没过")
    shop.t.push("main")
    assert "2 测试过没：否：1 个发布缺口" in shop.ok("status", 0)


def test_status_edited_in_place_bad(shop):
    """批准后原地改需求与验收：1.0 的主链仍是被批时的写法，测试过没也按那时的算。"""
    shop.release()
    text = shop.t.read("models/fx/m.ttl")
    edited = text.replace('"v0 req"', '"改成八万"').replace("aisep:Must", "aisep:Should")
    assert edited.count("改成八万") == 1
    shop.t.write("models/fx/m.ttl", edited)
    shop.t.commit_all("原地改")
    shop.t.push("main")
    out = shop.ok("status", 0)
    assert "2 测试过没：是" in out and re.search("主链.*req0 v0 req →", out) and "改成八万" not in out, out


def test_short_name_under_registered_root(shop):
    """登记了自定义根的模型用短名也认；没登记的名字照样拒绝（反例）；主分支模型坏了，写全称仍能停用。"""
    base = "https://example.org/fx/lifecycle-fixture/"
    shop.release(approve=False)
    shop.t.write("models/fx/m.ttl", shop.t.read("models/fx/m.ttl").replace(BASE, base))
    shop.t.write("models/roots.json", json.dumps({"models": {"lifecycle-fixture": {"root": "https://example.org/fx/", "purpose": "夹具"}}}))
    shop.decide(0, shop.t.commit_all("自定义根"), what=base + "r0")
    shop.ok("deploy", None, "--release", "lifecycle-fixture:r0")
    assert shop.live() == shop.commits[0]
    assert "未批" in shop.no("deploy", None, "--release", "other:r0")
    shop.ok("stop", None, "--release", "lifecycle-fixture:r0")
    shop.ok("resume", None, "--release", "lifecycle-fixture:r0")
    shop.t.write("models/fx/broken.ttl", "@prefix : <")
    shop.t.commit_all("坏文件")
    shop.t.push("main")
    shop.ok("stop", None, "--release", base + "r0")


def test_same_name_push_bad(shop, tmp_path):
    """别处已推过同名部署标签：再推被拒，远端那条不变。"""
    shop.release()
    c, other = shop.commits[0], tmp_path / "other"
    git(tmp_path, "clone", "-q", "-b", "main", str(shop.t.origin), str(other))
    now = datetime.now(timezone.utc)
    names = [f"deploy/{now + timedelta(seconds=i):%Y%m%dT%H%M%SZ}-local" for i in range(30)]
    for n in names:
        git(other, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "tag", "-a", "-m", "先来的", n, c)
    git(other, "push", "-q", "origin", *(f"refs/tags/{n}" for n in names))
    before = git(shop.t.origin, "for-each-ref", "refs/tags/deploy")
    with pytest.raises(deploy.AisepError, match="没推上去"):
        deploy.write_record(str(shop.t.root), "local", "deploy", True, {"release": R[0], "commit": c}, True)
    assert git(shop.t.origin, "for-each-ref", "refs/tags/deploy") == before


def test_never_kills_other_process_bad(shop):
    """pid 文件里的 PID 已被别的进程占用（含同一秒启动的、命令行一样但启动时间不同的）：停用不碰它，也不说停成了。"""
    shop.release()
    shop.ok("deploy", 0)
    was = shop.run_json()
    with open(shop.site().run_file, "w") as f:
        json.dump({**was, "start": "别的时间"}, f)
    assert "不动它" in shop.no("stop", 0) and shop.live() == shop.commits[0]
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    try:
        with open(shop.site().run_file, "w") as f:
            json.dump({**was, "pid": other.pid, "start": deploy.identity(other.pid)[0]}, f)
        assert "不动它" in shop.no("stop", 0) and other.poll() is None and shop.tags()[-1] == "action=disable result=fail"
    finally:
        other.kill()
        other.wait()


def test_port_taken_by_other_bad(shop):
    """正式端口上是别人的服务（即使 /version 答得对）：拒绝，不切换。"""
    shop.release()
    body = json.dumps({"status": "ok", "commit": shop.commits[0]}).encode()

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", shop.port), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert "别的进程在用" in shop.no("deploy", 0) and shop.tags() == []
    finally:
        server.shutdown()
        server.server_close()


def test_offset_time_sorted_by_instant_bad(shop):
    """18:05+08:00 比 10:10Z 早；按字符串比会反过来。"""
    shop.release()
    shop.release()
    d = f"{DAY0 + timedelta(days=1):%Y%m%d}"
    shop.stamp("deploy result=ok", shop.commits[1], 1, f"deploy/{d}T180500+0800-local")
    shop.stamp("deploy result=ok", shop.commits[0], 0, f"deploy/{d}T101000Z-local")
    assert "3 部署在哪一版：已上线" in shop.ok("status", 0) and "3 部署在哪一版：不在线" in shop.ok("status", 1)


def test_forged_tag_bad(shop):
    """伪造的部署标签（未批的版本、已批版本配未批的提交、打在批准之前、时间在将来）都不算上线，也不改当前版本。"""
    s = shop
    s.release()
    s.ok("deploy", 0)
    s.release(approve=False)
    now = datetime.now(timezone.utc)
    at = lambda **d: f"deploy/{now + timedelta(**d):%Y%m%dT%H%M%SZ}-local"
    s.stamp("deploy result=ok", s.commits[1], 1, at(seconds=60))
    s.stamp("deploy result=ok", s.commits[1], 0, at(seconds=61))
    s.stamp("disable result=ok", s.commits[0], 0, at(days=-30))
    s.stamp("disable result=ok", s.commits[0], 0, at(hours=8))
    out = s.ok("status", 1)
    assert "已上线" not in out and "1 批了没：否" in out and "ignored-tags=4" in out, out
    out = s.ok("status", 0)
    assert "已上线" in out and "agreed=1" in out, out

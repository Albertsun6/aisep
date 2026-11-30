"""Model roots (ADR-036): which root a model's IRIs live under. Without models/roots.json every model is under DEFAULT.

models/roots.json: {"models": {"<slug>": {"root": "https://…/", "purpose": "…"}}}. A model listed there has the IRI
`{root}{slug}/` and members under it, nothing else; a model not listed is under DEFAULT. The file is model content: it
is read from the same workspace or commit as the models it describes, never from the tool's own checkout."""
import json, os, re

from aisep import gitio
from aisep.errors import AisepError

DEFAULT = "https://aisep.example/model/"
FILE = "models/roots.json"
SLUG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
ROOT_RE = re.compile(r"https://[a-z0-9-]+(\.[a-z0-9-]+)+/([A-Za-z0-9._~-]+/)*")


class Roots:
    def __init__(self, models=None):
        self.models = dict(models or {})  # slug -> root

    def base(self, slug):
        return self.models.get(slug, DEFAULT)

    def model_iri(self, slug):
        return f"{self.base(slug)}{slug}/"

    def tail(self, iri):
        """`<slug>/<rest>` (or a bare `<slug>`) of an IRI under the root its own slug belongs to; None for any other."""
        if not isinstance(iri, str):
            return None
        for b in {DEFAULT, *self.models.values()}:
            if iri.startswith(b):
                t = iri[len(b):]
                return t if self.base(t.split("/", 1)[0]) == b else None
        return None

    def known(self, iri):
        """Is iri a model IRI or a member of a model at its registered root?"""
        t = self.tail(iri)
        return t is not None and ("/" in t or iri.startswith(DEFAULT))


def _bad(why):
    return AisepError("PARSE_FAILED", f"{FILE} 不合法：{why}", hint='格式：{"models": {"<slug>": {"root": "https://…/", '
                      '"purpose": "…"}}}（ADR-036）', details={"file": FILE, "error": why})


def _pairs(kv):
    if len({k for k, _ in kv}) != len(kv):
        raise ValueError("有重复的键")
    return dict(kv)


def parse(data):
    try:
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs)
    except (ValueError, RecursionError) as e:
        raise _bad(str(e)) from None
    if not isinstance(obj, dict) or set(obj) != {"models"} or not isinstance(obj["models"], dict):
        raise _bad("顶层须是只有 models 一个键的对象")
    out = {}
    for slug, v in obj["models"].items():
        if not SLUG_RE.fullmatch(slug):
            raise _bad(f"{slug!r} 不是模型名")
        if not isinstance(v, dict) or set(v) != {"root", "purpose"} or not all(isinstance(x, str) and x for x in v.values()):
            raise _bad(f"{slug} 须恰好有 root、purpose 两个非空字符串")
        if not ROOT_RE.fullmatch(v["root"]):
            raise _bad(f"{slug} 的 root 须是以 / 结尾的 https 网址")
        out[slug] = v["root"]
    bases = {DEFAULT, *out.values()}
    if any(a != b and a.startswith(b) for a in bases for b in bases):
        raise _bad("一个根不能是另一个根（含默认根）的前缀")
    return Roots(out)


def load(root):
    """The roots of a workspace or a snapshot directory."""
    d = os.path.join(root, os.path.dirname(FILE))  # the exact name: a case-insensitive disk also opens Roots.json
    if os.path.isdir(d) and os.path.basename(FILE) not in os.listdir(d):
        return Roots()
    try:
        data = gitio.read_file(root, FILE)
    except FileNotFoundError:
        return Roots()
    except OSError as e:  # incl. UnsafeFile: a symlink or not a regular file
        raise _bad(f"读不了（{e}）") from None
    return parse(data)


def at(repo, commit):
    """The roots of a commit, read from its tree."""
    rc, out, err = gitio.git(repo, "ls-tree", "-z", "--full-tree", commit, "--", FILE)
    if rc != 0:
        raise AisepError("REF_NOT_FOUND", f"读不了提交 {commit} 的树：{err.strip()}", details={"ref": commit})
    if not out:
        return Roots()
    mode, _, oid = out.split("\t", 1)[0].split(" ")
    if mode not in ("100644", "100755"):
        raise _bad("不是普通文件")
    rc, data, err = gitio.git(repo, "cat-file", "blob", oid, binary=True)
    if rc != 0:
        raise AisepError("INTERNAL", f"读不了 {FILE}：{err.decode(errors='replace').strip()}")
    return parse(data)

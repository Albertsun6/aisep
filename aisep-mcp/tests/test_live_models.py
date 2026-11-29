"""The live models/ load and every view they offer draws. No pinned number: the exact counts of procurement are asserted
on the frozen copy (data/README.md), and the live models' conformance is the gate's job (CI's gate job).
Rendering needs elkjs (`npm ci --prefix tools/elk --ignore-scripts`)."""
import glob, os
from xml.etree import ElementTree

from conftest import ROOT
from aisep import server as S, tools as T


def test_live_models_load_and_every_view_draws():
    cfg = T.Config(allow_roots=(ROOT,), repo=ROOT)

    def ok(name, **args):
        r = S.call(cfg, name, args)
        assert not r.is_error, (name, args, r.structured_content)
        return r.structured_content

    models = {m["slug"]: m for m in ok("model_list_views")["models"]}
    assert set(models) == {os.path.basename(os.path.dirname(f)) for f in glob.glob(os.path.join(ROOT, "models", "*", "*.ttl"))}
    assert models["procurement"]["views"] + models["procurement"]["projections"]  # not vacuous
    for m in models.values():
        for item in m["views"] + m["projections"]:
            r = ok("model_render_view", **item["render"])
            assert r["elementCount"] > 0 or item.get("memberCount") == 0, item  # a new view may have no member yet
            ElementTree.fromstring((r["svg"] if r["format"] == "svg" else r["content"]).encode())

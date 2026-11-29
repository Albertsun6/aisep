"""ADR-032 P3 S1: the `aisep-layout/1` reader and normal form (design P3 §6.1, test T4) and the view <-> path rule.

T4: the expected bytes are the hand-written files in golden/layout/ (see its README), not output of dumps; each is paired
with the layout object written out below as a Python literal."""
import os

import pytest

from aisep import layout as L

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "layout")
P = "https://aisep.example/model/procurement/"
CONTAINERS = P + "view-procurement-platform-containers"


def golden(name):
    with open(os.path.join(GOLDEN, name), "rb") as f:
        return f.read()


CASES = {
    "containers.json": {"format": "aisep-layout/1", "view": CONTAINERS, "nodes": {
        P + "quotationWebApp": {"x": 16, "y": 285, "w": 200, "h": 86},
        P + "procurementManagerUser": {"x": 16, "y": 0, "w": 200, "h": 86}}},
    "empty-nodes.json": {"view": CONTAINERS, "nodes": {}, "format": "aisep-layout/1"},
    "non-ascii.json": {"format": "aisep-layout/1", "view": P + "view-x", "nodes": {
        P + "café": {"x": 82, "y": 100, "w": 168, "h": 54},
        P + "a": {"x": 20000, "y": 20000, "w": 4000, "h": 4000},
        P + "B": {"x": 0, "y": 0, "w": 0, "h": 0}}},
    # code point order: U+FFFD sorts before U+1F600 (UTF-16 order would put the surrogate pair first)
    "astral.json": {"format": "aisep-layout/1", "view": P + "view-x", "nodes": {
        "urn:x:\U0001F600": {"x": 7, "y": 8, "w": 5, "h": 6},
        "urn:x:\ufffd": {"x": 3, "y": 4, "w": 1, "h": 2}}},
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_t4_dumps_equals_hand_written_golden(name):
    g = golden(name)
    assert L.dumps(CASES[name]) == g
    assert L.parse(g) == CASES[name]
    assert L.dumps(L.parse(g)) == g
    assert g.endswith(b"}\n") and not g.endswith(b"\n\n")


def test_t4_shuffled_file_normalises_to_golden():
    raw = golden("containers-shuffled.input.json")
    assert L.parse(raw) == CASES["containers.json"]
    assert L.dumps(L.parse(raw)) == golden("containers.json") != raw


def test_dumps_output_survives_write_files_str_round_trip():
    """§6.2 step 9: writer.write_files takes str and encodes UTF-8; dumps is ASCII, so decode/encode is the identity."""
    b = L.dumps(CASES["astral.json"])
    assert b.decode("ascii").encode("utf-8") == b


BASE = '{"format": "aisep-layout/1", "nodes": {%s}, "view": "' + CONTAINERS + '"}'
NODE = '"' + P + 'quotationWebApp": %s'


@pytest.mark.parametrize("raw,rule", [
    (BASE % (NODE % '{"x": NaN, "y": 0, "w": 0, "h": 0}'), "layout-json"),
    (BASE % (NODE % '{"x": Infinity, "y": 0, "w": 0, "h": 0}'), "layout-json"),
    (BASE % (NODE % '{"x": 1e999, "y": 0, "w": 0, "h": 0}'), "layout-format"),
    (BASE % (NODE % '{"x": 1.0, "y": 0, "w": 0, "h": 0}'), "layout-format"),
    (BASE % (NODE % '{"x": 1E2, "y": 0, "w": 0, "h": 0}'), "layout-format"),
    (BASE % (NODE % '{"x": true, "y": 0, "w": 0, "h": 0}'), "layout-format"),
    (BASE % (NODE % '{"x": "1", "y": 0, "w": 0, "h": 0}'), "layout-format"),
    (BASE % (NODE % '{"x": 1, "x": 2, "y": 0, "w": 0, "h": 0}'), "layout-json"),
    (BASE % (NODE % '{"x": 1, "y": 0, "w": 0, "h": 0, "color": 1}'), "layout-format"),
    (BASE % (NODE % '{"x": 1, "y": 0, "w": 0}'), "layout-format"),
    (BASE % (NODE % '{"x": -1, "y": 0, "w": 0, "h": 0}'), "layout-format"),
    (BASE % (NODE % '{"x": 20001, "y": 0, "w": 0, "h": 0}'), "layout-format"),
    (BASE % (NODE % '{"x": 0, "y": 0, "w": 4001, "h": 0}'), "layout-format"),
    (BASE % (NODE % '[0, 0, 0, 0]'), "layout-format"),
    (BASE % '"quotationWebApp": {"x": 0, "y": 0, "w": 0, "h": 0}', "layout-format"),
    (BASE % '"https://aisep.example/a b": {"x": 0, "y": 0, "w": 0, "h": 0}', "layout-format"),
    (BASE % '"urn:\\ud800": {"x": 0, "y": 0, "w": 0, "h": 0}', "layout-format"),
    (BASE % ('"urn:' + "a" * 600 + '": {"x": 0, "y": 0, "w": 0, "h": 0}'), "layout-format"),
    (BASE.replace("aisep-layout/1", "aisep-layout/2") % "", "layout-format"),
    (BASE.replace('"view": "' + CONTAINERS + '"', '"view": "view-x"') % "", "layout-format"),
    (BASE.replace('}, "view"', '}, "z": 1, "view"') % "", "layout-format"),
    ('{"format": "aisep-layout/1", "nodes": {}}', "layout-format"),
    ('[]', "layout-format"),
    ('{"format": "aisep-layout/1", "nodes": {}, ', "layout-json"),
    ('', "layout-json"),
    (BASE % (NODE % ('{"x": ' + "9" * 5000 + ', "y": 0, "w": 0, "h": 0}')), "layout-format"),
])
def test_schema_negatives_are_layout_errors(raw, rule):
    with pytest.raises(L.LayoutError) as e:
        L.parse(raw.encode("utf-8"))
    assert e.value.rule == rule


@pytest.mark.parametrize("raw", [b"\xef\xbb\xbf" + (BASE % "").encode(), b'{"format": "\xff"}'])
def test_bom_and_non_utf8_are_layout_json(raw):
    with pytest.raises(L.LayoutError) as e:
        L.parse(raw)
    assert e.value.rule == "layout-json"


def test_error_messages_do_not_echo_rejected_keys():
    secret = "https://aisep.example/top secret"
    with pytest.raises(L.LayoutError) as e:
        L.parse((BASE % f'"{secret}": {{"x": 0, "y": 0, "w": 0, "h": 0}}').encode())
    assert "secret" not in str(e.value)


def test_too_many_nodes():
    nodes = {f"urn:n:{i}": {"x": 0, "y": 0, "w": 0, "h": 0} for i in range(L.MAX_NODES + 1)}
    with pytest.raises(L.LayoutError):
        L.validate({"format": L.FORMAT, "view": CONTAINERS, "nodes": nodes})
    nodes.pop("urn:n:0")
    assert L.validate({"format": L.FORMAT, "view": CONTAINERS, "nodes": nodes})


@pytest.mark.parametrize("view,rel", [
    (P + "view-quote-approval-app-usage", "models/procurement/views/quote-approval-app-usage.layout.json"),
    ("https://aisep.example/model/a_b-1/view-x2", "models/a_b-1/views/x2.layout.json"),
])
def test_path_for_view_round_trip(view, rel):
    assert L.path_for_view(view) == rel
    assert L.view_for_path(rel) == view


@pytest.mark.parametrize("view", [
    P + "quoteApproval", P + "view-Upper", P + "view-a_b", P + "view-", P + "view-1a", P + "view-a/b",
    "https://other.example/model/procurement/view-x", "https://aisep.example/model/-x/view-a",
    "https://aisep.example/model/../view-a", "https://aisep.example/model/procurement",
])
def test_path_for_view_refuses_other_shapes(view):
    with pytest.raises(ValueError):
        L.path_for_view(view)


@pytest.mark.parametrize("rel", [
    "models/procurement/views/Upper.layout.json", "models/procurement/views/a_b.layout.json",
    "models/procurement/views/sub/x.layout.json", "models/.x/views/a.layout.json", "models/procurement/x.layout.json",
])
def test_view_for_path_refuses_other_paths(rel):
    with pytest.raises(ValueError):
        L.view_for_path(rel)

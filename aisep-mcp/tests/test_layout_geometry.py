"""ADR-032 P3 S1: the pure geometry of layout.py (design §4.2 steps 6, 7, 9): route, visible length, derived boundaries
and the geometry warnings. Expected values are worked out by hand in each test (coordinates chosen so the arithmetic
is exact), never by calling the function under test on another input."""
import pytest

from aisep import layout as L


def rules(ws):
    return sorted({r for r, _, _ in ws})


def test_route_vertical_and_horizontal_by_hand():
    # centres (80,40) and (380,240): |dy| = 200 >= |dx| = 300? no -> horizontal first
    assert L.route((0, 0, 160, 80), (300, 200, 160, 80)) == [(160, 40.0), (230.0, 40.0), (230.0, 240.0), (300, 240.0)]
    # centres (80,40) and (180,340): |dy| = 300 >= 100 -> vertical first, a's bottom to b's top, middle y = 210
    assert L.route((0, 0, 160, 80), (100, 300, 160, 80)) == [(80.0, 80), (80.0, 190.0), (180.0, 190.0), (180.0, 300)]
    # straight below: no bend
    assert L.route((0, 0, 160, 80), (0, 200, 160, 80)) == [(80.0, 80), (80.0, 200)]
    # a tie (|dy| == |dx| == 200) goes vertical first; the renderers and the gate must agree on this branch
    assert L.route((0, 0, 100, 100), (200, 200, 100, 100)) == [(50.0, 100), (50.0, 150.0), (250.0, 150.0), (250.0, 200)]


def test_visible_length_subtracts_union_of_covers_once():
    pts = [(0, 50), (100, 50)]
    assert L.visible_length(pts, []) == 100
    # two overlapping covers over x in (10, 40) and (30, 60): union 50, not 60
    assert L.visible_length(pts, [(10, 0, 30, 100), (30, 0, 30, 100)]) == 50
    # a box whose edge the segment runs along does not cover it (interior only)
    assert L.visible_length(pts, [(0, 50, 100, 20)]) == 100


def test_t3_6_stacked_boxes_hide_the_relationship():
    """A=(0,0,160,80), B=(0,80,160,80): the polyline has length 0."""
    ws = L.geometry({"a": (0, 0, 160, 80), "b": (0, 80, 160, 80)}, [("r", "a", "b")])
    assert rules(ws) == ["layout-relationship-hidden"]


def test_t3_6_relationship_inside_a_third_box():
    # a above b, 40 apart; a third box c covers the whole gap and both ends -> 0 visible, and it crosses c
    boxes = {"a": (0, 0, 160, 80), "b": (0, 120, 160, 80), "c": (40, 60, 80, 80)}
    ws = L.geometry(boxes, [("r", "a", "b")])
    assert {"layout-relationship-hidden", "edge-crosses-node"} <= set(rules(ws))
    assert ("edge-crosses-node", "r", "relationship <r> is drawn across <c>") in ws


def test_relationship_with_enough_room_is_visible():
    ws = L.geometry({"a": (0, 0, 160, 80), "b": (0, 80 + L.MIN_EDGE_VISIBLE, 160, 80)}, [("r", "a", "b")])
    assert ws == []
    ws = L.geometry({"a": (0, 0, 160, 80), "b": (0, 80 + L.MIN_EDGE_VISIBLE - 1, 160, 80)}, [("r", "a", "b")])
    assert rules(ws) == ["layout-relationship-hidden"]


def test_t3_5_ninety_nine_percent_cover_is_occluded():
    # b is 100x100; a covers 99 x 100 of it
    ws = L.geometry({"a": (1, 0, 200, 200), "b": (0, 0, 100, 100)}, [])
    assert ("layout-occluded", "b", "<b> is at least half covered by <a>") in ws
    assert "layout-overlap" in rules(ws)


def test_partial_overlap_below_half_is_only_overlap():
    ws = L.geometry({"a": (0, 0, 100, 100), "b": (51, 0, 100, 100)}, [])  # 49% of either
    assert rules(ws) == ["layout-overlap"]
    ws = L.geometry({"a": (0, 0, 100, 100), "b": (50, 0, 100, 100)}, [])  # exactly 50%
    assert rules(ws) == ["layout-occluded", "layout-overlap"]


def test_touching_boxes_do_not_overlap():
    assert L.geometry({"a": (0, 0, 100, 100), "b": (100, 0, 100, 100)}, []) == []


def test_t3_7_far_node_is_sparse():
    ws = L.geometry({"a": (0, 0, 160, 80), "b": (200, 0, 160, 80), "c": (20000, 0, 160, 80)}, [])
    focus = {f for r, f, _ in ws if r == "layout-sparse"}
    assert "c" in focus and None in focus  # the far box, and the bounding-box ratio
    assert "a" not in focus and "b" not in focus


def test_sparse_gap_boundary():
    g = L.SPARSE_GAP
    assert L.geometry({"a": (0, 0, 1000, 1000), "b": (1000 + g, 0, 1000, 1000)}, []) == []
    assert "layout-sparse" in rules(L.geometry({"a": (0, 0, 1000, 1000), "b": (1001 + g, 0, 1000, 1000)}, []))


def test_single_box_is_never_sparse():
    assert L.geometry({"a": (20000, 20000, 1, 1)}, []) == []


def test_layer_band_overlap():
    band = {"a": "biz", "b": "app"}
    assert L.geometry({"a": (0, 0, 160, 80), "b": (200, 79, 160, 80)}, [], band=band)[0][0] == "layer-band-overlap"
    assert L.geometry({"a": (0, 0, 160, 80), "b": (200, 80, 160, 80)}, [], band=band) == []


def test_derive_containers_by_hand():
    boxes = {"x": (100, 100, 200, 86), "y": (400, 300, 200, 86)}
    parent = {"x": "inner", "y": "outer", "inner": "outer", "outer": None}
    out = L.derive_containers(boxes, parent, {"inner", "outer"}, {"inner": (300, 90), "outer": (0, 0)})
    # inner: 100-16 .. 300+16 = 84..316 wide 232 -> min 300; 100-48 .. 186+16 = 52..202 high 150
    assert out["inner"] == (84, 52, 300, 150)
    # outer around inner (84,52)-(384,202) and y (400,300)-(600,386): 68..616, 4..402
    assert out["outer"] == (68, 4, 548, 398)


def test_foreign_in_container():
    containers = {"A": (0, 0, 300, 200), "B": (0, 400, 300, 200)}
    parent = {"a1": "A", "b1": "B", "A": None, "B": None}
    ws = L.geometry({"a1": (20, 60, 100, 50), "b1": (20, 150, 100, 50)}, [], parent=parent, containers=containers)
    assert ("layout-foreign-in-container", "b1", "<b1> is drawn inside <A>, which does not contain it") in ws
    containers["B"] = (100, 100, 300, 200)
    ws = L.geometry({"a1": (20, 60, 50, 30), "b1": (320, 250, 50, 30)}, [], parent=parent, containers=containers)
    assert ("layout-foreign-in-container", "A", "boundaries <A> and <B> overlap") in ws


def test_nested_containers_are_not_foreign():
    parent = {"a": "inner", "inner": "outer", "outer": None}
    containers = {"inner": (10, 10, 200, 200), "outer": (0, 0, 300, 300)}
    assert L.geometry({"a": (20, 60, 100, 50)}, [], parent=parent, containers=containers) == []


def test_effective_clamps_up_only():
    nat = {"a": (168, 54)}
    assert L.effective({"a": {"x": 1, "y": 2, "w": 0, "h": 0}}, nat) == {"a": (1, 2, 168, 54)}
    assert L.effective({"a": {"x": 1, "y": 2, "w": 500, "h": 60}}, nat) == {"a": (1, 2, 500, 60)}


@pytest.mark.parametrize("n", [3, 7])
def test_geometry_is_deterministic(n):
    boxes = {f"k{i}": (i * 37 % 200, i * 53 % 200, 100, 60) for i in range(n)}
    edges = [(f"r{i}", f"k{i}", f"k{(i + 1) % n}") for i in range(n)]
    assert L.geometry(boxes, edges) == L.geometry(dict(reversed(list(boxes.items()))), edges)

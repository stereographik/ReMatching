# SPDX-License-Identifier: MIT
"""Cook logic of the Houdini SOP, run against tests/fake_hou.py (no Houdini needed):

    python tests/test_sop.py
"""
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "python"))

import fake_hou  # noqa: E402  (installs the stand-in ``hou`` module)
import meshes    # noqa: E402
from rematching_houdini import sop, transfer, core_py  # noqa: E402


def make_geo(V, F):
    """What the HDA's pre-processing hands to the Python SOP: tagged triangles."""
    g = fake_hou.Geometry()
    g.createPoints(V.tolist())
    cd = g.addAttrib("point", "Cd", "Float", 3, 1.0)
    cd.values[:] = (V - V.min(0)) / np.ptp(V, 0).max()
    pid = g.addAttrib("point", "id", "Int", 1, -1)
    pid.values[:, 0] = np.arange(len(V)) * 10
    shop = g.addAttrib("prim", "shop_materialpath", "String", 1, "")
    uv = g.addAttrib("vertex", "uv", "Float", 3, 0.0)
    for n in sop.TMP:
        g.addAttrib("prim", n, "Int", 1, 0)
    g.createPolygons(F.tolist())
    for k, n in enumerate(sop.TMP):
        g.attribs["prim"][n].values[:, 0] = F[:, k]
    shop.values[:, 0] = np.where(V[F[:, 0], 2] > 0, "/mat/top", "/mat/bottom")
    uv.values[:] = np.repeat(np.arange(len(F)), 3)[:, None] * [1.0, 0.0, 0.0] \
        + np.tile([0.0, 1.0, 2.0], len(F))[:, None] * [0.0, 1.0, 0.0]
    top = fake_hou.Group(g, "point", "top")
    top.members = set(np.nonzero(V[:, 2] > 0.5)[0].tolist())
    g.groups["point"]["top"] = top
    pg = fake_hou.Group(g, "prim", "half")
    pg.members = set(range(0, len(F), 2))
    g.groups["prim"]["half"] = pg
    return g


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("ok  ", msg)


def main():
    V, F = meshes.icosphere(4)
    target = 300
    geo = make_geo(V, F)
    node = fake_hou.Node(geo, {"target": target})
    t0 = time.perf_counter()
    sop.cook(node)
    t_first = time.perf_counter() - t0

    ref = core_py.remesh(V, F, target, corner_rows=transfer.corner_rows_for(len(F)))
    P = geo.attribs["point"]["P"].values
    check(geo.npts == len(ref.vertices), f"{geo.npts} points, same as the reference engine")
    check(np.allclose(P, ref.vertices), "positions equal the engine's output")
    check(np.array_equal(np.asarray(geo.prim_pts), ref.faces), "same oriented triangles")
    check(all(n not in geo.attribs["prim"] for n in sop.TMP), "temporary tags removed")

    cd = geo.attribs["point"]["Cd"].values
    check(np.allclose(cd, (P - V.min(0)) / np.ptp(V, 0).max(), atol=1e-12),
          "point floats blended with recipe weights (Cd is linear in P)")
    ids = geo.attribs["point"]["id"].values[:, 0]
    check(np.all(ids % 10 == 0) and np.all(ids >= 0), "point ints taken from a dominant input point")
    uv = geo.attribs["vertex"]["uv"].values
    check(len(uv) == 3 * len(ref.faces), "one uv per output vertex")
    src_tri = uv[:, 0].reshape(-1, 3)
    check(np.all(src_tri == src_tri[:, :1]), "the 3 corners of a triangle come from one input triangle")
    check(np.array_equal(src_tri[:, 0].astype(int), ref.corner_rows[:, 0] // 3),
          "vertex attributes follow corner_rows")
    shop = geo.attribs["prim"]["shop_materialpath"].values[:, 0]
    check(set(shop) == {"/mat/top", "/mat/bottom"}, "material paths carried to the output")
    check(len(geo.groups["point"]["top"].members) > 0, "point group transferred")
    check(len(geo.groups["prim"]["half"].members) > 0, "primitive group transferred")
    check(node.messages and "points" in node.messages[-1], "info message: " + node.messages[-1])

    # same topology, moved points -> cached result, output follows the input
    V2 = V * [2.0, 1.0, 1.0] + [0.0, 0.0, 3.0]
    geo2 = make_geo(V2, F)
    node.parms["target"] = target
    node._geo = geo2
    t0 = time.perf_counter()
    sop.cook(node)
    t_second = time.perf_counter() - t0
    P2 = geo2.attribs["point"]["P"].values
    check(np.allclose(P2, ref.vertices * [2.0, 1.0, 1.0] + [0.0, 0.0, 3.0]),
          f"deformed input: positions follow (cook {t_first:.2f} s -> {t_second:.2f} s, cached)")

    # Recompute When Points Move -> new result on the deformed shape
    node.parms["followpoints"] = 1
    node._geo = make_geo(V2, F)
    sop.cook(node)
    ref2 = core_py.remesh(V2, F, target, corner_rows=transfer.corner_rows_for(len(F)))
    check(np.allclose(node._geo.attribs["point"]["P"].values, ref2.vertices),
          "followpoints on: recomputed on the moved points")

    # Python engine gives the same thing as native
    node2 = fake_hou.Node(make_geo(V, F), {"target": target, "usenative": 0, "isophotic": 0.5,
                                           "resample": 1})
    sop.cook(node2)
    node3 = fake_hou.Node(make_geo(V, F), {"target": target, "usenative": 1, "isophotic": 0.5,
                                           "resample": 1})
    sop.cook(node3)
    check(np.array_equal(node2._geo.attribs["point"]["P"].values,
                         node3._geo.attribs["point"]["P"].values) and
          node2._geo.prim_pts == node3._geo.prim_pts, "Python and native engines identical in the SOP")

    # empty input -> clean error
    empty = fake_hou.Geometry()
    for n in sop.TMP:
        empty.addAttrib("prim", n, "Int", 1, 0)
    try:
        sop.cook(fake_hou.Node(empty))
        check(False, "empty input raises")
    except fake_hou.NodeError as ex:
        check(True, f"empty input raises NodeError ({ex})")
    print("all good")


if __name__ == "__main__":
    main()

# SPDX-License-Identifier: MIT
"""
Cook of the "ReMatching Remesh" SOP (the Python SOP inside the HDA).

The HDA network is

    input -> convert -> keep closed polygons -> divide (triangulate)
          -> tag triangles (__rm_a/b/c = their points) -> [this Python SOP] -> output

As in the Blender plugin, the work is split in two:

* compute (slow, cached): the ReMatching algorithm runs on the triangulated
  input. It only runs again when the settings change, the input topology
  changes (point count or triangles), or Recompute is pressed. With
  "Recompute When Points Move" on, moving points also triggers it.
* rebuild (fast, every cook): the output is made from the cached result and
  the *current* input, so positions, UVs, materials and other attributes
  follow the input live, deforming and animated inputs included.
"""

import collections
import hashlib
import time

import hou
import numpy as np

from . import engine
from . import transfer

TMP = ("__rm_a", "__rm_b", "__rm_c")
_CACHE_SIZE = 16
_cache = collections.OrderedDict()      # inner node session id -> _Entry


class _Entry:
    __slots__ = ("key", "result", "info")


# -----------------------------------------------------------------------------
#   Settings
# -----------------------------------------------------------------------------

def _hda(node):
    p = node.parent()
    return p if p is not None and p.parm("target") is not None else None


def _eval(node, name, default):
    parm = node.parm(name)
    if parm is None and _hda(node) is not None:
        parm = _hda(node).parm(name)
    return default if parm is None else parm.eval()


def read_settings(node):
    return {
        "target": max(4, int(_eval(node, "target", 1000))),
        "resample": bool(_eval(node, "resample", 0)),
        "clean": bool(_eval(node, "clean", 1)),
        "isophotic": min(1.0, max(0.0, float(_eval(node, "isophotic", 0.0)))),
        "seed": int(_eval(node, "seed", 0)),
        "maxiter": max(0, int(_eval(node, "maxiter", 200))),
        "usenative": bool(_eval(node, "usenative", 1)),
        "followpoints": bool(_eval(node, "followpoints", 0)),
        "attribs": bool(_eval(node, "transferattribs", 1)),
        "groups": bool(_eval(node, "transfergroups", 1)),
        "refresh": int(_eval(node, "refreshcount", 0)),
    }


# -----------------------------------------------------------------------------
#   Bulk attribute access (string variants are fast; tuple variants are the
#   fallback for builds that lack them)
# -----------------------------------------------------------------------------

def _get_numeric(geo, cls, name, is_float):
    kind = "Float" if is_float else "Int"
    dtype = np.float64 if is_float else np.int64
    try:
        fn = getattr(geo, f"{cls}{kind}AttribValuesAsString")
        if is_float:
            buf = fn(name, float_type=hou.numericData.Float64)
        else:
            buf = fn(name, int_type=hou.numericData.Int64)
        return np.frombuffer(buf, dtype=dtype).copy()
    except (AttributeError, TypeError):
        return np.asarray(getattr(geo, f"{cls}{kind}AttribValues")(name), dtype=dtype)


def _set_numeric(geo, cls, name, values, is_float):
    kind = "Float" if is_float else "Int"
    Cls = cls[0].upper() + cls[1:]
    if is_float:
        data = np.ascontiguousarray(values, dtype=np.float64)
    else:
        data = np.ascontiguousarray(values, dtype=np.int64)
    try:
        fn = getattr(geo, f"set{Cls}{kind}AttribValuesFromString")
        if is_float:
            fn(name, data.tobytes(), float_type=hou.numericData.Float64)
        else:
            fn(name, data.tobytes(), int_type=hou.numericData.Int64)
    except (AttributeError, TypeError):
        getattr(geo, f"set{Cls}{kind}AttribValues")(name, tuple(data.ravel().tolist()))


def _attribs_of(geo, cls):
    return {"point": geo.pointAttribs, "prim": geo.primAttribs,
            "vertex": geo.vertexAttribs}[cls]()


def _read_attribs(geo, cls, count, skip):
    """[(name, kind, size, values)] for every transferable attribute of a class."""
    out = []
    for a in _attribs_of(geo, cls):
        name = a.name()
        if name in skip or name.startswith("__rm_"):
            continue
        try:
            if a.isArrayType():
                continue
        except AttributeError:
            pass
        dt = a.dataType()
        size = a.size()
        try:
            if dt == hou.attribData.Float:
                v = _get_numeric(geo, cls, name, True).reshape(count, size)
                out.append((name, "f", size, v))
            elif dt == hou.attribData.Int:
                v = _get_numeric(geo, cls, name, False).reshape(count, size)
                out.append((name, "i", size, v))
            elif dt == hou.attribData.String and size == 1:
                v = np.asarray(getattr(geo, f"{cls}StringAttribValues")(name), dtype=object)
                out.append((name, "s", 1, v.reshape(count, 1)))
        except Exception:       # an exotic attribute must not stop the cook
            continue
    return out


def _write_attribs(geo, cls, attribs, n_out, src=None, recipe=None):
    """Write per-class values; src maps output elements to input ones, or
    recipe=(idx, w) blends point floats and picks the dominant point otherwise."""
    dom = transfer.dominant_point(*recipe) if recipe is not None else None
    skipped = []
    for name, kind, size, v in attribs:
        if n_out == 0:
            continue
        try:
            if recipe is not None and kind == "f":
                o = transfer.interpolate(v, *recipe)
            else:
                o = v[dom if recipe is not None else src]
            if kind == "s":
                getattr(geo, f"set{cls[0].upper() + cls[1:]}StringAttribValues")(
                    name, tuple(o.ravel().tolist()))
            else:
                _set_numeric(geo, cls, name, o, kind == "f")
        except Exception:
            skipped.append(name)
    return skipped


# -----------------------------------------------------------------------------
#   Input
# -----------------------------------------------------------------------------

def read_input(geo):
    n_pts = geo.intrinsicValue("pointcount")
    n_prims = geo.intrinsicValue("primitivecount")
    P = _get_numeric(geo, "point", "P", True).reshape(n_pts, 3)
    if n_prims:
        if any(geo.findPrimAttrib(n) is None for n in TMP):
            raise hou.NodeError("ReMatching: the triangle tags are missing "
                                "(the inside of the HDA was edited).")
        T = np.stack([_get_numeric(geo, "prim", n, False) for n in TMP], axis=1)
    else:
        T = np.zeros((0, 3), dtype=np.int64)
    return P, T


def _hash(*arrays):
    h = hashlib.blake2b(digest_size=16)
    for a in arrays:
        a = np.ascontiguousarray(a)
        h.update(str(a.shape).encode())
        h.update(a.tobytes())
    return h.hexdigest()


# -----------------------------------------------------------------------------
#   Cook
# -----------------------------------------------------------------------------

def _compute(P, T, s):
    engine.set_allow_native(s["usenative"])
    rows = transfer.corner_rows_for(len(T))
    with hou.InterruptableOperation("ReMatching Remesh", open_interrupt_dialog=True) as op:
        def progress(x):
            op.updateProgress(x)
        return engine.remesh(P, T, s["target"], corner_rows=rows,
                             resample=s["resample"],
                             clean_small_components=s["clean"],
                             isophotic_weight=s["isophotic"],
                             max_flat_union_iterations=s["maxiter"],
                             seed=s["seed"], progress=progress)


def cook(node):
    geo = node.geometry()
    s = read_settings(node)
    P, T = read_input(geo)

    key = (_hash(np.int64(len(P)), T),
           s["target"], s["resample"], s["clean"], s["isophotic"], s["seed"],
           s["maxiter"], s["usenative"], s["refresh"],
           _hash(P) if s["followpoints"] else None)
    sid = node.sessionId()
    entry = _cache.get(sid)
    if entry is None or entry.key != key:
        if len(T) == 0:
            raise hou.NodeError("ReMatching: the input has no closed polygons.")
        t0 = time.perf_counter()
        res = _compute(P, T, s)
        dt = time.perf_counter() - t0
        entry = _Entry()
        entry.key = key
        entry.result = res
        entry.info = (f"{len(res.vertices)} points, {len(res.faces)} triangles "
                      f"(from {len(P)} points) in {dt:.2f} s\n"
                      f"Engine: {engine.description()}")
        _cache[sid] = entry
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    _cache.move_to_end(sid)
    res = entry.result

    # ---- gather everything we transfer before the input is removed ----------
    ridx, rw = res.recipe_idx, res.recipe_w
    pt_attr = prim_attr = vtx_attr = []
    if s["attribs"]:
        pt_attr = _read_attribs(geo, "point", len(P), skip=("P",))
        prim_attr = _read_attribs(geo, "prim", len(T), skip=TMP)
        vtx_attr = _read_attribs(geo, "vertex", 3 * len(T), skip=())
    pt_groups, prim_groups = {}, {}
    if s["groups"]:
        for g in geo.pointGroups():
            m = np.zeros(len(P), dtype=bool)
            m[[p.number() for p in g.points()]] = True
            pt_groups[g.name()] = m
        for g in geo.primGroups():
            m = np.zeros(len(T), dtype=bool)
            m[[p.number() for p in g.prims()]] = True
            prim_groups[g.name()] = m

    # ---- rebuild: keep attribute definitions, detail values and groups ------
    geo.deletePrims(geo.prims(), keep_points=False)
    if geo.intrinsicValue("pointcount"):
        geo.deletePoints(geo.points())
    for n in TMP:
        a = geo.findPrimAttrib(n)
        if a is not None:
            a.destroy()

    Pout = transfer.positions(P, ridx, rw)
    tris = np.asarray(res.faces, dtype=np.int64).reshape(-1, 3)
    try:
        geo.createPoints(Pout.tolist())
    except (AttributeError, TypeError):
        for p in Pout:
            geo.createPoint().setPosition(hou.Vector3(*p))
    try:
        geo.createPolygons(tris.tolist(), True)
    except (AttributeError, TypeError):
        pts = geo.points()
        for t in tris:
            poly = geo.createPolygon()
            for i in t:
                poly.addVertex(pts[int(i)])
    _set_numeric(geo, "point", "P", Pout, True)     # full precision for 64-bit P

    skipped = []
    if s["attribs"]:
        skipped += _write_attribs(geo, "point", pt_attr, len(Pout), recipe=(ridx, rw))
        skipped += _write_attribs(geo, "prim", prim_attr, len(tris),
                                  src=transfer.source_prims(res.corner_rows))
        skipped += _write_attribs(geo, "vertex", vtx_attr, 3 * len(tris),
                                  src=transfer.source_vertices(res.corner_rows))
    if s["groups"] and (pt_groups or prim_groups):
        dom = transfer.dominant_point(ridx, rw)
        if pt_groups:
            pts = geo.points()
            for name, m in pt_groups.items():
                g = geo.findPointGroup(name)
                sel = np.nonzero(m[dom])[0]
                if g is not None and len(sel):
                    g.add([pts[i] for i in sel])
        if prim_groups:
            prims = geo.prims()
            src = transfer.source_prims(res.corner_rows)
            for name, m in prim_groups.items():
                g = geo.findPrimGroup(name)
                sel = np.nonzero(m[src])[0]
                if g is not None and len(sel):
                    g.add([prims[i] for i in sel])

    node.addMessage(entry.info.replace("\n", " - "))
    if s["usenative"] and not engine.using_native():
        node.addWarning("Native library unavailable, the (slower) Python engine was used: "
                        + str(engine.native.load_error()))
    if skipped:
        node.addWarning("Attributes not transferred: " + ", ".join(sorted(set(skipped))))
    _post_info(_hda(node), entry.info)


def _post_info(hda, text):
    """Show the last result on the HDA's Info field (after the cook, UI only)."""
    if hda is None or hda.parm("info") is None or not hou.isUIAvailable():
        return
    try:
        import hdefereval
    except ImportError:
        return

    def update():
        try:
            p = hda.parm("info")
            if p is not None and p.eval() != text:
                p.set(text)
        except Exception:       # node deleted meanwhile, read-only scene...
            pass
    hdefereval.executeDeferred(update)


def clear_cache():
    _cache.clear()

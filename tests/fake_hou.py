# SPDX-License-Identifier: MIT
"""Minimal stand-in for the parts of Houdini's ``hou`` module used by sop.py.

It only lets the cook logic (indices, attribute shapes, caching) run outside
Houdini; it does not prove the real API behaves the same way."""

import sys
import types

import numpy as np

hou = types.ModuleType("hou")


class NodeError(Exception):
    pass


class _Enum:
    def __init__(self, **kw):
        self.__dict__.update(kw)


hou.NodeError = NodeError
hou.numericData = _Enum(Float32="f32", Float64="f64", Int32="i32", Int64="i64")
hou.attribData = _Enum(Float="Float", Int="Int", String="String")
hou.isUIAvailable = lambda: False


class _Op:
    def __init__(self, *a, **k):
        self.progress = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def updateProgress(self, x):
        self.progress.append(x)


hou.InterruptableOperation = _Op


class Attrib:
    def __init__(self, geo, cls, name, dt, size, default):
        self.geo, self.cls, self._name, self.dt, self._size = geo, cls, name, dt, size
        self.default = default
        self.values = np.zeros((0, size), dtype=object if dt == "String" else
                               (np.float64 if dt == "Float" else np.int64))

    def name(self): return self._name
    def dataType(self): return self.dt
    def size(self): return self._size
    def isArrayType(self): return False
    def destroy(self): del self.geo.attribs[self.cls][self._name]

    def grow(self, n):
        add = np.empty((n, self._size), dtype=self.values.dtype)
        add[:] = self.default
        self.values = np.concatenate([self.values, add])


class Elem:
    def __init__(self, i): self.i = i
    def number(self): return self.i


class Group:
    def __init__(self, geo, kind, name):
        self.geo, self.kind, self._name, self.members = geo, kind, name, set()
    def name(self): return self._name
    def points(self): return tuple(Elem(i) for i in sorted(self.members))
    def prims(self): return self.points()
    def add(self, elems): self.members.update(e.number() for e in elems)


class Geometry:
    def __init__(self):
        self.attribs = {"point": {}, "prim": {}, "vertex": {}}
        self.prim_pts = []
        self.groups = {"point": {}, "prim": {}}
        self.npts = 0
        self.addAttrib("point", "P", "Float", 3, 0.0)

    # --- construction helpers for tests
    def addAttrib(self, cls, name, dt, size, default):
        a = Attrib(self, cls, name, dt, size, default)
        a.grow(self._count(cls))
        self.attribs[cls][name] = a
        return a

    def _count(self, cls):
        return {"point": self.npts, "prim": len(self.prim_pts),
                "vertex": sum(len(p) for p in self.prim_pts)}[cls]

    def intrinsicValue(self, n):
        return {"pointcount": self.npts, "primitivecount": len(self.prim_pts)}[n]

    def pointAttribs(self): return tuple(self.attribs["point"].values())
    def primAttribs(self): return tuple(self.attribs["prim"].values())
    def vertexAttribs(self): return tuple(self.attribs["vertex"].values())
    def findPrimAttrib(self, n): return self.attribs["prim"].get(n)
    def findPointAttrib(self, n): return self.attribs["point"].get(n)
    def pointGroups(self): return tuple(self.groups["point"].values())
    def primGroups(self): return tuple(self.groups["prim"].values())
    def findPointGroup(self, n): return self.groups["point"].get(n)
    def findPrimGroup(self, n): return self.groups["prim"].get(n)
    def points(self): return tuple(Elem(i) for i in range(self.npts))
    def prims(self): return tuple(Elem(i) for i in range(len(self.prim_pts)))

    def deletePrims(self, prims, keep_points=False):
        dead = {p.number() for p in prims}
        keep = [i for i in range(len(self.prim_pts)) if i not in dead]
        vkeep = [v for i in keep for v in range(sum(len(p) for p in self.prim_pts[:i]),
                                                sum(len(p) for p in self.prim_pts[:i + 1]))]
        for a in self.attribs["prim"].values():
            a.values = a.values[keep]
        for a in self.attribs["vertex"].values():
            a.values = a.values[vkeep]
        used = {q for i in keep for q in self.prim_pts[i]}
        old = self.prim_pts
        self.prim_pts = [old[i] for i in keep]
        for g in self.groups["prim"].values():
            g.members = {keep.index(m) for m in g.members if m in keep}
        if not keep_points:
            self.deletePoints([Elem(i) for i in range(self.npts) if i not in used])

    def deletePoints(self, pts):
        dead = {p.number() for p in pts}
        keep = [i for i in range(self.npts) if i not in dead]
        remap = {o: n for n, o in enumerate(keep)}
        for a in self.attribs["point"].values():
            a.values = a.values[keep]
        self.npts = len(keep)
        self.prim_pts = [[remap[q] for q in p] for p in self.prim_pts]
        for g in self.groups["point"].values():
            g.members = {remap[m] for m in g.members if m in remap}

    def createPoints(self, positions):
        n = len(positions)
        for a in self.attribs["point"].values():
            a.grow(n)
        self.attribs["point"]["P"].values[self.npts:] = np.asarray(positions, float)
        self.npts += n

    def createPolygons(self, polys, closed=True):
        nv = sum(len(p) for p in polys)
        for a in self.attribs["prim"].values():
            a.grow(len(polys))
        for a in self.attribs["vertex"].values():
            a.grow(nv)
        self.prim_pts += [list(map(int, p)) for p in polys]


def _mk(cls, kind):
    def get_str(self, name, float_type=None, int_type=None):
        a = self.attribs[cls][name]
        return np.ascontiguousarray(a.values, dtype=np.float64 if kind == "Float" else np.int64).tobytes()

    def set_str(self, name, data, float_type=None, int_type=None):
        a = self.attribs[cls][name]
        v = np.frombuffer(data, dtype=np.float64 if kind == "Float" else np.int64)
        a.values = v.reshape(a.values.shape).astype(a.values.dtype)
    return get_str, set_str


for _cls in ("point", "prim", "vertex"):
    _C = _cls[0].upper() + _cls[1:]
    for _k in ("Float", "Int"):
        g, s = _mk(_cls, _k)
        setattr(Geometry, f"{_cls}{_k}AttribValuesAsString", g)
        setattr(Geometry, f"set{_C}{_k}AttribValuesFromString", s)

    def _gs(self, name, _c=_cls): return tuple(self.attribs[_c][name].values[:, 0])

    def _ss(self, name, vals, _c=_cls):
        self.attribs[_c][name].values = np.asarray(vals, dtype=object).reshape(-1, 1)
    setattr(Geometry, f"{_cls}StringAttribValues", _gs)
    setattr(Geometry, f"set{_C}StringAttribValues", _ss)


class Parm:
    def __init__(self, v): self.v = v
    def eval(self): return self.v


class Node:
    _sid = 0

    def __init__(self, geo, parms=None):
        Node._sid += 1
        self._geo, self.sid, self.parms = geo, Node._sid, parms or {}
        self.messages, self.warnings = [], []
    def geometry(self): return self._geo
    def parm(self, n): return Parm(self.parms[n]) if n in self.parms else None
    def parent(self): return None
    def sessionId(self): return self.sid
    def addMessage(self, m): self.messages.append(m)
    def addWarning(self, m): self.warnings.append(m)


hou.Geometry = Geometry
sys.modules["hou"] = hou

# SPDX-License-Identifier: MIT
"""
How the remeshed surface is rebuilt from its input (NumPy only, no ``hou``).

The ReMatching result describes the output in terms of the input mesh:

* recipe_idx / recipe_w (n_out, 3): output point i is
  sum_k recipe_w[i, k] * input_point[recipe_idx[i, k]];
* corner_rows (m_out, 3): we pass the linear vertex numbers of the input
  triangles (prim * 3 + corner), so output triangle t, corner k comes from
  input vertex corner_rows[t, k], i.e. input primitive corner_rows[t, 0] // 3.

These are the same rules the Blender plugin's "build" step applies every
evaluation, which is why positions, UVs and materials follow the input live.
"""

import numpy as np


def positions(P, recipe_idx, recipe_w):
    """Output positions from the current input positions (float64)."""
    P = np.asarray(P, dtype=np.float64).reshape(-1, 3)
    if len(recipe_idx) == 0:
        return np.zeros((0, 3))
    return interpolate(P, recipe_idx, recipe_w)


def interpolate(values, recipe_idx, recipe_w):
    """Barycentric blend of per-point float values, shape (n_in, k) -> (n_out, k)."""
    v = np.asarray(values, dtype=np.float64)
    v = v.reshape(len(v), -1)
    w = np.asarray(recipe_w, dtype=np.float64)
    out = v[recipe_idx[:, 0]] * w[:, 0:1]
    out = out + v[recipe_idx[:, 1]] * w[:, 1:2]
    out = out + v[recipe_idx[:, 2]] * w[:, 2:3]
    return out


def dominant_point(recipe_idx, recipe_w):
    """Input point with the largest weight in each recipe (for ints, strings, groups)."""
    if len(recipe_idx) == 0:
        return np.zeros(0, dtype=np.int64)
    k = np.argmax(np.asarray(recipe_w), axis=1)
    return np.asarray(recipe_idx)[np.arange(len(k)), k]


def source_vertices(corner_rows):
    """Input vertex (linear number) of every output vertex, in output order."""
    return np.asarray(corner_rows, dtype=np.int64).reshape(-1)


def source_prims(corner_rows):
    """Input triangle of every output triangle."""
    cr = np.asarray(corner_rows, dtype=np.int64).reshape(-1, 3)
    return cr[:, 0] // 3 if len(cr) else np.zeros(0, dtype=np.int64)


def corner_rows_for(n_tris):
    """Rows handed to the algorithm: linear vertex numbers of the input triangles."""
    return np.arange(3 * n_tris, dtype=np.int64).reshape(-1, 3)

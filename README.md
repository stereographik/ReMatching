# ReMatching Remesh for Houdini

A Houdini SOP, **ReMatching Remesh**, that remeshes a triangulated surface to
a chosen number of points. It uses the algorithm from the paper:

> F. Maggioli, D. Baieri, E. Rodolà, S. Melzi,
> *ReMatching: Low-Resolution Representations for Scalable Shape Correspondence*,
> [arXiv:2305.09274](https://arxiv.org/abs/2305.09274).
> Reference C++ implementation: [filthynobleman/rematching](https://github.com/filthynobleman/rematching).

This repository is the Houdini port of the Blender plugin
[filthynobleman/rematching-blender-plugin](https://github.com/filthynobleman/rematching-blender-plugin).
It reuses that plugin's **engine** as is, under the MIT license: a C++17 core
with no dependencies and a Python/NumPy fallback, which give bit-identical
results. It exposes the same settings. For the same input and settings, it
produces **the same points and the same oriented triangles** as the Blender
plugin and as the `Remesh` program of the reference implementation. The
Houdini-specific part is the integration: the asset, the cook, the cache, the
attribute transfer and the shelf.

**Status: version 0.1.0, not yet tried in Houdini.** The engine and the SOP
logic are tested outside Houdini (see [Tests](#tests)). However, building the
asset and the calls to the `hou` API have not yet been run in a real Houdini.

---

## What the algorithm does

The engine follows the same steps as the reference `Remesh` application. The
names in parentheses are those of the original C++ files.

1. **Non-manifold repair** (`clean.cpp`, `MakeManifold`). When an edge is
   shared by more than two triangles, only the two largest are kept. When the
   triangles around a vertex form several fans, the vertex is split.
2. **Resampling**, optional (`preprocess.cpp`). Edges longer than
   `2·√(A / (4·N·√3))` are split at their midpoint, where A is the total area
   and N the target point count. This is repeated up to 64 times. It makes
   the mesh more even before sampling.
3. **Farthest point sampling on a geodesic Voronoi diagram** (`graph.cpp`,
   `voronoifps.cpp`). The algorithm picks a first vertex from the seed. It
   then adds, one at a time, the vertex farthest from all those already
   chosen, until the target count is reached. Distances are computed with
   Dijkstra's algorithm on the edge graph. Each vertex belongs to the Voronoi
   cell of its nearest sample. The weight of an edge depends on the
   *Isophotic Weight* setting (t):
   - t = 0: edge length, as in the reference implementation;
   - 0 < t < 1: `(1 − t)·L/L̄ + t·angle`, where L̄ is the mean edge length and
     *angle* the angle between the normals at the two endpoints (isophotic
     metric);
   - t = 1: the angle alone, with the length only breaking ties.
4. **"Flat-union" refinement** (`flatunion.cpp`, `regiondict.cpp`). As long as
   the cells do not form a valid dual mesh (for example, two neighboring cells
   that touch along several disjoint borders), samples are added where the
   problem is. This refinement stops after at most *Max Flat-Union
   Iterations* passes (200 by default). This is why the result can have a few
   more points than requested.
5. **Reconstruction** (`reconstruction.cpp`). Each sample becomes a point of
   the result. Each input triangle whose three vertices fall in three
   different cells gives an output triangle, with the orientation of the
   input triangle. Duplicates are removed.
6. **Clean-up** (`clean.cpp`, `CleanUp`). Points closer than 10⁻⁴ times the
   bounding-box diagonal are merged. Non-manifold parts are repaired a second
   time. If *Remove Small Parts* is on, parts under 1% of the total area or
   with 3 triangles or fewer are removed. If every part would be removed, the
   largest one is kept.

Besides the mesh, the engine returns how the output relates to the input:

- **a recipe for each output point**: up to 3 input points and their
  barycentric weights;
- **the source triangle of each output triangle**, with the corner-to-corner
  correspondence.

This relation is what lets the Houdini integration rebuild the output from
the live input.

---

## The SOP in Houdini

### The asset's internal network

```
input ─► convert (to polygons)
      ─► wrangle: keep only closed polygons
      ─► divide: triangulation
      ─► wrangle: record the 3 points of each triangle (__rm_a/b/c)
      ─► Python SOP: remeshing, cache, attribute transfer
      ─► output
```

Curves, open polygons, packed primitives and volumes are ignored. Polygons
with more than three sides are triangulated before the computation.

### Computation and rebuild

As in the Blender plugin, the work is done in two stages:

- **Computation** (slow, cached per node). The algorithm only runs again in
  four cases: a setting changes; the point count or the triangle list of the
  input changes; *Recompute* is pressed; or, if *Recompute When Points Move*
  is on, an input point moves.
- **Rebuild** (fast, every cook). The output is rebuilt from the cached
  result and the **current** input. Positions therefore follow a deforming or
  animated input without a new computation. The Blender plugin does not
  support animation.

The cache lives in memory, with at most 16 entries. It is lost when the
session closes: when the `.hip` file is reopened, the computation runs again
on the first cook. For a heavy mesh, put a *File Cache* after the node.

### Data transfer

| Data | Rule |
|---|---|
| `P` and float point attributes (Cd, N, pscale…) | weighted average of the recipe's input points, with their barycentric weights |
| Integer or string point attributes | value of the input point with the largest weight |
| Vertex attributes (uv…) | copied from the matching corner of the source input triangle |
| Primitive attributes (`shop_materialpath`, `name`…) | copied from the source input triangle |
| Detail attributes | unchanged |
| Point groups | membership of the input point with the largest weight |
| Primitive groups | membership of the source input triangle |
| Array attributes, edge and vertex groups | not transferred |

Vertex attributes follow the same rule as in the Blender plugin. An output
UV is therefore the value of an input corner located in the same Voronoi
cell, not a value interpolated at the exact position of the point.
Interpolated normals are not renormalized. Add a *Normal SOP* after the node
if needed.

### Parameters

| Parameter | Blender equivalent | Default | Effect |
|---|---|---|---|
| Target Points | Target Vertices | 1000 | target point count (minimum 4). The result can have a few more. |
| Uniform Resampling | Uniform Resampling | off | step 2 above |
| Remove Small Parts | Remove Small Parts | on | removal of small parts in step 6 |
| Isophotic Weight | Isophotic Weight | 0 | metric of step 3, between 0 and 1 |
| Recompute | Refresh button | — | forces a new computation |
| Info | info box | — | point and triangle counts, input point count, computation time, engine used |
| *Advanced* › Recompute When Points Move | — | off | recomputes when points move, not only when the topology changes |
| *Advanced* › Use Native Library | add-on preference | on | C++ engine if the library loads, otherwise the Python engine |
| *Advanced* › Seed | — | 0 | choice of the first sample |
| *Advanced* › Max Flat-Union Iterations | — | 200 | limit of step 4 |
| *Advanced* › Transfer Attributes / Transfer Groups | — | on | turns the data transfer on or off |

The node also reports the result in its messages, and warns when it had to
use the Python engine or skipped an attribute.

---

## Installation (Houdini 20.5 / 21)

1. Clone or download this repository, for example into
   `C:/Houdini/packages/rematching`.
2. Copy `rematching.json` into the `packages` folder of your Houdini
   preferences (for example `Documents/houdini21.0/packages/`). In that file,
   set the value of `REMATCHING` to the folder from step 1.
3. Start Houdini, then show the shelf: **+ › Shelves › ReMatching**.
4. Click **ReMatching Remesh**. On first use, the asset is written to
   `otls/rematching_remesh.hda` and installed, then the node is placed on the
   selected geometry. After that, the node is also available in the Tab menu,
   under **Polygon › ReMatching Remesh**.

To write the asset without the UI: `hython scripts/build_hda.py [output.hda]`.
With an Indie or Apprentice license, the asset is written as `.hdalc` or
`.hdanc`. The shelf's **Rebuild Asset** button writes the asset again, for
example after updating the repository.

### Native library

Prebuilt binaries are provided in `python/rematching_houdini/lib/`:

- `rematching_native.dll` for Windows x64, built with MinGW-w64, statically
  linked, with no dependency other than system DLLs;
- `librematching_native.so` for Linux x64.

On macOS, or to rebuild:

```
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
```

The result is copied automatically into `python/rematching_houdini/lib/`.
The build disables FMA contraction and aggressive math optimizations, so that
it stays identical to the Python engine. Without the library, the Python
engine takes over: same result, but slower (Houdini ships NumPy).

---

## Repository layout

```
rematching.json                     Houdini package file
python/rematching_houdini/
    core_py.py                      Python/NumPy engine          ┐
    native.py                       ctypes binding of the C++    │ taken unchanged
                                    engine                       │ from the Blender
    engine.py                       engine selection             ┘ plugin
    lib/                            prebuilt native libraries
    sop.py                          Python SOP cook: reading, cache, rebuild
    transfer.py                     rebuild rules (pure NumPy, no hou)
    hda_builder.py                  asset builder (parameters, network, help)
    shelf.py                        shelf tools
toolbar/rematching.shelf            "ReMatching" shelf
scripts/build_hda.py                builds the asset with hython
otls/                               location of the generated asset (ignored by git)
native/                             C++17 sources and C header (rm_remesh API)
CMakeLists.txt                      native library build
tests/                              tests that run without Houdini
```

## Tests

```
python tests/test_parity.py --quick   # C++ and Python engines bit-identical
python tests/test_sop.py              # SOP logic with a stand-in hou module
```

`test_parity.py` compares the two engines on procedural meshes, including
degenerate and non-manifold ones, for several combinations of settings: 168
out of 168 cases are identical with the Linux library.

`test_sop.py` checks five things: the SOP's output equals the engine's;
attributes and groups are transferred correctly; the output follows a
deformed input without a new computation; the computation runs again when
*Recompute When Points Move* is on; an empty input gives a clear error.

The stand-in `hou` module checks the logic, not the real API. Tests inside
Houdini are still to be done, as is running the Windows DLL, which could not
be executed when it was built.

## License and credits

The code is under the MIT license (see `LICENSE`). The engine (`core_py.py`,
`native.py`, `engine.py`, `native/`) comes from the ReMatching Blender plugin
(MIT), itself derived from Filippo Maggioli's reference implementation (MIT).
Their original licenses are included: `LICENSE.blender-plugin` and
`LICENSE.rematching`.

To cite the algorithm: Maggioli, Baieri, Rodolà, Melzi, *ReMatching:
Low-Resolution Representations for Scalable Shape Correspondence*,
arXiv:2305.09274.

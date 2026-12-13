# SPDX-License-Identifier: MIT
"""
ReMatching Remesh for Houdini.

Houdini port of the ReMatching Blender plugin
(https://github.com/filthynobleman/rematching-blender-plugin), built on the
same engine: the remeshing algorithm of

    F. Maggioli, D. Baieri, E. Rodola, S. Melzi,
    "ReMatching: Low-Resolution Representations for Scalable Shape Correspondence"
    https://arxiv.org/abs/2305.09274

core_py.py, native.py, engine.py and native/ come unchanged from the Blender
plugin (MIT). sop.py, transfer.py, hda_builder.py and shelf.py are the
Houdini integration.
"""

__version__ = "0.1.0"

# SPDX-License-Identifier: MIT
"""Shelf tools of the ReMatching shelf (toolbar/rematching.shelf)."""

import hou

from . import hda_builder


def remesh_tool(kwargs):
    """Drop a ReMatching Remesh SOP, like any SOP tool (building the HDA if needed)."""
    hda_builder.ensure_installed()
    import soptoolutils
    return soptoolutils.genericTool(kwargs, hda_builder.TYPE_NAME)


def rebuild_hda(kwargs=None):
    path = hda_builder.build()
    if hou.isUIAvailable():
        hou.ui.displayMessage("ReMatching Remesh asset written to:\n" + path)
    return path

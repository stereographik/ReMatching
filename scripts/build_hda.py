# SPDX-License-Identifier: MIT
"""
Build the ReMatching Remesh asset without the Houdini UI:

    hython scripts/build_hda.py [output.hda]

Default output: otls/rematching_remesh.hda (picked up by the package).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))

from rematching_houdini import hda_builder  # noqa: E402

path = hda_builder.build(sys.argv[1] if len(sys.argv) > 1 else None, install=False)
print("written:", path)

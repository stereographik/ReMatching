# SPDX-License-Identifier: MIT
"""
Builds the "ReMatching Remesh" SOP digital asset (rematching_remesh.hda).

Run once, from the shelf tool, the Python Shell, or the command line:

    hython scripts/build_hda.py [output.hda]
"""

import os

import hou

TYPE_NAME = "rematching_remesh"
LABEL = "ReMatching Remesh"
ICON = "SOP_remesh"

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def _extension():
    """Apprentice and Indie licenses can only write .hdanc / .hdalc assets."""
    try:
        cat = hou.licenseCategory()
        if cat == hou.licenseCategoryType.Apprentice:
            return ".hdanc"
        if cat == hou.licenseCategoryType.Indie:
            return ".hdalc"
    except Exception:
        pass
    return ".hda"


DEFAULT_PATH = os.path.join(ROOT, "otls", "rematching_remesh" + _extension()).replace("\\", "/")

COOK_CODE = '''\
# ReMatching Remesh - the work is done by the rematching_houdini package.
node = hou.pwd()
try:
    import rematching_houdini.sop as _rm
except ImportError as ex:
    raise hou.NodeError("ReMatching: the rematching_houdini package is not installed "
                        "(see its README, Houdini package file rematching.json): %s" % ex)
_rm.cook(node)
'''

KEEP_POLYS = '''\
// Only closed polygons are remeshed.
if (primintrinsic(0, "typename", @primnum) != "Poly" || !primintrinsic(0, "closed", @primnum))
    removeprim(0, @primnum, 0);
'''

TAG_TRIS = '''\
// Points of every triangle, read in bulk by the Python SOP.
if (primvertexcount(0, @primnum) != 3) {
    removeprim(0, @primnum, 0);
} else {
    i@__rm_a = primpoint(0, @primnum, 0);
    i@__rm_b = primpoint(0, @primnum, 1);
    i@__rm_c = primpoint(0, @primnum, 2);
}
'''

TOOLS_SHELF = '''<?xml version="1.0" encoding="UTF-8"?>
<shelfDocument>
  <tool name="$HDA_DEFAULT_TOOL" label="$HDA_LABEL" icon="$HDA_ICON">
    <toolMenuContext name="viewer">
      <contextNetType>SOP</contextNetType>
    </toolMenuContext>
    <toolMenuContext name="network">
      <contextOpType>$HDA_TABLE_AND_NAME</contextOpType>
    </toolMenuContext>
    <toolSubmenu>Polygon</toolSubmenu>
    <script scriptType="python"><![CDATA[import soptoolutils
soptoolutils.genericTool(kwargs, '$HDA_NAME')]]></script>
  </tool>
</shelfDocument>
'''

HELP = '''= ReMatching Remesh =

"""Remeshes a surface to a target number of points with the ReMatching algorithm."""

Port to Houdini of the ReMatching Blender plugin
(github.com/filthynobleman/rematching-blender-plugin). Both run the same code
and give the same points and oriented triangles as the reference C++ program.

The input is converted to polygons and triangulated; only closed polygons are
remeshed. The result is computed once and cached: it is computed again when
the settings, the number of points or the triangles of the input change, or
when you press __Recompute__. Between two computations the output is rebuilt
from the live input, so it follows deformation and animation, and point,
vertex and primitive attributes (UVs, materials, colors...) and groups are
carried over.

@parameters

Target Points:
    Desired number of points. The result can have a few more, to keep the
    topology of the input.

Uniform Resampling:
    Split long edges first, for a more even result.

Remove Small Parts:
    Remove the parts of the result under 1% of the total area or with 3
    triangles or fewer.

Isophotic Weight:
    0 places points evenly; towards 1 they concentrate where the surface
    curves (isophotic metric).

Recompute:
    Run the algorithm again now.

Info:
    Size of the last result, computation time and engine used.

Recompute When Points Move:
    Off (default, as in Blender): only topology changes trigger a computation
    and the output follows moving points. On: moving points also triggers a
    computation (slow on animated input).

Use Native Library:
    Use the compiled C++ engine when it is available; otherwise the Python
    engine runs. Both give identical results.

Seed:
    Seed of the first farthest-point sample.

Max Flat-Union Iterations:
    Limit of the refinement step that adds samples until the Voronoi regions
    form a valid triangle mesh.

Transfer Attributes:
    Point attributes are blended with the barycentric weights of each output
    point (integers and strings take the dominant input point); vertex and
    primitive attributes come from the input triangle each output triangle
    comes from.

Transfer Groups:
    Point and primitive groups, with the same rules.

@related

- [Node:sop/remesh]

== Reference ==

F. Maggioli, D. Baieri, E. Rodola, S. Melzi,
_ReMatching: Low-Resolution Representations for Scalable Shape Correspondence_,
arXiv:2305.09274. Reference implementation: github.com/filthynobleman/rematching
'''


def _parm_templates():
    T = []
    t = hou.IntParmTemplate("target", "Target Points", 1, default_value=(1000,),
                            min=4, max=100000, min_is_strict=True)
    t.setHelp("Desired number of points. The result can have a few more, to keep the topology.")
    T.append(t)
    t = hou.ToggleParmTemplate("resample", "Uniform Resampling", default_value=False)
    t.setHelp("Split long edges first, for a more even result.")
    T.append(t)
    t = hou.ToggleParmTemplate("clean", "Remove Small Parts", default_value=True)
    t.setHelp("Remove parts under 1% of the total area or with 3 triangles or fewer.")
    T.append(t)
    t = hou.FloatParmTemplate("isophotic", "Isophotic Weight", 1, default_value=(0.0,),
                              min=0.0, max=1.0, min_is_strict=True, max_is_strict=True)
    t.setHelp("How much points concentrate on curved areas.")
    T.append(t)
    T.append(hou.SeparatorParmTemplate("sep1"))
    t = hou.ButtonParmTemplate("recompute", "Recompute")
    t.setScriptCallback("n = kwargs['node']; n.parm('refreshcount').set(n.evalParm('refreshcount') + 1)")
    t.setScriptCallbackLanguage(hou.scriptLanguage.Python)
    t.setHelp("Run the algorithm again now.")
    T.append(t)
    t = hou.StringParmTemplate("info", "Info", 1, default_value=("Not computed yet",))
    t.setTags({"editor": "1", "editorlines": "2-3"})
    t.setHelp("Last result (read only).")
    T.append(t)
    t = hou.IntParmTemplate("refreshcount", "Refresh Count", 1, default_value=(0,))
    t.hide(True)
    T.append(t)

    adv = hou.FolderParmTemplate("advanced", "Advanced", folder_type=hou.folderType.Collapsible)
    t = hou.ToggleParmTemplate("followpoints", "Recompute When Points Move", default_value=False)
    t.setHelp("Off: only topology changes trigger a computation and the output follows "
              "moving points. On: moving points trigger a computation too.")
    adv.addParmTemplate(t)
    adv.addParmTemplate(hou.ToggleParmTemplate("usenative", "Use Native Library", default_value=True))
    adv.addParmTemplate(hou.IntParmTemplate("seed", "Seed", 1, default_value=(0,), min=0, max=100))
    adv.addParmTemplate(hou.IntParmTemplate("maxiter", "Max Flat-Union Iterations", 1,
                                            default_value=(200,), min=0, max=1000, min_is_strict=True))
    adv.addParmTemplate(hou.ToggleParmTemplate("transferattribs", "Transfer Attributes", default_value=True))
    adv.addParmTemplate(hou.ToggleParmTemplate("transfergroups", "Transfer Groups", default_value=True))
    T.append(adv)
    return T


# Parameters the inner Python SOP reads (as channel references, so that a change
# on the HDA always dirties it). "info" and the button are not referenced.
_LINKED = ("target", "resample", "clean", "isophotic", "refreshcount", "followpoints",
           "usenative", "seed", "maxiter", "transferattribs", "transfergroups")


def _flat(templates):
    for t in templates:
        if isinstance(t, hou.FolderParmTemplate):
            for c in _flat(t.parmTemplates()):
                yield c
        else:
            yield t


def _set_class(wrangle, token, index):
    p = wrangle.parm("class")
    try:
        p.set(token)
    except Exception:
        p.set(index)


def _build_contents(sub):
    inp = sub.indirectInputs()[0]

    conv = sub.createNode("convert", "to_polygons")
    conv.setInput(0, inp)

    keep = sub.createNode("attribwrangle", "keep_closed_polygons")
    keep.setInput(0, conv)
    _set_class(keep, "primitive", 1)
    keep.parm("snippet").set(KEEP_POLYS)

    div = sub.createNode("divide", "triangulate")
    div.setInput(0, keep)
    for name, value in (("convex", 1), ("numsides", 3)):
        if div.parm(name) is not None:
            div.parm(name).set(value)

    tag = sub.createNode("attribwrangle", "tag_triangles")
    tag.setInput(0, div)
    _set_class(tag, "primitive", 1)
    tag.parm("snippet").set(TAG_TRIS)

    py = sub.createNode("python", "remesh")
    py.setInput(0, tag)
    py.parm("python").set(COOK_CODE)
    ptg = py.parmTemplateGroup()
    for t in _flat(_parm_templates()):
        if t.name() in _LINKED:
            c = t.clone()
            c.hide(False)
            ptg.append(c)
    py.setParmTemplateGroup(ptg)
    for name in _LINKED:
        py.parm(name).setExpression('ch("../%s")' % name, hou.exprLanguage.Hscript)

    out = sub.createNode("output", "output0")
    out.setInput(0, py)
    out.setDisplayFlag(True)
    try:
        out.setRenderFlag(True)
    except AttributeError:
        pass
    sub.layoutChildren()
    return py


def build(path=None, install=True):
    """Create the HDA file and return its path."""
    path = (path or DEFAULT_PATH).replace("\\", "/")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = hou.node("/obj").createNode("geo", "rematching_build_tmp")
    try:
        for c in tmp.children():
            c.destroy()
        sub = tmp.createNode("subnet", TYPE_NAME)
        # Interface first, so the references of the inner node resolve.
        sub_ptg = sub.parmTemplateGroup()
        for t in _parm_templates():
            sub_ptg.append(t)
        sub.setParmTemplateGroup(sub_ptg)
        ptg = hou.ParmTemplateGroup(tuple(_parm_templates()))
        _build_contents(sub)

        node = sub.createDigitalAsset(name=TYPE_NAME, hda_file_name=path,
                                      description=LABEL, min_num_inputs=1,
                                      max_num_inputs=1, ignore_external_references=True)
        defn = node.type().definition()
        defn.setParmTemplateGroup(ptg)
        defn.setIcon(ICON)
        defn.setComment("ReMatching remeshing (Maggioli et al., arXiv:2305.09274)")
        defn.addSection("Tools.shelf", TOOLS_SHELF)
        defn.addSection("Help", HELP)
        defn.updateFromNode(node)
    finally:
        tmp.destroy()
    if install:
        hou.hda.installFile(path)
    return path


def node_type():
    return hou.nodeType(hou.sopNodeTypeCategory(), TYPE_NAME)


def ensure_installed():
    """Install the HDA, building it first if the file does not exist."""
    if node_type() is not None:
        return
    if not os.path.isfile(DEFAULT_PATH):
        build(DEFAULT_PATH)
    else:
        hou.hda.installFile(DEFAULT_PATH)

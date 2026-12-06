# SPDX-License-Identifier: GPL-3.0-or-later
# StepOUT - SubD to NURBS / STEP for Blender
# https://github.com/tretbootskipper/stepOUT

"""StepOUT: preview of the NURBS faces in Blender (one colour per face, face borders as wire)."""
import bpy, colorsys
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.TopLoc import TopLoc_Location
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_EDGE, TopAbs_REVERSED
from OCP.TopoDS import TopoDS

def _s(cls, n):
    return getattr(cls, n, None) or getattr(cls, n + "_s")

COLL = "StepOUT Preview"
NCOL = 12

def _collection():
    c = bpy.data.collections.get(COLL)
    if c is None:
        c = bpy.data.collections.new(COLL)
    scn = bpy.context.scene
    if c.name not in scn.collection.children and c not in scn.collection.children_recursive:
        scn.collection.children.link(c)
    return c

def _materials():
    mats = []
    for i in range(NCOL):
        n = f"StepOUT_Face_{i:02d}"; m = bpy.data.materials.get(n)
        if m is None:
            m = bpy.data.materials.new(n)
            r, g, b = colorsys.hsv_to_rgb((i * 0.618) % 1.0, 0.45, 0.95)
            m.diffuse_color = (r, g, b, 1.0); m.roughness = 0.4
        mats.append(m)
    return mats

def _replace(name, data):
    old = bpy.data.objects.get(name)
    if old is not None:
        od = old.data; bpy.data.objects.remove(old, do_unlink=True)
        if od is not None and od.users == 0: bpy.data.meshes.remove(od)
    ob = bpy.data.objects.new(name, data); _collection().objects.link(ob); return ob

def show(shape, name, lin_defl=0.01, ang_defl=0.25, edge_samples=24, edges=True):
    BRepMesh_IncrementalMesh(shape, lin_defl, False, ang_defl, True)
    verts, faces, fidx = [], [], []
    ex = TopExp_Explorer(shape, TopAbs_FACE); k = 0
    while ex.More():
        f = _s(TopoDS, "Face")(ex.Current()); loc = TopLoc_Location()
        tri = _s(BRep_Tool, "Triangulation")(f, loc)
        if tri is not None:
            tr = loc.Transformation(); base = len(verts)
            for i in range(1, tri.NbNodes() + 1):
                p = tri.Node(i).Transformed(tr); verts.append((p.X(), p.Y(), p.Z()))
            rev = f.Orientation() == TopAbs_REVERSED
            for i in range(1, tri.NbTriangles() + 1):
                a, b, c = tri.Triangle(i).Get()
                faces.append((base + a - 1, base + c - 1, base + b - 1) if rev else (base + a - 1, base + b - 1, base + c - 1))
                fidx.append(k)
        k += 1; ex.Next()
    me = bpy.data.meshes.new(name); me.from_pydata(verts, [], faces); pass
    mats = _materials()
    for m in mats: me.materials.append(m)
    me.polygons.foreach_set("material_index", [(i * 7) % NCOL for i in fidx])
    me.polygons.foreach_set("use_smooth", [True] * len(faces))
    attr = me.attributes.new("nurbs_face", "INT", "FACE"); attr.data.foreach_set("value", fidx)
    me.update()
    ob = _replace(name, me)
    # face borders
    ev, ee = [], []
    ex = TopExp_Explorer(shape, TopAbs_EDGE)
    while edges and ex.More():
        e = _s(TopoDS, "Edge")(ex.Current())
        if not _s(BRep_Tool, "Degenerated")(e):
            c = BRepAdaptor_Curve(e); a, b = c.FirstParameter(), c.LastParameter(); base = len(ev)
            for i in range(edge_samples + 1):
                p = c.Value(a + (b - a) * i / edge_samples); ev.append((p.X(), p.Y(), p.Z()))
                if i: ee.append((base + i - 1, base + i))
        ex.Next()
    if not edges:
        old = bpy.data.objects.get(name + "_Edges")
        if old is not None:
            od = old.data; bpy.data.objects.remove(old, do_unlink=True)
            if od is not None and od.users == 0: bpy.data.meshes.remove(od)
        return ob, None, k
    em = bpy.data.meshes.new(name + "_Edges"); em.from_pydata(ev, ee, []); em.update()
    eo = _replace(name + "_Edges", em); eo.show_in_front = True; eo.hide_select = True
    return ob, eo, k

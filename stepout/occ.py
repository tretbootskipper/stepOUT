# SPDX-License-Identifier: GPL-3.0-or-later
# StepOUT - SubD to NURBS / STEP for Blender
# https://github.com/tretbootskipper/stepOUT

"""StepOUT: Blender object (modifier stack) -> OpenCascade shape."""
import bpy
from . import core as sc
from OCP.collections import Array2_gp_Pnt
from OCP.gp import gp_Pnt, gp_Trsf, gp_Ax2, gp_Dir
from OCP.Geom import Geom_BezierSurface
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace, BRepBuilderAPI_Sewing, BRepBuilderAPI_MakeSolid,
                                BRepBuilderAPI_MakePolygon, BRepBuilderAPI_Transform)
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse, BRepAlgoAPI_Common
from OCP.TopoDS import TopoDS, TopoDS_Compound
from OCP.BRep import BRep_Builder
from OCP.TopAbs import TopAbs_SHELL
from OCP.ShapeFix import ShapeFix_Solid

def _s(cls, n):
    return getattr(cls, n, None) or getattr(cls, n + "_s")


from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_WIRE, TopAbs_SOLID, TopAbs_EDGE
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeFilling
from OCP.GeomAbs import GeomAbs_C0

def _iter(shape, t):
    e = TopExp_Explorer(shape, t)
    while e.More():
        yield e.Current(); e.Next()

def _list(lst):
    try:
        return list(lst)
    except TypeError:
        from OCP.TopTools import TopTools_ListIteratorOfListOfShape
        it = TopTools_ListIteratorOfListOfShape(lst); out = []
        while it.More(): out.append(it.Value()); it.Next()
        return out

def is_solid(shape):
    return any(True for _ in _iter(shape, TopAbs_SOLID))

def cap_faces(shell, tol=1e-4):
    """Cap faces for all closed free boundaries (planar, otherwise filling)."""
    fb = ShapeAnalysis_FreeBounds(shell, tol)
    caps = []
    for w in _iter(fb.GetClosedWires(), TopAbs_WIRE):
        w = _s(TopoDS, "Wire")(w)
        mf = BRepBuilderAPI_MakeFace(w, True)
        if mf.IsDone():
            caps.append(mf.Face()); continue
        fill = BRepOffsetAPI_MakeFilling()
        for e in _iter(w, TopAbs_EDGE):
            fill.Add(_s(TopoDS, "Edge")(e), GeomAbs_C0)
        fill.Build()
        if not fill.IsDone():
            raise RuntimeError("could not create a cap for the open boundary")
        caps.append(fill.Shape())
    return caps

def boolean_open(shell, tool, op):
    """Boolean on an open shell like Blender: cap temporarily, compute, remove the cap."""
    caps = cap_faces(shell)
    # sew shell + caps; sewing may replace the cap faces by copies, so follow its history
    sew = BRepBuilderAPI_Sewing(1e-4)
    for f in _iter(shell, TopAbs_FACE): sew.Add(f)
    for c in caps: sew.Add(c)
    sew.Perform()
    sewn_caps = []
    for c in caps:
        for cf in _iter(c, TopAbs_FACE):
            m = sew.Modified(cf)
            sewn_caps.append(m if not m.IsNull() else cf)
    solid, free = _solids_from(sew.SewedShape(), sew.NbFreeEdges())
    if free or not is_solid(solid):
        raise RuntimeError(f"capping failed ({free} free edges)")
    b = op(solid, tool); b.Build()
    if not b.IsDone():
        raise RuntimeError("boolean on capped body failed")
    res = b.Shape()
    drop = []
    for cf in sewn_caps:
        for g in _iter(cf, TopAbs_FACE):
            drop.append(g); drop.extend(_list(b.Modified(g)))
    allf = list(_iter(res, TopAbs_FACE))
    keep = [f for f in allf if not any(f.IsSame(d) for d in drop)]
    if len(keep) == len(allf):
        raise RuntimeError("the temporary cap could not be removed again")
    out, free = sew_faces(keep)
    return out, len(caps)

def fuse_all(shape):
    """Fuse a multi-part cutter (compound of solids) into one body."""
    sols = list(_iter(shape, TopAbs_SOLID))
    if len(sols) < 2:
        return shape
    import OCP.collections as C
    a = C.List_TopoDS_Shape(); a.Append(sols[0]); t = C.List_TopoDS_Shape()
    for x in sols[1:]: t.Append(x)
    fu = BRepAlgoAPI_Fuse(); fu.SetArguments(a); fu.SetTools(t); fu.Build()
    return fu.Shape() if fu.IsDone() else shape

def check_valid(shape, detail=False):
    """True = valid; 'warn' = faces and shells valid and closed, only the solid check fails;
    False = empty or broken."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_SHELL as _SH
    if not any(True for _ in _iter(shape, TopAbs_FACE)):
        return False
    if BRepCheck_Analyzer(shape).IsValid():
        return True
    if not detail:
        return False
    for f in _iter(shape, TopAbs_FACE):
        if not BRepCheck_Analyzer(f).IsValid():
            return False
    for sh in _iter(shape, _SH):
        if not BRepCheck_Analyzer(sh).IsValid() or not _s(BRep_Tool, "IsClosed")(sh):
            return False
    return "warn"

def solidify_shape(shape, m, o):
    """Rebuild Blender Solidify: thickness offset of the NURBS shell (exact normal offset)."""
    from OCP.BRepOffset import BRepOffset_MakeOffset, BRepOffset_Skin
    from OCP.GeomAbs import GeomAbs_Arc
    if m.use_rim_only or not m.use_rim or m.solidify_mode != "EXTRUDE":
        raise Unsupported(f"Solidify '{m.name}': only mode Simple with rim")
    sc_ = max(o.matrix_world.to_scale())
    th = m.thickness * sc_
    if is_solid(shape):
        raise Unsupported(f"Solidify '{m.name}' on a closed body")
    # Blender: offset -1 -> full thickness against the normal, +1 -> along the normal, 0 -> centred
    d = th * (1 + m.offset) / 2 if not m.use_flip_normals else -th * (1 + m.offset) / 2
    d_in = th - abs(d)
    sign = 1.0 if m.offset > 0 else -1.0
    if m.use_flip_normals: sign = -sign
    if abs(m.offset) < 0.999:
        raise Unsupported(f"Solidify '{m.name}': Offset {m.offset} (only -1/+1)")
    mo = BRepOffset_MakeOffset()
    mo.Initialize(shape, sign * th, 1e-4, BRepOffset_Skin, False, False, GeomAbs_Arc, True)
    mo.MakeOffsetShape()
    if not mo.IsDone():
        raise Unsupported(f"Solidify '{m.name}': offset failed ({mo.Error()})")
    r = mo.Shape()
    if not check_valid(r):
        raise Unsupported(f"Solidify '{m.name}': result invalid")
    return r

def _edge_angles(shape):
    """-> list (edge, angle between the face normals in degrees) for edges with 2 faces."""
    from OCP.TopExp import TopExp
    from OCP.TopAbs import TopAbs_EDGE
    import OCP.collections as C
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepGProp import BRepGProp_Face
    from OCP.BRep import BRep_Tool
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCP.gp import gp_Vec
    import math
    mp = None
    for nm in ("IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher",):
        mp = getattr(C, nm, None)
    if mp is None:
        cands = [n for n in dir(C) if n.startswith("IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape")]
        mp = getattr(C, cands[0])
    m = mp()
    _s(TopExp, "MapShapesAndAncestors")(shape, TopAbs_EDGE, TopAbs_FACE, m)
    out = []
    for i in range(1, m.Extent() + 1):
        e = _s(TopoDS, "Edge")(m.FindKey(i)); fl = _list(m.FindFromIndex(i))
        if len(fl) != 2 or _s(BRep_Tool, "Degenerated")(e):
            continue
        c = BRepAdaptor_Curve(e); pm = c.Value(0.5 * (c.FirstParameter() + c.LastParameter()))
        ns = []
        for f in fl:
            f = _s(TopoDS, "Face")(f)
            srf = _s(BRep_Tool, "Surface")(f)
            pr = GeomAPI_ProjectPointOnSurf(pm, srf)
            if not pr.NbPoints(): break
            u, v = pr.LowerDistanceParameters()
            P = gp_Pnt(); n = gp_Vec(); BRepGProp_Face(f).Normal(u, v, P, n)
            if n.Magnitude() < 1e-12: break
            ns.append(n.Normalized())
        if len(ns) == 2:
            out.append((e, math.degrees(ns[0].Angle(ns[1]))))
    return out

def bevel_shape(shape, m, o):
    """Bevel after Subdivision: 1 segment -> chamfer, otherwise fillet; limit angle/none."""
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
    import math
    if m.limit_method not in ("ANGLE", "NONE") or m.affect != "EDGES":
        raise Unsupported(f"Bevel '{m.name}': limit method {m.limit_method} after Subdivision")
    w = m.width * max(o.matrix_world.to_scale())
    lim = math.degrees(m.angle_limit) if m.limit_method == "ANGLE" else 0.5
    edges = [e for e, a in _edge_angles(shape) if a > lim]
    if not edges:
        return shape, 0
    mk = BRepFilletAPI_MakeChamfer(shape) if m.segments == 1 else BRepFilletAPI_MakeFillet(shape)
    for e in edges:
        mk.Add(w, e)
    mk.Build()
    if not mk.IsDone():
        raise Unsupported(f"Bevel '{m.name}': chamfer/fillet on {len(edges)} edges failed")
    r = mk.Shape()
    if not check_valid(r):
        raise Unsupported(f"Bevel '{m.name}': result invalid")
    return r, len(edges)

IGNORE = {"NODES", "PARTICLE_SYSTEM", "WEIGHTED_NORMAL", "TRIANGULATE"}
log = []

def evaluated_until(o, stop_idx):
    """Mesh after modifiers [0, stop_idx) in world coordinates."""
    mods = list(o.modifiers); saved = [m.show_viewport for m in mods]
    dg = bpy.context.evaluated_depsgraph_get()
    try:
        for m in mods[stop_idx:]: m.show_viewport = False
        dg.update(); ev = o.evaluated_get(dg); me = ev.to_mesh(); mw = o.matrix_world
        V = [tuple(mw @ v.co) for v in me.vertices]; F = [tuple(p.vertices) for p in me.polygons]
        ev.to_mesh_clear()
    finally:
        for m, s in zip(mods, saved): m.show_viewport = s
        dg.update()
    return V, F

def _inside_out(sol):
    """Inside-out body: a point far outside its bounds classifies as 'inside'."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.TopAbs import TopAbs_IN
    b = Bnd_Box(); _s(BRepBndLib, "Add")(sol, b); q = b.CornerMax()
    far = gp_Pnt(q.X() + 1000.0, q.Y() + 1000.0, q.Z() + 1000.0)
    return BRepClass3d_SolidClassifier(sol, far, 1e-6).State() == TopAbs_IN

def sew_faces(faces, tol=1e-4):
    """Sew; every closed shell becomes its own solid (several parts -> compound)."""
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_SHELL as _SH
    sew = BRepBuilderAPI_Sewing(tol)
    for f in faces: sew.Add(f)
    sew.Perform()
    return _solids_from(sew.SewedShape(), sew.NbFreeEdges())

def _solids_from(sh, free):
    """Closed sewn result -> one solid per closed shell (several -> compound); open -> as is."""
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_SHELL as _SH
    if free:
        return sh, free
    shells = []
    e = TopExp_Explorer(sh, _SH)
    while e.More(): shells.append(_s(TopoDS, "Shell")(e.Current())); e.Next()
    if not shells:
        return sh, free
    solids = []
    from OCP.ShapeFix import ShapeFix_Shell
    for shl in shells:
        fsh = ShapeFix_Shell(shl); fsh.FixFaceOrientation(shl); shl = fsh.Shell()
        fx = ShapeFix_Solid(BRepBuilderAPI_MakeSolid(shl).Solid()); fx.Perform(); sol = fx.Solid()
        from OCP.GProp import GProp_GProps
        from OCP.BRepGProp import BRepGProp
        if _inside_out(sol):
            sol = BRepBuilderAPI_MakeSolid(_s(TopoDS, "Shell")(shl.Reversed())).Solid()
        solids.append(sol)
    if len(solids) == 1:
        return solids[0], 0
    cb = BRep_Builder(); c = TopoDS_Compound(); cb.MakeCompound(c)
    for so_ in solids: cb.Add(c, so_)
    return c, 0

def _bez(B):
    A = Array2_gp_Pnt(1, 4, 1, 4)
    for i in range(4):
        for j in range(4): A.SetValue(i + 1, j + 1, gp_Pnt(*B[i][j]))
    return Geom_BezierSurface(A)

def region_surface(reg, tol=1e-6):
    """Rectangle of Bezier patches -> one B-spline surface (exact, knots removed where C2)."""
    from OCP.collections import Array2_Geom_BezierSurface
    from OCP.GeomConvert import GeomConvert_CompBezierSurfacesToBSplineSurface
    from OCP.Geom import Geom_BSplineSurface
    nu, nv = len(reg), len(reg[0])
    arr = Array2_Geom_BezierSurface(1, nu, 1, nv)
    for i in range(nu):
        for j in range(nv): arr.SetValue(i + 1, j + 1, _bez(reg[i][j]))
    cv = GeomConvert_CompBezierSurfacesToBSplineSurface(arr, tol, True)
    if not cv.IsDone():
        raise RuntimeError("merging failed")
    srf = Geom_BSplineSurface(cv.Poles(), cv.UKnots(), cv.VKnots(), cv.UMultiplicities(), cv.VMultiplicities(),
                              cv.UDegree(), cv.VDegree())
    # reduce inner knots to multiplicity 1 (C2), only where exact
    for i in range(srf.NbUKnots() - 1, 1, -1):
        srf.RemoveUKnot(i, 1, tol)
    for j in range(srf.NbVKnots() - 1, 1, -1):
        srf.RemoveVKnot(j, 1, tol)
    return srf

FIT_TOL = 1e-4     # mm, fit tolerance of the pole faces (set from the panel)
FIT_N = 17   # kept for compatibility; see FIT_STEPS
SEW_TOL = 1e-3         # sample points per direction
fit_report = []

class FitRejected(Exception):
    pass

FIT_STEPS = (17, 25, 33, 49)   # samples per direction, tried in order until the fit is accurate enough

def _fit_once(items, n, tol):
    from OCP.GeomAPI import GeomAPI_PointsToBSplineSurface
    from OCP.GeomAbs import GeomAbs_C2
    from OCP.Approx import Approx_IsoParametric
    grid = sc.sample_group(items, n)
    A = Array2_gp_Pnt(1, n, 1, n)
    for i in range(n):
        for j in range(n): A.SetValue(i + 1, j + 1, gp_Pnt(*grid[i][j]))
    fit = GeomAPI_PointsToBSplineSurface(A, Approx_IsoParametric, 3, 5, GeomAbs_C2, tol)
    if not fit.IsDone():
        return None, float("inf")
    srf = fit.Surface()
    u0, u1, v0, v1 = srf.Bounds()
    m = 2 * n - 1
    chk = sc.sample_group(items, m); worst = 0.0
    for i in range(m):
        for j in range(m):
            p = srf.Value(u0 + (u1 - u0) * i / (m - 1), v0 + (v1 - v0) * j / (m - 1))
            q = chk[i][j]
            worst = max(worst, ((p.X() - q[0]) ** 2 + (p.Y() - q[1]) ** 2 + (p.Z() - q[2]) ** 2) ** 0.5)
    return srf, worst

def fit_group(items, n=None, tol=None):
    """All sub-patches of an irregular cage face -> one B-spline surface (approximation).
    The samples lie on a uniform (u, v) grid of the cage face, so the fit uses exactly those
    parameters (iso-parametric) and is checked against exact points at the same parameters,
    on and between the samples. More samples are tried until the deviation is within 2x the
    fit tolerance; the best fit within 10x is still accepted, otherwise FitRejected."""
    tol = FIT_TOL
    best = (None, float("inf"))
    for steps in ((n,) if n else FIT_STEPS):
        srf, worst = _fit_once(items, steps, tol)
        if worst < best[1]:
            best = (srf, worst)
        if worst <= 2 * tol:
            break
    srf, worst = best
    fit_report.append(worst)
    if srf is None or worst > 10 * tol:
        raise FitRejected(f"deviation {worst:.2e} mm")
    return srf

fit_fallbacks = []

def patches_to_shape(patches, regions=(), pole_fit=True):
    from collections import defaultdict
    faces = []; groups = defaultdict(list)
    for pt in patches:
        if pole_fit and pt[3] is not None:
            groups[pt[3]].append(pt)
        else:
            faces.append(BRepBuilderAPI_MakeFace(_bez(pt[0]), 1e-7).Face())
    for reg in regions:
        faces.append(BRepBuilderAPI_MakeFace(region_surface(reg), 1e-7).Face())
    fitted = 0
    for items in groups.values():
        try:
            faces.append(BRepBuilderAPI_MakeFace(fit_group(items), 1e-7).Face()); fitted += 1
        except FitRejected as e:
            # keep the exact sub-patches of this cage face instead of a bad merged surface
            fit_fallbacks.append(str(e))
            for pt in items:
                faces.append(BRepBuilderAPI_MakeFace(_bez(pt[0]), 1e-7).Face())
    return sew_faces(faces, SEW_TOL if fitted else 1e-4)

class Unsupported(Exception):
    pass

def mesh_to_shape(V, F, tris=None):
    """Faceted B-rep from polygons; non-planar polygons are split into their triangles."""
    import math
    def _area(ids):
        a = V[ids[0]]; tot = [0.0, 0.0, 0.0]
        for i in range(1, len(ids) - 1):
            b, c = V[ids[i]], V[ids[i + 1]]
            u = [b[j] - a[j] for j in range(3)]; v = [c[j] - a[j] for j in range(3)]
            tot[0] += u[1] * v[2] - u[2] * v[1]; tot[1] += u[2] * v[0] - u[0] * v[2]; tot[2] += u[0] * v[1] - u[1] * v[0]
        return 0.5 * math.sqrt(sum(x * x for x in tot))
    faces = []
    for k, f in enumerate(F):
        if len(set(f)) < 3 or _area(f) < 1e-10:
            continue
        poly = BRepBuilderAPI_MakePolygon()
        for i in f: poly.Add(gp_Pnt(*V[i]))
        poly.Close(); mf = BRepBuilderAPI_MakeFace(poly.Wire(), True) if poly.IsDone() else None
        if mf is not None and mf.IsDone():
            faces.append(mf.Face()); continue
        for t in (tris.get(k, []) if tris else []):
            if len(set(t)) < 3 or _area(t) < 1e-10:
                continue
            pt = BRepBuilderAPI_MakePolygon(gp_Pnt(*V[t[0]]), gp_Pnt(*V[t[1]]), gp_Pnt(*V[t[2]]), True)
            if pt.IsDone():
                m2 = BRepBuilderAPI_MakeFace(pt.Wire(), True)
                if m2.IsDone(): faces.append(m2.Face())
    return sew_faces(faces, 1e-5)

def final_mesh(o, fix_normals=True):
    """Final result of all modifiers in world coordinates (+ triangles per polygon).
    fix_normals: make normals of each island point outwards (like Blender 'Recalculate Outside')."""
    import bmesh
    dg = bpy.context.evaluated_depsgraph_get(); ev = o.evaluated_get(dg); me = ev.to_mesh()
    try:
        bm = bmesh.new(); bm.from_mesh(me); bm.transform(o.matrix_world)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
        if fix_normals:
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.verts.index_update()
        V = [tuple(v.co) for v in bm.verts]; F = [tuple(v.index for v in f.verts) for f in bm.faces]
        tris = {}
        for lt in bm.calc_loop_triangles():
            tris.setdefault(lt[0].face.index, []).append(tuple(l.vert.index for l in lt))
        bm.free()
    finally:
        ev.to_mesh_clear()
    return V, F, tris

def mirror_shape(shape, o, m):
    ref = m.mirror_object or o
    mw = ref.matrix_world; org = mw.translation; out = [shape]
    for ax, on in enumerate(m.use_axis):
        if not on: continue
        n = (mw.to_3x3().col[ax]).normalized()
        new = []
        for s in out:
            t = gp_Trsf(); t.SetMirror(gp_Ax2(gp_Pnt(*org), gp_Dir(*n)))
            new.append(BRepBuilderAPI_Transform(s, t, True).Shape())
        fused = []
        for a, b in zip(out, new):
            fu = BRepAlgoAPI_Fuse(a, b); fu.Build()
            if fu.IsDone():
                fused.append(fu.Shape())
            else:
                cb = BRep_Builder(); c = TopoDS_Compound(); cb.MakeCompound(c); cb.Add(c, a); cb.Add(c, b); fused.append(c)
        out = fused
    return out[0]

def mesh_islands(o, fix_normals=True):
    """Blender's final mesh, split at non-manifold edges into islands (each one closed if possible).
    -> list of (V, F, tris) in world coordinates."""
    import bmesh
    dg = bpy.context.evaluated_depsgraph_get(); ev = o.evaluated_get(dg); me = ev.to_mesh()
    try:
        bm = bmesh.new(); bm.from_mesh(me); bm.transform(o.matrix_world)
    finally:
        ev.to_mesh_clear()
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    nme = [e for e in bm.edges if not e.is_manifold and not e.is_boundary]
    if nme:
        bmesh.ops.split_edges(bm, edges=nme)
    if fix_normals:
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.faces.index_update(); bm.verts.index_update()
    tri_of = {}
    for lt in bm.calc_loop_triangles():
        tri_of.setdefault(lt[0].face.index, []).append(tuple(l.vert.index for l in lt))
    seen = set(); out = []
    for f0 in bm.faces:
        if f0.index in seen:
            continue
        stack = [f0]; isl = []
        while stack:
            g = stack.pop()
            if g.index in seen: continue
            seen.add(g.index); isl.append(g)
            for e in g.edges:
                for h in e.link_faces:
                    if h.index not in seen: stack.append(h)
        vmap = {}; V = []; F = []; tris = {}
        for k, f in enumerate(isl):
            ids = []
            for v in f.verts:
                if v.index not in vmap:
                    vmap[v.index] = len(V); V.append(tuple(v.co))
                ids.append(vmap[v.index])
            F.append(tuple(ids))
            tris[k] = [tuple(vmap[i] for i in t) for t in tri_of.get(f.index, [])]
        out.append((V, F, tris))
    bm.free()
    return out

def mesh_object_shape(o):
    """Faceted B-rep of an object's final mesh; every island is sewn on its own.
    -> (shape, polygon count, free edges)"""
    parts = []; npoly = 0; free = 0
    for V, F, tris in mesh_islands(o):
        sh, fr = mesh_to_shape(V, F, tris); parts.append(sh); npoly += len(F); free += fr
    if len(parts) == 1:
        return parts[0], npoly, free
    cb = BRep_Builder(); c = TopoDS_Compound(); cb.MakeCompound(c)
    for sh in parts: cb.Add(c, sh)
    return c, npoly, free


def convert(o, max_level=3, merge=True, pole_fit=True, ignore_unsupported=False, _depth=0):
    allm = list(o.modifiers) if hasattr(o, "modifiers") else []
    sub = next((m for m in allm if m.type == "SUBSURF" and m.show_viewport), None)
    if o.type != "MESH" or sub is None:
        if _depth == 0:
            raise Unsupported(f"{o.type} object without Subdivision modifier")
        shape, npoly, free = mesh_object_shape(o)
        log.append(("  " * _depth) + f"{o.name}: polygon cutter, {npoly} faces, free edges {free}")
        if free:
            raise Unsupported(f"cutter {o.name} is not closed ({free} open edges)")
        return shape
    idx = allm.index(sub)
    rest = [m for m in allm[idx + 1:] if m.show_viewport and m.type not in IGNORE]
    for m in rest:
        if m.type not in ("MIRROR", "BOOLEAN", "SOLIDIFY", "BEVEL") and not ignore_unsupported:
            raise Unsupported(f"Modifier '{m.name}' ({m.type}) after Subdivision")
    V, F = evaluated_until(o, idx)
    sharp = (sub.boundary_smooth == "PRESERVE_CORNERS")
    if any(m.type == "SOLIDIFY" for m in rest):
        pole_fit = False   # offset fails on the only-G1-tangent fitted faces
    if merge:
        patches, regions, st = sc.build_patches(V, F, max_level, sharp_corners=sharp, merge=True)
    else:
        (patches, st), regions = sc.build_patches(V, F, max_level, sharp_corners=sharp), []
    fit_fallbacks.clear(); fit_report.clear()
    shape, free = patches_to_shape(patches, regions, pole_fit)
    ng = len({pt[3] for pt in patches if pt[3] is not None}) if pole_fit else 0
    st["nurbs_faces"] = len([pt for pt in patches if not pole_fit or pt[3] is None]) + len(regions) + ng
    log.append(("  " * _depth) + f"{o.name}: SubD {st}, free edges {free}")
    if fit_report:
        log.append(("  " * _depth) + f"  pole fits: max deviation {max(x for x in fit_report if x != float('inf')) if any(x != float('inf') for x in fit_report) else 0:.1e} mm")
    if fit_fallbacks:
        log.append(("  " * _depth) + f"  {len(fit_fallbacks)} pole face(s) kept as exact sub-patches (fit rejected: {fit_fallbacks[0]})")
    for m in rest:
        if m.type == "MIRROR":
            shape = mirror_shape(shape, o, m); log.append(("  " * _depth) + f"  Mirror {tuple(m.use_axis)}")
        elif m.type == "BOOLEAN":
            if m.operand_type != "OBJECT" or m.object is None:
                raise Unsupported(f"Boolean '{m.name}' with a collection operand")
            tool = convert(m.object, max_level, merge, pole_fit, ignore_unsupported, _depth + 1)
            tool = fuse_all(tool)
            op = {"DIFFERENCE": BRepAlgoAPI_Cut, "UNION": BRepAlgoAPI_Fuse, "INTERSECT": BRepAlgoAPI_Common}[m.operation]
            if is_solid(shape):
                b = op(shape, tool); b.Build()
                if not b.IsDone():
                    raise Unsupported(f"Boolean '{m.name}' failed in OpenCascade")
                shape = b.Shape(); how = "solid"
            else:
                try:
                    shape, nc = boolean_open(shape, tool, op); how = f"open shell, {nc} temporary cap(s)"
                except RuntimeError as e:
                    raise Unsupported(f"Boolean '{m.name}': {e}")
            log.append(("  " * _depth) + f"  Boolean {m.operation} with {m.object.name}: ok ({how})")
        elif m.type == "SOLIDIFY":
            shape = solidify_shape(shape, m, o); log.append(("  " * _depth) + f"  Solidify {m.thickness} ok")
        elif m.type == "BEVEL":
            shape, ne = bevel_shape(shape, m, o); log.append(("  " * _depth) + f"  Bevel {m.width} on {ne} edges ok")
        else:
            log.append(("  " * _depth) + f"  Modifier {m.name} ({m.type}) ignored")
    return shape

def convert_selected(objs, settings, progress=None):
    """-> list (name, shape|None, kind, message). kind: NURBS | NURBS! | Mesh | skipped | Error"""
    global FIT_TOL, SEW_TOL
    FIT_TOL, SEW_TOL = settings["fit_tol"], settings["sew_tol"]
    out = []
    for k, o in enumerate(objs):
        if progress: progress(k)
        log.clear()
        try:
            packed = bool(getattr(o, "stepout_packed", True))
            # packed: regular regions merged into large surfaces; unpacked: one surface per cage face
            note = ""
            try:
                sh = convert(o, settings["max_level"], packed, True, settings["fallback"] == "IGNORE")
                if not packed and check_valid(sh, detail=True) is False:
                    raise Unsupported("unpacked result invalid")
            except Unsupported as e:
                if packed:
                    raise
                # some operations (e.g. Solidify offset) only succeed on packed surfaces
                log.clear()
                sh = convert(o, settings["max_level"], True, True, settings["fallback"] == "IGNORE")
                note = f"NOTE: unpacked not possible ({e}), converted packed. "
            v = check_valid(sh, detail=True)
            if v is False:
                raise Unsupported("NURBS result empty or invalid (OpenCascade check)")
            msg = note + ("; ".join(l.strip() for l in log[1:]) or "ok")
            if v == "warn":
                msg = "NOTE: OpenCascade solid check failed (faces and shells valid and closed) - check in Rhino. " + msg
            out.append((o.name, sh, "NURBS" if v is True else "NURBS!", msg))
        except Unsupported as e:
            if settings["fallback"] == "SKIP":
                out.append((o.name, None, "skipped", str(e)))
            else:
                try:
                    sh, npoly, free = mesh_object_shape(o)
                    out.append((o.name, sh, "Mesh", f"{e} -> faceted ({npoly} polygons)"))
                except Exception as e2:
                    out.append((o.name, None, "Error", f"{e}; mesh fallback: {e2}"))
        except Exception as e:
            import traceback as _tb
            out.append((o.name, None, "Error", f"{type(e).__name__}: {e}\n" + _tb.format_exc(limit=-6)))
    return out

_TR = {"\u00c4": "AE", "\u00d6": "OE", "\u00dc": "UE", "\u00e4": "ae", "\u00f6": "oe", "\u00fc": "ue", "\u00df": "ss"}

def step_name(n):
    """ASCII-safe part name for STEP (transliterate umlauts, replace the rest)."""
    out = "".join(_TR.get(ch, ch) for ch in n)
    return "".join(ch if 32 <= ord(ch) < 127 and ch != "'" else "_" for ch in out)

def write_step(items, path, pcurves=False):
    """Several named shapes into one STEP file (AP214, mm), names are kept.
    pcurves=False omits 2D trim curves (Rhino does not use them, file much smaller)."""
    from OCP.Interface import Interface_Static
    _s(Interface_Static, "SetIVal")("write.surfacecurve.mode", 1 if pcurves else 0)
    _s(Interface_Static, "SetCVal")("write.step.unit", "MM")
    items = [(step_name(n), s) for n, s in items if s is not None]
    try:
        from OCP.TDocStd import TDocStd_Document
        from OCP.TCollection import TCollection_ExtendedString
        from OCP.XCAFDoc import XCAFDoc_DocumentTool
        from OCP.TDataStd import TDataStd_Name
        from OCP.STEPCAFControl import STEPCAFControl_Writer
        from OCP.STEPControl import STEPControl_AsIs
        doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
        st = _s(XCAFDoc_DocumentTool, "ShapeTool")(doc.Main())
        for n, s in items:
            lbl = st.AddShape(s, False)
            getattr(TDataStd_Name, "Set_s", None)(lbl, TCollection_ExtendedString(n, True))
        w = STEPCAFControl_Writer(); w.SetNameMode(True)
        if not w.Transfer(doc, STEPControl_AsIs):
            raise RuntimeError("XCAF transfer failed")
        ok = w.Write(path)
        return "XCAF with names", int(ok) == 1
    except Exception as e:
        from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
        w = STEPControl_Writer()
        for n, s in items: w.Transfer(s, STEPControl_AsIs)
        return f"without names ({type(e).__name__}: {e})", int(w.Write(path)) == 1

def count_faces(shape):
    return 0 if shape is None else sum(1 for _ in _iter(shape, TopAbs_FACE))

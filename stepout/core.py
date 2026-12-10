# SPDX-License-Identifier: GPL-3.0-or-later
# StepOUT - SubD to NURBS / STEP for Blender
# https://github.com/tretbootskipper/stepOUT

"""StepOUT core: Catmull-Clark cage -> bicubic Bezier patches.
Regular faces exact (incl. open boundaries via phantom points), poles refined adaptively,
remainder closed watertight with ACC (Loop & Schaefer 2008)."""
from collections import defaultdict

def halfedges(F):
    H = {}
    for fi, f in enumerate(F):
        n = len(f)
        for k in range(n):
            H[(f[k], f[(k + 1) % n])] = (fi, k)
    return H

def topo(F, nv):
    """Valence, boundary vertices, boundary neighbours."""
    ef = defaultdict(int)
    for f in F:
        n = len(f)
        for k in range(n):
            a, b = f[k], f[(k + 1) % n]
            ef[(a, b) if a < b else (b, a)] += 1
    val = [0] * nv
    bn = defaultdict(list)
    for (a, b), c in ef.items():
        val[a] += 1; val[b] += 1
        if c == 1:
            bn[a].append(b); bn[b].append(a)
        elif c > 2:
            raise ValueError("non-manifold edge %s" % ((a, b),))
    for v, l in bn.items():
        if len(l) != 2:
            raise ValueError("non-manifold boundary vertex %d" % v)
    return val, bn

def vertex_faces(F):
    vf = defaultdict(list)
    for fi, f in enumerate(F):
        for i in f: vf[i].append(fi)
    return vf

def cc_step(V, F, sharp_corners=False):
    nv = len(V)
    FP = [tuple(sum(V[i][c] for i in f) / len(f) for c in range(3)) for f in F]
    edge_faces = defaultdict(list)
    for fi, f in enumerate(F):
        n = len(f)
        for k in range(n):
            a, b = f[k], f[(k + 1) % n]
            edge_faces[(a, b) if a < b else (b, a)].append(fi)
    edges = list(edge_faces); eid = {e: i for i, e in enumerate(edges)}; ne = len(edges)
    EP = []
    bn = defaultdict(list)
    for e in edges:
        fs = edge_faces[e]; a, b = V[e[0]], V[e[1]]
        if len(fs) == 2:
            f0, f1 = FP[fs[0]], FP[fs[1]]
            EP.append(tuple((a[c] + b[c] + f0[c] + f1[c]) / 4 for c in range(3)))
        elif len(fs) == 1:
            EP.append(tuple((a[c] + b[c]) / 2 for c in range(3)))
            bn[e[0]].append(e[1]); bn[e[1]].append(e[0])
        else:
            raise ValueError("non-manifold edge")
    vf = vertex_faces(F); ve = defaultdict(list)
    for e in edges:
        ve[e[0]].append(e); ve[e[1]].append(e)
    NV = []
    for i in range(nv):
        P = V[i]
        if i in bn:
            a, b = bn[i]
            if sharp_corners and len(ve[i]) == 2:
                NV.append(P)
            else:
                NV.append(tuple((V[a][c] + 6 * P[c] + V[b][c]) / 8 for c in range(3)))
            continue
        n = len(ve[i])
        Q = [sum(FP[f][c] for f in vf[i]) / len(vf[i]) for c in range(3)]
        R = [sum((V[e[0]][c] + V[e[1]][c]) * 0.5 for e in ve[i]) / n for c in range(3)]
        NV.append(tuple((Q[c] + 2 * R[c] + (n - 3) * P[c]) / n for c in range(3)))
    V2 = NV + EP + FP
    F2 = []; children = []
    for fi, f in enumerate(F):
        n = len(f); ch = []
        for k in range(n):
            a, b, p = f[k], f[(k + 1) % n], f[k - 1]
            ch.append(len(F2))
            F2.append((a, nv + eid[(a, b) if a < b else (b, a)], nv + ne + fi,
                       nv + eid[(p, a) if p < a else (a, p)]))
        children.append(ch)
    return V2, F2, children

def is_regular(f, val, bn, sharp_corners, F=None, vf=None):
    if len(f) != 4:
        return False
    if vf is not None and any(len(F[g]) != 4 for v in f for g in vf[v]):
        return False
    for v in f:
        if v in bn:
            if val[v] == 3 or (val[v] == 2 and sharp_corners):
                continue
            return False
        if val[v] != 4:
            return False
    return True

OUT = [(0, -1), (1, 0), (0, 1), (-1, 0)]
COR = [(1, 1), (2, 1), (2, 2), (1, 2)]
DIRS = [(1, 0), (-1, 0), (0, 1), (0, -1)]

def control_grid(f, V, F, H, val, bn):
    """4x4 B-spline control grid. Missing points: boundary phantoms (exact for regular
    boundary faces), parallelogram ghost at interior poles (approximation)."""
    G = {}
    for k in range(4):
        G[COR[k]] = V[f[k]]
    bedge = [False] * 4
    for k in range(4):
        ck, ck1 = f[k], f[(k + 1) % 4]; o = OUT[k]; k1 = (k + 1) % 4
        h = H.get((ck1, ck))
        if h is None:
            bedge[k] = True; continue
        g, j = h; Gf = F[g]
        if len(Gf) != 4:
            raise ValueError("neighbour is not a quad")
        G[(COR[k][0] + o[0], COR[k][1] + o[1])] = V[Gf[(j + 2) % 4]]
        G[(COR[k1][0] + o[0], COR[k1][1] + o[1])] = V[Gf[(j + 3) % 4]]
    for k in range(4):
        ck = f[k]
        a = (COR[k][0] + OUT[k][0], COR[k][1] + OUT[k][1])
        b = (COR[k][0] + OUT[k - 1][0], COR[k][1] + OUT[k - 1][1])
        d = (a[0] + OUT[k - 1][0], a[1] + OUT[k - 1][1])
        if bedge[k] or bedge[k - 1]:
            continue
        if ck not in bn and val[ck] == 4:
            g, j = H[(f[(k + 1) % 4], ck)]
            h2 = H.get((F[g][(j + 2) % 4], ck))
            if h2 is not None:
                g2, m = h2; G[d] = V[F[g2][(m + 3) % 4]]
        elif ck not in bn and a in G and b in G:
            G[d] = tuple(G[a][c] + G[b][c] - V[ck][c] for c in range(3))
    pref = [(-OUT[k][0], -OUT[k][1]) for k in range(4) if bedge[k]]
    order = pref + [d for d in DIRS if d not in pref]
    for _ in range(4):
        miss = [(i, j) for i in range(4) for j in range(4) if (i, j) not in G]
        if not miss:
            break
        for (i, j) in miss:
            for dx, dy in order:
                p1, p2 = (i + dx, j + dy), (i + 2 * dx, j + 2 * dy)
                if p1 in G and p2 in G:
                    G[(i, j)] = tuple(2 * G[p1][c] - G[p2][c] for c in range(3)); break
    return [[G[(i, j)] for j in range(4)] for i in range(4)]

_M = [[1/6, 4/6, 1/6, 0], [0, 4/6, 2/6, 0], [0, 2/6, 4/6, 0], [0, 1/6, 4/6, 1/6]]

def bspline_to_bezier(P):
    T = [[tuple(sum(_M[a][i] * P[i][j][c] for i in range(4)) for c in range(3)) for j in range(4)] for a in range(4)]
    return [[tuple(sum(_M[b][j] * T[a][j][c] for j in range(4)) for c in range(3)) for b in range(4)] for a in range(4)]

def acc_patch(f, V, F, H, val, vf):
    def inner(v, face):
        g = F[face]; k = g.index(v); n = val[v]
        ea, eb, fo = V[g[(k + 1) % 4]], V[g[(k - 1) % 4]], V[g[(k + 2) % 4]]
        pv = V[v]
        return tuple((n * pv[c] + 2 * ea[c] + 2 * eb[c] + fo[c]) / (n + 5) for c in range(3))
    def avg(*ps):
        return tuple(sum(p[c] for p in ps) / len(ps) for c in range(3))
    fi = H[(f[0], f[1])][0]
    nb = [H[(f[(k + 1) % 4], f[k])][0] for k in range(4)]
    B = [[None] * 4 for _ in range(4)]
    cpos = [(0, 0), (3, 0), (3, 3), (0, 3)]; ipos = [(1, 1), (2, 1), (2, 2), (1, 2)]
    for k in range(4):
        v = f[k]
        B[cpos[k][0]][cpos[k][1]] = avg(*[inner(v, g) for g in vf[v]])
        B[ipos[k][0]][ipos[k][1]] = inner(v, fi)
    epos = [((1, 0), 0, 0), ((2, 0), 1, 0), ((3, 1), 1, 1), ((3, 2), 2, 1),
            ((2, 3), 2, 2), ((1, 3), 3, 2), ((0, 2), 3, 3), ((0, 1), 0, 3)]
    for (a, b), k, e in epos:
        B[a][b] = avg(inner(f[k], fi), inner(f[k], nb[e]))
    return B

def _rot(f, start):
    k = f.index(start); return tuple(f[k:]) + tuple(f[:k])

def _nb(f, F, H, side):
    """Neighbouring face with the same orientation: side 0=bottom, 1=right, 2=top, 3=left."""
    a, b = f[side], f[(side + 1) % 4]
    h = H.get((b, a))
    if h is None:
        return None
    g, _ = h; G = F[g]
    if len(G) != 4:
        return None
    if side == 0:
        start = G[(G.index(a) + 1) % 4]          # D[3] = f[0]
    elif side == 1:
        start = a                                  # R[0] = f[1]
    elif side == 2:
        start = b                                  # U[0] = f[3]
    else:
        start = G[(G.index(b) - 1) % 4]           # L[1] = f[0] (= b)
    return g, _rot(G, start)

def grow_regions(F, H, regular, max_side=64):
    """Splits the regular faces into rectangles of consistently oriented quad grids."""
    used = set(); regions = []
    for seed in range(len(F)):
        if seed not in regular or seed in used:
            continue
        grid = {(0, 0): (seed, tuple(F[seed]))}; members = {seed}
        i0 = j0 = i1 = j1 = 0
        grown = True
        while grown:
            grown = False
            for side in (1, 2, 3, 0):
                if side in (1, 3) and i1 - i0 + 1 >= max_side: continue
                if side in (0, 2) and j1 - j0 + 1 >= max_side: continue
                if side == 1:   cells = [(i1, j) for j in range(j0, j1 + 1)]; d = (1, 0)
                elif side == 3: cells = [(i0, j) for j in range(j0, j1 + 1)]; d = (-1, 0)
                elif side == 2: cells = [(i, j1) for i in range(i0, i1 + 1)]; d = (0, 1)
                else:           cells = [(i, j0) for i in range(i0, i1 + 1)]; d = (0, -1)
                new = {}
                ok = True
                for c in cells:
                    r = _nb(grid[c][1], F, H, side)
                    if r is None or r[0] not in regular or r[0] in used or r[0] in members or r[0] in [v[0] for v in new.values()]:
                        ok = False; break
                    new[(c[0] + d[0], c[1] + d[1])] = r
                if ok:
                    # consistency: new cells must share matching corners
                    for (ci, cj), (g, t) in new.items():
                        if side in (1, 3) and (ci, cj - 1) in new and new[(ci, cj - 1)][1][3] != t[0]: ok = False
                        if side in (0, 2) and (ci - 1, cj) in new and new[(ci - 1, cj)][1][1] != t[0]: ok = False
                if ok:
                    grid.update(new); members.update(g for g, _ in new.values())
                    if side == 1: i1 += 1
                    elif side == 3: i0 -= 1
                    elif side == 2: j1 += 1
                    else: j0 -= 1
                    grown = True
        used |= members
        regions.append([[grid[(i, j)] for j in range(j0, j1 + 1)] for i in range(i0, i1 + 1)])
    return regions

_C = [(0, 0), (1, 0), (1, 1), (0, 1)]
_ID = ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0))

def child_map(amap, k):
    """Affine map from local (s,t) of the k-th child to the parameters of the root face."""
    O, U, Vv = amap
    ck = _C[k]; uk = ((_C[(k + 1) % 4][0] - ck[0]) / 2, (_C[(k + 1) % 4][1] - ck[1]) / 2)
    vk = ((_C[k - 1][0] - ck[0]) / 2, (_C[k - 1][1] - ck[1]) / 2)
    f = lambda a: (a[0] * U[0] + a[1] * Vv[0], a[0] * U[1] + a[1] * Vv[1])
    o = f(ck)
    return ((O[0] + o[0], O[1] + o[1]), f(uk), f(vk))

def build_patches(V, F, max_level=3, sharp_corners=False, merge=False):
    """-> patches[, regions], stats
    patch = (4x4 Bezier, level, exact?, root, amap); root=None for plain level-0 patches,
    otherwise the id of the original cage face; amap maps patch (s,t) to its (u,v)."""
    patches = []
    val, bn = topo(F, len(V)); H = halfedges(F)
    pending = []; regular = set()
    vf0 = vertex_faces(F)
    for fi, f in enumerate(F):
        if is_regular(f, val, bn, sharp_corners, F, vf0):
            regular.add(fi)
        else:
            pending.append((fi, fi if len(f) == 4 else None, _ID))
    regions = []
    if merge:
        for reg in grow_regions(F, H, regular):
            if len(reg) == 1 and len(reg[0]) == 1:
                patches.append((bspline_to_bezier(control_grid(reg[0][0][1], V, F, H, val, bn)), 0, True, None, _ID))
            else:
                regions.append([[bspline_to_bezier(control_grid(t, V, F, H, val, bn)) for (g, t) in col] for col in reg])
    else:
        for fi in sorted(regular):
            patches.append((bspline_to_bezier(control_grid(F[fi], V, F, H, val, bn)), 0, True, None, _ID))
    stats = {"faces0": len(F), "irregular0": len(pending), "open": bool(bn), "regions": len(regions)}
    level = 0
    while pending and level < max_level:
        V, F, ch = cc_step(V, F, sharp_corners); level += 1
        val, bn = topo(F, len(V)); H = halfedges(F)
        nxt = []
        for fi, root, amap in pending:
            for k, c in enumerate(ch[fi]):
                if root is None:            # child of an n-gon/triangle becomes its own root
                    r, m = ("ngon", fi, k, level), _ID
                else:
                    r, m = root, child_map(amap, k)
                if is_regular(F[c], val, bn, sharp_corners):
                    patches.append((bspline_to_bezier(control_grid(F[c], V, F, H, val, bn)), level, True, r, m))
                else:
                    nxt.append((c, r, m))
        pending = nxt
    vf = vertex_faces(F); nacc = nph = 0
    for fi, root, amap in pending:
        f = F[fi]
        if len(f) != 4:
            raise ValueError("remaining n-gon: max_level >= 1 required")
        if any(v in bn for v in f):
            B = bspline_to_bezier(control_grid(f, V, F, H, val, bn)); nph += 1
        else:
            B = acc_patch(f, V, F, H, val, vf); nacc += 1
        patches.append((B, level, False, root, amap))
    stats.update(acc=nacc, approx_boundary=nph, patches=len(patches))
    if merge:
        return patches, regions, stats
    return patches, stats

def bez_eval(B, u, v):
    bu = ((1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u * u * (1 - u), u ** 3)
    bv = ((1 - v) ** 3, 3 * v * (1 - v) ** 2, 3 * v * v * (1 - v), v ** 3)
    return tuple(sum(bu[a] * bv[b] * B[a][b][c] for a in range(4) for b in range(4)) for c in range(3))

def sample_group(items, n=17):
    """Exact limit-surface points of a root face on an (n x n) grid in its (u,v)."""
    inv = []
    for B, lvl, ex, root, (O, U, Vv) in items:
        det = U[0] * Vv[1] - U[1] * Vv[0]
        inv.append((B, O, (Vv[1] / det, -Vv[0] / det), (-U[1] / det, U[0] / det)))  # rows of the inverse
    eps = 1e-9; grid = []
    for i in range(n):
        u = i / (n - 1); row = []
        for j in range(n):
            v = j / (n - 1); pt = None
            for B, O, a, b in inv:
                du, dv = u - O[0], v - O[1]
                s_ = a[0] * du + a[1] * dv; t_ = b[0] * du + b[1] * dv
                if -eps <= s_ <= 1 + eps and -eps <= t_ <= 1 + eps:
                    pt = bez_eval(B, min(max(s_, 0), 1), min(max(t_, 0), 1)); break
            if pt is None:
                raise ValueError("parameter gap in pole group")
            row.append(pt)
        grid.append(row)
    return grid

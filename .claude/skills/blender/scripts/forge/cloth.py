"""Cloth for the forge: a compiled solver (extended position based dynamics, small steps) and the distance field garments collide with.

Everything is in physical units: metres, kilograms, seconds, newtons. A fabric is its weight per area, how it stretches, shears and bends
(FABRICS); folds then come out at the size that fabric folds in, instead of being painted on.

Field: a sampled signed distance to the body, to which each finished garment is added, so the next layer lies on the one below.
Sheet: a triangle mesh with rest lengths of its own (tailor.py makes them longer or shorter than the shape it starts from: ease, gathers),
pins, cinches (belts, waistbands, cuffs) and self-collision; run() drops it on the field.
"""
import math

import numba as nb
import numpy as np
from scipy import ndimage

# weight kg/m2, stretch, shear (N/m), bend (N m), friction, thickness (m)
FABRICS = {
    'linen': dict(weight=0.16, stretch=2500, shear=22, bend=0.7e-5, friction=0.35, thick=0.0006),
    'cotton': dict(weight=0.15, stretch=1800, shear=20, bend=0.6e-5, friction=0.35, thick=0.0006),
    'silk': dict(weight=0.09, stretch=2000, shear=8, bend=0.16e-5, friction=0.18, thick=0.0003),
    'wool': dict(weight=0.40, stretch=2500, shear=60, bend=5.0e-5, friction=0.45, thick=0.0018),
    'canvas': dict(weight=0.42, stretch=5000, shear=90, bend=7.0e-5, friction=0.45, thick=0.0012),
    'sole leather': dict(weight=1.10, stretch=9000, shear=2500, bend=6.0e-3, friction=0.6, thick=0.0024),   # boot shafts stand by themselves
    'leather': dict(weight=0.80, stretch=6000, shear=900, bend=30.0e-5, friction=0.5, thick=0.0020),
}


# ------------------------------------------------------------------ distance field

@nb.njit(inline='always')
def _closest(px, py, pz, a, b, c):
    """Closest point of a triangle as barycentric weights (Ericson)."""
    abx, aby, abz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    acx, acy, acz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    apx, apy, apz = px - a[0], py - a[1], pz - a[2]
    d1 = abx * apx + aby * apy + abz * apz
    d2 = acx * apx + acy * apy + acz * apz
    if d1 <= 0 and d2 <= 0:
        return 1.0, 0.0, 0.0
    bpx, bpy, bpz = px - b[0], py - b[1], pz - b[2]
    d3 = abx * bpx + aby * bpy + abz * bpz
    d4 = acx * bpx + acy * bpy + acz * bpz
    if d3 >= 0 and d4 <= d3:
        return 0.0, 1.0, 0.0
    vc = d1 * d4 - d3 * d2
    if vc <= 0 and d1 >= 0 and d3 <= 0:
        v = d1 / (d1 - d3)
        return 1 - v, v, 0.0
    cpx, cpy, cpz = px - c[0], py - c[1], pz - c[2]
    d5 = abx * cpx + aby * cpy + abz * cpz
    d6 = acx * cpx + acy * cpy + acz * cpz
    if d6 >= 0 and d5 <= d6:
        return 0.0, 0.0, 1.0
    vb = d5 * d2 - d1 * d6
    if vb <= 0 and d2 >= 0 and d6 <= 0:
        w = d2 / (d2 - d6)
        return 1 - w, 0.0, w
    va = d3 * d6 - d5 * d4
    if va <= 0 and (d4 - d3) >= 0 and (d5 - d6) >= 0:
        w = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        return 0.0, 1 - w, w
    s = va + vb + vc
    if s == 0:
        return 1.0, 0.0, 0.0
    v, w = vb / s, vc / s
    return 1 - v - w, v, w


@nb.njit(parallel=True, fastmath=True, cache=True)
def _band(v, tri, vn, edge, lo, h, nx, ny, nz, band):
    """Signed distance within band of a surface: +band where nothing is near. edge[i] = 1 on an open border: behind a border there is no inside."""
    D = np.full((nx, ny, nz), np.float32(band))
    slabs = 64
    for s in nb.prange(slabs):
        i0, i1 = nx * s // slabs, nx * (s + 1) // slabs
        if i1 <= i0:
            continue
        x0, x1 = lo[0] + i0 * h, lo[0] + (i1 - 1) * h
        for t in range(len(tri)):
            a, b, c = v[tri[t, 0]], v[tri[t, 1]], v[tri[t, 2]]
            ax, bx = min(a[0], b[0], c[0]) - band, max(a[0], b[0], c[0]) + band
            if bx < x0 or ax > x1:
                continue
            ia, ib = max(i0, int(math.ceil((ax - lo[0]) / h))), min(i1 - 1, int((bx - lo[0]) / h))
            ja, jb = max(0, int(math.ceil((min(a[1], b[1], c[1]) - band - lo[1]) / h))), min(ny - 1, int((max(a[1], b[1], c[1]) + band - lo[1]) / h))
            ka, kb = max(0, int(math.ceil((min(a[2], b[2], c[2]) - band - lo[2]) / h))), min(nz - 1, int((max(a[2], b[2], c[2]) + band - lo[2]) / h))
            na, nb_, nc = vn[tri[t, 0]], vn[tri[t, 1]], vn[tri[t, 2]]
            for i in range(ia, ib + 1):
                px = lo[0] + i * h
                for j in range(ja, jb + 1):
                    py = lo[1] + j * h
                    for k in range(ka, kb + 1):
                        pz = lo[2] + k * h
                        u, q, w = _closest(px, py, pz, a, b, c)
                        dx = px - (u * a[0] + q * b[0] + w * c[0])
                        dy = py - (u * a[1] + q * b[1] + w * c[1])
                        dz = pz - (u * a[2] + q * b[2] + w * c[2])
                        d = math.sqrt(dx * dx + dy * dy + dz * dz)
                        if d < abs(D[i, j, k]) - 1e-7:
                            n = dx * (u * na[0] + q * nb_[0] + w * nc[0]) + dy * (u * na[1] + q * nb_[1] + w * nc[1]) + dz * (u * na[2] + q * nb_[2] + w * nc[2])
                            if n < 0 and u * edge[tri[t, 0]] + q * edge[tri[t, 1]] + w * edge[tri[t, 2]] > 0.98 and n > -0.8 * d:
                                n = 1.0
                            D[i, j, k] = d if n >= 0 else -d
    return D


@nb.njit(inline='always')
def _look(D, lo, h, x, y, z):
    """Field value and gradient (trilinear). Outside the grid: far away."""
    fx, fy, fz = (x - lo[0]) / h, (y - lo[1]) / h, (z - lo[2]) / h
    i, j, k = int(fx), int(fy), int(fz)
    if fx < 0 or fy < 0 or fz < 0 or i >= D.shape[0] - 1 or j >= D.shape[1] - 1 or k >= D.shape[2] - 1:
        return 1.0, 0.0, 0.0, 0.0
    u, v, w = fx - i, fy - j, fz - k
    c000, c100, c010, c110 = D[i, j, k], D[i + 1, j, k], D[i, j + 1, k], D[i + 1, j + 1, k]
    c001, c101, c011, c111 = D[i, j, k + 1], D[i + 1, j, k + 1], D[i, j + 1, k + 1], D[i + 1, j + 1, k + 1]
    x00, x10 = c000 + (c100 - c000) * u, c010 + (c110 - c010) * u
    x01, x11 = c001 + (c101 - c001) * u, c011 + (c111 - c011) * u
    y0, y1 = x00 + (x10 - x00) * v, x01 + (x11 - x01) * v
    d = y0 + (y1 - y0) * w
    gx = ((c100 - c000) * (1 - v) + (c110 - c010) * v) * (1 - w) + ((c101 - c001) * (1 - v) + (c111 - c011) * v) * w
    gy = (x10 - x00) * (1 - w) + (x11 - x01) * w
    gz = y1 - y0
    n = math.sqrt(gx * gx + gy * gy + gz * gz)
    if n > 1e-9:
        gx, gy, gz = gx / n, gy / n, gz / n
    return d, gx, gy, gz


@nb.njit(parallel=True, fastmath=True, cache=True)
def _query(D, lo, h, p):
    n = len(p)
    d, g = np.empty(n), np.empty((n, 3))
    for i in nb.prange(n):
        d[i], g[i, 0], g[i, 1], g[i, 2] = _look(D, lo, h, p[i, 0], p[i, 1], p[i, 2])
    return d, g


@nb.njit(parallel=True, fastmath=True, cache=True)
def _occlusion(D, lo, h, p, n, dirs, reach):
    """Open share of the hemisphere over surface points, marching the field along each direction."""
    m = len(p)
    out = np.empty(m, np.float32)
    for i in nb.prange(m):
        s, t = 0.0, 0.0
        nx, ny, nz = n[i, 0], n[i, 1], n[i, 2]
        for k in range(len(dirs)):
            dx, dy, dz = dirs[k, 0], dirs[k, 1], dirs[k, 2]
            c = dx * nx + dy * ny + dz * nz
            if c <= 0.05:
                continue
            t += c
            vis, r = 1.0, 0.004
            while r < reach:
                d, _, _, _ = _look(D, lo, h, p[i, 0] + dx * r + nx * 0.0025, p[i, 1] + dy * r + ny * 0.0025, p[i, 2] + dz * r + nz * 0.0025)
                if d < 0.0004:
                    vis = r / reach * 0.6
                    break
                vis = min(vis, 0.35 + 5.0 * d / r)
                r += max(d * 0.9, 0.0025)
            s += c * min(vis, 1.0)
        out[i] = s / max(t, 1e-9)
    return out


def vertex_normals(v, tri):
    n = np.zeros_like(v)
    c = np.cross(v[tri[:, 1]] - v[tri[:, 0]], v[tri[:, 2]] - v[tri[:, 0]])
    for k in range(3):
        np.add.at(n, tri[:, k], c)
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


def border(tri, n):
    """1 for vertices on an open border of a triangle mesh."""
    e = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), 1)
    u, c = np.unique(e, axis=0, return_counts=True)
    out = np.zeros(n)
    out[u[c == 1].ravel()] = 1.0
    return out


class Field:
    """Signed distance (m) to everything already worn, sampled every h metres in the box lo..hi."""

    BAND = 0.035

    def __init__(self, v, tri, h=0.004, lo=None, hi=None, pad=0.12):
        v = np.ascontiguousarray(v, float)
        tri = np.ascontiguousarray(tri, np.int64)
        self.h = h
        self.lo = np.array(v.min(0) - pad if lo is None else lo, float)
        hi = np.array(v.max(0) + pad if hi is None else hi, float)
        self.shape = tuple(int(x) + 2 for x in np.ceil((hi - self.lo) / h))
        self.D = _band(v, tri, vertex_normals(v, tri), np.zeros(len(v)), self.lo, h, *self.shape, self.BAND)
        lab, n = ndimage.label(self.D >= self.BAND)                            # cells far from the surface: inside or outside?
        if n > 1:
            rim = np.unique(np.concatenate([lab[0].ravel(), lab[-1].ravel(), lab[:, 0].ravel(), lab[:, -1].ravel(), lab[:, :, 0].ravel(), lab[:, :, -1].ravel()]))
            inner = np.ones(n + 1, bool)
            inner[rim] = False
            inner[0] = False
            self.D[inner[lab]] = -self.BAND

    def copy(self):
        o = object.__new__(Field)
        o.h, o.lo, o.shape, o.D = self.h, self.lo, self.shape, self.D.copy()
        return o

    def widen(self, lo, hi):
        """Make room: the box reaches at least from lo to hi."""
        a = np.maximum(np.ceil((self.lo - np.asarray(lo, float)) / self.h), 0).astype(int)
        b = np.maximum(np.ceil((np.asarray(hi, float) - self.lo) / self.h) + 2 - np.array(self.shape), 0).astype(int)
        if a.any() or b.any():
            self.D = np.pad(self.D, [(int(i), int(j)) for i, j in zip(a, b)], constant_values=np.float32(self.BAND))
            self.lo, self.shape = self.lo - a * self.h, self.D.shape
        return self

    def add(self, v, tri, thick=0.001):
        """Wear a garment: what lies under it counts as inside from now on."""
        v, tri = np.ascontiguousarray(v, float), np.ascontiguousarray(tri, np.int64)
        d = _band(v, tri, vertex_normals(v, tri), border(tri, len(v)), self.lo, self.h, *self.shape, 0.022)
        d = np.where(np.abs(d) < 0.0219, d - thick, self.BAND)
        self.D = np.minimum(self.D, d).astype(np.float32)
        return self

    def at(self, p):
        """(distance, outward direction) at points."""
        return _query(self.D, self.lo, self.h, np.ascontiguousarray(p, float))

    def occlusion(self, p, n, reach=0.09, rays=48):
        i = np.arange(rays) + 0.5
        z = 1 - 2 * i / rays
        a = i * math.pi * (3 - math.sqrt(5))
        r = np.sqrt(1 - z * z)
        return _occlusion(self.D, self.lo, self.h, np.ascontiguousarray(p, float), np.ascontiguousarray(n, float), np.stack([r * np.cos(a), r * np.sin(a), z], 1), reach)


# ------------------------------------------------------------------ solver

@nb.njit(cache=True)
def _color(c, n):
    """Greedy colouring: constraints of one colour share no vertex, so they can be solved side by side."""
    used = np.zeros((n, 2), np.uint64)
    out = np.empty(len(c), np.int64)
    top = 0
    for i in range(len(c)):
        a, b = np.uint64(0), np.uint64(0)
        for k in range(c.shape[1]):
            a |= used[c[i, k], 0]
            b |= used[c[i, k], 1]
        q = 0
        while q < 128:
            w = a if q < 64 else b
            if not (w >> np.uint64(q % 64)) & np.uint64(1):
                break
            q += 1
        for k in range(c.shape[1]):
            used[c[i, k], q // 64] |= np.uint64(1) << np.uint64(q % 64)
        out[i] = q
        top = max(top, q + 1)
    return out, top


def _sorted(c, n, *more):
    """Constraints in colour order and where each colour starts."""
    if not len(c):
        return (c, np.zeros(1, np.int64)) + more
    col, top = _color(np.ascontiguousarray(c), n)
    o = np.argsort(col, kind='stable')
    start = np.searchsorted(col[o], np.arange(top + 1))
    return (np.ascontiguousarray(c[o]), start) + tuple(np.ascontiguousarray(m[o]) for m in more)


@nb.njit(parallel=True, fastmath=True, cache=True)
def _solve_edges(x, w, e, start, L, comp, idt2, slack):
    for c in range(len(start) - 1):
        for k in nb.prange(start[c], start[c + 1]):
            i, j = e[k, 0], e[k, 1]
            s = w[i] + w[j]
            if s == 0:
                continue
            dx, dy, dz = x[i, 0] - x[j, 0], x[i, 1] - x[j, 1], x[i, 2] - x[j, 2]
            l = math.sqrt(dx * dx + dy * dy + dz * dz)
            if l < 1e-9 or (slack and l <= L[k]):
                continue
            f = -(l - L[k]) / (l * (s + comp[k] * idt2))
            x[i, 0] += w[i] * f * dx; x[i, 1] += w[i] * f * dy; x[i, 2] += w[i] * f * dz
            x[j, 0] -= w[j] * f * dx; x[j, 1] -= w[j] * f * dy; x[j, 2] -= w[j] * f * dz


@nb.njit(parallel=True, fastmath=True, cache=True)
def _solve_bends(x, w, b, start, ang, comp, idt2):
    """Dihedral angle over the edge b[2]-b[3] with the opposite corners b[0], b[1]."""
    for c in range(len(start) - 1):
        for k in nb.prange(start[c], start[c + 1]):
            p1, p2, p3, p4 = b[k, 0], b[k, 1], b[k, 2], b[k, 3]
            ex, ey, ez = x[p4, 0] - x[p3, 0], x[p4, 1] - x[p3, 1], x[p4, 2] - x[p3, 2]
            el2 = ex * ex + ey * ey + ez * ez
            if el2 < 1e-14:
                continue
            el = math.sqrt(el2)
            a13x, a13y, a13z = x[p1, 0] - x[p3, 0], x[p1, 1] - x[p3, 1], x[p1, 2] - x[p3, 2]
            a14x, a14y, a14z = x[p1, 0] - x[p4, 0], x[p1, 1] - x[p4, 1], x[p1, 2] - x[p4, 2]
            a23x, a23y, a23z = x[p2, 0] - x[p3, 0], x[p2, 1] - x[p3, 1], x[p2, 2] - x[p3, 2]
            a24x, a24y, a24z = x[p2, 0] - x[p4, 0], x[p2, 1] - x[p4, 1], x[p2, 2] - x[p4, 2]
            n1x, n1y, n1z = a13y * a14z - a13z * a14y, a13z * a14x - a13x * a14z, a13x * a14y - a13y * a14x
            n2x, n2y, n2z = a24y * a23z - a24z * a23y, a24z * a23x - a24x * a23z, a24x * a23y - a24y * a23x
            l1, l2 = n1x * n1x + n1y * n1y + n1z * n1z, n2x * n2x + n2y * n2y + n2z * n2z
            if l1 < 1e-20 or l2 < 1e-20:
                continue
            q = 1.0 / math.sqrt(l1 * l2)
            co = (n1x * n2x + n1y * n2y + n1z * n2z) * q
            si = ((n1y * n2z - n1z * n2y) * ex + (n1z * n2x - n1x * n2z) * ey + (n1x * n2y - n1y * n2x) * ez) * q / el
            th = math.atan2(si, co)
            C = th - ang[k]
            if C > math.pi:
                C -= 2 * math.pi
            elif C < -math.pi:
                C += 2 * math.pi
            u1, u2 = el / l1, el / l2
            s14, s13 = (a14x * ex + a14y * ey + a14z * ez) / el / l1, (a13x * ex + a13y * ey + a13z * ez) / el / l1
            s24, s23 = (a24x * ex + a24y * ey + a24z * ez) / el / l2, (a23x * ex + a23y * ey + a23z * ez) / el / l2
            g1x, g1y, g1z = u1 * n1x, u1 * n1y, u1 * n1z
            g2x, g2y, g2z = u2 * n2x, u2 * n2y, u2 * n2z
            g3x, g3y, g3z = s14 * n1x + s24 * n2x, s14 * n1y + s24 * n2y, s14 * n1z + s24 * n2z
            g4x, g4y, g4z = -s13 * n1x - s23 * n2x, -s13 * n1y - s23 * n2y, -s13 * n1z - s23 * n2z
            den = (w[p1] * (g1x * g1x + g1y * g1y + g1z * g1z) + w[p2] * (g2x * g2x + g2y * g2y + g2z * g2z)
                   + w[p3] * (g3x * g3x + g3y * g3y + g3z * g3z) + w[p4] * (g4x * g4x + g4y * g4y + g4z * g4z))
            f = C / (den + comp[k] * idt2)                     # the gradients above are of -angle
            lim = 0.35 * el / (math.sqrt(max(g1x * g1x + g1y * g1y + g1z * g1z, g2x * g2x + g2y * g2y + g2z * g2z)) * max(w[p1], w[p2], w[p3], w[p4]) + 1e-30)
            f = max(-lim, min(lim, f))
            x[p1, 0] += w[p1] * f * g1x; x[p1, 1] += w[p1] * f * g1y; x[p1, 2] += w[p1] * f * g1z
            x[p2, 0] += w[p2] * f * g2x; x[p2, 1] += w[p2] * f * g2y; x[p2, 2] += w[p2] * f * g2z
            x[p3, 0] += w[p3] * f * g3x; x[p3, 1] += w[p3] * f * g3y; x[p3, 2] += w[p3] * f * g3z
            x[p4, 0] += w[p4] * f * g4x; x[p4, 1] += w[p4] * f * g4y; x[p4, 2] += w[p4] * f * g4z


@nb.njit(parallel=True, fastmath=True, cache=True)
def _angles(x, b):
    out = np.zeros(len(b))
    for k in nb.prange(len(b)):
        p1, p2, p3, p4 = b[k, 0], b[k, 1], b[k, 2], b[k, 3]
        ex, ey, ez = x[p4, 0] - x[p3, 0], x[p4, 1] - x[p3, 1], x[p4, 2] - x[p3, 2]
        el = math.sqrt(ex * ex + ey * ey + ez * ez)
        ax, ay, az = x[p1, 0] - x[p3, 0], x[p1, 1] - x[p3, 1], x[p1, 2] - x[p3, 2]
        cx, cy, cz = x[p1, 0] - x[p4, 0], x[p1, 1] - x[p4, 1], x[p1, 2] - x[p4, 2]
        n1x, n1y, n1z = ay * cz - az * cy, az * cx - ax * cz, ax * cy - ay * cx
        ax, ay, az = x[p2, 0] - x[p4, 0], x[p2, 1] - x[p4, 1], x[p2, 2] - x[p4, 2]
        cx, cy, cz = x[p2, 0] - x[p3, 0], x[p2, 1] - x[p3, 1], x[p2, 2] - x[p3, 2]
        n2x, n2y, n2z = ay * cz - az * cy, az * cx - ax * cz, ax * cy - ay * cx
        q = math.sqrt((n1x * n1x + n1y * n1y + n1z * n1z) * (n2x * n2x + n2y * n2y + n2z * n2z))
        if q < 1e-20 or el < 1e-12:
            continue
        s = ((n1y * n2z - n1z * n2y) * ex + (n1z * n2x - n1x * n2z) * ey + (n1x * n2y - n1y * n2x) * ez) / el / q
        out[k] = math.atan2(s, (n1x * n2x + n1y * n2y + n1z * n2z) / q)
    return out


@nb.njit(parallel=True, fastmath=True, cache=True)
def _begin(x, old, v, w, acc, dt, drag):
    k = math.exp(-drag * dt)
    for i in nb.prange(len(x)):
        for a in range(3):
            old[i, a] = x[i, a]
            if w[i] > 0:
                v[i, a] = v[i, a] * k + acc[i, a] * dt
                x[i, a] += v[i, a] * dt


@nb.njit(parallel=True, fastmath=True, cache=True)
def _end(x, old, v, dt, vmax):
    for i in nb.prange(len(x)):
        s = 0.0
        for a in range(3):
            v[i, a] = (x[i, a] - old[i, a]) / dt
            s += v[i, a] * v[i, a]
        s = math.sqrt(s)
        if s > vmax:
            for a in range(3):
                v[i, a] *= vmax / s


@nb.njit(parallel=True, fastmath=True, cache=True)
def _collide(x, old, w, D, lo, h, near, far, mu, pin, target):
    """Off the body (near), not further away than a cinch allows (far), friction, and pins (share of the way to the target per step)."""
    for i in nb.prange(len(x)):
        if pin[i] > 0:
            for a in range(3):
                x[i, a] += (target[i, a] - x[i, a]) * pin[i]
        if w[i] == 0:
            continue
        d, gx, gy, gz = _look(D, lo, h, x[i, 0], x[i, 1], x[i, 2])
        push = 0.0
        if d < near[i]:
            push = near[i] - d
        elif d > far[i]:
            push = (far[i] - d) * 0.5
        if push != 0.0:
            push = max(-0.004, min(0.006, push))
            x[i, 0] += gx * push; x[i, 1] += gy * push; x[i, 2] += gz * push
            dx, dy, dz = x[i, 0] - old[i, 0], x[i, 1] - old[i, 1], x[i, 2] - old[i, 2]
            n = dx * gx + dy * gy + dz * gz
            tx, ty, tz = dx - n * gx, dy - n * gy, dz - n * gz
            t = math.sqrt(tx * tx + ty * ty + tz * tz)
            if t > 1e-12:
                k = min(1.0, mu * abs(push) / t)
                x[i, 0] -= tx * k; x[i, 1] -= ty * k; x[i, 2] -= tz * k


@nb.njit(cache=True)
def _pairs(x, rest, r, cap):
    """Vertices that are close in space but not in the cloth: they must not pass through each other."""
    n = len(x)
    size = 2 * n + 1
    count = np.zeros(size + 1, np.int64)
    cell = np.empty((n, 3), np.int64)
    key = np.empty(n, np.int64)
    for i in range(n):
        for a in range(3):
            cell[i, a] = int(math.floor(x[i, a] / r))
        key[i] = abs((cell[i, 0] * 92837111) ^ (cell[i, 1] * 689287499) ^ (cell[i, 2] * 283923481)) % size
        count[key[i] + 1] += 1
    for i in range(size):
        count[i + 1] += count[i]
    fill = count[:-1].copy()
    items = np.empty(n, np.int64)
    for i in range(n):
        items[fill[key[i]]] = i
        fill[key[i]] += 1
    out = np.empty((cap, 2), np.int64)
    m = 0
    r2 = r * r
    for i in range(n):
        for a in range(-1, 2):
            for b in range(-1, 2):
                for c in range(-1, 2):
                    k = abs(((cell[i, 0] + a) * 92837111) ^ ((cell[i, 1] + b) * 689287499) ^ ((cell[i, 2] + c) * 283923481)) % size
                    for q in range(count[k], count[k + 1]):
                        j = items[q]
                        if j <= i or m >= cap:
                            continue
                        d = (x[i, 0] - x[j, 0]) ** 2 + (x[i, 1] - x[j, 1]) ** 2 + (x[i, 2] - x[j, 2]) ** 2
                        if d < r2:
                            e = (rest[i, 0] - rest[j, 0]) ** 2 + (rest[i, 1] - rest[j, 1]) ** 2 + (rest[i, 2] - rest[j, 2]) ** 2
                            if e > 4.0 * r2:
                                out[m, 0], out[m, 1] = i, j
                                m += 1
    return out[:m]


@nb.njit(fastmath=True, cache=True)
def _apart(x, old, w, pairs, r):
    for k in range(len(pairs)):
        i, j = pairs[k, 0], pairs[k, 1]
        dx, dy, dz = x[i, 0] - x[j, 0], x[i, 1] - x[j, 1], x[i, 2] - x[j, 2]
        d2 = dx * dx + dy * dy + dz * dz
        if d2 >= r * r or d2 < 1e-14:
            continue
        s = w[i] + w[j]
        if s == 0:
            continue
        d = math.sqrt(d2)
        f = (r - d) / d / s * 0.6
        x[i, 0] += w[i] * f * dx; x[i, 1] += w[i] * f * dy; x[i, 2] += w[i] * f * dz
        x[j, 0] -= w[j] * f * dx; x[j, 1] -= w[j] * f * dy; x[j, 2] -= w[j] * f * dz
        for a in range(3):                                        # and they rub: relative movement dies down
            m = 0.5 * ((x[i, a] - old[i, a]) - (x[j, a] - old[j, a])) * 0.25
            if w[i] > 0:
                x[i, a] -= m
            if w[j] > 0:
                x[j, a] += m


def topology(tri):
    """Unique edges and, for every inner edge, the four vertices of its bend: opposite corners first, then the edge."""
    e = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    opp = np.concatenate([tri[:, 2], tri[:, 0], tri[:, 1]])
    s = np.sort(e, 1)
    o = np.lexsort((s[:, 1], s[:, 0]))
    s, opp, e = s[o], opp[o], e[o]
    first = np.ones(len(s), bool)
    first[1:] = (s[1:] != s[:-1]).any(1)
    i = np.nonzero(~first)[0]
    bends = np.stack([opp[i - 1], opp[i], e[i - 1, 0], e[i - 1, 1]], 1)
    return s[first], bends


class Sheet:
    """A piece of fabric. v: start positions; tri: triangles; edges, L: threads and their rest lengths; diag: which of them only resist shear."""

    def __init__(self, v, tri, edges, L, diag, fabric, area=None, seed=1):
        f = dict(FABRICS[fabric]) if isinstance(fabric, str) else dict(fabric)
        self.f = f
        self.x = np.array(v, float)
        self.v = np.zeros_like(self.x)
        self.tri = np.ascontiguousarray(tri, np.int64)
        n = len(self.x)
        rng = np.random.default_rng(seed)
        a = np.linalg.norm(np.cross(self.x[tri[:, 1]] - self.x[tri[:, 0]], self.x[tri[:, 2]] - self.x[tri[:, 0]]), axis=1) / 2 if area is None else area
        m = np.zeros(n)
        for k in range(3):
            np.add.at(m, tri[:, k], a / 3)
        self.area = m
        self.w = 1.0 / np.maximum(m * f['weight'], 1e-12)
        comp = np.where(diag, 1.0 / f['shear'], 1.0 / f['stretch'])
        o = rng.permutation(len(edges))
        self.e, self.es, self.L, self.ec = _sorted(np.asarray(edges, np.int64)[o], n, np.asarray(L, float)[o], comp[o])
        _, b = topology(self.tri)
        o = rng.permutation(len(b))
        b = b[o]
        el = np.linalg.norm(self.x[b[:, 3]] - self.x[b[:, 2]], axis=1)
        tri_area = lambda i: np.linalg.norm(np.cross(self.x[b[:, i]] - self.x[b[:, 2]], self.x[b[:, 3]] - self.x[b[:, 2]]), axis=1) / 2
        k = f['bend'] * 3.0 * el ** 2 / np.maximum(tri_area(0) + tri_area(1), 1e-12)
        ang = np.zeros(len(b))
        self.b, self.bs, self.ba, self.bc = _sorted(b, n, ang, 1.0 / np.maximum(k, 1e-12))
        self.near = np.full(n, f['thick'] * 0.5 + 0.0012)
        self.far = np.full(n, 1e9)
        self.pin = np.zeros(n)
        self.target = self.x.copy()
        self.gravity = 9.81
        self.rest = self.x.copy()
        self.links = None
        self.coarse = []

    def keep_shape(self, share):
        """Rest angles from the present shape: how much of it is cut and pressed into the cloth (interfacing, collars)."""
        self.ba = _angles(self.x, self.b) * (share[self.b[:, 2]] if isinstance(share, np.ndarray) else share)

    def stiffen(self, factor):
        """Per vertex factor on bending stiffness (doubled hems, collars, seams)."""
        self.bc = self.bc / np.maximum(factor[self.b[:, 2]], 1e-3)

    def hold(self, pairs, L):
        """Longer threads through the same cloth (its coarser levels): they carry the load over a distance the single threads need many steps for."""
        self.coarse.append(_sorted(np.asarray(pairs, np.int64), len(self.x), np.asarray(L, float), np.full(len(pairs), 1e-9)))

    def link(self, pairs, L, comp=1e-6):
        self.links = _sorted(np.asarray(pairs, np.int64), len(self.x), np.broadcast_to(np.asarray(L, float), (len(pairs),)).copy(), np.full(len(pairs), comp))

    def run(self, field, seconds, dt=1 / 60, sub=12, drag=2.0, pressure=0.0, gravity=1.0, self_r=0.0, vmax=1.5, sway=0.0, every=2):
        """Let time pass. pressure (Pa) blows the garment up like a sail, which takes the creases out of its start; self_r: thickness against itself;
        sway (m/s2): the wearer moves: pushes that change direction in time and from place to place, and die away. Friction keeps the folds they leave."""
        x, v, w = self.x, self.v, self.w
        old = np.empty_like(x)
        h = dt / sub
        idt2 = 1.0 / (h * h)
        rng = np.random.default_rng(5)
        ph = rng.uniform(0, 2 * math.pi, (3, 4))
        kv = rng.normal(0, 9.0, (3, 4, 3))
        om = rng.uniform(6, 16, (3, 4))
        pairs = np.zeros((0, 2), np.int64)
        steps = max(1, int(round(seconds / dt)))
        for s in range(steps):
            acc = np.zeros_like(x)
            acc[:, 2] = -self.gravity * gravity
            p = pressure(s / steps) if callable(pressure) else pressure
            if p:
                acc += vertex_normals(x, self.tri) * (p * self.area * w)[:, None]
            if sway:
                k = sway * (1 - s / steps) ** 0.7
                for a in range(3):
                    acc[:, a] += k * sum(np.sin(self.rest @ kv[a, c] + om[a, c] * s * dt + ph[a, c]) for c in range(4)) * 0.5
            if self_r > 0 and s % every == 0:
                pairs = _pairs(x, self.rest, self_r * 1.6, 12 * len(x))
            for _ in range(sub):
                _begin(x, old, v, w, acc, h, drag)
                for c in self.coarse:
                    _solve_edges(x, w, c[0], c[1], c[2], c[3], idt2, True)
                _solve_edges(x, w, self.e, self.es, self.L, self.ec, idt2, False)
                if self.links is not None:
                    _solve_edges(x, w, self.links[0], self.links[1], self.links[2], self.links[3], idt2, False)
                _solve_bends(x, w, self.b, self.bs, self.ba, self.bc, idt2)
                if len(pairs):
                    _apart(x, old, w, pairs, self_r)
                _collide(x, old, w, field.D, field.lo, field.h, self.near, self.far, self.f['friction'], self.pin, self.target)
                _end(x, old, v, h, vmax)
        if not np.isfinite(x).all():
            raise SystemExit('cloth: the solver diverged')
        return self

    def strain(self):
        """Percentiles of thread length over rest length: a check that the cloth is not standing under a load it could never carry."""
        i, j = self.e[:, 0], self.e[:, 1]
        r = np.linalg.norm(self.x[i] - self.x[j], axis=1) / np.maximum(self.L, 1e-9)
        return np.percentile(r, [1, 50, 99])

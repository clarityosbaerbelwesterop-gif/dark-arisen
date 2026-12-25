"""Sabres and swords: seven blades of docs/design/bosses and docs/design/physics/combat_physics.md 10.1, each from its own design, each with its own smith.

Two tools of their own, for anything that is forged or cast:

  Cast       bodies given as distances that run into each other with a fillet at every joint, as metal does that was poured or hammered together: guards with openwork,
             swept hilts, pommels with leaves on them. bar, shell, turned, ellipsoid, plate; add or cut; mesh() gives a closed skin, shade() its exact normals
  Forged     a blade whose section is drawn as lines running along it (a pipe back, a fuller's rims, a hone's bevel), so that every crease is an edge of the mesh

Script frame, millimetres: x along the weapon to the tip with 0 where the blade leaves the guard, z towards the (main) edge, the right side on -y. The hilt lies at x < 0."""
import hashlib
import math
import os
import sys

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.spatial import cKDTree

import jit
import marmor as M
from blades import Blade
from marmor import curve, pts
from pieces import along, bead, ease, handle, scroll, strap, strip, turned, unit, wire, wound        # noqa: F401


def _line(P, step, *more):
    """A path with points `step` mm apart, how far along it each lies, and further columns given at its points."""
    P = np.asarray(P, float)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    t = np.linspace(0, s[-1], max(2, int(math.ceil(s[-1] / step)) + 1))
    f = lambda a: np.stack([np.interp(t, s, c) for c in np.asarray(a, float).T], 1)
    return [f(P), t] + [f(a) for a in more]


class Cast:
    """Metal that was poured, or welded in the fire: every body is a distance (mm, inside negative), and where two of them meet they run together with a fillet
    `blend` mm wide. Tubes that are merely stuck through each other look like it; a casting does not."""

    def __init__(self, cell=0.4):
        self.cell, self.ops, self.rough, self.key = cell, [], None, hashlib.sha1(str(cell).encode())

    def _op(self, f, far, lo, hi, blend, cut):
        lo, hi = np.asarray(lo, float), np.asarray(hi, float)
        self.ops.append((f, far, lo, hi, max(blend, 1e-3), cut))
        q = np.random.default_rng(len(self.ops)).uniform(lo, hi, (400, 3))
        self.key.update(np.round(np.r_[f(q), lo, hi, blend, cut], 5).tobytes())     # what it is, told by what it says at 400 places
        return self

    # ---------------------------------------------- the bodies
    def bar(self, P, half, thick, N, power=2.0, blend=1.2, cut=False, carve=None):
        """A bar along the path P: half: its half width across the normal N, thick: its half thickness along it (numbers or one per point). power: 2 an oval, 5 a flat
        bar with rounded corners, below 0 a bar with flat chamfers (-1.4 an even octagon, -1.7 narrow ones). carve(s, angle): mm to add to its surface s mm along it,
        angle 0 towards N."""
        P = np.asarray(P, float)
        n = len(P)
        N = np.broadcast_to(np.asarray(N, float), (n, 3))
        ab = np.stack([np.broadcast_to(half, (n,)), np.broadcast_to(thick, (n,))], 1)
        P, s, N, ab = _line(P, 0.45, N, ab)
        T = unit(np.gradient(P, axis=0))
        N = unit(N - T * (N * T).sum(1, keepdims=True))
        B = np.cross(T, N)
        ab = np.maximum(ab, 0.02)
        tree, big, step = cKDTree(P), float(ab.max()), s[1] - s[0]

        def f(q):
            out = np.full(len(q), 4.0)                                          # farther than 4 mm off is far enough to know
            _, i = tree.query(q, distance_upper_bound=big + 4.0, workers=-1)
            on = np.nonzero(i < len(P))[0]
            if len(on):
                out[on] = near(q[on], i[on])
            return out

        def near(q, i):
            u = ((q - P[i]) * T[i]).sum(1) / step
            over = np.where(i == 0, np.maximum(-u, 0), 0) + np.where(i == len(P) - 1, np.maximum(u, 0), 0)
            u = np.clip(np.clip(u, -1, 1) + i, 0, len(P) - 1)
            j = np.minimum(u.astype(int), len(P) - 2)
            w = (u - j)[:, None]
            mix = lambda a: a[j] * (1 - w) + a[j + 1] * w
            r, a = q - mix(P), mix(ab)
            x, y = (r * mix(B)).sum(1), (r * mix(N)).sum(1)
            L = np.hypot(x, y) + 1e-9
            u, v = np.abs(x) / a[:, 0], np.abs(y) / a[:, 1]
            k = ((u ** power + v ** power) ** (1 / power) if power > 0 else np.maximum(np.maximum(u, v), (u + v) / -power)) + 1e-9
            d = np.maximum(L - L / k, -a.min(1))
            if carve is not None:
                d = d - carve(mix(s[:, None])[:, 0], np.arctan2(x, y))
            over = over * step
            return np.where(over > 0, np.hypot(np.maximum(d, 0), over), d)
        far = lambda q: tree.query(q, workers=-1)[0] - big - 0.6
        return self._op(f, far, P.min(0) - big - 1, P.max(0) + big + 1, blend, cut)

    def shell(self, P, N, thick, inside, blend=1.0, round_=0.6, cut=False):
        """A plate on any surface: P, N: points of its middle on a grid no wider than 0.6 mm, and their normals; thick: half its thickness there; inside: mm to its nearest
        rim there, negative outside it (so holes are only a matter of that number). The grid must reach 2 mm beyond the rim, or the plate runs on where it ends."""
        P, N = np.asarray(P, float).reshape(-1, 3), np.asarray(N, float).reshape(-1, 3)
        c = np.stack([np.broadcast_to(thick, (len(P),)), np.broadcast_to(np.ravel(inside), (len(P),))], 1)
        on = c[:, 1] > -3.0
        P, N, c = P[on], N[on], c[on]
        tree, big = cKDTree(P), float(c[:, 0].max())

        def f(q):
            out = np.full(len(q), 4.0)
            d, i = tree.query(q, 5, distance_upper_bound=big + 4.0, workers=-1)
            on = np.nonzero(i[:, 4] < len(P))[0]
            if len(on):
                out[on] = near(q[on], d[on], i[on])
            return out

        def near(q, d, i):
            w = 1 / (d * d + 0.02)
            w = w / w.sum(1, keepdims=True)
            h = (((q[:, None] - P[i]) * N[i]).sum(-1) * w).sum(1)
            t, e = ((c[i] * w[..., None]).sum(1)).T
            x, y = round_ - e, np.abs(h) - t + round_
            return np.hypot(np.maximum(x, 0), np.maximum(y, 0)) + np.minimum(np.maximum(x, y), 0) - round_
        far = lambda q: tree.query(q, workers=-1)[0] - big - 0.8
        return self._op(f, far, P.min(0) - big - 1, P.max(0) + big + 1, blend, cut)

    def outline(self, poly, low, high, R=np.eye(3), at=(0, 0, 0), round_=0.4, blend=1.0, cut=False, carve=None):
        """A plate cut to a closed outline in its own (a, b), standing from low to high along its own third axis. R: its axes as columns."""
        poly, R, at = np.asarray(poly, float), np.asarray(R, float), np.asarray(at, float)
        def f(q):
            u = (q - at) @ R
            x = _polygon(u[:, :2], poly) + round_
            y = np.maximum(low - u[:, 2], u[:, 2] - high) + round_
            d = np.hypot(np.maximum(x, 0), np.maximum(y, 0)) + np.minimum(np.maximum(x, y), 0) - round_
            return d if carve is None else d - carve(u)
        c = np.array([[a, b, z] for a in (poly[:, 0].min(), poly[:, 0].max()) for b in (poly[:, 1].min(), poly[:, 1].max()) for z in (low, high)]) @ R.T + at
        return self._op(f, lambda q: f(q) - 0.6, c.min(0) - 1, c.max(0) + 1, blend, cut)

    def turned(self, profile, at=(0, 0, 0), axis=(1, 0, 0), up=(0, 0, 1), scale=(1.0, 1.0), blend=1.0, cut=False, carve=None, sides=0):
        """A body of revolution about `axis` through `at`: profile (along the axis, radius). scale: of its size towards `up` and across it.
        carve(x, angle): mm to add to its surface, angle 0 towards `up`. sides: so many flat facets round it instead of a circle."""
        q0 = np.asarray(profile, float)
        poly = np.concatenate([q0, q0[::-1] * [1, -1]])
        X = unit(np.asarray(axis, float))
        U = unit(np.asarray(up, float) - X * (np.asarray(up, float) @ X))
        V = np.cross(X, U)
        at, k = np.asarray(at, float), min(scale)
        def f(q):
            r = q - at
            x, u, v = r @ X, r @ U / scale[0], r @ V / scale[1]
            r_ = np.hypot(u, v)
            if sides:
                e = 2 * math.pi / sides
                r_ = r_ * np.cos((np.arctan2(v, u) + e / 2) % e - e / 2)
            d = _polygon(np.stack([x, r_], 1), poly) * k
            return d if carve is None else d - carve(x, np.arctan2(v, u))
        r = q0[:, 1].max() * max(scale) * (1.0 if not sides else 1 / math.cos(math.pi / sides))
        c = at + X * q0[:, :1]
        return self._op(f, lambda q: f(q) - 0.6, c.min(0) - r - 1, c.max(0) + r + 1, blend, cut)

    def ellipsoid(self, at, radii, R=np.eye(3), blend=1.0, cut=False, carve=None):
        at, a, R = np.asarray(at, float), np.asarray(radii, float), np.asarray(R, float)
        def f(q):
            u = (q - at) @ R
            k0, k1 = np.linalg.norm(u / a, axis=1), np.linalg.norm(u / a ** 2, axis=1) + 1e-9
            d = k0 * (k0 - 1) / k1
            return d if carve is None else d - carve(u)
        return self._op(f, lambda q: f(q) - 0.6, at - a.max() - 1, at + a.max() + 1, blend, cut)

    def hammered(self, amount=0.12, size=9.0, seed=5):
        """The surface a hammer and a file leave: `amount` mm off the true form."""
        self.rough = (amount, size, seed)
        self.key.update(str(self.rough).encode())
        return self

    # ---------------------------------------------- the whole
    def at(self, q):
        """The distance at any points; only good to a few millimetres round the surface."""
        q = np.asarray(q, float)
        d = np.full(len(q), 9.0)
        for op in self.ops:
            on = np.nonzero(((q > op[2] - op[4]) & (q < op[3] + op[4])).all(1))[0]
            if len(on):
                d[on] = self._join(d[on], op[0](q[on]), op[4], op[5])
        return d + self._skin(q)

    @staticmethod
    def _join(d, e, k, cut):
        a, b = (-d, e) if cut else (d, e)
        h = np.maximum(k - np.abs(a - b), 0) / k
        m = np.minimum(a, b) - h * h * k * 0.25
        return -m if cut else m

    def _skin(self, q):
        if self.rough is None:
            return 0.0
        a, s, seed = self.rough
        return a * 2 * (jit.fbm(q.astype(np.float32), np.full(3, 1 / s, np.float32), 3, 0.5, seed) - 0.5)

    def normal(self, q, e=0.08):
        """The outward direction at points of the surface."""
        q = np.asarray(q, float)
        g = np.stack([self.at(q + e * a) - self.at(q - e * a) for a in np.eye(3)], 1)
        return unit(g)

    def solve(self):
        """The skin itself: vertices moved onto the surface exactly, triangles, normals."""
        from skimage.measure import marching_cubes
        c, B = self.cell, 8
        add = [o for o in self.ops if not o[5]]
        lo, hi = np.min([o[2] for o in add], 0) - 2 * c, np.max([o[3] for o in add], 0) + 2 * c
        nb = np.ceil((hi - lo) / (c * B)).astype(int) + 1
        D = np.full(nb * B, 9.0, np.float32)
        near = np.stack(np.meshgrid(*[np.arange(B)] * 3, indexing='ij'), -1).reshape(-1, 3)
        reach = c * B * math.sqrt(3) / 2 + c
        for f, far, l, h, k, cut in self.ops:
            i0 = np.clip(((l - lo) / (c * B)).astype(int) - 1, 0, nb)
            i1 = np.clip(((h - lo) / (c * B)).astype(int) + 2, 0, nb)
            b = np.stack(np.meshgrid(*[np.arange(u, v) for u, v in zip(i0, i1)], indexing='ij'), -1).reshape(-1, 3)
            if not len(b):
                continue
            b = b[far(lo + (b * B + (B - 1) / 2) * c) < reach + k]
            for s in range(0, len(b), 3000):
                i = (b[s:s + 3000, None] * B + near[None]).reshape(-1, 3)
                e = f(lo + i * c)
                w = tuple(i.T)
                D[w] = self._join(D[w], e, k, cut)
        D = np.where(np.abs(D) < 0.08 * c, np.copysign(0.08 * c, D), D)           # no crossing right at a corner of the lattice: it would make slivers
        raw, t, _, _ = marching_cubes(D, 0.0)
        raw, t = lo + raw.astype(float) * c, t.astype(int)
        g = np.stack([self.at(raw + 0.06 * a) - self.at(raw - 0.06 * a) for a in np.eye(3)], 1) / 0.12
        n, g = unit(g), g / np.maximum((g * g).sum(1), 0.25)[:, None]
        v = raw.copy()
        for _ in range(2):
            v = v - np.clip(self.at(v), -c / 4, c / 4)[:, None] * g
        for _ in range(3):                                                      # in a crease some would fold over: they stay where the lattice had them
            x = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
            bad = (x * n[t].sum(1)).sum(1) < 0.3 * np.linalg.norm(x, axis=1) * np.linalg.norm(n[t].sum(1), axis=1)
            if not bad.any():
                break
            v[t[bad].ravel()] = raw[t[bad].ravel()]
        return v, t, n

    def mesh(self, S, name, mat='brass', error=0.04, turn=0.3):
        """The casting as a part of a marmor.Solids sheet. error, turn: how far, in mm and radians, its triangles may stray. CAST_CACHE: a folder to keep skins in."""
        self.key.update(f'{error} {turn} 1'.encode())
        kept = os.path.join(os.environ.get('CAST_CACHE', ''), f'cast_{self.key.hexdigest()[:16]}.npz') if os.environ.get('CAST_CACHE') else ''
        if kept and os.path.isfile(kept):
            v, i = (np.load(kept)[k] for k in ('v', 'i'))
        else:
            v, t, n = self.solve()
            q = _thin(v, t, n, error, turn)
            use, i = np.unique(q, return_inverse=True)
            v, i = v[use], i.reshape(-1, 3)
            print(f'  CAST {name}: {len(t)} -> {len(i)} tris')
            if kept:
                np.savez(kept, v=v, i=i)
        S.mesh('_' + name, v, [tuple(int(j) for j in f) for f in i])
        S(f'{name} = _{name} | mat("{mat}")')
        return self

    def true(self, painter):
        """A painter for this casting whose texels know its exact surface: what thinning out took from the triangles, the light still sees. (hard.Atlas puts the
        difference to the corners' shading into the normal map.)"""
        def f(t):
            a, on = _sheet()
            p, n = t.p.astype(float), unit(t.n.astype(float))
            for _ in range(2):
                p = p - np.clip(self.at(p), -0.3, 0.3)[:, None] * n
            N = np.concatenate([self.normal(p[i:i + 200000]) for i in range(0, len(p), 200000)])
            N = np.where(((N * n).sum(1) < 0.25)[:, None], n, N).astype(np.float32)
            a.nn[on] = t.n = N
            return painter(t)
        return f

    def shade(self, part):
        """The part with the exact normals of the casting instead of those guessed from its triangles."""
        part.n = self.normal(part.v * 1000)
        return part


def _sheet():
    """The atlas that is being painted and the texels in hand: hard.Atlas.paint() hands a painter positions, not where they lie on the sheet, so it is asked by way of the stack."""
    f = sys._getframe(1)
    while f is not None:
        a = f.f_locals.get('self')
        if type(a).__name__ == 'Atlas' and 'on' in f.f_locals:
            return a, f.f_locals['on']
        f = f.f_back
    raise SystemExit('sabres: Cast.true() works only while hard.Atlas.paint() is painting')


def _thin(v, t, n, error, turn):
    """Fewer triangles over the same vertices, still a closed surface: where the library would weld two sheets to each other, the vertices there are held fast."""
    import ctypes as C
    from meshoptimizer._loader import lib
    f = lib.meshopt_simplifyWithAttributes
    f.restype = C.c_size_t
    f.argtypes = [C.c_void_p, C.c_void_p, C.c_size_t, C.c_void_p, C.c_size_t, C.c_size_t, C.c_void_p, C.c_size_t, C.c_void_p, C.c_size_t, C.c_void_p, C.c_size_t, C.c_float,
                  C.c_uint, C.c_void_p]
    i, p, a = np.ascontiguousarray(t, np.uint32).ravel(), np.ascontiguousarray(v, np.float32), np.ascontiguousarray(n, np.float32)
    w = np.full(3, error / float((p.max(0) - p.min(0)).max()) / turn, np.float32)
    at = lambda x: x.ctypes.data_as(C.c_void_p)
    lock = np.zeros(len(v), np.uint8)
    for k in range(12):
        out = np.zeros_like(i)
        m = f(at(out), at(i), len(i), at(p), len(p), 12, at(a), 12, at(w), 3, at(lock), 36, error, 4, None)
        q = out[:m].reshape(-1, 3).astype(int)
        q = q[(q[:, 0] != q[:, 1]) & (q[:, 1] != q[:, 2]) & (q[:, 2] != q[:, 0])]
        e = np.sort(np.concatenate([q[:, [0, 1]], q[:, [1, 2]], q[:, [2, 0]]]), 1)
        u, c = np.unique(e, axis=0, return_counts=True)
        x = np.cross(v[q[:, 1]] - v[q[:, 0]], v[q[:, 2]] - v[q[:, 0]])
        over = q[(x[:, None] * n[q]).sum(-1).max(1) < 0] if k < 2 else q[:0]         # folded over: worth two tries, no more
        bad = np.unique(np.concatenate([u[c != 2].ravel(), over.ravel(), q[_crossed(v, q)].ravel()]))
        if not len(bad):
            return q
        lock[cKDTree(v).query(v[bad], 1)[1]] = 1
        for j in cKDTree(v).query_ball_point(v[bad], 0.8):
            lock[j] = 1
    raise SystemExit('sabres: a casting could not be thinned out without tearing or crossing itself')


def _polygon(p, poly):
    """Signed distance of 2D points to a closed polygon, inside negative."""
    return _poly_nb(np.ascontiguousarray(p, np.float64), np.ascontiguousarray(poly, np.float64))


def _compiled():
    import numba as nb

    @nb.njit(parallel=True, fastmath=True, cache=True)
    def polygon(p, q):
        n, out = len(q), np.empty(len(p))
        for k in nb.prange(len(p)):
            x, y, d, inside = p[k, 0], p[k, 1], 1e18, False
            j = n - 1
            for i in range(n):
                ax, ay, ex, ey = q[i, 0], q[i, 1], q[j, 0] - q[i, 0], q[j, 1] - q[i, 1]
                wx, wy = x - ax, y - ay
                L = ex * ex + ey * ey
                t = 0.0 if L < 1e-18 else min(1.0, max(0.0, (wx * ex + wy * ey) / L))
                bx, by = wx - ex * t, wy - ey * t
                d = min(d, bx * bx + by * by)
                if (ay > y) != (q[j, 1] > y) and x < ex * (y - ay) / ey + ax:
                    inside = not inside
                j = i
            out[k] = -math.sqrt(d) if inside else math.sqrt(d)
        return out

    @nb.njit(cache=True)
    def pierces(a, b, p, q, r):
        """Does the segment a-b pass through the triangle p, q, r?"""
        e, f, d = q - p, r - p, b - a
        h = np.array([d[1] * f[2] - d[2] * f[1], d[2] * f[0] - d[0] * f[2], d[0] * f[1] - d[1] * f[0]])
        det = e[0] * h[0] + e[1] * h[1] + e[2] * h[2]
        if abs(det) < 1e-14:
            return False
        s = a - p
        u = (s[0] * h[0] + s[1] * h[1] + s[2] * h[2]) / det
        if u < 0 or u > 1:
            return False
        g = np.array([s[1] * e[2] - s[2] * e[1], s[2] * e[0] - s[0] * e[2], s[0] * e[1] - s[1] * e[0]])
        w = (d[0] * g[0] + d[1] * g[1] + d[2] * g[2]) / det
        if w < 0 or u + w > 1:
            return False
        t = (f[0] * g[0] + f[1] * g[1] + f[2] * g[2]) / det
        return 0 <= t <= 1

    @nb.njit(cache=True)
    def meets(v, s, t):
        for k in range(3):
            a, b = s[k], s[(k + 1) % 3]
            if a != t[0] and a != t[1] and a != t[2] and b != t[0] and b != t[1] and b != t[2] and pierces(v[a], v[b], v[t[0]], v[t[1]], v[t[2]]):
                return True
        return False

    @nb.njit(parallel=True, cache=True)
    def crossings(v, t, lo, hi):
        """Which triangles pass through another one; they come sorted by the lowest x of their boxes lo, hi."""
        bad = np.zeros(len(t), np.uint8)
        for i in nb.prange(len(t)):
            for j in range(i + 1, len(t)):
                if lo[j, 0] > hi[i, 0]:
                    break
                if lo[j, 1] > hi[i, 1] or lo[i, 1] > hi[j, 1] or lo[j, 2] > hi[i, 2] or lo[i, 2] > hi[j, 2]:
                    continue
                if meets(v, t[i], t[j]) or meets(v, t[j], t[i]):
                    bad[i] = bad[j] = 1
        return bad

    @nb.njit(cache=True, fastmath=True)
    def integrate(right, down, gx, gy, rounds):
        """Heights whose differences to the right and downwards neighbours come closest to gx and -gy: least squares by conjugate gradients."""
        n = len(gx)
        h, r, w = np.zeros(n), np.zeros(n), np.zeros(n)
        for i in range(n):
            j = right[i]
            if j >= 0:
                g = 0.5 * (gx[i] + gx[j])
                r[i] -= g; r[j] += g; w[i] += 1; w[j] += 1
            j = down[i]
            if j >= 0:
                g = -0.5 * (gy[i] + gy[j])
                r[i] -= g; r[j] += g; w[i] += 1; w[j] += 1
        w = np.maximum(w, 1.0) + 1e-4
        z = r / w
        d = z.copy()
        rz = (r * z).sum()
        for _ in range(rounds):
            q = 1e-4 * d
            for i in range(n):
                j = right[i]
                if j >= 0:
                    e = d[i] - d[j]
                    q[i] += e; q[j] -= e
                j = down[i]
                if j >= 0:
                    e = d[i] - d[j]
                    q[i] += e; q[j] -= e
            a = rz / max((d * q).sum(), 1e-30)
            h += a * d
            r -= a * q
            z = r / w
            new = (r * z).sum()
            if new < 1e-10 * n * 1e-4:
                break
            d = z + new / max(rz, 1e-30) * d
            rz = new
        return h
    return polygon, crossings, integrate


def _crossed(v, t):
    """The triangles of a mesh that pass through others of it."""
    lo, hi = v[t].min(1), v[t].max(1)
    o = np.argsort(lo[:, 0])
    return o[np.nonzero(_crossings(np.ascontiguousarray(v, np.float64), np.ascontiguousarray(t[o], np.int64), lo[o], hi[o]))[0]]


_poly_nb, _crossings, _integrate = _compiled()


# ------------------------------------------------------------------ blades

class Forged(Blade):
    """A blade drawn as lines that run along it: its back, the rims of its fullers, its bevels, its hone. Every crease is an edge of the mesh and may wander along the
    blade as it does on a real one. It knows its own shape as Blade does: where(p), and through it every painter that follows the blade.

    width, thick: [(share of the length, mm), ...] or a number. bend, power: as in Blade. tip, tip_back: mm before the point where edge and back begin to run together,
    sharp, sharp_back: how full their curves are (1 a straight clip, 2 a round belly). tip_at -1..1: where they meet, from back to edge. worn: [(share, mm), ...] taken from
    the edge by the stone. wander: how far, in mm, the smith's eye was off. ricasso: mm at the hilt that were never sharpened. nicks: [(x, depth, half length), ...].
    lugs: [(x, mm they stand out, mm before, mm behind), ...] on both sides."""

    def __init__(self, length, width, thick, bend=0.0, power=2.0, tip=90.0, tip_back=60.0, sharp=2.0, sharp_back=1.6, tip_at=-0.8, worn=None, wander=0.12, ricasso=0.0,
                 nicks=(), lugs=(), keen=0.16, start=-8.0, stations=90, more=(), seed=3):
        num = lambda a: [(0, a)] if np.isscalar(a) else a
        self.L, self.width, self.thick, self.bend, self.power = length, num(width), num(thick), bend, power
        self.tip, self.tip_back, self.sharp, self.sharp_back, self.tip_at = tip, tip_back, sharp, sharp_back, tip_at
        self.worn, self.keen, self.start, self.ricasso, self.nicks = num(worn or 0.0), keen, start, ricasso, list(nicks)
        self.lugs = list(lugs)
        self.form, self.fullers = 'wedge', ()
        g = np.random.default_rng(seed)
        self.sway = wander, [(k, g.uniform(0, 6.3), g.uniform(0, 6.3), g.uniform(0, 6.3)) for k in (1.7, 3.9, 7.3)]
        t = max(tip, tip_back)
        x = np.concatenate([[start, 0.0], np.linspace(0, length - t, int(stations * 0.55)), length - t * (1 - np.linspace(0, 1, int(stations * 0.45)) ** 0.8),
                            *[[c - w, c - w * 0.3, c + w * 0.35, c + w] for c, _, w in self.nicks],
                            *[np.concatenate([p - f * np.linspace(1, 0, 9), p + r * np.linspace(0, 1, 7)]) for p, _, f, r in self.lugs], np.ravel(more)])
        x = np.unique(np.round(np.clip(x, start, length), 3))
        self.x = x[np.concatenate([[True], np.diff(x) > 0.3])]
        self.x[-1] = length

    def _sway(self, x, i):
        a, w = self.sway
        return sum(a / (1 + j) * np.sin(x / self.L * 2 * math.pi * f[0] + f[1 + i]) for j, f in enumerate(w)) * ease(0, 60, x)

    def lines(self, x):
        x = np.asarray(x, float)
        u = np.clip(x / self.L, 0, 1)
        c = np.stack([x, -self.bend * u ** self.power], -1)
        d = -self.bend * self.power * u ** (self.power - 1) / self.L
        n = np.stack([-d, np.ones_like(d)], -1) / np.sqrt(1 + d * d)[..., None]
        w = along(self.width, u) / 2
        run = lambda t, p: 1 - np.clip((x - (self.L - t)) / t, 0, 1) ** p
        at = self.tip_at * w
        e = at + (w + self._sway(x, 0) - along(self.worn, u) - at) * run(self.tip, self.sharp)
        b = at + (-w + self._sway(x, 1) - at) * run(self.tip_back, self.sharp_back)
        for p, deep, half in self.nicks:
            e = e - deep * np.clip(1 - np.abs(x - p) / half, 0, 1) ** 0.8
        thin = np.clip((e - b) / (2 * w), 0, 1)
        for p, out, f, r in self.lugs:
            k = np.where(x < p, np.clip(1 - (p - x) / f, 0, 1) ** 1.7, np.clip(1 - (x - p) / r, 0, 1) ** 1.4) * out
            e, b = e + k, b - k
        return c, n, b, e, along(self.thick, u) / 2 * np.where(x > self.L - max(self.tip, self.tip_back), thin ** 0.6, 1.0)

    def flat(self, p):
        """For points in mm: how far along the blade and how far from its middle line towards the edge, mm, for whoever draws on it; and mm to the edge itself."""
        x, q, d = self.where(p)
        c, n, b, e, t = self.lines(np.clip(x, self.start, self.L))
        return np.stack([x, b + q * np.maximum(e - b, 0.3)], 1), d

    def loft(self, S, Z, Y, name='blade', mat='blade', left=None):
        """The solid through its lines: Z, Y [station, line]: how far from the middle line towards the edge, and the half thickness there. left: another Y for the left side."""
        c, n, *_ = self.lines(self.x)
        half = lambda s, y: np.stack([c[:, None, 0] + n[:, None, 0] * Z, s * y, c[:, None, 1] + n[:, None, 1] * Z], -1)
        S.skin('_' + name, np.concatenate([half(1, Y if left is None else left), half(-1, Y)[:, ::-1]], 1))
        S(f'{name} = _{name} | mat("{mat}")')
        return self

    # ---------------------------------------------- three ways to section a blade
    def pipe_back(self, S, pipe, web, quill=230.0, name='blade', mat='blade'):
        """A round rod along the back with a thin hollow-ground web below it; `quill` mm before the point the rod leaves the back and runs out as a rib while a false edge
        opens behind it. pipe: the rod's radius, web: half the web's thickness beside it, [(share, mm), ...]."""
        x, L = self.x, self.L
        c, n, b, e, t = self.lines(x)
        u = np.clip(x / L, 0, 1)
        W = np.maximum(e - b, 0.45)
        e, fade = b + W, np.clip(W / along(self.width, u), 0.02, 1)
        r = np.minimum(along(pipe, u) * np.minimum(1, fade * 1.6) ** 0.8, 0.26 * W)
        w = np.minimum(along(web, u) * np.minimum(1, fade * 1.5), r * 0.75)
        q = ease(L - quill, L - quill * 0.45, x)                                  # 0: the rod is the back; 1: it lies in the blade
        mid = (b + r) * (1 - q) + (b + (e - b) * 0.36) * q
        keen = np.minimum(self.keen / 2, 0.16 * W)
        Z, Y = [], []
        k = 1.0 - 0.45 * q                                                       # the rib is flatter than the rod
        for i, a in enumerate(np.radians([180, 158, 136, 116])):                  # behind the rod: its own round, or the false edge
            f = i / 4
            back = b + (mid - r * 0.90 - b) * f
            thin = keen + (np.minimum(w * 0.9, r * 0.6) - keen) * f ** 0.8
            Z.append((mid + r * math.cos(a)) * (1 - q) + back * q)
            Y.append(np.maximum(r * math.sin(a), keen) * (1 - q) + thin * q)
        j = np.arcsin(np.clip((w + 0.12 * r) / r, 0, 1))
        for f in np.linspace(0, 1, 7):
            a = math.radians(100) * (1 - f) + j * f
            Z.append(mid + r * np.cos(a) * (1 + 0.15 * q))
            Y.append(np.maximum(r * np.sin(a) * (1 - (1 - k) * np.sin(a) ** 2), w * 0.98))
        z0 = Z[-1]
        hone = np.minimum(1.3, (e - z0) * 0.2)
        for f in (0.05, 0.14, 0.28, 0.45, 0.62, 0.80, 0.92):                      # the hollow-ground web
            z = z0 + (e - hone - z0) * f
            Z.append(z)
            Y.append(keen * 1.9 + (w - keen * 1.9) * (1 - f) ** 1.25)
        Z += [e - hone, e]
        Y += [keen * 1.9, keen]
        Z, Y = np.stack(Z, 1), np.stack(Y, 1)
        Z = np.maximum.accumulate(Z + np.arange(Z.shape[1]) * 1e-3, 1)
        return self.loft(S, Z, Y, name, mat)

    def ground(self, S, form, fullers=(), corner=0.0, bevel=None, hone=1.1, name='blade', mat='blade', inner=9):
        """A solid section. form(q, x): the half thickness as a share of the blade's own, q from the back (0) to the edge (1). fullers: dicts with lo, hi: its rims as q at the
        place x, deep: mm at its deepest, from_, to: mm along the blade, end: how long its rounded ends are, floor: 0 a round trough, 1 a flat one. bevel: q of a crease
        at the place x. corner: mm by which the corners of the back are broken. hone: how wide the last bevel at the edge is."""
        x = self.x
        c, n, b, e, t = self.lines(x)
        W = np.maximum(e - b, 0.4)
        full = lambda f: np.broadcast_to(np.asarray(f(x) if callable(f) else f, float), x.shape)
        crease, cut = [], []                                                    # lines that must be edges, in order
        for f in fullers:
            lo, hi, deep, r = full(f['lo']), full(f['hi']), full(f['deep']), f.get('end', 40.0)
            m, h = (lo + hi) / 2, (hi - lo) / 2
            run = lambda d: np.sqrt(np.clip(1 - np.clip(1 - d / r, 0, 1) ** 2, 0, 1))
            k = np.minimum(run(x - f['from_']) if f['from_'] > self.start else 1.0, run(f['to'] - x))
            on = np.clip(k, 0, 1)
            h = np.maximum(h * on ** 0.8, 0.012)
            cut.append((m, h, deep * on, f.get('floor', 0.0)))
            crease.append((m - h, m + h))
        cols = [np.zeros_like(x)]
        if corner:
            cols.append(corner / W)
        marks = [m for pair in crease for m in pair] + ([full(bevel)] if bevel is not None else [])
        marks = sorted(marks, key=lambda a: float(np.median(a)))
        eps = 0.22 / W
        prev = cols[-1]
        ends = [1 - np.minimum(hone / W, 0.3)]
        for i, m in enumerate(marks + ends):
            inside = any(np.allclose(prev, lo) and np.allclose(m, hi) for lo, hi in crease) if i else False
            k = inner if inside else 4
            a, z = (prev + eps if i or corner else prev), m - eps
            z = np.maximum(z, a + 1e-4)
            cols += [a + (z - a) * f for f in np.linspace(0, 1, k)][0 if i or corner else 1:]
            if i < len(marks):
                cols.append(m)
            prev = m
        cols += ends + [np.ones_like(x)]
        Q = np.maximum.accumulate(np.stack(cols, 1) + np.arange(len(cols)) * 2e-5, 1)
        Q = np.minimum(Q / Q[:, -1:], 1.0)
        Y = np.stack([form(Q[:, j], x) for j in range(Q.shape[1])], 1) * t[:, None]
        for m, h, deep, floor in cut:
            s = np.clip(np.abs(Q - m[:, None]) / h[:, None], 0, 1)
            Y = Y - deep[:, None] * ((1 - s ** 2) * (1 - floor) + floor * np.minimum(1, (1 - s ** 4) * 1.15))
        keen = self.keen / 2 + (0.45 * t - self.keen / 2) * (1 - ease(self.ricasso, self.ricasso + 14, x)) * (self.ricasso > 0)
        Y = np.maximum(Y, keen[:, None] * (1 + 1.4 * np.minimum((1 - Q) * W[:, None] / hone, 1)))
        if corner:
            Y[:, 0] = np.maximum(Y[:, 0] - corner, keen)
        return self.loft(S, b[:, None] + W[:, None] * Q, Y, name, mat)


# ------------------------------------------------------------------ ornament: strokes with a width, to be cast in relief or cut into steel

class Ornament:
    """Strokes in a plane, each a line with a width along it. relief() lays them on a surface as cast metal; near() is the distance to them, for the engraver."""

    def __init__(self):
        self.s = []

    def stroke(self, line, width, taper=None):
        """width: mm at its widest; taper: [(share of its length, share of the width), ...]."""
        P, s = _line(line, 0.12)
        self.s.append((P, np.maximum(width / 2 * (along(taper, s / max(s[-1], 1e-9)) if taper else np.ones(len(s))), 0.03)))
        return self

    def leaf(self, root, tip, width, bow=0.0):
        """A pointed leaf from root to tip, `bow` of its length bent aside."""
        a, b = np.asarray(root, float), np.asarray(tip, float)
        u = np.linspace(0, 1, 14)[:, None]
        d = b - a
        return self.stroke(a + d * u + np.array([-d[1], d[0]]) * bow * np.sin(u * math.pi), width, [(0, 0.25), (0.18, 0.62), (0.42, 1.0), (0.72, 0.72), (0.92, 0.22), (1, 0.05)])

    def spiral(self, at, size, turn=0.0, hand=1, turns=1.3, width=0.8, eye=1.3):
        """A scroll running in from outside to its eye."""
        a = np.linspace(0, turns * 2 * math.pi, 70)
        r = size * np.exp(-0.30 * a)
        c, q = math.cos(turn), math.sin(turn)
        P = np.stack([r * np.cos(a), hand * r * np.sin(a)], 1) @ np.array([[c, q], [-q, c]]) + np.asarray(at, float)
        self.stroke(P, width, [(0, 0.7), (0.3, 1.0), (1, 0.6)])
        return self.stroke([P[-1], P[-1] + [0.02, 0.02]], width * eye)

    def ring(self, at, r, width, squash=1.0):
        a = np.linspace(0, 2 * math.pi, 60)
        return self.stroke(np.stack([r * np.cos(a), r * squash * np.sin(a)], 1) + np.asarray(at, float), width)

    def anchor(self, at, size, turn=0.0, cable=True):
        """An anchor fouled by its own cable; its ring towards +b when turn is 0. size: from crown to ring, mm. Returns the strokes of the cable apart, they lie on top."""
        c, q = math.cos(turn), math.sin(turn)
        T = lambda p: (np.asarray(p, float) * size) @ np.array([[c, q], [-q, c]]) + np.asarray(at, float) - np.array([-q, c]) * 0.46 * size
        k = size / 20
        self.stroke(T([(0, 0.90), (0, 0.0)]), 1.9 * k, [(0, 0.8), (1, 1.15)])
        self.stroke(T([(-0.33, 0.80), (0.33, 0.80)]), 1.9 * k, [(0, 0.75), (0.5, 1.15), (1, 0.75)])
        for s in (-1, 1):
            self.stroke(T(curve([(0, 0.0), (0.17 * s, 0.03), (0.34 * s, 0.14), (0.45 * s, 0.32)], 8)), 1.9 * k, [(0, 1.2), (0.8, 0.85), (1, 0.4)])
            self.stroke(T([(0.51 * s, 0.17), (0.39 * s, 0.29), (0.25 * s, 0.30)]), 2.6 * k, [(0, 0.15), (0.5, 1.0), (1, 0.15)])
        self.stroke(T(np.stack([0.075 * np.cos(np.linspace(0, 2 * math.pi, 24)), 0.985 + 0.075 * np.sin(np.linspace(0, 2 * math.pi, 24))], 1)), 1.0 * k)
        rope = Ornament()
        if cable:
            rope.stroke(T(curve([(0.05, 1.05), (0.27, 1.00), (0.37, 0.80), (0.22, 0.60), (-0.04, 0.50), (-0.24, 0.36), (-0.25, 0.14), (-0.10, -0.09), (0.12, -0.14), (0.34, -0.06)], 8)),
                        1.05 * k)
        return rope

    def vine(self, x0, x1, amp, swings, width=0.8, z=0.0):
        """A running scroll along x: a waving stem, a spiral with leaves curled into every hollow of it."""
        L = (x1 - x0) / swings
        x = np.linspace(x0, x1, 24 * swings)
        self.stroke(np.stack([x, z + amp * 0.80 * np.sin(math.pi * (x - x0) / L)], 1), width, [(0, 0.5), (0.03, 1), (0.96, 1), (1, 0.4)])
        for i in range(swings):
            s = 1 if i % 2 == 0 else -1
            c = np.array([x0 + (i + 0.54) * L, z - s * amp * 0.10])
            a = np.linspace(0, 2.7 * math.pi, 60)
            r = np.linspace(L * 0.50, amp * 0.16, 60) ** 1.0
            P = c + np.stack([-r * np.cos(a) * 0.86, -s * r * np.sin(a) * min(1.0, amp * 1.55 / L)], 1)
            self.stroke(P, width * 0.85, [(0, 0.9), (0.5, 1.0), (1, 0.7)])
            self.stroke([P[-1], P[-1] + [0.02, 0.0]], width * 2.0)
            for k, (j, out) in enumerate(((13, 0.50), (22, 0.62), (31, 0.42))):    # leaves on the outer side
                d = unit(P[j] - c)
                e = unit(P[j + 1] - P[j])
                self.leaf(P[j], P[j] + (d * 0.72 + e * 0.85) * amp * out * 1.35, width * 2.5, 0.18 * s)
        return self

    def flourish(self, x0, x1, amp, loops, width=0.7, z=0.0, seed=2):
        """A pen's flourish: running loops of a hand that writes nothing."""
        g = np.random.default_rng(seed)
        t = np.linspace(0, 2 * math.pi * loops, 60 * loops)
        size = PchipInterpolator(np.arange(loops + 2) * 2 * math.pi, np.r_[0.35, g.permutation(np.linspace(0.28, 1.0, loops)), 0.3])(t + math.pi)
        lean = 0.42
        v = -np.cos(t) * amp * size
        x = x0 + (x1 - x0) * t / t[-1] - np.sin(t) * amp * 0.55 * size + lean * v
        w = width * (0.45 + 0.75 * np.clip(-np.gradient(v) / np.abs(np.gradient(v)).max(), 0, 1))
        P, s = _line(np.stack([x, z + v], 1), 0.12)
        self.s.append((P, np.interp(np.linspace(0, 1, len(P)), np.linspace(0, 1, len(w)), w) / 2))
        return self

    def near(self, q):
        """mm to the nearest stroke, inside negative."""
        if not hasattr(self, '_t'):
            self._w = np.concatenate([w for _, w in self.s])
            self._t = cKDTree(np.concatenate([p for p, _ in self.s]))
        d, i = self._t.query(np.asarray(q, float), 6, workers=-1)
        return (d - self._w[i]).min(1)

    def relief(self, cast, surface, high=0.9, blend=0.5, sink=0.25, power=2.2, wide=0.0, carve=None):
        """The strokes as metal on a surface: surface(line) gives points and outward normals for points of the plane; high: mm they stand above it (or a share of their
        half width if below 0)."""
        for P, w in self.s:
            Q, N = surface(P)
            h = np.full(len(w), high) if high > 0 else -high * w
            t = h / 2 + sink
            cast.bar(Q + N * (h - t)[:, None], np.maximum(w + wide, 0.3), t, N, power, blend, carve=carve)
        return self


# ------------------------------------------------------------------ painters (see hard.py: Texels in, linear colour, roughness, metal and height in mm out)

def _step(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def _mix(a, b, t):
    t = np.asarray(t, np.float32)
    return np.asarray(a, np.float32) * (1 - t[:, None]) + np.asarray(b, np.float32) * t[:, None]


def shining(b, tint=(0.60, 0.592, 0.575), rough=0.25, age=0.2, hone=1.8, cuts=24, freckles=0.0, hilt=0.4, heat=0.0):
    """The steel of a blade b somebody looks after: the lines of stone and cloth follow its curve, grey oxide lies like breath where the cloth passes over, the edge is honed
    bright with the stone's slanting marks. age: how grey it has grown, cuts: scratches from use, freckles: rust that was scoured out and left its pits, hilt: how dark the last
    finger's breadth before the guard is, where no cloth reaches."""
    tint = np.asarray(tint, np.float32)
    def f(t):
        u, d = b.flat(t.p)
        x, z = u[:, 0], u[:, 1]
        q = np.stack([x, z, np.sign(t.p[:, 1]) * 60], 1).astype(np.float32)
        g = lambda size, run, k, o=3: jit.fbm(q * np.float32([1 / run, 1, 1]) + np.float32(31.7 * k), np.full(3, 1 / size, np.float32), o, 0.5, k)
        line, silk, breath, cloud = g(0.17, 170, 1, 2), g(1.1, 90, 2, 3), g(7, 9, 3, 4), g(26, 4, 4, 4)
        old = np.clip(age * (1.5 * _step(0.44, 0.74, 0.5 * breath + 0.5 * cloud) + 0.35 * t.hollow2 + 0.25 * t.hollow) - 0.5 * t.ridge, 0, 1)
        c = tint * (0.93 + 0.14 * silk)[:, None]
        c = _mix(c, tint * np.float32([0.44, 0.44, 0.455]), 0.75 * old)
        r = rough + 0.13 * (line - 0.5) + 0.10 * (silk - 0.5) + 0.20 * old - 0.03 * t.ridge
        h = 0.0032 * (line - 0.5) + 0.012 * (g(16, 5, 5, 2) - 0.5)
        if freckles:
            where = _step(0.50, 0.74, g(17, 3, 22, 4)) * freckles                # a dark breath, and in it grains of every size
            pit = _step(0.50, 0.74, 0.62 * t.noise(0.75, 4, 21) + 0.38 * t.noise(3.2, 3, 28) + 0.10 * (where - 0.6)) * _step(0.05, 0.6, where)
            c = _mix(_mix(c, (0.150, 0.132, 0.118), 0.45 * where), (0.050, 0.030, 0.019), 0.88 * pit)
            r, h = r + 0.12 * where + 0.22 * pit, h - 0.013 * pit
        s = t.scratches(cuts, 26, 0.05, (0.75, 0, 0.65), 0.45, 23) if cuts else np.zeros(len(t), np.float32)
        c, r, h = _mix(c, tint * 1.10, 0.35 * s), r + 0.12 * s, h - 0.010 * s
        band = _step(hone * 1.12, hone * 0.88, d + 0.35 * hone * (g(30, 2, 24, 2) - 0.5)) * (x > max(b.ricasso, 4))
        stone = jit.fbm(np.stack([(x + z) / 40, (x - z) * 1.0, q[:, 2]], 1).astype(np.float32), np.full(3, 1 / 0.16, np.float32), 2, 0.5, 25)
        c = _mix(c, tint * 1.13, 0.85 * band)
        r = r * (1 - band) + (0.20 + 0.22 * stone) * band
        h = h * (1 - band) + 0.004 * band * (stone - 0.5)
        if heat:                                                                 # a breath of straw and blue where the smith drew the temper at the root
            c = c * (1 - heat * _step(70, 6, x)[:, None] * np.float32([0.10, 0.22, 0.42]))
        damp = np.clip(hilt * _step(26, 0, x + 9 * (t.noise(5, 3, 26) - 0.5)) * (0.55 + 0.8 * t.noise(2.4, 4, 27)), 0, 0.9)
        c = _mix(c, (0.085, 0.066, 0.050), damp)
        return c, r + 0.25 * damp, 1 - 0.35 * damp - (0.45 * pit if freckles else 0.0), h
    return f


def etched(painter, b, art, field, deep=0.030, ground=0.62, dark=0.55):
    """A blade's painter with ornament etched into it: art, an Ornament in the blade's own plane (mm along it, mm from its middle line), keeps the polish; the ground of the panel
    round it was bitten back matt by the acid. field(u): mm inside the panel's border."""
    def f(t):
        c, r, m, h, *more = painter(t)
        u, _ = b.flat(t.p)
        w = np.asarray(field(u), np.float32)
        on = np.nonzero(w > -0.5)[0]
        if len(on):
            d = art.near(u[on]).astype(np.float32)
            bit = _step(-0.02, 0.16, d) * _step(0.0, 0.22, w[on])
            line = np.exp(-((d - 0.05) / 0.11) ** 2) * _step(0.0, 0.2, w[on])      # black stays in the step for ever
            k = 0.55 + 0.45 * t.noise(9, 3, 61)[on]
            c = np.array(c, np.float32)
            c[on] = _mix(_mix(c[on], np.asarray(c[on]) * ground, bit), (0.045, 0.037, 0.030), dark * line * k)
            r, h = np.array(r, np.float32), np.array(h, np.float32)
            r[on] = r[on] + (0.52 + 0.10 * (t.noise(0.35, 2, 62)[on] - 0.5) - r[on]) * bit * 0.9
            h[on] = h[on] - deep * bit + 0.006 * bit * (t.noise(0.3, 2, 63)[on] - 0.5)
        return (c, r, m, h, *more)
    return f


def gilt(wear=0.45, dirt=0.75, colour=(0.93, 0.625, 0.235), under=(0.74, 0.535, 0.27)):
    """Fire-gilded brass: burnished where it stands out, matt and reddish in the ground, the paler brass looking through where a hand has rubbed for sixty years."""
    def f(t):
        low = np.clip(0.85 * t.hollow + 0.55 * t.hollow2, 0, 1)
        rub = np.clip(wear * (1.1 * t.ridge + 0.55 * t.ridge2) * _step(0.30, 0.62, t.noise(4.5, 4, 1)) + 0.6 * wear * _step(0.60, 0.74, t.noise(13, 4, 2)), 0, 1)
        c = np.asarray(colour, np.float32) * (0.93 + 0.14 * t.noise(8, 3, 3))[:, None]
        c = _mix(c, np.asarray(colour) * (0.60, 0.45, 0.36), 0.80 * low)
        c = _mix(c, under, 0.8 * rub)
        soot = dirt * _step(0.40, 0.95, t.hollow + 0.25 * t.hollow2) * (0.45 + 0.75 * t.noise(1.8, 3, 4))
        c = _mix(c, (0.040, 0.026, 0.015), np.clip(soot, 0, 0.88))
        s = t.scratches(36, 8, 0.04, None, 1, 5)
        r = 0.235 + 0.24 * low + 0.10 * (t.noise(1.5, 3, 6) - 0.5) + 0.05 * (t.noise(9, 3, 7) - 0.5) + 0.10 * s + 0.35 * soot
        return c, r, 1 - 0.45 * np.clip(soot, 0, 1), 0.012 * (t.noise(4.5, 3, 8) - 0.5) - 0.006 * s - 0.010 * low * t.noise(0.5, 2, 9)
    return f


def rayskin(colour=(0.64, 0.555, 0.40), between=(0.145, 0.105, 0.066), size=1.18, worn=0.5):
    """The skin of a ray over a wooden grip: pearls packed as they grew, polished by the hand on their tops, sixty years of it dark between them."""
    def f(t):
        d = np.minimum(t.spots(size, 1) / 0.60, (t.spots(size * 1.9, 2) + 0.12) / 0.44)
        top = np.sqrt(np.clip(1 - d * d, 0, 1))
        c = _mix(np.asarray(between) * 1.0, np.asarray(colour), _step(0.10, 0.55, top))
        c = c * (0.86 + 0.28 * t.noise(6, 4, 3))[:, None]
        c = _mix(c, np.asarray(colour) * (0.80, 0.68, 0.50), 0.55 * _step(0.45, 0.72, t.noise(15, 4, 4)))
        hand = worn * _step(0.35, 0.65, t.noise(22, 3, 5))
        c = _mix(c, np.asarray(colour) * 1.16, 0.5 * hand * _step(0.6, 0.95, top))
        return c, 0.60 - 0.22 * _step(0.3, 0.9, top) - 0.08 * hand, np.zeros(len(t), np.float32), 0.150 * top * (1 - 0.35 * hand)
    return f


def twisted(painter, g, lay=1.5, deep=0.10, thin=None):
    """Wire laid of two strands wound round a handle() g: the furrows run slantwise over whatever metal the painter gives. thin: the pitch (mm) of close turns drawn with it, when
    the whole grip is bound and the wire is not a body of its own."""
    R = float(np.mean(g['a'] + g['b']) / 2)
    def f(t):
        c, r, m, h, *more = painter(t)
        z = np.interp(t.p[:, 0], g['x'], g['z'])
        a = np.arctan2(t.p[:, 2] - z, t.p[:, 1])
        s = np.cos(2 * math.pi * (a * R / lay + t.p[:, 0] / lay))
        dark = 0.75 * _step(-0.25, -0.95, s)
        if thin:
            v = (t.p[:, 0] / thin - a / (2 * math.pi)) % 1.0
            edge = np.abs(v - 0.5) * 2
            h = h + 0.34 * thin * np.sqrt(np.clip(1 - edge ** 2, 0, 1))
            dark = np.clip(dark + _step(0.72, 0.98, edge), 0, 1)
        c = _mix(c, np.asarray(c) * 0.16, 0.85 * dark)
        return (c, r + 0.22 * dark, m, h + deep * s, *more)
    return f


def hide(colour=(0.050, 0.030, 0.019), worn=0.4, shine=0.5, grain=0.9, creases=0.5, raw=(0.21, 0.125, 0.068)):
    """Leather that lives in a hand: nearly black with sweat, polished where the palm lies, creased, its edges worn back to the raw hide."""
    def f(t):
        c = np.asarray(colour, np.float32) * (0.70 + 0.60 * t.noise(8, 4, 1))[:, None]
        pore = t.noise(grain * 0.55, 3, 2)
        crease = t.net(3.6, 0.22, 3, None, 0.5) * _step(0.42, 0.66, t.noise(11, 3, 4)) * creases
        rub = np.clip(worn * (1.05 * t.ridge + 0.5 * t.ridge2) * _step(0.26, 0.58, t.noise(2.6, 4, 5)) + 0.35 * worn * _step(0.58, 0.74, t.noise(9, 4, 6)), 0, 1)
        c = _mix(c, raw, 0.75 * rub)
        c = _mix(c, np.asarray(colour) * 0.35, np.clip(0.7 * crease + 0.35 * t.hollow, 0, 0.9))
        palm = shine * _step(0.34, 0.66, t.noise(28, 3, 7))
        r = 0.66 - 0.30 * palm - 0.05 * t.ridge2 + 0.14 * (pore - 0.5) + 0.15 * crease
        return c, r, np.zeros(len(t), np.float32), 0.055 * (pore - 0.5) - 0.07 * crease + 0.04 * (t.noise(3.4, 3, 8) - 0.5)
    return f


def corded(painter, g, pitch=3.1, deep=0.34, span=None, hand=1):
    """Leather that was drawn wet over a cord: the turns stand out through it."""
    def f(t):
        c, r, m, h, *more = painter(t)
        z = np.interp(t.p[:, 0], g['x'], g['z'])
        a = np.arctan2(t.p[:, 2] - z, t.p[:, 1]) / (2 * math.pi)
        lo, hi = span or (g['x'][0], g['x'][-1])
        on = _step(lo, lo + 2.5, t.p[:, 0]) * _step(hi, hi - 2.5, t.p[:, 0])
        w = np.cos(2 * math.pi * (t.p[:, 0] / pitch + hand * a))
        top = _step(0.2, 1.0, w) * on
        c = _mix(c, np.asarray(c) * 1.55, 0.5 * top)
        c = _mix(c, np.asarray(c) * 0.55, 0.6 * _step(-0.3, -1.0, w) * on)
        return (c, r - 0.10 * top, m, h + deep * 0.5 * w * on, *more)
    return f


def forged(tint=(0.42, 0.41, 0.395), scale=(0.075, 0.064, 0.056), left=0.4, rough=0.42, bright=0.7, rust=0.15):
    """Iron from the fire and the file: brown-black scale in the hollows of the hammer, filed and handled bright along the edges. left: how much of the scale is still there."""
    def f(t):
        cloud = 0.6 * t.noise(13, 5, 1) + 0.4 * t.noise(3.2, 4, 2)
        off = np.clip(bright * (1.1 * t.ridge + 0.55 * t.ridge2) * (0.55 + 0.7 * t.noise(3.5, 3, 3)), 0, 1)
        m = np.clip(left * 1.7 * _step(0.38, 0.66, cloud) + 0.65 * t.hollow + 0.45 * t.hollow2 - off, 0, 1)
        c = np.asarray(tint, np.float32) * (0.88 + 0.24 * t.noise(5, 4, 4))[:, None]
        c = _mix(c, scale, 0.92 * m)
        c = _mix(c, np.asarray(tint) * 1.25, 0.7 * off)
        pit = _step(0.60, 0.70, t.noise(1.1, 4, 5)) * _step(0.52, 0.70, t.noise(12, 3, 6)) * (0.35 + 0.65 * m)
        c = _mix(c, (0.120, 0.052, 0.024), rust * (0.9 * pit + 0.7 * _step(0.62, 0.80, t.noise(6, 4, 7)) * m))
        s = t.scratches(46, 12, 0.055, None, 1, 8)
        c = _mix(c, np.asarray(tint) * 1.15, 0.4 * s)
        r = rough + 0.20 * m - 0.12 * off + 0.14 * (t.noise(1.6, 3, 9) - 0.5) + 0.08 * s + 0.14 * pit
        return c, r, 1 - 0.40 * m - 0.45 * rust * pit, -0.045 * pit - 0.008 * s + 0.022 * (t.noise(2.2, 3, 10) - 0.5)
    return f


def blackened(wear=0.5, colour=(0.026, 0.026, 0.030), steel=(0.36, 0.355, 0.35), rough=0.40):
    """Steel boiled black in oil, rubbed back to grey along whatever a glove, a sleeve or a scabbard touches."""
    def f(t):
        off = np.clip(wear * (1.05 * t.ridge + 0.45 * t.ridge2) * (0.45 + 0.85 * t.noise(3.0, 4, 1)) + 0.45 * wear * _step(0.62, 0.78, t.noise(10, 4, 2)), 0, 1)
        c = np.asarray(colour, np.float32) * (0.75 + 0.5 * t.noise(9, 4, 3))[:, None]
        c = _mix(c, (0.050, 0.036, 0.026), 0.5 * _step(0.50, 0.78, t.noise(15, 4, 4)))
        c = _mix(c, steel, 0.85 * off)
        s = t.scratches(30, 9, 0.045, None, 1, 5)
        c = _mix(c, steel, 0.45 * s)
        r = rough + 0.12 * (t.noise(1.7, 3, 6) - 0.5) - 0.08 * off + 0.05 * (t.noise(12, 3, 7) - 0.5)
        return c, r, 0.72 + 0.28 * np.maximum(off, s), -0.006 * s - 0.004 * off + 0.010 * (t.noise(3, 3, 8) - 0.5)
    return f


def inlaid(painter, lines, colour=(0.95, 0.66, 0.255), worn=0.35, high=0.035):
    """Wire of gold hammered into a cut ground. lines: [(points in space, half width at each), ...]; where hands rub, some of it has come out."""
    P = np.concatenate([p for p, _ in lines])
    W = np.concatenate([np.broadcast_to(w, (len(p),)) for p, w in lines])
    tree = cKDTree(P)
    def f(t):
        c, r, m, h, *more = painter(t)
        d, i = tree.query(t.p, 4, distance_upper_bound=2.0, workers=-1)
        e = (np.where(np.isfinite(d), d, 9.0) - W[np.minimum(i, len(P) - 1)]).min(1).astype(np.float32)
        gone = worn * _step(0.50, 0.66, t.noise(3.4, 4, 71) + 0.22 * t.ridge)
        soft = max(0.08, 0.75 * t.mm)                                            # never sharper than the sheet can show
        k = _step(soft, -soft, e) * (1 - gone)
        edge = np.exp(-((e - 0.06) / 0.10) ** 2)
        c = _mix(_mix(c, np.asarray(c) * 0.45, 0.6 * edge), np.asarray(colour) * (0.90 + 0.2 * t.noise(2, 3, 72))[:, None], k)
        return (c, r + (0.27 + 0.08 * t.noise(0.8, 2, 73) - r) * k, m + (1 - m) * k, h + high * k - 0.012 * _step(0.1, -0.05, e) * gone, *more)
    return f


def hooped(painter, xs, half=0.45, colour=(0.95, 0.66, 0.255), worn=0.3, high=0.03):
    """Hoops of gold let into a turned body of the hilt, at the places xs along it."""
    def f(t):
        c, r, m, h, *more = painter(t)
        e = np.abs(t.p[:, :1] - np.asarray(xs, np.float32)[None]).min(1) - half
        soft = max(0.08, 0.75 * t.mm)
        k = _step(soft, -soft, e) * (np.abs(t.n[:, 0]) < 0.9) * (1 - worn * _step(0.50, 0.64, t.noise(3.0, 4, 74) + 0.22 * t.ridge))
        c = _mix(c, np.asarray(colour) * (0.90 + 0.2 * t.noise(2, 3, 75))[:, None], k)
        return (c, r + (0.27 + 0.08 * t.noise(0.8, 2, 76) - r) * k, m + (1 - m) * k, h + high * k, *more)
    return f


def wyrmbone(b, colour=(0.70, 0.625, 0.490), vein=(0.115, 0.076, 0.050), ember=0.055):
    """Dragon-bone alloy (docs/design/bosses/red_lieutenant_kota_api.md): pale cream-white with subtle dark veins, ground and honed as steel is, and in the dark a breath of
    orange along the veins, where the heat of the volcano has never quite left it."""
    base, run = shining(b, colour, 0.27, 0.0, 1.6, 10, 0.0, 0.15), (1, 0, 0)
    def f(t):
        c, r, m, h = base(t)
        x, d = b.flat(t.p)
        cloud = t.noise(30, 4, 81, (run, 3))
        net = np.clip(t.net(38, 0.62, 82, (run, 2.6)) * (0.30 + 0.95 * t.noise(24, 3, 83)) + 0.55 * t.net(14, 0.30, 84, (run, 2.0)) * _step(0.48, 0.64, t.noise(28, 3, 85)), 0, 1)
        net = net * _step(0.4, 2.6, d)                                           # the hone has taken them off the edge
        c = c * (0.84 + 0.30 * cloud)[:, None] * np.float32([1, 0.985 - 0.02, 0.95])
        c = _mix(c, np.asarray(colour) * (0.72, 0.60, 0.45), 0.35 * _step(0.50, 0.75, t.noise(9, 4, 86, (run, 5))))
        c = _mix(c, vein, 0.66 * net)
        heat = (0.20 + 0.80 * net) * _step(0.30, 0.72, 0.45 * cloud + 0.55 * t.noise(60, 2, 87, (run, 3))) * _step(0.0, 5.0, d)
        return c, r + 0.10 * net, 0.42 * (1 - 0.6 * net), h - 0.012 * net, np.float32([1.0, 0.31, 0.055])[None] * (ember * heat)[:, None]
    return f


def drawn(ornament, surface):
    """The strokes of an Ornament laid on a surface(points of the plane) -> (points, normals), for inlaid(). The points must lie on the skin of the piece itself."""
    return [(surface(P)[0], w) for P, w in ornament.s]


def lifted(lines, by):
    """Lines given as (points, normals), lifted off the middle of a plate onto its outer skin."""
    return [P + N * by for P, N in lines]


# ------------------------------------------------------------------ the officer's sabre

class Bowl:
    """The surface a guard is cast on, from the blade out and back round the hand: its line at the knuckles (x, r), and how far it reaches on the other sides as shares of r
    (right, back, left) of a superellipse."""

    def __init__(self, line, right=0.87, back=0.8, left=0.6, power=2.3):
        q = curve(line, 10)
        self.q, self.s = _line(q, 0.4)
        self.k, self.p = (right, back, left), power

    def rho(self, a):
        """The share of r at the angle a: 0 at the knuckles, pi/2 on the right, pi at the back, -pi/2 on the left."""
        c, s = np.cos(a), np.sin(a)
        right, back, left = self.k
        return (np.abs(c / np.where(c >= 0, 1.0, back)) ** self.p + np.abs(s / np.where(s >= 0, right, left)) ** self.p) ** (-1 / self.p)

    def at(self, s, a):
        s, a = np.broadcast_arrays(np.asarray(s, float), np.asarray(a, float))
        x, r = (np.interp(s, self.s, self.q[:, i]) for i in (0, 1))
        k = r * self.rho(a)
        return np.stack([x, -k * np.sin(a), k * np.cos(a)], -1)

    def normal(self, s, a):
        s, a = np.broadcast_arrays(np.asarray(s, float), np.asarray(a, float))
        ds = self.at(np.minimum(s + 0.8, self.s[-1]), a) - self.at(np.maximum(s - 0.8, 0), a)
        da = self.at(s, a + 0.02) - self.at(s, a - 0.02)
        n = unit(np.cross(ds, da))
        return n

    def grid(self, s0, s1, step=0.5):
        """The surface unrolled between two places of its line: s, a, points, normals, and mm across it from the knuckles (right side positive). It runs 12 degrees over
        its own seam at the back."""
        s = np.arange(s0, s1 + step, step)
        a = np.radians(np.linspace(-192, 192, int(self.q[:, 1].max() * 6.7 / step)))
        s, a = np.meshgrid(s, a, indexing='ij')
        P = self.at(s, a)
        w = np.cumsum(np.linalg.norm(np.diff(P, axis=1, prepend=P[:, :1]), axis=2), axis=1)
        k = np.argmin(np.abs(a[0]))
        return s, a, P, self.normal(s, a), w - w[:, k:k + 1]

    def rims(self, s, a, inside):
        """The lines on that grid where `inside` is 0: [(points, normals), ...], the longest first."""
        from skimage.measure import find_contours
        out = []
        for c in find_contours(inside, 0.0):
            i, j = c.T
            si, ai = np.interp(i, np.arange(len(s)), s[:, 0]), np.interp(j, np.arange(a.shape[1]), a[0])
            P = self.at(si, ai)
            if len(P) > 8:
                out.append((P, self.normal(si, ai)))
        return sorted(out, key=lambda q: -np.linalg.norm(np.diff(q[0], axis=0), axis=1).sum())

    def seen(self, q, side=1):
        """Points and normals for places (x, z) of the side view, right (1) or left (-1): the ornament is drawn as one looks at it."""
        q = np.asarray(q, float)
        a = np.linspace(0, math.pi, 721) * side
        first = np.argmax(self.q[:, 1])
        s = np.interp(-q[:, 0], -self.q[:, 0], self.s)
        r = np.interp(s, self.s, self.q[:, 1])
        z = self.rho(a) * np.cos(a)
        ang = np.interp(np.clip(-q[:, 1] / r, -1, 0.8), -z, a)
        return self.at(s, ang), self.normal(s, ang)


def _strap_back(cast, g, spread, thick=0.9, over=0.6, x0=None, x1=None, blend=1.2):
    """A back strap: a plate lying on the back of a handle() g, reaching spread(x) degrees up its sides."""
    lo, hi = x0 if x0 is not None else g['x'][0], x1 if x1 is not None else g['x'][-1]
    x = np.arange(lo - 3, hi + 3.01, 0.5)
    a, b, z = (np.interp(x, g['x'], g[k]) for k in ('a', 'b', 'z'))
    top = np.array([spread(v) for v in x])
    t = np.radians(np.linspace(-1, 1, 110)[None] * (top[:, None] + 12) - 90)
    e = 2 / g['power']
    c, q = np.cos(t), np.sin(t)
    N = unit(np.stack([0 * t, c * a[:, None], q * b[:, None]], -1))
    P = np.stack([np.broadcast_to(x[:, None], t.shape), np.sign(c) * np.abs(c) ** e * b[:, None], z[:, None] + np.sign(q) * np.abs(q) ** e * a[:, None]], -1) + N * over
    inside = (np.radians(top)[:, None] - np.abs(t + math.pi / 2)) * ((a + b) / 2)[:, None]
    ends = np.minimum(x - lo, hi - x)[:, None]
    return cast.shell(P, N, thick, np.minimum(inside, ends), blend, thick * 0.9)


def _body(cast, rows, power=2.1, blend=1.5, carve=None):
    """A cast body on a bent axis, a pommel for instance: rows (x, z of its middle, half height, half width)."""
    r = np.array(sorted(rows), float)
    x = np.linspace(r[0, 0], r[-1, 0], max(20, int((r[-1, 0] - r[0, 0]) / 0.4)))
    z, h, w = PchipInterpolator(r[:, 0], r[:, 1:])(x).T
    return cast.bar(np.stack([x, 0 * x, z], 1), w, h, (0, 0, 1), power, blend, carve=carve)


def _plane(line, n=8):
    """A line drawn in the middle plane (x, z): its points, the normals to the left of its course, the share of its length at each."""
    p = curve(line, n)
    d = unit(np.gradient(p, axis=0))
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    return np.stack([p[:, 0], 0 * s, p[:, 1]], 1), np.stack([-d[:, 1], 0 * s, d[:, 0]], 1), s / s[-1]


def space(line, n=8):
    """A smooth line through points in space, and the share of its length at each point."""
    q = np.asarray(line, float)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))]
    from scipy.interpolate import CubicSpline
    t = np.linspace(0, s[-1], n * len(q))
    return CubicSpline(s, q)(t), t / s[-1]


def braid(cast, x, a, b, z=0.0, r=0.75, half=2.6, bights=9, over=0.55, blend=0.15):
    """A Turk's head: one wire plaited three times round a grip whose half sizes there are a (z) and b (y)."""
    t = np.linspace(0, 6 * math.pi, 420)
    h = over * np.cos(2 * bights * t / 3 + 0.6)
    P = np.stack([x + half * np.sin(bights * t / 3), np.cos(t) * (b + r + h), z + np.sin(t) * (a + r + h)], 1)
    return cast.bar(P, r, r, unit(np.stack([0 * t, np.cos(t), np.sin(t)], 1)), 2, blend)


def _drop(u, v, length, r0, r1):
    """How deep (mm) points lie in a drop that begins at 0 with radius r0 and runs along u to `length`, ending with radius r1."""
    k = np.clip(u / length, 0, 1)
    return r0 + (r1 - r0) * k - np.hypot(u - k * length, v)


def officer(preview=None, view='front', keep=None):
    """A naval officer's sabre of some sixty years ago: pipe-backed blade with a quill point, half-basket guard of gilt brass cast in openwork round a fouled anchor, back
    strap and pommel in one, a grip of white ray skin bound with three wires."""
    S = M.Solids('officer')
    b = Forged(790, [(0, 29.5), (0.35, 27.0), (0.68, 24.0), (0.82, 23.4), (1, 22)], 7.6, bend=46, tip=150, tip_back=95, sharp=2.3, sharp_back=1.5, tip_at=-0.22, wander=0.10,
               ricasso=0, more=np.linspace(540, 790, 40))
    b.pipe_back(S, [(0, 3.9), (0.4, 3.2), (0.72, 2.5), (1, 1.6)], [(0, 1.55), (0.5, 1.15), (0.8, 0.95), (1, 0.7)])
    # ---- the guard: plate, knuckle bow and half basket are one casting
    B = Bowl([(0.2, 0.5), (0.0, 12), (-0.8, 24), (-3.0, 34.5), (-9.0, 44.5), (-21, 51.5), (-42, 55.0), (-66, 54.3), (-90, 48.6), (-108, 38.5), (-119.5, 26.5), (-125, 15), (-126.5, 9)])
    side = lambda q: B.seen(q)
    g = Cast(0.38)
    s, a = np.meshgrid(np.linspace(0, 62, 170), np.radians(np.linspace(-180, 180, 620)), indexing='ij')
    P, N = B.at(s, a), B.normal(s, a)
    R, deg = np.hypot(P[..., 1], P[..., 2]), np.degrees(a)
    left_ = [-180, -150, -120, -90, -60, -30, -14, 0], [27.0, 24.5, 23.0, 23.5, 27.0, 34.0, 41.0, 46.0]
    right_ = [0, 15, 45, 90, 130, 165, 180], [47.5, 46.5, 41.0, 34.0, 29.0, 26.5, 27.0]
    g.shell(P, N, 1.2, np.where(deg <= 0, np.interp(deg, *left_), np.interp(deg, *right_)) - R, 1.0, 0.7)
    front = np.argmax(B.q[:, 1])
    def ledge(k, table):                                                        # the plate's outline, as places on the bowl
        r = np.interp(np.degrees(k), *table)
        return np.array([np.interp(l, B.q[:front, 1] * f, B.s[:front]) for l, f in zip(r, B.rho(k))])
    k = np.radians(np.linspace(-5, -180, 70))
    g.bar(B.at(ledge(k, left_), k), 1.9, 1.9, B.normal(ledge(k, left_), k), 2, 1.4)
    k = np.radians(np.linspace(4, 176, 70))
    g.bar(B.at(ledge(k, right_), k) + B.normal(ledge(k, right_), k) * 0.5, 1.5, 1.4, B.normal(ledge(k, right_), k), 2, 0.8)
    t = np.linspace(30, B.s[-1], 150)                                           # the knuckle bow, its borders raised, a long leaf down its middle
    P, N, u = B.at(t, 0 * t), B.normal(t, 0 * t), np.linspace(0, 1, 150)
    w = np.interp(u, [0, 0.14, 0.35, 0.62, 0.85, 1], [11, 7.6, 6.8, 6.6, 5.4, 4.6])
    g.bar(P, w, np.interp(t, [30, 54], [0.8, 1.7]), N, 4.5, 1.5)
    for k in (-1, 1):
        g.bar(P + np.array([0, 1.0, 0]) * ((w - 0.95) * k)[:, None] + N * np.interp(t, [36, 60], [-0.3, 1.4])[:, None], 1.0, 1.0, N, 2, 0.5)
    g.bar(P[10:-20] + N[10:-20] * 1.2, np.interp(u, [0.05, 0.2, 0.5, 0.88], [0.4, 2.6, 1.5, 0.3])[10:-20], 1.1, N[10:-20], 1.5, 0.4)
    rim = curve([(-113, 37.0), (-107, 38.6), (-95, 37.2), (-80, 31.0), (-64, 19.5), (-49, 5.5), (-34, -7.8), (-20, -17.6), (-9, -23.8), (-3.2, -26.2)], 8)
    P, N = side(rim)
    g.bar(P, 2.3, 2.0, N, 2, 1.6)
    # openwork: an oval with a fouled anchor, long bars that sweep past it, volutes and leaves between them
    o, ra, rb = np.array([-47.0, 23.5]), 18.5, 15.5
    y = np.stack(np.meshgrid(np.linspace(-21, 21, 100), np.linspace(-19, 19, 90), indexing='ij'), -1).reshape(-1, 2)
    P, N = side(o + y)
    g.shell(P - N * 0.9, N, 0.8, (1 - np.hypot(y[:, 0] / ra, y[:, 1] / rb)) * 17, 0.6, 0.4)
    q = np.linspace(0, 2 * math.pi, 100)
    P, N = side(o + np.stack([ra * np.cos(q), rb * np.sin(q)], 1))
    g.bar(P, 1.7, 1.9, N, 2, 0.6)
    A = Ornament()
    rope = A.anchor(o + [-0.6, 0.0], 25.5, math.radians(90))
    A.relief(g, side, 1.7, 0.3, 0.8, wide=0.12)
    rope.relief(g, side, 2.3, 0.2, 0.7, wide=0.05)
    V, Lv = Ornament(), Ornament()
    for line, w, taper in [
            ([(-8.0, 41.5), (-15, 44.8), (-28, 44.2), (-46, 40.6), (-62, 41.0), (-80, 43.6), (-95, 45.4), (-103, 46.0)], 3.9, [(0, 0.9), (0.1, 1.0), (0.45, 0.85), (0.8, 0.85), (1, 0.6)]),
            ([(-7.5, 3.8), (-14, 6.6), (-26, 6.8), (-38, 6.0), (-47, 6.6)], 3.9, [(0, 1.1), (0.6, 0.85), (1, 0.9)])]:
        V.stroke(curve(line, 10), w, taper)
    volute = [(0, 1.15), (0.35, 1.0), (0.8, 0.75), (1, 0.8)]
    for line in ([(-7.5, 36.4), (-13, 38.6), (-20.5, 36.4), (-23.6, 31.2), (-20.6, 27.8), (-17.2, 29.6), (-18.6, 31.8)], [(-7.5, 10.6), (-13, 8.4), (-20.5, 10.6), (-23.6, 15.8), (-20.6, 19.2), (-17.2, 17.4), (-18.6, 15.2)],
                 [(-7.0, -4.0), (-12, -1.4), (-19, -2.4), (-22.6, -7.0), (-19.8, -10.6), (-16.2, -9.0), (-17.6, -6.8)]):
        V.stroke(curve(line, 10), 3.5, volute)
        V.stroke([line[-1], np.add(line[-1], [0.05, 0])], 4.0)
    V.relief(g, side, 1.6, 1.0, 1.2, 2.2)
    for r, tip, w, bow in [((-30.5, 23.5), (-9.0, 23.5), 6.8, 0.0), ((-65.0, 25.0), (-88.0, 37.8), 7.2, 0.05), ((-26, -8.5), (-16, -17.5), 4.4, 0.10), ((-22.5, -5.5), (-31.5, 3.8), 5.2, 0.14),
                           ((-69, 42.0), (-48.5, 54.0), 6.2, -0.16), ((-27, 44.4), (-47, 54.0), 6.2, 0.16), ((-64, 40.6), (-80, 37.6), 5.2, -0.10)]:
        Lv.leaf(r, tip, w, bow)
    Lv.relief(g, side, 1.8, 0.6, 1.0, 1.8, carve=lambda s, a_: -0.55 * np.exp(-(a_ / 0.30) ** 2))
    # the back quillon, rolled towards the blade, and the throat the blade stands in
    p = curve([(-1.6, -22), (-3.0, -31), (-1.5, -38.5), (4.0, -42.5), (9.6, -40.0), (10.2, -34.6), (6.6, -32.8)], 8)
    u, d = np.linspace(0, 1, len(p)), unit(np.gradient(p, axis=0))
    g.bar(np.stack([p[:, 0], 0 * u, p[:, 1]], 1), np.interp(u, [0, 0.35, 0.8, 1], [8.2, 4.8, 4.0, 3.6]), np.interp(u, [0, 0.4, 0.85, 1], [2.0, 2.3, 2.0, 1.8]),
          np.stack([-d[:, 1], 0 * u, d[:, 0]], 1), 2.6, 1.8)
    g.ellipsoid((6.8, 0, -36.0), (2.9, 4.6, 2.9), blend=0.8)
    k = np.linspace(0, 2 * math.pi, 90)
    g.bar(np.stack([0 * k + 1.0, 6.4 * np.sign(np.cos(k)) * np.abs(np.cos(k)) ** 0.8, 17.8 * np.sign(np.sin(k)) * np.abs(np.sin(k)) ** 0.8], 1), 1.6, 1.5, (1, 0, 0), 3, 0.8)
    g.mesh(S, 'guard', 'gilt', 0.09, 0.9)
    # ---- the grip, its wires, back strap and pommel in one, the riveted tang
    h = handle(S, 'grip', [(-2, 0, 14.0, 11.2), (-25, -1.0, 14.9, 11.9), (-55, -1.6, 15.7, 12.5), (-85, -0.4, 14.9, 11.9), (-112, 2.4, 14.2, 11.3)], (8.4, 1.0), n=40, per=1.9, mat='ray')
    q = np.radians([200, 145, 90, 40])                                          # a twisted wire between two plain ones, their section drawn as one
    lobe = lambda off, r, up: np.stack([off + r * np.cos(q), up + r * np.sin(q)], 1)
    sec = np.concatenate([lobe(-1.12, 0.42, -0.28), lobe(0.0, 0.78, -0.34), lobe(1.12, 0.42, -0.28), [[1.2, -1.1], [-1.2, -1.1]]])[::-1]
    wound(S, 'wire', h, 8.4, sec, (h['x'][0] + 4.6, h['x'][-1] - 3), 20, (h['x'][0] + 6.15) / 8.4 + 0.5, 'wire')
    k = Cast(0.4)
    _strap_back(k, h, lambda x: np.interp(x, [-112, -100, -80, -40, -14, -3], [74, 60, 50, 47, 49, 54]), 0.95, 0.55, None, -3.5, 2.0)
    c = [(-104, 1.4, 14.6, 11.6), (-107.5, 1.9, 17.2, 13.4), (-109.5, 2.2, 17.5, 13.7), (-111.5, 2.5, 16.4, 12.8), (-114.5, 3.1, 17.9, 13.6), (-121, 4.4, 19.3, 14.2), (-127.5, 5.9, 18.0, 13.2),
         (-132.5, 7.1, 14.6, 10.8), (-135.8, 7.9, 9.6, 7.4), (-137.2, 8.2, 5.6, 4.4)]
    x = np.linspace(-137.2, -104, 90)
    z, hz, hy = PchipInterpolator(*(np.array(c)[::-1].T[[0]]), np.array(c)[::-1, 1:])(x).T
    k.bar(np.stack([x, 0 * x, z], 1), hy, hz, (0, 0, 1), 2.1, 1.6,
          carve=lambda s, a_: (0.30 * np.cos(a_ * 16) - 0.55 * np.exp(-(((a_ * 16 / (2 * math.pi) + 0.5) % 1 - 0.5) * 6.4 / 0.75) ** 2)) * ease(-113.5, -117, s - 137.2) * ease(-137, -131, s - 137.2))
    k.turned([(-141.0, 0), (-141.0, 3.0), (-140.2, 4.0), (-138.0, 4.6), (-136.0, 5.2), (-134, 5.4), (-134, 0)], (0, 0, 8.2), blend=0.5)
    lf = Ornament()                                                             # a leaf laid from the pommel up the strap
    for r, tip, w, bow in [((-112, 0), (-72, 0), 6.0, 0), ((-110, 1.0), (-90, 7.0), 4.6, 0.10), ((-110, -1.0), (-90, -7.0), 4.6, -0.10), ((-104, 0.6), (-80, 4.0), 3.2, 0.08), ((-104, -0.6), (-80, -4.0), 3.2, -0.08)]:
        lf.leaf(r, tip, w, bow)
    def back(q):
        a, b_, z_ = (np.interp(q[:, 0], h['x'], h[j]) for j in ('a', 'b', 'z'))
        t_ = -math.pi / 2 + q[:, 1] / 12.5
        n_ = unit(np.stack([0 * t_, np.cos(t_) * a, np.sin(t_) * b_], 1))
        e_ = 2 / h['power']
        return np.stack([q[:, 0], np.sign(np.cos(t_)) * np.abs(np.cos(t_)) ** e_ * b_, z_ + np.sign(np.sin(t_)) * np.abs(np.sin(t_)) ** e_ * a], 1) + n_ * 1.5, n_
    lf.relief(k, back, 1.25, 0.5, 0.8, 1.9, carve=lambda s, a_: -0.4 * np.exp(-(a_ / 0.28) ** 2))
    k.mesh(S, 'strap', 'gilt', 0.08, 0.9)
    turned(S, 'ferrule', bead(-6.6, 2.6, 15.6), (0.80, 1.0), mat='gilt')
    turned(S, 'rivet', [(-139.5, 0.3), (-139.5, 2.6), (-141.8, 2.5), (-142.6, 1.6), (-142.8, 0.3)], at=(0, 0, 8.2), mat='steel', segs=24)
    q = np.linspace(0, 2 * math.pi, 48, endpoint=False)
    w = lambda x, d: np.stack([0 * q + x, (4.6 + d) * np.sign(np.cos(q)) * np.abs(np.cos(q)) ** 0.75, (16.0 + d) * np.sign(np.sin(q)) * np.abs(np.sin(q)) ** 0.75], 1)
    S.skin('_washer', np.stack([w(1.0, 0), w(3.0, 0), w(3.6, -0.5), w(3.7, -1.2)]))
    S('washer = _washer | mat("leather")')
    return S.build(preview=preview, view=view, keep=keep), b, dict(guard=g, strap=k), h


# ------------------------------------------------------------------ the Toledo sabre

def teardrop(B, front, width):
    """The outline of a light guard cut from one sheet on a Bowl: front(degrees): the radius of its plate round the blade, width: [(x, mm), ...] half its width where it runs
    back round the hand. Returns a function of (s, a): mm to its rim, inside positive."""
    x, w = np.array(sorted(width)).T
    turn = B.s[np.argmin(np.abs(B.q[:, 0] - x[-1]))]
    def f(s, a):
        s, a = np.broadcast_arrays(np.asarray(s, float), np.asarray(a, float))
        P = B.at(s, a)
        plate = front((np.degrees(a) + 180) % 360 - 180) - np.hypot(P[..., 1], P[..., 2])      # the grid runs over its own seam at the back: both sides must agree there
        band = np.interp(P[..., 0], x, w) - np.abs(P[..., 1])
        t = ease(turn - 14, turn + 6, s)
        up = np.cos(a) > 0
        return np.minimum(np.where(up, plate * (1 - t) + band * t, np.where(s > turn, -9, plate)), B.s[-1] - 2 - s)
    return f


def heart(at, size, turn=0.0):
    """The outline of a heart, its point towards -b."""
    t = np.linspace(0, 2 * math.pi, 60, endpoint=False)
    q = np.stack([16 * np.sin(t) ** 3, 13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t)], 1) * size / 32
    c, s = math.cos(turn), math.sin(turn)
    return q @ np.array([[c, s], [-s, c]]) + np.asarray(at, float)


def toledo(preview=None, view='front', keep=None):
    """One of a matched pair, 850 mm from pommel to point: a slim blade with two narrow fullers, a guard cut from one sheet of steel, blackened and inlaid with gold, a slender
    leather grip that has been bound anew."""
    S = M.Solids('toledo')
    b = Forged(712, [(0, 23.6), (0.3, 22.0), (0.7, 19.6), (0.88, 18.6), (1, 18)], [(0, 6.3), (0.4, 4.7), (0.8, 3.3), (1, 2.6)], bend=30, power=2.0, tip=120, tip_back=60, sharp=2.1, sharp_back=1.6,
               tip_at=-0.62, wander=0.10, ricasso=30, worn=[(0, 0), (0.06, 0), (0.12, 0.35), (0.5, 0.45), (0.8, 0.75), (0.95, 0.3), (1, 0)], keen=0.14)
    wedge = lambda q, x: np.where(q < 0.50, 1.0 - 0.10 * q, 0.95 * (1 - ((q - 0.50) / 0.50).clip(0, 1) ** 1.12))
    ric = lambda q, x: wedge(q, x) * ease(26, 44, x) + (1 - 0.08 * q) * (1 - ease(26, 44, x))
    mm = lambda a: lambda x: a / along(b.width, np.clip(x / b.L, 0, 1))
    b.ground(S, ric, fullers=[dict(lo=mm(2.6), hi=mm(6.2), deep=lambda x: np.interp(x, [0, 500], [1.05, 0.55]), from_=36, to=505, end=26),
                              dict(lo=mm(7.4), hi=mm(11.0), deep=lambda x: np.interp(x, [0, 500], [1.05, 0.55]), from_=36, to=470, end=26)], corner=0.55, bevel=mm(12.4), hone=0.9)
    B = Bowl([(0.6, 0.5), (0.4, 10), (-0.8, 21), (-4.2, 31), (-11, 40), (-24, 47.0), (-44, 50.5), (-66, 49.6), (-88, 44.0), (-104, 34.5), (-114, 23.5), (-118.5, 14), (-119.5, 9)],
             right=0.86, back=0.72, left=0.86, power=2.15)
    g = Cast(0.36)
    s, a, P, N, w = B.grid(0, B.s[-1], 0.3)
    d = teardrop(B, lambda d: np.interp(np.abs(d), [0, 40, 90, 140, 180], [40, 33, 28.0, 22.5, 20.5]), [(-120, 4.4), (-108, 5.0), (-92, 6.4), (-74, 9.4), (-56, 15), (-40, 22), (-24, 28), (-14, 30), (-6, 30)])(s, a)
    P_, N_ = B.rims(s, a, d)[0]                                                 # the rolled rim, all round
    g.bar(P_, 1.35, 1.35, N_, 2, 0.8)
    R, L = _line(P_, 0.05)
    o, i = cKDTree(R).query(P)                                                  # piercings follow the rim: how far from it, how far along it from the pommel
    l = np.minimum(L[i], L[-1] - L[i])
    hole = np.full(s.shape, -9.0)
    for k, (at, size) in enumerate(zip(68 + np.cumsum([0, 8.6, 9.2, 9.8, 10.2, 10.2, 9.8, 9.2, 8.6, 8.0]), [3.6, 4.2, 4.8, 5.4, 5.6, 5.4, 5.0, 4.6, 4.2, 3.6])):
        hole = np.maximum(hole, np.where(d > 0, _drop(l - at, o - 4.9, size, 1.30, 0.75), -9))
    H_ = heart((51.0, 13.5), 11.0, math.radians(-90))
    hole = np.maximum(hole, -_polygon(np.stack([s, np.abs(w)], -1).reshape(-1, 2), H_).reshape(s.shape))
    g.bowl, g.room = B, (s, a, d, w, hole)                                      # for whoever lays gold on it
    g.shell(P, N, 0.85, np.minimum(d, -hole), 0.8, 0.45)
    t = np.linspace(26, B.s[-1], 120)                                           # a raised rib down the bow, thumb-worn
    g.bar(B.at(t, 0 * t) + B.normal(t, 0 * t) * 0.7, np.interp(t, [26, 60, 120, B.s[-1]], [0.8, 2.2, 1.6, 1.4]), 1.0, B.normal(t, 0 * t), 2, 1.4)
    p = curve([(-0.2, -17), (-0.8, -24), (0.8, -31), (3.2, -35.5)], 8)
    u, d_ = np.linspace(0, 1, len(p)), unit(np.gradient(p, axis=0))
    g.bar(np.stack([p[:, 0], 0 * u, p[:, 1]], 1), np.interp(u, [0, 0.4, 1], [6.5, 3.4, 2.4]), np.interp(u, [0, 0.5, 1], [1.8, 1.9, 1.7]), np.stack([-d_[:, 1], 0 * u, d_[:, 0]], 1), 2.4, 1.6)
    g.ellipsoid((3.8, 0, -37.4), (2.7, 3.1, 3.3), blend=1.0)
    k = np.linspace(0, 2 * math.pi, 80)
    g.bar(np.stack([0 * k + 1.0, 5.4 * np.sign(np.cos(k)) * np.abs(np.cos(k)) ** 0.8, 14.2 * np.sign(np.sin(k)) * np.abs(np.sin(k)) ** 0.8], 1), 1.3, 1.2, (1, 0, 0), 3, 0.6)
    g.mesh(S, 'guard', 'black', 0.08, 0.9)
    h = handle(S, 'grip', [(-1, 0, 12.4, 10.2), (-18, -0.6, 13.0, 10.6), (-46, -1.6, 14.2, 11.4), (-74, -0.8, 13.2, 10.6), (-94, 1.0, 12.8, 10.2), (-106, 2.4, 12.6, 10.0)], (7.6, 0.75), n=40, mat='leather')
    q = np.arange(8) / 8 * 2 * math.pi
    wound(S, 'wire', h, 7.6, np.stack([0.60 * np.cos(q), -0.32 + 0.60 * np.sin(q)], 1), (h['x'][0] + 7, h['x'][-1] - 3), 20, (h['x'][0] + 7) / 7.6 + 0.5, 'wire')
    k = Cast(0.38)
    _strap_back(k, h, lambda x: np.interp(x, [-106, -96, -80, -40, -12, -2], [70, 52, 38, 33, 37, 42]), 0.85, 0.45, None, -2.0, 1.6)
    _body(k, [(-100, 1.6, 12.4, 9.8), (-103, 2.1, 14.0, 11.0), (-105, 2.4, 14.1, 11.1), (-107.2, 2.9, 12.9, 10.2), (-111, 3.7, 13.4, 10.4), (-116.5, 5.0, 14.2, 10.7), (-122, 6.6, 13.3, 9.9), (-127, 8.2, 10.6, 8.0),
              (-130.5, 9.4, 7.2, 5.6), (-132.4, 10.0, 4.6, 3.8)], 2.15, 1.4)
    k.turned([(-138.0, 0), (-138.0, 2.4), (-137.2, 3.4), (-135.2, 4.1), (-133.4, 4.2), (-132.4, 3.4), (-129, 4.2), (-129, 0)], (0, 0, 10.2), blend=0.4)
    k.mesh(S, 'strap', 'black', 0.07, 0.9)
    turned(S, 'ferrule', bead(-4.6, 2.2, 13.9), (0.80, 1.0), mat='black')
    return S.build(preview=preview, view=view, keep=keep), b, dict(guard=g, strap=k), h


# ------------------------------------------------------------------ the dragon-bone sabre

def _langets(cast, outline, y0, y1, round_=0.5, blend=1.0, rim=0.0):
    """Two tongues that lie along the blade, one on either side: outline in (x, z), standing from |y| = y0 to y1."""
    o = np.asarray(outline, float)
    for s in (-1, 1):
        R = np.array([[1, 0, 0], [0, 0, s], [0, 1, 0]], float)                  # its a is x, its b is z, it rises towards s * y
        cast.outline(o, y0, y1, R, round_=round_, blend=blend)
        if rim:
            P = np.concatenate([o, o[:1]])
            cast.bar(np.stack([P[:, 0], np.full(len(P), s * (y1 - 0.25)), P[:, 1]], 1), rim, rim, (0, s, 0), 2, 0.3)
    return cast


def dragonbone(preview=None, view='front', keep=None):
    """An officer's sabre of the newest pattern, 900 mm over all, its blade of dragon-bone alloy: a stirrup hilt of brass with langets, everything screwed and square, a ribbed
    black grip; the blade nearly straight, clipped to its point, with one broad flat fuller."""
    S = M.Solids('dragonbone')
    b = Forged(752, [(0, 31.0), (0.3, 29.5), (0.7, 28.0), (0.82, 28.4), (1, 28)], [(0, 8.4), (0.4, 6.6), (0.8, 4.6), (1, 3.4)], bend=58, power=2.0, tip=88, tip_back=178, sharp=2.4, sharp_back=1.12,
               tip_at=0.42, wander=0.05, ricasso=26, keen=0.18, stations=84)
    wedge = lambda q, x: np.where(q < 0.56, 1.0, (1 - ((q - 0.56) / 0.44).clip(0, 1) ** 1.05))
    clip = lambda q, x: np.minimum(1, 0.10 + q / 0.30) * ease(572, 588, x) + (1 - ease(572, 588, x))                  # the clip is ground sharp as well
    b.ground(S, lambda q, x: wedge(q, x) * ease(22, 40, x) * clip(q, x) + (1 - 0.03 * q) * (1 - ease(22, 40, x)),
             fullers=[dict(lo=0.14, hi=0.50, deep=lambda x: np.interp(x, [0, 560], [2.7, 1.45]), from_=44, to=566, end=30, floor=0.55)], corner=0.45, bevel=0.56, hone=1.0)
    g = Cast(0.38)
    # crosspiece, stirrup and quillon in one: flat bars with chamfers
    P, N, u = _plane([(-5.0, 6), (-5.0, 24), (-5.4, 40), (-9.5, 50.5), (-19, 56.0), (-34, 58.0), (-64, 57.6), (-90, 53.6), (-108, 44.5), (-118.5, 31.0), (-123.5, 17.5), (-124.5, 9)])
    g.bar(P, np.interp(u, [0, 0.14, 0.24, 0.6, 1], [10.6, 9.4, 8.0, 6.8, 5.4]), np.interp(u, [0, 0.2, 0.3, 1], [3.2, 2.6, 2.3, 2.0]), N, -1.72, 1.0,
          carve=lambda s, a: -0.75 * np.exp(-(np.abs(a / 0.55)) ** 6) * ease(30, 44, s) * ease(168, 150, s))
    P, N, u = _plane([(-5.0, -6), (-5.0, -20), (-5.2, -31), (-3.6, -39.5), (0.6, -44.5)])
    g.bar(P, np.interp(u, [0, 0.4, 1], [10.6, 8.4, 6.6]), np.interp(u, [0, 0.5, 1], [3.2, 2.5, 2.3]), N, -1.72, 1.0)
    g.turned([(-6.8, 0), (-6.8, 4.6), (-5.6, 5.8), (5.6, 5.8), (6.8, 4.6), (6.8, 0)], (2.6, 0, -46.2), (0, 1, 0), blend=1.0)
    g.outline([(-9.4, -19), (1.4, -19), (1.4, 19), (-9.4, 19)], -12.6, 12.6, np.array([[1, 0, 0], [0, 0, 1], [0, 1, 0]], float), round_=1.2, blend=1.6)
    o = curve([(-6, 13.4), (4.5, 13.4), (8.5, 11.2), (15, 9.6), (24, 9.2), (32, 5.6), (38.5, 0.0)], 8)
    o = np.concatenate([o, o[-2::-1] * [1, -1]])
    _langets(g, o, 4.45, 6.9, 0.5, 0.9, 0.62)
    g.mesh(S, 'guard', 'brass', 0.08, 0.9)
    # the ribbed grip
    rows = [(-8.5, 0.2, 14.0, 11.2)]
    x = np.linspace(-9, -113, 209)
    z, a, w = PchipInterpolator([0, 0.25, 0.52, 0.78, 1], np.array([(0.2, 14.4, 11.4), (-0.8, 15.2, 12.0), (-1.2, 15.9, 12.5), (-0.2, 15.1, 11.8), (1.6, 14.4, 11.2)]))((-9 - x) / 104).T
    rib = -1.15 * np.abs(np.cos((x + 9) / 6.5 * math.pi)) ** 7 * ease(-9, -13, x) * ease(-113, -109, x)
    h = handle(S, 'grip', list(zip(x, z, a + rib, w + rib)), n=40, per=0.72, mat='grip', power=2.35)
    h |= dict(a=np.interp(h['x'], x[::-1], a[::-1]), b=np.interp(h['x'], x[::-1], w[::-1]))
    k = Cast(0.38)
    ears = lambda x: 40 + 62 * np.exp(-np.abs((x + 58) / 9.5) ** 3.2) + np.interp(x, [-112, -102], [34, 0])
    _strap_back(k, h, ears, 0.95, 0.55, None, -8.0, 1.4)
    _body(k, [(-107, 0.8, 14.2, 11.2), (-109.5, 1.2, 16.0, 12.6), (-111, 1.4, 16.4, 12.9), (-117, 2.6, 17.0, 13.2), (-124, 4.2, 16.6, 12.8), (-129, 5.6, 14.8, 11.4), (-132.6, 6.8, 11.0, 8.6), (-134.2, 7.4, 7.2, 6.0)], 2.7, 1.2)
    k.mesh(S, 'strap', 'brass', 0.08, 0.9)
    for sy in (-1, 1):
        S(f'rivet{"lr"[(sy + 1) // 2]} = revolve({pts([(0, -6), (3.6, -6), (3.6, 0.2), (3.3, 0.9), (2.4, 1.45), (1.2, 1.7), (0, 1.75)])}, segs=26) | rot({90 if sy < 0 else -90},0,0) | move(-58,{sy * 13.2:.2f},{4.4}) | mat("brass")')
    S(f'nut = revolve({pts([(0, -5), (5.6, -5), (5.6, 1.6), (5.0, 2.5), (0, 2.5)])}, segs=30) | cut(box(1.5,16,2.4) | rot(0,0,24) | move(0,0,2.6)) | rot(0,-90,0) | move(-134.4,0,7.4) | mat("brass")')
    q = np.linspace(0, 2 * math.pi, 48, endpoint=False)
    w = lambda x, d: np.stack([0 * q + x, (4.9 + d) * np.sign(np.cos(q)) * np.abs(np.cos(q)) ** 0.5, (16.6 + d) * np.sign(np.sin(q)) * np.abs(np.sin(q)) ** 0.5], 1)
    S.skin('_washer', np.stack([w(0.5, 0), w(2.6, 0), w(3.2, -0.5), w(3.3, -1.2)]))
    S('washer = _washer | mat("leather")')
    return S.build(preview=preview, view=view, keep=keep), b, dict(guard=g, strap=k), h


# ------------------------------------------------------------------ the cavalry sabre

def cavalry(preview=None, view='front', keep=None):
    """A trooper's sabre that became a captain's, one of a pair carried through a lifetime: a broad, strongly curved blade the stone has narrowed, a three-bar guard of iron, a beaked
    pommel, the grip wound with a leather strap by the man who holds it."""
    S = M.Solids('cavalry')
    g_ = np.random.default_rng(11)
    b = Forged(806, [(0, 36.5), (0.25, 35.5), (0.55, 35.0), (0.78, 36.5), (1, 35)], [(0, 8.8), (0.35, 6.2), (0.75, 3.9), (1, 2.9)], bend=172, power=2.05, tip=96, tip_back=150, sharp=2.3, sharp_back=1.35,
               tip_at=-0.35, wander=0.28, ricasso=34, keen=0.18, worn=[(0, 0), (0.044, 0), (0.060, 0.9), (0.14, 1.7), (0.45, 2.3), (0.70, 3.1), (0.80, 2.7), (0.93, 1.2), (1, 0.3)],
               nicks=[(118, 0.7, 1.6), (171, 0.45, 1.1), (498, 0.5, 1.2), (561, 0.85, 1.9), (588, 0.4, 0.9), (643, 0.6, 1.3)], stations=96, more=np.linspace(26, 60, 9))
    wedge = lambda q, x: np.where(q < 0.60, 1.0 - 0.05 * q, 0.97 * (1 - ((q - 0.60) / 0.40).clip(0, 1) ** 1.10))
    b.ground(S, lambda q, x: wedge(q, x) * ease(28, 46, x) + (1 - 0.06 * q) * (1 - ease(28, 46, x)),
             fullers=[dict(lo=0.11, hi=0.58, deep=lambda x: np.interp(x, [0, 300, 640], [3.0, 2.0, 1.15]), from_=-60, to=648, end=52)], corner=0.7, bevel=0.60, hone=1.6)
    B = Bowl([(0.2, 0.5), (0, 14), (-1.2, 27), (-5.0, 39), (-14, 49), (-30, 55.5), (-54, 58.0), (-80, 56.0), (-103, 48.5), (-119, 37), (-129, 25.5), (-132.5, 17)], right=0.90, back=0.62, left=0.56, power=2.15)
    side = lambda q: B.seen(q)
    g = Cast(0.42).hammered(0.10, 11, 4)
    s, a, P, N, w = B.grid(0, 60)
    plate = lambda d: np.interp(d, [-192, -180, -140, -90, -50, -20, 0, 20, 50, 90, 130, 165, 192], [29, 29, 24, 20.5, 25, 34, 41, 41.5, 38, 34, 28.5, 28.4, 29.2])
    d = plate((np.degrees(a) + 180) % 360 - 180) - np.hypot(P[..., 1], P[..., 2])
    d = np.where(s > np.argmax(B.q[:, 1]) * 0.4, -9, d)
    g.shell(P, N, 1.5, d, 1.4, 0.9)
    P_, N_ = B.rims(s, a, d)[0]
    g.bar(P_ - N_ * 0.2, 1.7, 1.7, N_, 2, 1.0)
    t = np.linspace(28, B.s[-1], 150)
    P, N, u = B.at(t, 0 * t), B.normal(t, 0 * t), np.linspace(0, 1, 150)
    g.bar(P, np.interp(u, [0, 0.12, 0.3, 0.7, 1], [7.5, 5.6, 4.9, 4.5, 4.0]), np.interp(u, [0, 0.1, 0.3, 1], [1.6, 2.6, 3.0, 2.5]), N, 2.5, 2.2)
    for line, w0 in (([(-3.0, 19), (-9, 23.5), (-24, 31.5), (-44, 42), (-64, 50.5), (-82, 54.0), (-94, 52.2)], 3.7), ([(-2.6, -9), (-8, -8.5), (-24, -2.0), (-46, 12.5), (-68, 29), (-88, 42.0), (-104, 47.0), (-112, 43.0)], 3.7)):
        P, N = side(curve(line, 10))
        u = np.linspace(0, 1, len(P))
        g.bar(P, np.interp(u, [0, 0.12, 0.6, 1], [5.6, w0, w0 * 0.92, w0 * 0.8]), np.interp(u, [0, 0.2, 1], [1.9, 2.5, 2.1]), N, 2.3, 2.6)
    P, N, u = _plane([(-1.6, -20), (-3.2, -30), (-7.4, -38.5), (-14.5, -43.0)])
    g.bar(P, np.interp(u, [0, 0.4, 1], [8.0, 5.0, 4.2]), np.interp(u, [0, 0.5, 1], [2.4, 2.8, 2.4]), N, 2.4, 2.0)
    g.ellipsoid((-17.2, 0, -44.0), (4.6, 6.0, 4.4), blend=1.6)
    k = np.linspace(0, 2 * math.pi, 90)
    g.bar(np.stack([0 * k + 0.9, 7.0 * np.sign(np.cos(k)) * np.abs(np.cos(k)) ** 0.75, 20.5 * np.sign(np.sin(k)) * np.abs(np.sin(k)) ** 0.75], 1), 1.9, 1.6, (1, 0, 0), 3, 1.0)
    for x, z, r in ((-47.5, 59.6, 1.5), (-61.0, 59.4, 1.1), (-24.5, 55.8, 1.2)):  # where other blades met the bow
        a = g_.uniform(-0.5, 0.5)
        g.ellipsoid((x, 0, z), (r, 9, r * 1.1), np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]]), 0.3, True)
    g.mesh(S, 'guard', 'iron', 0.09, 0.9)
    h = handle(S, 'grip', [(-1, 0, 14.2, 11.2), (-22, -1.8, 14.9, 11.8), (-52, -3.0, 15.6, 12.4), (-82, -1.4, 15.0, 11.8), (-104, 2.0, 14.4, 11.2), (-114, 4.2, 14.2, 11.0)], n=40, per=2.6, mat='leather')
    strap(S, 'wrap', h, 13.5, 1.45, 0.20, (-106.5, -5.5), 'leather', 28)
    for i, x in enumerate((-9.6, -103.6)):                                        # both ends whipped with waxed thread
        q = np.arange(7) / 7 * 2 * math.pi
        wound(S, f'thread{i}', h, 1.62, np.stack([0.78 * np.cos(q), (3.45, 2.45)[i] + 0.70 * np.sin(q)], 1), (x - 3.4, x + 3.4), 22, 0.1 + 0.3 * i, 'thread')
    k = Cast(0.42).hammered(0.10, 10, 9)
    _body(k, [(-107, 2.4, 14.6, 11.4), (-109.4, 3.0, 17.2, 13.4), (-111.2, 3.5, 17.6, 13.7), (-113.2, 4.2, 16.6, 12.9), (-119, 6.6, 17.6, 13.0), (-126, 10.0, 17.4, 12.4), (-132.4, 13.4, 14.6, 10.8), (-137, 15.8, 10.0, 8.0),
              (-139.4, 16.9, 5.6, 5.0)], 2.1, 1.6)
    k.turned([(-143.0, 0), (-143.0, 2.6), (-142.2, 3.9), (-140.4, 4.7), (-138.0, 5.0), (-135, 5.0), (-135, 0)], (0, 0, 16.4), blend=0.6)
    k.mesh(S, 'pommel', 'iron', 0.09, 0.9)
    turned(S, 'ferrule', bead(-3.6, 2.4, 16.0), (0.80, 1.0), mat='iron')
    return S.build(preview=preview, view=view, keep=keep), b, dict(guard=g, pommel=k), h


# ------------------------------------------------------------------ the rapier

def facets(S, name, profile, sides=8, mat='steel', soft=0.42, z=0.0):
    """A body filed to flat facets about the x axis: profile (x, distance of the flats from the axis). Every edge is broken by a narrow bevel, `soft` mm to either side."""
    q = np.asarray(sorted(profile), float)
    d = np.linalg.norm(np.diff(q, axis=0), axis=1)
    rows = [q[0]]
    for i in range(1, len(q) - 1):                                              # each crease becomes two
        for e, L in ((q[i - 1] - q[i], d[i - 1]), (q[i + 1] - q[i], d[i])):
            rows.append(q[i] + e / L * min(soft, 0.35 * L))
    rows = np.array(rows + [q[-1]])
    e = 2 * math.pi / sides
    c = (np.arange(sides) + 0.5) * e
    out = []
    for x, r in rows:
        half, k = r * math.tan(e / 2), min(soft, 0.3 * r * math.tan(e / 2))
        P = []
        for i in range(sides):                                                  # and so does each corner
            for a, s in ((i * e, half - k), ((i + 1) * e, -(half - k))):
                P.append((x, r * math.sin(a) + s * math.cos(a), z + r * math.cos(a) - s * math.sin(a)))
        out.append(P)
    S.skin('_' + name, np.array(out))
    S(f'{name} = _{name} | mat("{mat}")')


def _knop(cast, at, axis, r, blend=0.5):
    """A small turned moulding on a bar: a bead between two fillets."""
    return cast.turned([(-2.6, 0), (-2.6, r * 1.16), (-1.9, r * 1.30), (-1.5, r * 1.12), (-1.1, r * 1.45), (0, r * 1.66), (1.1, r * 1.45), (1.5, r * 1.12), (1.9, r * 1.30), (2.6, r * 1.16), (2.6, 0)],
                       at, axis, (0, 1, 0) if abs(axis[1]) < 0.8 else (1, 0, 0), blend=blend)


def rapier(preview=None, view='front', keep=None):
    """A fighting rapier of the imperial style, blade 1000 mm: a swept hilt whose rings carry pierced shells, long straight quillons, a knuckle bow, a grip bound with twisted wire
    between two Turk's heads, a faceted pommel."""
    S = M.Solids('rapier')
    b = Forged(1000, [(0, 21.0), (0.06, 20.5), (0.3, 17.0), (0.7, 12.8), (0.92, 9.4), (1, 8.4)], [(0, 7.4), (0.06, 7.2), (0.25, 5.8), (0.7, 4.3), (1, 3.4)], tip=46, tip_back=46, sharp=1.7, sharp_back=1.7,
               tip_at=0.0, wander=0.06, ricasso=48, keen=0.22, stations=80)
    hexa = lambda q, x: np.clip((1 - np.abs(2 * q - 1)) / 0.60, 0, 1) ** 1.02
    dia = lambda q, x: (1 - np.abs(2 * q - 1)) ** 1.05
    form = lambda q, x: (hexa(q, x) * (1 - ease(210, 330, x)) + dia(q, x) * ease(210, 330, x)) * ease(44, 60, x) + np.clip((1 - np.abs(2 * q - 1)) / 0.16, 0.55, 1) * (1 - ease(44, 60, x))
    b.ground(S, form, fullers=[dict(lo=0.385, hi=0.615, deep=lambda x: np.interp(x, [0, 230], [1.7, 1.1]), from_=-60, to=232, end=34)], corner=0.0, bevel=lambda x: 0.70 - 0.19 * ease(210, 330, x), hone=0.7)
    g = Cast(0.40)
    X = np.array([1.0, 0, 0])
    # the block, the quillons, the arms before it
    g.outline([(-14, -10.5), (0.5, -10.5), (0.5, 10.5), (-14, 10.5)], -8.6, 8.6, np.array([[1, 0, 0], [0, 0, 1], [0, 1, 0]], float), round_=2.0, blend=1.6)
    q = [(6, 0), (6, 4.9), (15, 4.4), (17, 5.6), (18.4, 5.9), (19.8, 5.4), (21, 4.1), (60, 3.3), (96, 3.0), (98, 4.0), (99.2, 4.2), (100.4, 3.2), (103, 5.0), (106.5, 6.0), (110, 5.2), (112.4, 3.0), (113.6, 2.2), (114.6, 0)]
    for sz in (-1, 1):
        g.turned(q, (-7.0, 0, 0), (0, 0, sz), (1, 0, 0), blend=1.6)
        P, u = space([(-4, 0, 8.5 * sz), (4, -0.6, 14.0 * sz), (16, -1.0, 18.4 * sz), (29, -1.0, 18.0 * sz), (38, -0.6, 13.6 * sz), (42.5, 0, 8.2 * sz)], 12)
        g.bar(P, 2.7, 2.7, (0, 1, 0), 2, 1.8)
    # rings: the lower one about the ricasso, the upper one on the quillons, on both sides
    a = np.linspace(-math.pi / 2, math.pi / 2, 90)
    c, z = np.cos(a), np.sin(a)
    ring = lambda x0, x1, y, h: np.stack([x0 + (x1 - x0) * c ** 1.4, y * c ** 0.92, h * z], 1)
    low, up = ring(31, 40, -37, 18.2), ring(-6.5, 2.0, -45, 33)
    g.bar(low, 2.8, 2.8, X, 2, 1.8)
    g.bar(up, 3.0, 3.0, X, 2, 1.8)
    far = ring(31, 37, 28, 18.2)
    g.bar(far, 2.6, 2.6, X, 2, 1.8)
    up2 = ring(-6.5, -3.5, 30, 26)
    g.bar(up2, 2.7, 2.7, X, 2, 1.8)
    # pierced shells in the lower rings: dished plates with a star of drops
    for loop, y1 in ((low, -37.0), (far, 28.0)):
        v, w = np.meshgrid(np.linspace(0.10, 1.10, 96), np.linspace(-1.12, 1.12, 96), indexing='ij')
        t = np.arcsin(np.clip(w, -1, 1))
        rim_ = np.stack([np.interp(t, a, loop[:, i]) for i in range(3)], -1)
        k = np.clip(np.abs(w), 0, 1)
        r_ = np.hypot(v, w)
        y = y1 * v
        zz = 18.2 * w
        x = 31 + (40 if y1 < 0 else 37) * 0 + (9 if y1 < 0 else 6) * np.clip(v, 0, 1) ** 1.4 + 5.5 * np.clip(1 - r_ ** 2, 0, 1)
        P = np.stack([x, y, zz], -1)
        n = unit(np.cross(np.gradient(P, axis=0), np.gradient(P, axis=1)))
        n = n * np.sign(n[..., :1])
        inside = (1.0 - r_) * 24
        hole = np.full(v.shape, -9.0)
        cy, L0 = 0.18 * y1, abs(y1)
        for i, an in enumerate(np.radians(np.linspace(-66, 66, 7))):
            d = np.array([math.copysign(math.cos(an), y1), math.sin(an)])
            q_ = np.stack([y - cy, zz], -1)
            u_, v_ = q_ @ d, q_ @ np.array([-d[1], d[0]])
            far_ = (0.52 if abs(math.degrees(an)) < 50 else 0.36) * L0 * (1.0 if i % 2 else 0.86)
            hole = np.maximum(hole, _drop(u_ - 0.27 * L0 * 0.8, v_, far_ * 0.62, 0.75, 1.75 if L0 > 30 else 1.45))
            hole = np.maximum(hole, 0.95 - np.hypot(u_ - (0.27 * 0.8 * L0 + far_ * 0.62 + 4.0), v_))
        g.shell(P, n, 0.75, np.minimum(inside, -hole), 0.7, 0.4)
    # the knuckle bow and the branches that sweep up to it
    bow, u = space([(-7.5, 0, 14), (-14, 0, 27), (-28, 0, 41.5), (-50, 0, 50.5), (-74, 0, 49.5), (-96, 0, 39.5), (-112, 0, 26.0), (-121, 0, 14.5), (-126, 0, 8.0)], 14)
    g.bar(bow, np.interp(u, [0, 0.5, 1], [3.2, 2.9, 2.4]), np.interp(u, [0, 0.5, 1], [3.2, 2.9, 2.4]), (0, 1, 0), 2, 1.8)
    d = unit(np.gradient(bow, axis=0))
    m = np.argmin(np.abs(u - 0.47))
    _knop(g, bow[m], d[m], 2.9)
    for line, r in (([(-1.0, -44, -5), (-12, -45.5, 5), (-28, -40, 17), (-46, -27, 33), (-62, -11, 45), (-73, -0.6, 49.6)], 2.7), ([(39.5, -36, -3), (28, -41.5, -5), (14, -45, -3.5), (2.0, -45, 0)], 2.55),
                    ([(-3.5, 29.5, 3), (-13, 29, 13), (-24, 21, 28), (-33, 9, 40.5), (-38, 0.6, 46.8)], 2.45), ([(36.5, 27.4, -2), (24, 30, -4), (10, 31.5, -3), (-3.5, 30, 0)], 2.35)):
        P, u = space(line, 14)
        g.bar(P, r, r, unit(np.stack([0 * u, P[:, 1], P[:, 2]], 1)) + 1e-3, 2, 1.6)
        d = unit(np.gradient(P, axis=0))
        m = np.argmin(np.abs(u - 0.45))
        _knop(g, P[m], d[m], r)
    m = len(a) // 2
    _knop(g, up[m], (0, 0, 1), 3.0)
    g.mesh(S, 'guard', 'steel', 0.09, 0.9)
    # the grip: twisted wire in close turns, a knot at either end
    h = handle(S, 'grip', [(-13, 0, 11.0, 9.2), (-22, 0, 11.8, 9.8), (-44, 0, 13.6, 11.2), (-66, 0, 13.2, 10.8), (-92, 0, 11.2, 9.2), (-111, 0, 10.2, 8.4)], (2.5, 0.42), n=36, per=0.84, mat='wirebound', power=2.3)
    k = Cast(0.30)
    for x in (-17.2, -108.0):
        braid(k, x, np.interp(x, h['x'], h['a']) - 0.4, np.interp(x, h['x'], h['b']) - 0.4, 0, 0.72, 2.7, 10)
    k.mesh(S, 'knots', 'knot', 0.07, 0.9)
    facets(S, 'pommel', [(-164.4, 2.4), (-163.0, 4.0), (-160.0, 4.4), (-158.6, 4.1), (-157.4, 6.6), (-144.0, 15.6), (-137.0, 15.6), (-119.4, 8.6), (-118.0, 8.6), (-116.6, 10.2), (-112.8, 10.2), (-111.2, 9.0)], 8, 'steel')
    return S.build(preview=preview, view=view, keep=keep), b, dict(guard=g, knots=k), h


# ------------------------------------------------------------------ the longsword and the greatsword

def sleeve(S, name, b, x0, rim, thick=1.5, gap=0.15, mat='leather', n=72, power=3.2):
    """Leather sewn round the root of a blade: from x0 to rim(z) mm along it, z being -1 at one edge, 0 on the flat, 1 at the other."""
    t = np.arange(n) / n * 2 * math.pi
    c, s = np.cos(t), np.sin(t)
    e = 2 / power
    z = np.sign(s) * np.abs(s) ** e
    y = np.sign(c) * np.abs(c) ** e
    X1 = rim(z)
    def loop(k, off):
        x = x0 + (X1 - x0) * k
        C, N, lo, hi, h = b.lines(x)
        m = (lo + hi) / 2 + ((hi - lo) / 2 + gap + off) * z
        return np.stack([C[:, 0] + N[:, 0] * m, (h + gap + off) * y, C[:, 1] + N[:, 1] * m], 1)
    k = np.r_[0, np.linspace(0.06, 0.97, max(5, int((X1.max() - x0) / 7))), 1]
    out = [loop(v, thick * (1.0 if v < 0.99 else 0.55)) for v in k]
    S.ring('_' + name, np.stack(out + [loop(v, 0.0) for v in k[::-1]]))
    S(f'{name} = _{name} | mat("{mat}")')


def longsword(preview=None, view='front', keep=None):
    """A knight's sword for one hand or both, blade 900 mm: a flat diamond section with a fuller to three fifths, a forged octagonal cross with hammered ends, a wheel pommel under a
    peened block, a grip of leather drawn wet over cord."""
    S = M.Solids('longsword')
    b = Forged(900, [(0, 51.0), (0.25, 47.0), (0.55, 41.5), (0.82, 34.0), (1, 28)], [(0, 6.8), (0.3, 5.5), (0.62, 4.6), (0.9, 3.6), (1, 3.0)], tip=128, tip_back=128, sharp=2.0, sharp_back=2.0, tip_at=0.0,
               wander=0.30, keen=0.2, worn=[(0, 0), (0.2, 0.2), (0.6, 0.8), (0.8, 0.5), (1, 0)], stations=88, nicks=[(388, 0.5, 1.2), (612, 0.8, 1.7), (655, 0.4, 0.9)], seed=8)
    flat = lambda q, x: 1 - np.abs(2 * q - 1) ** 2.1
    dia = lambda q, x: (1 - np.abs(2 * q - 1)) ** 0.94
    b.ground(S, lambda q, x: flat(q, x) * (1 - ease(500, 640, x)) + dia(q, x) * ease(500, 640, x),
             fullers=[dict(lo=0.335, hi=0.665, deep=lambda x: np.interp(x, [0, 560], [2.0, 1.15]), from_=-60, to=566, end=60)], bevel=lambda x: np.full_like(x, 0.5), hone=1.3)
    g = Cast(0.42).hammered(0.13, 12, 3)
    # the cross: one bar of iron, thick over the blade, drawn down to a waist and spread again at its ends
    u = np.linspace(-1, 1, 160)
    z = u * 108
    x = -6.2 + 3.6 * np.abs(u) ** 2.6
    thick = np.interp(np.abs(u), [0, 0.10, 0.24, 0.55, 0.80, 0.93, 1.0], [6.8, 6.4, 5.0, 4.5, 5.2, 7.4, 8.2])
    half = np.interp(np.abs(u), [0, 0.12, 0.26, 0.55, 0.85, 1.0], [10.6, 9.6, 6.6, 5.5, 5.4, 5.8])
    g.bar(np.stack([x, 0 * u, z], 1), half, thick, (1, 0, 0), -1.52, 1.5)
    for s_ in (-1, 1):                                                          # each end cut in with the file and spread like a fishtail
        g.ellipsoid((x[0] + 0.2, 0, s_ * 111.4), (3.6, 9, 5.2), blend=1.4, cut=True)
        for y in (-1, 1):
            g.bar([(-14, y * 6.6, s_ * 91), (8, y * 6.6, s_ * 91)], 1.1, 1.5, (0, y, 0), 2, 0.5, True)
            g.bar([(-14, y * 6.6, s_ * 87), (8, y * 6.6, s_ * 87)], 0.9, 1.2, (0, y, 0), 2, 0.5, True)
    o = curve([(-9, 15), (0.4, 13.5), (5, 7.5), (13.5, 0)], 8)
    o = np.concatenate([o, o[-2::-1] * [1, -1]])
    _langets(g, o, 2.0, 9.4, 1.6, 1.6)
    g.mesh(S, 'cross', 'iron', 0.09, 0.9)
    sleeve(S, 'chappe', b, -3.0, lambda z: 25 + 13 * np.clip(1 - np.abs(z), 0, 1) ** 1.1 + 3 * np.abs(z) ** 6, 1.35, 0.12)
    # the grip: wood, cord, leather; a riser where the hands part
    rows = [(-11.5, 0, 14.6, 11.6), (-14, 0, 15.8, 12.6), (-17, 0, 15.8, 12.6), (-20, 0, 14.5, 11.4), (-60, 0, 15.6, 12.2), (-98, 0, 14.4, 11.2), (-101, 0, 15.8, 12.6), (-105, 0, 15.8, 12.6), (-108, 0, 14.2, 11.0),
            (-150, 0, 13.4, 10.5), (-205, 0, 11.6, 9.4), (-208, 0, 13.0, 10.6), (-212, 0, 13.0, 10.6), (-215, 0, 11.8, 9.6), (-222, 0, 11.4, 9.2)]
    h = handle(S, 'grip', rows, n=40, per=1.55, mat='leather', power=2.25)
    # the wheel pommel and the block the tang is peened over
    k = Cast(0.42).hammered(0.12, 13, 6)
    w = [(-13.6, 0), (-13.6, 12.6), (-12.6, 14.2), (-9.8, 15.4), (-8.6, 16.4), (-8.0, 24.6), (-6.2, 27.4), (-4.4, 28.4), (4.4, 28.4), (6.2, 27.4), (8.0, 24.6), (8.6, 16.4), (9.8, 15.4), (12.6, 14.2), (13.6, 12.6), (13.6, 0)]
    k.turned(w, (-247.0, 0, 0), (0, 1, 0), (0, 0, 1), blend=1.0)
    for y in (-1, 1):                                                           # a shallow dish in either face
        k.ellipsoid((-247.0, y * 18.4, 0), (10.6, 6.2, 10.6), blend=0.8, cut=True)
    k.mesh(S, 'pommel', 'iron', 0.09, 0.9)
    facets(S, 'block', [(-282.6, 1.6), (-281.8, 2.9), (-280.6, 3.4), (-279.6, 3.4), (-278.8, 5.6), (-274.6, 6.6), (-271, 6.6)], 4, 'iron', 0.5)
    return S.build(preview=preview, view=view, keep=keep), b, dict(cross=g, pommel=k), h


def greatsword(preview=None, view='front', keep=None):
    """A sword of 1700 mm for both hands and the whole back: parrying lugs before a ricasso sewn into leather, a wide cross with side rings and rolled ends, a grip for two fists and
    more, a pear of iron at its end to hold the blade up."""
    S = M.Solids('greatsword')
    b = Forged(1226, [(0, 42), (0.150, 41), (0.176, 60), (0.40, 57.0), (0.75, 50.0), (0.92, 45), (1, 42)], [(0, 10.4), (0.16, 10.0), (0.45, 7.8), (0.8, 5.4), (1, 4.2)], tip=120, tip_back=120, sharp=2.0, sharp_back=2.0,
               tip_at=0.0, wander=0.45, keen=0.24, ricasso=224, lugs=[(206, 27, 30, 9)], stations=100, worn=[(0, 0), (0.25, 0), (0.5, 1.0), (0.75, 1.2), (0.9, 0.5), (1, 0)],
               nicks=[(541, 0.8, 1.6), (688, 1.1, 2.2), (760, 0.6, 1.2), (866, 0.9, 1.8), (905, 0.5, 1.1)], seed=5, more=np.linspace(196, 260, 22))
    lens = lambda q, x: 1 - np.abs(2 * q - 1) ** 2.4
    dia = lambda q, x: (1 - np.abs(2 * q - 1)) ** 0.92
    W = lambda x: np.interp(x, b.x, b.lines(b.x)[3] - b.lines(b.x)[2])
    slab = lambda q, x: np.clip(np.minimum(q, 1 - q) * W(x) / 5.0 + 0.24, 0, 1) ** 0.7                                  # ricasso and lugs: a flat bar with broken edges
    form = lambda q, x: slab(q, x) * (1 - ease(214, 246, x)) + (lens(q, x) * (1 - ease(560, 760, x)) + dia(q, x) * ease(560, 760, x)) * ease(214, 246, x)
    mm = lambda c, w: lambda x: 0.5 + (c + w) / np.maximum(W(x), 40)
    f = [dict(lo=mm(c, -3.1), hi=mm(c, 3.1), deep=lambda x: np.interp(x, [180, 620], [1.9, 1.2]), from_=228, to=to, end=46) for c, to in ((-8.0, 560), (0.0, 640), (8.0, 560))]
    b.ground(S, form, fullers=f, hone=1.7)
    g = Cast(0.50).hammered(0.18, 15, 7)
    # the cross: thick over the tang, its arms sweep forward a little and roll up at the ends
    for s_ in (-1, 1):
        q = [(-7.0, 0), (-7.0, 20), (-6.6, 60), (-4.6, 110), (0.4, 152), (9.0, 176), (20.5, 183.5), (29, 176), (28.0, 165.5), (20, 162.5), (16.0, 168.0)]
        P, N, u = _plane([(x, z * s_) for x, z in q], 10)
        g.bar(P, np.interp(u, [0, 0.10, 0.2, 0.6, 0.85, 1], [12.0, 11.0, 7.8, 6.8, 6.6, 6.0]), np.interp(u, [0, 0.10, 0.2, 0.55, 0.72, 0.9, 1], [8.4, 7.8, 5.8, 4.9, 4.6, 3.8, 3.4]), N, -1.5, 1.6)
        for z in (118, 124):
            i = np.argmin(np.abs(np.abs(P[:, 2]) - z))
            g.bar(P[i - 2:i + 3], 7.6, 5.6, N[i - 2:i + 3], -1.5, 0.8)
        a = np.linspace(-math.pi / 2, math.pi / 2, 100)                         # side rings
        ring = np.stack([-7.0 + 6.0 * np.cos(a) ** 1.3, s_ * 47 * np.cos(a) ** 0.86, 37 * np.sin(a)], 1)
        g.bar(ring, np.interp(np.abs(np.sin(a)), [0, 0.3, 1], [5.6, 4.6, 5.0]), np.interp(np.abs(np.sin(a)), [0, 0.3, 1], [5.6, 4.6, 5.0]), (1, 0, 0), -1.5, 2.2)
        g.turned([(-9, 0), (-9, 2.0), (-6, 4.2), (-3.4, 6.6), (0, 7.6), (3.4, 6.6), (6, 4.2), (9, 2.0), (9, 0)], (-1.0, s_ * 47, 0), (0, 0, 1), (1, 0, 0), blend=1.0)
        tip = np.array([-4.5, s_ * 38, 0.0])                                    # a leaf in the ring, forged on
        g.bar([(-7, s_ * 9, 0), (-6.4, s_ * 20, 0), (-5.4, s_ * 30, 0), tip], [3.4, 6.8, 5.0, 1.4], [3.0, 2.6, 2.2, 1.4], (1, 0, 0), 2.4, 1.6)
    g.mesh(S, 'cross', 'iron', 0.11, 0.9)
    sleeve(S, 'sleeve', b, 3.5, lambda z: 184 - 9 * np.clip(1 - np.abs(z), 0, 1) ** 1.2, 1.9, 0.2, n=72, power=3.6)
    rows = [(-14, 0, 16.4, 13.4), (-18, 0, 18.2, 15.0), (-23, 0, 18.2, 15.0), (-27, 0, 16.2, 13.2), (-92, 0, 17.6, 14.2), (-158, 0, 16.2, 13.0), (-162, 0, 18.4, 15.2), (-169, 0, 18.4, 15.2), (-173, 0, 16.0, 12.8),
            (-250, 0, 16.2, 13.0), (-352, 0, 13.8, 11.4), (-356, 0, 15.6, 13.0), (-362, 0, 15.6, 13.0), (-366, 0, 14.0, 11.6), (-384, 0, 13.6, 11.2)]
    h = handle(S, 'grip', rows, n=44, per=2.0, mat='leather', power=2.25)
    k = Cast(0.50).hammered(0.16, 15, 9)
    c = [(-381, 0), (-381, 14.4), (-383, 17.4), (-386.5, 18.2), (-390, 16.6), (-394, 16.4), (-406, 20.6), (-424, 27.6), (-440, 30.2), (-452, 28.4), (-460, 22.0), (-464.4, 13.6), (-466, 9.0), (-466, 0)]
    q = np.array(c[1:-1])
    x = np.linspace(-466, -381, 120)
    r = PchipInterpolator(q[::-1, 0], q[::-1, 1])(x)
    tw = lambda x, a: 1.25 * np.cos(8 * (a - (x + 390) / 58)) - 0.75 * np.exp(-((((8 * (a - (x + 390) / 58)) / (2 * math.pi) + 0.5) % 1 - 0.5) * 21 / 1.6) ** 2)
    k.turned(np.concatenate([[(-466, 0)], np.stack([x, r], 1), [(-381, 0)]]), blend=1.0, carve=lambda x, a: tw(x, a) * ease(-398, -408, x) * ease(-463, -452, x))
    k.mesh(S, 'pommel', 'iron', 0.11, 0.9)
    facets(S, 'block', [(-475.0, 2.6), (-474.0, 4.4), (-472.4, 5.0), (-471.4, 5.0), (-470.6, 7.4), (-466.4, 8.8), (-462, 8.8)], 4, 'iron', 0.6)
    return S.build(preview=preview, view=view, keep=keep), b, dict(cross=g, pommel=k), h


# ------------------------------------------------------------------ recipes

def _finish(made, looks, **more):
    """The recipe's dict: every casting gets its exact normals on its corners and, through its painter, on its maps."""
    parts, b, casts = made[:3]
    for k, c in casts.items():
        c.shade(parts[k])
        lab = parts[k].label[0]
        looks[k] = c.true(looks.get(k) or looks[lab])
    return dict(parts=parts, looks=looks, **more)


def recipe_officer():
    parts, b, casts, h = officer()
    art, zc = Ornament(), 2.5
    art.vine(17, 57, 6.4, 3, 0.75, zc)
    art.ring((76, zc), 14.2, 0.55, 0.60).ring((76, zc), 12.6, 0.3, 0.60)
    rope = art.anchor((76, zc), 14.0, math.radians(-90))
    art.s += rope.s
    art.vine(95, 243, 6.4, 11, 0.75, zc)
    art.leaf((243, zc), (262, zc), 3.0).leaf((246, zc + 1), (255, zc + 5.4), 2.4, 0.16).leaf((246, zc - 1), (255, zc - 5.4), 2.4, -0.16)
    field = lambda u: np.minimum(np.minimum(u[:, 0] - 11, 8.4 - np.abs(u[:, 1] - zc)), (270 - u[:, 0]) * 0.52 - np.abs(u[:, 1] - zc))
    q = np.array([(12.2, zc - 7.6), (253.5, zc - 7.6), (267.6, zc), (253.5, zc + 7.6), (12.2, zc + 7.6), (12.2, zc - 7.6)])
    art.stroke(q, 0.42)
    gold = gilt(0.45)
    return _finish((parts, b, casts), {
        'blade': etched(shining(b, rough=0.22, age=0.12, hone=1.5, cuts=14, hilt=0.25), b, art, field), 'gilt': gold, 'wire': twisted(gilt(0.6, 0.9), h, 1.7, 0.08), 'ray': rayskin(),
        'steel': shining(b, age=0.25, cuts=0, hilt=0), 'leather': hide(shine=0.2)}, grip=(-57, -1), density={'grip': 1.15, 'wire': 1.2}, reach=0.04, fine=('wire', 'rivet'),
        close=[dict(turn=(14, 0, -24), at=(-52, 0, 8), span=215, tall=0.56, label='Gefäß von rechts vorn'), dict(turn=(12, 0, 150), at=(-52, 0, 8), span=215, tall=0.56, label='Gefäß von links hinten'),
               dict(turn=(0, 0, 0), at=(132, 0, 0), span=290, tall=0.17, label='Ätzung')])


HILT = [dict(turn=(14, 0, -24), at=(-55, 0, 8), span=215, tall=0.56, label='Gefäß von rechts vorn'), dict(turn=(12, 0, 150), at=(-55, 0, 8), span=215, tall=0.56, label='Gefäß von links hinten')]


def recipe_toledo():
    made = toledo()
    parts, b, casts, h = made
    B, (s, a, d, w, hole) = casts['guard'].bowl, casts['guard'].room
    row = lambda x: np.clip(np.round(np.asarray(x) / 0.3).astype(int), 0, len(s) - 1)
    def unrolled(q):                                                            # (mm along the guard from the blade, mm across it from the knuckles) -> points and normals
        ang = np.array([np.interp(v, w[k], a[k]) for v, k in zip(q[:, 1], row(q[:, 0]))])
        n = B.normal(q[:, 0], ang)
        return B.at(q[:, 0], ang) + n * 0.85, n
    far = np.array([w[k][d[k] > 0].max() if (d[k] > 0).any() else 0.0 for k in range(len(s))])                 # how far the rim is from the knuckles
    lo, hi = 3.4, lambda x: np.interp(x, s[:, 0], far) - 7.6                                                   # the vine grows between the rib and the piercings, as wide as they leave it room
    ends = s[(s[:, 0] > 60) & (hi(s[:, 0]) - lo > 3.0), 0].max()
    art, vine = Ornament(), Ornament().vine(62, ends, 5.0, 4, 0.80)
    for k in (-1, 1):                                                           # gold wire: a vine up the bow on either side of the rib, scrolls about the heart
        for P, half in vine.s:
            art.s.append((np.stack([P[:, 0], k * ((lo + hi(P[:, 0])) / 2 + P[:, 1] / 5.0 * (hi(P[:, 0]) - lo) / 2 * 0.92)], 1), half))
        art.spiral((36.5, 21.5 * k), 7.6, math.radians(200 if k > 0 else 160), k, 1.35, 0.85)
        art.stroke(curve([(58.5, 13.0 * k), (57.0, 18.0 * k), (51, 21.6 * k), (44.5, 22.2 * k)], 10), 0.85, [(0, 0.4), (0.5, 1), (1, 0.7)])
        art.leaf((51, 21.4 * k), (45.5, 26.6 * k), 2.2, -0.15 * k).leaf((38.5, 15.0 * k), (31.0, 12.5 * k), 2.4, 0.15 * k)
        art.stroke(curve([(40, 13.5 * k), (32, 9.0 * k), (25, 9.5 * k)], 10), 0.75, [(0, 0.4), (0.5, 1), (1, 0.4)])
    for i, (P, half) in enumerate(art.s):                                       # no wire is ever led into a hole
        k = row(P[:, 0])
        clear = -np.array([np.interp(v, w[j], hole[j]) for v, j in zip(P[:, 1], k)])
        art.s[i] = (P, np.minimum(half, np.maximum(clear - 0.45, 0.0)) - 0.2 * (clear < 0.5))
    gold = drawn(art, unrolled) + [(P, 0.34) for P in lifted(B.rims(s, a, d - 2.9)[:1], 0.85)]
    black = blackened(0.55)
    return _finish((parts, b, casts), {
        'blade': shining(b, rough=0.225, age=0.22, hone=1.5, cuts=40, hilt=0.35), 'guard': inlaid(black, gold, worn=0.30), 'strap': hooped(black, (-105.0, -121.5, -127.2), 0.42),
        'black': black, 'wire': twisted(gilt(0.5, 0.7), h, 1.25, 0.07), 'leather': hide((0.070, 0.027, 0.014), worn=0.30, shine=0.65, creases=0.35)},
        grip=(-53, -1), density={'guard': 1.35, 'grip': 1.1, 'wire': 1.1, 'strap': 1.2}, reach=0.04, fine=('wire',),
        close=HILT + [dict(turn=(72, 0, -8), at=(-60, 0, 30), span=190, tall=0.56, label='Stichblatt von oben'), dict(turn=(6, 0, 0), at=(585, 0, -22), span=290, tall=0.24, label='Ort')])


def recipe_dragonbone():
    parts, b, casts, h = dragonbone()
    return _finish((parts, b, casts), {
        'blade': wyrmbone(b), 'brass': H_().brass(age=0.24, polish=0.78, scratch=24), 'grip': hide((0.017, 0.015, 0.015), worn=0.28, shine=0.75, grain=0.5, creases=0.05, raw=(0.070, 0.062, 0.056)),
        'leather': hide(shine=0.2)}, grip=(-58, -1), density={'grip': 1.1}, reach=0.04,
        close=HILT + [dict(turn=(6, 0, 0), at=(330, 0, -10), span=300, tall=0.22, label='Drachenknochen-Legierung'), dict(turn=(6, 0, 0), at=(640, 0, -42), span=290, tall=0.26, label='Ort')])


def recipe_cavalry():
    parts, b, casts, h = cavalry()
    return _finish((parts, b, casts), {
        'blade': shining(b, tint=(0.55, 0.545, 0.53), rough=0.29, age=0.55, hone=2.2, cuts=80, freckles=0.55, hilt=0.6), 'iron': forged(left=0.34, bright=0.8, rust=0.16),
        'leather': hide((0.060, 0.032, 0.018), worn=0.65, shine=0.7), 'thread': twisted(hide((0.115, 0.080, 0.046), worn=0.2, shine=0.35, creases=0.0), h, 0.95, 0.06)},
        grip=(-58, -2), density={'grip': 1.1, 'wrap': 1.1}, reach=0.04, fine=('thread0', 'thread1'),
        close=HILT + [dict(turn=(6, 0, 0), at=(560, 0, -84), span=330, tall=0.34, label='Scharten von sechzig Jahren')])


def recipe_rapier():
    parts, b, casts, h = rapier()
    iron = H_().steel(brown=0.24, polish=0.70, pits=0.16, scratch=50)
    return _finish((parts, b, casts), {
        'blade': shining(b, rough=0.24, age=0.26, hone=1.0, cuts=36, hilt=0.4), 'steel': iron, 'wirebound': twisted(H_().silver(age=0.55, polish=0.7, scratch=0), h, 1.15, 0.05, thin=1.05),
        'knots': H_().silver(age=0.6, polish=0.7, scratch=0), 'knot': H_().silver(age=0.6)}, grip=(-60, 0), density={'grip': 1.25, 'knots': 1.4, 'guard': 1.1}, reach=0.04, fine=('knots',),
        close=[dict(turn=(14, 0, -24), at=(-55, 0, 4), span=280, tall=0.80, label='Gefäß von rechts vorn'), dict(turn=(12, 0, 150), at=(-55, 0, 4), span=280, tall=0.80, label='Gefäß von links hinten'),
               dict(turn=(6, 0, 0), at=(-62, 0, 0), span=130, tall=0.36, label='Griff mit Türkenbünden')])


def recipe_longsword():
    parts, b, casts, h = longsword()
    skin = hide((0.062, 0.030, 0.016), worn=0.55, shine=0.6)
    return _finish((parts, b, casts), {
        'blade': shining(b, tint=(0.54, 0.535, 0.52), rough=0.31, age=0.62, hone=2.4, cuts=70, freckles=0.8, hilt=0.55), 'iron': forged(left=0.46, bright=0.75, rust=0.22),
        'grip': corded(skin, h, 3.1, 0.34, (-206, -20)), 'leather': skin}, grip=(-62, 0), density={'grip': 1.05}, reach=0.05,
        close=[dict(turn=(14, 0, -24), at=(-40, 0, 0), span=270, tall=0.86, label='Kreuz und Lederschuh'), dict(turn=(16, 0, -24), at=(-215, 0, 0), span=180, tall=0.50, label='Knauf mit Nietblock'),
               dict(turn=(6, 0, 0), at=(610, 0, 0), span=330, tall=0.22, label='Klinge')])


def recipe_greatsword():
    parts, b, casts, h = greatsword()
    skin = hide((0.047, 0.026, 0.016), worn=0.6, shine=0.55, grain=1.1)
    return _finish((parts, b, casts), {
        'blade': shining(b, tint=(0.51, 0.505, 0.49), rough=0.33, age=0.75, hone=2.8, cuts=90, freckles=1.0, hilt=0.3), 'iron': forged(left=0.55, bright=0.7, rust=0.28),
        'grip': corded(skin, h, 3.8, 0.42, (-352, -28)), 'leather': skin}, grip=(-92, 0), density={'grip': 0.95, 'blade': 0.85}, reach=0.06,
        close=[dict(turn=(14, 0, -24), at=(-10, 0, 0), span=430, tall=0.92, label='Kreuz mit Ringen und Parierhaken'), dict(turn=(16, 0, -24), at=(-430, 0, 0), span=190, tall=0.50, label='Knauf'),
               dict(turn=(6, 0, 0), at=(780, 0, 0), span=420, tall=0.22, label='Klinge')])


def H_():                                                                        # hard.py brings Blender along; whoever only wants the forms can do without
    import hard
    return hard


RECIPES = {'OfficerSaber': recipe_officer, 'ToledoSaber': recipe_toledo, 'DragonboneSaber': recipe_dragonbone, 'CavalrySaber': recipe_cavalry, 'Rapier': recipe_rapier, 'Longsword': recipe_longsword,
           'Greatsword': recipe_greatsword}

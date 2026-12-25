"""Knives: daggers, short swords and cleavers, each from its own design document (docs/design/bosses, docs/design/physics/combat_physics.md 2.1).

Script frame as in blades.py: millimetres, x along the weapon to the tip with 0 where the blade leaves its guard, z towards the edge, the right side on -y.

  Drawn      a blade drawn by hand: middle line, back and edge are curves, and creases run along it (ricasso, grinds, fullers, false edge)
  limb       a forged bar with chamfered corners along a path: crosses, quillons, faceted pommels
  lapped     a grip wound with a leather strap, whipping: a grip's end bound with thread; both are one skin, so the atlas has no hidden undersides to carry
  peen       the hammered end of a tang or a rivet
  ground, iron, hide, thread: their paint"""
import math

import numpy as np

import marmor as M
from blades import Blade
from marmor import curve, pts
from pieces import bead, ease, turned, unit


def mix(a, b, t):
    return a + (b - a) * t


def line(rows):
    """A curve as a function of x: a number, a function, a few rows (x, y) to run smoothly through, or a dense path (an array of more than 24 rows)."""
    if callable(rows):
        return rows
    if np.isscalar(rows):
        return lambda x: np.full_like(np.asarray(x, float), rows)
    r = np.asarray(rows, float)
    r = r[np.argsort(r[:, 0], kind='stable')]
    if len(r) > 24:
        return lambda x: np.interp(x, r[:, 0], r[:, 1])
    from scipy.interpolate import PchipInterpolator
    f = PchipInterpolator(r[:, 0], r[:, 1])
    return lambda x: f(np.clip(x, r[0, 0], r[-1, 0]))


def crisp(q, angle):
    """A part with its shading split wherever two faces meet at more than `angle` degrees and weighted by their size elsewhere: a narrow bevel is round, the flats beside it
    stay flat."""
    import hard as H
    _, one, back = np.unique(np.round(q.v * 1e7).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    v, t = q.v[one], back.ravel()[q.tri]
    ok = (t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 2] != t[:, 0])
    g, n, tri = H._creased(v, t[ok], angle)
    return type(q)(q.name, v[g], n, tri, q.label[ok], q.thick)


def finished(parts, blade=None, soft=32, **angles):
    """The parts with the shading they are meant to have: a blade the normals of its own drawing, everything else crisp(); angles: a part's own, in degrees."""
    own = blade.shaded(parts) if blade is not None else {}
    return {k: own[k] if k in own else crisp(q, angles.get(k, soft)) for k, q in parts.items()}


# ------------------------------------------------------------------ blades

class Drawn(Blade):
    """A blade drawn by hand. Its places across are measured from a middle line.

    mid: (x, z) of that line; back, edge: (x, mm) how far the outline lies below and above it; thick: (x, mm).
    cut(x, w, t, s): the creases that run along the blade, from the back to the edge, as (q, y) pairs: how far across (0..1) and half the thickness there in mm, each an
    array over the stations x, with w the width and t half the thickness at them, and s +1 for the left side, -1 for the right.
    panels: the faces between the creases as (points across, mm they are hollowed, power of the hollow: 1 a flat dish, 0.5 a round fuller); a hollow may be a function of x.
    nicks: (x, depth, half width, lean -1..1). parts: where its maps are divided, see Spread."""

    def __init__(self, length, back, edge, thick, cut, panels, mid=0.0, start=-8.0, stations=70, at=(), nicks=(), tip=40.0, parts=()):
        self.L, self.start, self.cut, self.panels, self.nicks, self.at_ = length, start, cut, [(*p, 1.0)[:3] for p in panels], nicks, parts
        self.mid, self.back_, self.edge_, self.thick_ = line(mid), line(back), line(edge), line(thick)
        x = np.concatenate([[start, 0.0], np.linspace(0, length - tip, stations), length - tip * (1 - np.linspace(0, 1, stations // 2)) ** 1.5, np.asarray(at, float),
                            *[[c - w, c - w * 0.55, c - 0.12 * w + w * 0.3 * lean, c + 0.12 * w + w * 0.3 * lean, c + w * 0.55, c + w] for c, _, w, lean in nicks]])
        x = np.unique(np.round(np.clip(x, start, length), 3))
        x = np.unique(np.concatenate([x[np.concatenate([[True], np.diff(x) > 0.14])], np.asarray(parts, float), [length]]))
        self.x = x[~(np.isin(np.arange(len(x)), len(x) - 2) & (length - x < 0.1))]

    point = 0.35                                                                # mm: how wide the blade still is at its tip

    def lines(self, x):
        x = np.asarray(x, float)
        u = np.clip(x, self.start, self.L)
        z, d = self.mid(u), (self.mid(u + 0.5) - self.mid(u - 0.5))
        n = np.stack([-d, np.ones_like(d)], -1) / np.sqrt(1 + d * d)[..., None]
        e, b = self.edge_(u), -self.back_(u)
        return np.stack([x, z], -1), n, b, np.maximum(e, b + self.point), self.thick_(u) / 2

    def nicked(self):
        """How far every station's edge is knocked in."""
        d = np.zeros(len(self.x))
        for p, deep, half, lean in self.nicks:
            k = (self.x - p) / half - 0.3 * lean
            d = np.maximum(d, deep * np.clip(1 - np.abs(k) / np.where(k < 0, 1 + 0.3 * lean, 1 - 0.3 * lean), 0, 1) ** 0.8)
        return d

    def side(self, s):
        """The surface of one side as points (stations, across, 3), and the columns at which its panels begin and end."""
        c, n, b, e, t = self.lines(self.x)
        rows = [(np.broadcast_to(q, self.x.shape), np.broadcast_to(y, self.x.shape)) for q, y in self.cut(self.x, e - b, t, s)]
        Q, Y, ends = [], [], [0]
        for i, (m, deep, p) in enumerate(self.panels):
            v = np.arange(m) / m
            v = v if p >= 0.8 else (1 - np.cos(math.pi * v)) / 2
            (q0, y0), (q1, y1) = rows[i], rows[i + 1]
            d = deep(self.x) if callable(deep) else np.full(len(self.x), float(deep))
            Q.append(q0[:, None] + (q1 - q0)[:, None] * v)
            Y.append(y0[:, None] + (y1 - y0)[:, None] * v - d[:, None] * np.sin(math.pi * v)[None] ** p)
            ends.append(ends[-1] + m)
        Q.append(rows[-1][0][:, None])
        Y.append(rows[-1][1][:, None])
        y = np.maximum(np.concatenate(Y, 1), 0.03)
        z = b[:, None] + (e - b)[:, None] * np.concatenate(Q, 1)
        for i, d in enumerate(self.nicked()):                                   # a nick leaves the wedge as thick as it was where the metal now ends
            if d > 0:
                far = e[i] - z[i]
                z_ = np.where(far < 3 * d, z[i] - d * (1 - far / (3 * d)), z[i])
                y[i] = np.interp(z_, z[i], y[i])
                z[i] = z_
        return np.stack([c[:, None, 0] + n[:, None, 0] * z, s * y, c[:, None, 1] + n[:, None, 1] * z], -1), ends

    def solid(self, S, name='blade', mat='blade', more=''):
        self.name, self.mat, self.more = name, mat, more
        (l, _), (r, _) = self.side(1), self.side(-1)
        k, m = l.shape[:2]
        G = np.concatenate([l, r[:, ::-1]], 1)                                   # a loop up the left side and down the right one
        f = [(i * 2 * m + q, i * 2 * m + (q + 1) % (2 * m), (i + 1) * 2 * m + (q + 1) % (2 * m), (i + 1) * 2 * m + q) for i in range(k - 1) for q in range(2 * m)]
        for i, w in ((0, -1), (k - 1, 1)):                                       # flat ends as ladders between the two sides
            f += [tuple(i * 2 * m + v for v in (q, q + 1, 2 * m - 2 - q, 2 * m - 1 - q)[::w]) for q in range(m - 1)]
        S.mesh('_' + name, G.reshape(-1, 3), f)
        S(f'{name} = _{name}{more} | mat("{mat}")')
        return self

    def shaded(self, parts):
        """{its name: the part with the normals of the drawing}: smooth inside a panel, broken at every crease."""
        S_ = {s: self.side(s) for s in (1, -1)}
        cuts = [0, *[int(np.argmin(np.abs(self.x - p))) for p in self.at_], len(self.x) - 1]
        sheets = []
        for s, (P, ends) in S_.items():
            for a, z in zip(ends[:-1], ends[1:]):
                q = P[:, a:z + 1]
                n = np.cross(np.gradient(q, axis=0), np.gradient(q, axis=1))
                n = unit(n) * np.sign((n[..., 1].sum() or 1.0) * s)
                sheets.append((q, n))
        for j in (0, -1):                                                       # the back's and the edge's own narrow faces
            q = np.stack([S_[1][0][:, j], S_[-1][0][:, j]], 1)
            n = np.cross(np.gradient(q, axis=0), np.gradient(q, axis=1))
            n = unit(n)
            sheets.append((q, n * np.where((n[..., 2] * (1 if j else -1)).mean() < 0, -1, 1)))
        V, N, T, base = [], [], [], 0
        def add(v, w, k, m):
            nonlocal base
            i, j = (g.ravel() for g in np.mgrid[:k - 1, :m - 1])
            t = np.concatenate([np.stack([i * m + j, i * m + j + 1, (i + 1) * m + j + 1], 1), np.stack([i * m + j, (i + 1) * m + j + 1, (i + 1) * m + j], 1)])
            x = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
            V.append(v); N.append(w); T.append((t[:, ::-1] if (x * w[t].sum(1)).sum() < 0 else t) + base)
            base += len(v)
        for a, z in zip(cuts[:-1], cuts[1:]):
            for q, n in sheets:
                add(q[a:z + 1].reshape(-1, 3), n[a:z + 1].reshape(-1, 3), z - a + 1, q.shape[1])
        for i, way in ((0, -1.0), (-1, 1.0)):
            v = np.concatenate([S_[1][0][i], S_[-1][0][i]])
            add(v, np.tile([way, 0.0, 0.0], (len(v), 1)), 2, len(v) // 2)
        t = np.concatenate(T)
        q = parts[self.name]
        if not self.more:
            return {self.name: Long(self.name, np.concatenate(V) / 1000, np.concatenate(N), t, np.full(len(t), self.mat), q.thick)}
        # it was cut into: what still lies on the drawing takes the drawing's shading, the rest is crisp()
        q = crisp(q, 40)
        p, n = q.v[q.tri] * 1000, q.n[q.tri].copy()
        for s in (1, -1):
            on = np.nonzero(np.sign(p[:, :, 1].mean(1)) == s)[0]
            P, ends = S_[s]
            x, w, _ = self.where(p[on].reshape(-1, 3))
            mx, mw, _ = self.where(p[on].mean(1))
            c, m, back, edge, t = self.lines(self.x)
            creases = np.stack([np.broadcast_to(a, self.x.shape) for a, _ in self.cut(self.x, edge - back, t, s)], 1)
            at = lambda x: np.stack([np.interp(x, self.x, creases[:, k]) for k in range(creases.shape[1])], 1)
            k = np.clip((mw[:, None] > at(mx)).sum(1) - 1, 0, len(self.panels) - 1)
            K, C = np.repeat(k, 3), at(x)
            v = np.clip((w - C[np.arange(len(x)), K]) / np.maximum(C[np.arange(len(x)), K + 1] - C[np.arange(len(x)), K], 1e-6), 0, 1)
            i = np.clip(np.searchsorted(self.x, x, 'right') - 1, 0, len(self.x) - 2)
            f = np.clip((x - self.x[i]) / (self.x[i + 1] - self.x[i]), 0, 1)
            new, far = np.zeros((len(x), 3)), np.zeros(len(x))
            for j, (many, _, power) in enumerate(self.panels):
                g = np.nonzero(K == j)[0]
                u = (v[g] if power >= 0.8 else np.arccos(1 - 2 * v[g]) / math.pi) * many
                h = np.clip(u.astype(int), 0, many - 1)
                e, a = u - h, sheets[len(self.panels) * (0 if s > 0 else 1) + j]
                take = lambda G: ((G[i[g], h] * (1 - e)[:, None] + G[i[g], h + 1] * e[:, None]) * (1 - f[g])[:, None] + (G[i[g] + 1, h] * (1 - e)[:, None] + G[i[g] + 1, h + 1] * e[:, None]) * f[g][:, None])
                new[g], far[g] = unit(take(a[1])), np.linalg.norm(take(a[0]) - p[on].reshape(-1, 3)[g], axis=1)
            ok = far.reshape(-1, 3).max(1) < 0.06
            n[on[ok]] = new.reshape(-1, 3, 3)[ok]
        v, k = np.concatenate([p, n], 2).reshape(-1, 6), None
        _, one, k = np.unique(np.round(v * [1e4, 1e4, 1e4, 300, 300, 300]).astype(np.int64), axis=0, return_index=True, return_inverse=True)
        return {self.name: Long(self.name, v[one, :3] / 1000, v[one, 3:], k.reshape(-1, 3), q.label, q.thick)}

    def ridged(self, x, q, y, wide=0.24):
        """0..1: how near a texel is to a crease that stands out; x along, q across (0..1), y its side. Taken from the drawing: what a bake finds of so fine a line breaks up into dashes."""
        out = np.zeros(len(x), np.float32)
        for s in (1, -1):
            on = np.nonzero(np.sign(y) == s)[0]
            P, ends = self.side(s)
            _, _, back, edge, t = self.lines(self.x)
            rows, w = self.cut(self.x, edge - back, t, s), np.interp(x[on], self.x, edge - back)
            for (at, _), e in list(zip(rows, ends))[1:-1]:
                a, b = P[:, e] - P[:, e - 1], P[:, e + 1] - P[:, e]
                turn = np.degrees(np.arctan2(s * b[:, 1], np.linalg.norm(b[:, ::2], axis=1)) - np.arctan2(s * a[:, 1], np.linalg.norm(a[:, ::2], axis=1)))
                far = np.abs(q[on] - np.interp(x[on], self.x, np.broadcast_to(at, self.x.shape))) * w / wide
                out[on] = np.maximum(out[on], np.interp(x[on], self.x, np.clip((-turn - 3) / 9, 0, 1)) * np.exp(-far ** 2))
        return out

    def spread(self, factor=1.0):
        return Spread(self.name, [p / 1000 for p in self.at_], factor)


class Long(M.Solid):
    """A part that Spread can find again after hard.visible() has taken its hidden faces away; the far levels keep the ridge of its blade."""
    now, crease = {}, 16

    def __init__(self, name, *a):
        super().__init__(name, *a)
        Long.now[name] = self


class Spread:
    """The density of a long part for its recipe, one number per vertex: `factor`, and a hair more from each division (x in metres) to the next. xatlas never cuts a chart
    because it is long, so a blade would be no finer than the width of the atlas allows; where the scale jumps it has to begin a new one. In the thing itself nothing moves."""

    def __init__(self, name, at, factor=1.0):
        self.name, self.at, self.factor = name, at, factor

    def __array__(self, dtype=None, copy=None):
        q = Long.now[self.name]
        out = np.ones(len(q.v))
        out[q.tri] = (1 + 0.002 * np.searchsorted(self.at, q.v[q.tri, 0].mean(1)))[:, None]
        return out * self.factor


class Slab:
    """A plate between four curves, for what is no blade between two edges: a cleaver. Curves are paths of (x, z): back and edge run from the hilt to the front, rear and front
    from the back to the edge; they meet at the corners.
    y(side, x, s, e): how far its surface lies from the middle plane on that side (+1 left, -1 right), at x, s mm from the back and e mm from the edge as it was forged.
    rows: the lines that run along it as mm from the back (first list) and mm from the edge (second: a list, or a function of the side and x that gives one per station, so that a
    line follows a crease); between them it is shared out in `between` steps.
    chips: (x, depth, half width, side it broke to, lean -1..1, power of its outline). bow(x, z): how far the whole plate is bent to the left; soft: how its two ends are rounded, mm."""

    def __init__(self, back, edge, rear, front, y, rows, between=8, stations=80, chips=(), at=(), bow=None, soft=0.8):
        self.c = [np.asarray(q, float) for q in (back, edge, rear, front)]
        self.y, self.rows, self.between, self.chips, self.bow, self.soft = y, rows, between, chips, bow or (lambda x, z: 0 * x), soft
        self.w = [np.r_[0, np.cumsum(np.linalg.norm(np.diff(c, axis=0), axis=1))] for c in self.c]
        d = np.linspace(0, 1, 2001)
        ex = self._on(1, d)[:, 0]
        wide = np.ptp(ex)
        u = [np.linspace(0, 1, stations), np.asarray(at, float), np.array([0.25, 0.6, 1.0, 1.6]) * soft / wide, 1 - np.array([0.25, 0.6, 1.0, 1.6]) * soft / wide]
        for x, deep, half, side, lean, power in chips:
            u.append(np.interp(x + half * np.array([-1.5, -1.04, -0.94, -0.70, -0.40, -0.10, 0.22, 0.55, 0.85, 0.97, 1.06, 1.5]), ex, d))
        u = np.unique(np.round(np.clip(np.concatenate(u), 0, 1), 6))
        self.u = np.unique(np.r_[u[np.r_[True, np.diff(u) > 0.18 * max(soft, 0.5) / wide]], 1.0])

    def _on(self, i, t):
        w, c = self.w[i], self.c[i]
        return np.stack([np.interp(np.asarray(t) * w[-1], w, c[:, k]) for k in (0, 1)], -1)

    def _patch(self, u, v):
        B, E, R, F = self._on(0, u), self._on(1, u), self._on(2, v), self._on(3, v)
        u, v = u[..., None], v[..., None]
        p = lambda i, k: self.c[i][k]
        return (1 - v) * B + v * E + (1 - u) * R + u * F - ((1 - u) * (1 - v) * p(0, 0) + u * (1 - v) * p(0, -1) + (1 - u) * v * p(1, 0) + u * v * p(1, -1))

    def broken(self, x):
        """How deep the edge is broken out at x."""
        d = np.zeros_like(x)
        for c, deep, half, side, lean, power in self.chips:
            k = (x - c) / half - 0.35 * lean
            d = np.maximum(d, deep * np.clip(1 - np.abs(k / np.where(k < 0, 1 + 0.35 * lean, 1 - 0.35 * lean)) ** power, 0, 1))
        return d

    def scoop(self, i, x, e):
        """0..1: the shell-shaped break behind chip i."""
        c, deep, half, *_ = self.chips[i]
        return np.sqrt(np.clip(1 - ((x - c) / (1.4 * half)) ** 2 - (e / (2.5 * deep)) ** 2, 0, 1))

    def rise(self, side, u, v):
        """y of the surface at a place of the patch, on that side."""
        long = np.linalg.norm(self._on(1, u) - self._on(0, u), axis=-1)
        q = self._patch(u, v)
        x, s, e = q[..., 0], v * long, (1 - v) * long
        y = self.y(side, x, s, e)
        for i, (_, _, _, to, _, _) in enumerate(self.chips):                    # it broke out like glass: a scoop on one side, a splinter on the other
            y = y - (0.60 if side == to else 0.10) * self.scoop(i, x, e) * np.minimum(y, 1.8)
        end = np.minimum(u, 1 - u) * np.ptp(self.c[1][:, 0])
        y = y - self.soft * (1 - np.sqrt(np.clip(1 - np.clip(1 - end / self.soft, 0, 1) ** 2, 0, 1))) * np.minimum(1, 0.6 * y)
        return side * y + self.bow(x, q[..., 1])

    def solid(self, S, name, mat, more=''):
        self.name = name
        u = self.u
        long = np.linalg.norm(self._on(1, u) - self._on(0, u), axis=1)[:, None]
        ex = self._on(1, u)[:, 0]
        a, w = np.broadcast_to(np.asarray(self.rows[0], float), (len(u), len(self.rows[0]))), np.linspace(0, 1, self.between + 1)[1:-1]
        two = []
        for side in (1, -1):
            b = self.rows[1](side, ex) if callable(self.rows[1]) else np.broadcast_to(np.asarray(self.rows[1], float), (len(u), len(self.rows[1])))
            s = np.concatenate([a, a[:, -1:] + (long - b[:, :1] - a[:, -1:]) * w, long - b - self.broken(ex)[:, None] * np.clip(1 - b / b[:, :1], 0, 1) ** 1.5], 1)
            U, V = np.broadcast_to(u[:, None], s.shape), s / long
            q = self._patch(U, V)
            two.append(np.stack([q[..., 0], self.rise(side, U, V), q[..., 1]], -1))
        l, r = two
        k, m = s.shape
        G = np.concatenate([l, r[:, ::-1]], 1)
        f = [(i * 2 * m + q, i * 2 * m + (q + 1) % (2 * m), (i + 1) * 2 * m + (q + 1) % (2 * m), (i + 1) * 2 * m + q) for i in range(k - 1) for q in range(2 * m)]
        for i, w in ((0, -1), (k - 1, 1)):
            f += [tuple(i * 2 * m + v for v in (q, q + 1, 2 * m - 2 - q, 2 * m - 1 - q)[::w]) for q in range(m - 1)]
        S.mesh('_' + name, G.reshape(-1, 3), f)
        S(f'{name} = _{name}{more} | mat("{mat}")')
        return self

    def locate(self, x, z):
        """The place (u, v) of points on the patch, and how it moves with x and z: (du/dx, dv/dx, du/dz, dv/dz)."""
        from scipy.spatial import cKDTree
        if not hasattr(self, 'seeds'):
            a, b = (q.ravel() for q in np.meshgrid(np.linspace(0, 1, 100), np.linspace(0, 1, 44), indexing='ij'))
            self.seeds = a, b, cKDTree(self._patch(a, b))
        q = np.stack(np.broadcast_arrays(np.asarray(x, float), np.asarray(z, float)), -1)
        k = self.seeds[2].query(q)[1]
        u, v, h = self.seeds[0][k], self.seeds[1][k], 2e-3
        for _ in range(4):
            p = self._patch(u, v)
            hu, hv = np.where(u < 0.5, h, -h), np.where(v < 0.5, h, -h)
            U, V, r = (self._patch(u + hu, v) - p) / hu[..., None], (self._patch(u, v + hv) - p) / hv[..., None], q - p
            D = U[..., 0] * V[..., 1] - U[..., 1] * V[..., 0]
            J = V[..., 1] / D, -U[..., 1] / D, -V[..., 0] / D, U[..., 0] / D
            u, v = np.clip(u + J[0] * r[..., 0] + J[2] * r[..., 1], 0, 1), np.clip(v + J[1] * r[..., 0] + J[3] * r[..., 1], 0, 1)
        return u, v, J

    def face(self, side, x, z):
        """y of its surface on a side."""
        return self.rise(side, *self.locate(x, z)[:2])

    def shaded(self, part, angle=34, tol=0.38):
        """The part with the shading of the drawing where it still lies on it, crisp elsewhere."""
        q = crisp(part, angle)
        p, n = q.v[q.tri] * 1000, q.n[q.tri].copy()
        way = p.mean(1, keepdims=True) - p
        w = p + way * np.minimum(0.5, 0.7 / np.maximum(np.linalg.norm(way, axis=-1, keepdims=True), 1e-6))      # looked up a little inside the triangle: creases stay
        face = unit(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]))
        for side in (1, -1):
            on = np.nonzero(face[:, 1] * side > 0.3)[0]
            x, y, z = w[on].reshape(-1, 3).T
            u, v, J = self.locate(x, z)
            h = 0.03
            hx, hz = np.where(u < 0.5, h, -h), np.where(v < 0.5, h, -h)
            y0 = self.rise(side, u, v)
            gx, gz = ((self.rise(side, np.clip(u + a * k, 0, 1), np.clip(v + b * k, 0, 1)) - y0) / k for a, b, k in ((J[0], J[1], hx), (J[2], J[3], hz)))
            m = unit(np.stack([-gx, np.ones_like(gx), -gz], 1) * side).reshape(-1, 3, 3)
            ok = (np.abs(y - y0).reshape(-1, 3).max(1) < tol) & ((m * face[on][:, None]).sum(-1).min(1) > 0.72)
            n[on[ok]] = m[ok]
        v = np.concatenate([p, n], 2).reshape(-1, 6)
        _, one, k = np.unique(np.round(v * [1e4, 1e4, 1e4, 300, 300, 300]).astype(np.int64), axis=0, return_index=True, return_inverse=True)
        return Long(self.name, v[one, :3] / 1000, v[one, 3:], k.reshape(-1, 3), q.label, q.thick)

    def where(self, p):
        """For points in mm: x, mm from the back, mm from the edge as it was forged, the side (+1 left), and how far they lie below the surface."""
        u, v, _ = self.locate(p[:, 0], p[:, 2])
        long = np.linalg.norm(self._on(1, u) - self._on(0, u), axis=-1)
        l, r = self.rise(1, u, v), self.rise(-1, u, v)
        side = np.where(p[:, 1] > (l + r) / 2, 1, -1)
        return p[:, 0].astype(float), v * long, (1 - v) * long, side, np.where(side > 0, l - p[:, 1], p[:, 1] - r)


# ------------------------------------------------------------------ hilts

def corners(a, b, c, r=0.3):
    """The outline of a bar's section: half sizes a and b, its corners cut off by c, every new corner broken by r. Arrays over the stations give (stations, 16, 2)."""
    a, b, c, r = np.broadcast_arrays(*(np.atleast_1d(np.asarray(q, float)) for q in (a, b, c, r)))
    c = np.minimum(c, 0.92 * np.minimum(a, b))
    P = np.stack([np.stack([a, b - c], -1), np.stack([a - c, b], -1), np.stack([-(a - c), b], -1), np.stack([-a, b - c], -1),
                  np.stack([-a, -(b - c)], -1), np.stack([-(a - c), -b], -1), np.stack([a - c, -b], -1), np.stack([a, -(b - c)], -1)], 1)
    fwd, bwd = np.roll(P, -1, 1) - P, np.roll(P, 1, 1) - P
    k = lambda d: d * np.minimum(r[:, None] / np.maximum(np.linalg.norm(d, axis=-1), 1e-6), 0.32)[..., None]
    return np.stack([P + k(bwd), P + k(fwd)], 2).reshape(len(a), 16, 2)


def limb(S, name, path, a, b, chamfer=1.2, round_=0.3, up=(1, 0, 0), mat='steel', wobble=0.0, seed=1, more=''):
    """A forged bar with chamfered corners along a path: a: half its size along `up`, b: half its size across it, one number or one per point. wobble: mm the smith was out."""
    P = np.asarray(path, float)
    T = unit(np.gradient(P, axis=0))
    N = np.asarray(up, float) - T * (T @ np.asarray(up, float))[:, None]
    N = unit(N)
    B = np.cross(T, N)
    f = lambda q: np.broadcast_to(q, (len(P),)).astype(float)
    q = corners(f(a), f(b), f(chamfer), f(round_))
    if wobble:
        g = np.random.default_rng(seed)
        w = np.cumsum(np.r_[0, np.linalg.norm(np.diff(P, axis=0), axis=1)])
        q = q + wobble * np.sin(w[:, None, None] / g.uniform(5, 11, (1, 8, 2)).repeat(2, 1) + g.uniform(0, 6, (1, 8, 2)).repeat(2, 1))
    S.skin('_' + name, P[:, None] + q[..., :1] * N[:, None] + q[..., 1:] * B[:, None])
    S(f'{name} = _{name}{more} | mat("{mat}")')


def peen(S, name, x, r, h, at=(0, 0), way=-1, scale=(1.0, 1.0), seed=1, axis='x', mat='steel', more=''):
    """The end of a tang or a rivet hammered over: a low head along x from its seat at x, its rim beaten out of round and its top in facets. axis 'y': it stands on a side of
    the thing (way -1: the right one), its seat at y = x, and `at` is its (x, z)."""
    g = np.random.default_rng(seed)
    n = 24
    t = np.arange(n) / n * 2 * math.pi
    rim = 1 + 0.055 * np.sin(2 * t + g.uniform(0, 6)) + 0.04 * np.sin(3 * t + g.uniform(0, 6)) + 0.02 * np.sin(7 * t + g.uniform(0, 6))
    flat = [(g.uniform(0, 2 * math.pi), g.uniform(0.74, 0.92)) for _ in range(6)]
    q = []
    for k, w in ((-1.2, 0.86), (0, 0.90), (0.16, 0.98), (0.40, 1.0), (0.62, 0.95), (0.80, 0.82), (0.92, 0.60), (0.98, 0.36), (1.0, 0.14)):
        hh = np.full(n, float(k))
        for a, d in flat if k > 0 else ():                                      # each blow leaves a flat across the shoulder of the head
            hh = np.minimum(hh, (d + 0.42 - 0.62 * np.cos(t - a) * w).clip(0.05 * k, None))
        a, b = at[0] + r * w * rim * np.cos(t) * scale[0], at[1] + r * w * rim * np.sin(t) * scale[1]
        q.append(np.stack([x + way * h * hh, a, b] if axis == 'x' else [a, x + way * h * hh, b], 1))
    S.skin('_' + name, np.array(q))
    S(f'{name} = _{name}{more} | mat("{mat}")')


class Grip:
    """The shape of a grip along x: rows (x, z of its middle, half height, half width), and the power of its oval. What is wound round it lies on point(x, angle, out)."""

    def __init__(self, rows, power=2.2):
        r = np.asarray(rows, float)
        r = r[np.argsort(r[:, 0])]
        self.x0, self.x1, self.power = r[0, 0], r[-1, 0], power
        self.f = [line(r[:, [0, i]]) for i in (1, 2, 3)]

        v, m = np.linspace(0, 1, 241)[:-1], max(1.0, power / 2)
        v = v ** m / (v ** m + (1 - v) ** m) * math.pi / 2
        self.t = np.r_[v, v + math.pi / 2, v + math.pi, v + 1.5 * math.pi, 2 * math.pi]
        p = self.point((self.x0 + self.x1) / 2, self.t)
        self.s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]  # the way along its outline: a flat grip has corners, and equal angles would crowd there
        self.girth = self.s[-1]

    def even(self, n):
        """n angles that lie evenly along its outline."""
        return np.interp(np.arange(n) / n * self.girth, self.s, self.t)

    def turn(self, p):
        """How far round it points lie that are wound on it, 0..1 of a turn as even() counts it."""
        z, a, b = (f(p[:, 0]) for f in self.f)
        y, h, k = p[:, 1], p[:, 2] - z, self.power / 2
        out = np.maximum((np.abs(y / b) ** self.power + np.abs(h / a) ** self.power) ** (1 / self.power), 0.2)
        t = np.arctan2(np.sign(h) * np.abs(h / a / out) ** k, np.sign(y) * np.abs(y / b / out) ** k) % (2 * math.pi)
        return np.interp(t, self.t, self.s) / self.girth

    def point(self, x, t, out=0.0):
        """The point at angle t (0: left side, pi/2: towards the edge) and x, `out` mm off the surface along its normal."""
        x, t = np.broadcast_arrays(np.asarray(x, float), np.asarray(t, float))
        z, a, b = (f(x) for f in self.f)
        c, s, e = np.cos(t), np.sin(t), 2 / self.power
        n = unit(np.stack([0 * x, np.sign(c) * np.abs(c) ** (2 - e) * a, np.sign(s) * np.abs(s) ** (2 - e) * b], -1))
        return np.stack([x, np.sign(c) * np.abs(c) ** e * b, z + np.sign(s) * np.abs(s) ** e * a], -1) + n * np.asarray(out)[..., None]


def lapped(S, name, g, x0, x1, width=14.6, thick=1.3, lap=0.2, n=40, wrinkle=0.10, pinch=9.0, seed=2, mat='leather'):
    """A leather strap wound along a Grip so that every turn laps over the edge of the next, trimmed square at both ends and pressed down there over `pinch` mm, where a
    whipping holds it. It is drawn as one skin with a step running round it."""
    p = width / (1 + lap)
    lo, hi, e = 1.10 * thick, 2.15 * thick, 0.32 * thick
    prof = [(0.0, lo), (0.12 * p, lo + 0.10 * (hi - lo)), (0.34 * p, lo + 0.36 * (hi - lo)), (0.58 * p, lo + 0.64 * (hi - lo)), (0.80 * p, lo + 0.90 * (hi - lo)), (p - 1.5 * e, hi), (p - 0.55 * e, hi - 0.10 * e), (p - 0.12 * e, hi - 0.5 * e),
            (p - 0.02, hi - 1.35 * e)]
    k = len(prof)
    turns = int(math.ceil((x1 - x0) / p)) + 3
    u = np.array([i * p + q[0] for i in range(turns) for q in prof])
    h = np.array([q[1] for _ in range(turns) for q in prof])
    j = np.arange(n)
    x = x0 - 1.6 * p + u[:, None] + p * j / n                                    # after one turn a row runs on into the row one strap further
    t = 2 * math.pi * j / n
    r = np.random.default_rng(seed).uniform(0, 6, 6)
    a = np.broadcast_to(t, x.shape)
    puff = wrinkle * (np.sin(3 * a + 0.21 * x + r[0]) * np.sin(0.33 * x + r[1]) + 0.7 * np.sin(5 * a - 0.35 * x + r[2])) * (h > lo - 0.01)[:, None]
    V = g.point(x, a, (h[:, None] + puff) * (0.58 + 0.42 * ease(pinch - 1.0, pinch + 3.5, np.minimum(x - x0, x1 - x))))
    m = len(u)
    f = []
    for i in range(m - 1):
        for q in range(n):
            b0, b1 = (i, q + 1) if q + 1 < n else (i + k, 0), (i + 1, q + 1) if q + 1 < n else (i + 1 + k, 0)
            if b1[0] < m:
                f.append((i * n + q, b0[0] * n + b0[1], b1[0] * n + b1[1], (i + 1) * n + q))
    ends = [[q for q in range(n)] + [i * n for i in range(k, 0, -1)]]             # the open ends: a turn and the way back along the seam
    last = m - 1 - k
    ends.append([last * n + q for q in range(n)] + [i * n for i in range(m - 1, last, -1)])
    V = V.reshape(-1, 3)
    mids = [V[q].mean(0) for q in ends]
    V = np.concatenate([V, mids])
    for i, (loop, back) in enumerate(zip(ends, (True, False))):
        c = len(V) - 2 + i
        f += [(c, loop[(q + 1) % len(loop)], loop[q]) if back else (c, loop[q], loop[(q + 1) % len(loop)]) for q in range(len(loop))]
    used = np.unique(np.concatenate([np.array(q) for q in f]))
    new = np.zeros(len(V), int)
    new[used] = np.arange(len(used))
    S.mesh('_' + name, V[used], [tuple(int(new[i]) for i in q) for q in f])
    S(f'{name} = _{name} | intersect(box({x1 - x0:.3f},90,90) | move({(x0 + x1) / 2:.3f},0,0)) | mat("{mat}")')


def sheathed(S, name, g, x0, x1, thick=1.0, risers=(), rise=0.9, seam=0.45, n=44, step_=1.5, mat='leather'):
    """Leather sewn tight over a Grip: cords bound round the wood under it stand out as risers (x of each), and its seam runs along the palm side (towards -z). ribbed() tells hide()
    where the stitches are."""
    x = np.unique(np.r_[np.linspace(x0, x1, int(abs(x1 - x0) / step_) + 1), *[[c - 2.4, c - 1.3, c - 0.6, c, c + 0.6, c + 1.3, c + 2.4] for c in risers]])
    x = x[np.r_[True, np.diff(x) > 0.25]]
    t = g.even(n)
    u = np.arange(n) / n
    h = thick + sum(rise * np.exp(-((x - c) / 1.35) ** 2) for c in risers) * np.ones_like(x)
    h = h * (0.35 + 0.65 * ease(0, 2.2, np.minimum(x - x[0], x[-1] - x)))
    ridge = seam * np.exp(-((u - 0.75) * g.girth / 1.0) ** 2) - 0.25 * np.exp(-((np.abs(u - 0.75) * g.girth - 2.0) / 0.8) ** 2)
    S.skin('_' + name, g.point(x[:, None], t[None], h[:, None] + ridge[None] * ease(0, 3, np.minimum(x - x[0], x[-1] - x))[:, None]))
    S(f'{name} = _{name} | mat("{mat}")')


def fluted(S, name, g, x0, x1, pitch, thick=1.0, deep=0.9, starts=1, n=48, per=9, mat='leather', wide=0.34):
    """A grip with a channel, or several (starts), running round it like a screw, full and round between them: cut in wood, or leather drawn over cord. coil() lays a wire into them."""
    steep = pitch > 0.4 * g.girth                                               # then its lines follow the channels
    x = np.linspace(x0, x1, 40 if steep else max(12, int(abs(x1 - x0) / pitch * starts * per)) + 1)
    u = np.arange(n)[None] / n + (x[:, None] - x0) / pitch * steep
    ph = (starts * ((x[:, None] - x0) / pitch - u)) % 1.0
    d = np.minimum(ph, 1 - ph)                                                  # 0 in the middle of a channel, 0.5 on the swell
    h = thick - deep * np.clip(1 - d / wide, 0, 1) ** 2 * (ease(0, 3.0, np.abs(x - x0)) * ease(0, 3.0, np.abs(x - x1)))[:, None]
    S.skin('_' + name, g.point(x[:, None], np.interp(u % 1.0 * g.girth, g.s, g.t), h))
    S(f'{name} = _{name} | mat("{mat}")')


def coil(g, x0, x1, pitch, out, r=0.55, start=0.0, per=30):
    """A wire laid round a Grip in the channel of fluted(): the same x0 and pitch (for several starts: start = 0, 1/starts, ...), `out` mm off the grip's own surface."""
    u = np.linspace(0, 1, int(abs(x1 - x0) / pitch * per) + 1)
    x = mix(x0, x1, u)
    t = np.interp(((x - x0) / pitch + start) % 1.0 * g.girth, g.s, g.t)
    sink = 0.8 * r * (1 - ease(0, 0.02, np.minimum(u, 1 - u)))
    return Laid(g.point(x, t, out - sink), r)


def roped(S, name, x, half, a, b, strands_=18, deep=0.32, lean=2.2, n=112, at=0.0, power=2.3, mat='steel'):
    """A ring round the end of a grip, filed to look like laid rope: x: its middle, half its length, a and b: half its height and half its width."""
    k = np.array([-1.0, -0.86, -0.62, -0.32, 0, 0.32, 0.62, 0.86, 1.0])
    t = np.arange(n) / n * 2 * math.pi
    q = Grip([(x - half - 1, at, a, b), (x + half + 1, at, a, b)], power)
    h = 0.30 * half * (np.sqrt(np.clip(1.06 - k ** 2, 0, 1)) - 1)[:, None] - deep * (0.5 - 0.5 * np.cos(strands_ * t[None] + lean * k[:, None])) ** 3 * np.sqrt(np.clip(1 - k ** 2, 0, 1))[:, None]
    S.skin('_' + name, q.point((x + half * k)[:, None], np.interp(t / (2 * math.pi) * q.girth, q.s, q.t)[None], h))
    S(f'{name} = _{name} | mat("{mat}")')


RIB = 0.55                                                                      # so much of a wound thread's roundness is form; the rest is paint, or every turn would need charts of its own


def bump(u, at, half, soft):
    """0..1 round a grip: 1 within `half` (in turns) of `at`, gone `soft` further on: what a hoop or a lashing has to climb over."""
    d = np.abs((np.asarray(u) - at + 0.5) % 1.0 - 0.5)
    return 1 - ease(half, half + soft, d)


def hoop(S, name, g, x, half, thick=1.6, over=0.0, gap=-0.15, n=72, seed=1, mat='iron'):
    """An iron band driven or shrunk on to a Grip: its middle, half its width, its thickness; over: mm more per angle (n of them) for what lies under it."""
    r = np.random.default_rng(seed).uniform(0, 6, 3)
    t = g.even(n)
    k = np.array([(-1, gap), (-1, thick * 0.72), (-0.90, thick * 0.93), (-0.72, thick), (0, thick * 1.05), (0.72, thick), (0.90, thick * 0.93), (1, thick * 0.72), (1, gap)])
    lean = 0.35 * np.sin(t + r[0])                                              # driven on by hand, not quite square
    out = k[:, 1:] + over + 0.10 * np.sin(3 * t + r[1])[None] * (k[:, 1:] > 0) + 0.06 * np.sin(5 * t + r[2])[None] * (k[:, 1:] > 0)
    S.ring('_' + name, g.point(x + k[:, :1] * half + lean[None], t[None], out))
    S(f'{name} = _{name} | mat("{mat}")')


def patch(S, name, g, x0, x1, at, half, out=1.8, sink=1.6, tip=9.0, mat='bone'):
    """A plate let into a Grip along it: from x0 to x1, its middle at `at` turns, half its width in mm, standing `out` mm proud; its ends run to a blunt point over `tip` mm."""
    x = np.unique(np.r_[np.linspace(x0, x1, 26), x0 + np.array([0.5, 1.5, 3, 5]), x1 - np.array([0.5, 1.5, 3, 5])])
    w = half * np.sqrt(np.clip(np.minimum(x - x0, x1 - x) / tip, 0.03, 1) * (2 - np.clip(np.minimum(x - x0, x1 - x) / tip, 0.03, 1)))
    k = np.array([-1, -0.97, -0.86, -0.55, 0, 0.55, 0.86, 0.97, 1])
    h = np.array([-0.2, 0.45, 0.80, 0.97, 1.0, 0.97, 0.80, 0.45, -0.2])
    f = lambda q: np.interp((at + q / g.girth) % 1.0 * g.girth, g.s, g.t)
    top = g.point(x[:, None], f(w[:, None] * k), out * h[None] * (0.55 + 0.45 * ease(0, 4, np.minimum(x - x0, x1 - x)))[:, None])
    low = g.point(x[:, None], f(w[:, None] * k[::-1] * 0.96), np.full((1, 9), -sink))
    S.skin('_' + name, np.concatenate([top, low], 1))
    S(f'{name} = _{name} | mat("{mat}")')


def whipping(S, name, g, x0, x1, r=0.6, out=1.9, n=40, per=4, over=0.0, mat='cord'):
    """A thread wound tight round a Grip from x0 to x1, turn beside turn: ribs that run round it as a screw does. out: mm between the grip and the thread's middle.
    over: mm more per angle (n of them). thread() paints it."""
    p = 2.04 * r
    x = np.linspace(x0, x1, max(6, int(round((x1 - x0) / p * per))) + 1)
    t = g.even(n)
    ph = ((x[:, None] - x0) / p - np.arange(n)[None] / n) % 1.0
    h = out + r * (1 - RIB * (1 - np.sqrt(np.clip(1 - (2 * ph - 1) ** 2, 0, 1))) - 0.12)
    h = np.where((x == x[0])[:, None] | (x == x[-1])[:, None], out - 0.1, h)
    S.skin('_' + name, g.point(x[:, None], t[None], h + over))
    S(f'{name} = _{name} | mat("{mat}")')


class Laid:
    """A laid cord along a path in space, for what is not wound: tails, lanyards, knots. solid() adds it to a sheet, paint() draws its three strands."""

    def __init__(self, P, r):
        self.P, self.r = np.asarray(P, float), np.broadcast_to(r, (len(P),)).astype(float)
        self.way = np.r_[0, np.cumsum(np.linalg.norm(np.diff(self.P, axis=0), axis=1))]
        T = unit(np.gradient(self.P, axis=0))
        n, N = np.cross(T[0], (0.31, 0.52, 0.79)), []
        for t in T:                                                             # carried along without twisting
            n = unit(n - t * (n @ t))
            N.append(n)
        self.N, self.B, self.T = np.array(N), np.cross(T, np.array(N)), T

    def _seen(self):
        """A function that gives points (mm) their angle round the cord and how far along it they lie."""
        from scipy.spatial import cKDTree
        tree = cKDTree(self.P)
        def f(p):
            i = tree.query(p)[1]
            q = p - self.P[i]
            return np.arctan2((q * self.B[i]).sum(1), (q * self.N[i]).sum(1)), self.way[i] + (q * self.T[i]).sum(1)
        return f

    def solid(self, S, name, k=12, mat='cord'):
        t = np.arange(k) / k * 2 * math.pi
        S.skin('_' + name, self.P[:, None] + self.r[:, None, None] * (np.cos(t)[None, :, None] * self.N[:, None] + np.sin(t)[None, :, None] * self.B[:, None]))
        S(f'{name} = _{name} | mat("{mat}")')
        return self

    def twisted(self, metal, lay=5.0, count=2):
        """Its look as a twisted wire: `count` wires laid together, the metal that of another painter."""
        seen = self._seen()
        def f(t):
            a, way = seen(t.p)
            s = np.cos(count * a - 2 * math.pi * way / (lay * self.r.mean()))
            c, r, m, h = metal(t)
            return c * (0.50 + 0.50 * np.clip(0.5 + 0.9 * s, 0, 1))[:, None], r + 0.12 * (s < -0.6), m, h + 0.12 * self.r.mean() / 0.5 * np.abs(s) ** 0.7 * np.sign(s)
        return f

    def paint(self, color=(0.30, 0.225, 0.135), wax=0.3, lay=5.0):
        """lay: how many times its radius a strand needs for a third of a turn."""
        seen = self._seen()
        def f(t):
            a, way = seen(t.p)
            return strands(t, np.cos(3 * a - 2 * math.pi * way / (lay * self.r.mean() * 0.42)), color, wax)
        return f


def drape(P, step=0.4, soft=0.7):
    """A path as a cord takes it: evenly spaced points, its corners rounded over about `soft` mm."""
    from scipy.ndimage import gaussian_filter1d
    P = np.asarray(P, float)
    w = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    u = np.linspace(0, w[-1], int(w[-1] / step) + 1)
    q = np.stack([np.interp(u, w, P[:, i]) for i in range(3)], 1)
    return gaussian_filter1d(q, soft / step, axis=0, mode='nearest')


def overhand(at, r, way, up):
    """The path of an overhand knot drawn tight in a cord of radius r: it comes to `at` running along `way`, lies flat across `up`, and goes on along `way` beyond it."""
    w = unit(way)
    u = unit(np.asarray(up, float) - w * (np.asarray(up, float) @ w))
    s = np.cross(u, w)
    t = np.linspace(math.pi / 3 + 0.16, math.pi * 7 / 3 - 0.16, 60)               # a trefoil, cut open in the middle of one lobe
    q = np.stack([np.sin(t) + 2 * np.sin(2 * t), np.cos(t) - 2 * np.cos(2 * t)], 1) * 1.35 * r
    d, e = np.array([-0.5, math.sqrt(0.75)]), np.array([math.sqrt(0.75), 0.5])  # the way it runs through that lobe, and outwards there
    o = -np.tanh(1.2 * np.sin(3 * t)) * 2.04
    k = np.minimum(t - t[0], t[-1] - t) / (math.pi / 6 - 0.16)
    o = np.where(k < 1, np.sign(t[30] - t) * mix(1.12, 1.70, ease(0, 1, k)), o)  # its two ends pass over each other there
    return np.asarray(at, float) + (q @ d)[:, None] * w + (q @ e - 4.05 * r)[:, None] * s + (o * r)[:, None] * u


def drop(S, name, tip, way, long, wide, thick, up=(0, 1, 0), pull=1.5, n=30, k=17, mat='silver', only=False):
    """A tear: its point at `tip`, running along `way` to its round end; `wide` across and `thick` along `up`. Returns point(t, angle, out), t 0 at its point and pi at its end."""
    w = unit(np.asarray(way, float))
    u = unit(np.asarray(up, float) - w * (np.asarray(up, float) @ w))
    b, tip = np.cross(w, u), np.asarray(tip, float)
    peak = np.max(np.sin(np.linspace(0, math.pi, 400)) * np.sin(np.linspace(0, math.pi / 2, 400)) ** pull)

    def point(t, a, out=0.0):
        t, a = np.broadcast_arrays(np.asarray(t, float), np.asarray(a, float))
        r = np.sin(t) * np.sin(t / 2) ** pull / peak
        e = 1e-3
        dr = (np.sin(t + e) * np.sin((t + e) / 2) ** pull / peak - r) / e
        dx = long / 2 * np.sin(t)
        A, B = np.cos(a) * wide / 2, np.sin(a) * thick / 2
        P = tip + w * (long / 2 * (1 - np.cos(t)))[..., None] + r[..., None] * (A[..., None] * b + B[..., None] * u)
        T = w * dx[..., None] + dr[..., None] * (A[..., None] * b + B[..., None] * u)
        Q = -np.sin(a)[..., None] * wide / 2 * b + np.cos(a)[..., None] * thick / 2 * u
        N = unit(np.cross(T, Q))
        N = N * np.sign((N * (P - tip - w * (long / 2 * (1 - np.cos(t)))[..., None])).sum(-1, keepdims=True) + 1e-12)
        return P + N * np.asarray(out)[..., None]
    if not only:
        t = np.r_[0.16, np.linspace(0.30, math.pi - 0.30, k - 4), math.pi - 0.17, math.pi - 0.07]
        S.skin('_' + name, point(t[:, None], np.arange(n)[None] / n * 2 * math.pi))
        S(f'{name} = _{name} | mat("{mat}")')
    return point


class Relief:
    """Raised ornament drawn with strokes on a sheet `long` mm by `round_` mm, as a chaser works it up from the ground; across it closes on itself like the skin of a grip.
    relief(u, v) is its height in mm at u along and v round; soft=True: its broad form only, for a surface that is raised by it and leaves the rest to the paint."""

    def __init__(self, long, round_, res=0.06, blur=0.45):
        self.long, self.round, self.res, self.blur = long, round_, res, blur
        self.a = np.zeros((int(math.ceil(long / res)) + 1, int(round(round_ / res))), np.float32)

    def _lay(self, P, half, high, shape):
        P = np.asarray(P, float).reshape(-1, 2)
        way = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
        k = np.linspace(0, way[-1], max(1, int(way[-1] / (1.6 * self.res))) + 1) if len(P) > 1 else np.zeros(1)
        f = lambda q: np.interp(k / max(way[-1], 1e-9), np.linspace(0, 1, len(np.atleast_1d(q))), np.atleast_1d(q))
        out, (n, m) = np.zeros_like(self.a), self.a.shape
        for x, y, r, h in zip(np.interp(k, way, P[:, 0]), np.interp(k, way, P[:, 1]), f(half), f(high)):
            if r < 0.4 * self.res:
                continue
            i, j = np.arange(max(0, int((x - r) / self.res)), min(n, int((x + r) / self.res) + 2)), np.arange(int((y - r) / self.res) - 1, int((y + r) / self.res) + 2)
            if len(i):
                d = np.hypot((i * self.res - x)[:, None], (j * self.res - y)[None]) / r
                w = np.ix_(i, j % m)
                out[w] = np.maximum(out[w], h * np.clip(1 - d ** 2, 0, 1) ** shape)
        return out

    def stroke(self, P, half, high, shape=0.5):
        """A domed ridge along the path P; half its width and its height: a number, or a few along the way."""
        self.a = np.maximum(self.a, self._lay(P, half, high, shape))
        return self

    def groove(self, P, half, deep):
        self.a = np.maximum(self.a - self._lay(P, half, deep, 1.0), 0)
        return self

    def leaf(self, P, half, high):
        """A leaf along P: pointed at both ends, a vein down its middle."""
        t = np.linspace(0, 1, 15)
        self.stroke(P, half * np.sin(math.pi * t ** 0.75) ** 0.8, high * (0.55 + 0.45 * np.sin(math.pi * t ** 0.8)))
        return self.groove(np.asarray(P, float)[: max(2, int(0.85 * len(P)))], [0.22 * half, 0.05], 0.45 * high)

    def __call__(self, u, v, soft=False):
        if soft and not hasattr(self, 'b'):
            from scipy.ndimage import gaussian_filter
            self.b = gaussian_filter(self.a, self.blur / self.res, mode=('nearest', 'wrap'))
        a = self.b if soft else self.a
        u, v = np.broadcast_arrays(np.asarray(u, float) / self.res, np.asarray(v, float) / self.res)
        i, j = np.floor(u).astype(int), np.floor(v).astype(int)
        p, q, n, m = u - i, v - j, *a.shape
        at = lambda i, j: a[np.clip(i, 0, n - 1), j % m]
        h = (1 - p) * ((1 - q) * at(i, j) + q * at(i, j + 1)) + p * ((1 - q) * at(i + 1, j) + q * at(i + 1, j + 1))
        return np.where((u < 0) | (u > n - 1), 0, h)


# ------------------------------------------------------------------ paint

def strands(t, s, color, wax=0.3, fluff=0.4):
    """Laid thread: s, the cosine of the way across its strands; wax: dark with it and smooth."""
    from hard import lerp, step
    fuzz = t.noise(0.35, 3, 1)
    c = np.asarray(color, np.float32) * (0.62 + 0.30 * (0.5 + 0.5 * s) + 0.35 * t.noise(6, 4, 2))[:, None]
    c = lerp(c, np.asarray(color) * 0.24, np.clip(0.8 * step(-0.40, -0.95, s) + 0.6 * t.hollow, 0, 0.92))
    c = lerp(c, np.asarray(color) * 1.7, fluff * step(0.62, 0.78, fuzz) * (0.4 + 0.6 * t.ridge))
    c = lerp(c, (0.022, 0.018, 0.015), 0.8 * wax * (0.6 + 0.6 * t.noise(9, 3, 3)))
    return c, 0.88 - 0.42 * wax + 0.12 * (fuzz - 0.5), np.zeros(len(t), np.float32), 0.15 * s + 0.05 * (fuzz - 0.5)


def thread(g, x0, r=0.6, lay=1.5, color=(0.30, 0.225, 0.135), wax=0.3):
    """The painter of a whipping() round the Grip g that began at x0: its strands, about `lay` mm long, run on from turn to turn."""
    many = max(3, round(g.girth / lay))
    def f(t):
        u = g.turn(t.p)
        across = ((t.p[:, 0] - x0) / (2.04 * r) - u) % 1.0
        c, rough, m, h = strands(t, np.cos(2 * math.pi * (u * many + 0.85 * across)), color, wax)
        deep = 1 - np.sqrt(np.clip(1 - (2 * across - 1) ** 2, 0, 1))
        return c * (1 - 0.62 * deep ** 1.5)[:, None], rough, m, h * (1 - 0.6 * deep) - (1 - RIB) * r * deep
    return f


def touched(t, spots, seed=61):
    """0..1 where a hand or a sheath keeps rubbing: spots: ((x, y, z), radius) in mm, fading out."""
    from hard import step
    out = np.zeros(len(t), np.float32)
    for at, r in spots:
        d = np.linalg.norm(t.p - np.asarray(at, np.float32), axis=1) / r
        out = np.maximum(out, step(1.25, 0.10, d + 0.4 * (t.noise(r * 0.45, 4, seed) - 0.5)))
    return out


def straightened(t, b):
    """The texels of a blade in its own coordinates (mm along it, across its thickness, away from its middle line), so that what is painted along it follows its curve and runs
    on from piece to piece; with them the way from back to edge (0..1), mm to the edge and mm to the back."""
    from hard import Texels
    x, q, d = b.where(t.p)
    u = Texels.__new__(Texels)
    u.__dict__.update(t.__dict__)
    _, _, lo, hi, _ = b.lines(np.clip(x, b.start, b.L))
    side = np.where(t.p[:, 1] < 0, -1, 1).astype(np.float32)
    u.p = np.stack([x, 40 * side, hi - d], 1).astype(np.float32)                 # laid flat: a grinder's mark runs on over the slope of the wedge
    u.n = np.stack([0 * side, side, 0 * side], 1)
    return u, x, q, d, np.maximum(hi - d - lo, 0)


def ground(b, tint=(0.50, 0.50, 0.495), rough=0.34, lay=82.0, grain=1.0, patina=0.35, warm=0.5, pits=0.25, tide=0.3, hone=1.3, double=False, stone=25.0, scuffs=60, rubbed=60, damp=0.5,
           bare=None, worn=0.0, over=None):
    """The painter of a blade that was ground, honed and used.
    lay: the way of the grinder's marks, degrees off the blade's length, and grain, how plain they are; patina 0..1 and its warmth: clouds from blue-grey to brown with ragged
    shores, which stop where the stone keeps the metal bright; tide: rims left by drops that dried; pits: rust that ate in, in company; hone: mm of bright bevel at the edge
    (double: at the back too), its stone marks `stone` degrees off square; scuffs: whetstone scratches beside it; rubbed: a sheath's scratches along it; damp: darker towards
    the hilt; bare: the colour of the metal under it, where tint is that of a dark skin (oil-blacked steel), and worn 0..1: how far that skin is gone from the ridges. over(u, x, q, d, o, c, r, m, h): the last word (u: straightened texels, o: mm to the back)."""
    import hard as H
    import jit
    way = (math.cos(math.radians(lay)), 0, math.sin(math.radians(lay)))
    L = (1, 0, 0)
    dark = bare is not None
    fresh = np.asarray(bare if dark else np.asarray(tint) * 1.24, np.float32)
    def f(t):
        u, x, q, d, o = straightened(t, b)
        near = np.minimum(d, o) if double else d
        ridge = b.ridged(x, q, t.p[:, 1], max(0.22, 1.3 * t.mm)) if hasattr(b, 'ridged') else t.ridge
        fine = max(0.14, 2.3 * t.mm)                                             # a mark thinner than two texels turns into dots
        g1, g2, g3 = u.noise(fine, 1, 1, (way, 60)), u.noise(max(0.45, 1.5 * fine), 2, 2, (way, 40)), u.noise(1.6, 2, 3, (way, 25))
        c = np.asarray(tint, np.float32) * (0.92 + 0.045 * g1 * grain + 0.045 * g2 * grain + 0.10 * u.noise(34, 3, 4))[:, None]
        r = rough + grain * (0.080 * (g1 - 0.5) + 0.080 * (g2 - 0.5) + 0.05 * (g3 - 0.5)) + 0.07 * (u.noise(7, 4, 5) - 0.5)
        h = grain * (0.0028 * (g1 - 0.5) + 0.0034 * (g2 - 0.5) + 0.006 * (g3 - 0.5))
        keep = H.step(0.8 * hone, 5.0 * hone, near + 3.4 * (u.noise(14, 4, 7) - 0.5))      # the stone keeps the edge clean
        # patina: broad stains, each with a ragged shore, and freckles between them
        broad = 0.58 * u.noise(26, 6, 6, (L, 1.5), 0.55) + 0.42 * u.noise(6.5, 5, 8, (L, 1.3), 0.6)
        m = 0.45 * H.step(0.47, 0.58, broad) + 0.50 * H.step(0.38, 0.66, broad) + 0.30 * H.step(0.60, 0.68, u.noise(1.5, 3, 9)) * H.step(0.44, 0.52, broad)
        m = np.clip(patina * 1.25 * m * (0.12 + 0.88 * keep) + 0.55 * damp * H.step(62, 2, x) * (0.25 + 1.1 * u.noise(5, 5, 10)) + 0.45 * t.hollow + 0.25 * t.hollow2 - 0.55 * ridge, 0, 1)
        old = H.lerp((0.118, 0.128, 0.144), (0.112, 0.080, 0.056), np.clip(warm + 2.0 * (u.noise(12, 4, 11) - 0.5), 0, 1))
        c = H.lerp(c, old * (0.55 if dark else 1.0), (0.45 if dark else 0.78) * m)
        r = r + 0.16 * m
        if worn:
            w = np.clip(1.15 * worn * ridge * (0.35 + 0.85 * u.noise(9, 4, 21)), 0, 1)
            c, r = H.lerp(c, fresh * 0.72, w), r - 0.10 * w
        ring, wet = u.noise(10, 4, 12), H.step(0.50, 0.62, u.noise(30, 3, 13)) * tide * keep
        rim = np.exp(-((ring - 0.57) / 0.008) ** 2) * wet
        c = c * (1 - 0.45 * rim - 0.14 * H.step(0.57, 0.59, ring) * wet)[:, None]
        # rust that ate in: grains of every size close together, a brown breath round them
        where = H.step(0.58, 0.72, 0.62 * u.noise(15, 3, 14) + 0.38 * u.noise(4, 4, 15) + 0.08 * H.step(70, 0, x) + (0 if double else 0.05) * H.step(7, 0, o)) * keep * pits * 1.6
        a, _, i = jit.worley((u.p + 3.3).astype(np.float32), np.full(3, 1 / 0.85, np.float32), 1.0, 41)
        eat = H.step(0.46, 0.16, a / (0.30 + 1.0 * i ** 4)) * H.step(0.35, 0.8, i) * H.step(0.15, 0.7, where)
        c = H.lerp(H.lerp(c, (0.105, 0.060, 0.036), np.clip(0.60 * where, 0, 0.7)), (0.026, 0.016, 0.011), 0.90 * eat)
        r = r + 0.16 * np.clip(where, 0, 1) + 0.25 * eat
        h = h - 0.035 * eat - 0.006 * where * u.noise(0.5, 3, 16)
        s = u.scratches(rubbed, 60, 0.045, L, 0.035, 17) if rubbed else 0 * r
        z = u.scratches(scuffs, 9, 0.045, (math.sin(math.radians(stone + 12)), 0, math.cos(math.radians(stone + 12))), 0.12, 18) * H.step(9 * hone, 2 * hone, near) if scuffs else 0 * r
        s = np.maximum(s, z)
        c = H.lerp(c, fresh * 0.95, (0.38 if dark else 0.45) * s)
        r, h = r + 0.08 * s, h - 0.007 * s
        # the honed bevel, stone marks across it
        band = H.step(hone * 1.10, hone * 0.90, near + 0.16 * hone * (u.noise(20, 3, 19) - 0.5)) * H.step(4, 12, x)
        k = u.noise(1.15 * fine, 1, 20, ((math.sin(math.radians(stone)), 0, math.cos(math.radians(stone))), 40))
        c = H.lerp(c, fresh * (0.97 + 0.06 * k)[:, None], 0.92 * band)
        r = r + band * (0.27 + 0.07 * (k - 0.5) - r) * 0.85
        h = h * (1 - 0.7 * band) - 0.0018 * band * (k - 0.5)
        for p, deep, half, _ in getattr(b, 'nicks', ()):                        # knocked places are bright inside and bruised round
            w = np.hypot((x - p) / (half * 1.4), d / (deep * 2.4 + 0.5))
            c, r = H.lerp(c, fresh, 0.8 * H.step(1.0, 0.5, w)), r + 0.12 * H.step(1.6, 0.8, w)
        out = [c, r, np.clip(1 - 0.65 * eat - 0.30 * where - 0.10 * m, 0, 1), h]
        return tuple(over(u, x, q, d, o, *out)) if over else tuple(out)
    return f


def iron(bright=(0.31, 0.305, 0.297), scale=(0.046, 0.041, 0.037), wear=0.6, open_=0.5, rough=0.50, dents=(9.0, 0.05), marks=None, spots=(), rust=0.15):
    """Forged iron left black from the fire and oiled: bright on the ridges, where hands, cloth and leather have rubbed it, a breath of rust in the corners. open_: how far the
    open faces have gone grey, softly; dents: (mm, depth) of the hammer's dishes; marks: the direction in which it was filed; spots: see touched()."""
    import hard as H
    import jit
    def f(t):
        rub = np.clip(wear * (1.25 * t.ridge * (0.55 + 0.7 * t.noise(6, 3, 1)) + 0.45 * t.ridge2) + 0.60 * touched(t, spots) - 0.5 * t.hollow, 0, 1)
        grey = np.clip(open_ * (0.15 + 0.85 * H.step(0.28, 0.78, 0.6 * t.noise(16, 4, 2) + 0.4 * t.noise(4, 4, 10))) - 0.6 * t.hollow - 0.4 * t.hollow2, 0, 1)
        c = np.asarray(scale, np.float32) * (0.80 + 0.40 * t.noise(3.5, 5, 3))[:, None]
        c = H.lerp(H.lerp(c, np.asarray(bright, np.float32) * 0.45, 0.8 * grey), np.asarray(bright, np.float32) * (0.90 + 0.20 * t.noise(5, 4, 4))[:, None], rub)
        brown = rust * H.step(0.40, 0.80, t.noise(6, 5, 5)) * (0.35 + t.hollow + t.hollow2) * (1 - rub)
        c = H.lerp(c, (0.120, 0.053, 0.027), np.clip(1.4 * brown, 0, 0.85))
        r = rough + 0.10 - 0.05 * grey - 0.20 * rub + 0.12 * (t.noise(1.2, 4, 6) - 0.5) + 0.2 * brown
        a = jit.worley((t.p + 2.2).astype(np.float32), np.full(3, 1 / dents[0], np.float32), 0.9, 43)[0]
        h = dents[1] * a ** 2 + 0.010 * (t.noise(0.6, 3, 7) - 0.5) * (1 - 0.6 * rub)
        if marks is not None:
            k = t.noise(max(0.22, 2.3 * t.mm), 1, 8, (marks, 30))
            h, r = h + 0.006 * (k - 0.5), r + 0.06 * (k - 0.5)
        s = t.scratches(22, 7, 0.045, None, 1, 9)
        c = H.lerp(c, np.asarray(bright) * 1.1, 0.30 * s)
        return c, r, np.clip(0.80 + 0.2 * np.maximum(rub, grey) - 0.7 * brown, 0, 1), h - 0.008 * s
    return f


def white(tint=(0.52, 0.515, 0.505), rough=0.30, patina=0.35, warm=0.4, pits=0.1, marks=None, dents=(12.0, 0.012), spots=()):
    """Steel in the white: filed, polished and wiped with oil ever since. It greys where nothing touches it and stays bright on every ridge. marks: the direction it was filed in;
    spots: see touched()."""
    import hard as H
    import jit
    def f(t):
        broad = 0.6 * t.noise(11, 5, 1) + 0.4 * t.noise(2.6, 4, 2)
        hand = touched(t, spots)
        m = np.clip(patina * (0.8 * H.step(0.34, 0.72, broad) + 0.25 * H.step(0.58, 0.72, t.noise(1.3, 3, 3))) * (1 - hand) + 0.75 * t.hollow + 0.5 * t.hollow2 - 0.7 * t.ridge - 0.3 * t.ridge2, 0, 1)
        old = H.lerp((0.120, 0.128, 0.140), (0.105, 0.078, 0.056), np.clip(warm + 2.0 * (t.noise(9, 4, 4) - 0.5), 0, 1))
        c = H.lerp(np.asarray(tint, np.float32) * (0.90 + 0.20 * t.noise(8, 3, 5))[:, None], old, 0.80 * m)
        r = rough + 0.20 * m + 0.10 * (t.noise(1.5, 4, 6) - 0.5) - 0.05 * hand
        h = dents[1] * jit.worley((t.p + 2.2).astype(np.float32), np.full(3, 1 / dents[0], np.float32), 0.9, 43)[0] ** 2
        if marks is not None:
            k = t.noise(max(0.15, 2.3 * t.mm), 1, 8, (marks, 40))
            r, h = r + 0.09 * (k - 0.5), h + 0.004 * (k - 0.5)
        eat = H.step(0.30, 0.12, t.spots(1.1, 9) + 0.2 * (t.noise(0.4, 2, 10) - 0.5)) * H.step(0.60, 0.72, t.noise(8, 3, 11)) * (1 - hand) * min(1.0, 3 * pits)
        c, r = H.lerp(c, (0.035, 0.020, 0.013), 0.9 * eat), r + 0.25 * eat
        s = t.scratches(26, 8, 0.045, None, 1, 12)
        return H.lerp(c, np.asarray(tint) * 1.15, 0.4 * s), r + 0.07 * s, np.clip(1 - 0.6 * eat - 0.12 * m, 0, 1), h - 0.030 * eat - 0.006 * s
    return f


def hide(color=(0.036, 0.0185, 0.0105), raw=(0.24, 0.130, 0.064), wear=0.5, gloss=0.5, grain=0.75, spots=(), seam=None):
    """Leather that was wound wet and has been held ever since: pebbled where it was let be, smooth and dark where the palm lies, pale along its cut edges.
    seam: (Grip, colour of the thread, mm to a stitch): the seam of sheathed()."""
    import hard as H
    import jit
    def f(t):
        a, b, i = jit.worley((t.p + 0.35 * np.stack([t.noise(1.2, 2, 20 + k) for k in range(3)], 1)).astype(np.float32), np.full(3, 1 / grain, np.float32), 1.0, 47)
        peb = H.step(0.03, 0.34, b - a)
        hand = np.clip(touched(t, spots) + 0.35 * H.step(0.45, 0.70, t.noise(14, 3, 1)), 0, 1)
        c = np.asarray(color, np.float32) * (0.66 + 0.40 * t.noise(8, 4, 2) + 0.36 * t.noise(1.6, 3, 3) + 0.10 * (i - 0.5))[:, None]
        c = c * (0.55 + 0.45 * np.maximum(peb, 0.75 * hand))[:, None]
        rub = np.clip(wear * (1.25 * t.ridge + 0.40 * t.ridge2) * H.step(0.28, 0.58, t.noise(2.8, 4, 4) + 0.10 * hand), 0, 1)
        c = H.lerp(c, raw, 0.80 * rub)
        crack = t.net(3.2, 0.10, 5, None, 0.6) * H.step(0.52, 0.70, t.noise(9, 3, 6)) * (1 - 0.5 * hand)
        c = c * (1 - 0.45 * crack)[:, None]
        sweat = np.clip(0.5 * t.hollow2 + 0.45 * H.step(0.50, 0.75, t.noise(19, 3, 7)), 0, 1)
        c = c * (1 - 0.40 * sweat)[:, None]
        r = 0.66 - 0.30 * gloss * hand - 0.08 * gloss + 0.10 * (t.noise(1.1, 3, 8) - 0.5) + 0.10 * rub + 0.08 * (1 - peb)
        h = 0.050 * peb * (1 - 0.75 * hand) - 0.05 * crack + 0.05 * (t.noise(3.5, 3, 9) - 0.5)
        if seam:
            g, silk, pitch = seam
            a = (g.turn(t.p) - 0.75) * g.girth                                  # mm from the seam, and slanting stitches over it
            k = (t.p[:, 0] + 0.45 * a) / pitch % 1.0
            on = H.step(1.75, 1.45, np.abs(a)) * H.step(0.10, 0.24, k) * H.step(0.90, 0.76, k)
            twist = 0.5 + 0.5 * np.cos(2 * math.pi * (a / 0.55 + k * 1.3))
            c = c * (1 - 0.55 * H.step(2.3, 1.7, np.abs(a)) * (1 - on))[:, None]
            c = H.lerp(c, np.asarray(silk, np.float32) * (0.55 + 0.6 * twist)[:, None] * (0.7 + 0.6 * t.noise(4, 3, 10))[:, None], 0.95 * on)
            r, h = H.lerp(r[:, None], 0.72, on)[:, 0], h * (1 - on) + on * (0.13 + 0.04 * twist) - 0.05 * H.step(2.3, 1.9, np.abs(a)) * (1 - on)
        return c, r, np.zeros(len(t), np.float32), h
    return f


def outside(o, p):
    """mm from points p (n, 2) to a closed outline, negative inside it."""
    a, b = o, np.roll(o, -1, 0)
    best, inside = np.full(len(p), 1e9), np.zeros(len(p), bool)
    for q, r in zip(a, b):
        d, k = r - q, p - q
        w = np.clip((k @ d) / (d @ d), 0, 1)
        best = np.minimum(best, ((k - w[:, None] * d) ** 2).sum(1))
        inside ^= ((q[1] > p[:, 1]) != (r[1] > p[:, 1])) & (p[:, 0] < (r[0] - q[0]) * (p[:, 1] - q[1]) / (r[1] - q[1] + 1e-12) + q[0])
    return np.sqrt(best) * np.where(inside, -1, 1)


def along_path(P, p):
    """mm from points p (n, 2) to an open line, and how far along it (0..1) the nearest place is."""
    best, at, n = np.full(len(p), 1e9), np.zeros(len(p)), len(P) - 1
    for i, (q, r) in enumerate(zip(P[:-1], P[1:])):
        d, k = r - q, p - q
        w = np.clip((k @ d) / (d @ d), 0, 1)
        m = np.sqrt(((k - w[:, None] * d) ** 2).sum(1))
        at, best = np.where(m < best, (i + w) / n, at), np.minimum(best, m)
    return best, at


BELL = dict(clean=(0.52, 0.340, 0.165), skin=(0.205, 0.120, 0.058), old=(0.088, 0.050, 0.0265), green=(0.105, 0.158, 0.118))


def bell(wear=0.6, green=0.6, spots=()):
    """Old bell metal: a brown skin, nearly black where nobody touches it, pale gold on every ridge a hand or a cloth reaches, dull green where the wet stood."""
    import hard as H
    def f(t):
        cloud = 0.55 * t.noise(55, 4, 1) + 0.45 * t.noise(14, 6, 2, None, 0.62)
        c = H.lerp(BELL['skin'], BELL['old'], np.clip(0.5 + 1.5 * (cloud - 0.5) + 0.75 * t.hollow + 0.45 * t.hollow2, 0, 1)) * (0.80 + 0.26 * t.noise(3.0, 4, 3) + 0.14 * t.noise(0.8, 2, 13))[:, None]
        rub = np.clip(wear * 1.1 * t.ridge * (0.55 + 0.75 * H.step(0.30, 0.66, t.noise(9, 4, 4))) + 0.8 * touched(t, spots), 0, 1)
        c = H.lerp(c, np.asarray(BELL['clean']) * 0.80, rub)
        g = green * H.step(0.48, 0.66, t.noise(6, 5, 5)) * np.clip(1.2 * t.hollow + 0.8 * t.hollow2 - 0.05, 0, 1)
        c = H.lerp(c, np.asarray(BELL['green'], np.float32) * (0.7 + 0.6 * t.noise(1.4, 3, 6))[:, None], 0.85 * g)
        pit = H.step(0.24, 0.10, t.spots(2.6, 7)) * H.step(0.56, 0.68, t.noise(16, 3, 8))
        c = c * (1 - 0.40 * pit)[:, None]
        s = t.scratches(30, 16, 0.08, None, 1, 9)
        c = H.lerp(c, np.asarray(BELL['clean']) * 0.7, 0.45 * s)
        r = 0.50 + 0.10 * (cloud - 0.5) - 0.12 * rub + 0.30 * g + 0.12 * (t.noise(1.6, 4, 10) - 0.5) + 0.1 * pit
        return c, r, np.clip(0.86 + 0.14 * rub - 0.75 * g, 0, 1), 0.05 * (t.noise(4.5, 4, 11) - 0.5) + 0.018 * (t.noise(0.9, 2, 12) - 0.5) - 0.10 * pit - 0.012 * s
    return f


def arcade(x, y, r=15.6):
    """The frieze of an old bell, 0..1 high: round arches that cross each other (feet on y = 0, one every r mm, r mm high), a drop in every opening, a ball on every foot."""
    k = np.floor(x / r)
    d = np.min([np.abs(np.hypot(x - (k + i) * r, y) - r + 1.0) for i in (-1, 0, 1, 2)], 0)
    d = np.where(y > -0.5, d, 9)
    u = (x / r - k - 0.5) * r
    drop = np.hypot(u, (y - 6.0) / 2.2 * (1 + 0.10 * (y - 6.0))) - 1.35
    foot = np.hypot((x / r + 0.5) % 1.0 * r - r / 2, y - 0.6) - 1.9
    top = np.hypot(u, y - 17.2) - 1.3
    d = np.minimum(np.minimum(d - 0.95, drop), np.minimum(foot, top))
    return np.sqrt(np.clip(0.25 - d, 0, 1.0))


def argent(wear=0.6, black=0.7, tarnish=0.45, spots=(), relief=None, at=None, raised=False, rough=0.24, scratch=30):
    """Old silver that is in use: soft white where a hand and a cloth pass, a little yellow in the open, black in corners and in the ground of an ornament.
    relief: a Relief on it, at(t) -> where its texels lie on that sheet (u, v in mm); raised: the form has the ornament's broad shape already."""
    import hard as H
    import jit
    clean, warm, soot = (0.80, 0.78, 0.735), (0.56, 0.49, 0.375), (0.026, 0.0225, 0.0210)
    def f(t):
        hand = touched(t, spots)
        tone = np.clip(tarnish * (0.4 + 1.6 * H.step(0.25, 0.80, 0.6 * t.noise(10, 5, 1) + 0.4 * t.noise(2.5, 4, 2))) * (1 - 0.6 * hand), 0, 1)
        deep = np.clip(black * (1.1 * t.hollow + 0.8 * t.hollow2) - 0.5 * wear * t.ridge, 0, 1)
        h = np.zeros(len(t))
        if relief is not None:
            u, v = at(t)
            full = relief(u, v)
            top = max(relief.a.max(), 1e-3)
            k = full / top
            on = (u > 0) & (u < relief.long)
            soft = 0.35 + 0.65 * (1 - 0.8 * hand)                              # rubbed by the palm for years the chasing loses its crispness
            h = (full - relief(u, v, True) if raised else full) * soft
            low = on * H.step(0.34, 0.03, k + 0.18 * hand)
            punch = H.step(0.42, 0.16, jit.worley((t.p + 1.7).astype(np.float32), np.full(3, 1 / max(0.62, 4.2 * t.mm), np.float32), 0.7, 51)[0])
            h = h - 0.050 * punch * low * (1 - hand)
            deep = np.maximum(deep * (1 - 0.7 * on), np.clip(black * 1.25 * low * (0.80 + 0.35 * punch) * (1 - 0.45 * hand), 0, 0.96))
        c = H.lerp(H.lerp(np.asarray(clean, np.float32)[None], warm, 0.75 * tone), soot, deep) * (0.93 + 0.14 * t.noise(3, 3, 3))[:, None]
        s = t.scratches(scratch, 7, 0.04, None, 1, 4) if scratch else 0 * h
        r = rough + 0.15 * tone + 0.30 * deep + 0.08 * (t.noise(1.3, 3, 5) - 0.5) + 0.06 * s - 0.03 * hand
        return c, r, np.clip(1 - 0.50 * deep, 0, 1), h + 0.006 * (t.noise(4, 3, 6) - 0.5) - 0.005 * s
    return f


def jet_black():
    """Jet: fossil wood cut and polished, black through and through, soft enough to have taken fine scratches."""
    import hard as H
    def f(t):
        s = t.scratches(40, 5, 0.035, None, 1, 1)
        dust = np.clip(0.9 * t.hollow + 0.4 * t.hollow2, 0, 1) * H.step(0.35, 0.7, t.noise(2.5, 3, 2))
        c = H.lerp(np.asarray((0.0105, 0.0100, 0.0105), np.float32)[None] * (0.8 + 0.4 * t.noise(5, 3, 3))[:, None], (0.075, 0.066, 0.055), 0.5 * dust)
        return c, 0.13 + 0.05 * t.noise(3, 3, 4) + 0.12 * s + 0.4 * dust, np.zeros(len(t), np.float32), -0.004 * s
    return f


# ------------------------------------------------------------------ the dagger

def dagger(preview=None, view='front', keep=None):
    """A working dagger, one of the pair Mira Blackthorn wears: 40 cm of double-edged blade with a diamond section, a small iron cross, a leather grip whose ends are
    whipped with waxed bow thread."""
    S = M.Solids('dagger')
    keen = 0.16

    def cut(x, w, t, s):
        f = ease(17, 60, x)                                                     # the flat of the ricasso runs out into the middle ridge
        flat = mix(0.27, 0.0, f ** 0.8) + 0.16 / w
        g = ease(17.0, 23.0, x)                                                 # where the edges begin
        rim = mix(1.75, keen / 2, g)
        hone = mix(1.2, np.minimum(1.35, 0.16 * w), g)
        shy = mix(1.95, 0.44 * np.clip(w / 24, 0.25, 1), g)
        return [(0 * x, rim), (hone / w, shy), (0.5 - flat, t), (0.5 + flat, t), (1 - hone / w, shy), (0 * x + 1, rim)]

    half = curve([(-8, 13.0, 'c'), (0, 13.0, 'c'), (16.5, 13.0), (18.5, 12.8), (21.5, 14.2), (25, 15.6), (32, 16.2), (60, 16.1), (130, 15.4), (210, 14.2), (280, 12.6), (325, 10.9), (358, 8.6), (382, 5.5),
                  (394, 2.6), (400, 0.18, 'c')], 8)
    hollow = lambda x: 0.34 * ease(24, 70, x) * (1 - ease(330, 392, x))
    b = Drawn(400, half + [0, 0.12], half, [(-8, 6.7), (0, 6.7), (120, 6.0), (260, 5.0), (350, 4.3), (384, 3.5), (395, 2.1), (400, 0.5)], cut, [(1, 0), (7, hollow), (1, 0), (7, hollow), (1, 0)],
              mid=[(-8, 0), (0, 0), (180, 0.3), (400, 0)], at=np.r_[np.linspace(15, 34, 14), np.linspace(34, 66, 9)], parts=(148, 272),
              nicks=((96, 0.5, 1.5, 0.4), (131, 0.85, 1.9, -0.5), (137.5, 0.35, 1.0, 0.2), (212, 0.45, 1.3, 0.3)))
    b.solid(S)
    # the cross: a small forged bar, its arms drawn down and swelling again into blunt ends, a trace of droop towards the point
    z = np.unique(np.round(np.r_[np.linspace(-45, 45, 61), [-36.6, -36.0, -35.4, 35.4, 36.0, 36.6, -44.6, 44.6]], 3))
    r = np.abs(z)
    x = -6.2 + 2.6 * (r / 45) ** 2.4 + 0.22 * np.sin(z / 9)
    notch = 0.55 * np.clip(1 - np.abs(r - 36.0) / 0.7, 0, 1)                      # one stroke of a three-square file before each end
    a = line([(0, 6.2), (8, 6.1), (12, 5.0), (17, 3.8), (28, 3.2), (35, 3.4), (37, 3.7), (41, 4.4), (43.6, 4.1), (45, 2.9)])(r) - notch
    w = line([(0, 9.0), (8, 8.8), (12, 7.0), (17, 4.8), (28, 3.7), (35, 3.8), (37, 4.1), (41, 4.8), (43.6, 4.5), (45, 3.2)])(r) - notch
    limb(S, 'cross', np.stack([x, 0 * z, z], 1), a, w, np.minimum(a, w) * 0.42, 0.28, wobble=0.09, seed=4, mat='iron', more=' | cut(box(9,7.3,27.2) | move(1.7,0,0))')
    # wood under a leather strap, the strap's ends held by whippings of waxed thread
    g = Grip([(-12.0, 0, 11.0, 8.4), (-30, 0.3, 11.9, 9.0), (-56, 0.7, 12.9, 9.7), (-84, 0.2, 11.8, 9.0), (-101, 0, 11.6, 8.8), (-112.0, 0, 12.0, 9.0)], 2.25)
    lapped(S, 'strap', g, -111.0, -12.6, 14.6, 1.3)
    whipping(S, 'whip_front', g, -20.8, -12.1, 0.60, 1.75)
    whipping(S, 'whip_back', g, -111.9, -103.2, 0.60, 1.75)
    # the pommel: an iron pear filed to eight flats, the tang peened over it
    p = curve([(-111.8, 9.6), (-113.4, 11.4), (-115.0, 11.7), (-117.0, 10.7), (-120.4, 11.5), (-125, 13.5), (-129, 14.1), (-133, 12.9), (-136.6, 9.6), (-138.6, 6.2)], 5)
    y = p[:, 1] * np.interp(p[:, 0], [-138.6, -129, -112], [0.86, 0.79, 0.84])
    limb(S, 'pommel', np.stack([p[:, 0], 0 * y, 0 * y], 1), p[:, 1], y, np.minimum(p[:, 1], y) * 0.56, 0.30, up=(0, 0, 1), wobble=0.07, seed=9, mat='iron')
    peen(S, 'tang', -138.2, 4.3, 2.5, seed=3, mat='iron')
    return finished(S.build(preview=preview, view=view, keep=keep), b, whip_front=66, whip_back=66), b, g


def recipe_dagger():
    parts, b, g = dagger()
    grip = [((-34, -11, 6), 17), ((-60, 11, -4), 24), ((-70, -11, 0), 20)]
    return dict(parts=parts, looks={'blade': ground(b, patina=.55, warm=.45, pits=.22, hone=1.35, double=True), 'iron': iron(marks=(0, 0, 1), spots=[((-6, -9, 0), 9), ((-128, 0, 14), 10)]),
                                    'strap': hide(spots=grip), 'whip_front': thread(g, -20.8), 'whip_back': thread(g, -111.9)},
                grip=(-60, 0.5), density={'blade': b.spread()},
                close=[dict(turn=(20, 0, 14), at=(-62, 0, 0), span=190, label='Griff'), dict(turn=(10, 0, 0), at=(70, 0, 0), span=190, label='Fehlschärfe und Schneide'), dict(turn=(10, 0, 0), at=(340, 0, 0), span=150, label='Ort')])


# ------------------------------------------------------------------ the throwing knife

DARK = dict(tint=(0.060, 0.058, 0.057), bare=(0.56, 0.555, 0.545), rough=0.50, patina=0.30, warm=0.75, pits=0.06, tide=0.0, damp=0.1)      # steel blacked in hot oil: Kira Blackthorn's


def throwing_knife(preview=None, view='front', keep=None):
    """One of the four on Kira Blackthorn's belt: a single piece of steel with a leaf-shaped point, a flat drilled handle and a waxed cord wound round it."""
    S = M.Solids('throwing')

    def cut(x, w, t, s):
        f = ease(-1, 42, x)                                                     # the flat of the handle narrows into the ridge of the leaf
        g = ease(-1.0, 7.0, x)
        cham = mix(1.0, np.minimum(1.0, 0.17 * w), g)
        flat = mix(0.5 - (cham + 0.5) / w, 0.14 / w, f ** 0.75)
        return [(0 * x, mix(np.minimum(1.45, 0.6 * t), 0.07, g)), (cham / w, mix(t - 0.02, np.minimum(0.40, 0.5 * t), g)), (0.5 - flat, t), (0.5 + flat, t), (1 - cham / w, mix(t - 0.02, np.minimum(0.40, 0.5 * t), g)),
                (0 * x + 1, mix(np.minimum(1.45, 0.6 * t), 0.07, g))]

    half = curve([(-112, 4.6, 'c'), (-111.2, 6.6), (-109.0, 8.6), (-105.5, 9.9), (-101, 10.2), (-95, 9.3), (-87, 7.9), (-77, 7.2), (-60, 7.3), (-42, 7.9), (-24, 7.7), (-9, 7.1), (-3.0, 7.0), (-1.4, 7.1),
                  (0.4, 8.3), (3, 9.0), (10, 9.4), (24, 10.9), (42, 13.3), (60, 14.7), (74, 14.4), (92, 12.0), (110, 8.0), (122, 4.2), (129.4, 1.4), (132, 0.16, 'c')], 7)
    hollow = lambda x: 0.30 * ease(12, 46, x) * (1 - ease(96, 128, x))
    b = Drawn(132, half + [0, 0.10], half, [(-112, 3.9), (-104, 4.6), (-60, 4.8), (0, 4.8), (40, 4.6), (90, 3.7), (118, 2.6), (128, 1.5), (132, 0.45)], cut, [(1, 0), (6, hollow), (1, 0), (6, hollow), (1, 0)],
              mid=[(-112, 0.2), (-50, 0), (30, 0.15), (132, 0)], start=-112, stations=58, at=np.r_[-112 + 36 * np.linspace(0, 1, 34) ** 1.7, np.linspace(-6, 9, 16), np.linspace(9, 44, 12)], tip=34, parts=(-60, 61),
              nicks=((88, 0.40, 1.2, 0.3), (117.5, 0.45, 1.1, -0.3), (124.5, 0.25, 0.9, 0.0)))
    hole = ' | cut(cyl(3.6, 12, segs=48) | rot(90,0,0) | move(-101,0,0))' + ''.join(f' | cut(revolve([(0,-2),(3.55,-2),(3.55,0),(4.75,1.2),(4.75,3),(0,3)], segs=48) | rot({90 * k},0,0) | move(-101,{-k * 1.55},0))' for k in (1, -1))
    b.solid(S, more=hole)
    g = Grip([(-76.5, 0.1, 7.15, 2.35), (-60, 0, 7.3, 2.35), (-42, 0, 7.9, 2.35), (-24, 0, 7.7, 2.35), (-3.0, 0, 7.0, 2.35)], 6.0)
    whipping(S, 'cord', g, -75.6, -3.6, 0.95, 0.80, n=36)
    # the cord's end: along the flat, through the hole, knotted on the far side
    r = 0.80
    lead = curve([(-73.5, -3.9, -1.2), (-77.5, -3.75, -1.6), (-82, -3.3, -1.6), (-90, -3.25, -0.6), (-96.2, -3.4, 0.2), (-99.4, -2.9, 0.2), (-100.8, -0.8, -0.2), (-101.3, 1.6, -0.9), (-103.0, 3.7, -2.0)], 7)
    k = overhand((-107.0, 5.2, -3.4), 1.10 * r, (-0.93, 0.10, -0.25), (0, -1, -0.05))
    end = np.array([k[-1] + unit(k[-1] - k[-2]) * d + np.array([0, -0.05 * d, -0.050 * d * d]) for d in np.linspace(1.2, 9.0, 8)])
    P = drape(np.concatenate([lead[:-1], k, end]), 0.45, 0.65)
    tail = Laid(P, np.interp(np.arange(len(P)), [0, 6, len(P) - 7, len(P) - 1], [0.6, r, r, 1.25 * r])).solid(S, 'tail')
    return finished(S.build(preview=preview, view=view, keep=keep), b, cord=66), b, g, tail


def recipe_throwing():
    from hard import lerp, step
    parts, b, g, tail = throwing_knife()
    twine = dict(color=(0.070, 0.052, 0.036), wax=0.45)
    def struck(u, x, q, d, o, c, r, m, h):
        """The point has gone into oak and ship's side a thousand times: the black is off it, and resin sits in the scars."""
        gone = step(0, 1, (x - 116 + 26 * (u.noise(9, 4, 71) - 0.5) + 5 * (u.noise(1.1, 3, 72) - 0.5)) / 9.0)
        s = u.scratches(46, 16, 0.07, (1, 0, 0.12), 0.10, 73) * step(70, 112, x)
        c = lerp(c, np.asarray(DARK['bare'], np.float32) * (0.62 + 0.30 * u.noise(0.35, 2, 74, ((1, 0, 0.1), 30)))[:, None], np.clip(0.80 * gone + 0.55 * s, 0, 1))
        gum = 0.5 * step(0.55, 0.72, u.noise(4, 4, 75)) * gone * step(1.0, 2.6, np.minimum(d, o))
        return lerp(c, (0.050, 0.030, 0.017), gum), r - 0.12 * gone + 0.15 * gum, m * (1 - 0.4 * gum), h - 0.010 * s
    return dict(parts=parts, looks={'blade': ground(b, **DARK, hone=1.05, double=True, scuffs=46, rubbed=24, worn=0.85, over=struck), 'cord': thread(g, -75.6, 0.95, 2.4, **twine), 'tail': tail.paint(**twine)},
                grip=(-42, 0), density={'blade': b.spread()}, size=1024,
                close=[dict(turn=(18, 0, 12), at=(-58, 0, 0), span=130, label='Griff'), dict(turn=(8, 0, 180), at=(-80, 0, 0), span=80, label='Bohrung und Knoten, links'), dict(turn=(10, 0, 0), at=(74, 0, 0), span=130, label='Blatt')])


# ------------------------------------------------------------------ the twin shortsword

def shortsword(preview=None, view='front', keep=None):
    """One of Kira Blackthorn's pair: 70 cm of dark steel for close quarters, a guard swept forward to catch and turn a blade, sewn leather over cord, a nut that lets it be taken
    apart and cleaned."""
    S = M.Solids('shortsword')

    def cut(x, w, t, s):
        g = ease(26.5, 36, x)                                                   # blunt before the choil, sharp after it
        hone = mix(1.1, np.minimum(1.7, 0.15 * w), g)
        shy = mix(t - 0.03, np.minimum(0.46, 0.55 * t), g)
        rim = mix(2.0, 0.07, g)
        flat = line([(-8, 8.6), (0, 8.6), (300, 7.7), (430, 6.4), (520, 4.2), (600, 1.4), (640, 0.16), (700, 0.1)])(x)     # half the flat, mm: it runs out into a ridge that stiffens the point
        flat = np.minimum(flat, mix(w / 2 - hone - 0.5, 99, ease(24, 44, x)))
        half = np.minimum(line([(-8, 6.3), (0, 6.3), (300, 5.5), (440, 4.0), (470, 2.0), (700, 0.05)])(x), 0.86 * flat)
        q = lambda mm: 0.5 + mm / w
        return [(0 * x, rim), (hone / w, shy), (q(-flat), t), (q(-half), t), (q(half), t), (q(flat), t), (1 - hone / w, shy), (0 * x + 1, rim)]

    dip = lambda x, at, r, deep: deep * np.sqrt(np.clip(1 - ((x - at) / r) ** 2, 0, 1))
    half = curve([(-8, 18.4, 'c'), (0, 18.4, 'c'), (60, 18.3), (170, 17.4), (300, 16.5), (400, 16.2), (490, 16.5), (560, 16.6), (610, 15.4), (645, 12.6), (672, 8.4), (688, 4.2), (697, 1.2), (700, 0.14, 'c')], 10)
    x = np.unique(np.r_[half[:, 0], np.linspace(22, 33, 30)])
    half = np.stack([x, np.interp(x, *half.T) - dip(x, 27.4, 2.7, 2.6)], 1)
    fuller = lambda x: 0.95 * ease(13, 22, x) * (1 - ease(432, 462, x))
    b = Drawn(700, half + [0, 0.12], half, [(-8, 6.7), (0, 6.7), (250, 5.7), (480, 4.7), (600, 4.2), (665, 3.4), (690, 2.0), (700, 0.5)], cut,
              [(1, 0), (4, 0.03), (1, 0), (12, fuller, 0.62), (1, 0), (4, 0.03), (1, 0)], mid=[(-8, 0), (350, 0.35), (700, 0)], stations=96,
              at=np.r_[np.linspace(12, 24, 7), 27.4 - 2.7 * np.cos(np.linspace(0, math.pi, 13)), np.linspace(31, 46, 8), np.linspace(428, 466, 12)], tip=95, parts=(236, 470),
              nicks=((188, 0.28, 3.4, 0.1), (342, 0.36, 4.2, -0.2), (455, 0.22, 3.0, 0.2)))
    b.solid(S)
    # the guard: one forged block, its arms swept towards the blade, tongues that lie on the flats and keep rain out of the scabbard
    z = np.unique(np.round(np.r_[np.linspace(-43, 43, 57), [-42.6, 42.6, -41.8, 41.8]], 3))
    r = np.abs(z)
    x = -5.2 + 12.5 * (np.clip(r - 9, 0, 40) / 34) ** 1.7
    a = line([(0, 5.2), (12, 5.0), (24, 4.3), (36, 3.8), (41, 3.5), (43, 2.3)])(r)
    w = line([(0, 11.4), (10, 11.0), (18, 8.6), (28, 6.2), (38, 5.0), (41, 4.6), (43, 3.2)])(r)
    P = np.stack([x, 0 * z, z], 1)
    limb(S, 'guard_', P, a, w, np.minimum(a, w) * 0.40, 0.30, wobble=0.035, seed=14, mat='dark')
    S.code[-1] = S.code[-1].replace('guard_ = ', '_guard = ')
    tongue = curve([(-6, 8.2, 'c'), (4, 7.6), (9, 6.4), (13.5, 4.4), (16.5, 1.6), (17.2, 0)], 5)
    tongue = np.concatenate([tongue, tongue[-2::-1] * [1, -1]])
    for i, s in ((1, 1), (2, -1)):
        S(f'_tongue{i} = extrude2d({pts(tongue[:: -s])}, 2.6, 5.35) | bevel(top_rim, 0.8, 2) | rot({-90 * s},0,0)')
    bites = ''.join(f' | cut(box({d},{l},0.9) | rot(0,45,{q}) | move({x0:.2f},{y0:.2f},{z0:.2f}))' for d, l, q, x0, y0, z0 in ((0.9, 14, 8, 6.9, 1, 33.4), (0.9, 14, -14, 2.9, -1, 27.6), (0.9, 14, 10, 5.9, 0, -32.6)))
    S(f'guard = _guard | add(_tongue1) | add(_tongue2) | cut(box(30, 6.76, 36.9) | move(6.5,0,0)){bites} | mat("dark")')
    # collar, grip, collar
    g = Grip([(-10.2, 0, 12.7, 9.0), (-24, 0.2, 13.0, 9.3), (-44, 0.5, 13.9, 9.9), (-66, 0.6, 14.1, 10.0), (-88, 0.2, 13.1, 9.4), (-106, 0, 12.6, 9.0), (-121.8, 0, 13.0, 9.2)], 2.5)
    sheathed(S, 'grip', g, -120.6, -13.4, 0.9, risers=(-30, -47, -64, -81, -98), n=64, step_=1.15)
    for nm, at, big in (('collar', -11.9, 14.4), ('collar_back', -121.7, 14.6)):
        turned(S, nm, bead(at, 1.75, big), (0.745, 1.0), mat='dark', segs=56)
    # the pommel: eight flats, waisted, and the nut that holds everything on the tang
    p = curve([(-123.0, 11.6, 'c'), (-124.6, 12.4), (-127.5, 13.2), (-132, 15.2), (-137.5, 16.6), (-142, 16.2), (-146.2, 13.6), (-148.4, 10.6, 'c')], 5)
    y = p[:, 1] * np.interp(p[:, 0], [-148.4, -138, -123], [0.80, 0.755, 0.775])
    limb(S, 'pommel', np.stack([p[:, 0], 0 * y, 0 * y], 1), p[:, 1], y, y * 0.60, 0.35, up=(0, 0, 1), wobble=0.03, seed=5, mat='dark', more=' | cut(cyl(6.9, 4, segs=48) | rot(0,90,0) | move(-148.6,0,0))')
    S('nut = revolve([(0,-2.4),(6.55,-2.4),(6.55,1.2),(5.9,2.0),(3.4,2.5),(0,2.6)], segs=48) | cut(cyl(1.15, 4, segs=20) | move(3.7,0,2)) | cut(cyl(1.15, 4, segs=20) | move(-3.7,0,2)) | rot(0,0,31) | rot(0,-90,0) | move(-147.4,0,0) | mat("dark")')
    return finished(S.build(preview=preview, view=view, keep=keep), b, nut=38, collar=40, collar_back=40), b, g


def recipe_shortsword():
    parts, b, g = shortsword()
    fit = iron(bright=(0.33, 0.325, 0.315), scale=(0.044, 0.042, 0.041), wear=0.55, open_=0.10, rough=0.42, dents=(14.0, 0.010), rust=0.0)
    palm = [((-34, -11, 6), 18), ((-58, 11, -5), 26), ((-74, -11, 0), 22), ((-60, 0, -14), 24)]
    return dict(parts=parts, looks={'blade': ground(b, **DARK | dict(tint=(0.094, 0.092, 0.091), patina=0.16, pits=0.0, rough=0.45), hone=1.75, double=True, scuffs=26, rubbed=22, worn=0.55), 'dark': fit,
                                    'grip': hide((0.0215, 0.0195, 0.0180), (0.105, 0.088, 0.070), wear=0.75, gloss=0.7, grain=0.6, spots=palm, seam=(g, (0.060, 0.055, 0.048), 2.9))},
                grip=(-62, 0), density={'blade': b.spread()},
                close=[dict(turn=(20, 0, 14), at=(-66, 0, 0), span=200, label='Gefäß'), dict(turn=(12, 0, 0), at=(48, 0, 0), span=190, label='Parierstange und Schleifkerbe'), dict(turn=(10, 0, 0), at=(600, 0, 0), span=230, label='Ort')])


# ------------------------------------------------------------------ the parrying dagger

def parrying_dagger(preview=None, view='front', keep=None):
    """The dagger in Beatriz Corazon's left boot: 20 cm of stiff Toledo blade, a cross bent towards the point to catch a blade, a side ring over the knuckles, all of it flat."""
    S = M.Solids('parrying')

    def cut(x, w, t, s):
        g = ease(15.5, 21.5, x)
        hone = mix(0.95, np.minimum(1.0, 0.16 * w), g)
        shy = mix(t - 0.03, np.minimum(0.40, 0.55 * t), g)
        flat = mix(w / 2 - hone - 0.35, 0.10, ease(14, 37, x) ** 0.8)
        f = np.minimum(0.09 + 1.75 * ease(10.5, 14.0, x) * (1 - ease(84, 96, x) ** 1.5), 0.18 * w)     # a narrow fuller down the spine: it makes the blade light and keeps it stiff
        a = np.maximum(np.minimum(flat, 0.5 * w - hone - 0.04 * w), f + np.minimum(0.12, 0.08 * w))
        slope = lambda m: t - (t - shy) * np.clip((m - flat) / np.maximum(w / 2 - hone - flat, 0.3), 0, 1)
        q = lambda mm: 0.5 + mm / w
        return [(0 * x, mix(1.75, 0.055, g)), (hone / w, shy), (q(-a), slope(a)), (q(-f), slope(f)), (q(f), slope(f)), (q(a), slope(a)), (1 - hone / w, shy), (0 * x + 1, mix(1.75, 0.055, g))]

    half = curve([(-8, 9.3, 'c'), (0, 9.3, 'c'), (15.0, 9.3), (17.0, 9.2), (20.0, 10.0), (24, 10.5), (50, 10.3), (90, 9.2), (130, 7.6), (160, 5.8), (182, 3.6), (194, 1.5), (200, 0.12, 'c')], 8)
    hollow = lambda x: 0.30 * ease(24, 60, x) * (1 - ease(150, 194, x))
    fuller = lambda x: 0.85 * ease(11, 15, x) * (1 - ease(80, 95, x))
    b = Drawn(200, half + [0, 0.08], half, [(-8, 5.9), (0, 5.9), (60, 5.5), (120, 4.7), (170, 3.6), (190, 2.4), (200, 0.45)], cut, [(1, 0), (5, hollow), (1, 0), (8, fuller, 0.62), (1, 0), (5, hollow), (1, 0)],
              mid=[(-8, 0), (100, 0.15), (200, 0)], stations=60, at=np.r_[np.linspace(9, 26, 18), np.linspace(26, 42, 9), np.linspace(80, 97, 9)], tip=34, parts=(104,),
              nicks=((61, 0.30, 1.1, 0.3), (92, 0.42, 1.3, -0.4)))
    b.solid(S)
    # the cross: arms bent towards the point, their ends beaten flat and splayed so that a blade does not slide off
    p = curve([(20.0, -40.6), (15.6, -38.6), (8.6, -34.4), (1.8, -27.6), (-2.6, -19.0), (-4.6, -10.0), (-5.0, 0), (-4.7, 10.0), (-2.7, 19.2), (1.6, 27.9), (8.2, 34.8), (15.2, 39.2), (19.6, 41.4)], 6)
    P = np.stack([p[:, 0], 0 * p[:, 0], p[:, 1]], 1)
    w = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    r = np.abs(w - w[-1] / 2) / (w[-1] / 2)
    a = line([(0, 5.0), (0.16, 4.9), (0.27, 3.9), (0.45, 3.0), (0.72, 2.45), (0.86, 2.0), (0.95, 1.55), (1.0, 0.95)])(r)
    o = line([(0, 8.4), (0.16, 8.2), (0.27, 5.6), (0.45, 3.3), (0.70, 2.7), (0.84, 3.5), (0.94, 4.6), (0.985, 4.2), (1.0, 3.2)])(r)
    limb(S, 'cross_', P, a, o, np.minimum(a, o) * 0.46, 0.25, wobble=0.045, seed=21)
    S.code[-1] = S.code[-1].replace('cross_ = ', '_cross = ')
    # the side ring, forged on, leaning towards the point, with a knop filed in its middle
    t = np.linspace(-0.10, math.pi + 0.10, 45)
    ring = np.stack([-4.2 + 8.6 * np.sin(np.clip(t, 0, math.pi)) ** 1.2, -5.6 - 14.6 * np.sin(t), 13.6 * np.cos(t)], 1)
    m = np.abs(np.linspace(-1, 1, 45)) * 30                                      # mm from its middle, roughly
    knop = 0.95 * np.exp(-(m / 2.6) ** 4) - 0.55 * np.exp(-((m - 4.2) / 0.8) ** 2)
    limb(S, 'ring_', ring, 1.75 + 0.35 * ease(14, 28, m) + knop, 1.95 + 0.4 * ease(14, 28, m) + knop, 0.85, 0.25, up=(1, 0, 0), wobble=0.03, seed=22)
    S.code[-1] = S.code[-1].replace('ring_ = ', '_ring = ')
    S('cross = _cross | add(_ring) | cut(box(30, 5.98, 18.7) | move(8,0,0)) | mat("steel")')
    # the grip: thin black leather over a carved core, a twisted wire in its channel, a roped ring at either end
    g = Grip([(-9.6, 0, 11.2, 7.6), (-26, 0.3, 12.0, 8.2), (-50, 0.8, 13.0, 8.8), (-74, 0.3, 12.0, 8.2), (-105.5, 0, 11.2, 7.7)], 2.45)
    fluted(S, 'grip', g, -12.6, -102.8, 7.6, 0.9, 0.95)
    wire = coil(g, -12.6 - 0.6, -102.8 + 0.6, 7.6, 0.62, 0.56)
    wire.solid(S, 'wire', 8, 'silver')
    roped(S, 'rope_front', -11.2, 1.55, 12.6, 9.0, 20)
    roped(S, 'rope_back', -104.2, 1.55, 12.6, 9.1, 20)
    p = curve([(-105.6, 9.6, 'c'), (-107.4, 10.4), (-110, 11.6), (-114.5, 13.0), (-119.5, 13.2), (-124, 11.6), (-127.4, 8.4), (-128.6, 5.6, 'c')], 5)
    y = np.interp(p[:, 0], [-128.6, -126, -120, -112, -105.6], [4.4, 6.0, 7.3, 7.7, 7.6])
    limb(S, 'pommel', np.stack([p[:, 0], 0 * y, 0 * y], 1), p[:, 1], y, y * 0.42, 0.30, up=(0, 0, 1), wobble=0.03, seed=23)
    peen(S, 'tang', -128.4, 3.0, 1.7, scale=(0.86, 1.15), seed=24)
    return finished(S.build(preview=preview, view=view, keep=keep), b), b, wire


def recipe_parrying():
    import hard as H
    parts, b, wire = parrying_dagger()
    palm = [((-30, -10, 5), 15), ((-52, 10, -5), 24), ((-70, -10, 0), 18), ((-56, 0, -14), 20)]
    fit = white(patina=0.42, marks=(0, 0, 1), spots=[((4, -20, 0), 9), ((-118, -7, 5), 8), ((2, 0, 30), 8), ((2, 0, -30), 8)])
    return dict(parts=parts, looks={'blade': ground(b, (0.54, 0.54, 0.535), rough=0.27, grain=0.55, patina=0.26, warm=0.35, pits=0.05, tide=0.12, hone=1.0, double=True, scuffs=30, rubbed=70, damp=0.25), 'steel': fit,
                                    'grip': hide((0.0170, 0.0145, 0.0125), (0.115, 0.075, 0.045), wear=0.55, gloss=0.8, grain=0.5, spots=palm), 'wire': wire.twisted(H.silver(0.5, 0.7, 0))},
                grip=(-56, 0.5), density={'blade': b.spread()}, fine=('wire',),
                close=[dict(turn=(20, 0, 14), at=(-46, 0, 0), span=190, label='Gefäß'), dict(turn=(24, 0, 192), at=(-20, 0, 0), span=150, label='von links'), dict(turn=(10, 0, 0), at=(120, 0, 0), span=175, label='Klinge')])


# ------------------------------------------------------------------ the great cleaver

CHIPS = (   # x, depth, half width, the side it broke to, lean, power: twenty-seven years of bone, hooks and iron
    (44, 1.5, 2.6, 1, 0.3, 2.0), (74, 3.9, 6.6, -1, -0.4, 1.7), (97, 1.1, 2.1, 1, 0.0, 2.2), (136, 5.4, 9.2, 1, 0.5, 2.6), (151, 2.3, 3.6, -1, -0.2, 1.6), (196, 2.0, 5.2, -1, 0.2, 1.8), (236, 6.8, 11.0, -1, -0.5, 2.3),
    (254, 2.0, 3.2, 1, 0.4, 1.7), (297, 1.3, 2.3, 1, 0.0, 2.0), (329, 4.9, 7.4, 1, 0.3, 1.8), (345, 1.6, 2.7, -1, -0.3, 2.0), (389, 2.0, 4.4, -1, 0.0, 1.7), (418, 7.6, 12.6, 1, -0.3, 2.8), (438, 3.0, 4.8, -1, 0.3, 1.6),
    (467, 1.5, 2.8, 1, 0.0, 2.0), (491, 3.4, 5.6, -1, -0.4, 1.9))
CRACK = np.array([(419.5, 152.0), (417.6, 146.5), (420.4, 141.0), (418.8, 136.2), (413.8, 131.6), (413.2, 126.4), (408.6, 121.8), (407.0, 116.5)])          # x, z: it runs from a chip to the hole that stopped it


def parish_cross(arm=57.0, bar=39.0, waist=7.6, foot=14.0, at=(318.0, 57.0), turn=0.0, up=0.30):
    """The outline of the parish cross, (x, z), its head towards the point: flared arms with hollow ends; bar: half the crossbar, which sits `up` of the way from the middle to the head."""
    c = arm * up
    end = lambda L: [(L, -foot), (L - 1.7, -foot * 0.5), (L - 2.3, 0), (L - 1.7, foot * 0.5), (L, foot)]
    q = []
    for k, L in enumerate((arm - c, bar, arm + c, bar)):                        # the four arms, one after the other, each turned a quarter further
        a = k * math.pi / 2
        R = np.array([[math.cos(a), math.sin(a)], [-math.sin(a), math.cos(a)]])
        flank = [(waist + (L - waist) * u, waist + (foot - waist) * u ** 1.7) for u in (0.25, 0.55, 0.8)]
        q += [np.array(p) @ R for p in [(waist, -waist), *[(x, -y) for x, y in flank], *end(L), *flank[::-1]]]
    q = np.array(q) + [c, 0]
    R = np.array([[math.cos(turn), math.sin(turn)], [-math.sin(turn), math.cos(turn)]])
    return q @ R + np.asarray(at, float)


def inset_line(o, d):
    """A closed outline moved inwards by d, point by point (for outlines without narrow necks)."""
    a, c = np.roll(o, 1, 0), np.roll(o, -1, 0)
    t1, t2 = unit(o - a), unit(c - o)
    area = (o[:, 0] * np.roll(o[:, 1], -1) - np.roll(o[:, 0], -1) * o[:, 1]).sum()
    n = lambda t: np.stack([-t[:, 1], t[:, 0]], 1) * (1 if area > 0 else -1)
    m = n(t1) + n(t2)
    return o + d * m * (2 / np.maximum((m * m).sum(1), 0.9))[:, None]


def frieze(x):
    """How far from the back the lower line of the bell's frieze runs; the upper one runs 23 mm above it."""
    return 78 + 0.26 * (x - 12) + 0.0002 * (x - 12) ** 2


BAND = 23.0


def ground_to(side, x):
    """How far in from its edge the great cleaver was ground, by hand, so a little wider here and narrower there."""
    return (37 if side < 0 else 30) + 3.0 * np.sin(x / 61 + side) + 1.6 * np.sin(x / 23 + 2 * side)


def great_cleaver(preview=None, view='front', keep=None):
    """Brother Cleaver's: 80 cm, forged from the bell of his burned church. The back is the bell's own lip with the mouldings that ran above it, a piece of its frieze runs out into the
    ground edge, the parish cross is struck deep into both sides; an oak haft, split once and mended with bone, ends in a loop of the bell's crown."""
    S = M.Solids('cleaver')
    back = curve([(0, -31, 'c'), (60, -36.5), (140, -41.5), (240, -44.5), (340, -42.0), (430, -33.0), (478, -24.0), (490, -20, 'c')], 10)
    edge = curve([(27, 141, 'c'), (90, 149.5), (180, 156.0), (280, 159.5), (380, 160.0), (460, 157.5), (512, 154.0, 'c')], 10)
    rear = curve([(0, -31, 'c'), (0.4, 0), (1.0, 36), (4.0, 72), (11.5, 108), (27, 141, 'c')], 10)
    front = curve([(490, -20, 'c'), (497.0, 20), (501.5, 66), (505.5, 112), (512, 154, 'c')], 10)
    g = np.random.default_rng(8)
    dish = [(g.uniform(20, 500), g.uniform(40, 170), g.uniform(11, 21), g.uniform(0.12, 0.40), g.choice((-1, 1))) for _ in range(84)]
    roll = lambda s, at, half, high: high * np.sqrt(np.clip(1 - ((s - at) / half) ** 2, 0, 1))
    def y(side, x, s, e):
        body = np.interp(s, [0, 30, 120, 170, 260], [3.9, 3.9, 3.5, 3.2, 3.0])
        wide = ground_to(side, x)
        k = np.clip(e / wide, 0, 1)
        body = np.where(k < 1, 0.34 + (body - 0.34) * k ** 0.92, body)
        beaten = 0
        for cx, cs, r, d, to in dish:
            if to == side:
                beaten = beaten + d * np.clip(1 - ((x - cx) ** 2 + (s - cs) ** 2) / r ** 2, 0, 1) ** 1.5
        body = body - beaten * ease(0.9, 1.25, e / wide) * ease(26, 40, s)
        worn = 1 - 0.80 * np.exp(-((x - 392) / 26) ** 2) - 0.45 * np.exp(-((x - 206) / 20) ** 2)                # where the hammer flattened the mouldings: here and there, and under the straps
        worn = worn * ease(94, 122, x)
        if side < 0:                                                            # the outside of the bell: its thick lip, a hollow, two mouldings
            lip = 5.6 * np.sqrt(np.clip(1 - ((s - 10.5) / 15.5) ** 2, 0, 1)) ** 0.9 * ease(28, 17, s) + 0.4 * ease(30, 10, s)
            return body + lip * np.where(s < 10.5, np.sqrt(np.clip(0.30 + 0.70 * (s / 10.5), 0, 1)), 1) + worn * (roll(s, 34.2, 2.7, 1.75) + roll(s, 41.8, 2.0, 1.2))
        clap = 1.35 * np.clip(1 - ((x - 214) / 30) ** 2 - ((s - 21) / 17) ** 2, 0, 1) ** 0.8                   # the inside: where the clapper struck for a hundred years
        return body + 2.7 * np.exp(-((s - 11) / 12.0) ** 2) * np.sqrt(np.clip(0.35 + 0.65 * s / 9, 0, 1)) - clap
    rows = ([0, 0.7, 2.2, 4.6, 7.6, 10.8, 14.2, 17.6, 21, 25, 29, 31.4, 31.9, 32.9, 34.2, 35.5, 36.5, 37.0, 39.7, 40.1, 40.9, 41.8, 42.7, 43.5, 43.9, 48],
            lambda side, x: np.concatenate([ground_to(side, x)[:, None] * [1.32, 1.12, 1.0, 0.86, 0.62, 0.40], np.ones((len(x), 1)) * [8, 4.2, 1.8, 0.6, 0]], 1))
    b = Slab(back, edge, rear, front, y, rows, between=6, stations=46, chips=CHIPS, soft=0.9,
             bow=lambda x, z: -3.4 * (1 - ((np.clip(x, 0, 520) - 250) / 260) ** 2) * ease(0, 60, x + 30))      # the bell's own curve was never quite beaten out of it
    b.solid(S, 'plate', 'bronze')
    more = ''
    for i, (x0, x1) in enumerate(((2.6, 300), (4.6, 236))):                     # what is left of the bell's frieze: two raised lines that run out where the edge was ground through them
        x = np.linspace(x0, x1, 90)
        z = np.interp(x, *b._on(0, np.linspace(0, 1, 800)).T) + frieze(x) + BAND * i
        e = np.interp(x, *b._on(1, np.linspace(0, 1, 800)).T) - z
        on = e > ground_to(-1, x) - 1.5
        x, z, e = x[on], z[on], e[on]
        high = 1.45 * (1 - 0.65 * np.exp(-((x - 128 - 16 * i) / 15) ** 2) - 0.4 * np.exp(-((x - 45) / 9) ** 2) + 0.06 * np.sin(x / 5 + i)) * ease(-6, 3, x - x0)
        top = np.clip((e - ground_to(-1, x)) / 17.0, 0, 1) * 1.45                # the stone's plane cuts through what stands proud long before it reaches the plate
        w = np.array([-1.9, -1.5, -0.8, 0, 0.8, 1.5, 1.9])
        prof = np.minimum(high[:, None] * np.sqrt(np.clip(1.02 - (w / 1.92) ** 2, 0, 1))[None], top[:, None] + 0.02)
        f = b.face(-1, x, z)
        up = np.stack([np.broadcast_to(x[:, None], prof.shape), f[:, None] - prof, z[:, None] + w], -1)
        low = np.stack([np.broadcast_to(x[:, None], prof.shape), np.broadcast_to(f[:, None] + 0.9, prof.shape), z[:, None] + w[::-1]], -1)
        S.skin(f'_line{i}', np.concatenate([up, low], 1))
        more += f' | add(_line{i})'
    crosses = ((-1, 2.4, parish_cross()), (1, 1.8, parish_cross(at=(311.0, 61.0), turn=-0.075)))
    for i, (side, deep, o) in enumerate(crosses):
        flat = b.face(side, *o.mean(0))
        inner = inset_line(o, 1.0)
        S.skin(f'_cross{i}', np.array([np.stack([p[:, 0], np.full(len(p), flat + side * h), p[:, 1]], 1) for p, h in ((inner, -deep), (o, 0.05), (o + (o - inner) * 0.9, 1.6))]))
        more += f' | cut(_cross{i})'
    hx, hz = CRACK[-1]
    S.code = [c for c in S.code if not c.startswith('plate = ')]
    S(f'plate = _plate{more} | cut(cyl(2.6, 40, segs=40) | rot(90,0,0) | move({hx},0,{hz - 1.6})) | mat("bronze")')
    # the haft: split oak, its front end astride the plate
    h = Grip([(-262, -1.0, 20.0, 16.4), (-256, -1.0, 20.4, 16.7), (-244, -0.8, 19.4, 16.0), (-222, -0.4, 18.2, 15.4), (-180, 0.6, 18.8, 15.8), (-130, 1.0, 18.4, 15.6), (-84, 0.4, 17.4, 15.0), (-40, 0, 18.2, 15.4), (-8, 0, 19.6, 15.8),
              (12, 0, 19.8, 14.6), (26, 0, 18.8, 12.2), (34, 0, 17.0, 9.8)], 2.5)
    x = np.linspace(-262, 34, 100)
    t = h.even(44)
    r = np.random.default_rng(4).uniform(0, 6, 8)
    wob = 0.30 * np.sin(x[:, None] / 31 + r[0] + 2 * t) + 0.22 * np.sin(x[:, None] / 13 + r[1] - 3 * t) + 0.16 * np.sin(5 * t + x[:, None] / 47 + r[2])       # drawn out with a knife, not turned
    S.skin('_haft', h.point(x[:, None], t[None], wob * ease(-262, -250, x)[:, None] * ease(34, 20, x)[:, None]))
    S('haft = _haft | mat("wood")')
    # two iron straps from the plate back along the haft, riveted through both, their ends caught under a hoop
    for nm, side in (('r', -1), ('l', 1)):
        x = np.r_[np.linspace(108, 40, 30), np.linspace(37, 10, 14), np.linspace(6, -131, 34)]
        z = 4.0 * ease(20, 60, x)
        on, wood = np.abs(b.face(side, x, z)) * np.sign(b.face(side, x, z) * side) + 1.7, h.f[2](x) + 0.9
        out = np.where(x > 46, on, np.where(x < 32, wood, mix(wood, on, ease(32, 46, x))))
        from scipy.ndimage import gaussian_filter1d
        out = gaussian_filter1d(out, 1.1, mode='nearest')
        half = line([(108, 0.9), (106.6, 3.6), (103, 7.2), (96, 11.2), (89, 12.4), (80, 11.2), (68, 9.9), (30, 10.2), (-60, 10.0), (-124, 9.6), (-131, 8.6)])(x)
        limb(S, 'strap_' + nm, np.stack([x, side * out, z], 1), half, 2.0, 0.75, 0.25, up=(0, 0, 1), wobble=0.10, seed=31 + side, mat='iron')
        for i, (rx, rz, big) in enumerate(((90, 4.0, 5.2), (58, 4.0, 5.0), (-16, 0, 4.4), (-58, 0, 4.4), (-104, 0, 4.4))):
            y0 = np.interp(rx, x[::-1], out[::-1]) + 1.95
            peen(S, f'rivet_{nm}{i}', side * y0, big, 2.3 if i < 2 else 1.1, at=(rx, rz), way=side, seed=40 + 7 * i + side, axis='y', mat='iron')
    u = np.arange(72) / 72
    hoop(S, 'hoop_front', h, -127.5, 5.6, 1.7, over=3.0 * np.maximum(bump(u, 0.0, 0.085, 0.045), bump(u, 0.5, 0.085, 0.045)), seed=3)
    # the split in the haft: a splint of bone let in over it, pinned and lashed
    SPLINT = 0.435
    patch(S, 'splint', h, -238, -152, SPLINT, 7.4, 1.9)
    for i, rx in enumerate((-182, -209)):
        q = h.point(np.array([rx]), np.interp([SPLINT * h.girth], h.s, h.t), 1.85)[0]
        peen(S, f'pin{i}', q[1], 1.9, 0.7, at=(rx, q[2]), way=-1, seed=160 + i, axis='y', mat='iron')
    n = 40
    over = 1.75 * bump(np.arange(n) / n, SPLINT, 0.062, 0.05)
    whipping(S, 'lash_front', h, -173, -158, 1.05, 0.72, n=n, over=over)
    whipping(S, 'lash_back', h, -233, -218, 1.05, 0.72, n=n, over=over)
    # the end: a bronze cap, and on it one of the loops by which the bell hung from its beam
    turned(S, 'cap_', [(-254.5, 14.0), (-254.5, 21.4), (-256, 22.4), (-260, 22.8), (-264.5, 21.6), (-268, 17.6), (-269.6, 11.0), (-270, 0), (-262.5, 0), (-262.5, 14.0)], (0.835, 1.0), at=(0, 0, -1.0), mat='bronze', segs=64)
    S.code[-1] = S.code[-1].replace('cap_ = ', '_cap = ')
    p = curve([(-265.5, 11.4), (-270, 12.0), (-276, 11.2), (-281.8, 6.8), (-283.6, 0), (-281.8, -7.0), (-276, -11.4), (-270, -12.2), (-265.5, -11.8)], 5)
    w = np.linspace(-1, 1, len(p))
    limb(S, 'loop_', np.stack([p[:, 0], 0 * w, p[:, 1] - 1.0], 1), 5.6 + 1.2 * np.abs(w) ** 3, 4.4 - 0.7 * np.exp(-(w / 0.22) ** 2), 1.7, 0.4, up=(0, 1, 0), wobble=0.12, seed=9, mat='bronze')      # thin where the strap ran
    S.code[-1] = S.code[-1].replace('loop_ = ', '_loop = ')
    S('cap = _cap | add(_loop) | mat("bronze")')
    parts = S.build(preview=preview, view=view, keep=keep)
    out = finished({k: v for k, v in parts.items() if k != 'plate'}, lash_front=66, lash_back=66, haft=60, splint=40)
    return {'plate': b.shaded(parts['plate'])} | out, b, h, crosses


def recipe_great_cleaver():
    import hard as H
    parts, b, haft, crosses = great_cleaver()
    metal = bell(0.75, 0.75)
    clean, old = np.asarray(BELL['clean'], np.float32), np.asarray(BELL['old'], np.float32)

    def plate(t):
        c, r, m, h = metal(t)
        x, s, e, side, deep = b.where(t.p)
        right, top = side < 0, deep < 0.9
        # the inside of the bell was hammered more: it is smoother and browner; the clapper's mark shines
        c = H.lerp(c, clean * 0.42, 0.55 * np.clip(1 - ((x - 214) / 27) ** 2 - ((s - 21) / 15) ** 2, 0, 1) * ~right)
        # it hangs by its loop, point down: whatever is wet runs towards the point and leaves a trace
        run = H.step(0.46, 0.74, 0.55 * t.noise(5, 4, 53, ((1, 0, 0), 14)) + 0.45 * t.noise(38, 3, 54, ((1, 0, 0), 2)))
        c = c * (1 - 0.34 * run)[:, None]
        r = r + 0.07 * run
        c = H.lerp(c, clean * 0.62, 0.40 * H.step(0.52, 0.80, t.noise(30, 4, 55)) * (1 - run))                # and a sleeve or a cloth keeps some of it bright
        # the frieze between its two raised lines
        y = (s - frieze(x) - 1.9)
        on = right & (y > -3.5) & (y < BAND) & (x < 330) & (deep > -0.12)          # between the lines, which stand up out of it
        if on.any():
            a = arcade(x[on] - 4.0 + 0.2 * y[on], y[on])
            gone = np.clip(1 - 0.85 * np.exp(-((x[on] - 128 - 0.7 * y[on]) / 15) ** 2) - 0.6 * np.exp(-((x[on] - 45) / 9) ** 2), 0, 1) * np.clip((e[on] - ground_to(-1, x[on])) / 15, 0, 1) * (0.7 + 0.5 * H.step(0.35, 0.6, t.noise(9, 3, 31)[on]))
            a = np.clip(a * 1.15, 0, 1) * np.clip(gone, 0, 1) * ((y[on] > 0) & (y[on] < BAND - 3.6))
            lip = np.clip(1 - np.abs(a - 0.30) / 0.30, 0, 1) * (a > 0.02)
            q = c[on] * (1 - 0.45 * np.clip(gone, 0, 1) * (1 - a))[:, None]
            q = H.lerp(q, old * 0.7, 0.6 * lip)
            q = H.lerp(q, np.asarray(BELL['green'], np.float32), 0.60 * np.clip(gone, 0, 1) * (1 - a) * (0.25 + 0.75 * H.step(0.34, 0.70, t.noise(4, 5, 32)[on])))
            c[on] = H.lerp(q, clean * 0.80, 0.75 * a * H.step(0.35, 0.62, 0.6 * a + 0.4 * t.noise(4, 4, 33)[on]))
            h[on] += 0.85 * a
            r[on] -= 0.06 * a
        # the cross was struck cold: the metal stands up round it
        for sd, dp, o in crosses:
            k = np.nonzero((side == sd) & (np.abs(x - o[:, 0].mean()) < 75) & (np.abs(t.p[:, 2] - o[:, 1].mean()) < 60))[0]
            d = outside(o, t.p[k][:, [0, 2]].astype(float))
            rim = np.exp(-((d - 1.0) / 1.1) ** 2) * (deep[k] < 0.35)
            c[k] = H.lerp(c[k], clean * 0.72, np.clip(0.62 * rim * H.step(0.25, 0.55, t.noise(6, 4, 34)[k]), 0, 1))
            h[k] += 0.30 * np.exp(-(np.clip(d, 0, None) / 1.9) ** 2) * (deep[k] < 0.35)
            low = (d < 0.2) & (deep[k] > 0.35)
            damp = np.exp(-((d + 1.2) / 2.6) ** 2) + 0.35 * t.noise(9, 4, 35)[k]                       # wet stands along its walls
            q = H.lerp(np.broadcast_to(old * 0.62, (len(k), 3)), np.asarray(BELL['green'], np.float32) * 0.80, np.clip(0.80 * damp * H.step(0.30, 0.66, t.noise(3.2, 5, 36)[k]), 0, 0.85))
            q = q * (0.75 + 0.5 * t.noise(1.3, 3, 37)[k])[:, None]
            c[k] = np.where(low[:, None], q, c[k])
            r[k], m[k] = np.where(low, 0.72, r[k]), np.where(low, 0.45, m[k])
            h[k] += low * 0.12 * (t.noise(1.3, 3, 37)[k] - 0.5)
        # the ground edge: two stones, years apart, the last one only near the edge; it browns again towards the top
        wide = np.where(right, ground_to(-1, x), ground_to(1, x))
        fine = max(0.35, 2.3 * t.mm)
        near = e + 7 * (t.noise(17, 4, 38) - 0.5)
        g = H.step(wide + 0.35, wide - 0.35, e) * top
        k1, k2 = t.noise(fine, 1, 39, ((0.34, 0, 1), 60)), t.noise(1.4 * fine, 2, 40, ((-0.10, 0, 1), 45))
        late = H.step(15, 9, near)
        k0 = k1 * late + k2 * (1 - late) - 0.5
        tone = np.clip(0.34 + 0.66 * H.step(34, 5, near + 9 * (t.noise(5, 5, 41) - 0.5)), 0, 1)
        q = H.lerp(np.asarray((0.215, 0.128, 0.062), np.float32)[None], clean, tone) * (0.97 + 0.06 * k0 + 0.10 * (t.noise(2.2, 4, 51) - 0.5))[:, None]
        c, r = H.lerp(c, q, 0.95 * g), H.lerp(r[:, None], (0.42 - 0.10 * tone + 0.11 * k0 + 0.06 * (t.noise(6, 4, 52) - 0.5))[:, None], g)[:, 0]
        h = h * (1 - 0.7 * g) + g * 0.006 * k0
        m = H.lerp(m[:, None], 1.0, g)[:, 0]
        burr = H.step(1.5, 0.4, e + 0.8 * (t.noise(3, 3, 42) - 0.5) - b.broken(x)) * top
        c, r = H.lerp(c, clean * 1.15, 0.8 * burr), r - 0.06 * burr
        # where it broke, bell metal is grey like a flint and rippled like shell; old breaks have gone brown
        for i, (cx, dp, half, to, _, _) in enumerate(b.chips):
            k = np.nonzero((np.abs(x - cx) < 1.6 * half) & (e < 3.2 * dp))[0]
            w = b.scoop(i, x[k], e[k])
            face = H.step(0.02, 0.16, w) * np.where(side[k] == to, 1.0, 0.25)
            way = np.hypot(x[k] - cx, e[k] - 0.2 * dp)
            wave = np.sin(way * 2 * math.pi / (1.6 + 0.16 * half) + 9 * t.noise(5, 3, 43)[k]) * H.step(0.35, 0.65, t.noise(4, 2, 48)[k])
            age = (0.75, 0.15, 0.45, 0.05)[i % 4]
            q = H.lerp((0.36, 0.295, 0.215), (0.150, 0.094, 0.050), age * (0.6 + 0.8 * t.noise(3.5, 4, 44)[k])) * (0.86 + 0.28 * t.noise(0.8, 3, 45)[k])[:, None]
            c[k] = H.lerp(c[k], q, 0.95 * face)
            r[k] = H.lerp(r[k][:, None], (0.44 + 0.14 * t.noise(0.8, 2, 46)[k])[:, None], face)[:, 0]
            h[k] += face * (0.028 * wave + 0.10 * (t.noise(1.6, 4, 47)[k] - 0.5))
        # the crack that a hole stopped
        k = np.nonzero((np.abs(x - 413) < 22) & (t.p[:, 2] > 104))[0]
        d, w = along_path(CRACK, t.p[k][:, [0, 2]] + 1.1 * np.stack([t.noise(2.4, 3, 48)[k] - 0.5, t.noise(2.4, 3, 49)[k] - 0.5], 1))
        half = mix(0.42, 0.20, w)
        split = H.step(half + 0.8 * t.mm, half, d)
        c[k] = H.lerp(H.lerp(c[k], np.asarray(BELL['green'], np.float32) * 0.9, 0.45 * np.exp(-(d / 1.6) ** 2)), (0.008, 0.006, 0.005), 0.96 * split)
        h[k] -= 0.45 * split
        m[k] = m[k] * (1 - 0.8 * split)
        # carried, dragged, struck: long scores, most of them old
        z = t.scratches(46, 60, 0.12, (1, 0, 0.35), 0.4, 50) * top
        c, h = H.lerp(c, clean * 0.55, 0.42 * z), h - 0.03 * z
        return c, np.clip(r, 0.2, 1), np.clip(m, 0, 1), h

    oak = H.wood('oak', wear=0.35, oil=0.8, dents=0.7)
    SPLIT = lambda x: 0.435 + 0.010 * np.sin(x / 13.0) + 0.006 * np.sin(x / 5.1)

    def wood(t):
        """Oak that has been held in wet hands for twenty-seven years. What ran down the blade went into the pores and never came out again."""
        c, r, m, h = oak(t)
        x = t.p[:, 0]
        c = c * np.asarray((0.34, 0.25, 0.195), np.float32)
        grain = t.noise(0.55, 2, 51, ((1, 0, 0), 22))
        soak = 0.55 * t.noise(26, 4, 52, ((1, 0, 0), 4)) + 0.25 * t.noise(5, 4, 53, ((1, 0, 0), 9)) + 0.20 * grain
        soak = np.clip(H.step(0.62, 0.36, soak - 0.26 * np.exp(-((x - 10) / 75) ** 2) - 0.13 * np.exp(-((x + 150) / 30) ** 2)), 0, 1)
        c = H.lerp(c, np.asarray((0.0165, 0.0056, 0.0042), np.float32) * (0.7 + 0.9 * grain)[:, None], 0.86 * soak)
        hold = np.maximum(np.exp(-((x + 72) / 34) ** 2), 0.8 * np.exp(-((x + 200) / 30) ** 2)) * H.step(0.30, 0.55, t.noise(16, 3, 54) + 0.25 * t.ridge2)
        c, r, h = c * (1 - 0.18 * hold)[:, None], r - 0.20 * hold, h * (1 - 0.5 * hold)
        u = haft.turn(t.p)
        d = np.abs(u - SPLIT(x)) * haft.girth                                   # the split, open under the splint, closing at its ends
        gap = 0.75 * np.clip(1 - ((x + 196) / 66) ** 2, 0, 1) ** 0.5
        cut = H.step(gap + 0.5 * t.mm, gap - 0.5 * t.mm, d) * (gap > 0.02)
        c, h, r = H.lerp(c, (0.004, 0.002, 0.002), 0.95 * cut), h - 0.9 * cut, r + 0.2 * cut
        return c, np.clip(r, 0.25, 1), m, h

    pale = H.bone((0.365, 0.265, 0.150), polish=0.7)

    def bone(t):
        c, r, m, h = pale(t)
        k = t.noise(0.5, 2, 61, ((0.25, 0, 1), 20))                             # rasped to shape, then worn smooth by the palm
        soak = H.step(0.50, 0.72, t.noise(7, 4, 62, ((1, 0, 0), 4)) + 0.35 * t.hollow2)
        return H.lerp(c * (0.90 + 0.16 * k)[:, None], (0.080, 0.032, 0.018), 0.55 * soak), r, m, h + 0.03 * (k - 0.5)

    sinew = dict(color=(0.150, 0.098, 0.052), wax=0.35)
    return dict(parts=parts, looks={'bronze': metal, 'plate': plate, 'wood': wood, 'bone': bone, 'iron': iron(bright=(0.30, 0.292, 0.283), wear=0.62, open_=0.45, rust=0.45, dents=(10.0, 0.10)),
                                    'lash_front': thread(haft, -173, 1.05, 2.6, **sinew), 'lash_back': thread(haft, -233, 1.05, 2.6, **sinew)},
                grip=(-72, 0), fine=('pin0', 'pin1'),
                close=[dict(turn=(22, 0, 16), at=(-120, 0, 0), span=340, label='Griff, gespalten und mit Knochen geflickt'), dict(turn=(24, 0, 10), at=(330, 0, 62), span=290, label='Kreuz der Pfarrei, Randwulst der Glocke'),
                       dict(turn=(14, 0, 188), at=(330, 0, 110), span=290, label='links: Schneide')])


# ------------------------------------------------------------------ the ritual cleaver

def scales(S, name, g, x0, x1, half, soft=1.8, n=44, step_=3.0, wobble=0.12, seed=1, mat='bone', more=''):
    """The two halves of a handle on either side of a flat tang (half: half its thickness), cut to a Grip's shape, their ends rounded over `soft` mm."""
    a, b = min(x0, x1), max(x0, x1)
    d = soft * np.array([0.04, 0.18, 0.42, 0.75, 1.0])
    x = np.r_[a + np.r_[0, d], np.linspace(a + 1.8 * soft, b - 1.8 * soft, max(3, int((b - a) / step_))), (b - np.r_[0, d])[::-1]]
    t = g.even(n)
    r = np.random.default_rng(seed).uniform(0, 6, 4)
    w = np.clip(1 - np.minimum(x - a, b - x) / soft, 0, 1)
    out = -soft * (1 - np.sqrt(np.clip(1 - w ** 2, 0, 1)))[:, None] + wobble * (np.sin(x[:, None] / 9 + 2 * t + r[0]) + 0.7 * np.sin(x[:, None] / 21 - 3 * t + r[1])) * (1 - w)[:, None]
    S.skin('_' + name, g.point(x[:, None], t[None], out))
    S(f'{name} = _{name} | cut(box({b - a + 4:.2f},{2 * half:.3f},90) | move({(a + b) / 2:.2f},0,0)){more} | mat("{mat}")')


def hung(x, z, r, half, sink=0.5, long=1.0):
    """A hole through a plate along y at (x, z), worn a little longer than round, its rims rubbed round: text for solid(more=...)."""
    c = f' | cut(cyl({r}, 40, segs=44) | scale({long},1,1) | rot(90,0,0) | move({x},0,{z}))'
    for k in (1, -1):
        c += f' | cut(revolve([(0,-1),({r - 0.05:.3f},-1),({r - 0.05:.3f},0),({r + 0.45 * sink:.3f},{0.62 * sink:.3f}),({r + 1.15 * sink:.3f},{sink:.3f}),({r + 1.15 * sink:.3f},4),(0,4)], segs=44) | scale({long},1,1) | rot({-90 * k},0,0) | move({x},{k * (half - sink):.3f},{z}))'
    return c


def ritual_cleaver(preview=None, view='front', keep=None):
    """One of the six on Brother Cleaver's leather apron: a small iron cleaver, black from the fire above, whetted hollow below, a hole to hang it by, two plates of bone on a full tang."""
    S = M.Solids('ritual')
    back = curve([(-7.0, -12.0, 'c'), (0, -12.7), (14, -13.6), (45, -14.8), (80, -15.0), (106, -13.6), (118.5, -11.0, 'c')], 8)
    edge = curve([(3.6, 46.5, 'c'), (12, 47.4), (30, 45.4), (54, 43.4), (76, 43.4), (98, 45.8), (112, 48.6), (122.5, 50.2, 'c')], 8)
    rear = curve([(-7.0, -12.0, 'c'), (-7.0, 0), (-6.6, 11.2), (-4.4, 12.4), (-2.4, 14.2), (-0.8, 17.4), (0.7, 22.5), (2.8, 33), (3.6, 46.5, 'c')], 8)
    front = curve([(118.5, -11.0, 'c'), (121.6, 6), (123.2, 26), (122.5, 50.2, 'c')], 8)
    g = np.random.default_rng(5)
    dish = [(g.uniform(4, 118), g.uniform(3, 30), g.uniform(5, 9), g.uniform(0.05, 0.17), g.choice((-1, 1))) for _ in range(46)]

    def y(side, x, s, e):
        t = 1.67 + 0.08 * ease(4, 30, x) - 0.42 * np.clip((x - 25) / 95, 0, 1)
        w = whetted(side, x)
        k = np.clip((e - 1.7) / (w - 1.7), 0, 1)
        body = np.where(e < w, 0.30 + (t - 0.30) * k ** 0.80 - 0.16 * np.sin(math.pi * k), t)
        for cx, cs, r, d, to in dish:
            if to == side:
                body = body - d * np.clip(1 - ((x - cx) ** 2 + (s - cs) ** 2) / r ** 2, 0, 1) ** 1.5 * ease(1.0, 1.25, e / w)
        return np.where(e < 1.7, 0.035 + (0.30 - 0.035) * np.clip(e / 1.7, 0, 1), body)
    b = Slab(back, edge, rear, front, y, ([0, 0.5, 1.2, 3], lambda side, x: np.concatenate([whetted(side, x)[:, None] * [1.18, 1.0, 0.8, 0.5], np.ones((len(x), 1)) * [6, 3.2, 1.7, 0.7, 0]], 1)), between=5, stations=34, soft=0.55,
             chips=((21, 0.55, 1.3, 1, 0.3, 1.8), (47, 0.35, 0.9, -1, -0.2, 2.0), (69, 0.80, 1.7, -1, 0.4, 1.8), (74, 0.30, 0.8, 1, 0.0, 2.0), (101, 0.60, 1.4, 1, -0.4, 1.9)))
    h = Grip([(2, 0.2, 11.6, 7.4), (-8, 0.3, 12.2, 8.6), (-34, 1.6, 13.7, 9.9), (-64, 1.0, 13.0, 9.6), (-90, -0.6, 12.7, 9.2), (-104, -1.6, 14.0, 9.4), (-112.5, -2.0, 13.4, 8.6)], 2.6)
    x = np.linspace(-111.6, -5, 38)
    x = np.r_[x[0], x[0] + 0.5, x[0] + 1.6, x[2:]]
    drop = np.array([2.6, 1.3, 0.35] + [0] * (len(x) - 3))
    up, lo = h.f[0](x) + h.f[1](x) - 0.15 - drop, h.f[0](x) - h.f[1](x) + 0.15 + drop
    up, lo = np.where(x > -9, np.minimum(up, 11.0), up), np.where(x > -9, np.maximum(lo, -11.6), lo)
    o = np.r_[np.stack([x, lo], 1), np.stack([x, up], 1)[::-1]]
    S(f'_tang = extrude2d({pts(o)}, -1.62, 1.62) | bevel("sharp", 0.3, 1) | rot(90,0,0)')
    b.solid(S, 'plate', 'plate', ' | add(_tang)' + hung(109.0, -4.0, 4.4, 1.35, 0.5, 1.10))
    scales(S, 'scales', h, -4.6, -112.4, 1.60, 1.9, seed=8)
    for i, px in enumerate((-19, -56, -95)):
        for side in (-1, 1):
            pz = float(h.f[0](px)) + (0.4, -0.5, 0.3)[i]
            peen(S, f'pin{i}{"rl"[side > 0]}', side * (float(h.f[2](px)) - 0.12), 2.5, 0.75, at=(px, pz), way=side, seed=80 + 5 * i + side, axis='y', mat='iron')
    parts = S.build(preview=preview, view=view, keep=keep)
    return {'plate': b.shaded(parts['plate'], tol=0.12)} | finished({k: v for k, v in parts.items() if k != 'plate'}), b, h


def whetted(side, x):
    """How far up from its edge a ritual cleaver has been worn bright on the stone."""
    return 33 + (2.5 if side < 0 else -1.5) + 2.2 * np.sin(x / 17 + side) + 0.9 * np.sin(x / 7.3 + 2 * side)


class Flat:
    """A Slab as ground() wants to see a blade: x, mm to the edge, mm to the back."""

    def __init__(self, b):
        self.b, self.start, self.L = b, float(b.c[0][:, 0].min()), float(b.c[1][:, 0].max())

    def where(self, p):
        x, s, e, _, _ = self.b.where(p)
        self.long = s + e
        return x, e / np.maximum(s + e, 1), e

    def lines(self, x):
        return None, None, 0 * x, self.long, None


def recipe_ritual_cleaver():
    import hard as H
    parts, b, h = ritual_cleaver()

    def above(u, x, q, d, o, c, r, m, ht):
        """Over the whetted part the black of the fire is still on it, brown where fingers and salt were."""
        side = u.n[:, 1]
        wide = np.where(side < 0, whetted(-1, x), whetted(1, x))
        skin = np.maximum(H.step(wide - 0.5, wide + 0.5, d + 0.9 * (u.noise(4, 4, 71) - 0.5)), x < -0.9)
        high = H.step(0.50, 0.90, u.noise(8, 4, 72, ((1, 0, 0), 2)) + 0.26 * np.clip(1 - (d - wide) / 11, 0, 1)) * ease(-7, 6, x)      # where a dish did not reach, the stone took the black off
        q = H.lerp((0.066, 0.060, 0.056), (0.040, 0.036, 0.034), H.step(0.28, 0.74, u.noise(11, 5, 73))) * (0.85 + 0.30 * u.noise(1.8, 3, 74))[:, None]
        brown = np.clip(0.55 * H.step(0.38, 0.80, 0.6 * u.noise(9, 5, 75) + 0.4 * u.noise(1.7, 3, 76)) + 0.35 * u.hollow2, 0, 1)
        q = H.lerp(q, (0.112, 0.056, 0.031), 0.62 * brown)
        rub = np.clip(0.75 * u.ridge * (0.5 + 0.7 * u.noise(5, 3, 77)) + 0.45 * high, 0, 1)
        q = H.lerp(q, (0.27, 0.262, 0.250), rub)
        flake = H.step(0.60, 0.66, u.noise(3.2, 4, 78)) * (1 - rub)
        line = np.exp(-((d - wide - 0.2) / 0.55) ** 2) * ease(-1, 3, x)
        q = q * (1 - 0.30 * line)[:, None]
        return (H.lerp(c, q, skin), H.lerp(r[:, None], (0.60 + 0.10 * brown - 0.16 * rub + 0.10 * (u.noise(1.1, 3, 79) - 0.5))[:, None], skin)[:, 0],
                H.lerp(m[:, None], (0.72 - 0.5 * brown + 0.28 * rub)[:, None], skin)[:, 0], ht * (1 - 0.8 * skin) + skin * (0.030 * flake + 0.03 * (u.noise(1.0, 3, 80) - 0.5)))

    steel = ground(Flat(b), (0.44, 0.437, 0.43), rough=0.36, lay=62.0, grain=1.0, patina=0.62, warm=0.62, pits=0.30, tide=0.45, hone=1.7, stone=38.0, scuffs=90, rubbed=0, damp=0.0, over=above)
    pale = H.bone((0.41, 0.330, 0.215), polish=0.75)
    pins = [(px, float(h.f[0](px)) + dz) for px, dz in ((-19, 0.4), (-56, -0.5), (-95, 0.3))]

    def bone(t):
        """A shin bone sawn flat: dense and yellow outside, its pores drawn along it, greasy from the hand; a small cross cut into the right plate with a chisel."""
        c, r, m, ht = pale(t)
        x, z = t.p[:, 0], t.p[:, 2]
        k = t.noise(0.35, 2, 81, ((1, 0, 0), 30))
        c = c * (0.96 + 0.07 * k)[:, None]
        grease = np.clip(H.step(0.36, 0.72, t.noise(13, 5, 82) + 0.22 * ease(-34, -5, x) + 0.10 * ease(-96, -112, x)) * 0.70 + 0.5 * t.hollow2 - 0.4 * t.ridge, 0, 1)
        c = H.lerp(c, (0.120, 0.068, 0.036), 0.66 * grease)
        c = H.lerp(c, (0.034, 0.018, 0.012), 0.55 * H.step(0.64, 0.78, t.noise(0.42, 2, 86, ((1, 0, 0), 9))) * H.step(0.30, 0.75, grease + 0.25 * ease(-34, -5, x)))
        for i, (px, pz) in enumerate(pins):                                     # rust crept out of the pins
            d = np.hypot(x - px, z - pz)
            c = H.lerp(c, (0.105, 0.044, 0.019), 0.75 * np.exp(-(np.clip(d - 2.4, 0, None) / (1.4 + 1.1 * t.noise(3, 3, 83))) ** 1.5))
        crack = np.zeros(len(t))
        for x0, x1, z0, up in ((-95, -76, -1.4, 0.9), (-19, -5, 0.6, -0.8), (-112, -101, 5.0, 0.4)):
            w = np.clip((x - x0) / (x1 - x0), 0, 1)
            zz = z0 + up * np.sin(3 * w) + 0.9 * (t.noise(5, 3, 84) - 0.5)
            crack = np.maximum(crack, H.step(0.18 + 0.9 * t.mm, 0.10, np.abs(z - zz)) * (x > x0) * (x < x1) * H.step(0, 0.25, np.minimum(w, 1 - w) + 0.12))
        right = t.n[:, 1] < -0.5
        cut = np.zeros(len(t))
        for (ax, az), (bx, bz), w0 in (((-46.4, 1.4), (-35.0, 2.2), 0.52), ((-39.2, -1.8), (-39.9, 5.6), 0.48)):
            a_, d_ = np.array([ax, az]), np.array([bx - ax, bz - az])
            q = np.stack([x - ax, z - az], 1)
            w = np.clip((q @ d_) / (d_ @ d_), 0, 1)
            half = w0 * (0.55 + 0.45 * np.sin(math.pi * np.clip(w * 0.92 + 0.12, 0, 1)))
            cut = np.maximum(cut, np.clip(1 - np.linalg.norm(q - w[:, None] * d_, axis=1) / (half + 0.35 * t.mm), 0, 1) * right)
        deep = np.clip(1.6 * cut, 0, 1)
        c = H.lerp(H.lerp(c, (0.022, 0.012, 0.008), 0.9 * crack), (0.030, 0.015, 0.009), 0.92 * deep)
        return c, np.clip(r + 0.06 * grease * 0 - 0.10 * grease + 0.25 * np.maximum(deep, crack), 0.2, 1), m, ht - 0.25 * crack - 0.55 * cut
    return dict(parts=parts, looks={'plate': steel, 'bone': bone, 'iron': iron(bright=(0.28, 0.27, 0.26), rust=0.6, open_=0.4, dents=(5.0, 0.03))}, grip=(-56, 1), fine=tuple(k for k in parts if k.startswith('pin')),
                close=[dict(turn=(22, 0, 14), at=(-54, 0, 0), span=140, label='Griff aus Knochen'), dict(turn=(18, 0, 8), at=(72, 0, 18), span=130, label='Blatt, hohl gewetzt; Loch zum Aufhängen')])


# ------------------------------------------------------------------ the widow's tear

def widows_tear(preview=None, view='front', keep=None):
    """One of the pair Don Mateo gave La Viuda Negra: a slender curved Toledo blade with a groove that keeps her poison, ebony cut like a twisted cord with silver in its channels, and a
    tear of black jet held in five silver leaves."""
    S = M.Solids('tear')

    def cut(x, w, t, s):
        g = ease(8.0, 13.0, x)
        hone = mix(0.9, np.minimum(0.95, 0.15 * w), g)
        shy = mix(t - 0.03, np.minimum(0.36, 0.55 * t), g)
        flat = mix(w / 2 - hone - 0.35, 0.10, ease(7, 30, x) ** 0.8)
        f = np.minimum(0.10 + 1.12 * ease(15.0, 19.0, x) * (1 - ease(180, 199, x) ** 1.3), 0.17 * w)
        a = np.maximum(np.minimum(flat, 0.5 * w - hone - 0.04 * w), f + np.minimum(0.12, 0.08 * w))
        slope = lambda m: t - (t - shy) * np.clip((m - flat) / np.maximum(w / 2 - hone - flat, 0.3), 0, 1)
        q = lambda mm: 0.5 + mm / w
        return [(0 * x, mix(1.5, 0.05, g)), (hone / w, shy), (q(-a), slope(a)), (q(-f), slope(f)), (q(f), slope(f)), (q(a), slope(a)), (1 - hone / w, shy), (0 * x + 1, mix(1.5, 0.05, g))]

    half = curve([(-8, 8.2, 'c'), (0, 8.2, 'c'), (7.4, 8.2), (9.4, 8.3), (12.0, 10.2), (17, 10.9), (45, 10.7), (95, 10.1), (140, 9.0), (175, 7.2), (203, 4.7), (222, 2.3), (231, 0.9), (235, 0.10, 'c')], 8)
    hollow = lambda x: 0.22 * ease(20, 50, x) * (1 - ease(170, 225, x))
    fuller = lambda x: 0.78 * ease(15.4, 20, x) * (1 - ease(176, 198, x))
    b = Drawn(235, half + [0, 0.05], half, [(-8, 5.2), (0, 5.2), (60, 4.9), (130, 4.3), (190, 3.4), (222, 2.2), (235, 0.36)], cut, [(1, 0), (5, hollow), (1, 0), (7, fuller, 0.62), (1, 0), (5, hollow), (1, 0)],
              mid=[(-8, 0), (0, 0), (40, 1.0), (85, 0.0), (130, -4.6), (180, -14.4), (235, -31.0)], stations=70, at=np.r_[np.linspace(6, 21, 18), np.linspace(21, 32, 6), np.linspace(176, 200, 12)], tip=34, parts=(96, 168),
              nicks=((118, 0.20, 0.9, 0.2), (171, 0.16, 0.8, -0.3)))
    b.solid(S)
    # the cross: one arm bends to the point, the other to the hand; each lets a drop fall
    z = np.unique(np.round(np.r_[np.linspace(-20.5, 20.5, 45), [-7.4, 7.4, -9.6, 9.6]], 3))
    r = np.abs(z)
    x = -4.6 + np.sign(z) * 8.2 * (np.clip(r - 4, 0, 30) / 16.5) ** 1.7
    a = line([(0, 7.1), (6.0, 7.0), (8.6, 5.7), (12, 3.2), (16, 2.0), (20.5, 1.25)])(r)
    o = line([(0, 4.3), (6.0, 4.2), (8.6, 3.5), (12, 2.4), (16, 1.75), (20.5, 1.15)])(r)
    P = np.stack([x, 0 * z, z], 1)
    limb(S, 'cross_', P, a, o, np.minimum(a, o) * 0.44, 0.22, up=(0, 1, 0), wobble=0.02, seed=31, mat='silver')
    S.code[-1] = S.code[-1].replace('cross_ = ', '_cross = ')
    more = ''
    for i, k in ((0, 0), (1, -1)):
        d = unit(P[k] - P[k + (1 if k == 0 else -1)])
        drop(S, f'fall{i}', P[k] - d * 3.4, d, 12.6, 6.9, 5.8, mat='silver')
        S.code[-1] = S.code[-1].replace(f'fall{i} = _fall{i}', f'_fell{i} = _fall{i}')
        more += f' | add(_fell{i})'
    S(f'cross = _cross{more} | cut(box(20, 5.28, 16.5) | move(6.4,0,0)) | mat("silver")')
    for nm, side in (('tear_r', -1), ('tear_l', 1)):                             # a small tear of jet let into its middle on either side
        drop(S, nm, (-8.6, side * 6.75, 0), (1, 0, 0), 7.8, 5.0, 2.6, k=11, n=22, mat='jet')
    g = Grip([(-8.8, 0, 10.7, 7.7), (-26, 0.3, 12.2, 8.7), (-48, 0.7, 13.1, 9.2), (-72, 0.2, 12.0, 8.6), (-104.5, 0, 9.9, 7.4)], 2.2)
    fluted(S, 'grip', g, -17.6, -98.6, 37.0, 1.0, 1.15, starts=4, n=72, mat='ebony', wide=0.30)
    wires = {}
    for i in range(4):
        wires[f'wire{i}'] = coil(g, -17.6 - 0.5, -98.6 + 0.5, 37.0, 0.44, 0.50, start=i / 4, per=52).solid(S, f'wire{i}', 6, 'wire')
    # the ferrules: a band of falling tears between two fillets at the front, a plain one behind
    fer = {}
    for nm, x0, x1, th in (('ferrule', -8.6, -18.4, 1.25), ('ferrule_back', -98.0, -105.4, 1.2)):
        k = np.array([0, 0, 0.05, 0.12, 0.17, 0.20, 0.50, 0.80, 0.83, 0.88, 0.95, 1.0, 1.0])
        h = np.array([-0.2, 0.75, 1.25, 1.25, 0.80, 0.55, 0.60, 0.55, 0.80, 1.25, 1.25, 0.75, -0.2]) * th
        S.ring('_' + nm, g.point((x0 + (x1 - x0) * k)[:, None], g.even(72)[None], h[:, None]))
        lid = np.array([(-8.0, -1.2), (-8.0, 0.25), (-8.35, 0.55), (-9.6, 0.55)] if nm == 'ferrule' else [(-103.6, 0.6), (-105.0, 0.6), (-106.0, -0.2), (-107.4, -2.2), (-108.6, -3.6)])      # it is closed towards the cross and round the pommel's stem
        S.skin(f'_{nm}_lid', g.point(lid[:, :1], g.even(72)[None], lid[:, 1:]))
        S(f'{nm} = _{nm} | add(_{nm}_lid) | mat("{nm}")')
        fer[nm] = (x0, x1)
    # the pommel
    jet = drop(S, 'jet', (-101.0, 0, 0), (-1, 0, 0), 32.0, 21.0, 16.6, n=40, k=26, mat='jet')
    tc = np.linspace(0.42 * math.pi, 0.18 * math.pi, 9)
    aa = np.arange(60) / 60 * 2 * math.pi
    lip = 0.75 + 0.55 * np.cos(5 * aa) ** 2                                     # a calyx: its rim runs up into five leaves
    cup = [jet(np.full(60, 0.18 * math.pi), aa, -0.3), jet(np.full(60, 0.19 * math.pi), aa, 2.6), jet(np.full(60, 0.25 * math.pi), aa, 2.3), jet(np.full(60, 0.32 * math.pi), aa, 1.7), jet(np.full(60, 0.37 * math.pi), aa, 1.3),
           jet(0.405 * math.pi + 0.018 * lip, aa, 1.0), jet(0.415 * math.pi + 0.02 * lip, aa, 0.55), jet(0.415 * math.pi + 0.02 * lip, aa, -0.3)]
    S.ring('_cup', np.array(cup))
    S('cup = _cup | mat("silver")')
    for i in range(5):
        t = np.linspace(0.36, 0.70, 18) * math.pi
        a0 = 2 * math.pi * i / 5 + math.pi / 2
        q = jet(t, a0 + 0.10 * np.sin(np.linspace(0, math.pi, 18)), 0.42)
        n_ = unit(jet(t, a0, 1.0) - jet(t, a0, 0.0))
        u = np.linspace(0, 1, 18)
        w = line([(0, 1.7), (0.25, 2.5), (0.5, 2.1), (0.75, 1.1), (0.9, 0.62), (0.96, 0.85), (1.0, 0.55)])(u)
        limb(S, f'claw{i}', q, 0.62 + 0.25 * np.exp(-((u - 0.96) / 0.05) ** 2), w, 0.34, 0.15, up=n_[9], mat='silver')
    return finished(S.build(preview=preview, view=view, keep=keep), b, jet=60, tear_r=60, tear_l=60, grip=50, cup=40, **{f'claw{i}': 45 for i in range(5)}), b, g, wires, fer


def recipe_widows_tear():
    import hard as H
    parts, b, g, wires, fer = widows_tear()

    def film(u, x, q, d, o, c, r, m, h):
        """What she coats it with dries dark and faintly green: it fills the groove, has crept out of it towards the point, and was wiped off everywhere else."""
        off = np.abs(o - d) / 2
        g_ = H.step(1.22, 0.85, off) * ease(15.5, 19, x) * (1 - ease(186, 199, x))
        w = ease(108, 214, x)
        edge = 0.60 * u.noise(11, 5, 91, ((1, 0, 0), 2.2)) + 0.40 * u.noise(2.6, 4, 92)
        level = edge + 0.42 * w - 0.045 * np.maximum(off - 1.0, 0) - 0.10 * H.step(2.4, 0.6, np.minimum(d, o))
        run = H.step(0.62, 0.70, level) * H.step(80, 130, x)
        rim = np.exp(-((level - 0.655) / 0.018) ** 2) * H.step(80, 130, x)
        a = np.clip(np.maximum(g_ * (0.70 + 0.28 * u.noise(6, 3, 93)), 0.62 * run * (0.65 + 0.5 * w)) + 0.32 * rim, 0, 0.94)
        tint = H.lerp((0.026, 0.050, 0.021), (0.0095, 0.0165, 0.0080), np.clip(g_ + 0.6 * rim, 0, 1)) * (0.75 + 0.5 * u.noise(2.0, 3, 94))[:, None]
        pale = 0.35 * g_ * H.step(0.62, 0.72, u.noise(1.1, 3, 95))                                       # crystals where it is thickest
        c = H.lerp(H.lerp(c, tint, a), (0.120, 0.150, 0.085), pale * 0.5)
        return c, H.lerp(r[:, None], (0.33 + 0.16 * pale)[:, None], 0.9 * a)[:, 0], np.clip(m * (1 - 0.80 * a), 0, 1), h * (1 - 0.6 * a) + 0.012 * a + 0.010 * rim

    x0, x1 = fer['ferrule']
    band = Relief(x0 - x1, g.girth)
    n = 12
    shape = lambda t: np.sin(t) * np.sin(t / 2) ** 1.5 / 0.703
    for i in range(n):
        v, t = (i + 0.5) * g.girth / n, np.linspace(0, math.pi, 25)
        p = (x0 - x1) * 0.5 + 2.35 * np.cos(t)                                  # u runs from the cross to the hand; the round end hangs towards the point
        band.stroke(np.stack([p, 0 * p + v], 1), np.interp(p[0] + (p[-1] - p[0]) * np.linspace(0, 1, 25), p[::-1], (1.62 * shape(t))[::-1]), 0.50, 0.6)
        band.stroke([[p[-1] - 0.1 + 0.25 * k, v + g.girth / n / 2 - 1.1 + 0.28 * k] for k in (0, 1)], 0.0, 0.0)
        for k in (-1.4, 0.0, 1.4):
            band.stroke([[(x0 - x1) * 0.5 + k, v + g.girth / n / 2]], 0.40, 0.30)
    lie = lambda t: (np.clip(x0 - t.p[:, 0], -1, 99), g.turn(t.p) * g.girth)
    black = H.wood('ebony', wear=0.12, oil=0.9, dents=0.0)

    def ebony(t):
        c, r, m, h = black(t)
        return c * 0.50, 0.30 + 0.45 * (r - 0.30), m, 0.5 * h
    metal = argent(spots=[((-4, 0, 18), 8), ((-6, 0, -18), 8), ((-118, 0, 10), 7)])
    looks = {'blade': ground(b, (0.55, 0.55, 0.545), rough=0.25, lay=84, grain=0.42, patina=0.30, warm=0.35, pits=0.04, tide=0.10, hone=0.95, double=True, scuffs=22, rubbed=46, damp=0.15, over=film),
             'silver': metal, 'ferrule': argent(0.6, 0.85, relief=band, at=lie), 'ferrule_back': metal, 'jet': jet_black(), 'ebony': ebony}
    return dict(parts=parts, looks=looks | {k: w.twisted(H.silver(0.45, 0.7, 0), 5.5) for k, w in wires.items()}, grip=(-56, 0.5), density={'blade': b.spread()}, fine=tuple(wires), grime=0.8,
                close=[dict(turn=(20, 0, 14), at=(-54, 0, 0), span=170, label='Gefäß: Ebenholz, Silber, Gagat'), dict(turn=(10, 0, 0), at=(62, 0, 0), span=150, label='Rinne mit dem Gift'),
                       dict(turn=(10, 0, 0), at=(188, 0, -14), span=110, label='Ort')])


# ------------------------------------------------------------------ Salazar's blade

def curl(at, r0, r1, a0, turns, way=1, power=0.9, n=60):
    """A volute in the plane: from radius r0 to r1 round `at`, starting at a0 (turns), way +1 or -1 round."""
    k = np.linspace(0, 1, n)
    r, a = r1 + (r0 - r1) * (1 - k) ** power, 2 * math.pi * (a0 + way * turns * k)
    return np.stack([at[0] + r * np.cos(a), at[1] + r * np.sin(a)], 1)


def smooth(P, n=24):
    """A curve through a few points of a plane, n points between any two."""
    return curve([tuple(p) for p in P], n)


def salazar_relief(g, x0, x1):
    """What the silversmith chased into Don Mateo's handle: on either side a vine that rolls up into three volutes with leaves in every corner, a scallop on the pommel, pearls down the back and the belly."""
    long, G = x0 - x1, g.girth
    R = Relief(long, G)
    bay, first = 24.6, 8.5
    for face, flip in ((0.5, 1), (0.0, -1)):
        c = face * G
        put = lambda P: np.stack([np.asarray(P)[:, 0], c + flip * np.asarray(P)[:, 1]], 1)
        def bough(p0, t0, p1, t1, n=26):                                        # a stem that leaves p0 along t0 and comes to p1 along t1
            k = np.linspace(0, 1, n)[:, None]
            d = 1.25 * np.linalg.norm(np.subtract(p1, p0))
            return (2 * k ** 3 - 3 * k ** 2 + 1) * p0 + (k ** 3 - 2 * k ** 2 + k) * unit(t0) * d + (3 * k ** 2 - 2 * k ** 3) * p1 + (k ** 3 - k ** 2) * unit(t1) * d

        def sprig(q0, m, t, L, big, lobes=True):                                # an acanthus leaf: one long lobe and a shorter one on either side of its foot
            q1, q2 = q0 + m * L * 0.55 + 0.10 * L * t, q0 + m * L * 0.86 + t * L * 0.34
            q = np.array([q0, q1, q2])
            q[:, 1], q[:, 0] = np.clip(q[:, 1], -14.3, 14.3), np.clip(q[:, 0], 8.6, first + 3 * bay - 0.6)
            if lobes:
                o = np.array([-m[1], m[0]])
                for e in (1, -1):
                    r = q0 + 0.16 * L * m
                    tip = r + 0.40 * L * m + e * 0.30 * L * o
                    if abs(tip[1]) < 14.5:
                        R.leaf(put(smooth([r, r + 0.24 * L * m + e * 0.10 * L * o, tip], 7)), 0.40 * big, 0.58)
            R.leaf(put(smooth(q, 9)), 0.66 * big, 0.78)
        last = None
        for i in range(3):
            w = 1 if i % 2 == 0 else -1                                         # which way it rolls
            at = np.array([first + bay * (i + 0.5), -0.8 * w])
            P = curl(at, 11.2, 3.9, 0.5, 1.50, -w, 1.05, 90)
            T = unit(np.gradient(P, axis=0))
            a0, t0 = last if last is not None else (np.array([9.6, -11.5 * w]), np.array([-0.35, 1.0 * w]))
            R.stroke(put(bough(a0, t0, P[2], T[2])), [1.05 if last is not None else 0.35, 1.05, 1.05], [0.80 if last is not None else 0.4, 0.80, 0.80])
            R.stroke(put(P[2:]), [1.05, 1.0, 0.85, 0.72, 0.60, 0.95], [0.80, 0.80, 0.74, 0.70])
            R.stroke(put([at]), 1.45, 0.95, 0.6)                                # a flower in its heart
            for k in range(6):
                q = at + 2.0 * np.array([math.cos(math.pi * k / 3 + i), math.sin(math.pi * k / 3 + i)])
                R.stroke(put([q]), 0.92, 0.68, 0.6)
            last = P[14], T[14]
            # leaves spring from the volute's back and fill the corners
            for f, d, L, big in ((0.09, 0.80, 7.4, 2.3), (0.235, 0.85, 7.6, 2.3), (0.33, 0.75, 7.0, 2.2), (0.425, 0.8, 7.0, 2.2), (0.53, 0.9, 6.4, 2.0), (0.62, 0.85, 5.0, 1.7)):
                j = int(f * 89)
                o = unit(P[j] - at)
                sprig(P[j] + 0.5 * o, unit(o * d + T[j] * 0.9), T[j], L, big)
            for f in (0.50, 0.62, 0.74):                                        # little ones inside
                j = int(f * 89)
                o = unit(at - P[j])
                R.leaf(put(smooth([P[j], P[j] + 1.5 * o + 1.2 * T[j], P[j] + 2.0 * o + 3.2 * T[j]], 7)), 0.85, 0.58)
        # the front: a row of upright leaves behind the collar
        for k in range(7):
            v = -12.9 + 4.3 * k
            R.leaf(put([(1.4, v), (4.0, v), (7.4, v)]), 1.75, 0.62)
        # the scallop on the pommel
        root = np.array([first + 3 * bay + 6.0, 0.0])
        for k in range(9):
            a = math.radians(-74 + 18.5 * k)
            d = np.array([math.cos(a), math.sin(a)])
            far = 23.0 - 8.5 * abs(math.sin(a)) ** 1.6
            R.stroke(put([root + 4.2 * d, root + far * d]), [0.45, 1.3, 2.35], [0.45, 0.80, 0.95, 0.70])
        R.stroke(put([root + (0.6, 0)]), 2.9, 0.90, 0.6)
        for k in (0.9, 2.6):
            R.stroke(put([(first + 3 * bay + k, -15.6), (first + 3 * bay + k, 15.6)]), 0.62, 0.66)
        for v in (-15.6, 15.6):                                                 # the vine's borders
            R.stroke(put([(0.6, v), (first + 3 * bay + 1.0, v)]), 0.55, 0.62)
    for v in (0.25 * G, 0.75 * G):
        for u in np.arange(2.4, first + 3 * bay, 3.15):
            R.stroke([[u, v]], 1.35, 0.80, 0.6)
    return R


def salazar_blade(preview=None, view='front', keep=None):
    """Don Mateo Salazar's knife: a broad curved Toledo blade with a clipped point, gold laid into its shoulder, and a handle of chased silver that his palm has worn soft."""
    S = M.Solids('salazar')
    clip = lambda x: ease(205, 226, x)

    def cut(x, w, t, s):
        g = ease(19.0, 27.0, x)
        hone = mix(1.1, np.minimum(1.5, 0.16 * w), g)
        shy = mix(t - 0.05, np.minimum(0.42, 0.5 * t), g)
        q = lambda mm: mm / w
        back = np.where(x < 200, 0.94 * t, mix(0.94 * t, 0.12, clip(x)))
        fals = np.minimum(mix(0.5, line([(200, 0.6), (228, 6.6), (262, 5.4), (285, 3.0), (302, 0.1)])(x), clip(x)), 0.40 * w)
        a, c = 4.2 + 0 * x, 10.6 + 0 * x                                         # the fuller lies under the back
        a, c = np.minimum(a, 0.42 * w), np.minimum(c, 0.50 * w)
        a, c = np.maximum(a, fals + 0.03 * w), np.maximum(c, np.maximum(a, fals + 0.03 * w) + 0.03 * w)
        run = mix(w - hone - 0.8, np.minimum(line([(0, 13.4), (60, 13.2), (150, 13.8), (230, 13.0), (302, 5.0)])(x), 0.56 * w), ease(17, 34, x))
        run = np.maximum(run, c + 0.03 * w)
        return [(0 * x, back), (q(fals), t), (q(a), t), (q(c), t), (q(run), t), (1 - hone / w, shy), (0 * x + 1, mix(2.3, 0.065, g))]

    edge = curve([(-8, 14.2, 'c'), (0, 14.2, 'c'), (18.0, 14.2), (20.0, 14.0), (22.5, 15.4), (28, 16.6), (70, 16.8), (130, 17.3), (190, 18.0), (228, 17.2), (258, 13.8), (280, 9.2), (294, 4.4), (300, 1.5), (302, 0.12, 'c')], 8)
    back = curve([(-8, 14.4, 'c'), (0, 14.4, 'c'), (60, 14.6), (130, 14.8), (190, 14.9), (208, 14.6), (222, 12.8), (240, 9.6), (262, 6.4), (283, 3.2), (296, 1.0), (302, 0.02, 'c')], 8)
    fuller = lambda x: 0.95 * ease(23, 30, x) * (1 - ease(186, 206, x))
    hollow = lambda x: 0.30 * ease(26, 60, x) * (1 - ease(230, 295, x))
    b = Drawn(302, back, edge, [(-8, 6.6), (0, 6.6), (80, 5.9), (170, 4.7), (230, 3.7), (275, 2.7), (295, 1.6), (302, 0.45)], cut,
              [(2, 0), (2, 0), (9, fuller, 0.62), (2, 0), (7, hollow), (1, 0)], mid=[(-8, 0), (0, 0), (60, 1.4), (130, 0.2), (200, -6.6), (260, -17.0), (302, -27.5)], stations=74,
              at=np.r_[np.linspace(16, 36, 18), np.linspace(184, 230, 20)], tip=60, parts=(112, 206), nicks=((168, 0.40, 1.3, 0.3), (206, 0.55, 1.6, -0.3), (211.5, 0.25, 0.8, 0.1)))
    b.solid(S)
    # the cross: a silver bar whose ends roll up, one to the blade and one to the hand
    arm = []
    for w in (1, -1):
        flat = np.stack([-5.0 + w * 1.6 * (np.linspace(0, 1, 16)) ** 2, w * np.linspace(0, 20.6, 16)], 1)
        end = flat[-1]
        roll = curl(end + [w * 5.3, 0.4 * w], 5.35, 1.95, 0.5 if w > 0 else 0.0, 1.02, -1, 0.95, 44)
        arm.append(np.concatenate([flat[:-1], roll[1:]]))
    path = np.concatenate([arm[1][::-1], arm[0][1:]])
    way = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
    mid = np.interp(0, [0], [np.interp(0, [0], [way[len(arm[1]) - 1]])])
    r = np.abs(way - mid) / (way[-1] / 2)
    deep = line([(0, 7.6), (0.14, 7.5), (0.24, 5.6), (0.40, 4.3), (0.62, 4.4), (0.85, 4.0), (1.0, 3.8)])(r)
    thin = line([(0, 4.5), (0.14, 4.4), (0.22, 3.2), (0.32, 2.0), (0.44, 1.35), (0.85, 0.95), (0.95, 1.25), (1.0, 1.10)])(r)
    limb(S, 'cross_', np.stack([path[:, 0], 0 * r, path[:, 1]], 1), deep, thin, np.minimum(deep, thin) * 0.40, 0.2, up=(0, 1, 0), wobble=0.02, seed=41, mat='silver')
    S.code[-1] = S.code[-1].replace('cross_ = ', '_cross = ')
    S('cross = _cross | cut(box(20, 6.68, 28.8) | move(6.6,0,0)) | mat("silver")')
    # the handle: one hollow casting of silver, chased all over, its end turned down behind the little finger
    x = np.linspace(-122.0, -9.0, 60)
    x = np.unique(np.r_[x, -122.0 + np.array([0.12, 0.5, 1.2, 2.4, 4.0])])
    f = [line(q)(x) for q in ([(-122, 8.6), (-112, 6.6), (-98, 3.4), (-82, 0.8), (-62, -0.4), (-40, -0.6), (-22, -0.2), (-9, 0)], [(-122, 15.4), (-108, 15.2), (-94, 13.6), (-80, 12.9), (-60, 13.6), (-44, 14.0), (-24, 12.9), (-9, 12.3)],
                              [(-122, 10.6), (-108, 10.3), (-92, 9.4), (-76, 9.2), (-56, 9.8), (-42, 10.0), (-24, 9.2), (-9, 8.7)])]
    cap = np.sqrt(np.clip(1 - (np.clip(-108.0 - x, 0, 14.0) / 14.05) ** 2, 0, 1))
    g = Grip(np.stack([x, f[0], f[1] * cap, f[2] * cap], 1), 2.3)
    R = salazar_relief(g, -11.6, -122.0)
    xs = np.unique(np.r_[np.linspace(-108, -11.6, 84), -122.0 + 14.0 * (1 - np.cos(np.linspace(0.05, math.pi / 2, 16)))])
    n = 76
    u = np.arange(n) / n
    lift = R((-11.6 - xs)[:, None], u[None] * g.girth, True) * ease(-122.0, -119.0, xs)[:, None] * ease(-11.6, -13.0, xs)[:, None]
    S.skin('_handle', g.point(xs[:, None], g.even(n)[None], lift))
    S('handle = _handle | mat("handle")')
    roped(S, 'collar', -10.4, 1.7, 13.7, 10.1, 24, mat='silver')
    q = g.point(np.array([-121.3]), np.array([0.0]))[0]
    peen(S, 'button', -121.4, 4.0, 2.3, at=(0, float(g.f[0](-121.4))), scale=(0.95, 1.15), seed=44, mat='silver')
    return finished(S.build(preview=preview, view=view, keep=keep), b, handle=66), b, g, R


def recipe_salazar():
    import hard as H
    from sabres import Ornament
    parts, b, g, R = salazar_blade()
    art = Ornament()                                                            # gold laid into the shoulder of the blade: mm along it, mm from its middle line towards the edge
    for x, w in ((1.9, 0.55), (3.3, 0.32), (16.9, 0.32), (18.3, 0.55)):
        art.stroke([(x, -12.7), (x, 12.5)], w)
    art.ring((10.1, 0), 2.7, 0.55).ring((10.1, 0), 0.75, 0.9)
    for i in range(12):
        d = np.array([math.cos(math.pi * i / 6), math.sin(math.pi * i / 6)])
        art.leaf(np.array([10.1, 0]) + 3.0 * d, np.array([10.1, 0]) + (5.5 if i % 3 else 5.9) * d, 0.95)
    for k in (-1, 1):
        art.spiral((10.1, 9.0 * k), 3.1, math.radians(-90 * k), k, 1.25, 0.50)
        art.leaf((7.4, 7.0 * k), (4.6, 11.6 * k), 1.35, 0.12 * k).leaf((12.8, 7.0 * k), (15.6, 11.6 * k), 1.35, -0.12 * k)

    def gold(u, x, q, d, o, c, r, m, h):
        """Hammered into cuts and burnished flat; a thumb has rubbed it thin where it lies on the shoulder."""
        on = np.nonzero((x > 0.2) & (x < 21.0))[0]
        if len(on):
            p = np.stack([x[on], u.p[on, 2]], 1)
            e = art.near(p).astype(np.float32)
            soft = max(0.07, 0.75 * u.mm)
            k = H.step(soft, -soft, e) * (1 - 0.35 * H.step(0.56, 0.72, u.noise(2.4, 4, 71)[on]))
            line_ = np.exp(-((e - 0.06) / 0.10) ** 2)
            c, r, m, h = (np.array(q_, np.float32) for q_ in (c, r, m, h))
            c[on] = H.lerp(c[on] * (1 - 0.42 * line_)[:, None], np.float32((0.93, 0.64, 0.25)) * (0.90 + 0.2 * u.noise(1.5, 3, 72)[on])[:, None], k)
            r[on], m[on], h[on] = r[on] + (0.24 - r[on]) * k, m[on] + (1 - m[on]) * k, h[on] + 0.018 * k
        return c, r, m, h

    palm = [((-60, 0, 12), 24), ((-60, 0, -12), 20), ((-92, 0, 14), 16), ((-30, 0, -12), 15), ((-24, 8, 8), 11)]
    lie = lambda t: (-11.6 - t.p[:, 0], g.turn(t.p) * g.girth)
    metal = argent(0.7, 0.75, spots=[((-6, 0, 24), 9), ((-4, 0, -24), 9)])
    return dict(parts=parts, looks={'blade': ground(b, (0.55, 0.548, 0.54), rough=0.27, lay=84, grain=0.55, patina=0.28, warm=0.35, pits=0.03, tide=0.10, hone=1.3, scuffs=34, rubbed=60, damp=0.10, over=gold),
                                    'silver': metal, 'handle': argent(0.65, 0.85, 0.40, palm, R, lie, True, rough=0.25)},
                grip=(-58, 0), density={'blade': b.spread(0.92), 'handle': 1.25}, grime=0.7,
                close=[dict(turn=(18, 0, 14), at=(-58, 0, 0), span=175, label='Griff aus getriebenem Silber'), dict(turn=(10, 0, 0), at=(22, 0, 0), span=95, label='Gold im Klingenansatz'),
                       dict(turn=(8, 0, 0), at=(236, 0, -14), span=150, label='Ort mit Rückenschneide')])


# ------------------------------------------------------------------ El Médico's scalpel

def scalpel(preview=None, view='front', keep=None):
    """The largest of El Médico's seven: a bellied blade no longer than a finger's end, a silver bolster, a handle of ivory cut in fine checks where three fingers hold it, its end
    thinned to a blunt spatula for parting what should not be cut. The other six are the same thing, smaller."""
    S = M.Solids('scalpel')

    def cut(x, w, t, s):
        g = ease(3.0, 14.0, x)
        hone = mix(0.55, np.minimum(0.62, 0.13 * w), g)
        shy = mix(0.60 * t, np.minimum(0.15, 0.5 * t), g)
        run = mix(w - hone - 0.35, 0.34 * w, g)
        return [(0 * x, mix(0.55 * t, 0.80 * t, g)), (np.minimum(0.30, 0.1 * w) / w, t), (run / w, t), (1 - hone / w, shy), (0 * x + 1, mix(0.42 * t, 0.035, g))]

    edge = curve([(-8, 2.5, 'c'), (0, 2.5, 'c'), (4.5, 2.4), (8.5, 2.7), (13, 4.2), (19, 5.8), (27, 6.4), (36, 5.4), (44, 2.9), (50, -0.4), (53.2, -2.7), (54, -3.35, 'c')], 9)
    back = curve([(-8, 2.5, 'c'), (0, 2.5, 'c'), (6, 2.5), (13, 3.0), (26, 3.55), (42, 3.6), (54, 3.45, 'c')], 9)
    hollow = lambda x: 0.12 * ease(12, 24, x) * (1 - ease(40, 53, x))
    b = Drawn(54, back, edge, [(-8, 3.4), (0, 3.4), (7, 3.0), (14, 2.2), (30, 1.8), (45, 1.3), (54, 0.4)], cut, [(1, 0), (2, 0), (7, hollow), (1, 0)], stations=44, at=np.linspace(2, 16, 14), tip=20, parts=())
    b.point = 0.12                                                              # it ends in a point that pricks
    b.solid(S)
    g = Grip([(-112, 0, 4.7, 0.85), (-108, 0, 5.3, 1.05), (-100, 0, 5.6, 1.55), (-88, 0, 5.3, 2.55), (-72, 0, 4.75, 3.05), (-52, 0, 4.55, 3.15), (-30, 0, 4.95, 3.25), (-14, 0, 4.75, 3.05), (-3, 0, 4.1, 2.75)], 3.1)
    xs = np.unique(np.r_[np.linspace(-108, -10.4, 46), -112 + 4.6 * (1 - np.cos(np.linspace(0.10, math.pi / 2, 12)))])
    cap = np.sqrt(np.clip(1 - (np.clip(-107.4 - xs, 0, 4.6) / 4.62) ** 2, 0, 1))[:, None]
    P = g.point(xs[:, None], g.even(48)[None])
    mid = P.mean(1, keepdims=True)
    S.skin('_handle', mid + (P - mid) * np.stack([1 + 0 * cap, 0.35 + 0.65 * cap, cap], -1))
    S('handle = _handle | mat("ivory")')
    # the bolster: a turned knob to the blade, a band with a groove, a scalloped lip over the ivory
    aa = g.even(64)
    x_ = np.array([-2.2, -2.2, -2.6, -3.4, -4.3, -4.9, -5.6, -5.9, -6.6, -11.2, -11.9, -12.6, -12.9, -12.9])
    h_ = np.array([-2.2, -0.9, 0.05, 0.62, 0.55, 0.05, 0.0, 0.42, 0.55, 0.55, 0.95, 0.90, 0.45, -0.4])
    lip = 0.55 * np.abs(np.cos(4 * np.arange(64) / 64 * 2 * math.pi / 2)) ** 1.5
    X = x_[:, None] - np.where(np.arange(14)[:, None] > 9, lip[None], 0.0)
    Q = g.point(X, aa[None], h_[:, None])
    Q[0], Q[-1] = Q[1] + (Q[1].mean(0) - Q[1]) * 0.45, Q[-2] + (Q[-2].mean(0) - Q[-2]) * 0.12       # solid: the ivory ends inside it
    S.skin('_bolster', Q[::-1])
    S('bolster = _bolster | mat("silver")')
    for i, x in enumerate((-19.5, -27.5)):                                       # the tang's two silver pins, filed flush
        for s in (-1, 1):
            y = float(g.point(np.array([x]), np.array([0.0]))[0, 1])
            S(f'pin{i}{"lr"[(s + 1) // 2]} = revolve([(0,-1),(1.12,-1),(1.12,0.05),(1.02,0.13),(0.7,0.18),(0,0.2)], segs=36) | rot({-90 * s},0,0) | move({x},{s * y:.3f},0) | mat("silver")')
    return finished(S.build(preview=preview, view=view, keep=keep), b, handle=70, bolster=38), b, g


def checked(painter, g, x0, x1, pitch=0.95, deep=0.085):
    """Fine checks cut into a handle between x0 and x1, on its two flats: two sets of grooves that cross, dirt of years in every one."""
    from hard import lerp, step
    def f(t):
        c, r, m, h = painter(t)
        x, z = t.p[:, 0], t.p[:, 2]
        room = np.minimum(np.minimum(x - x0, x1 - x), 0.72 * np.interp(x, np.linspace(g.x0, g.x1, 60), g.f[1](np.linspace(g.x0, g.x1, 60))) - np.abs(z)) * (np.abs(t.n[:, 1]) > 0.5)
        k = lambda a: np.abs(((x * math.cos(a) + z * math.sin(a)) / pitch) % 1.0 - 0.5) * 2
        v = np.minimum(k(math.radians(57)), k(math.radians(-57)))                # 0 in a groove, 1 on the diamond's point
        on = step(-0.02, 0.10, room)
        line_ = np.exp(-((room - 0.05) / 0.16) ** 2)
        cutin = on * (1 - step(0.05, 0.62, v))
        c = lerp(c, (0.075, 0.046, 0.024), np.clip(0.62 * cutin + 0.45 * line_, 0, 0.8))
        return c, r + 0.12 * cutin, m, h - deep * cutin * (0.7 + 0.5 * t.noise(3, 3, 81)) - 0.03 * line_
    return f


def recipe_scalpel():
    import hard as H
    parts, b, g = scalpel()
    ivory = H.bone((0.66, 0.585, 0.435), polish=0.85)
    metal = argent(0.6, 0.6, 0.30, rough=0.22, scratch=14)
    return dict(parts=parts, looks={'blade': ground(b, (0.60, 0.60, 0.595), rough=0.19, lay=86, grain=0.40, patina=0.10, warm=0.2, pits=0.0, tide=0.12, hone=0.6, scuffs=12, rubbed=26, damp=0.12),
                                    'ivory': checked(ivory, g, -48.0, -33.0), 'silver': metal}, grip=(-40, 0), density={'blade': 1.2, 'bolster': 1.35}, size=1024, grime=0.45,
                close=[dict(turn=(16, 0, 12), at=(-30, 0, 0), span=92, label='Griff: Elfenbein, Silber'), dict(turn=(10, 0, 0), at=(27, 0, 0), span=66, label='Klinge')])


RECIPES = {'Dagger': recipe_dagger, 'GreatCleaver': recipe_great_cleaver, 'ParryingDagger': recipe_parrying, 'RitualCleaver': recipe_ritual_cleaver, 'SalazarBlade': recipe_salazar,
           'Scalpel': recipe_scalpel, 'ThrowingKnife': recipe_throwing, 'TwinShortsword': recipe_shortsword, 'WidowsTear': recipe_widows_tear}

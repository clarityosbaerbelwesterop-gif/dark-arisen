"""Hafted: axes, hammers, maces and polearms of docs/design/physics/combat_physics.md 10.2-10.4 and the boss documents, each from its own design.

Script frame, millimetres: x along the haft with 0 at the butt, z towards the edge, the hammer face or the point, the right side on -y.

  Shaft     a haft of changing oval or faceted sections on a line that strays as split wood does; everything that sits on it asks it for its surface
  langet, collar, cup, rivets, wedges      what holds a head on a haft
  Head      a forged axe head: two cheeks over one grid from the eye to the edge, a bevel with a crease of its own, nicks, an eye the haft goes through
  block     forged blocks along z with faceted sections: polls, hammer faces, beaks
  iron      the painter of a forged head: hammered and black at the eye, ground at the bit, honed at the edge
  hands     darkens and polishes a wood where it is held"""
import math

import numpy as np

import marmor as M
from marmor import curve, pts                                                   # noqa: F401
from pieces import along, bar, cord, ease, strap, strip, turned, unit, wound   # noqa: F401


# ------------------------------------------------------------------ sections and shafts

def oval(n=28, power=2.2, facets=0, corner=1.05):
    """The angles of a section and a function f -> unit (across, up) points: a superellipse for f = 0, a polygon with `facets` flats and broken corners for f = 1."""
    if facets:
        w = 2 * math.pi / facets
        e = 0.13 * w
        t = np.sort(np.concatenate([[k * w, k * w + w / 2 - e, k * w + w / 2 + e] for k in range(facets)]))
    else:
        t = np.arange(n) / n * 2 * math.pi
    c, s = np.cos(t), np.sin(t)
    o = np.stack([np.sign(c) * np.abs(c) ** (2 / power), np.sign(s) * np.abs(s) ** (2 / power)], 1)
    if not facets:
        return t, lambda f: np.broadcast_to(o, np.shape(f) + o.shape)
    r = np.minimum(1 / np.cos((t + w / 2) % w - w / 2), corner)
    g = np.stack([r * c, r * s], 1)
    return t, lambda f: o + (g - o) * np.asarray(f, float)[..., None, None]


class Shaft:
    def __init__(self, rows, wander=0.0, seed=1, power=2.2, n=28, per=10.0, facets=0, dents=0, dent=0.7, rake=(0, 0), corner=1.05, flats=0.0):
        """rows: (x, z of its middle, half height, half width[, how far the facets show]). wander: mm it strays from the line, nothing at the last row (there sits the
        head). dents: how many knocks; dent: their depth. rake: degrees by which the two end faces are cut askew.
        flats: mm by which the drawknife's long narrow flats show on a round haft."""
        from scipy.interpolate import PchipInterpolator
        r = np.asarray([tuple(q) + (0.0,) * (5 - len(q)) if not facets else tuple(q) + (1.0,) * (5 - len(q)) for q in rows], float)
        self.r = r[np.argsort(r[:, 0])]
        self.f = PchipInterpolator(self.r[:, 0], self.r[:, 1:])
        self.x0, self.x1 = self.r[0, 0], self.r[-1, 0]
        g = np.random.default_rng(seed)
        self.wander, self.ph = wander, g.uniform(0, 6.28, (2, 3))
        self.t, self.sec = oval(n, power, facets, corner)
        self.power, self.rake = power, rake
        self.flats, self.fl = flats, g.uniform(0, 6.28, 6)
        self.dents = [(g.uniform(self.x0 + 30, self.x1 - 60), g.uniform(0, 6.28), dent * g.uniform(0.5, 1.0), g.uniform(5, 11)) for _ in range(dents)]
        x = np.concatenate([np.linspace(self.x0, self.x1, int((self.x1 - self.x0) / per) + 1), self.r[:, 0], *[[d[0] + q * d[3] for q in (-1.4, -0.7, 0, 0.7, 1.4)] for d in self.dents]])
        x = np.unique(np.round(x[(x >= self.x0) & (x <= self.x1)], 3))
        self.x = np.array([x[0]] + [b for a, b in zip(x[:-1], x[1:]) if b - a > 0.4 or b in self.r[:, 0]])
        y, z, a, b, _ = self.at(self.x)
        self.g = dict(x=self.x, y=y, z=z, a=a, b=b, power=power)                # what pieces.cord(), strap(), wire() and wound() need

    def at(self, x):
        """Middle (y, z), half height, half width and faceting at x."""
        x = np.clip(np.asarray(x, float), self.x0, self.x1)
        z, a, b, f = np.moveaxis(self.f(x), -1, 0)
        L = self.x1 - self.x0
        u, q = (x - self.x0) / L * 2 * math.pi, self.wander * ease(self.x1 - 0.12 * L, self.x1 - 0.45 * L, x)
        dy, dz = (sum(q / w * np.sin(u * w * 0.8 + p) for w, p in zip((1.0, 2.3, 4.1), ph)) for ph in self.ph)
        return dy, z + dz, a, b, f

    def rings(self, x, grow=0.0, rake=False):
        """Sections at x, grown outwards: float[len(x), n, 3]."""
        x = np.atleast_1d(np.asarray(x, float))
        y, z, a, b, f = self.at(x)
        e = self.sec(f)
        grow = np.broadcast_to(grow, x.shape)
        d = np.zeros((len(x), len(self.t)))
        for X, T, deep, w in self.dents:
            s = (self.t[None] - T + math.pi) % (2 * math.pi) - math.pi
            d += deep * np.exp(-((x[:, None] - X) / w) ** 2 - (s * 14 / w) ** 2)
        if self.flats:                                                          # nine cuts round the haft, each wandering and coming to an end somewhere
            p = self.t[None] * 9 / 2 + self.fl[0] + 0.5 * np.sin(x[:, None] / 61 + self.fl[1]) + 0.35 * np.sin(x[:, None] / 27 + self.fl[2] + self.t[None])
            d += self.flats * np.cos(p) ** 4 * (0.55 + 0.45 * np.sin(x[:, None] / 43 + self.fl[3] + 2 * self.t[None]))
        q = np.stack([np.broadcast_to(x[:, None], d.shape), y[:, None] + e[..., 0] * (b[:, None] - d) + np.cos(self.t) * grow[:, None],
                      z[:, None] + e[..., 1] * (a[:, None] - d) + np.sin(self.t) * grow[:, None]], -1)
        if rake:
            for end, deg in zip((self.x0, self.x1), self.rake):
                q[..., 0] += math.tan(math.radians(deg)) * (q[..., 2] - z[:, None]) * np.clip(1 - np.abs(x - end) / 14, 0, 1)[:, None]
        return q

    def solid(self, S, name='haft', mat='wood', more=''):
        S.skin('_' + name, self.rings(self.x, rake=True))
        S(f'{name} = _{name}{more} | mat("{mat}")')
        return self

    def flank(self, x, s, side):
        """Points of its surface on one side ('-y', '+y', '+z', '-z'), s mm off the middle line of that side; x, s: arrays of one shape. And the outward direction."""
        x, s = np.broadcast_arrays(np.asarray(x, float), np.asarray(s, float))
        k = 1 if side[1] == 'y' else 2
        sg = 1 if side[0] == '+' else -1
        out = np.empty(x.shape + (3,))
        for X in np.unique(x):
            r = self.rings([X])[0]
            y, z, *_ = self.at(X)
            mid = np.array([X, y, z])
            on = (r[:, k] - mid[k]) * sg > -1e-6
            p = r[on][np.argsort(r[on][:, 3 - k])]
            m = x == X
            out[m, 0], out[m, 3 - k] = X, mid[3 - k] + s[m]
            out[m, k] = np.interp(mid[3 - k] + s[m], p[:, 3 - k], p[:, k])
        n = np.zeros(3)
        n[k] = sg
        return out, n


def langet(S, name, k, side, rows, thick=2.2, sink=1.4, mat='steel', per=6.0, wob=0.25, seed=1, crown=0.0):
    """A strap of iron lying on a side of the shaft and let into it: rows (x, half width). wob: how unevenly the smith drew it out."""
    r = np.asarray(rows, float)
    r = r[np.argsort(r[:, 0])]
    x = np.unique(np.concatenate([np.linspace(r[0, 0], r[-1, 0], max(4, int((r[-1, 0] - r[0, 0]) / per))), r[:, 0]]))
    w = np.interp(x, r[:, 0], r[:, 1])
    g = np.random.default_rng(seed)
    p = g.uniform(0, 6.28, 4)
    a, b = (w + wob * np.sin(x / 11 + p[i]) + 0.6 * wob * np.sin(x / 4.3 + p[i + 2]) for i in (0, 1))
    q = np.array([-1, -0.84, -0.42, 0, 0.42, 0.84, 1])
    s = np.where(q[None] < 0, q[None] * a[:, None], q[None] * b[:, None])
    s[:, 1], s[:, -2] = -np.maximum(a - 1.1, a * 0.5), np.maximum(b - 1.1, b * 0.5)      # the chamfer along its edges
    top, n = k.flank(x[:, None] + 0 * s, s, side)
    h = thick * np.array([0.42, 1, 1 + crown, 1 + 1.3 * crown, 1 + crown, 1, 0.42]) + 0.10 * np.sin(x[:, None] / 7 + p[0] + q * 2)
    low, _ = k.flank(x[:, None] + 0 * s[:, ::3], s[:, ::3], side)
    S.skin('_' + name, np.concatenate([top + h[..., None] * n, (low - sink * n)[:, ::-1]], 1))
    S(f'{name} = _{name} | mat("{mat}")')


def leaf(x0, x1, w0, w1, tip=16.0, back=1.2, neck=0.0):
    """rows for langet(): from x0 (at the head, half width w0) to x1 (its end, w1) with a rounded point `tip` long; neck: a waist before the tip."""
    s = 1 if x1 > x0 else -1
    u = np.linspace(0, 1, 9)
    q = [(x0, w0)] + [(x0 + (x1 - s * tip - x0) * v, w0 + (w1 - w0) * v - neck * math.exp(-((v - 0.93) / 0.05) ** 2)) for v in np.linspace(0.05, 0.985, 24)]
    return q + [(x1 - s * tip * (1 - v), max(0.8, w1 * back ** math.sin(math.pi * v) * math.sqrt(max(0.0, 1 - v ** 2.2)))) for v in u]


def rivets(S, name, spots, r=3.2, h=1.6, seed=1, mat='steel', n=14, sink=1.5):
    """Peened heads, one part of many: spots [(place on the surface, outward direction), ...]. No two are alike."""
    g = np.random.default_rng(seed)
    v, f = [], []
    prof = [(1.0, None), (1.0, 0.10), (0.93, 0.46), (0.72, 0.80), (0.42, 0.98)]
    t = np.arange(n) / n * 2 * math.pi
    for at, d in spots:
        d = unit(np.asarray(d, float) + g.normal(0, 0.03, 3))
        a = unit(np.cross(d, (0.3, 0.2, 0.9) if abs(d[2]) < 0.8 else (1, 0, 0)))
        b = np.cross(d, a)
        R, H_ = r * g.uniform(0.92, 1.08), h * g.uniform(0.85, 1.1)
        p = g.uniform(0, 6.28, 3)
        o = 1 + 0.035 * np.sin(2 * t + p[0]) + 0.025 * np.sin(3 * t + p[1]) + 0.02 * np.sin(5 * t + p[2])
        lean = g.normal(0, 0.10, 2)
        base = sum(len(q) for q in v)
        for q, z in prof:
            up = -sink if z is None else H_ * z + (lean[0] * np.cos(t) + lean[1] * np.sin(t)) * q * H_ * (0 if z is None else z)
            v.append(np.asarray(at, float) + (R * q * o * np.cos(t))[:, None] * a + (R * q * o * np.sin(t))[:, None] * b + np.broadcast_to(up, t.shape)[:, None] * d)
        m = len(prof)
        f += [(base + i * n + j, base + i * n + (j + 1) % n, base + (i + 1) * n + (j + 1) % n, base + (i + 1) * n + j) for i in range(m - 1) for j in range(n)]
        f += [tuple(base + j for j in range(n))[::-1], tuple(base + (m - 1) * n + j for j in range(n))]
    S.mesh('_' + name, np.concatenate(v), f)
    S(f'{name} = _{name} | mat("{mat}")')


def collar(S, name, k, profile, mat='steel', wob=0.0, seed=1, bulge=(0.0, 0.0)):
    """A ring round the shaft that fits its section: profile [(x, how far it stands off the wood), ...], a closed loop. bulge: (half width, height) of a strap on either side
    of the shaft that it is hammered down over."""
    p = np.asarray(profile, float)
    g = np.random.default_rng(seed).uniform(0, 6.28, 3)
    q = np.stack([k.rings([x], h)[0] for x, h in p])
    if bulge[1]:
        for i, (x, h) in enumerate(p):
            if h > 0:
                y, z, *_ = k.at(x)
                q[i, :, 1] += np.sign(q[i, :, 1] - y) * bulge[1] * ease(bulge[0] + 3.5, bulge[0] - 0.5, np.abs(q[i, :, 2] - z))
    if wob:
        q[..., 0] += wob * (np.sin(k.t + g[0]) + 0.6 * np.sin(2 * k.t + g[1]))
    S.ring('_' + name, q)
    S(f'{name} = _{name} | mat("{mat}")')


def band(x0, x1, thick=2.0, soft=0.8, sink=1.0):
    """The profile of a plain forged ring with broken edges, for collar()."""
    return [(x0, -sink), (x0, thick - soft), (x0 + soft, thick), (x1 - soft, thick), (x1, thick - soft), (x1, -sink)]


def cup(S, name, k, rows, mat='steel'):
    """A shoe over an end of the shaft: rows (x, how far it stands off, share of the shaft's section left, 1 = all)."""
    q = []
    for r in rows:
        x, h, part = (tuple(r) + (1.0,))[:3]
        a = k.rings([x], h)[0]
        a[:, 0] = x
        y, z, *_ = k.at(x)
        a[:, 1], a[:, 2] = y + (a[:, 1] - y) * part, z + (a[:, 2] - z) * part
        q.append(a)
    S.skin('_' + name, np.array(q))
    S(f'{name} = _{name} | mat("{mat}")')


def many(S, name, skins):
    """Several closed skins (each float[sections, corners, 3]) as one solid of separate pieces: Marmor takes only some thirty files to a script."""
    v, f, base = [], [], 0
    for q in skins:
        k, n, _ = q.shape
        g = [(i * n + j, i * n + (j + 1) % n, (i + 1) * n + (j + 1) % n, (i + 1) * n + j) for i in range(k - 1) for j in range(n)] + [tuple(range(n))[::-1], tuple((k - 1) * n + j for j in range(n))]
        p = q.reshape(-1, 3) - q.reshape(-1, 3).mean(0)
        out = sum(np.dot(p[o[0]], np.cross(p[o[i]], p[o[i + 1]])) for o in g for i in range(1, len(o) - 1)) > 0
        f += [tuple(base + i for i in (o if out else o[::-1])) for o in g]
        v.append(q.reshape(-1, 3))
        base += k * n
    S.mesh(name, np.concatenate(v), f)


def gouge(P, N, width=1.5, depth=0.5, fade=0.12):
    """The skin of a chisel's V along any surface, to be cut away with gouged(): P: its places (n, 3), N: the outward directions there; it runs out at both ends over
    `fade` of its length."""
    P, N = np.asarray(P, float), unit(N)
    u = _run(P)[0]
    d = depth * np.minimum(ease(-0.3 * fade, fade, u), ease(1 + 0.3 * fade, 1 - fade, u))[:, None]
    B = unit(np.cross(unit(np.gradient(P, axis=0)), N)) * width / 2
    up = 0.6 * depth
    k = 1 + up / depth
    return np.stack([P - d * N, P + up * N + k * B, P + up * N - k * B], 1)


def gouged(S, skins):
    """Text that cuts them all, for the pipe that makes the solid. None may touch another."""
    name = f'_gouge{len(S.code)}'
    many(S, name, skins)
    return f' | cut({name})'


def hacks(S, k, spots, seed=1):
    """Text that cuts what blades and rails left in a haft, for Shaft.solid(more=...): spots (x, angle round it, depth, width, lean in degrees)."""
    out = []
    g = np.random.default_rng(seed)
    for x, ang, deep, wide, lean in spots:
        y, z, a, b, _ = k.at(x)
        j = int(np.argmin(np.abs((k.t - math.radians(ang) + math.pi) % (2 * math.pi) - math.pi)))
        p = k.rings([x])[0][j]
        n = unit(np.array([0, math.cos(k.t[j]) * a, math.sin(k.t[j]) * b]))
        ax = np.array([math.cos(math.radians(lean)), 0, 0]) + math.sin(math.radians(lean)) * np.cross(n, (1, 0, 0))
        side = np.cross(n, ax)
        tri = [(-wide / 2, 0.8), (wide / 2, 0.8), (wide * g.uniform(-0.3, 0.3), -deep)]
        out.append(np.stack([np.stack([p + ax * u + n * (v if v > 0 else v * f) + side * w for u, v in tri]) for w, f in ((-14.0, 0.5), (g.uniform(-3, 3), 1.0), (14.0, 0.4))]))
    return gouged(S, out)


def wedges(S, k, x, turn=4.0, out=0.7, iron=True):
    """The end of the haft at x, spread in the eye by a wooden wedge along the oval and an iron one across it."""
    y, z, a, b, _ = k.at(x)
    S(f'wedge = box(16,{0.26 * b:.3f},{1.72 * a:.3f}) | rot({turn},0,0) | move({x - 8 + out:.3f},{y + 0.06 * b:.3f},{z:.3f}) | bevel("sharp", 0.25, 1) | mat("wedge")')
    if iron:
        S(f'iron_wedge = box(14,{1.25 * b:.3f},2.0) | rot({turn * 2.2 - 14:.2f},0,0) | move({x - 7 + out * 1.6:.3f},{y - 0.05 * b:.3f},{z + 0.30 * a:.3f}) | bevel("sharp", 0.3, 1) | mat("steel")')


def over(g, d):
    """What handle() or Shaft.g says about a shaft, d mm further out: for something wound over a winding."""
    return g | {'a': g['a'] + d, 'b': g['b'] + d}


def rounded(x, z, a, b, r=5.0, to=1, steps=5, lens=1.0):
    """Rows of a Shaft for an end at x whose rim is rounded with radius r; to: the side its end lies on (1: the head's end). lens: how much further than r it falls in."""
    t = np.linspace(0, math.pi / 2, steps)
    return [(x - to * r * (1 - math.sin(q)), z, a - r * lens * (1 - math.cos(q)), b - r * lens * (1 - math.cos(q))) for q in t]


def block(S, name, rows, n=32, power=5.0, facets=0, corner=1.08, x=0.0):
    """A forged block along z: rows (z, half its length along x, half its thickness, x of its middle, facets 0..1). The solid is called _name, to be joined on."""
    r = [tuple(q) + (0.0, 1.0)[len(q) - 3:] for q in rows]
    t, sec = oval(n, power, facets, corner)
    q = []
    for z, a, b, m, f in r:
        e = sec(np.array(f))
        q.append(np.stack([x + m + e[:, 1] * a, e[:, 0] * b, np.full(len(t), z)], 1))
    S.skin('_' + name, np.array(q))


def prong(S, name, path, thick, high, corner=0.26, swell=0.06, twist=0.0, mat='iron'):
    """A forged four-sided spike or hook along a path in (x, z): half its thickness (y) and half its height in the plane of the path, one number or [(way 0..1, mm), ...].
    corner: how much of its smaller side is broken off the edges, a number or a table; swell: how far its sides belly out; twist: degrees it is turned about itself, a table."""
    p = np.asarray(path, float)
    u = _run(p)[0]
    a, b, c, w = (np.full(len(p), q, float) if np.isscalar(q) else along(q, u) for q in (thick, high, corner, twist))
    T = unit(np.gradient(p, axis=0))
    U = np.stack([-T[:, 1], 0 * u, T[:, 0]], 1)
    e, m = c * np.minimum(a, b), 1 + swell
    ring = [(m * a, 0 * b), (a, b - e), (a - e, b), (0 * a, m * b), (e - a, b), (-a, b - e), (-m * a, 0 * b), (-a, e - b), (e - a, -b), (0 * a, -m * b), (a - e, -b), (a, e - b)]
    w = np.radians(w)
    q = np.stack([np.stack([p[:, 0], 0 * u, p[:, 1]], 1) + (y * np.cos(w) - h * np.sin(w))[:, None] * np.array([0, 1.0, 0]) + (y * np.sin(w) + h * np.cos(w))[:, None] * U for y, h in ring], 1)
    S.skin('_' + name, q)
    S(f'{name} = _{name} | mat("{mat}")')


def settle(Q, own, r, C=0.0, rounds=200, closed=True, floor=1.0):
    """Cords that lie over and under each other pushed apart until none cuts into another. Q: places (along the haft, round it, above it) in mm, own: which cord a place
    belongs to (its places in order); C: the way round the haft."""
    from scipy.spatial import cKDTree
    Q = np.array(Q, float)
    Q0 = Q.copy()
    ids = [np.flatnonzero(own == i) for i in np.unique(own)]
    at = np.empty(len(Q), int)
    for i in ids:
        at[i] = np.arange(len(i))
    size = np.array([len(i) for i in ids])[np.searchsorted(np.unique(own), own)]
    d0 = 2.24 * r                                                               # measured from place to place (r apart); between two places they come a little closer
    for it in range(rounds):
        W = Q.copy()
        if C:
            W[:, 1] %= C
            W[W[:, 1] >= C, 1] = 0.0
        t = cKDTree(W, boxsize=[0, C, 0] if C else None)
        i, j = t.query_pairs(d0, output_type='ndarray').T
        gap = np.abs(at[i] - at[j])
        if closed:
            gap = np.minimum(gap, size[i] - gap)
        ok = (own[i] != own[j]) | (gap > 6)
        i, j = i[ok], j[ok]
        d = Q[i] - Q[j]
        if C:
            d[:, 1] -= C * np.round(d[:, 1] / C)
        L = np.maximum(np.linalg.norm(d, axis=1), 1e-6)
        if not len(L) or L.min() > 2.15 * r:
            break
        push = d / L[:, None] * ((d0 - L) * 0.5)[:, None]
        mv, n = np.zeros_like(Q), np.zeros(len(Q))
        np.add.at(mv, i, push); np.add.at(mv, j, -push)
        np.add.at(n, i, 1); np.add.at(n, j, 1)
        Q += mv / np.maximum(n, 1)[:, None] * 0.9
        if it < 0.7 * rounds:                                                   # a cord does not kink: what moved one place moves its neighbours
            for q in ids:
                P = Q[q] - Q0[q]
                m = (np.roll(P, 1, 0) + np.roll(P, -1, 0)) / 2
                if not closed:
                    m[0], m[-1] = P[0], P[-1]
                Q[q] = Q0[q] + P + 0.45 * (1 - it / rounds / 0.7) * (m - P)
        Q[:, 2] = np.maximum(Q[:, 2], floor * r)
    return Q


def girth(k, x, up=0.0):
    """The way round the shaft at x, `up` mm above it: its length, and the function from places on that way to the angle there."""
    a = np.linspace(0, 2 * math.pi, 721)
    _, _, A, B, _ = k.at(x)
    e, c, s = 2 / k.power, np.cos(a), np.sin(a)
    P = np.stack([np.sign(c) * np.abs(c) ** e * B, np.sign(s) * np.abs(s) ** e * A], 1) + up * unit(np.stack([c * A, s * B], 1))
    w = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    return w[-1], lambda q: np.interp(np.asarray(q) % w[-1], w, a) + 2 * math.pi * np.floor(np.asarray(q) / w[-1])


def girth_of(k, x, ang=None):
    """The way round the shaft, in mm from its left side: of an angle (degrees) at x, or of places (n, 3) on its skin."""
    x0 = 0.5 * (k.x0 + k.x1)
    a = np.linspace(-math.pi, 3 * math.pi, 1441)
    _, _, A, B, _ = k.at(x0)
    e, c, s = 2 / k.power, np.cos(a), np.sin(a)
    P = np.stack([np.sign(c) * np.abs(c) ** e * B, np.sign(s) * np.abs(s) ** e * A], 1)
    w = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    w -= np.interp(0, a, w)
    if ang is not None:
        return float(np.interp(math.radians(ang), a, w))
    y, z, A, B, _ = k.at(x[:, 0])
    y, z = (x[:, 1] - y) / B, (x[:, 2] - z) / A
    return np.interp(np.arctan2(np.sign(z) * np.abs(z) ** (1 / e), np.sign(y) * np.abs(y) ** (1 / e)) % (2 * math.pi), a, w)


def laid(S, name, k, x, Q, own, r, sides=7, closed=True, mat='cord'):
    """Cords given as places (along from x, round, above) of settle(), as solids on the shaft: one part of many."""
    angle = girth(k, x, r)[1]
    v, f = [], []
    for i in np.unique(own):
        q = Q[own == i]
        X, a = x + q[:, 0], angle(q[:, 1])
        y, z, A, B, _ = k.at(X)
        e, c, s = 2 / k.power, np.cos(a), np.sin(a)
        P = np.stack([X, y + np.sign(c) * np.abs(c) ** e * B, z + np.sign(s) * np.abs(s) ** e * A], 1)
        N = unit(np.stack([0 * c, c * A, s * B], 1))
        P = P + N * q[:, 2:3]
        T = unit(np.roll(P, -1, 0) - np.roll(P, 1, 0)) if closed else unit(np.gradient(P, axis=0))
        N = unit(N - T * (N * T).sum(1, keepdims=True))
        B_ = np.cross(T, N)
        t = np.arange(sides) / sides * 2 * math.pi
        g = P[:, None] + r * (np.cos(t)[None, :, None] * N[:, None] + np.sin(t)[None, :, None] * B_[:, None])
        b, m = sum(len(o) for o in v), len(g)
        v.append(g.reshape(-1, 3))
        f += [(b + i_ * sides + j, b + i_ * sides + (j + 1) % sides, b + (i_ + 1) % m * sides + (j + 1) % sides, b + (i_ + 1) % m * sides + j) for i_ in range(m if closed else m - 1) for j in range(sides)]
        if not closed:
            f += [tuple(b + j for j in range(sides))[::-1], tuple(b + (m - 1) * sides + j for j in range(sides))]
    S.mesh('_' + name, np.concatenate(v), f)
    S(f'{name} = _{name} | mat("{mat}")')


def skin_of(k, x, way, up=0.0):
    """Places on the shaft given by x and the way round it (mm, as girth_of()), `up` mm above the wood, and the outward direction there: arrays of one shape."""
    x, way, up = np.broadcast_arrays(np.asarray(x, float), np.asarray(way, float), np.asarray(up, float))
    deg = np.linspace(0, 360, 361)
    tab = np.array([girth_of(k, 0.0, d) for d in deg])
    a = np.radians(np.interp(way % tab[-1], tab, deg))
    y, z, A, B, _ = k.at(x)
    e, c, s = 2 / k.power, np.cos(a), np.sin(a)
    N = unit(np.stack([0 * c, c * A, s * B], -1))
    return np.stack([x, y + np.sign(c) * np.abs(c) ** e * B, z + np.sign(s) * np.abs(s) ** e * A], -1) + N * up[..., None], N


def ball(S, name, at, r, scale=(1.0, 1.0, 1.0), mat='steel', n=16):
    """A small ball or egg with few triangles."""
    a, t = np.linspace(0.06, math.pi - 0.06, n // 2 + 1), np.arange(n) / n * 2 * math.pi
    S.skin('_' + name, np.asarray(at, float) + r * np.asarray(scale, float) * np.stack([np.repeat(np.cos(a)[:, None], n, 1), np.sin(a)[:, None] * np.cos(t), np.sin(a)[:, None] * np.sin(t)], -1))
    S(f'{name} = _{name} | mat("{mat}")')


def sleeve(S, name, lace, k, x0, x1, ang, thick=2.3, pitch=14.0, thong=(2.3, 0.85), mat='leather'):
    """Hide sewn round a haft from x0 to x1: its two edges meet along `ang` degrees and stand up where a thong draws them together, one slanting stitch after the other."""
    x = np.linspace(x0, x1, int((x1 - x0) / (pitch / 3)) + 1)[:, None]
    C, s0 = girth_of(k, 0.0, 360.0), girth_of(k, 0.0, ang)
    w = np.unique(np.round(np.concatenate([np.linspace(-C / 2, C / 2, 26, endpoint=False), [-7, -5, -3.6, -2.4, -1.2, 0, 1.2, 2.4, 3.6, 5, 7]]), 3))[None]
    w = w[:, np.r_[True, np.diff(w[0]) > 0.4]]
    pull = 0.5 + 0.5 * np.cos((x - x0 - 7 - 0.5 * pitch) / pitch * 2 * math.pi)
    h = thick + 0.9 * np.exp(-((np.abs(w) - 3.4) / 2.0) ** 2) * (1 - 0.6 * pull) - (thick - 0.3) * np.exp(-(w / 1.05) ** 2) + 0.24 * np.sin(x / 23 + w / 7) + 0.16 * np.sin(x / 9 - w / 5)
    h = 0.3 + (h - 0.3) * ease(x0 - 1, x0 + 2.5, x) * ease(x1 + 1, x1 - 2.5, x)
    S.skin('_' + name, skin_of(k, x, s0 + w, h)[0])
    S(f'{name} = _{name} | mat("{mat}")')
    v, f = [], []
    u, e = np.array([-1, -.86, -.7, -.3, .3, .7, .86, 1.0]), 6
    g = np.arange(e) / e * 2 * math.pi
    cu, si = np.sign(np.cos(g)) * np.abs(np.cos(g)) ** 0.7, np.sign(np.sin(g)) * np.abs(np.sin(g)) ** 0.7
    for i in range(int((x1 - x0 - 14) / pitch)):
        P, N = skin_of(k, x0 + 7 + (i + 0.5) * pitch + 0.42 * pitch * u, s0 + 8.2 * u, thick + 0.8 * thong[1] + 0.45 - 9.0 * np.clip(np.abs(u) - 0.72, 0, 1) ** 0.9)
        T = unit(np.gradient(P, axis=0))
        N = unit(N - T * (N * T).sum(1, keepdims=True))
        ring = P[:, None] + thong[0] * cu[None, :, None] * np.cross(T, N)[:, None] + thong[1] * si[None, :, None] * N[:, None]
        b = len(u) * e * i
        v.append(ring.reshape(-1, 3))
        f += [(b + m * e + j, b + m * e + (j + 1) % e, b + (m + 1) * e + (j + 1) % e, b + (m + 1) * e + j) for m in range(len(u) - 1) for j in range(e)]
        f += [tuple(b + j for j in range(e))[::-1], tuple(b + (len(u) - 1) * e + j for j in range(e))]
    S.mesh('_' + lace, np.concatenate(v), f)
    S(f'{lace} = _{lace} | mat("{lace}")')


def turkshead(S, name, k, x, half, leads=3, bights=5, r=1.2, strands=2, turn=0.0, mat='cord', sides=7, step=2):
    """A Turk's head, the sailor's plaited ring, round the shaft at x, `half` mm to either side: one line that runs `leads` times round, over and under itself, its
    `strands` turns laid side by side."""
    C = girth(k, x, r)[0]
    n = int(leads * C / (step * r)) * step
    th = np.arange(n) / n * leads
    ph = 2 * math.pi * th * bights / leads + turn
    amp = half - strands * r
    slope = -amp * np.sin(ph) * 2 * math.pi * bights / leads / C
    c = 1 / np.sqrt(1 + slope ** 2)
    w = np.sin((leads - 1) * ph)
    Q, own = [], []
    for j in range(strands):
        off = (j - (strands - 1) / 2) * 2.12 * r
        Q.append(np.stack([amp * np.cos(ph) + off * c, th * C - off * slope * c, r * (2.05 + 1.05 * np.tanh(2.6 * w) / math.tanh(2.6))], 1))
        own.append(np.full(n, j))
    own = np.concatenate(own)
    Q = settle(np.concatenate(Q), own, r, C)
    laid(S, name, k, x, Q[::step], own[::step], r, sides, True, mat)


# ------------------------------------------------------------------ axe heads

def _run(p):
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    return d / d[-1], d[-1]


def _on(p, u):
    s, _ = _run(p)
    return np.stack([np.interp(u, s, p[:, i]) for i in range(p.shape[1])], -1)


def inlaid(border, d, u0=0.0, u1=1.0, n=60):
    """The line d mm to the left of a border (x, z), from the share u0 to u1 of its way."""
    p = _on(border, np.linspace(u0, u1, n))
    t = unit(np.gradient(p, axis=0))
    return p + d * np.stack([-t[:, 1], t[:, 0]], 1)


class Head:
    """A forged axe head, drawn in (x, z). Behind the neck its cheeks run in straight lines along the haft and swell round the eye; before it they fan out to the
    crease of the bevel; the bevel runs to the edge. Every line of the form is a line of the mesh."""

    def __init__(self, lower, upper, edge, neck, eye=(0, 32, 15.5), poll=11.0, waist=7.0, crease=2.6, bevel=11.0, keen=0.35, chamfer=1.3, crown=0.05, hollow=1.15,
                 nicks=0, nick=0.8, seed=1, columns=30, rows=(20, 26), relief=None, belly=0.55, uneven=0.22, blows=(19.0, 0.30)):
        """lower, upper: the borders from the poll to the heel and the toe of the edge; edge: from heel to toe (their ends meet). neck: the z where the eye ends and the
        blade begins. eye: (z of its middle, how far its swelling runs out to either side, half thickness there). poll: half thickness behind the eye, one number or
        [(z, mm), ...]; waist, crease: the same in the neck and at the bevel's crease. bevel: its width, or (at the heel, in the middle, at the toe). nicks: how many, or [(share of
        the way from the heel, depth, half width), ...]. chamfer: mm broken
        off the borders, one number or [(z, mm), ...]. relief(p, d): more thickness, from places (x, z) and mm to the edge. belly: how far the bevel swells between
        crease and edge. uneven: mm by which the hammer left the cheeks uneven; blows: (width, depth) of the marks of its face in them."""
        import jit
        self.seed, self.keen, self.neck = seed, keen, neck
        table = lambda a: (lambda z: np.interp(z, *np.asarray([(0, a)] if np.isscalar(a) else a, float).T))
        poll, chamfer = table(poll), table(chamfer)
        g = np.random.default_rng(seed)
        lower, upper, edge = (np.asarray(q, float) for q in (lower, upper, edge))
        self.lower, self.upper, self.edge = lower, upper, edge
        w = np.array([bevel] * 3 if np.isscalar(bevel) else bevel, float)
        # columns: the way along a row; more of them where a nick is
        se, Le = _run(edge)
        self.nicks = [(g.uniform(0.10, 0.90), nick * g.uniform(0.35, 1.0), g.uniform(0.7, 1.9)) for _ in range(nicks)] if np.isscalar(nicks) else list(nicks)
        u = np.concatenate([np.linspace(0, 1, columns), [0.012, 0.03, 0.97, 0.988], *[[c + q * m / Le for q in (-1, -0.25, 0.3, 1)] for c, _, m in self.nicks]])
        u = np.unique(np.round(np.clip(u, 0, 1), 5))
        u = u[np.r_[True, np.diff(u) > 0.25 / Le]]
        u[-1] = 1.0
        # the crease: the edge drawn in by the bevel's width, its ends on the borders
        back = lambda p, d: 1 - d / _run(p)[1]
        lo, up = back(lower, w[0]), back(upper, w[2])
        E = _on(edge, u)
        mid = np.linspace(0.05, 0.95, 60)                                       # a smooth line in the edge's stead: its corners are rounded, the crease's are not
        fit = [np.polynomial.Polynomial.fit(mid, q, 5) for q in _on(edge, mid).T]
        F, T = np.stack([q(u) for q in fit], 1), unit(np.stack([q.deriv()(u) for q in fit], 1))
        N = np.stack([T[:, 1], -T[:, 0]], 1)
        N = N * np.sign((N * (np.array([edge[:, 0].mean(), neck]) - F)).sum(1))[:, None]
        C = F + N * np.interp(u, [0, 0.5, 1], w)[:, None]
        C = C + ((1 - u) ** 4)[:, None] * (_on(lower, lo) - C[0]) + (u ** 4)[:, None] * (_on(upper, up) - C[-1])
        c0, c1 = C[0], C[-1]
        bite = np.zeros(len(u))
        for c, deep, m in self.nicks:
            bite = np.maximum(bite, deep * np.clip(1 - np.abs(u - c) * Le / m, 0, 1))
        # the borders behind the neck by z, before it by their length
        def cut(p, end):
            i = int(np.argmax(p[:, 1] >= neck))
            q = p[i - 1] + (p[i] - p[i - 1]) * (neck - p[i - 1, 1]) / (p[i, 1] - p[i - 1, 1])
            s, _ = _run(p)
            return np.concatenate([p[:i], q[None]]), np.concatenate([q[None], p[i:][s[i:] < end], _on(p, end)[None]])
        (a0, b0), (a1, b1) = cut(lower, lo), cut(upper, up)
        z0 = max(a0[0, 1], a1[0, 1])
        zs = np.unique(np.concatenate([np.linspace(z0, neck, rows[0]), [q for q in np.r_[a0[1:-1, 1], a1[1:-1, 1]] if z0 < q < neck]]))
        zs = zs[np.r_[True, np.diff(zs) > 0.7]]
        zs[-1] = neck
        v = np.linspace(0, 1, rows[1])
        v = np.unique(np.r_[v, 1 - 0.9 / max(np.linalg.norm(c0 - b0[0]), 20)])
        grid, way = [], []
        for z in zs[:-1]:
            p, q = np.array([np.interp(z, a0[:, 1], a0[:, 0]), z]), np.array([np.interp(z, a1[:, 1], a1[:, 0]), z])
            grid.append(p + (q - p) * u[:, None])
            way.append((z, 0.0))
        n0, n1, U = b0[0], b1[0], u[:, None]
        for t in v:                                                             # a Coons patch between the neck, the crease and the two borders
            grid.append((1 - t) * (n0 + (n1 - n0) * U) + t * C + (1 - U) * _on(b0, t) + U * _on(b1, t)
                        - ((1 - U) * ((1 - t) * n0 + t * C[0]) + U * ((1 - t) * n1 + t * C[-1])))
            way.append((neck, t))
        body = len(grid)
        for t in (0.055, 0.30, 0.58, 0.80, 0.93, 1.0):
            grid.append(C + (E - C) * t + N * (bite * {0.93: 0.45, 1.0: 1.0}.get(t, 0.0))[:, None])
            way.append((None, 1 + t))
        G, A = np.array(grid), np.empty((len(grid), len(u)))
        even, near = np.linspace(0, 1, len(u) - 2), u.copy()
        for _ in range(12):                                                     # columns crowd at the nicks of the edge, give way to each other over the bevel and stand
            near[1:-1] = near[1:-1] * 0.4 + 0.3 * (near[2:] + near[:-2])        # evenly at the neck: no slivers
        near = (near[1:-1] - near[1]) / (near[-2] - near[1])
        for i, r in enumerate(G):                                               # the second and the last but one column run along the borders' chamfer
            L, T = _run(r)[1], way[i][1]
            c = min(chamfer(way[i][0] if not T else 1e3), 0.3 * L) / L
            k = float(ease(1.86, 1.3, T))
            A[i] = np.r_[0, c + (near + (even - near) * float(ease(1.0, 0.2, T))) * (1 - 2 * c), 1] * k + u * (1 - k)
            G[i] = _on(r, A[i])
        self.G, self.body = G, body
        # thickness: the swelling of the eye on the plain wedge of the head
        ez, ea, eb = eye
        swell = lambda z: 0.5 + 0.5 * np.cos(np.clip((np.abs(z - ez) / ea) ** 1.12, 0, 1) * math.pi)
        h = np.empty(G.shape[:2])
        for i, (z, t) in enumerate(way):
            if t == 0:
                base = poll(z) + (waist - poll(z)) * ease(ez - 0.2 * ea, neck, z)
                h[i] = base + (eb - base) * swell(z)
            elif t <= 1:
                base = crease + (waist - crease) * (1 - t) ** hollow
                h[i] = base + (eb - base) * swell(G[i, :, 1]) * (1 - t) ** 3
            else:
                h[i] = crease + (keen / 2 - crease) * (t - 1) + belly * math.sin(math.pi * (t - 1)) * (2 - t) ** 0.6
        a = 2 * A - 1
        flat = np.where(np.arange(len(G)) < body, 1.0, 0.25)[:, None]
        broken = np.array([min(chamfer(z if not t else 1e3), 0.4 * h[i].min()) if t <= 1 else 0.35 * h[i, 0] for i, (z, t) in enumerate(way)])
        self.h = []
        dist = self.where3(G.reshape(-1, 2)).reshape(G.shape[:2])
        for side in (0, 1):
            p = g.uniform(0, 6.28, 6)
            wav = np.sin(G[..., 0] / 17 + p[0] + 0.6 * np.sin(G[..., 1] / 23 + p[1])) + np.sin(G[..., 1] / 14 + p[2] + 0.8 * np.sin(G[..., 0] / 19 + p[3])) + 0.5 * np.sin((G[..., 0] + G[..., 1]) / 8 + p[4])
            q = h * (1 - crown * a ** 2 * flat) + uneven * 0.5 * wav * np.clip(dist / 14, 0, 1) * flat
            if blows:
                f1 = jit.worley(np.concatenate([G.reshape(-1, 2), np.full((G[..., 0].size, 1), 31.0 * side + 7.0 * seed)], 1).astype(np.float32), np.full(3, 1 / blows[0], np.float32), 0.9, seed)[0]
                q = q - blows[1] * (1 - np.clip(f1.reshape(dist.shape) / 0.62, 0, 1) ** 2) * ease(10, 26, dist) * flat
            if relief is not None:
                q = q + relief(G, dist)
            q[:, 0] -= broken
            q[:, -1] -= broken
            q[-1] = keen / 2
            self.h.append(np.maximum(q, keen / 2))

    def where3(self, p):
        """mm from places (x, z) to the edge."""
        from scipy.spatial import cKDTree
        if not hasattr(self, '_t'):
            self._u = np.linspace(0, 1, 1200)
            self._e, self._L = _on(self.edge, self._u), _run(self.edge)[1]
            self._t = cKDTree(self._e)
        return self._t.query(p)[0]

    def where(self, p):
        """For places (x, y, z): mm to the edge and mm along it from the heel."""
        self.where3(np.zeros((1, 2)))
        d, i = self._t.query(p[:, [0, 2]], workers=-1)
        return d.astype(np.float32), (self._u[i] * self._L).astype(np.float32)

    def skin_at(self, x, z, side):
        """How far from the middle plane its surface is at (x, z), on side -1 (right) or 1."""
        from scipy.interpolate import LinearNDInterpolator
        return LinearNDInterpolator(self.G.reshape(-1, 2), self.h[0 if side < 0 else 1].ravel())(x, z)

    def score(self, line, side, width=1.5, depth=0.5, n=24):
        """A chisel's V along a line (x, z) of one cheek, for gouged()."""
        P = _on(np.asarray(line, float), np.linspace(0, 1, n))
        y = self.skin_at(P[:, 0], P[:, 1], side)
        y = np.where(np.isfinite(y), y, np.nanmean(y))
        return gouge(np.stack([P[:, 0], side * y, P[:, 1]], 1), np.broadcast_to([0.0, side, 0.0], (n, 3)), width, depth, 0.02)

    def solid(self, S, name='_head'):
        G, (hr, hl) = self.G, self.h
        r, c = G.shape[:2]
        side = lambda s, h: np.stack([G[..., 0], s * h, G[..., 1]], -1).reshape(-1, 3)
        i = lambda a, b, s=0: s * r * c + a * c + b
        f = [(i(a, b), i(a, b + 1), i(a + 1, b + 1), i(a + 1, b)) for a in range(r - 1) for b in range(c - 1)]
        f += [(i(a, b, 1), i(a + 1, b, 1), i(a + 1, b + 1, 1), i(a, b + 1, 1)) for a in range(r - 1) for b in range(c - 1)]
        f += [(i(a, 0), i(a + 1, 0), i(a + 1, 0, 1), i(a, 0, 1)) for a in range(r - 1)] + [(i(a + 1, c - 1), i(a, c - 1), i(a, c - 1, 1), i(a + 1, c - 1, 1)) for a in range(r - 1)]
        f += [(i(0, b + 1), i(0, b), i(0, b, 1), i(0, b + 1, 1)) for b in range(c - 1)] + [(i(r - 1, b), i(r - 1, b + 1), i(r - 1, b + 1, 1), i(r - 1, b, 1)) for b in range(c - 1)]
        S.mesh(name, np.concatenate([side(-1, hr), side(1, hl)]), f)
        return self


def bore(S, name, k, x0, x1, play=0.12):
    """The hole of an eye, as wide as the haft that goes through it."""
    S.skin(name, k.rings(np.linspace(x0, x1, 7), play))


# ------------------------------------------------------------------ ornament

class Ornament:
    """Bands and shapes drawn in (x, z) that pass over and under each other, for inlay(): 1 and 2 are the two metals let into the iron, 0 the iron, 3 a line cut in."""

    def __init__(self, box, mm=0.10, gap=1.0):
        self.box, self.mm, self.gap = box, mm, gap
        self.bands, self.last = [], []

    def band(self, path, width, metal=1, line=None):
        """A band along a path; width: mm, or a table over 0..1 of its way; line: a groove this far inside its borders."""
        p = np.asarray(path, float)
        n = max(8, int(_run(p)[1] / 0.8))
        u = np.linspace(0, 1, n)
        self.bands.append((_on(p, u), along([(0, width)] if np.isscalar(width) else width, u), metal, line))
        return len(self.bands) - 1

    def shape(self, outline, metal=1, rim=True):
        """An area over the bands; rim: with the iron showing all round it."""
        self.last.append(('area', np.asarray(outline, float), metal, rim))

    def groove(self, path, width=0.8, metal=3):
        self.last.append(('line', np.asarray(path, float), metal, width))

    def over(self, i, a, b):
        """Brings the stretch a..b (0..1) of a band to the top of what was drawn so far."""
        self.last.append(('band', i, a, b))

    def crossings(self):
        """[(band, place, other band, its place)], the first one on top: every band goes over and under by turns."""
        out = []
        for i, (P, *_) in enumerate(self.bands):
            for j, (Q, *_) in enumerate(self.bands[:i + 1]):
                a, b, c, d = P[:-1, None], P[1:, None], Q[None, :-1], Q[None, 1:]
                r, q, w = b - a, d - c, c - a
                x = r[..., 0] * q[..., 1] - r[..., 1] * q[..., 0]
                x = np.where(np.abs(x) < 1e-12, 1e-12, x)
                t, u = (w[..., 0] * q[..., 1] - w[..., 1] * q[..., 0]) / x, (w[..., 0] * r[..., 1] - w[..., 1] * r[..., 0]) / x
                hit = np.argwhere((t >= 0) & (t < 1) & (u >= 0) & (u < 1))
                out += [(i, int(m), j, int(n)) for m, n in hit if i != j or m > n + 6]
        passes = sorted([(c[0], c[1], k, 0) for k, c in enumerate(out)] + [(c[2], c[3], k, 1) for k, c in enumerate(out)])
        near = {k: [] for k in range(len(out))}
        for a, b in zip(passes[:-1], passes[1:]):
            if a[0] == b[0]:                                                    # the next crossing on the same band: the other way about
                same = a[3] != b[3]
                near[a[2]].append((b[2], same)); near[b[2]].append((a[2], same))
        top = {}
        for k in near:
            todo = [(k, 0)] if k not in top else []
            while todo:
                m, v = todo.pop()
                if m not in top:
                    top[m] = v
                    todo += [(n, v if same else 1 - v) for n, same in near[m]]
        return [c if top[k] == 0 else (c[2], c[3], c[0], c[1]) for k, c in enumerate(out)]

    def draw(self):
        from PIL import Image, ImageDraw
        x0, z0, x1, z1 = self.box
        im = Image.new('L', (int((x1 - x0) / self.mm), int((z1 - z0) / self.mm)))
        d = ImageDraw.Draw(im)
        px = lambda p: [((a - x0) / self.mm, (b - z0) / self.mm) for a, b in p]
        def piece(i, lo, hi):
            P, w, metal, line = self.bands[i]
            lo, hi = max(lo, 0), min(hi, len(P))
            t = unit(np.gradient(P, axis=0))
            n = np.stack([-t[:, 1], t[:, 0]], 1)
            for r, v in [(w / 2 + self.gap, 0), (w / 2, metal)] + ([(w / 2 - line, 3), (w / 2 - line - 0.8, metal)] if line else []):
                r = r[lo:hi, None]
                if r.max() <= 0.05:
                    continue
                a, b = P[lo:hi] + n[lo:hi] * np.maximum(r, 0), P[lo:hi] - n[lo:hi] * np.maximum(r, 0)
                for k in range(0 if v else 1, hi - lo - (1 if v else 2)):
                    if r[k] > 0.05:
                        d.polygon(px([a[k], a[k + 1], b[k + 1], b[k]]), fill=v)
        for i in range(len(self.bands)):
            piece(i, 0, 10 ** 6)
        for i, m, j, n in self.crossings():
            P, Q = self.bands[i][0], self.bands[j][0]
            a, b = unit(P[min(m + 1, len(P) - 1)] - P[m]), unit(Q[min(n + 1, len(Q) - 1)] - Q[n])
            half = (self.bands[j][1][n] / 2 + self.gap + 0.4 + (self.bands[i][1][m] / 2 + self.gap) * abs(a @ b)) / max(abs(a[0] * b[1] - a[1] * b[0]), 0.35) / 0.8 + 1
            piece(i, int(m - half), int(m + half + 2))
        for kind, o, a, b in self.last:
            if kind == 'band':
                piece(o, int(a * len(self.bands[o][0])), int(b * len(self.bands[o][0])))
            elif kind == 'line':
                d.line(px(o), fill=a, width=max(1, int(b / self.mm)), joint='curve')
            else:
                if b:
                    d.line(px(np.concatenate([o, o[:2]])), fill=0, width=int(2 * self.gap / self.mm), joint='curve')
                d.polygon(px(o), fill=a)
        return np.asarray(im)

    def show(self):
        a = self.draw()[::-1]
        return np.array([(58, 56, 54), (205, 200, 188), (190, 118, 66), (20, 18, 16)], np.uint8)[a]

    def field(self):
        """(metal 1, metal 2, lines) as soft pictures, and the function that reads them at places (x, z)."""
        from scipy.ndimage import gaussian_filter, map_coordinates
        a = self.draw()
        g = [gaussian_filter((a == k).astype(np.float32), 1.3) for k in (1, 2, 3)]
        any_ = gaussian_filter((a > 0).astype(np.float32), 4.0)
        x0, z0, *_ = self.box
        return lambda x, z: [map_coordinates(q, [(z - z0) / self.mm, (x - x0) / self.mm], order=1, mode='constant') for q in g + [any_]]


def beast(lower, upper, edge):
    """Brytari's ornament: a wolf stretched along the beard of the axe, a serpent wound about it whose neck it has between its teeth. Drawn for this axe."""
    o = Ornament((752, 28, 1112, 232))
    at = lambda p, k=1.0, c=(839.0, 167.0): [(c[0] + k * q[0], c[1] + k * q[1]) + tuple(q[2:]) for q in p]
    # the wolf's body and tail
    body = curve([(870, 168.5), (900, 171), (930, 170), (960, 166.5), (990, 167), (1018, 171), (1042, 172), (1059, 162), (1061, 144), (1049, 126), (1036, 108), (1030, 90), (1034, 73), (1046, 64), (1055, 71), (1051, 81), (1043, 78)], 10)
    # its legs lie under it, before the body is drawn over their roots
    paw = lambda p, turn, k=1.0: [curve([np.asarray(p) + k * np.array([math.cos(turn + q), math.sin(turn + q)]) * r for r in (0.5, 5.0)] + [np.asarray(p) + k * np.array([math.cos(turn + 1.7 * q + .55), math.sin(turn + 1.7 * q + .55)]) * 9.5], 5)
                                  for q in (-0.75, 0.0, 0.75)]
    hind = curve([(1024, 169), (1024, 152), (1016, 137), (1006, 124), (1006, 109), (1013, 99)], 8)
    fore = curve([(890, 168), (886, 152), (890, 140), (902, 134.5), (917, 133)], 8)
    b0 = o.band(body, [(0, 15.5), (0.14, 14), (0.34, 12), (0.46, 15), (0.55, 12), (0.72, 8), (0.9, 4.4), (1, 1.2)], 1, 2.1)
    for leg, w, end in ((hind, 9.5, -1.0), (fore, 8.5, 0.1)):
        for c in paw(leg[-1], end):
            o.band(c, [(0, 3.2), (0.6, 2.6), (1, 0.7)], 1)
        o.band(leg, [(0, w), (0.35, 0.72 * w), (0.8, 0.46 * w), (1, 0.62 * w)], 1)
    # the serpent: up the beard on one side of its own way back, round the wolf's hip between the two
    A, P = 23.0, 62.0
    mid = lambda x: np.interp(x, body[:, 0][:60], body[:, 1][:60])
    wave = lambda x, x0: [(q, mid(q) + A * math.cos(2 * math.pi * (q - x0) / P)) for q in x]
    way = [(789, 193.5), (800, 195.5), (808.5, 189), (811, 176), (811, 160), (815, 146), (828, 138.5), (845, 139.5)] + wave(np.arange(862, 1042, 7.75), 889.0) + [(1060, 143), (1078, 154), (1083, 174), (1072, 192), (1052, 200), (1036, 197)] \
        + wave(np.arange(1024, 884, -7.75), 904.5) + [(882, 150), (875, 139), (864, 133.5), (854, 132.5)]
    snake = curve(way, 8)
    n = o.band(snake, [(0, 5.0), (0.05, 4.8), (0.5, 4.8), (0.9, 4.0), (1, 1.5)], 2)
    # the wolf's head, seen from its left
    k = 1.0
    o.shape(curve(at([(-58, 2), (-61, 7), (-58, 12), (-50, 13), (-38, 13.5), (-27, 17), (-18, 22), (-7, 24), (2, 23, 'c'), (12, 31), (30, 36, 'c'), (22, 26), (15, 17, 'c'), (24, 13), (36, 9.6, 'c'), (36, -6.4, 'c'), (20, -9),
                      (8, -11), (-4, -8), (-14, -3, 'c'), (-24, -0.5), (-38, 0), (-43, -0.5, 'c'), (-46.5, -9.5, 'c'), (-50, 0, 'c')], k), 6, closed=True))
    o.shape(curve(at([(6, -13.5), (-5, -11), (-15, -7, 'c'), (-26, -11), (-35, -14, 'c'), (-38, -6, 'c'), (-41.5, -15.5, 'c'), (-48, -17.5), (-52.5, -20.5), (-47, -24.5), (-34, -22.5), (-18, -20), (-2, -19), (9, -17), (17, -12.5)], k), 6, closed=True))
    o.over(n, 0.045, 0.088)
    o.over(b0, 0.0, 0.05)
    o.shape(curve(at([(-24, 10, 'c'), (-17.5, 14.6), (-9.5, 14.4, 'c'), (-16, 9.2)], k), 6, closed=True), 0, False)
    t = np.linspace(0, 2 * math.pi, 20)
    o.shape(np.array(at(np.stack([-16.5 + 1.9 * np.cos(t), 12 + 1.9 * np.sin(t)], 1), k)), 1, False)
    o.groove(curve(at([(-27, 13.2), (-20, 17.4), (-10, 18.6), (0, 17)], k), 6))
    o.groove(curve(at([(4, 23), (13, 28), (25, 33.5)], k), 6))
    o.groove(curve(at([(-57, 7.5), (-53, 9), (-50.5, 6.5)], k), 6), 1.1)
    o.groove(curve(at([(-46, 4.5), (-34, 5), (-24, 5.6)], k), 6))
    a = np.linspace(0.4, 4.4 * math.pi, 70)
    r = 7.4 * np.exp(-0.115 * a)
    o.groove(np.array(at(np.stack([7 + r * np.cos(a), 1.5 + r * np.sin(a)], 1), k)), 0.9)
    o.groove(curve(at([(14, 7), (24, 9), (36, 6.8)], k), 6))
    o.groove(curve(at([(14, -5), (24, -6), (36, -4.2)], k), 6))
    # the serpent's head
    o.shape(curve([(793, 197.5), (786, 199.5), (778, 196), (775.5, 191.5, 'c'), (783, 189.5), (793, 191)], 6, closed=True), 2)
    o.shape(np.stack([784.5 + 1.2 * np.cos(t), 195.3 + 1.2 * np.sin(t)], 1), 3, False)
    return o


# ------------------------------------------------------------------ paint

def iron(head=None, black=0.75, rust=0.35, ground=34.0, hone=2.2, facet=13.0, dent=0.22, weld=0.0, tint=(0.47, 0.465, 0.455), skin=(0.105, 0.099, 0.094), lines=(), seed=0,
         polish=0.55, spread=5.0, struck=(), bright=()):
    """Wrought iron and steel as it left the smith and was used: hammered and dark with scale, worn bright where it is touched, ground at the bit with the marks of the
    stone running to the edge, honed at the edge itself, brown where salt water sat. head: the Head whose edge it knows (None: a block, hammered all over).
    ground: mm from the edge the stone went; weld: mm from the edge where the steel bit was welded in (0: not to be seen). lines: (lines in (x, z), width, depth[, side]) cut in.
    struck: directions a hammer face looks to: beaten bright and pocked. bright: ((x, z), radius, how much), places that work or hands keep bare."""
    import hard as H
    import jit
    from scipy.spatial import cKDTree
    cuts = []
    for ln, width, depth, *only in lines:
        P = np.concatenate([a + (b - a) * np.linspace(0, 1, max(2, int(np.linalg.norm(b - a) / 0.15)), endpoint=False)[:, None] for q in ln for a, b in zip(np.asarray(q, float)[:-1], np.asarray(q, float)[1:])])
        cuts.append((cKDTree(P), width, depth, only[0] if only else 0))
    def f(t):
        n = len(t)
        if head is None:
            d, s = np.full(n, 1e3, np.float32), t.p[:, 0].astype(np.float32)
        else:
            d, s = head.where(t.p)
        F = lambda size, octaves, k: jit.fbm(np.stack([s, 0 * s, np.sign(t.p[:, 1]).astype(np.float32) * 40 + 7.7 * (k + t.seed)], 1).astype(np.float32) + np.stack([0 * s, d, 0 * s], 1).astype(np.float32),
                                             (1.0 / np.asarray(size, np.float32)), octaves, 0.5, int(k + 31 * t.seed) % 9973)
        wander = spread * 2 * (t.noise(26, 4, 50 + seed) - 0.5)
        near = H.step(ground * 1.12, ground * 0.62, d + 2.2 * wander)
        # the hammer's blows: shallow dents that meet in ridges
        blow = np.clip(t.spots(facet, 51 + seed) / 0.62, 0, 1.25) ** 2
        fine = np.clip(t.spots(facet * 0.45, 52 + seed) / 0.62, 0, 1.25) ** 2
        ham = (1 - 0.9 * near) * (0.35 + 0.65 * H.step(3, 14, d))
        h = ham * dent * (blow + 0.35 * fine)
        # what is worn bright: ridges, the crowns between the blows, broad places that rub on leather and cloth
        rub = t.noise(34, 4, 53 + seed)
        face = np.zeros(n, np.float32)
        for to in struck:
            face = np.maximum(face, H.step(0.80, 0.95, t.n @ unit(np.asarray(to, np.float32))))
        pock = np.clip(t.spots(4.2, 76 + seed) / 0.5, 0, 1) ** 2 + 0.5 * np.clip(t.spots(1.9, 77 + seed) / 0.5, 0, 1) ** 2
        h = h * (1 - face) - 0.10 * face * (1 - 0.6 * pock)
        bare = np.zeros(n, np.float32)
        for (bx, bz), br, bk in bright:
            bare = np.maximum(bare, bk * H.step(1.15, 0.55, np.hypot(t.p[:, 0] - bx, t.p[:, 2] - bz) / br + 0.5 * (t.noise(9, 4, 78) - 0.5)))
        worn = np.clip(0.95 * np.maximum(face, bare) + 1.05 * t.ridge + 0.55 * t.ridge2 + 0.30 * ham * H.step(0.75, 1.15, blow) * H.step(0.35, 0.65, rub) + 0.75 * H.step(0.58, 0.80, rub) + 0.25 * (t.noise(1.6, 4, 54) - 0.5), 0, 1)
        scale = black * (1 - near) * (1 - 0.88 * worn) * (0.80 + 0.35 * t.noise(5, 4, 55))
        c = np.asarray(tint, np.float32) * (0.86 + 0.28 * t.noise(7, 5, 56 + seed))[:, None]
        r = 0.46 - 0.20 * polish + 0.12 * (t.noise(2.2, 4, 57) - 0.5)
        m = np.ones(n, np.float32)
        # the stone's marks run across the bit to the edge
        g1, g2 = F((0.34, 26, 1), 2, 58), F((1.3, 60, 1), 3, 59)
        c = c * (1 + near * (0.26 * (g1 - 0.5) + 0.20 * (g2 - 0.5)))[:, None]
        r = r + near * (0.16 * (g1 - 0.5) + 0.04)
        h = h + near * (0.010 * (g1 - 0.5) + 0.012 * (g2 - 0.5))
        c = H.lerp(c, np.asarray(skin, np.float32) * (0.75 + 0.5 * t.noise(9, 4, 60)[:, None]), np.clip(scale, 0, 1))
        r = r + (0.54 + 0.10 * (t.noise(1.2, 3, 61) - 0.5) - r) * np.clip(scale, 0, 1)
        if weld:                                                                # where the steel bit lies between the iron cheeks: a dark wavering line, iron paler behind it
            e = d - weld - 1.7 * wander - 1.2 * (t.noise(3, 3, 62) - 0.5)
            line = np.exp(-(e / 0.6) ** 2) * H.step(0.38, 0.66, t.noise(9, 3, 63))
            c = c * (1 - 0.26 * line - 0.13 * H.step(1.8, -1.8, e))[:, None]
            h = h - 0.018 * line
            r = r + 0.12 * line
        for tree, width, depth, only in cuts:
            q = tree.query(t.p[:, [0, 2]], distance_upper_bound=width * 2, workers=-1)[0]
            cut = np.clip(1 - np.where(np.isfinite(q), q, 9e3) / (width * 0.5 + 0.12), 0, 1).astype(np.float32) * H.step(0.55, 0.8, t.n[:, 1] * only if only else np.abs(t.n[:, 1]))
            c = H.lerp(c, (0.030, 0.024, 0.019), 0.80 * H.step(0.15, 0.9, cut))
            h, r = h - depth * H.step(0, 1, cut), r + 0.25 * cut
        # rust: a thin brown bloom where water stood, and pits in company
        wet = np.clip(0.55 * t.hollow2 + 0.45 * t.hollow + 0.55 * H.step(0.50, 0.78, t.noise(30, 5, 64 + seed)) + 0.35 * (1 - near) - 0.8 * worn - 0.35 * H.step(9, 2, d), 0, 1)
        bloom = rust * wet * H.step(0.40, 0.72, 0.6 * t.noise(3.4, 5, 65, None, 0.62) + 0.4 * t.noise(0.8, 3, 66))
        c = H.lerp(c, np.asarray((0.165, 0.072, 0.032), np.float32) * (0.55 + 0.9 * t.noise(1.5, 4, 67)[:, None]), np.clip(1.25 * bloom, 0, 0.88))
        rot = H.step(0.46, 0.74, t.noise(13, 5, 71 + seed)) * np.clip(0.30 + rust * 1.4, 0, 1) * H.step(2, 14, d)      # where it was eaten: pores first, then sores that run together
        pit = H.step(0.745, 0.80, 0.80 * t.noise(1.25, 5, 69 + seed, None, 0.62) + 0.34 * rot)
        c = H.lerp(c, np.asarray((0.062, 0.031, 0.017), np.float32) * (0.6 + 0.8 * t.noise(0.7, 3, 70)[:, None]), 0.92 * pit)
        r = r + 0.30 * bloom + 0.25 * pit
        m = m - 0.72 * np.clip(1.1 * bloom, 0, 1) - 0.6 * pit
        h = h - 0.030 * pit + 0.012 * bloom * (t.noise(0.4, 2, 72) - 0.3)
        # scratches of a working life, then the honed edge over everything
        k = np.maximum(t.scratches(int(14 + 24 * polish), 17, 0.055, (0.35, 0, 1.0), 0.6, 73 + seed), 0.8 * t.scratches(40, 5, 0.05, None, 1, 74 + seed))
        c, h, r = H.lerp(c, np.asarray(tint) * 1.12, 0.36 * k * (1 - 0.5 * bloom)), h - 0.012 * k, r + 0.06 * k
        if head is not None and hone:
            q = d + 0.40 * hone * (F((9, 4, 1), 3, 74) - 0.5) * 2
            keen = H.step(hone * 1.45, hone * 0.55, q)
            stone = F((0.16, 5, 1), 2, 75)
            c = H.lerp(c, np.asarray(tint) * (1.24 + 0.24 * F((2.2, 7, 1), 3, 76)[:, None]), 0.85 * keen)
            r = r + keen * (0.31 + 0.22 * (stone - 0.5) - r) * 0.85
            m = m + (1 - m) * 0.85 * keen
            h = h * (1 - 0.7 * keen) - 0.004 * keen * stone
        return c, r, np.clip(m, 0, 1), h
    return f


def inlay(under, art, loss=0.45, first=(0.66, 0.635, 0.585), second=(0.60, 0.335, 0.165), keep=None, seed=0):
    """An Ornament let into the metal of another painter in two metals (silver, copper) and beaten flush, half of it gone: where it fell out its bed is left, dark and rough.
    loss: how much is gone, 0..1; keep(t) -> 0..1: 0 where stone or work took everything."""
    import hard as H
    read = art.field()
    def f(t):
        c, r, m, h = under(t)
        a, b, line, near = (np.asarray(q, np.float32) for q in read(t.p[:, 0], t.p[:, 2]))
        flat = H.step(0.55, 0.80, np.abs(t.n[:, 1]))
        a, b, line, near = a * flat, b * flat, line * flat, near * flat
        gone = 0.60 * t.noise(19, 5, 141 + seed, None, 0.55) + 0.40 * t.noise(3.0, 4, 142 + seed) + 0.42 * (loss - 0.5)
        if keep is not None:
            gone = gone + 0.8 * (1 - keep(t))
        off = H.step(0.535, 0.560, gone)
        here = (1 - off)
        both = np.clip(a + b, 0, 1)
        bed = np.clip(both * off + line, 0, 1)
        rim = np.clip(near * 1.9 * (1 - both), 0, 1) * H.step(0.10, 0.5, near)
        c = c * (1 - 0.38 * rim)[:, None]
        worn = 1.0 if keep is None else keep(t)
        c = H.lerp(c, np.asarray((0.040, 0.029, 0.021), np.float32) * (0.6 + 0.9 * t.noise(1.4, 3, 143))[:, None], 0.78 * bed * worn)
        tar = np.clip(0.75 * H.step(0.42, 0.72, 0.6 * t.noise(9, 5, 144 + seed) + 0.4 * t.noise(1.8, 3, 145)) + 0.6 * t.hollow, 0, 1)
        for on, col, old in ((a, first, (0.170, 0.145, 0.115)), (b, second, (0.150, 0.075, 0.036))):
            q = H.lerp(np.asarray(col, np.float32)[None], np.asarray(old, np.float32), 0.62 * tar) * (0.88 + 0.24 * t.noise(2.2, 3, 146))[:, None]
            k = np.clip(on * 1.25 - 0.12, 0, 1) * here
            c = H.lerp(c, q, k)
            r = r + (0.33 + 0.26 * tar + 0.10 * (t.noise(0.9, 3, 147) - 0.5) - r) * k
            m = m + (1 - 0.15 * tar - m) * k
        h = h * (1 - 0.6 * both * here) + 0.035 * both * here - 0.20 * bed * worn - 0.03 * rim
        return c, r + (0.72 - r) * 0.7 * bed * worn, m * (1 - 0.6 * bed * worn), h
    return f


def carved(wood, k, strokes, width=0.62, depth=0.24, color=(0.030, 0.019, 0.012)):
    """Lines cut into a haft with a knife: strokes [(places (x, mm round the haft as girth_of()), how fresh 0..1)], old ones worn smooth, new ones with a lip."""
    import hard as H
    from scipy.spatial import cKDTree
    P, W = [], []
    for q, new in strokes:
        u = np.linspace(0, 1, 48)
        P.append(_on(np.asarray(q, float), u))
        W.append(np.stack([np.minimum(1, 6 * np.minimum(u, 1.02 - u)), np.full(48, new)], 1))
    tree, W = cKDTree(np.concatenate(P)), np.concatenate(W)
    def f(t):
        c, r, m, h = wood(t)
        d, i = tree.query(np.stack([t.p[:, 0], girth_of(k, t.p)], 1), distance_upper_bound=2.0, workers=-1)
        ok = np.isfinite(d)
        i = np.where(ok, i, 0)
        w, new = W[i, 0].astype(np.float32), W[i, 1].astype(np.float32)
        cut = np.where(ok, np.clip(1.15 - d / (width * (0.35 + 0.65 * w)), 0, 1), 0).astype(np.float32) * H.step(0.1, 0.5, w)
        lip = np.where(ok, np.exp(-((d - 1.5 * width) / 0.28) ** 2), 0).astype(np.float32) * w * (0.3 + 0.7 * new)
        c = H.lerp(c, np.asarray(color, np.float32), (0.88 - 0.25 * H.step(0.9, 1.0, new)) * H.step(0.1, 0.75, cut))
        c = c * (1 + 0.28 * lip)[:, None]
        return c, r + 0.12 * cut, m, h - depth * (1 + 0.9 * new) * H.step(0, 1, cut) + 0.03 * lip
    return f


def tallied(wood, k, rows, count, pitch=2.5, tall=9.5, seed=0):
    """Strokes cut into a haft with a knife, in fives, four and one across them. rows: (from x, the angle round the haft in degrees, how many fives), as many strokes in all
    as `count`; the first are worn smooth, the last still fresh."""
    g = np.random.default_rng(seed)
    out = []
    for x0, ang, fives in rows:
        s0 = girth_of(k, x0, ang)
        x = x0
        for _ in range(fives):
            tilt, up = g.normal(0, 0.05), g.normal(0, 0.5)
            for j in range(5):
                if len(out) >= count:
                    break
                L = tall * g.uniform(0.82, 1.12)
                if j < 4:
                    a, b = np.array([x + j * pitch + g.normal(0, 0.22), s0 + up - L / 2]), np.array([x + j * pitch + L * (tilt + g.normal(0, 0.05)), s0 + up + L / 2])
                else:
                    a, b = np.array([x - 1.7 * g.uniform(0.6, 1.3), s0 + up - L * 0.32]), np.array([x + 3 * pitch + 1.8 * g.uniform(0.6, 1.3), s0 + up + L * 0.34])
                u = np.linspace(0, 1, 9)[:, None]
                out.append((a + (b - a) * u + np.array([[0.35 * g.normal(), 0]]) * np.sin(u * math.pi), len(out) / count))
            x += 4 * pitch + g.uniform(3.6, 5.2)
    if len(out) != count:
        raise SystemExit(f'tallied: room for {len(out)} strokes, not {count}')
    return carved(wood, k, out)


def coat(under, color=(0.020, 0.019, 0.018), rough=0.46, gone=0.5, thick=0.09, bare=None, seed=0, halo=0.55):
    """Old paint over another painter's metal or wood: whole in sheltered places, chipped along every edge, gone in ragged islands, rust creeping under its rims. gone: how much
    of it is lost, 0..1; bare(t) -> 0..1: places where there never was any or work took all of it."""
    import hard as H
    def f(t):
        c, r, m, h = under(t)
        lost = 0.62 * t.noise(15, 5, 90 + seed, None, 0.58) + 0.38 * t.noise(3.2, 4, 91 + seed)
        lost = lost + (0.16 + 0.40 * gone) * np.clip(1.1 * t.ridge + 0.75 * t.ridge2, 0, 1) + 0.34 * (gone - 0.5) - 0.10 * t.hollow2
        if bare is not None:
            lost = lost + 0.9 * bare(t)
        off = H.step(0.545, 0.565, lost)
        rim = H.step(0.49, 0.555, lost) * (1 - off)
        p = np.asarray(color, np.float32) * (0.78 + 0.44 * t.noise(11, 4, 92 + seed))[:, None]
        p = H.lerp(p, np.asarray(color) * 2.6 + 0.006, 0.55 * H.step(0.55, 0.8, t.noise(28, 5, 93 + seed)) + 0.25 * t.ridge2)     # chalked by weather, rubbed grey
        s = t.scratches(46, 13, 0.06, None, 1, 94 + seed)
        p = H.lerp(p, (0.085, 0.080, 0.074), 0.6 * s)
        p = H.lerp(p, (0.100, 0.046, 0.022), halo * rim)
        q = rough + 0.16 * (t.noise(2.4, 4, 95) - 0.5) + 0.20 * rim + 0.08 * s
        return H.lerp(p, c, off), q + (r - q) * off, m * off, h * (0.45 + 0.55 * off) + thick * (1 - off) * (1 - 0.25 * rim)
    return f


def hide(color=(0.085, 0.043, 0.021), scuff=0.6, held=(), cracks=0.5, seed=0):
    """Leather that sweat, tar and rain went over: grained, creased, scuffed pale on its edges, black and shining where the fist lies. held: (from x, to x, how much)."""
    import hard as H
    def f(t):
        g = t.spots(1.0, 121 + seed)
        fold = t.net(7.5, 0.35, 122 + seed, ((1, 0, 0), 0.45), 0.7) * H.step(0.42, 0.62, t.noise(17, 3, 123 + seed)) * cracks
        x = t.p[:, 0] + 12 * (t.noise(24, 3, 124) - 0.5)
        k = np.zeros(len(t), np.float32)
        for a, b, w in held:
            k = np.maximum(k, w * H.step(a - 20, a + 14, x) * H.step(b + 20, b - 14, x))
        k = k * (0.65 + 0.6 * t.noise(19, 4, 125 + seed))
        c = np.asarray(color, np.float32) * (0.62 + 0.76 * t.noise(9, 5, 126 + seed, None, 0.6))[:, None]
        w = np.clip(scuff * (1.0 * t.ridge + 0.55 * t.ridge2) * (0.35 + 1.1 * t.noise(3.0, 4, 127)) + 0.35 * scuff * H.step(0.60, 0.80, t.noise(6, 5, 128 + seed)), 0, 1) * (1 - 0.45 * k)
        c = H.lerp(c, np.asarray(color) * (3.1, 2.9, 2.6) + 0.012, 0.72 * w)
        c = c * (1 - 0.48 * k)[:, None]
        c = c * (0.80 + 0.20 * H.step(0.05, 0.34, g))[:, None]
        c = H.lerp(c, np.asarray(color) * 0.16, np.clip(0.75 * fold + 0.70 * t.hollow + 0.30 * t.hollow2, 0, 0.92))
        s = t.scratches(30, 10, 0.08, None, 1, 129 + seed)
        c = H.lerp(c, np.asarray(color) * 2.2, 0.4 * s)
        r = 0.72 - 0.26 * k * (1 - w) + 0.12 * (t.noise(1.6, 3, 130) - 0.5) + 0.08 * w + 0.10 * fold
        return np.clip(c, 0, 1), r, np.zeros(len(t), np.float32), 0.045 * H.step(0.0, 0.4, g) * (1 - 0.6 * k) - 0.10 * fold + 0.06 * (t.noise(3.0, 3, 131) - 0.5) - 0.02 * s
    return f


STAVES = {     # early wood, late wood, the pores of the early wood, mm from ring to ring, how open the pores are
    'ash': ((0.345, 0.235, 0.130), (0.215, 0.128, 0.062), (0.060, 0.036, 0.020), 2.9, 0.85),
    'oak': ((0.245, 0.150, 0.076), (0.140, 0.080, 0.040), (0.036, 0.021, 0.012), 2.2, 1.0),
    'hickory': ((0.300, 0.190, 0.100), (0.165, 0.088, 0.042), (0.055, 0.032, 0.018), 2.4, 0.6),
}


def canvas(k, color=(0.150, 0.122, 0.086), tar=0.4, held=(), thread=1.35, lean=0.30, seed=0):
    """Sailcloth wound round a haft: a coarse weave, greasy and dark where the hands go, tarred in patches, its edges frayed pale. held: [(from x, to x, how much)];
    lean: how far its threads lie askew to the haft."""
    import hard as H
    def f(t):
        s, x = girth_of(k, t.p), t.p[:, 0]
        w = 0.25 * (t.noise(7, 3, 171 + seed) - 0.5)
        a, b = (x + lean * s) / thread + w, (s - lean * x) / thread + w
        warp, weft = np.abs(np.sin(math.pi * a)), np.abs(np.sin(math.pi * b))
        over = (np.floor(a) + np.floor(b)) % 2
        cloth = (np.where(over > 0.5, warp, weft)).astype(np.float32)
        hand = np.zeros(len(t), np.float32)
        for x0, x1, q in held:
            hand = np.maximum(hand, q * H.step(x0 - 14, x0 + 18, x) * H.step(x1 + 14, x1 - 18, x))
        hand = np.clip(hand * (0.55 + 0.9 * t.noise(16, 4, 172 + seed)), 0, 1).astype(np.float32)
        spot = H.step(0.60 - 0.22 * tar, 0.74 - 0.18 * tar, 0.65 * t.noise(21, 5, 173 + seed) + 0.35 * t.noise(3.5, 4, 174 + seed))
        c = np.asarray(color, np.float32) * (0.72 + 0.34 * cloth)[:, None] * (0.80 + 0.40 * t.noise(5, 4, 175 + seed))[:, None]
        c = c * (1 - np.array([0.52, 0.58, 0.63], np.float32) * (0.85 * hand + 0.15 * t.hollow2)[:, None].clip(0, 1))
        c = H.lerp(c, np.asarray((0.034, 0.025, 0.018), np.float32), 0.62 * spot)
        fray = H.step(0.25, 0.8, t.ridge) * (0.4 + 0.6 * H.step(0.45, 0.6, t.noise(2.2, 3, 176)))
        c = c * (1 + 0.42 * fray)[:, None]
        return c, 0.86 - 0.26 * hand - 0.16 * spot + 0.05 * (cloth - 0.5), np.zeros(len(t), np.float32), 0.055 * cloth * (1 - 0.6 * hand) + 0.05 * (t.noise(6, 3, 177) - 0.5)
    return f


def stave(kind='ash', centre=(0, 55, 45), wear=0.5, dents=0.6, oil=0.4, flow=1.0, seed=0):
    """Split and shaved wood as hafts are made of: growth rings about a pith beside the piece, each with a band of open pores that hold dirt, lines that run its whole
    length and open into arches where the curve cuts across them. centre: (any, y, z) of the pith; flow: how much the grain wavers."""
    import hard as H
    early, late, pore, ring, open_ = (np.asarray(q, np.float32) if isinstance(q, tuple) else q for q in STAVES[kind])
    X = (1, 0, 0)
    def f(t):
        q = t.p - np.asarray(centre, np.float32)
        r = np.hypot(q[:, 1], q[:, 2]) + flow * (9.0 * (t.noise(110, 3, 101 + seed, (X, 4)) - 0.5) + 1.7 * (t.noise(15, 3, 102 + seed, (X, 7)) - 0.5) + 0.25 * (t.noise(2.2, 2, 103, (X, 10)) - 0.5))
        k = r / ring
        i = np.floor(k)
        rnd = lambda j: np.modf(np.abs(np.sin(i * 12.9898 + j * 78.233 + seed) * 43758.5453))[0].astype(np.float32)
        u = (k - i).astype(np.float32)
        e = 0.20 + 0.22 * rnd(1)                                                # the share of a ring that is early wood
        deep = 0.55 + 0.45 * rnd(2)
        band = H.step(e + 0.06, e - 0.04, u) * H.step(0.0, 0.05, u)
        body = H.step(e, 1.0, u) * deep
        fib = t.noise(0.24, 3, 104, (X, 70))
        big = t.noise(1.5, 3, 105, (X, 40))
        c = H.lerp(early, late, np.clip(0.18 + 0.72 * body + 0.35 * (big - 0.5), 0, 1))
        c = c * (0.84 + 0.32 * fib)[:, None] * (0.88 + 0.24 * t.noise(38, 4, 106 + seed, (X, 3)))[:, None]
        dash = H.step(0.50, 0.66, t.noise(0.34, 2, 107, (X, 24))) * open_
        p = np.clip(band * (0.30 + 0.70 * dash) * deep + 0.45 * H.step(0.66, 0.78, t.noise(0.30, 2, 108, (X, 18))) * open_ * (1 - band), 0, 1)
        c = H.lerp(c, pore, 0.72 * p)
        h = -0.050 * p + 0.010 * (fib - 0.5) + 0.016 * body
        g = 0.70 - 0.24 * oil + 0.10 * (t.noise(6, 4, 109) - 0.5) + 0.10 * p - 0.04 * body
        # knocks: fibres crushed, dark and shiny at the bottom; long scores from ropes and rails; edges rubbed pale
        w = np.clip(wear * (0.9 * t.ridge + 0.6 * t.ridge2) * H.step(0.30, 0.62, t.noise(3.4, 4, 110)), 0, 1)
        c = H.lerp(c, early * 1.35, 0.55 * w)
        kn = H.step(0.30, 0.05, t.spots(17, 111 + seed) + 0.10 * (t.noise(3, 3, 112) - 0.5)) * H.step(0.44, 0.58, t.noise(26, 2, 113 + seed)) * dents
        s = np.maximum(t.scratches(int(60 * dents), 13, 0.09, None, 1, 114 + seed), t.scratches(int(26 * dents), 46, 0.10, X, 0.15, 115 + seed))
        c = H.lerp(c, pore * 1.3, 0.45 * kn + 0.50 * s)
        h = h - 0.16 * kn - 0.045 * s
        g = g - 0.10 * kn + 0.10 * s + 0.08 * w
        return c, g, np.zeros(len(t), np.float32), h
    return f


def hands(wood, held=(), dirt=0.45, grey=0.25, tone=(0.86, 0.80, 0.74), soot=(), seed=0):
    """A haft in use: darkened and rubbed smooth where the hands lie, grey and dry where they never come, dirt in every pore and dent. held: (from x, to x, how much);
    tone: what the years did to the colour of the fresh wood; soot: (from x, to x, how much), stretches black with oil, rust and smoke."""
    import hard as H
    def f(t):
        c, r, m, h = wood(t)
        c = c * np.asarray(tone, np.float32) * (0.80 + 0.40 * t.noise(46, 3, 79 + seed, ((1, 0, 0), 2.5)))[:, None]
        x = t.p[:, 0] + 14 * (t.noise(38, 3, 80 + seed) - 0.5)
        g = np.zeros(len(t), np.float32)
        for a, b, k in held:
            g = np.maximum(g, k * H.step(a - 26, a + 14, x) * H.step(b + 26, b - 14, x))
        g = g * (0.72 + 0.5 * t.noise(16, 4, 81, ((1, 0, 0), 3)))
        lum = c @ np.array([0.3, 0.6, 0.1], np.float32)
        dry = np.clip(grey * (1 - g) * (0.35 + 1.2 * t.noise(24, 5, 82 + seed, ((1, 0, 0), 5))), 0, 1)
        c = H.lerp(c, lum[:, None] * np.array([1.12, 1.05, 0.96], np.float32), 0.80 * dry)
        c = c * (1 - np.clip(dirt * g, 0, 0.9)[:, None] * np.array([0.78, 0.92, 1.05], np.float32))
        sweat = H.step(0.44, 0.70, t.noise(11, 5, 84 + seed, ((1, 0, 0), 2.2), 0.6)) * (0.35 + 0.65 * g)      # dirt lies in patches, not as a coat
        c = c * (1 - 0.42 * dirt / 0.45 * sweat)[:, None]
        r = r - 0.13 * g * (1 - 0.5 * t.hollow2) + 0.10 * dry + 0.05 * sweat + 0.10 * g * (t.noise(1.1, 3, 85) - 0.5)
        for a, b, k in soot:
            q = np.clip(k * H.step(a - 12, a + 10, x) * H.step(b + 12, b - 10, x) * (0.35 + 1.1 * t.noise(13, 5, 83 + seed, ((1, 0, 0), 2))), 0, 1)
            c, r = H.lerp(c, (0.030, 0.021, 0.015), 0.80 * q), r - 0.06 * q
        return np.clip(c, 0, 1), np.clip(r, 0.1, 1), m, h
    return f


# ------------------------------------------------------------------ the weapons

def cracked(wood, k, x0, x1, color=(0.022, 0.015, 0.010)):
    """Old cracks in a haft between x0 and x1, black with years of hands and oil: whatever lies below its skin."""
    import hard as H
    def f(t):
        c, r, m, h = wood(t)
        y, z, A, B, _ = k.at(t.p[:, 0].astype(float))
        below = 1 - (np.abs((t.p[:, 1] - y) / B) ** k.power + np.abs((t.p[:, 2] - z) / A) ** k.power) ** (1 / k.power)
        q = (H.step(0.012, 0.05, below) * H.step(x0, x0 + 4, t.p[:, 0]) * H.step(x1, x1 - 4, t.p[:, 0])).astype(np.float32)
        return H.lerp(c, np.asarray(color, np.float32), 0.85 * q), r + 0.1 * q, m, h
    return f


def handaxe(preview=None, view='front', keep=None):
    """A ship's smith's hatchet: a short bearded bit, a hammer poll that has driven many a bolt, an ash haft with a swelling foot, rawhide against missed blows."""
    S = M.Solids('handaxe')
    k = Shaft(rounded(0, 5.0, 19.2, 14.8, 6.5, -1) + [(20, 3.7, 19.0, 14.6), (42, 0.8, 17.2, 13.3), (72, -1.6, 15.3, 12.0), (120, -1.1, 15.0, 11.6), (200, 1.6, 15.7, 11.6),
               (290, 2.2, 16.3, 11.6), (370, 0.8, 16.7, 11.4), (430, 0, 16.5, 10.8), (446, 0, 15.9, 10.2)] + rounded(481, 0, 15.6, 9.8, 1.8, 1, 3), wander=1.3, seed=4, dents=11,
              rake=(-9, 0), n=40, per=7, flats=0.35)
    k.solid(S)
    lower = curve([(439.5, -56, 'c'), (437, -54.2, 'c'), (436.6, -48), (437.6, -36), (436, -22), (431, -7), (429.5, 0), (431, 8), (436, 21), (438.5, 32), (435, 48), (424, 66), (407, 86), (391, 102),
                   (383.5, 110.5, 'c')], 7)
    upper = curve([(470, -56, 'c'), (472.5, -54.2, 'c'), (473, -48), (472, -36), (473, -20), (474.6, -6), (475, 0), (474.5, 8), (473, 24), (473.5, 45), (476, 70), (480, 94), (482.6, 106, 'c')], 7)
    edge = curve([(383.5, 110.5, 'c'), (384.6, 113.6), (388.6, 115.9), (400, 118.8), (418, 121.5), (440, 121.4), (460, 118.4), (474, 114.0), (480.6, 110.6), (482.6, 106, 'c')], 8)
    h = Head(lower, upper, edge, 31, eye=(0, 33, 15.8), poll=[(-56, 9.6), (-54.2, 12.6), (-48, 13.2), (-36, 11.8), (-24, 11.4)], waist=6.4, crease=2.5, bevel=(9, 12, 10),
             chamfer=[(-56, 3.6), (-36, 4.0), (-22, 2.4), (-8, 1.5), (30, 1.3)], nicks=6, nick=0.9, seed=3)
    h.solid(S)
    bore(S, '_hole', k, 420, 490)
    marks = gouged(S, [h.score(ln, sg) for sg in (-1, 1) for ln in ([(434, 40 + sg * .5), (478, 38.8)], [(431, 44.5), (478, 43.0 + sg * .4)], [(447, 51.5), (453.5, 45.4), (460, 51.0)])])
    S('head = _head | cut(_hole)' + marks + ' | mat("iron")')                     # the smith's mark: two chisel lines across each cheek and a notch over them
    wedges(S, k, 481)
    strap(S, 'hide', k.g, width=13, thick=1.5, lap=0.22, span=(385, 427), mat='hide', per=30)
    for i, x in enumerate((384.5, 418.5)):
        cord(S, f'lash{i}', over(k.g, 1.9), r=0.85, span=(x, x + 8.6), mat='cord', per=24)
    return S.build(preview=preview, view=view, keep=keep), k, h


def recipe_handaxe():
    import hard as H
    parts, k, h = handaxe()
    parts = clean(parts)
    return dict(parts=parts, looks={'iron': iron(h, black=.85, rust=.34, ground=32, hone=2.0, weld=25, seed=1, struck=[(0, 0, -1)]), 'steel': iron(None, black=.3, rust=.5, facet=6, dent=.06),
                                    'wood': hands(stave('ash', (0, 48, 52), dents=1.0), [(30, 170, 1.0), (330, 384, .4)], soot=[(425, 500, .8)]),
                                    'wedge': hands(H.wood('oak', along=(0, 0, 1), centre=(460, 30, 0), wear=.1, oil=.3, dents=.1), tone=(.6, .53, .47), soot=[(425, 500, .7)]),
                                    'hide': hide((0.120, 0.068, 0.035), .7, seed=2), 'cord': H.rope((0.21, 0.155, 0.095), pitch=1.75, lay=1.9)},
                grip=(96, -1), density={'head': 1.25, 'wedge': 1.3, 'iron_wedge': 1.3}, reach=0.04, fine=('lash0', 'lash1'),
                close=[dict(turn=(14, 0, 12), at=(438, 0, 32), span=245, tall=.82, label='Kopf'), dict(turn=(8, 0, -62), at=(450, 0, 30), span=220, tall=.86, label='Auge und Keile'),
                       dict(turn=(-38, 0, -34), at=(440, 0, -10), span=210, tall=.62, label='Hammerbahn, von unten'), dict(turn=(12, 0, 10), at=(95, 0, 0), span=250, tall=.36, label='Griff')])


def boardingaxe(preview=None, view='front', keep=None):
    """A sailor's axe: bit in front, teeth under it that drag burning rigging away and draw nails, a down-curved fluke behind to climb and prise with, langets because
    everyone prises with it, a hook to carry it at the belt with both hands free."""
    S = M.Solids('boardingaxe')
    L = 622
    k = Shaft(rounded(0, 0, 21.0, 17.0, 7, -1) + [(20, 0, 20.4, 16.4), (38, 0, 17.0, 13.4), (60, 0, 16.0, 12.6), (120, 0, 16.4, 12.6), (180, 0, 16.6, 12.6), (300, 0, 17.0, 12.4), (420, 0, 17.4, 12.0),
               (540, 0, 17.2, 11.6), (560, 0, 16.4, 11.0)] + rounded(L, 0, 16.0, 10.6, 1.8, 1, 3), wander=1.6, seed=11, dents=9, n=36, per=8, flats=0.25)
    k.solid(S)
    lower = curve([(562.0, -42, 'c'), (562.6, -39), (564.6, -35.5), (561, -30), (555.5, -17), (552.4, -3), (552.6, 8), (556, 24), (558.5, 38), (556.6, 52), (547, 70), (533, 88), (517, 103.5), (505.5, 113, 'c')], 7)
    upper = curve([(599.0, -42, 'c'), (598.4, -39), (596.4, -35.5), (599.5, -29), (605, -16), (608, -2), (608, 10), (606.4, 25), (606.6, 45), (609, 70), (612.5, 95), (614.5, 111, 'c')], 7)
    edge = curve([(505.5, 113, 'c'), (506.0, 116), (509.5, 118.6), (522, 122.0), (542, 125.4), (562, 126.2), (584, 124.0), (602, 119.4), (611.5, 115.6), (614.5, 111, 'c')], 8)
    h = Head(lower, upper, edge, 33, eye=(0, 33, 17.0), poll=[(-42, 11.4), (-39, 12.2), (-35.5, 10.6), (-30, 11.0)], waist=7.4, crease=2.6, bevel=(9, 12, 10), chamfer=[(-42, 2.6), (-30, 2.6), (-10, 1.6), (30, 1.4)],
             nicks=7, nick=1.3, seed=5, columns=24, rows=(22, 24))
    h.solid(S)
    p = curve([(580.8, -20), (580.4, -34), (579.4, -46), (576.0, -68), (569.0, -92), (557, -117), (540, -140), (527.5, -152)], 7)
    prong(S, '_fluke', p, [(0, 9.0), (0.10, 9.4), (0.22, 9.2), (0.5, 7.6), (0.78, 5.0), (0.93, 2.3), (1, 0.45)], [(0, 14.5), (0.10, 14.6), (0.22, 13.4), (0.5, 10.4), (0.78, 6.6), (0.93, 2.9), (1, 0.5)],
          [(0, .30), (0.6, .26), (1, .2)])
    # three teeth filed into the border under the bit, looking back to the haft
    d = unit(_on(lower, np.array([0.74]))[0] - _on(lower, np.array([0.57]))[0])
    n = np.array([d[1], -d[0]])                                                  # into the blade
    for i, u in enumerate((0.565, 0.638, 0.711)):
        a = _on(lower, np.array([u]))[0] + n * (0.8, -0.3, 0.9)[i]
        S(f'_tooth{i} = extrude2d({pts([a - n * 6 - d * 4.4, a + n * 7.0 - d * 3.8, a + n * 7.4 - d * 3.0, a + n * 7.0 - d * 2.0, a - n * 6 + d * 11.0])}, -20, 20) | rot(90,0,0)')
    bore(S, '_hole', k, 540, 630)
    S('head = _head | add(__fluke) | cut(_hole) | cut(_tooth0) | cut(_tooth1) | cut(_tooth2) | mat("iron")')
    wedges(S, k, L, iron=False)
    for i, side in enumerate(('-y', '+y')):                                      # one forging with the eye: they come out of it
        langet(S, f'langet{i}', k, side, leaf(572, 432, 10.5, 7.6, tip=13, neck=1.6), thick=2.5, mat='iron', seed=2 + i)
    at = [(x, side) for side in ('-y', '+y') for x in (543, 497, 449)]
    rivets(S, 'studs', [(k.flank(np.array([x]), np.array([0.4]), side)[0][0] + 2.4 * k.flank(np.array([x]), np.array([0.0]), side)[1], k.flank(np.array([x]), np.array([0.0]), side)[1])
                        for x, side in at if (x, side) != (497, '+y')], r=3.6, h=1.7, seed=3, mat='iron', n=16)
    # the belt hook: a flat spring under the middle rivet of the left langet
    y = float(k.flank(np.array([497.0]), np.array([0.0]), '+y')[0][0, 1]) + 2.5
    P = curve([(510, y + 0.9), (497, y + 1.0), (484, y + 1.3), (474, y + 4.6), (462, y + 9.6), (440, y + 11.2), (412, y + 10.4), (386, y + 8.0), (374, y + 7.6), (364, y + 9.6), (357, y + 14.0)], 5)
    u = _run(P)[0]
    bar(S, 'belthook', np.stack([P[:, 0], P[:, 1], 0 * u + k.at(497.0)[1]], 1), along([(0, 7.8), (0.10, 9.0), (0.30, 7.6), (0.8, 6.0), (0.95, 6.4), (1, 4.6)], u), 14,
        along([(0, 1.3), (0.3, 1.45), (0.9, 1.15), (1, .9)], u) / along([(0, 7.8), (0.10, 9.0), (0.30, 7.6), (0.8, 6.0), (0.95, 6.4), (1, 4.6)], u), up=(0, 0, 1), power=5.0, mat='iron')
    rivets(S, 'hookstud', [((497.0, y + 1.9, float(k.at(497.0)[1])), (0, 1, 0))], r=4.0, h=1.9, seed=8, mat='iron', n=16)
    cord(S, 'whip', k.g, r=1.25, span=(56, 166), mat='marline', per=18)
    turkshead(S, 'knot0', k, 49, 9.5, 3, 5, 1.25, 2, mat='marline')
    turkshead(S, 'knot1', k, 172, 9.5, 3, 5, 1.25, 2, .6, mat='marline')
    return S.build(preview=preview, view=view, keep=keep), k, h


def recipe_boardingaxe():
    import hard as H
    parts, k, h = boardingaxe()
    parts = clean(parts)
    number = [[(568, 58), (577, 76)], [(577, 58), (568, 76)], [(582, 76), (586.5, 58), (591, 76)], [(596, 58), (596, 76)]]                                      # its place in the arms rack
    work = lambda t: np.maximum(H.step(50, 30, h.where(t.p)[0] + 14 * (t.noise(16, 4, 5) - 0.5)), H.step(-112, -138, t.p[:, 2] + 16 * (t.noise(12, 4, 6) - 0.5)) * (t.p[:, 2] < -60))
    metal = iron(h, black=.70, rust=.62, ground=30, hone=2.6, weld=0, seed=2, lines=[(number, 1.3, .35, -1)], bright=[((527, -152), 22, .8)])
    fit = iron(None, black=.5, rust=.7, facet=9, dent=.08, seed=5)
    dark = dict(gone=.22, seed=3)
    return dict(parts=parts, looks={'head': coat(metal, bare=work, **dark), 'iron': coat(fit, gone=.40, seed=4), 'belthook': coat(fit, gone=.62, seed=6),
                                    'wood': hands(stave('ash', (0, 52, 40), dents=1.0, seed=3), [(170, 250, .7), (0, 40, .8)], tone=(.70, .60, .52), soot=[(425, 640, .8)]),
                                    'wedge': hands(H.wood('oak', along=(0, 0, 1), centre=(600, 30, 0), wear=.1, oil=.3, dents=.1), tone=(.6, .53, .47), soot=[(580, 640, .7)]),
                                    'marline': H.rope((0.150, 0.105, 0.066), pitch=2.575, lay=2.4, tar=.35)},
                grip=(112, 0), density={'head': 1.2, 'wedge': 1.3}, reach=0.04, fine=('knot0', 'knot1', 'studs', 'hookstud'),
                close=[dict(turn=(14, 0, 12), at=(556, 0, -12), span=330, tall=.92, label='Kopf'), dict(turn=(10, 0, 158), at=(480, 0, -10), span=330, tall=.6, label='Links: Federn, Niete, Gürtelhaken'),
                       dict(turn=(8, 0, -62), at=(580, 0, -10), span=300, tall=.9, label='Auge und Keil'), dict(turn=(14, 0, 10), at=(110, 0, 0), span=260, tall=.36, label='Griff')])


def battleaxe(preview=None, view='front', keep=None):
    """A crescent as broad as a man's chest on a slim neck, a diamond-pointed hammer behind it for a counterweight, long langets, two hands of dark oak."""
    S = M.Solids('battleaxe')
    L = 1092
    k = Shaft([(6, 0, 18.6, 15.0), (40, 0, 19.2, 15.4), (90, 0, 17.6, 14.0), (180, 0, 17.0, 13.6), (300, 0, 17.6, 13.8), (420, 0, 17.4, 13.6), (560, 0, 17.8, 13.8), (700, 0, 18.4, 13.8), (860, 0, 19.0, 13.8),
               (990, 0, 19.2, 13.6), (1012, 0, 18.6, 13.2)] + rounded(L, 0, 18.2, 12.8, 2.2, 1, 3), wander=2.6, seed=21, dents=12, dent=.9, n=36, per=10, flats=0.4)
    k.solid(S, more=hacks(S, k, [(664, 84, 2.6, 4.2, 18), (683, 70, 1.7, 3.0, 24), (703, 98, 3.2, 5.0, -12), (668, 250, 1.8, 3.4, 30), (725, 60, 1.4, 2.6, 8), (318, 100, 1.5, 3.0, -20)], 3))
    lower = curve([(1018, -34, 'c'), (1015, -22), (1007.5, -8), (1005, 0), (1007.5, 8), (1015, 24), (1019, 40), (1016.5, 58), (1006, 78), (985, 95), (950, 107), (905, 113.5), (862, 116), (831, 118.5, 'c')], 7)
    upper = curve([(1064, -34, 'c'), (1066, -22), (1072, -8), (1074, 0), (1072, 8), (1066, 24), (1063.5, 40), (1067, 58), (1079, 77), (1098, 91), (1122, 100), (1149, 107, 'c')], 7)
    edge = curve([(831, 118.5, 'c'), (832, 121.5), (837, 127), (862, 149.5), (900, 174), (950, 193.5), (1000, 200.5), (1048, 194.5), (1092, 174.5), (1125, 145.5), (1147, 115.5), (1150.4, 109.6), (1149, 107, 'c')], 8)
    h = Head(lower, upper, edge, 42, eye=(0, 36, 21.0), poll=[(-34, 12.5), (-24, 13.5)], waist=7.6, crease=2.5, bevel=(8, 15, 8), chamfer=[(-34, 3), (-20, 2.6), (0, 1.8), (40, 1.6)], nicks=9, nick=1.5, seed=7,
             columns=34, rows=(20, 30), hollow=1.35, blows=(24.0, 0.38))
    h.solid(S)
    block(S, 'poll', [(-26, 20.0, 12.4), (-33, 17.6, 11.6), (-40, 16.6, 11.6), (-46, 18.2, 13.6), (-51, 22.4, 18.2), (-55, 23.6, 19.4), (-76, 24.4, 20.2), (-80, 23.2, 19.0), (-97, 2.6, 2.4)], facets=4, corner=1.24, x=1041)
    bore(S, '_hole', k, 996, 1100)
    holes = ''
    for i, (x, z, r) in enumerate(((1029.6, 96, 7.2), (1050.4, 96, 7.2), (1040, 114, 7.2))):       # a trefoil pierced through the neck
        S(f'_p{i} = cyl({r},60,axis=y) | move({x},0,{z})')
        holes += f' | cut(_p{i})'
    marks = gouged(S, [h.score(ln, sg, 1.9, .65, 6) for sg in (-1, 1) for ln in ([(1021, 47.5), (1062, 46.5 + sg * .5)], [(1020, 52.5 + sg * .5), (1064.5, 52)])])
    S('head = _head | add(_poll) | cut(_hole)' + holes + marks + ' | mat("iron")')
    wedges(S, k, L)
    for i, side in enumerate(('-y', '+y')):
        langet(S, f'langet{i}', k, side, leaf(1050, 742, 12.5, 8.6, tip=20, neck=2.2), thick=2.9, mat='iron', seed=12 + i, per=8)
    spots = []
    for side in ('-y', '+y'):
        for x in (985, 922, 846, 764):
            q, n = k.flank(np.array([float(x)]), np.array([0.3]), side)
            spots.append((q[0] + 2.8 * n, n))
    rivets(S, 'studs', spots, r=4.4, h=2.1, seed=5, mat='iron', n=18)
    collar(S, 'ring', k, band(883, 899, 2.6, 0.9, 0.8), mat='iron', wob=.35, seed=4, bulge=(10.8, 2.7))
    # the shoe: a forged cup with a rolled rim, pinned from both sides
    cup(S, 'shoe', k, [(0, 1.2, .55), (0.6, 2.4, .84), (3.5, 2.8, .97), (9, 2.8), (52, 2.5), (54, 3.8), (58, 4.2), (61.5, 3.6), (63, 2.2), (63.2, -1.2)], mat='iron')
    rivets(S, 'pins', [(k.flank(np.array([x]), np.array([s]), side)[0][0] + 2.4 * k.flank(np.array([x]), np.array([0.0]), side)[1], k.flank(np.array([x]), np.array([0.0]), side)[1])
                       for side, x, s in (('-y', 34.0, 3.0), ('+y', 30.0, -2.0))], r=3.4, h=1.5, seed=6, mat='iron', n=16)
    strap(S, 'grip', k.g, width=21, thick=2.0, lap=0.20, span=(372, 610), mat='leather', per=30)
    for i, (x, x1) in enumerate(((371.0, 386.8), (587.0, 605.4))):
        cord(S, f'lash{i}', over(k.g, 2.9), r=1.25, span=(x, x1), mat='cord', per=24)
    return S.build(preview=preview, view=view, keep=keep), k, h


def recipe_battleaxe():
    import hard as H
    parts, k, h = battleaxe()
    parts = clean(parts)
    rims = [inlaid(h.lower, -9.0, 0.42, 0.93), inlaid(h.upper, 9.0, 0.44, 0.93)]
    body = iron(h, black=.80, rust=.42, ground=46, hone=2.6, weld=33, seed=3, facet=17, dent=.24, polish=.6, struck=[(0, 0, -1)], bright=[((1041, -78), 26, .7)], lines=[(rims, 1.9, .42)])
    fit = iron(None, black=.8, rust=.5, facet=9, dent=.08, seed=6)
    return dict(parts=parts, looks={'head': body, 'iron': fit, 'shoe': iron(None, black=.55, rust=.6, facet=10, dent=.10, seed=8), 'steel': fit,
                                    'wood': hands(stave('oak', (0, 50, 46), dents=1.0, seed=5), [(70, 270, .9), (612, 700, .5)], tone=(.62, .52, .45), soot=[(930, 1100, .8), (60, 80, .7)]),
                                    'wedge': hands(H.wood('oak', along=(0, 0, 1), centre=(1070, 30, 0), wear=.1, oil=.3, dents=.1), tone=(.6, .53, .47), soot=[(1000, 1100, .7)]),
                                    'leather': hide((0.074, 0.037, 0.019), held=[(420, 560, 1.0)]), 'cord': H.rope((0.150, 0.112, 0.070), pitch=2.575, lay=2.4, tar=.2)},
                grip=(490, 0), density={'head': 1.15, 'wedge': 1.3, 'iron_wedge': 1.3, 'haft': .85}, reach=0.05, fine=('lash0', 'lash1', 'studs', 'pins'),
                close=[dict(turn=(12, 0, 12), at=(995, 0, 52), span=400, tall=.86, label='Kopf'), dict(turn=(-30, 0, -40), at=(1030, 0, 0), span=300, tall=.74, label='Rückseite: Diamanthammer, von unten'),
                       dict(turn=(14, 0, 10), at=(800, 0, 0), span=300, tall=.36, label='Federn, Niete, Ring, Hiebkerben'), dict(turn=(14, 0, 10), at=(490, 0, 0), span=300, tall=.34, label='Griff'),
                       dict(turn=(16, 0, 34), at=(80, 0, 0), span=240, tall=.5, label='Schuh')])


def clean(parts, error=0.012, turn=0.04):
    """The parts without the triangles that say nothing: the surface strays by `error` mm at most. The slivers that booleans and fine grids leave would each become an
    island of the atlas, too small for a single texel, and show as black dashes; without them the maps have a third of the seams."""
    import hard as H
    out = {}
    for k, q in parts.items():
        t = [H.simplify(q.v, q.tri[q.label == m], min(error / 1000, 0.1 * q.thick), q.n, turn) for m in np.unique(q.label)] if len(np.unique(q.label)) == 1 else [q.tri]
        lab = np.repeat(q.label[:1], len(t[0])) if len(np.unique(q.label)) == 1 else q.label
        use, tri = np.unique(t[0], return_inverse=True)
        out[k] = type(q)(q.name, q.v[use], q.n[use], tri.reshape(-1, 3), lab, q.thick)
    print(f'CLEAN {sum(len(q.tri) for q in parts.values())} -> {sum(len(q.tri) for q in out.values())} triangles')
    return out


def breaker_lines():
    """The borders and the edge of Brytari's blade."""
    lower = curve([(1000, -26, 'c'), (998, -16), (987, -5), (984, 0), (987, 6), (1000, 22), (1006, 40), (1004, 62), (996, 84), (978, 104), (950, 117), (905, 123.5), (850, 126), (800, 127.5), (771, 129, 'c'), (765, 150), (762, 175),
                   (761.5, 199, 'c')], 7)
    upper = curve([(1062, -26, 'c'), (1064, -16), (1074, -5), (1077, 0), (1074, 6), (1062, 22), (1058, 42), (1062, 75), (1071, 110), (1082, 150), (1092, 185), (1098, 207, 'c')], 7)
    edge = curve([(761.5, 199, 'c'), (763, 203), (768, 206), (800, 212.5), (860, 220.5), (930, 226), (1000, 226.5), (1050, 222), (1085, 215), (1095, 211.5), (1098, 207, 'c')], 8)
    return lower, upper, edge


def stroke(p, line, width, height, fade=0.18, sharp=1.0, steps=7):
    """A line drawn into a relief: mm to add at places p (n, 2). height > 0: a ridge, < 0: a groove, `width` mm broad, running out over `fade` of its length at both ends.
    sharp: 1 a V, 2 a round furrow."""
    from scipy.spatial import cKDTree
    q = curve(line, steps) if len(line) > 2 else np.asarray(line, float)
    u = np.linspace(0, 1, 400)
    d, i = cKDTree(_on(q, u)).query(p)
    run = np.minimum(ease(0, fade, u[i]), ease(1, 1 - fade, u[i])) if fade else 1.0
    return height * np.clip(1 - (2 * d / (width * (0.35 + 0.65 * run))) ** sharp, 0, 1) * run


class Relief:
    """A body forged and chiselled in the round out of a thick plate: an outline (x, z) and, at every place in it, how far its two skins stand from the middle plane:
    height(p, d, side) in mm, from places (n, 2), their distance to the outline and the side, -1 (right) or 1. strokes: [(line, width, height[, dict of the rest])] of
    stroke(), laid over it on both sides; their lines become lines of the mesh, so they are clean at any size. guides: more lines (x, z) that shall be edges of the mesh,
    where the form has a crease. step: mm between its other points; lean(p): mm by which it is bent to the left, as a plate that hit something."""

    def __init__(self, line, height, strokes=(), step=1.0, rings=(0.16, 0.5, 1.1, 2.0, 3.1), guides=(), lean=None):
        import bpy  # noqa: F401  (mathutils comes with it)
        from mathutils.geometry import delaunay_2d_cdt
        from scipy.spatial import cKDTree
        q = np.asarray(line, float)
        out = []
        for a, b in zip(q, np.roll(q, -1, 0)):
            m = max(1, int(math.ceil(np.linalg.norm(b - a) / (0.9 * step))))
            out += [a + (b - a) * i / m for i in range(m)]
        q = np.array(out)
        if (q[:, 0] * np.roll(q[:, 1], -1) - np.roll(q[:, 0], -1) * q[:, 1]).sum() < 0:
            q = q[::-1]
        dense = np.concatenate([a + (b - a) * np.linspace(0, 1, 8, endpoint=False)[:, None] for a, b in zip(q, np.roll(q, -1, 0))])
        self.tree = cKDTree(dense)
        def inside(p):
            a, b = q, np.roll(q, -1, 0)
            x, y = p[:, :1], p[:, 1:]
            with np.errstate(divide='ignore', invalid='ignore'):
                hit = ((a[:, 1] > y) != (b[:, 1] > y)) & (x < (b[:, 0] - a[:, 0]) * (y - a[:, 1]) / (b[:, 1] - a[:, 1]) + a[:, 0])
            return hit.sum(1) % 2 == 1
        T = unit(np.roll(q, -1, 0) - np.roll(q, 1, 0))
        N = np.stack([-T[:, 1], T[:, 0]], 1)
        P = [q]
        for d in rings:                                                         # rows of points along the outline, where the shoulders are round
            c = (q + N * d)[::max(1, int(d / (0.8 * step)))]
            P.append(c[(self.tree.query(c)[0] > 0.93 * d) & inside(c)])
        S = []
        for l, w, a, *more in strokes:
            c = curve(l, 7) if len(l) > 2 else np.asarray(l, float)
            u = np.linspace(0, 1, max(4, int(_run(c)[1] / (0.75 * step))))
            fade = (more[0] if more else {}).get('fade', 0.18)
            r = np.minimum(ease(0, fade, u), ease(1, 1 - fade, u)) if fade else 1 + 0 * u
            c = _on(c, u)
            t = unit(np.gradient(c, axis=0))
            t = np.stack([-t[:, 1], t[:, 0]], 1) * (w / 2 * (0.35 + 0.65 * r))[:, None]
            S += [c, c + t, c - t] + ([c + t / 2, c - t / 2] if w > 3.2 * step else [])
        if S:                                                                   # none nearer to another than half a step, the middle lines first
            S = np.concatenate(S[::1])
            S = S[inside(S) & (self.tree.query(S)[0] > 0.45 * step)]
            free = np.ones(len(S), bool)
            for i, j in sorted(cKDTree(S).query_pairs(0.42 * step)):
                if free[i]:
                    free[j] = False
            S = S[free]
            P = [q] + [c[cKDTree(S).query(c)[0] > 0.5 * step] for c in P[1:]] + [S]
        E, base = [], sum(len(c) for c in P)
        for l in guides:
            l = np.asarray(l, float)
            c = _on(l, np.linspace(0, 1, max(3, int(_run(l)[1] / step) + 1)))
            c = c[inside(c) & (self.tree.query(c)[0] > 0.02)]
            E += [(base + i, base + i + 1) for i in range(len(c) - 1) if np.linalg.norm(c[i + 1] - c[i]) < 2.2 * step]
            P.append(c)
            S = np.concatenate([S, c]) if len(S) else c
            base += len(c)
        lo, hi = q.min(0), q.max(0)
        g = np.stack(np.meshgrid(np.arange(lo[0], hi[0], step), np.arange(lo[1], hi[1], step * 0.87)), -1)
        g[1::2, :, 0] += step / 2
        g = g.reshape(-1, 2)
        g = g[(self.tree.query(g)[0] > (rings[-1] if len(rings) else 0) + 0.6 * step) & inside(g)]
        P.append(g[cKDTree(S).query(g)[0] > 0.6 * step] if len(S) else g)
        P = np.concatenate(P)
        v, _, f, *_ = delaunay_2d_cdt([tuple(k) for k in P], E, [list(range(len(q)))], 1, 1e-6)
        self.P, self.F, self.n = np.array([tuple(k) for k in v]), np.array(f), len(q)
        d = self.tree.query(self.P)[0]
        cut = sum((stroke(self.P, l, w, a, **(more[0] if more else {})) for l, w, a, *more in strokes), np.zeros(len(self.P)))
        self.height = [np.maximum(height(self.P, d, side) + cut, 0.2) for side in (-1, 1)]
        self.lean = lean(self.P) if lean is not None else np.zeros(len(self.P))

    def at(self, x, z, side):
        """How far its skin is from the middle plane at (x, z)."""
        from scipy.interpolate import LinearNDInterpolator
        return LinearNDInterpolator(self.P, self.height[0 if side < 0 else 1])(x, z)

    def solid(self, S, name):
        n, m = len(self.P), self.n
        v = np.concatenate([np.stack([self.P[:, 0], s * h + self.lean, self.P[:, 1]], 1) for s, h in zip((-1, 1), self.height)])
        f = [tuple(t) for t in self.F] + [tuple(n + i for i in t[::-1]) for t in self.F] + [(j, i, n + i, n + j) for i, j in ((i, (i + 1) % m) for i in range(m))]
        c = v - v.mean(0)
        if sum(np.dot(c[t[0]], np.cross(c[t[i]], c[t[i + 1]])) for t in f for i in range(1, len(t) - 1)) < 0:
            f = [t[::-1] for t in f]
        S.mesh(name, v, f)
        return self


def shoulder(d, r, rim, power=2.2):
    """How a forged body rounds off towards its outline: from `rim` at the outline to 1 at r mm inside it."""
    s = np.clip(d / r, 0, 1)
    return rim + (1 - rim) * (1 - (1 - s) ** power) ** (1 / power)


def wolfhead():
    """The wolf that looks out of Brytari's back, ears laid flat, its muzzle beaten blunt on doors: a Relief, drawn as (forwards from z = -10, upwards from x = 1000)."""
    to = lambda q: [(1000 + u, -10 - f, *c) for f, u, *c in q]
    line = curve(to([(0, 5, 'c'), (14, 3.5), (19, 3.0), (25, -0.5, 'c'), (28, 4.5), (34.5, 1.5, 'c'), (37, 7.5), (43.5, 6.0, 'c'), (46, 11.0), (56, 14.0), (65, 17.2), (71, 19.0), (76.5, 20.6), (80, 23.5), (80.6, 27.5, 'c'),
                     (78.6, 29.4), (77.0, 34.6, 'c'), (73.4, 29.2), (66, 28.6), (57, 29.0), (48, 31.6, 'c'), (54, 33.8), (62, 35.0), (67.4, 35.8), (70.8, 28.8, 'c'), (73.4, 36.2), (79, 37.6), (86, 38.2), (90.4, 40.4), (92, 44),
                     (92.4, 48.5), (91.6, 53.0), (88.5, 55.6), (83, 55.6), (76, 54.6), (68, 55.4), (62, 58.0), (57, 62.8), (51, 66.0), (45, 67.6), (41, 70.0, 'c'), (36, 77), (30, 83.5), (21, 88.5, 'c'), (22.5, 81), (24.5, 75),
                     (21, 70.5), (13, 66.0), (0, 63, 'c')]), 5, closed=True)
    deep = [(0, 12.8), (17, 12.8), (24, 14.8), (34, 16.8), (43, 17.6), (52, 15.6), (60, 12.6), (70, 11.2), (82, 11.0), (92, 12.0)]
    def height(p, d, side):
        f, u = -10 - p[:, 1], p[:, 0] - 1000
        front = ease(82, 90, f)
        h = along(deep, f) * (1 - 0.20 * ease(33.5, 27.5, u) * ease(45, 52, f)) * shoulder(d, 9.5 - 4 * front, 0.40 + 0.32 * front, 1.75)      # the lower jaw is slimmer
        h = h + 1.6 * np.exp(-((f - 44) / 9) ** 2 - ((u - 38) / 10) ** 2)                 # the cheek's muscle
        return h - 5.0 * np.clip(1 - np.hypot((f - 53) / 5.8, (u - 53.4) / 4.4) ** 2, 0, 1) ** 0.8      # the socket
    lines = [([(40, 63.5), (48, 61), (56, 57.5), (61.5, 52.5)], 7.5, 2.4, dict(sharp=2)), ([(60, 49.5), (52, 47), (44.5, 49.5)], 4.5, 1.2, dict(sharp=2)),                # brow and lower lid
             ([(65.5, 54.5), (64, 49), (59.5, 44), (53, 42)], 3.2, -1.6), ([(71, 54), (70, 48.5), (66, 43.5), (60.5, 41)], 3.0, -1.4), ([(76.5, 54), (76, 48.5), (72.5, 44), (67.5, 41.5)], 2.8, -1.2),      # the snarl
             ([(82.5, 46.0), (87, 45.4), (89, 48.6), (86.6, 51.6)], 3.0, -2.2), ([(77, 40.8), (83, 42.2), (90, 43.0)], 2.4, -1.1), ([(50, 26.8), (58, 24.6), (68, 24.4), (77, 25.0)], 2.2, -1.0),
             ([(47, 58), (37, 57), (27, 52), (18, 50)], 4.2, -2.2), ([(47, 46), (38, 45), (28, 39), (18, 36)], 4.4, -2.4), ([(45, 34), (37, 31), (28, 24), (19, 20)], 4.4, -2.4), ([(45, 22.5), (38, 18.5), (30, 11), (22, 7)], 4.0, -2.2),       # the mane
             ([(41, 52), (32, 49), (23, 44)], 2.4, -1.1), ([(40, 39.5), (32, 35), (23, 29)], 2.4, -1.1), ([(40, 28), (33, 23), (26, 16)], 2.4, -1.1), ([(39, 69), (33, 75.5), (25.5, 83)], 5.4, -2.8, dict(sharp=1.5))]
    lines += [([(f0, 34.6), (f0 + .5, 39.4)], 1.9, -1.1, dict(fade=.1)) for f0 in (55.5, 59.4, 63.2)] + [([(f0, 28.6), (f0 + .3, 25.4)], 1.9, -1.1, dict(fade=.1)) for f0 in (55, 59, 63, 67)]           # the back teeth
    lines += [([(53 + e * 5.8 * math.cos(a), 53.4 + e * 4.4 * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 25)], .8, 0.0, dict(fade=0)) for e in (1.0, 0.72)]       # the rim of the socket
    return Relief(line, height, [(to(q), *a) for q, *a in lines], 1.45, rings=(0.22, 0.8, 1.9, 3.3))


def brytari(preview=None, view='front', keep=None):
    """Brytari, the Breaker: a bearded axe an old smith of the fjords made for one man's reach. A wolf bites a serpent in silver and copper on its cheeks and looks out of
    its back; that muzzle has been beaten flat on doors. The haft has been split, bound and bound again; what it did is counted on it in fives."""
    S = M.Solids('brytari')
    L = 1088
    k = Shaft([(8, 0, 20.4, 16.6), (60, 0, 20.6, 16.8), (110, 0, 18.6, 15.2), (200, 0, 17.8, 14.6), (320, 0, 18.6, 15.0), (450, 0, 18.4, 14.8), (600, 0, 18.8, 15.0), (800, 0, 20.0, 15.4), (940, 0, 21.0, 15.8),
               (985, 0, 21.0, 15.8), (1006, 0, 20.4, 15.2)] + rounded(L, 0, 20.0, 14.8, 2.6, 1, 3), wander=3.6, seed=33, dents=12, dent=1.1, n=28, per=16, flats=0.5)
    # the split in it, from under the leather to the lower band
    u = np.linspace(0, 1, 40)
    xs = 196 + 150 * u
    q = np.array([k.flank(np.array([x]), np.array([2.0 + 2.6 * math.sin(x / 19) + 1.1 * math.sin(x / 7.3)]), '-y')[0][0] for x in xs])
    w = 0.75 * np.minimum(1, 5 * np.minimum(u, 1.05 - u)) + 0.08
    S.skin('_split', np.stack([np.stack([q[:, 0], q[:, 1] - 1.5, q[:, 2] - w * 1.4], 1), np.stack([q[:, 0], q[:, 1] - 1.5, q[:, 2] + w * 1.4], 1), np.stack([q[:, 0], q[:, 1] + 7, q[:, 2] + 0.5 * w + 1], 1),
                               np.stack([q[:, 0], q[:, 1] + 7, q[:, 2] - 0.5 * w + 1], 1)], 1))
    k.solid(S, more=' | cut(_split)' + hacks(S, k, [(742, 88, 2.8, 5.0, 16), (763, 74, 1.8, 3.2, 28), (944, 280, 2.2, 4.0, 10), (150, 95, 1.4, 3.0, -25)], 5))
    lower, upper, edge = breaker_lines()
    h = Head(lower, upper, edge, 42, eye=(0, 40, 26.5), poll=[(-26, 15.8), (-16, 17)], waist=10.0, crease=3.3, bevel=(12, 18, 12), keen=0.5, chamfer=[(-26, 2.4), (0, 2.2), (30, 2.0), (45, 1.8)],
             nicks=[(.14, 1.0, 1.4), (.23, 2.2, 3.4), (.31, .7, 1.0), (.42, 1.3, 1.8), (.49, .6, .9), (.60, 1.7, 1.7), (.66, .8, 1.2), (.77, 1.1, 2.2), (.90, .9, 1.3)], seed=9, columns=25, rows=(14, 22), hollow=1.3, blows=(22.0, 0.40))
    h.solid(S)
    w = wolfhead().solid(S, '_wolf0')
    # its mouth is hollow, so that the fangs stand in pairs, and the forehead runs through between the ears
    S('_maw = box(11.0,9.0,44) | bevel("sharp", 1.2, 1) | rot(0,-3,0) | move(1032.2,0,-86)')
    S('_brow = cyl(7.6,64,axis=z) | rot(0,-17,0) | move(1084.0,0,-34)')
    S('_wolf = _wolf0 | cut(_maw) | cut(_brow)')
    bore(S, '_hole', k, 975, 1100)
    S('head = _head | add(_wolf) | cut(_hole) | mat("iron")')
    y = float(w.at(1053.6, -63, -1))
    ball(S, 'eye', (1053.6, -(y + 0.3), -63), 3.5, (1, 1, 1.25), mat='silver')           # one eye is left
    wedges(S, k, L)
    # the rivet through eye and haft, over square roves
    for i, sg in enumerate((-1, 1)):
        S(f'rove{i} = box({25 - 0.8 * i},{3.4 - 0.2 * i},{24.6 + 0.9 * i}) | bevel("sharp", 1.0, 2) | rot(0,{41 + 5 * i},0) | move(1031,{sg * 27.2},0) | mat("iron")')
    rivets(S, 'bolt', [((1031, sg * 28.6, 0), (0, sg, 0)) for sg in (-1, 1)], r=7.4, h=4.0, seed=4, mat='iron', n=24)
    # iron let into the front of the haft, where it kept being hit
    langet(S, 'splint', k, '+z', leaf(1012, 800, 9.0, 7.0, tip=14, neck=1.0), thick=2.6, mat='iron', seed=21, per=8, wob=.4)
    rivets(S, 'nails', [(k.flank(np.array([float(x)]), np.array([s]), '+z')[0][0] + np.array([0, 0, 2.5]), (0, 0, 1)) for x, s in ((966, 0.6), (922, -1.0), (872, 0.8), (822, 0))], r=3.9, h=1.7, seed=9, mat='iron', n=16)
    for i, (x, w_) in enumerate(((232, 15.0), (296, 19.0))):
        collar(S, f'band{i}', k, band(x, x + w_, 2.4, 0.9, 0.8), mat='iron', wob=.7, seed=30 + i)
    cup(S, 'shoe', k, [(0, 1.0, .42), (0.8, 2.6, .80), (4.5, 3.2, .97), (11, 3.3), (30, 3.1), (62, 2.7), (64.5, 4.4), (69, 4.9), (73.5, 4.2), (75.5, 2.2), (75.8, -1.2)], mat='iron')
    rivets(S, 'pins', [(k.flank(np.array([x]), np.array([s]), side)[0][0] + 2.7 * k.flank(np.array([x]), np.array([0.0]), side)[1], k.flank(np.array([x]), np.array([0.0]), side)[1])
                       for side, x, s in (('-y', 44.0, 2.0), ('+y', 48.0, -2.0))], r=4.2, h=1.9, seed=6, mat='iron', n=16)
    sleeve(S, 'grip', 'thong', k, 342, 612, 206)
    turkshead(S, 'knot0', k, 338, 11.5, 3, 5, 1.5, 2, mat='cord', sides=6)
    turkshead(S, 'knot1', k, 616, 11.5, 3, 5, 1.5, 2, .9, mat='cord', sides=6)
    return S.build(preview=preview, view=view, keep=keep), k, h


def recipe_brytari():
    import hard as H
    parts, k, h = brytari()
    parts = clean(parts)
    art = beast(h.lower, h.upper, h.edge)
    body = iron(h, black=.86, rust=.46, ground=40, hone=2.8, weld=30, seed=7, facet=17, dent=.24, polish=.55, tint=(0.47, 0.46, 0.44), skin=(0.070, 0.062, 0.055), bright=[((1046, -101), 17, 1.0), ((1031, 0), 15, .5)])
    keep = lambda t: H.step(24, 33, h.where(t.p)[0] + 7 * (t.noise(12, 4, 81) - 0.5)) * H.step(34, 38, t.p[:, 2])
    head = inlay(body, art, loss=.60, keep=keep, seed=5)
    fit = iron(None, black=.8, rust=.6, facet=8, dent=.08, seed=9)
    wood = hands(stave('ash', (0, 54, 46), dents=1.2, wear=.6, seed=7), [(86, 190, 1.0), (640, 700, .5)], dirt=.55, tone=(.56, .47, .40), soot=[(960, 1100, .8), (196, 236, .6), (300, 345, .6)])
    wood = tallied(cracked(wood, k, 188, 350), k, [(638, 165, 20), (642, 197, 18), (640, 16, 13), (637, -17, 12)], 312, seed=2)        # three hundred and twelve
    return dict(parts=parts, looks={'iron': fit, 'head': head, 'shoe': iron(None, black=.6, rust=.6, facet=11, dent=.12, seed=8), 'silver': H.silver(age=.5, polish=.6), 'wood': wood,
                                    'wedge': hands(H.wood('oak', along=(0, 0, 1), centre=(1070, 30, 0), wear=.1, oil=.3, dents=.1), tone=(.5, .43, .37), soot=[(1000, 1100, .7)]),
                                    'steel': fit, 'leather': hide((0.062, 0.031, 0.017), held=[(410, 540, 1.0)], seed=3), 'thong': hide((0.20, 0.135, 0.080), .5, seed=4),
                                    'cord': H.rope((0.135, 0.100, 0.064), pitch=2.9, lay=2.5, tar=.3)},
                grip=(470, 0), density={'head': 1.15, 'haft': .85, 'wedge': 1.2}, reach=0.05, fine=('knot0', 'knot1', 'thong', 'pins', 'nails'),
                close=[dict(turn=(10, 0, 10), at=(952, 0, 62), span=390, tall=.88, label='Kopf mit Wolf und Schlange'), dict(turn=(-18, 0, -46), at=(1035, 0, -40), span=190, tall=.8, label='Der Wolf im Nacken'),
                       dict(turn=(14, 0, 10), at=(800, 0, 0), span=330, tall=.3, label='Kerben, Eisen im Schaft'), dict(turn=(-12, 0, 10), at=(478, 0, 0), span=330, tall=.32, label='Griff'),
                       dict(turn=(16, 0, 28), at=(150, 0, 0), span=330, tall=.42, label='Schuh, Riss und Bänder')])


def warhammer(preview=None, view='front', keep=None):
    """A shipwright's maul that went to war: its pin forged out into a beak, an iron point set on its crown, langets down the haft. The smith who swings it cut a foot rule
    into the wood long before, and still uses it."""
    S = M.Solids('warhammer')
    X = 1012.0
    k = Shaft(rounded(0, 0, 23.0, 19.0, 9, -1) + [(22, 0, 22.4, 18.4), (46, 0, 19.6, 15.8), (90, 0, 17.4, 14.0), (180, 0, 17.0, 13.6), (320, 0, 17.4, 13.8), (470, 0, 17.6, 14.0), (640, 0, 18.2, 14.2), (820, 0, 19.0, 14.4),
               (970, 0, 19.4, 14.4), (1034, 0, 19.0, 14.0)], wander=2.4, seed=41, dents=12, dent=1.0, n=34, per=11, flats=0.6)
    k.solid(S, more=hacks(S, k, [(705, 262, 2.4, 4.0, 14), (722, 250, 1.6, 2.8, 30), (640, 92, 2.0, 3.6, -16)], 8))
    # the head along z: a crowned face, eight sides, a waist, the cheeks round the eye, the root of the beak
    body = [(76.5, 6, 6, 0), (75.9, 16, 16, 0), (74.4, 25, 25, .2), (72.0, 31, 31, .6), (68.5, 34.0, 34.0, .9), (64.5, 34.8, 34.6, 1), (58, 33.8, 33.8, 1), (45, 33.0, 33.0, 1), (40.5, 32.0, 31.6, 1), (36.5, 27.6, 27.4, 1), (32, 26.6, 26.2, .8),
            (28.6, 27.4, 26.8, .8), (26.6, 29.6, 28.6, .7), (23.4, 30.0, 29.0, .6), (21.6, 28.6, 28.0, .6), (10, 29.6, 28.6, .5), (0, 30.0, 28.8, .5), (-10, 29.6, 28.4, .5), (-21, 28.0, 27.0, .6), (-23, 29.2, 28.2, .7), (-26.4, 28.8, 27.6, .8), (-29.0, 25.6, 24.2, .9)]
    block(S, 'body', [(z, a, b, 0.0, f) for z, a, b, f in body], n=48, power=4.2, facets=8, corner=1.075, x=X)
    p = curve([(X, -26), (X + .6, -44), (X - .6, -66), (X - 5.0, -92), (X - 14.5, -118), (X - 26.5, -139)], 9)
    prong(S, '_beak', p, [(0, 19.4), (0.10, 19.0), (0.4, 14.6), (0.75, 7.6), (0.94, 2.6), (1, 0.7)], [(0, 21.0), (0.10, 20.6), (0.4, 16.6), (0.75, 9.0), (0.94, 3.2), (1, 0.9)], [(0, .42), (0.5, .30), (1, .22)], swell=.04)
    bore(S, '_hole', k, 960, 1060)
    chips = ''
    for i, (a, r, d) in enumerate(((38, 5.0, 1.7), (205, 6.5, 2.2), (228, 3.6, 1.1), (320, 4.4, 1.3))):       # what broke out of the lip of the face
        t = math.radians(a)
        S(f'_chip{i} = sphere({r}) | move({X + (34.6 + r - d) * math.cos(t):.2f},{(34.6 + r - d) * math.sin(t):.2f},{70.5 + 1.5 * i})')
        chips += f' | cut(_chip{i})'
    S('head = _body | add(__beak) | cut(_hole)' + chips + ' | mat("iron")')
    # the point on the crown: a plate over the end of the haft, riveted to the head
    S(f'plate = box(7.0,35.0,55.0) | bevel("sharp", 2.0, 2) | move({X + 31.6},0,0) | mat("iron")')
    prong(S, 'spike', np.stack([X + 32 + np.linspace(0, 74, 26), 0 * np.linspace(0, 1, 26)], 1), [(0, 13.8), (0.055, 13.2), (0.10, 11.0), (0.16, 10.0), (0.26, 10.6), (0.5, 7.7), (0.86, 2.7), (1, .55)],
          [(0, 14.6), (0.055, 14.0), (0.10, 11.4), (0.16, 10.4), (0.26, 11.0), (0.5, 8.0), (0.86, 2.8), (1, .55)], [(0, .3), (1, .2)], swell=.03, mat='iron')
    rivets(S, 'crown', [((X + 34.9, y, z), (1, 0, 0)) for y, z in ((0.8, 20.6), (-0.6, -20.8))], r=4.6, h=2.3, seed=3, mat='iron', n=18)
    for i, side in enumerate(('-y', '+y')):
        langet(S, f'langet{i}', k, side, leaf(X - 18, 742 + 9 * i, 12.0, 9.0, tip=17, neck=1.6), thick=3.0, mat='iron', seed=31 + i, per=9)
    rivets(S, 'studs', [(k.flank(np.array([float(x)]), np.array([0.3]), side)[0][0] + 2.9 * k.flank(np.array([float(x)]), np.array([0.0]), side)[1], k.flank(np.array([float(x)]), np.array([0.0]), side)[1])
                        for side in ('-y', '+y') for x in (948, 868, 776)], r=4.8, h=2.3, seed=5, mat='iron', n=18)
    collar(S, 'ring', k, band(898, 918, 2.8, 1.0, 0.8), mat='iron', wob=.4, seed=6, bulge=(11.0, 2.9))
    collar(S, 'hoop', k, band(20, 37, 2.6, 0.9, 1.2), mat='iron', wob=.5, seed=7)
    strap(S, 'wrap', k.g, width=30, thick=1.35, lap=0.45, span=(92, 336), mat='canvas', per=30)
    for i, (x, x1) in enumerate(((84.0, 104.0), (314.0, 334.0))):
        cord(S, f'serving{i}', over(k.g, 2.5 if i else 2.2), r=1.3, span=(x, x1), mat='marline', per=22)
    return S.build(preview=preview, view=view, keep=keep), k


def recipe_warhammer():
    import hard as H
    parts, k = warhammer()
    parts = clean(parts)
    X = 1012
    head = iron(None, black=.84, rust=.42, facet=15, dent=.26, seed=11, polish=.6, struck=[(0, 0, 1)], bright=[((X - 20, -132), 26, .85), ((X, 62), 30, .35)])
    fit = iron(None, black=.8, rust=.55, facet=9, dent=.09, seed=12)
    s0, inch = girth_of(k, 0.0, 180.0), 25.4
    tall = lambda i: 17.0 if i % 24 == 0 else 13.5 if i % 12 == 0 else 11.0 if i % 6 == 0 else 8.5 if i % 2 == 0 else 5.2
    rule = [([(372 + i * inch / 2, s0 + 9.5), (372 + i * inch / 2 + .3 * math.sin(3.1 * i), s0 + 9.5 - tall(i))], .30) for i in range(25)]                      # a foot in half inches
    wood = hands(stave('hickory', (0, 52, 44), dents=1.0, wear=.6, seed=9), [(400, 560, .9), (0, 60, .6), (640, 730, .4)], dirt=.5, tone=(.68, .64, .57), soot=[(740, 1050, .8), (60, 96, .7), (330, 350, .5)])
    return dict(parts=parts, looks={'head': head, 'spike': iron(None, black=.55, rust=.4, facet=12, dent=.12, seed=13, bright=[((X + 100, 0), 24, .9)]), 'iron': fit, 'wood': carved(wood, k, rule, .75, .30),
                                    'canvas': canvas(k, held=[(130, 300, .9)], seed=6), 'marline': H.rope((0.120, 0.086, 0.055), pitch=2.678, lay=2.4, tar=.5)},
                grip=(470, 0), density={'head': 1.15, 'haft': .9}, reach=0.05, fine=('studs', 'crown', 'serving0', 'serving1'),
                close=[dict(turn=(12, 0, 14), at=(X - 10, 0, -14), span=330, tall=.84, label='Kopf'), dict(turn=(24, 0, -52), at=(X, 0, 0), span=270, tall=.9, label='Bahn, Platte und Dorn'),
                       dict(turn=(14, 0, 166), at=(X - 60, 0, -20), span=360, tall=.62, label='Links'), dict(turn=(14, 0, 10), at=(520, 0, 0), span=360, tall=.3, label='Zollstab im Schaft'),
                       dict(turn=(14, 0, 14), at=(190, 0, 0), span=420, tall=.34, label='Griff')])


def fluted(S, name, profile, lobes=8, amount=0.10, start=16.0, mat='brass', n=80, turn=0.0):
    """Something round about the x axis whose rim is filed into lobes: profile (x, r) from end to end; only what is thicker than `start` has them."""
    t = np.arange(n) / n * 2 * math.pi
    q = curve([tuple(p) for p in profile], 3)
    w = ease(start, start * 1.3, q[:, 1])[:, None]
    r = np.maximum(q[:, 1:], 0.05) * (1 - amount * w * (0.5 - 0.5 * np.cos(lobes * (t + math.radians(turn)))) ** 1.6)
    S.skin('_' + name, np.stack([np.broadcast_to(q[:, :1], r.shape), r * np.sin(t), r * np.cos(t)], -1))
    S(f'{name} = _{name} | mat("{mat}")')


def flange(length=(549, 657), core=9.0, top=47.5, tip=597, thick=(3.4, 2.6), edge=0.75, bevel=5.0, bent=0.0, seed=0):
    """One plate of a mace's head, drawn as (x, distance from the axis): an ogee rising to a point and falling away in a longer one, bevelled all round."""
    from pieces import inset
    a, b = length
    g = np.random.default_rng(seed)
    j = lambda q: (q[0] + g.normal(0, .25), q[1] + g.normal(0, .25), *q[2:])
    line = curve([(a, core, 'c'), (a, 14.5, 'c')] + [j(q) for q in ((a + 7, 16.6), (a + 17, 20.6), (tip - 22, 28.0), (tip - 13.5, 36.8), (tip - 6.5, top - 4.6))] + [(tip, top, 'c')]
                 + [j(q) for q in ((tip + 5.5, top - 5.4), (tip + 13, top - 13.0), (tip + 23, 26.6), (tip + 35, 21.0), (b - 11, 17.4))] + [(b, 15.6, 'c'), (b, core, 'c')], 3, closed=True)
    T = lambda r: np.interp(r, [14, top], thick)
    from scipy.spatial import cKDTree
    tree = cKDTree(_on(np.concatenate([line, line[:1]]), np.linspace(0, 1, 4000)))
    ring = lambda d: (lambda q: q[(q[:, 1] > core + 1) & (tree.query(q)[0] > d - 0.012)])(inset(line, d)[:-1])
    return Relief(line, lambda p, d, side: edge + (T(p[:, 1]) - edge) * np.clip(d / bevel, 0, 1), step=4.2, rings=(), guides=[ring(bevel - 0.45), ring(bevel + 0.45)],
                  lean=(lambda p: bent * ease(24, top, p[:, 1]) ** 1.5) if bent else None)


def mace(preview=None, view='front', keep=None):
    """Seven flanges on a bar of steel that was twisted while it was hot. They were brazed on with copper, two of them have been bent and three are chipped; a wrist cord
    is wound up above the guard."""
    S = M.Solids('mace')
    x = np.unique(np.round(np.concatenate([np.linspace(10, 336, 14), np.linspace(350, 496, 74), np.linspace(508, 560, 5)]), 2))
    u = (x - x[0]) / (x[-1] - x[0])
    at = lambda q: (q - x[0]) / (x[-1] - x[0])
    turn = 1035 * np.where(x < 350, 0, np.where(x > 496, 1, (x - 350) / 146 - 0.028 * np.sin((x - 350) / 146 * 2 * math.pi)))
    prong(S, 'shaft', np.stack([x, 0.9 * np.sin(math.pi * u)], 1), [(0, 9.9), (0.6, 9.5), (1, 9.0)], [(0, 9.9), (0.6, 9.5), (1, 9.0)], [(0, .48), (at(330), .48), (at(352), .20), (at(494), .20), (at(512), .48), (1, .48)], swell=.02,
          twist=list(zip(u, turn)), mat='steel')
    k = Shaft([(13, 0, 12.2, 10.8), (21, 0, 12.6, 11.2), (40, 0, 13.4, 11.7), (78, 0, 13.9, 12.0), (112, 0, 13.1, 11.5), (135, 0, 12.4, 11.0), (144, 0, 12.0, 10.6)], n=24, per=9)
    k.solid(S, 'core', 'wood')
    strap(S, 'grip', k.g, width=12.5, thick=1.55, lap=0.20, span=(16.5, 141.5), mat='leather', per=24)
    fluted(S, 'pommel', [(0, 0, 'c'), (0.0, 7.5), (1.6, 11.6), (5.0, 14.6), (9.0, 14.4), (12.0, 12.0, 'c'), (13.4, 12.2, 'c'), (15.2, 19.6), (17.4, 22.4), (19.8, 21.8), (21.8, 16.6), (22.6, 13.0, 'c'), (22.6, 0, 'c')], 8, .09, 16)
    fluted(S, 'guard', [(133, 0, 'c'), (133, 13.5, 'c'), (134.2, 18.0), (136.0, 25.4), (138.6, 28.6), (141.2, 27.6), (143.2, 20.4), (144.8, 14.8, 'c'), (147.4, 14.4), (150.2, 16.6), (153.0, 15.6), (154.6, 12.4, 'c'), (154.6, 0, 'c')], 8, .10, 19)
    for i, X in enumerate((343.0, 502.0)):
        fluted(S, f'knop{i}', [(X - 10.5, 0, 'c'), (X - 10.5, 12.0, 'c'), (X - 10.0, 13.4), (X - 8.6, 14.3), (X - 7.2, 13.8), (X - 6.4, 13.0, 'c'), (X - 5.6, 13.6, 'c'), (X - 3.4, 17.0), (X, 18.2), (X + 3.4, 17.0), (X + 5.6, 13.6, 'c'), (X + 6.4, 13.0, 'c'),
                               (X + 7.2, 13.8), (X + 8.6, 14.3), (X + 10.0, 13.4), (X + 10.5, 12.0, 'c'), (X + 10.5, 0, 'c')], 16, .07, 14.6, n=64)
    # the head: a tube with seven plates
    fluted(S, '_core', [(524, 0, 'c'), (524, 12.6, 'c'), (526.0, 15.2), (530, 16.7), (533.6, 15.2), (535.6, 13.2, 'c'), (542, 13.0), (549, 14.2), (560, 14.8), (600, 15.1), (645, 14.5), (655.6, 14.2, 'c'), (657.6, 16.8), (662.0, 17.8), (665.6, 16.2), (667.4, 12.8, 'c'),
                        (670, 10.8), (673.0, 11.4), (675.5, 10.4, 'c'), (675.5, 0, 'c')], mat='steel', start=99, n=56)
    g = np.random.default_rng(6)
    joined, chips, angles = '', '', []
    for i in range(7):
        a = i * 360 / 7 + g.normal(0, 1.1) + 9
        angles.append(a)
        flange(top=47.6 + g.normal(0, .5), tip=597 + g.normal(0, .9), bent={2: 3.4, 5: -2.2}.get(i, 0.0), seed=i).solid(S, f'_p{i}')
        S(f'_f{i} = _p{i} | rot({a:.3f},0,0)')
        joined += f' | add(_f{i})'
        for X, r, R, q in {0: [(603.5, 45.8, 3.2, 1.4)], 1: [(588.5, 46.6, 4.0, 2.4)], 3: [(611, 38.4, 5.0, 3.0), (596.5, 51.0, 4.6, 0)], 6: [(619, 31.0, 3.0, 1.0), (592.2, 47.6, 3.6, 0)]}.get(i, []):
            t = math.radians(a)                                                  # rot about x takes z to (-sin, cos)
            S(f'_n{len(S.code)} = sphere({R}) | move({X},{-r * math.sin(t):.3f},{r * math.cos(t):.3f})')
            chips += f' | cut(_n{len(S.code) - 1})'
    S('head = _core' + joined.replace('_core', '') + chips + ' | mat("steel")')
    prong(S, 'finial', np.stack([np.linspace(670, 703, 20), 0 * np.linspace(0, 1, 20)], 1), [(0, 6.4), (0.18, 6.7), (0.30, 10.0), (0.40, 11.4), (0.50, 10.8), (0.9, 2.2), (1, .5)], [(0, 6.4), (0.18, 6.7), (0.30, 10.0), (0.40, 11.4), (0.50, 10.8), (0.9, 2.2), (1, .5)],
          [(0, .3), (1, .16)], swell=.03, mat='steel')
    cord(S, 'wrist', dict(x=np.array([150.0, 200.0]), y=np.zeros(2), z=np.full(2, .55), a=np.full(2, 10.2), b=np.full(2, 10.2), power=5.0), r=1.5, span=(156.0, 189.5), mat='cord', per=20)
    return S.build(preview=preview, view=view, keep=keep), angles


def brazed(under, angles, half, r, x0, x1, width=1.0, color=(0.305, 0.150, 0.074)):
    """The copper that holds plates to a tube about the x axis, run out along the corners between x0 and x1. angles: of the plates about the axis, in degrees from +z;
    half: half their thickness at the root; r: the tube's radius; width: how far the copper ran."""
    import hard as H
    def f(t):
        c, q, m, h = under(t)
        d = np.full(len(t), 99.0, np.float32)
        for a in np.radians(angles):
            u, v = t.p[:, 2] * math.cos(a) - t.p[:, 1] * math.sin(a), t.p[:, 1] * math.cos(a) + t.p[:, 2] * math.sin(a)
            d = np.minimum(d, np.hypot(np.abs(v) - half, u - r))
        d = d - 2.2 * width * (t.noise(5.0, 4, 181) - 0.46) + 2.5 * width * H.step(0.50, 0.62, t.noise(15, 3, 184))
        d = d + 3 * H.step(x0 + 3, x0 - 1, t.p[:, 0]) + 3 * H.step(x1 - 3, x1 + 1, t.p[:, 0])
        k = H.step(width + 0.12, width - 0.12, d).astype(np.float32)
        c = H.lerp(c, np.asarray(color, np.float32) * (0.50 + 0.80 * t.noise(1.7, 4, 183))[:, None], 0.90 * k)
        return c, q + (0.44 - q) * 0.7 * k, m + (1 - m) * k, h + 0.07 * k
    return f


def recipe_mace():
    import hard as H
    parts, angles = mace()
    parts = clean(parts)
    steel = iron(None, black=.42, rust=.44, facet=8, dent=.07, seed=21, polish=.8, tint=(0.50, 0.495, 0.485), skin=(0.135, 0.125, 0.115))
    return dict(parts=parts, looks={'head': brazed(steel, angles, 3.3, 14.8, 550, 657), 'steel': iron(None, black=.55, rust=.46, facet=7, dent=.05, seed=22, polish=.7, skin=(0.120, 0.110, 0.100)), 'brass': H.brass(age=.84, polish=.45),
                                    'wood': stave('ash', seed=2), 'leather': hide((0.052, 0.027, 0.016), held=[(40, 118, 1.0)], seed=9), 'cord': H.rope((0.175, 0.128, 0.078), pitch=3.09, lay=2.6, tar=.15)},
                grip=(78, 0), density={'head': 1.15, 'grip': 1.1}, reach=0.04, fine=('wrist',),
                close=[dict(turn=(12, 0, 12), at=(604, 0, 0), span=210, tall=.62, label='Kopf'), dict(turn=(16, 0, -58), at=(612, 0, 0), span=170, tall=.72, label='Sieben Blätter, mit Kupfer eingelötet'),
                       dict(turn=(14, 0, 12), at=(420, 0, 0), span=230, tall=.36, label='Gedrehter Stab'), dict(turn=(14, 0, 14), at=(92, 0, 0), span=210, tall=.48, label='Griff')])


RECIPES = {'HandAxe': recipe_handaxe, 'BoardingAxe': recipe_boardingaxe, 'BattleAxe': recipe_battleaxe, 'Brytari': recipe_brytari, 'WarHammer': recipe_warhammer, 'Mace': recipe_mace}

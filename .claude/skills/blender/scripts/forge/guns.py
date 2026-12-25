"""Guns: the imperial soldier's musket, the blunderbuss, the officer's flare pistol, the six-shot revolver and the ship's hand cannon
(docs/design/physics/combat_physics.md 10.5, docs/design/mechanics/weapon_wheel.md 3.4, docs/design/bosses/red_lieutenant_kota_api.md).

Script frame of a firearm, millimetres: x along the barrel to the muzzle with 0 at the breech and z = 0 on the axis of the bore, z up, the lock on -y (right).

What others can use:
  Gunstock        a pieces.Stock whose surface can be carved (flutes, hollows) and whose end is rounded
  flint_lock      a full sized flint lock from a table of measures: plate, pan with its bridle, steel, feather spring, swan-necked or ringed cock, flint
  guard           a trigger guard let into the belly of a stock; swivel: a sling loop on its two eyes; barrel: a tube turned on the lathe with a real bore
  numerals        numbers as cut strokes for hard.engraved()
  sooted, handled, ...   painters laid over a painter of hard.py: powder at a vent or a muzzle, wood and steel polished where hands lie"""
import math

import numpy as np
from scipy.spatial import ConvexHull

import hard as H
import marmor as M
from marmor import curve, pts
from pieces import Stock, along, bar, bead, ease, inset, screw, scroll, side_plate, strip, table, turned, unit   # noqa: F401


# ------------------------------------------------------------------ pieces

class Gunstock(Stock):
    """A Stock whose surface is carved: carve(points) moves points of the plain body (flutes beside a comb, a hollow for the thumb), and whose end is rounded over the
    last `round_` mm. Everything asked of it (rings, point, under, top) lies on the carved wood."""

    def __init__(self, rows, n=56, carve=None, round_=0.0):
        super().__init__(rows, n)
        self.carve, self.round = carve or (lambda P: P), round_

    def _in(self, s):
        """How far the rounded end draws the outline in at s."""
        if not self.round:
            return np.zeros_like(np.asarray(s, float))
        d = np.clip(np.asarray(s, float) - (self.span[1] - self.round), 0, self.round)
        return self.round - np.sqrt(np.maximum(self.round ** 2 - d ** 2, 0.02))

    def rings(self, s, grow=0.0):
        s = np.asarray(s, float)
        return self.carve(super().rings(s, grow - self._in(s)))

    def point(self, s, t, grow=0.0):
        s, t = np.broadcast_arrays(np.asarray(s, float), np.asarray(t, float))
        C, U, hu, hd, w, pu, pd = self.at(s.ravel())
        g = (np.broadcast_to(grow, s.shape) - self._in(s)).ravel()
        c, q = np.cos(t.ravel()), np.sin(t.ravel())
        p = np.where(q >= 0, pu, pd)
        y = np.sign(c) * np.abs(c) ** (2 / p) * (w + g)
        h = np.sign(q) * np.abs(q) ** (2 / p) * (np.where(q >= 0, hu, hd) + g)
        return self.carve(C + np.stack([0 * y, y, 0 * y], -1) + U * h[:, None]).reshape(s.shape + (3,))

    def spine(self, s0, s1, step):
        return np.linspace(s0, s1, max(2, int(round(abs(s1 - s0) / step)) + 1))

    def tilt(self, p, u):
        """Degrees about y that lay a flat thing on the wood where its outward direction is u."""
        return math.degrees(math.atan2(-u[0], u[2]))


def groove(a, b, deep, wide, fade=1.6):
    """A carver for Gunstock: a flute on both sides along the line from a to b (x, z), deep mm at a and running out at b, wide: its half width at a and at b."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = b - a
    L = np.linalg.norm(d)
    d = d / L
    def f(P):
        q = P[..., [0, 2]] - a
        u, v = q @ d / L, q @ np.array([-d[1], d[0]])
        w = wide[0] + (wide[1] - wide[0]) * np.clip(u, 0, 1)
        k = deep * np.clip(1 - np.clip(u, 0, 1), 0, 1) ** fade * np.exp(-(v / w) ** 2) * ease(-0.16, 0.06, u)
        out = P.copy()
        out[..., 1] = np.sign(P[..., 1]) * np.maximum(np.abs(P[..., 1]) - k * np.clip(np.abs(P[..., 1]) / 5, 0, 1), np.minimum(np.abs(P[..., 1]), 1.5))
        return out
    return f


def even(outline, step, corner=1.4):
    """A closed outline resampled at even steps. Its corners (where it turns by more than 35 degrees) are broken to an arc of radius `corner`, less where the shape is
    pointed, so that a rim can be rounded along them without folding."""
    o = np.asarray(outline, float)
    o = o[np.linalg.norm(o - np.roll(o, 1, 0), axis=1) > 1e-6]
    f, g = unit(o - np.roll(o, 1, 0)), unit(np.roll(o, -1, 0) - o)
    ang = np.arccos(np.clip((f * g).sum(1), -1, 1))
    k = np.nonzero(ang > math.radians(35))[0]
    if not len(k):
        q = np.concatenate([o, o[:1]])
        L = np.r_[0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))]
        t = np.linspace(0, L[-1], max(8, int(round(L[-1] / step))) + 1)[:-1]
        return np.stack([np.interp(t, L, q[:, 0]), np.interp(t, L, q[:, 1])], 1)
    runs = []
    for i, a in enumerate(k):                                                   # the runs between the corners
        b = k[(i + 1) % len(k)]
        q = o[np.arange(a, b + 1 if b > a else b + 1 + len(o)) % len(o)]
        runs.append((q, np.r_[0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))]))
    at = lambda q, L, t: np.stack([np.interp(t, L, q[:, 0]), np.interp(t, L, q[:, 1])], 1)
    cut = []
    for i, a in enumerate(k):                                                   # how far from each corner its arc begins
        half = (math.pi - ang[a]) / 2
        cut.append(min(corner / math.tan(max(half, 0.05)), 3.0 * corner, 0.42 * runs[i][1][-1], 0.42 * runs[i - 1][1][-1]))
    out = []
    for i, (q, L) in enumerate(runs):
        c0, c1 = cut[i], cut[(i + 1) % len(k)]
        m = max(1, int(round((L[-1] - c0 - c1) / step)))
        out.append(at(q, L, np.linspace(c0, L[-1] - c1, m + 1)))
        a, c, b = out[-1][-1], q[-1], at(*runs[(i + 1) % len(k)], np.array([c1]))[0]
        w = np.linspace(0, 1, 2 + max(1, int(round(math.degrees(ang[k[(i + 1) % len(k)]]) / 24))))[1:-1, None]
        out.append(((1 - w) ** 2 * a + 2 * w * (1 - w) * c * 0.94 + 2 * w * (1 - w) * 0.03 * (a + b) + w ** 2 * b))
    return np.concatenate(out)


def _inward(o):
    a, b = unit(o - np.roll(o, 1, 0)), unit(np.roll(o, -1, 0) - o)
    s = 1.0 if (o[:, 0] * np.roll(o[:, 1], -1) - np.roll(o[:, 0], -1) * o[:, 1]).sum() > 0 else -1.0
    return unit(np.stack([-(a + b)[:, 1], (a + b)[:, 0]], 1)) * s


def _room(o, n, most):
    """How far each point of an outline can go inwards (up to `most`) and still have the point it came from as the nearest of the whole outline: up to there no two paths cross."""
    P, e = o, np.roll(o, -1, 0) - o
    ee = np.maximum((e * e).sum(1), 1e-12)
    out, free = np.zeros(len(o)), np.ones(len(o), bool)
    for d in np.linspace(0, most, 25)[1:]:
        q = o + n * d
        t = np.clip(((q[:, None] - P[None]) * e[None]).sum(-1) / ee, 0, 1)
        far = np.linalg.norm(q[:, None] - (P[None] + t[..., None] * e[None]), axis=-1).min(1)
        free &= far >= d * 0.985 - 0.004
        out[free] = d
    r = out * 0.86
    m = np.min([np.roll(r, k) for k in range(-2, 3)], 0)
    return np.maximum(np.minimum(r, np.mean([np.roll(m, k) for k in range(-2, 3)], 0)), 0.02)


def shrunk(o, d, room=None):
    """The outline o drawn in by d mm (out by -d) with the same points, for solids whose rims are rounded; it stops short where the shape is too narrow for it."""
    n = _inward(o)
    if d <= 0:
        return o + n * d
    return o + n * np.minimum(d, _room(o, n, d) if room is None else room)[:, None]


def loops(o, lo, hi, r, segs=3):
    """[(height, outline)] of a plate between lo and hi whose rims are rounded by r (one number, or one for each side): where the outline is too narrow for r, less."""
    a, b = (r, r) if np.isscalar(r) else r
    n = _inward(o)
    out = []
    for q, first in ((a, True), (b, False)):
        room = _room(o, n, q) / q if q else np.zeros(len(o))
        t = np.radians(np.linspace(0, 90, segs + 1)) if q else np.zeros(1)
        part = [((lo + q * (1 - math.sin(v))) if first else (hi - q * (1 - math.sin(v))), o + n * (room * q * (1 - math.cos(v)))[:, None]) for v in t]
        out += part[::-1] if first else part
    return out


def slab(S, name, outline, lo, hi, r, step=1.2, segs=3, holes=(), hole_r=None, mat=None, side=-1, more='', bulge=None):
    """A plate cut to a closed outline (x, z), standing from |y| = lo to hi on one side of the gun, its rims truly rounded with radius r however tight the outline is.
    holes: outlines cut through it, their rims rounded with hole_r. bulge: (mm, x, z) gives its outer face a crown that falls away from a point."""
    o = even(outline, step)
    base = np.concatenate([o[:, :1], o[:, 1:]], 1)
    L = [np.stack([q[:, 0], np.full(len(q), side * h), q[:, 1]], 1) for h, q in loops(base, lo, hi, r, segs)]
    if bulge:
        far = np.linalg.norm(base - np.asarray(bulge[1:]), axis=1).max()
        for q in L:
            w = np.clip((np.abs(q[:, 1]) - lo) / (hi - lo), 0, 1)
            q[:, 1] += side * bulge[0] * w * (1 - np.linalg.norm(q[:, [0, 2]] - np.asarray(bulge[1:]), axis=1) / far)
    S.skin(f'_{name}', np.array(L))
    cut = ''
    for i, h in enumerate(holes):
        h = even(h, step)
        q = hole_r if hole_r is not None else (r if np.isscalar(r) else r[1]) * 0.6
        t = np.radians(np.linspace(0, 66, segs + 1))[::-1]
        rows = [(lo - 1.5, q * (1 - math.cos(t[0])))] + [(lo + q * (math.sin(t[0]) - math.sin(v)), q * (1 - math.cos(v))) for v in t]
        rows += [(lo + hi - z, d) for z, d in rows[::-1]]
        S.skin(f'_{name}_hole{i}', np.array([np.stack([g[:, 0], np.full(len(g), side * z), g[:, 1]], 1) for z, d in rows for g in [shrunk(h, -d)]]))
        cut += f' | cut(_{name}_hole{i})'
    S(f'{name} = _{name}{cut}{more}' + (f' | mat("{mat}")' if mat else ''))


def barrel(S, name, profile, bore, deep, segs=48, mat='barrel', more='', throat=0.4):
    """A gun barrel turned about the x axis: profile (x, r) from breech to muzzle; bore: its radius, or (x, r) from the muzzle inwards; deep: how far the hole goes in."""
    q = np.asarray(profile, float)
    L = q[-1, 0]
    hole = [(L, bore + throat), (L - throat * 1.2, bore), (L - deep, bore), (L - deep - bore * 0.6, 0)] if np.isscalar(bore) else [tuple(b) for b in bore] + [(L - deep, bore[-1][1]), (L - deep - bore[-1][1] * 0.6, 0)]
    turned(S, name, np.concatenate([[(q[0, 0], 0)], q, hole]), segs=segs, mat=mat, more=more)


def inlay(S, name, k, rows, proud=0.45, deep=1.5, belly=False, step=2.5, m=11, rim=0.9, mat='brass', more=''):
    """A plate let into a stock along its back (or its belly) that follows the curve of the wood: rows: [(s, half width)] from tip to tip; its rim is rounded and lies
    just under the surface."""
    r = np.asarray(rows, float)
    s = [r[0, 0]]
    for a, b in zip(r[:-1, 0], r[1:, 0]):
        s += list(np.linspace(a, b, max(2, int(math.ceil(abs(b - a) / step)) + 1))[1:])
    s = np.array(s)
    h = along(r, s)
    v = np.sin(np.linspace(-1, 1, m) * math.pi / 2)
    b = h[:, None] * v[None]
    q = np.minimum(rim, 0.6 * h)[:, None]
    fall = np.clip((np.abs(b) - (h[:, None] - q)) / q, 0, 1)
    top = proud - (proud + 0.3) * (1 - np.sqrt(np.clip(1 - fall ** 2, 0, 1)))
    _, _, _, _, w, pu, pd = k.at(s)
    pw = pd if belly else pu
    def on(g):
        t = np.arccos(np.clip(np.sign(b) * (np.abs(b) / (w[:, None] + g)) ** (pw[:, None] / 2), -1, 1))
        return k.point(np.broadcast_to(s[:, None], b.shape), -t if belly else t, np.broadcast_to(g, b.shape))
    S.skin('_' + name, np.concatenate([on(top), on(np.full(b.shape, -deep))[:, ::-1]], 1))
    S(f'{name} = _{name}{more}' + (f' | mat("{mat}")' if mat else ''))


def butt_cap(S, name, k, rim, proud=0.5, thick=2.0, dish=0.0, n=56, mat='brass', more='', soft=0.8):
    """A cup of metal over the end of a stock. rim: s of its edge, a number or a function of the angle round the stock (0 left, pi/2 top); dish: how far the middle of its
    face lies in (a gentle hollow for the shoulder; negative: it bulges)."""
    t = np.arange(n) / n * 2 * math.pi
    r = np.array([rim(a) for a in t]) if callable(rim) else np.full(n, float(rim))
    end = k.span[1]
    q = k.round or 2.0
    m = max(2, int((end - q - r.max()) / 14) + 1)
    out_ = [k.point(r, t, -0.6), k.point(r + 0.05, t, proud - soft * 0.55), k.point(r + soft * 0.45, t, proud - soft * 0.12), k.point(r + soft, t, proud)]
    out_ += [k.point(r + soft + (end - q - r - soft) * u, t, proud) for u in np.linspace(0, 1, m + 1)[1:]]
    out_ += [k.point(np.full(n, end - q + q * math.sin(v)), t, proud) for v in np.linspace(0, math.pi / 2, 5)[1:]]
    last, (C, U, *_) = out_[-1], k.at(np.array([end]))
    c = last.mean(0)
    face = unit(np.cross([0, 1.0, 0], U[0]))
    face = face if face @ (c - k.at(np.array([k.span[0]]))[0][0]) > 0 else -face
    out_ += [c + (last - c) * f - face * dish * (1 - f * f) for f in (0.86, 0.62, 0.36, 0.10)]
    back = [k.point(r + 0.4, t, -thick), k.point(np.full(n, end - q - thick), t, -thick)]
    back += [c + (back[-1] - back[-1].mean(0)) * 0.10 - face * (thick + max(dish, 0.0) + 0.5)]
    S.skin('_' + name, np.array(back[::-1] + out_))
    S(f'{name} = _{name}{more}' + (f' | mat("{mat}")' if mat else ''))


def flat_pin(S, name, x, z, y, r=1.4, proud=0.25, mat='steel'):
    """The two ends of a cross pin, filed nearly flush with the wood on both sides."""
    dome = [(0, -2.5), (r, -2.5), (r, proud * 0.4), (r * 0.7, proud), (0, proud * 1.1)]
    S(f'{name} = revolve({pts(dome)}, segs=14) | rot(90,0,0) | move({x:.3f},{-y:.3f},{z:.3f}) | add(revolve({pts(dome)}, segs=14) | rot(-90,0,0) | move({x:.3f},{y:.3f},{z:.3f})) | mat("{mat}")')


def guard(S, k, front, back, bow, half, thick, mat='brass', name='guard', off=0.7, per=5, power=4.0, n=14):
    """A trigger guard: straps let into the belly of the stock k along front (s from, to) and back (s from, to), and a bow through the (x, z) points between them.
    half, thick: [(place, mm)]: half width and half thickness; the place is mm along the front strap (from its tip) up to its end, then 'b' + a share of the bow, then
    'r' + mm along the rear strap."""
    f0, f1 = (k.under(k.spine(*q, 3), off)[0][:, [0, 2]] for q in (front, back))
    c = curve([tuple(f0[-1]), *bow, tuple(f1[0])], per)
    path = np.concatenate([f0[:-1], c, f1[1:]])
    L = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
    i0, i1 = L[len(f0) - 1], L[len(f0) + len(c) - 2]
    w = np.linspace(0, L[-1], int(L[-1] / 2.4) + 1)
    path = np.stack([np.interp(w, L, path[:, 0]), np.interp(w, L, path[:, 1])], 1)
    for i in (i0, i1):                                                          # the folds between straps and bow are bent, not broken
        m = np.exp(-((w - i) / 5.0) ** 2)[:, None]
        for _ in range(5):
            q = path.copy()
            q[1:-1] = (path[:-2] + 2 * path[1:-1] + path[2:]) / 4
            path = path + (q - path) * m
    T = unit(np.gradient(path, axis=0))
    P, N = np.stack([path[:, 0], 0 * w, path[:, 1]], 1), np.stack([-T[:, 1], 0 * w, T[:, 0]], 1)
    def place(p):
        return i0 + float(p[1:]) * (i1 - i0) if isinstance(p, str) and p[0] == 'b' else i1 + float(p[1:]) if isinstance(p, str) else float(p)
    val = lambda rows: along([(place(a), b) for a, b in rows], np.clip(w, place(rows[0][0]), place(rows[-1][0])))
    strip(S, name, P, N, val(half), val(thick), n, power, mat)
    return dict(path=P, N=N, w=w, bow=(i0, i1))


def filleted(points, radius, per=6):
    """A line through points whose corners are rounded with a radius (one number, or one for every inner point)."""
    P = np.asarray(points, float)
    r = np.broadcast_to(radius, (len(P) - 2,))
    out = [P[:1]]
    for i in range(1, len(P) - 1):
        a, b = P[i - 1] - P[i], P[i + 1] - P[i]
        la, lb = np.linalg.norm(a), np.linalg.norm(b)
        ang = math.acos(float(np.clip(a @ b / la / lb, -1, 1)))
        if ang > math.radians(177):
            out.append(P[i:i + 1])
            continue
        d = min(r[i - 1] / math.tan(ang / 2), 0.48 * la, 0.48 * lb)
        q = d * math.tan(ang / 2)
        m = unit(a / la + b / lb)
        c = P[i] + m * math.hypot(d, q)
        u, v = P[i] + a / la * d - c, P[i] + b / lb * d - c
        w = math.acos(float(np.clip(u @ v / q / q, -1, 1)))
        t = np.linspace(0, 1, per + 1)[:, None]
        out.append(c + (np.sin((1 - t) * w) * u + np.sin(t * w) * v) / math.sin(w))
    return np.concatenate(out + [P[-1:]])


def swivel(S, name, at, wide, drop, width, r=2.0, lean=0.0, eye=4.6, mat='iron'):
    """A sling loop on two eyes: at (x, z) of its screw; wide: |y| of the eyes; drop: how far the loop hangs; width: of the loop; lean: mm its foot hangs back."""
    x, z = at
    yy = wide + r * 0.75
    h = width / 2
    q = filleted([(yy, 0), (yy, -drop * 0.18), (h, -drop * 0.62), (h * 0.96, -drop), (0, -drop)], [drop * 0.35, drop * 0.30, min(h, drop) * 0.30], 5)
    q = np.concatenate([q[:-1], [[h * 0.4, -drop * 1.012], [0, -drop * 1.02]]])
    p = np.concatenate([q * [-1, 1], q[-2::-1]])
    P = np.stack([x + lean * p[:, 1] / drop, p[:, 0], z + p[:, 1]], 1)
    bar(S, '_' + name + '_loop', P, r, 9, up=(1, 0, 0), mat=mat)
    S(f'{name} = _{name}_loop' + ''.join(f' | add(cyl({eye}, {r * 1.7:.3f}, segs=20, axis=y) | bevel("sharp", 0.5, 1) | move({x},{q * yy:.3f},{z}))' for q in (-1, 1)) + f' | mat("{mat}")')
    for q, t in ((-1, 25), (1, -50)):
        screw(S, f'{name}_screw{"r" if q < 0 else "l"}', (x, q * (yy + r * 0.8), z), eye * 0.72, 1.2, q, slot=t)


def rope_ring(S, name, x, ry, rz, r, lobes, strands=2, per=5, k=9, deep=0.20, mat='brass', at=(0, 0)):
    """A cable moulding: a ring round the x axis (half sizes ry, rz) cast or cut as a laid rope of radius r; lobes: strands counted round it."""
    m = lobes * per
    f, q = np.arange(m) / m * 2 * math.pi, np.arange(k) / k * 2 * math.pi
    out = unit(np.stack([np.cos(f) / ry, np.sin(f) / rz], 1))
    a = lobes * f[:, None] + strands * q[None]
    rho = r * (1 - deep * (1 - np.abs(np.sin(a / 2)) ** 0.7))
    G = np.empty((m, k, 3))
    G[..., 0] = x + rho * np.sin(q)
    G[..., 1] = at[0] + (ry * np.cos(f))[:, None] + rho * np.cos(q) * out[:, :1]
    G[..., 2] = at[1] + (rz * np.sin(f))[:, None] + rho * np.cos(q) * out[:, 1:]
    S.ring('_' + name, G)
    S(f'{name} = _{name} | mat("{mat}")')


def band(S, name, k, s0, s1, r, thick=1.5, rim=0.6, centre=0.0, n=72, mat='brass', more=''):
    """A band drawn round stock and barrel together: k: the stock, from s0 to s1 along it; r: the barrel's radius there (its axis at z = centre)."""
    from scipy.spatial import ConvexHull as Hull
    t = np.arange(n) / n * 2 * math.pi
    def around(s, g):
        w = k.rings(np.array([s]), g)[0]
        c = np.stack([np.full(n, w[0, 0]), (r + g) * np.cos(t), centre + (r + g) * np.sin(t)], 1)
        q = np.concatenate([w, c])[:, 1:]
        q = q[Hull(q).vertices]
        L = np.r_[0, np.cumsum(np.linalg.norm(np.diff(np.r_[q, q[:1]], axis=0), axis=1))]
        o = np.interp(np.arange(n) / n * L[-1], L, np.r_[q[:, 0], q[:1, 0]]), np.interp(np.arange(n) / n * L[-1], L, np.r_[q[:, 1], q[:1, 1]])
        a = np.arctan2(o[1] - centre, o[0]) % (2 * math.pi)
        j = np.argsort(a)
        b = np.interp(t, a[j], np.hypot(o[0], o[1] - centre)[j], period=2 * math.pi)
        return np.stack([np.full(n, w[0, 0]), b * np.cos(t), centre + b * np.sin(t)], 1)
    q = rim
    G = [around(s0 + q, -0.8), around(s0, thick - q), around(s0 + q * 0.3, thick - q * 0.3), around(s0 + q, thick), around(s1 - q, thick), around(s1 - q * 0.3, thick - q * 0.3), around(s1, thick - q), around(s1 - q, -0.8)]
    S.ring('_' + name, np.array(G))
    S(f'{name} = _{name}{more} | mat("{mat}")')


def whipping(S, name, k, s0, s1, r=1.2, gap=0.25, per=26, m=7, mat='cord', slack=0.06, over=None, seed=2):
    """A cord wound turn beside turn round a stock from s0 to s1, both ends drawn in under it. over: (angle, half width in radians, mm): what it is wound over, a strap
    along the belly for one. Returns its middle line, for laid()."""
    pitch = 2 * r + gap
    turns = (s1 - s0) / pitch
    n = int(turns * per)
    u = np.arange(n + 1) / per                                                  # in turns
    t = 2 * math.pi * u + 1.0
    rng = np.random.default_rng(seed)
    knots = np.arange(int(turns) + 2)
    sway, lift = np.interp(u, knots, rng.uniform(-0.3, 0.3, len(knots)) * gap), np.interp(u, knots, rng.uniform(0, 1, len(knots)) * slack * 2 * r)
    g = r * 0.88 + lift - 2.4 * r * (1 - ease(0, 0.30, u)) - 2.4 * r * (1 - ease(0, 0.30, turns - u))
    if over:
        d = (t - over[0] + math.pi) % (2 * math.pi) - math.pi
        g = g + over[2] * np.exp(-(d / over[1]) ** 4)
    P = k.point(s0 + u * pitch + sway, t, g)
    bar(S, name, P, r, m, up=(1, 0, 0), mat=mat)
    return P


def hanging_ring(S, name, p, u, R, r, lean=0.0, eye=4.2, mat='iron'):
    """A ring hanging in an eye bolt, its round to the side of the gun: p: where the bolt leaves the wood, u: its direction there (in the xz plane); R, r: of the ring;
    lean: degrees it swings along x."""
    p, u = np.asarray(p, float), unit(np.asarray(u, float))
    a = math.degrees(math.atan2(u[0], u[2]))
    S(f'_{name}_foot = revolve({pts([(0, -5), (r * 1.1, -5), (r * 1.1, 0), (eye * 1.25, 0), (eye * 1.25, 0.9), (r * 1.25, 2.0), (r * 1.05, 4.0), (0, 4.0)])}, segs=24) | rot(0,{a:.3f},0) | move({p[0]:.3f},{p[1]:.3f},{p[2]:.3f})')
    c = p + u * (3.2 + eye)
    t = np.arange(20) / 20 * 2 * math.pi
    q = np.array([0, 1.0, 0])
    bar(S, f'_{name}_eye', c + eye * (np.cos(t)[:, None] * u + np.sin(t)[:, None] * q), r * 0.95, 9, up=np.cross(u, q), mat=mat, closed=True)
    S(f'{name}_eye = _{name}_foot | add(_{name}_eye) | mat("{mat}")')
    t = np.arange(44) / 44 * 2 * math.pi
    down = np.array([math.sin(math.radians(lean)), 0, -math.cos(math.radians(lean))])
    c = c + u * (eye - r * 1.9) + down * (R - 0.0)
    bar(S, name, c + R * (np.cos(t)[:, None] * down + np.sin(t)[:, None] * np.cross(q, down)), r, 10, up=q, mat=mat, closed=True)


def tacks(S, name, k, at, r=2.6, h=1.1, side=-1, mat='brass'):
    """Round-headed tacks driven into the side of a stock: at: their (s, height above the middle line of the stock there)."""
    dome = [(0, -2.5), (r * 0.45, -2.5), (r * 0.5, -0.4), (r * 0.97, -0.4), (r, 0.05), (r * 0.86, h * 0.45), (r * 0.52, h * 0.86), (0, h)]
    out = []
    for i, (s, z) in enumerate(at):
        C, U, hu, hd, w, pu, pd = k.at(np.array([float(s)]))
        t = math.asin(float(np.clip(z / (hu[0] if z > 0 else hd[0]), -1, 1)) ** 1.0) if z >= 0 else -math.asin(min(1.0, -z / hd[0]))
        p_ = pu[0] if z >= 0 else pd[0]
        t = math.asin(min(1.0, abs(z) / (hu[0] if z >= 0 else hd[0])) ** (p_ / 2)) * (1 if z >= 0 else -1)
        t = math.pi - t if side < 0 else t
        P = k.point(np.array([s]), np.array([t]))[0]
        e = 0.6
        n = unit(np.cross(k.point(np.array([s + e]), np.array([t]))[0] - k.point(np.array([s - e]), np.array([t]))[0], k.point(np.array([s]), np.array([t + 0.02]))[0] - k.point(np.array([s]), np.array([t - 0.02]))[0]))
        n = n * (1 if n[1] * side > 0 else -1)
        ax = unit(np.cross([0, 0, 1.0], n))
        ang = math.degrees(math.acos(float(np.clip(n[2], -1, 1))))
        out.append((P, n))
        S(f'{"_" if i else "_"}{name}{i} = revolve({pts(dome)}, segs=14) | rot({ang:.3f}, axis=({ax[0]:.5f},{ax[1]:.5f},{ax[2]:.5f})) | move({P[0]:.3f},{P[1]:.3f},{P[2]:.3f})')
    S(f'{name} = _{name}0' + ''.join(f' | add(_{name}{i})' for i in range(1, len(out))) + f' | mat("{mat}")')
    return out


# ------------------------------------------------------------------ the flint lock

def _flint(S, name, tip, back, z, half, thick, mid, more, seed=5, wrap=1.1, mat='leather'):
    """A knapped flint in its leather: from back to tip along x, z: its middle height, half: half its width, thick: at the back; mid: y of its middle."""
    b = back + 1.0
    o = np.concatenate([curve([(b + 0.62 * (tip - back), z + thick / 2 + 0.3), (b + 0.35 * (tip - back), z + thick / 2 + 0.7), (b, z + thick / 2 + 0.1), (b - 1.2, z), (b, z - thick / 2 - 0.1), (b + 0.35 * (tip - back), z - thick / 2 - 0.7),
                               (b + 0.60 * (tip - back), z - thick / 2 - 0.4)], 5)])
    T = unit(np.gradient(o, axis=0))
    N = np.stack([-T[:, 1], T[:, 0]], 1)
    N = N * np.sign((N * (o - [b + 0.3 * (tip - back), z])).sum(1))[:, None]
    u = np.linspace(0, 1, len(o))
    w = half * 0.99 + 0.55 * np.sin(u * 17 + seed) + 0.4 * np.sin(u * 41 + 1)
    puff = wrap * (0.80 + 0.16 * np.sin(u * 23 + seed))
    q = np.arange(12) / 12 * 2 * math.pi
    e = lambda v: np.sign(v) * np.abs(v) ** 0.5
    S.skin('_' + name + '_pad', np.stack([o[:, 0], 0 * u + mid, o[:, 1]], 1)[:, None] + (w[:, None] * e(np.cos(q)))[..., None] * np.array([0, 1.0, 0])
           + (puff[:, None] * e(np.sin(q)))[..., None] * np.stack([N[:, 0], 0 * u, N[:, 1]], 1)[:, None])
    S(f'leather = _{name}_pad{more} | mat("{mat}")')
    rng = np.random.default_rng(seed)
    L, v = tip - back, []
    for yy in np.linspace(-half * 0.93, half * 0.93, 8):
        for a, h, j in ((0.05, -0.46, .4), (0.45, -0.50, .7), (0.74, -0.40, .5), (1.0, -0.05, .45), (0.80, 0.24, .6), (0.55, 0.47, .8), (0.05, 0.48, .4)):
            v.append((back + a * L + rng.normal(0, j), mid + yy * (1 + rng.normal(0, 0.02)), z + h * thick + rng.normal(0, j * 0.4)))
    v = np.array(v)
    h = ConvexHull(v)
    used = np.unique(h.simplices)
    at = {int(i): n for n, i in enumerate(used)}
    c = v.mean(0)
    f = [tuple(at[int(i)] for i in (s if np.cross(v[s[1]] - v[s[0]], v[s[2]] - v[s[0]]) @ (v[s[0]] - c) > 0 else s[::-1])) for s in h.simplices]
    S.mesh('_' + name, v[used], f)
    S(f'flint = _{name} | bevel("sharp", 0.12, 1){more} | mat("flint")')


def flint_lock(S, y, m):
    """A flint lock at half cock on the right side, its plate's outer face at |y| = y. m: its measures, all in the gun's own x and z:
      plate     outline (x, z), closed; bevel: of its rim; thick; crown: mm by which its face bulges
      pan       (x, z) of the middle of its top edge; size (half length, how far it stands out, depth); fence: height of the wall behind it; pan_mat
      steel     its height above the pan; lean: how far its head leans to the muzzle; inner: |y| of its inner edge (beside the barrel); outer; pivot (x, z)
      spring    (x, z) of its screw; tumbler (x, z); cock 'ring' or 'swan'; reach: from the tumbler to the lower jaw; tilt: degrees the cock lies back
      jaw       (back, front, half width) of the jaws; body: thickness of the cock
    Returns the outline of the plate."""
    px, pz = m['pan']
    a, o, d = m['size']
    slab(S, 'lock_plate', m['plate'], y - m.get('thick', 5.5), y, (0.3, m.get('bevel', 1.1)), 1.8, m.get('round', 3), mat='steel', bulge=(m['crown'], *m['tumbler']) if m.get('crown') else None)
    # ---- the pan: a boat that ends flat against a wall towards the cock, an arm from its bow to the pivot of the steel
    x0, x1 = px - a - 1.2, px + a + 1.5
    u = np.linspace(0, 1, 15)
    keel, beam = along([(0, .62), (.15, .80), (.45, 1), (.75, .84), (.92, .56), (1, .36)], u) * d, along([(0, .90), (.15, .97), (.45, 1), (.78, .90), (.93, .64), (1, .44)], u) * o
    t = np.linspace(0, math.pi, 17)
    sec = []
    for x, k, w in zip(x0 + (x1 - x0) * u, keel, beam):                          # from the plate over the top edge outwards and back below
        c, q = np.cos(t), np.sin(t)
        hull = np.stack([0 * t + x, -(y - 2.0) - (w + 2.0) * np.clip((1 + c) / 2, 0, 1) ** 0.62, pz - k * q ** 0.86], 1)
        sec.append(np.concatenate([hull, [[x, -(y - 2.0), pz]]])[:-1])
    S.skin('_boat', np.array(sec))
    S(f'_bowl = sphere(1, segs=40) | scale({a * 0.70:.3f},{o * 0.40:.3f},{d * 0.55:.3f}) | move({px},{-y - o * 0.47:.3f},{pz + 0.6})')
    fence = curve([(-o * 0.92, -d * 0.42), (-o * 0.99, -0.5), (-o * 0.95, m['fence'] * 0.60), (-o * 0.72, m['fence'] * 0.97), (-o * 0.40, m['fence'] * 1.0), (-2.4, m['fence'] * 0.80), (0.6, m['fence'] * 0.34), (0.8, -d * 0.52), (-o * 0.45, -d * 0.66)], 5, True)
    fo = even(fence, 1.0)
    S.skin('_fence', np.array([np.stack([np.full(len(q), x0 - 1.7 + h), -y + q[:, 0], pz + q[:, 1]], 1) for h, q in loops(fo, 0, 2.9, 0.7, 2)]))
    qx, qz = m['pivot']
    arm = curve([(px + a * 0.30, pz - 1.6), (px + a * 0.95, pz - 0.8), (qx - 6.0, qz + 4.2), (qx - 1.0, qz + 5.6), (qx + 3.8, qz + 4.2), (qx + 5.6, qz), (qx + 3.8, qz - 4.2), (qx - 1.0, qz - 5.6), (qx - 6.4, qz - 4.4), (px + a * 0.95, pz - 7.4), (px + a * 0.25, pz - 7.6)], 5, True)
    slab(S, '_armq', arm, y + o * 0.70, y + o * 0.70 + 4.0, (0.4, 1.0), 1.1)
    S(f'pan = _boat | cut(_bowl) | bevel("sharp and z>{pz - 0.4}", 0.5, 2) | add(_fence) | add(_armq) | mat("{m.get("pan_mat", "steel")}")')
    # ---- the steel: cover and face are one forging, drawn to a shield seen from the front; its tail runs between the plate and the arm of the pan
    H, lean = m['steel'], m['lean']
    yo, yi = m['outer'], m['inner']
    hw, cy = (yo - yi) / 2, -(yo + yi) / 2
    F = curve([(px - a + 0.5, pz + 0.2, 'c'), (px + a * 0.4, pz + 0.2), (px + a + 1.0, pz + 0.2, 'c'), (px + a + 1.2, pz + 4.6), (px + a * 0.90, pz + 7.6), (px + a * 0.55, pz + 10.6), (px + a * 0.34 + lean * 0.1, pz + H * 0.32), (px + lean * 0.36 + 3.9, pz + H * 0.50), (px + lean * 0.66 + 3.7, pz + H * 0.72),
               (px + lean + 4.4, pz + H * 0.90), (px + lean + 5.6, pz + H * 0.975), (px + lean + 3.6, pz + H * 1.0), (px + lean + 0.4, pz + H * 0.94), (px + lean * 0.70 - 1.4, pz + H * 0.76), (px + lean * 0.40 - 2.7, pz + H * 0.54), (px + lean * 0.10 - 3.9, pz + H * 0.32), (px - a * 0.44, pz + H * 0.18),
               (px - a * 0.70, pz + 6.0), (px - a + 0.3, pz + 5.0)], 5, True)
    fo = even(F, 1.3)
    top = lambda v: 1 - 0.23 * (1 - np.maximum(1 - np.abs(v) ** 2.8, 0) ** (1 / 2.8))  # how high the shield reaches at v = -1..1 of its width
    run = lambda v: along([(0, 0.17 * a - 2), (.32, 0.17 * a + 0.1 * lean - 2), (.50, .38 * lean + 0.6), (.72, .68 * lean + 1.2), (.90, lean + 2.2), (1, lean + 3)], np.clip(v, 0, 1))
    rows = []
    rs = m.get('soft', 1.5)
    ends = loops(fo, -hw, hw, rs, 3)
    for h, q in ends[:4] + [(v * hw, fo) for v in (-0.80, -0.70, -0.55, -0.32, 0, 0.32, 0.55, 0.70, 0.80)] + ends[4:]:
        z0 = q[:, 1] - pz
        z = z0 * (1 - ease(0.16 * H, 0.75 * H, z0) * (1 - top(min(1.0, abs(h) / hw))))
        x = q[:, 0] + run(z / H) - run(z0 / H)                                   # the corners lie lower on the same bent sheet
        rows.append(np.stack([x - 0.9 * (h / hw) ** 2 * ease(0.2 * H, 0.6 * H, z0), np.full(len(q), cy + h), pz + z], 1))
    S.skin('_face', np.array(rows))
    ty = (y + 0.7, y + o * 0.70 - 0.5)
    tail = curve([(px + a * 0.3, pz + 0.6), (px + a * 0.95, pz + 0.4), (qx - 6.2, qz + 1.0), (qx - 3.6, qz - 3.2), (qx + 1.0, qz - 4.4), (qx + 5.4, qz - 2.6), (qx + 9.4, qz - 1.2), (qx + 13.2, qz + 0.2), (qx + 14.4, qz + 2.4), (qx + 12.6, qz + 4.4), (qx + 7.6, qz + 5.4), (qx + 1.6, qz + 7.4), (px + a * 1.05, pz + 6.4), (px + a * 0.3, pz + 6.6)], 5, True)
    slab(S, '_tailq', tail, *ty, 1.0, 1.1)
    S('frizzen = _face | add(_tailq) | mat("steel")')
    screw(S, 'frizzen_screw', (qx - 0.6, -y - o * 0.70 - 3.9, qz), 3.7, 1.6, slot=40)
    # ---- its feather spring: a flat V on the plate, its bend under the pan, its upper leaf under the toe; the lower leaf ends in a leaf round its screw
    sx, sz = m['spring']
    bx = px + a * 0.62
    rb, w_ = m.get('bend', 3.3), np.radians(np.linspace(-90, -270, 13))
    c = np.concatenate([np.linspace([sx - 1.0, sz], [bx + rb, sz], 6)[:-1], np.stack([bx + rb + rb * np.cos(w_), sz + rb + rb * np.sin(w_)], 1),
                        curve([(bx + rb, sz + 2 * rb), (bx + rb + 6, sz + 2 * rb - 0.3), (qx + 2, qz - 7.3), (qx + 8.0, qz - 4.4), (qx + 12.4, qz - 2.1), (qx + 14.8, qz - 1.7)], 5)[1:]])
    u = np.linspace(0, 1, len(c))
    w = np.interp(u, [0, 0.03, 0.20, 0.75, 1], [2.6, 3.0, o * 0.44 + 0.4, o * 0.44 + 0.4, o * 0.36])
    d_ = np.gradient(c, axis=0)
    strip(S, '_leafq', np.stack([c[:, 0], -(y - 0.4 + w / 2), c[:, 1]], 1), np.stack([-d_[:, 1], 0 * u, d_[:, 0]], 1), w / 2, np.interp(u, [0, 0.12, 0.30, 0.45, 0.70, 0.92, 1], [2.6, 2.1, 1.7, 1.7, 1.4, 1.1, 0.7]), 16, 5.0)
    fin = curve([(sx + 11.0, sz + 1.6, 'c'), (sx + 7.0, sz + 2.8), (sx + 3.6, sz + 4.4), (sx - 0.5, sz + 4.6), (sx - 4.6, sz + 2.6), (sx - 5.0, sz - 1.6), (sx - 1.2, sz - 4.0), (sx + 3.0, sz - 3.4), (sx + 6.8, sz - 1.0)], 4, True)
    slab(S, '_finq', fin, y - 0.4, y + 3.0, (0.2, 0.9), 1.0)
    S('frizzen_spring = _leafq | add(_finq) | mat("steel")')
    screw(S, 'spring_screw', (sx, -y - 2.9, sz), 3.4, 1.5, slot=70)
    # ---- the cock, drawn upright over its tumbler and then laid back to half cock
    tx, tz = m['tumbler']
    R = m['reach']
    b0, b1, jw = m['jaw']
    body, mid = m['body'], -(y + 1.2 + m['body'] / 2)
    jy = mid - m.get('jaw_out', 0.0)
    more = f' | rot(0,{-m["tilt"]},0) | move({tx},0,{tz})'
    g = R / 48.0
    jt = 5.8 * g ** 0.5                                                         # thickness of a jaw
    ro = m.get('boss', 13.6 * g)
    fl = m.get('flint', 8.6)
    gap = fl + 2.6
    jaw = curve([(b1, -jw * 0.78), (b1 - 2.8, -jw * 0.97), (b1 * 0.35, -jw), (b0 + 7, -jw * 0.84), (b0 + 0.8, -jw * 0.52), (b0 - 0.6, 0), (b0 + 0.8, jw * 0.52), (b0 + 7, jw * 0.84), (b1 * 0.35, jw), (b1 - 2.8, jw * 0.97), (b1, jw * 0.78), (b1 + 0.9, 0)], 6, True)
    def plate_(name, z0, z1, bite=0.0):                                          # a jaw lies flat: its outline is in x and y
        o_ = even(jaw, 1.3)
        S.skin('_' + name, np.array([np.stack([q[:, 0], jy + q[:, 1], np.full(len(q), z) + bite * (q[:, 0] - b0) / (b1 - b0)], 1) for z, q in loops(o_, z0, z1, 1.25, 3)]))
    comb = R + gap + jt + 7.5 * g
    plate_('jawq', R - jt, R)
    if m['cock'] == 'ring':
        A = curve([(ro, 0), (ro * 0.92, 5.6 * g), (8.9 * g, 12.0 * g), (6.6 * g, 19 * g), (6.8 * g, 26 * g), (9.6 * g, 33.4 * g), (14.6 * g, R - jt - 1.2), (18.6 * g, R - jt + 1.6), (16.0 * g, R - 1.6), (b0 + 9.0, R - 0.9), (b0 + 4.8, R + 2.6), (b0 + 3.6, R + gap * 0.6), (b0 + 3.2, R + gap + 2),
                   (b0 + 1.6, comb - 3.4), (b0 - 2.4, comb + 2.6), (b0 - 6.4, comb + 4.6), (b0 - 9.2, comb + 4.3), (b0 - 9.8, comb + 2.0), (b0 - 7.0, comb - 1.6), (b0 - 4.7, comb - 8), (b0 - 4.4, R + gap - 4), (b0 - 5.2, R + 0), (b0 - 7.6, R - 10 * g), (b0 - 8.0, 27 * g), (b0 - 6.0, 18 * g), (-ro * 1.0, 8.5 * g),
                   (-ro * 1.01, 0), (-ro * 0.72, -ro * 0.72), (0, -ro * 1.02), (ro * 0.72, -ro * 0.72)], 5, True)
        ring = curve([(b0 + 4.0, 17.0 * g), (b0 + 8.4, 21.8 * g), (b0 + 9.4, 28.0 * g), (b0 + 7.0, 34.0 * g), (b0 + 2.6, 36.6 * g), (b0 - 1.8, 34.2 * g), (b0 - 3.2, 28.0 * g), (b0 - 1.4, 21.4 * g)], 5, True)
        slab(S, '_bodyq', A, -mid - body / 2, -mid + body / 2, (1.2, body * 0.36), 1.2, 3, [ring], body * 0.24)
        S(f'cock = _bodyq | add(_jawq) | add(revolve({pts([(0, -2.0), (ro * 0.80, -2.0), (ro * 0.82, 0.2), (ro * 0.76, 1.1), (0, 1.1)])}, segs=40) | rot(90,0,0) | move(0,{mid - body / 2:.3f},0)){more} | mat("steel")')
    else:
        path = curve([(0.8 * g, -4 * g), (0, 3.5 * g), (-3.0 * g, 11 * g), (-9.6 * g, 19 * g), (-12.4 * g, 28 * g), (-9.0 * g, 37 * g), (-1.5 * g, R - 5.0), (8 * g, R - 3.6)], 7)
        k = np.linspace(0, 1, len(path))
        T = unit(np.gradient(path, axis=0))
        A, B = np.interp(k, [0, 0.10, 0.26, 0.48, 0.72, 0.9, 1], [4.0, 8.6, 7.4, 4.9, 4.1, 3.8, 2.4]) * g, np.interp(k, [0, 0.14, 0.26, 0.40, 0.62, 1], [0.9, 1.6, 3.0, 4.6, 4.7, 4.6]) * g
        t = np.arange(22) / 22 * 2 * math.pi
        S.skin('_neck', np.stack([path[:, 0], 0 * k + mid, path[:, 1]], 1)[:, None] + (A[:, None] * np.cos(t))[..., None] * np.stack([-T[:, 1], 0 * k, T[:, 0]], 1)[:, None] + (B[:, None] * np.sin(t))[..., None] * np.array([0, 1.0, 0]))
        spur = curve([(b0 + 7.0, R - 2.4), (b0 + 4.6, R + 3), (b0 + 3.4, R + gap * 0.7), (b0 + 2.2, R + gap + 3), (b0 - 0.2, comb - 3), (b0 - 4.8, comb + 3.6), (b0 - 10.0, comb + 5.4), (b0 - 11.6, comb + 3.6), (b0 - 7.8, comb + 0.4), (b0 - 5.2, comb - 7), (b0 - 4.4, R + gap - 5), (b0 - 5.0, R), (b0 - 4.6, R - 6 * g), (b0 - 2.2, R - 10.5 * g), (b0 + 2.4, R - 11 * g), (b0 + 6.0, R - 7 * g)], 5, True)
        slab(S, '_spurq', spur, -mid - 3.6 * g, -mid + 3.6 * g, 1.6 * g, 1.1)
        S(f'_base = revolve({pts(np.concatenate([[(0, 0)], curve([(ro * 0.90, 0), (ro, 1.8), (ro * 0.97, 4.4), (ro * 0.84, 6.8), (ro * 0.70, 8.0)], 4), [(0, 8.6)]]))}, segs=44) | rot(90,0,0) | move(0,{-y - 0.4},0)')
        S(f'cock = _neck | add(_base) | add(_jawq) | add(_spurq){more} | mat("steel")')
    face = mid - body / 2 - 1.0 if m['cock'] == 'ring' else -y - 8.6
    S(f'tumbler_screw = revolve({pts([(0, -4), (ro * 0.34, -4), (ro * 0.34, 0), (ro * 0.50, 0), (ro * 0.525, 0.4), (ro * 0.51, 1.2), (ro * 0.42, 1.9), (ro * 0.2, 2.3), (0, 2.4)])}, segs=32) | cut(box({ro * 2:.3f},1.3,2) | rot(0,0,112) | move(0,0,2.5)) | rot(90,0,0) | move(0,{face:.3f},0){more} | mat("steel")')
    zt = R + gap
    plate_('topq', zt, zt + jt * 0.90, -1.4)
    S(f'top_jaw = _topq | cut(box(14.0,{7.8 * g:.3f},30) | move({b0 - 3.0},0,{zt}) | move(0,{jy},0)){more} | mat("steel")')
    jx, q = (b0 + b1) * 0.44, g
    head = np.concatenate([[(0, -gap - 5), (2.8 * q, -gap - 5), (2.8 * q, -1.0)], curve([(5.2 * q, -1.0, 'c'), (6.0 * q, 0.6 * q), (6.1 * q, 2.2 * q), (4.9 * q, 3.6 * q), (3.7 * q, 5.0 * q), (4.0 * q, 6.6 * q), (5.7 * q, 8.2 * q), (6.7 * q, 10.6 * q), (6.2 * q, 13.0 * q), (4.2 * q, 14.8 * q), (1.6 * q, 15.5 * q)], 3), [(0, 15.6 * q)]])
    S(f'jaw_screw = revolve({pts(head)}, segs=26) | cut(cyl({1.9 * q:.3f}, 30, segs=16, axis=y) | move(0,0,{10.7 * q:.3f})) | cut(box(20,{1.5 * q:.3f},{5 * q:.3f}) | move(0,0,{15.8 * q:.3f})) | rot(0,0,35) | move({jx:.3f},{jy},{zt + jt * 0.90 - 0.8:.3f}){more} | mat("steel")')
    _flint(S, 'flint', b1 + m.get('edge', 7.0), b0 + 8.5, R + gap / 2 - 0.2, jw * 0.96, fl, jy, more, m.get('seed', 5))
    return m['plate']


# ------------------------------------------------------------------ paint

def timber(light=(0.190, 0.098, 0.047), dark=(0.055, 0.026, 0.013), along=(1, 0, 0), heart=(0, 170, -70), ring=6.0, streaks=0.6, curl=0.5, pore=0.6, oil=0.7, bruises=0.5, seed=0):
    """Oiled gunstock wood: the figure of a plank sawn beside its heart, so that broad years run over the flat of a butt in long tongues and close up to lines on its
    back; dark streaks of heartwood; fine pores along the grain; bruises that were steamed and rubbed over. heart: a point on the pith; ring: mm to a year."""
    light, dark = np.asarray(light, np.float32), np.asarray(dark, np.float32)
    d = unit(np.asarray(along, np.float32))
    year = np.random.default_rng(7 + seed).uniform(0.25, 1.0, 512).astype(np.float32)
    def f(t):
        q = t.p - np.asarray(heart, np.float32)
        x = q @ d
        R = np.linalg.norm(q - x[:, None] * d, axis=1) + 20 * (t.noise(95, 3, 1 + seed, (d, 3.2)) - 0.5) + 6.0 * (t.noise(26, 3, 2 + seed, (d, 4)) - 0.5) + 1.3 * (t.noise(5, 3, 3 + seed, (d, 7)) - 0.5)
        k = R / ring
        k = k + 0.45 * np.sin(1.7 * k + 0.6)                                     # years of unequal breadth
        n = np.floor(k)
        fr = k - n
        late = fr ** 2.0 * (1 - H.step(0.94, 1.0, fr)) * year[n.astype(int) % 512]
        heartwood = H.step(0.46, 0.80, 0.7 * t.noise(30, 4, 4 + seed, (d, 7)) + 0.3 * t.noise(7, 3, 24 + seed, (d, 12)))
        m = np.clip(0.06 + 0.58 * late + streaks * 0.95 * heartwood + 0.34 * (t.noise(1.0, 3, 5 + seed, (d, 20)) - 0.5) + 0.25 * (t.noise(9, 3, 6 + seed, (d, 6)) - 0.5), 0, 1)
        c = H.lerp(light, dark, m)
        w = np.sin((x + 16 * t.noise(34, 3, 7 + seed)) * 0.55) * H.step(0.42, 0.68, t.noise(70, 2, 8 + seed))
        c = c * (1 + 0.16 * curl * w)[:, None]
        p = H.step(0.63, 0.79, t.noise(0.27, 2, 9 + seed, (d, 22))) * (1.0 - 0.6 * fr)
        c = H.lerp(c, dark * 0.32, 0.55 * pore * p)
        edge = np.clip((0.85 * t.ridge + 0.45 * t.ridge2) * H.step(0.30, 0.62, t.noise(4.5, 4, 10 + seed)), 0, 1)
        c = H.lerp(c, light * 1.25, 0.60 * edge)
        dirt = np.clip(0.60 * t.hollow2 + 0.45 * t.hollow, 0, 1)
        c = c * (1 - 0.45 * dirt)[:, None] * (0.92 + 0.16 * t.noise(48, 3, 11 + seed))[:, None]
        dent = H.step(0.20, 0.03, t.spots(24, 12 + seed) / (0.4 + 1.2 * t.noise(30, 2, 13 + seed))) * H.step(0.46, 0.62, t.noise(40, 2, 14 + seed)) * bruises
        s_ = t.scratches(int(90 * bruises), 13, 0.09, None, 1, 15 + seed) if bruises else np.zeros(len(t), np.float32)
        c = H.lerp(c, dark * 0.45, 0.40 * s_ + 0.30 * dent)
        r = 0.60 - 0.24 * oil + 0.12 * (t.noise(9, 4, 16 + seed) - 0.5) + 0.20 * p * pore + 0.10 * edge + 0.14 * dirt + 0.10 * s_
        h = -0.040 * p * pore - 0.24 * dent - 0.045 * s_ + 0.010 * (t.noise(0.35, 2, 17 + seed, (d, 22)) - 0.5) - 0.02 * late * (1 - oil) + 0.05 * (t.noise(10, 3, 18 + seed) - 0.5)
        return c, np.clip(r, 0.2, 0.95), np.zeros(len(t), np.float32), h
    return f


def near(*spots):
    """0..1 round some places, for the painters below: spots: (point, reach in mm: one number or three, share)."""
    def f(t):
        k = np.zeros(len(t), np.float32)
        for p, reach, share in spots:
            d = np.linalg.norm((t.p - np.asarray(p, np.float32)) / np.asarray(reach, np.float32), axis=1)
            k = np.maximum(k, share * np.exp(-1.3 * d * d))
        return k
    return f


def tended(tint, skin, crust, amount=0.25, polish=0.55, along=None, wet=None, rub=None, marks=50, grain=0.0, bloom=0.0, wave=0.035, seed=0):
    """A metal that somebody looks after: one even tone with the fine marks of its cleaning, a thin skin of tarnish that is thickest where no cloth gets to, bright edges.
    tint, skin, crust: colours of the clean metal, of its tarnish and of what sits in corners and pits. amount 0..1: how much of the skin lies on the open faces;
    wet, rub: functions of the texels, 0..1: where damp stays (skin, freckles, small pits in company) and where hands or leather keep it bright; along: the way it is
    wiped; marks: fine scratches; grain: mm of the skin of the sand it was cast in; wave: mm by which
    file and wheel left it uneven; bloom 0..1: how far the crust is laid over the damp places as a film."""
    def f(t):
        d = (1, 0, 0) if along is None else along
        soft = 0.6 * t.noise(46, 4, 1 + seed, (d, 4.0)) + 0.4 * t.noise(9, 4, 2 + seed, (d, 2.5))
        w = np.zeros(len(t), np.float32) if wet is None else np.clip(wet(t), 0, 1).astype(np.float32)
        b = np.zeros(len(t), np.float32) if rub is None else np.clip(rub(t), 0, 1).astype(np.float32)
        shade = H.step(0.75, 0.25, t.ao)
        k = np.clip(amount * (0.35 + 1.3 * soft) * (1 - 0.75 * b) + 0.62 * t.hollow + 0.42 * t.hollow2 + 0.45 * shade + 0.55 * w * (0.5 + soft) - 0.75 * t.ridge - 0.38 * t.ridge2, 0, 1)
        c = H.lerp(tint, skin, k)
        c = c * (0.93 + 0.14 * t.noise(3.2, 3, 3 + seed, (d, 3)))[:, None]
        # freckles: ragged, of every size, thick where the damp sat and thinning out from there
        g = 0.55 * t.noise(0.9, 4, 4 + seed) + 0.45 * t.noise(0.28, 2, 5 + seed)
        fr = H.step(0.60, 0.72, g + 0.24 * (w - 0.55) + 0.10 * (t.noise(6, 3, 6 + seed) - 0.5) + 0.10 * t.hollow2) * np.clip(w * 1.6 + 0.5 * t.hollow2 + 0.25 * amount, 0, 1)
        c = H.lerp(c, crust, 0.86 * fr)
        film = bloom * np.clip(w * H.step(0.40, 0.62, soft) + 0.8 * t.hollow * H.step(0.4, 0.7, t.noise(4, 3, 7 + seed)), 0, 1)
        c = H.lerp(c, crust, 0.65 * film)
        s = t.scratches(marks, 18, 0.045, along, 0.55, 8 + seed) if marks else np.zeros(len(t), np.float32)
        c = H.lerp(c, np.asarray(tint) * 1.10, 0.35 * s * (1 - fr))
        fine = t.noise(0.20, 2, 9 + seed, (d, 60) if along is not None else (d, 5))
        r = 0.53 - 0.30 * polish + 0.24 * k - 0.07 * b + 0.10 * (t.noise(13, 4, 10 + seed, (d, 2)) - 0.5) + 0.09 * (fine - 0.5) + 0.07 * s + 0.32 * fr + 0.2 * film - 0.05 * t.ridge
        h = 0.0030 * (fine - 0.5) - 0.008 * s - 0.022 * fr + wave * (t.noise(11, 2, 11 + seed, (d, 1.8)) - 0.5)
        if grain:
            h = h + grain * (t.noise(0.8, 3, 12 + seed) - 0.5) * (1 - 0.8 * b) * (1 - t.ridge)
            r = r + 0.05 * (t.noise(0.6, 2, 13 + seed) - 0.5)
        return c, np.clip(r, 0.16, 0.95), 1 - 0.30 * k - 0.62 * fr - 0.45 * film, h
    return f


def iron(amount=0.25, polish=0.55, **more):
    """Gun iron and steel kept with oil and brick dust."""
    return tended((0.520, 0.510, 0.490), (0.125, 0.090, 0.066), (0.052, 0.024, 0.012), amount, polish, **more)


def yellow(amount=0.25, polish=0.60, **more):
    """Cast brass that is polished: honey on the open faces, brown and then nearly black in the corners."""
    return tended((0.83, 0.575, 0.235), (0.330, 0.190, 0.068), (0.036, 0.030, 0.016), amount, polish, **more)


def gunmetal(amount=0.45, polish=0.45, **more):
    """The bronze of a ship's gun: redder than brass, brown where hands are, a dull green film where salt water stands."""
    return tended((0.610, 0.360, 0.175), (0.150, 0.082, 0.042), (0.060, 0.085, 0.058), amount, polish, **more)


def sooted(painter, spots, black=(0.017, 0.016, 0.015), ash=(0.150, 0.142, 0.132)):
    """Powder fouling over another painter: spots: (point, reach mm, (direction, factor) or None, share): burnt black and dull in the middle, streaming out along the
    direction, grey with ash at its border; what stands out is wiped clean again."""
    def f(t):
        c, r, m, h, *more = painter(t)
        k = np.zeros(len(t), np.float32)
        for i, (p, reach, draw, share) in enumerate(spots):
            q = t.p - np.asarray(p, np.float32)
            if draw is not None:
                d = unit(np.asarray(draw[0], np.float32))
                a = q @ d
                q = q - a[:, None] * d + (np.where(a > 0, a / draw[1], a))[:, None] * d
            u = np.linalg.norm(q, axis=1) / reach
            n = 0.55 * t.noise(reach * 0.45, 4, 70 + i, draw) + 0.45 * t.noise(1.4, 3, 80 + i)
            k = np.maximum(k, share * np.clip(1.25 - u + 1.1 * (n - 0.5), 0, 1))
        k = k * k * (3 - 2 * k)
        k = np.clip(k * (1 - 0.45 * t.ridge - 0.2 * t.ridge2), 0, 1)
        g = np.clip(4 * k * (1 - k), 0, 1) * H.step(0.42, 0.66, t.noise(3.0, 3, 90))
        c = H.lerp(H.lerp(c, black, 0.94 * k), ash, 0.30 * g)
        return (c, r + (0.86 - r) * k, m * (1 - 0.88 * k), h * (1 - 0.5 * k) + 0.012 * k * (t.noise(0.5, 2, 91) - 0.5), *more)
    return f


def handled(painter, where, tone=0.62, gloss=0.36, warm=(1.0, 0.94, 0.86)):
    """Wood, leather or horn darkened and polished by hands: where: a function of the texels, 0..1 (see near())."""
    def f(t):
        c, r, m, h, *more = painter(t)
        k = np.clip(where(t) * (0.75 + 0.5 * t.noise(14, 3, 60)), 0, 1)
        k = k * (1 - 0.6 * t.hollow)
        return (c * (1 - k * (1 - tone))[:, None] * (1 + k[:, None] * (np.asarray(warm, np.float32) - 1)), r + (gloss + 0.06 * (t.noise(5, 3, 61) - 0.5) - r) * 0.85 * k, m, h * (1 - 0.65 * k), *more)
    return f


def scraped(painter, where, count=120, length=22.0, width=0.16, along=(0, 0, 1), spread=0.5, depth=0.05, bright=None, dark=0.0, seed=0):
    """Longer, rougher marks where a thing is set down, dragged or knocked: where: a function of the texels, 0..1; bright: the colour laid bare; dark: how black the
    dirt in the marks is."""
    def f(t):
        c, r, m, h, *more = painter(t)
        k = np.clip(where(t), 0, 1) * np.maximum(t.scratches(count, length, width, along, spread, 40 + seed), 0.8 * t.scratches(count // 2, length * 0.5, width * 2.0, along, spread * 1.6, 41 + seed))
        if bright is not None:
            c = H.lerp(c, bright, 0.7 * k * (1 - dark))
        return (H.lerp(c, (0.02, 0.015, 0.011), 0.75 * k * dark), r + 0.12 * k, m, h - depth * k, *more)
    return f


def dented(painter, count=20, size=5.0, depth=0.15, seed=0):
    """Knocks in soft metal: shallow dents of about `size` mm, each with its rim pushed up a little."""
    def f(t):
        c, r, m, h, *more = painter(t)
        rng = np.random.default_rng(300 + seed)
        at = t.p[rng.integers(0, len(t), count)]
        for p, a in zip(at, size * rng.uniform(0.35, 1.0, count) ** 1.3):
            d = np.linalg.norm(t.p - p, axis=1) / a
            h = h - depth * (a / size) * (np.exp(-3.2 * d * d) - 0.28 * np.exp(-9 * (d - 1.0) ** 2))
        return (c, r, m, h, *more)
    return f


def weathered(painter, where, bare=(0.330, 0.270, 0.205)):
    """Wood that salt, sun and scrubbing have washed the oil out of: where: a function of the texels, 0..1: greyer, dry, its softer years standing lower."""
    def f(t):
        c, r, m, h, *more = painter(t)
        k = np.clip(where(t), 0, 1)
        g = t.noise(1.1, 3, 70, ((1, 0, 0), 22))
        v = c.mean(1, keepdims=True)
        c = H.lerp(c, np.asarray(bare, np.float32) * (0.45 + 2.6 * v) * (0.80 + 0.4 * g)[:, None], 0.62 * k)
        return (c, r + (0.74 + 0.10 * (g - 0.5) - r) * 0.8 * k, m, h - 0.07 * k * H.step(0.45, 0.70, g), *more)
    return f


def wound(path, r, color=(0.115, 0.080, 0.045), strands=3, lay=7.5, tar=0.65):
    """Tarred cord whose middle line is `path` (whipping() returns it): its strands lie in a twist along it, black with tar where they touch, worn fair on top."""
    from scipy.spatial import cKDTree
    P = np.asarray(path, float)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    u = np.arange(0, s[-1], 0.25)
    C = np.stack([np.interp(u, s, P[:, i]) for i in range(3)], 1)
    T = unit(np.gradient(C, axis=0))
    N = unit(np.cross(T, (1.0, 0, 0)))
    B = np.cross(T, N)
    tree = cKDTree(C)
    def f(t):
        d, i = tree.query(t.p, workers=-1)
        q = t.p - C[i]
        a = np.arctan2((q * B[i]).sum(1), (q * N[i]).sum(1))
        k = np.abs(np.sin((a * strands + 2 * math.pi * u[i] / lay * strands) / 2)) ** 0.6       # 0 between two strands
        hair = t.noise(0.35, 3, 71)
        wear = np.clip(H.step(0.35, 0.95, k) * (0.35 + 0.65 * t.ridge2) + 0.6 * t.ridge, 0, 1) * H.step(0.3, 0.7, t.noise(7, 3, 72))
        c = np.asarray(color, np.float32) * (0.55 + 0.75 * k * (0.7 + 0.6 * hair))[:, None]
        c = H.lerp(c, (0.012, 0.010, 0.008), tar * (1 - 0.75 * wear))
        c = H.lerp(c, (0.300, 0.225, 0.135), 0.45 * wear)
        return c, 0.62 + 0.20 * (1 - k) + 0.12 * (hair - 0.5) - 0.10 * tar * (1 - wear), np.zeros(len(t), np.float32), 0.34 * (k - 1) + 0.05 * (hair - 0.5)
    return f


def _within(o, P):
    """Which points lie inside a closed outline."""
    out = np.zeros(len(P), bool)
    i = np.nonzero(((P > o.min(0)) & (P < o.max(0))).all(1))[0]
    x, z = P[i, 0], P[i, 1]
    c = np.zeros(len(i), bool)
    for a, b in zip(o, np.roll(o, -1, 0)):
        if a[1] != b[1]:
            c ^= ((a[1] > z) != (b[1] > z)) & (x < a[0] + (z - a[1]) * (b[0] - a[0]) / (b[1] - a[1]))
    out[i] = c
    return out


def carved(painter, outline, height=0.6, soft=1.4, axis=2, side=1):
    """A low relief: the wood inside a closed outline (in the two coordinates other than `axis`) left standing `height` mm above what lies round it."""
    from scipy.spatial import cKDTree
    keep = [i for i in range(3) if i != axis]
    o = np.asarray(outline, float)
    tree = cKDTree(np.concatenate([a + (b - a) * np.linspace(0, 1, max(2, int(np.linalg.norm(b - a) / 0.3)), endpoint=False)[:, None] for a, b in zip(o, np.roll(o, -1, 0))]))
    def f(t):
        c, r, m, h, *more = painter(t)
        d, _ = tree.query(t.p[:, keep], distance_upper_bound=soft * 4, workers=-1)
        d = np.where(np.isfinite(d), d, soft * 4) * np.where(_within(o, t.p[:, keep]), 1, -1)
        on = H.step(0.35, 0.6, t.n[:, axis] * side)
        up = H.step(-soft / 2, soft / 2, d)
        foot = np.exp(-((d + soft * 0.8) / (soft * 0.8)) ** 2) * on
        return (H.lerp(c, (0.02, 0.013, 0.009), 0.45 * foot), r + 0.1 * foot, m, h + height * up * on - 0.25 * height * foot, *more)
    return f


# ------------------------------------------------------------------ numbers as an armourer cuts them

_STROKES = {'0': [[(.30, 1), (.08, .82), (.03, .5), (.08, .18), (.30, 0), (.52, .18), (.57, .5), (.52, .82), (.30, 1)]], '1': [[(.10, .78), (.32, 1), (.32, 0)], [(.14, 0), (.50, 0)]],
            '2': [[(.05, .78), (.14, .95), (.32, 1), (.50, .92), (.55, .74), (.46, .52), (.04, 0), (.58, 0)]], '3': [[(.05, .88), (.20, 1), (.40, .98), (.53, .84), (.50, .64), (.28, .53)], [(.28, .53), (.52, .44), (.57, .24), (.44, .05), (.22, 0), (.03, .12)]],
            '4': [[(.44, 0), (.44, 1), (.02, .30), (.60, .30)]], '5': [[(.52, 1), (.12, 1), (.08, .56), (.28, .64), (.48, .54), (.56, .32), (.46, .08), (.24, 0), (.03, .10)]],
            '6': [[(.48, .98), (.24, .82), (.08, .52), (.05, .26), (.18, .04), (.36, 0), (.53, .14), (.55, .34), (.42, .52), (.22, .52), (.07, .34)]], '7': [[(.03, .90), (.03, 1), (.57, 1), (.20, 0)]],
            '8': [[(.30, .53), (.10, .66), (.10, .88), (.30, 1), (.50, .88), (.50, .66), (.30, .53), (.05, .36), (.06, .10), (.30, 0), (.54, .10), (.55, .36), (.30, .53)]],
            '9': [[(.12, .02), (.36, .18), (.52, .48), (.55, .74), (.42, .96), (.24, 1), (.07, .86), (.05, .66), (.18, .48), (.38, .48), (.53, .66)]], 'N': [[(.04, 0), (.04, 1), (.56, 0), (.56, 1)]],
            'o': [[(.28, .92), (.12, .82), (.12, .60), (.28, .50), (.44, .60), (.44, .82), (.28, .92)], [(.12, .34), (.44, .34)]]}


def numerals(text, at, height, right=(1, 0), up=(0, 1), gap=0.80, shake=0.02, seed=4):
    """A number as strokes for hard.engraved(): at: the middle of its foot, in the two coordinates of the face; right, up: the way the writing runs and stands there; shake:
    how unsteady the hand was."""
    rng = np.random.default_rng(seed)
    r, u, out = unit(np.asarray(right, float)), unit(np.asarray(up, float)), []
    x = -gap * len(text) / 2 + (gap - 0.60) / 2
    for ch in text:
        for ln in _STROKES.get(ch, []):
            q = np.asarray(ln, float) + rng.normal(0, shake, (len(ln), 2))
            out.append(np.asarray(at, float) + ((q[:, :1] + x) * r + q[:, 1:] * u) * height)
        x += gap
    return out


# ------------------------------------------------------------------ the musket

def musket(preview=None, view='front', keep=None):
    """The imperial soldier's arm, 1.48 m: a smooth bore of 19 mm pinned into a full walnut stock, brass furniture, a steel ramrod, a flat lock with a ringed cock."""
    S = M.Solids('musket')
    L = 1060.0
    # ---- barrel: a moulding at the breech, a long slow taper, a plain crowned muzzle with the bayonet's lug behind it
    prof = [(-3.4, 15.6), (-2.6, 16.7), (-1.2, 17.2), (4.6, 17.5), (5.8, 16.9), (7.2, 16.7), (30, 16.65), (31.0, 17.2), (32.6, 17.6), (34.2, 17.2), (35.2, 16.6), (120, 15.9), (300, 14.55), (520, 13.35), (760, 12.35), (960, 11.7), (L - 1.6, 11.45), (L - 0.5, 11.1), (L, 10.4)]
    barrel(S, 'barrel', prof, 9.5, 190, 48, more=' | cut(cyl(1.1, 12, segs=12, axis=y) | move(10,-16,5.0))')
    S(f'lug = box(12.5,4.8,9) | bevel("vertical or top", 0.8, 2) | move({L - 47},0,12.7) | add(box(19,8.0,3.0) | bevel("vertical or top", 1.0, 2) | move({L - 47},0,10.3)) | mat("barrel")')
    # ---- the stock: (s, x, z, tilt, up, down, half width, upper and lower power)
    x0 = L - 98.0
    k = Gunstock([(-4, x0 + 4, 0, 0, 0.8, 17.4, 14.5, 9, 2.5), (0, x0, 0, 0, 0.8, 17.4, 14.5, 9, 2.5), (60, x0 - 60, 0, 0, 0.9, 17.8, 14.8, 9, 2.5), (300, x0 - 300, 0, 0, 1.1, 19.2, 16.0, 9, 2.5), (560, x0 - 560, 0, 0, 1.4, 21.0, 17.6, 9, 2.5), (612, x0 - 612, 0, 0, 1.4, 21.6, 18.0, 9, 2.5),
                  (634, x0 - 634, 0, 0, 1.4, 25.6, 19.2, 9, 2.45), (655, x0 - 655, 0, 0, 1.5, 29.4, 20.4, 9, 2.4), (690, x0 - 690, 0, 0, 1.6, 30.6, 20.9, 9, 2.4), (770, x0 - 770, 0, 0, 1.8, 31.0, 20.6, 9, 2.4), (850, 112, 0, 0, 2.2, 32.8, 20.8, 9, 2.5),
                  (900, 62, 0, 0, 2.8, 35.0, 21.4, 9, 2.7), (955, 7, 0, 0, 3.4, 36.4, 21.8, 9, 2.8), (961.4, 0.6, 0, 0, 4.2, 36.5, 21.8, 7, 2.8), (964.4, -2.4, 0, 0, 16.7, 36.6, 21.8, 2.2, 2.8), (972, -10, 0, 0, 16.6, 36.6, 21.8, 2.2, 2.8),
                  (999, -37, -2.0, 3, 15.2, 36.0, 21.8, 2.25, 2.8), (1031, -69, -7.5, 9, 14.6, 33.0, 21.3, 2.25, 2.6), (1062, -99, -16.5, 16, 16.6, 26.0, 20.2, 2.25, 2.35), (1094, -130, -27, 19, 18.4, 22.0, 19.2, 2.1, 2.2),
                  (1118, -153, -35.4, 19.5, 18.2, 22.0, 19.0, 2.05, 2.15), (1129, -163.7, -39.2, 19, 19.4, 22.9, 19.2, 2.0, 2.15), (1138, -172.3, -42.2, 18.5, 25.2, 24.2, 19.5, 1.95, 2.15), (1147, -180.9, -45.1, 18, 32.6, 25.8, 20.0, 1.9, 2.15), (1158, -191.5, -48.5, 17, 38.6, 28.0, 20.6, 1.9, 2.15),
                  (1186, -219, -57.5, 14, 46.0, 35.0, 21.6, 1.9, 2.15), (1236, -268, -69.0, 11, 52.5, 43.8, 22.8, 1.9, 2.2), (1296, -327.5, -81.0, 9, 57.5, 52.2, 24.2, 1.95, 2.3), (1346, -377, -90.6, 8, 59.8, 59.0, 25.2, 2.0, 2.35),
                  (1382, -412, -97.0, 8, 61.5, 63.6, 25.8, 2.05, 2.4)], 80, groove((-172, -26), (-268, -52), 5.4, (9.0, 12.0)), 3.2)
    s = np.unique(np.concatenate([np.linspace(0, 600, 16), np.linspace(600, 700, 15), np.linspace(700, 955, 12), np.linspace(955, 961, 3), np.linspace(961.2, 964.6, 8), np.linspace(966, 975, 4), np.linspace(975, 1118, 18), np.linspace(1118, 1165, 26), np.linspace(1165, 1240, 18), np.linspace(1240, 1378.4, 12)]))
    S.skin('_wood', k.rings(s))
    y = 22.4                                                                    # the lock's flat; its face stands a little proud of it
    lock_y = y + 1.1
    plate = curve([(68, -8), (65.4, -1.6), (57, 2.4), (38, 3.4), (12, 3.4), (-14, 3.2), (-36, 1.6), (-58, -2.4), (-82, -8.4), (-110, -17.0, 'c'), (-86, -22.4), (-62, -25.6), (-36, -27.4), (-8, -28.0), (20, -27.2), (44, -24.0), (60.5, -17.6)], 5, True)
    panel = curve([(75, -8), (71.5, 1.8), (60, 6.2), (38, 7.0), (12, 7.0), (-14, 6.8), (-37, 5.0), (-60, 0.8), (-85, -5.4), (-112, -13.0), (-138, -24.5, 'c'), (-112, -25.9), (-87, -28.1), (-62, -30.9), (-36, -32.6), (-8, -33.3), (21, -32.4), (47, -28.7), (66.5, -20.3)], 5, True)
    rod = lambda x: -16.9 - (x0 - x) * 0.0038                                   # the ramrod's axis under the barrel
    ry = math.degrees(math.atan(0.0038))
    chan = f'cyl(4.7, 760, segs=24, axis=x) | rot(0,{-ry:.4f},0) | move({x0 + 30 - 380:.3f},0,{rod(x0 + 30 - 380):.3f})'
    S(f'stock = _wood | add({side_plate(panel, 10, y, 1.7, -1, 3)}) | add({side_plate(panel, 10, y, 1.7, 1, 3)}) | cut({chan}) | mat("wood")')
    flint_lock(S, lock_y, dict(plate=plate, bevel=1.7, round=1, pan=(10, 3.2), size=(13.4, 18.0, 11.0), fence=9.0, pan_mat='brass', steel=48.0, lean=7.0, inner=17.9, outer=41.0, pivot=(33.5, -1.6), spring=(57.0, -14.2),
                               tumbler=(-32.0, -11.0), cock='ring', reach=48.0, tilt=5.0, jaw=(-9.5, 25.0, 11.8), body=9.0, jaw_out=1.0, flint=8.4, edge=7.5))
    # ---- breech tang with its screw, let into the top of the wrist
    inlay(S, 'tang', k, [(964.6, 8.6), (968, 8.4), (990, 7.4), (1014, 6.6), (1023, 6.2), (1029, 4.4), (1033, 0.6)], 0.55, 2.4, step=4.0, m=9, rim=0.8, mat='steel')
    p, u = k.top(np.array([1014.0]), 0.6)
    S(f'tang_screw = revolve([(0,-3),(4.2,-3),(4.2,0),(3.2,0.8),(0,1.1)], segs=28) | cut(box(12,1.1,1.2) | rot(0,0,28) | move(0,0,1.1)) | rot(0,{k.tilt(p[0], u[0]):.3f},0) | move({p[0, 0]:.3f},0,{p[0, 2]:.3f}) | mat("steel")')
    # ---- trigger, its plate, the guard
    inlay(S, 'trigger_plate', k, [(992, 0.6), (996, 3.6), (1002, 5.8), (1046, 5.8), (1052, 3.6), (1056, 0.6)], 0.3, 1.2, True, 4.0, 7, 0.6, 'steel')
    tr = np.concatenate([curve([(-56, -34, 'c'), (-60.6, -45), (-62.6, -54), (-60.6, -63), (-56.8, -68.6)], 5), curve([(-59.0, -70.0), (-64.4, -65.0), (-68.0, -55.0), (-67.2, -45), (-65.0, -34, 'c')], 5)])
    S(f'trigger = extrude2d({pts(tr)}, -4.0, 4.0) | bevel("sharp", 1.3, 3) | rot(90,0,0) | mat("steel")')
    guard(S, k, (866, 968), (1082, 1158), [(-14.5, -41.0), (-20.5, -52.0), (-31.0, -65.5), (-48.0, -74.6), (-68.0, -75.4), (-84.0, -69.0), (-94.0, -58.6), (-101.0, -50.2)],
          [(0, 0.8), (4, 3.0), (10, 6.4), (18, 4.2), (23, 2.6), (33, 6.0), (60, 6.6), (90, 7.0), ('b0', 7.4), ('b.10', 5.4), ('b.3', 7.0), ('b.5', 9.2), ('b.7', 7.4), ('b.92', 5.6), ('b1', 7.2), ('r14', 7.2), ('r40', 6.0), ('r50', 4.0), ('r55', 3.1), ('r63', 5.4), ('r69', 4.6), ('r77', 0.8)],
          [(0, 1.0), (20, 1.4), ('b0', 1.6), ('b.08', 1.9), ('b.5', 1.7), ('b.92', 1.9), ('b1', 1.6), ('r77', 1.0)])
    for i, sg in enumerate((886.0, 1122.0)):
        p, u = k.under(np.array([sg]), 1.5)
        a = math.degrees(math.atan2(u[0, 0], u[0, 2]))
        S(f'guard_screw{i + 1} = revolve([(0,-3),(3.0,-3),(3.0,0),(2.3,0.6),(0,0.8)], segs=22) | cut(box(9,0.9,1) | rot(0,0,{35 + 50 * i}) | move(0,0,0.8)) | rot(0,{a:.3f},0) | move({p[0, 0]:.3f},0,{p[0, 2]:.3f}) | mat("steel")')
    # ---- brass: butt plate with its tang along the comb, thumb plate, nose cap, ramrod pipes, side plate
    butt_cap(S, '_heel', k, 1377.0, 0.5, 2.2, 1.6, mat=None)
    inlay(S, '_tang', k, [(1258, 0.4), (1263, 2.4), (1272, 4.4), (1281, 3.4), (1288, 6.4), (1300, 7.8), (1312, 6.6), (1318, 9.8), (1340, 10.6), (1380, 11.4)], 0.5, 1.8, mat=None)
    S('butt_plate = _heel | add(_tang) | mat("brass")')
    p, u = k.top(np.array([1322.0]), 0.6)
    screw_on(S, 'butt_screw1', p[0], u[0], 3.6, 0.9, 20)
    e = k.at(np.array([k.span[1]]))
    c, d = e[0][0], np.array([-math.cos(math.radians(8)), 0, -math.sin(math.radians(8))])
    for i, h in enumerate((30.0, -44.0)):
        up = np.array([-math.sin(math.radians(8)), 0, math.cos(math.radians(8))])
        screw_on(S, f'butt_screw{i + 2}', c + up * h - d * 1.0, d, 4.2, 0.9, 60 - 45 * i)
    inlay(S, 'thumb_plate', k, [(1056, 0.4), (1062, 2.8), (1069, 6.8), (1080, 8.6), (1092, 8.0), (1099, 5.0), (1107, 0.4)], 0.45, 1.6)
    S.skin('_nose', k.rings(np.array([-1.3, -1.05, -0.4, 0.6, 12, 24.0, 24.8, 25.1]), np.array([-0.35, 0.2, 0.52, 0.6, 0.6, 0.6, 0.3, -0.4])))
    S(f'nose_cap = _nose | cut({chan}) | mat("brass")')
    ri, ro = 4.45, 5.7
    ring = lambda h, front=0.0: [(ri + 0.6, -h), (ro, -h), (ro + 0.7, -h + 0.9), (ro, -h + 2.0), (ro - 0.1, -h + 4.5), (ro - 0.1, h - 4.5 - front), (ro + front * 0.012, h - 2.0 - front * 0.5), (ro + 0.7 + front * 0.075, h - 0.9), (ro + 0.1 + front * 0.075, h), (ri + 0.6 + front * 0.07, h), (ri, h - 3.0 - front * 0.6), (ri, -h + 1.0), (ri + 0.6, -h)]
    for i, (px, h, front) in enumerate(((x0 - 76, 46.0, 30.0), (x0 - 268, 17.0, 0.0), (x0 - 452, 17.0, 0.0))):
        S(f'pipe{i + 1} = revolve({pts(ring(h, front))}, segs=32) | rot(0,{90 - ry:.4f},0) | move({px},0,{rod(px):.3f}) | mat("brass")')
    # the last pipe goes into the wood: its mouth takes the rod, its tail lies on the swell of the stock
    inlay(S, 'pipe4_tail', k, [(603, 5.6), (612, 6.4), (632, 7.6), (644, 8.6), (656, 9.0), (668, 7.2), (677, 4.2), (684, 3.0), (692, 4.4), (700, 3.4), (712, 0.4)], 0.55, 1.6, True, 2.2, 13)
    px = x0 - 616
    S(f'pipe4 = revolve({pts([(ri + 0.5, -24), (ro - 0.3, -24), (ro, -8), (ro, 12), (ro + 0.8, 13.4), (ro + 0.9, 15.0), (ro + 0.2, 16.4), (ri + 0.6, 16.4), (ri, 15.0), (ri, -23), (ri + 0.5, -24)])}, segs=32) | rot(0,{90 - ry:.4f},0) | move({px},0,{rod(px):.3f}) | mat("brass")')
    sp = curve([(66, -9.5), (59, -3.0), (50, -2.4), (38, -6.4), (24, -8.0), (6, -6.6), (-12, -4.0), (-26, -2.6), (-38, -5.0), (-50, -9.4), (-64, -11.2), (-80, -13.4), (-104, -20.6, 'c'), (-82, -21.4), (-64, -21.0), (-50, -22.0), (-38, -22.4), (-26, -19.8), (-12, -16.6), (6, -17.2),
                (24, -17.6), (38, -16.4), (50, -18.0), (60, -16.6)], 4, True)
    S(f'side_plate = {side_plate(sp, y - 1.5, y + 1.5, 0.7, 1)} | mat("brass")')
    screw(S, 'side_nail1', (53.0, y + 1.4, -10.0), 5.0, 1.9, 1, slot=-25)
    screw(S, 'side_nail2', (-33.0, y + 1.4, -12.2), 5.0, 1.9, 1, slot=50)
    # ---- the ramrod with its button, the barrel's pins, the sling loops
    a0, a1 = x0 - 700.0, L + 2.0
    rl = (a1 - a0) / math.cos(math.radians(ry))
    prof = [(0, 0), (3.6, 0), (3.9, rl * 0.4), (3.9, rl - 20), (4.0, rl - 12), (4.9, rl - 7.0), (6.6, rl - 4.4), (7.3, rl - 3.0), (7.3, rl - 1.4), (6.4, rl - 0.3), (4.8, rl), (0, rl + 0.2)]
    S(f'ramrod = revolve({pts(prof)}, segs=28) | rot(0,{90 - ry:.4f},0) | move({a0},0,{rod(a0):.3f}) | mat("rod")')
    for i, px in enumerate((x0 - 40, x0 - 236, x0 - 420, x0 - 800)):
        sx = k.at(np.array([x0 - px]))
        flat_pin(S, f'pin{i + 1}', px, -6.6, float(sx[4][0]) * (1 - (6.6 / float(sx[3][0])) ** float(sx[6][0])) ** (1 / float(sx[6][0])))
    swivel(S, 'swivel_front', (x0 - 172, -10.8), 14.7, 34, 44, 2.1, 9.0)
    swivel(S, 'swivel_rear', (-9.0, -47.0), 3.6, 31, 42, 2.1, -8.0, eye=4.4)
    S(f'swivel_lug = extrude2d({pts(curve([(-3.0, -37.0, "c"), (-2.0, -44.0), (-4.4, -51.4), (-9.0, -52.8), (-14.6, -49.4), (-19.6, -44.0), (-15, -37.0, "c")], 5, True))}, -3.4, 3.4) | bevel("sharp", 0.9, 2) | rot(90,0,0) | mat("brass")')
    return S.build(preview=preview, view=view, keep=keep), dict(stock=k, plate=plate, side=sp, L=L)


def screw_on(S, name, p, u, r, h, slot, mat='steel'):
    """A countersunk wood screw seen from outside: at p, looking along u in the xz plane."""
    a = math.degrees(math.atan2(u[0], u[2]))
    S(f'{name} = revolve([(0,-3),({r},-3),({r},{-0.1}),({r * 0.72:.3f},{h * 0.7:.3f}),(0,{h})], segs=26) | cut(box({r * 3},{r * 0.27:.3f},{h * 1.1:.3f}) | rot(0,0,{slot}) | move(0,0,{h})) | rot(0,{a:.3f},0) | move({p[0]:.3f},{p[1]:.3f},{p[2]:.3f}) | mat("{mat}")')


# ------------------------------------------------------------------ the blunderbuss

def _serpent():
    """The side plate of the blunderbuss: a sea serpent sawn from sheet brass; its outline and the lines cut into it, in (x, z)."""
    c = curve([(-105, -27.0), (-95, -20.0), (-81, -14.0), (-66, -14.6), (-51, -20.5), (-40, -20.8), (-31, -14.5), (-20, -7.0), (-7, -6.8), (5, -14.0), (16, -18.6), (26, -15.8), (34, -9.2), (41, -5.6)], 7)
    u = np.linspace(0, 1, len(c))
    T = unit(np.gradient(c, axis=0))
    N = np.stack([-T[:, 1], T[:, 0]], 1)
    w = along([(0, 0.5), (.06, 1.7), (.2, 3.1), (.36, 4.3), (.47, 6.2), (.53, 5.8), (.62, 4.9), (.76, 5.2), (.90, 6.2), (.96, 5.4), (1, 5.0)], u)
    a, b = c + N * w[:, None], c - N * w[:, None]
    head = curve([(43.0, 0.4), (46.5, 2.6), (50.0, 2.2), (54.5, -0.6), (59.0, -2.4), (60.6, -4.2), (59.2, -5.8), (54.0, -6.6), (49.6, -8.0, 'c'), (53.4, -9.8), (56.6, -12.8), (55.6, -15.4), (52.0, -15.6), (47.0, -13.0), (42.4, -11.6)], 4)
    def fin(x0, x1, h, m):                                                      # a saw-toothed crest along the back
        q = a[(a[:, 0] > x0) & (a[:, 0] < x1)]
        n = N[(a[:, 0] > x0) & (a[:, 0] < x1)]
        t = np.linspace(0, 1, len(q))
        return q + n * (h * np.sin(t * math.pi) ** 0.7 * (0.55 + 0.45 * ((t * m) % 1.0)))[:, None]
    back = np.concatenate([a[a[:, 0] <= -27], fin(-27, 0, 4.6, 3), a[(a[:, 0] >= 0) & (a[:, 0] < 40)]])
    o = np.concatenate([back, head, b[::-1][b[::-1][:, 0] < 40.5]])
    cuts = [curve([c[i] - N[i] * w[i] * 0.80, c[i] - N[i] * w[i] * 0.25 + T[i] * 1.8, c[i] + N[i] * w[i] * 0.45 + T[i] * 0.6], 4) for i in range(7, len(c) - 8, 3) if abs(c[i, 0] + 31) > 8 and abs(c[i, 0] - 34) > 8]
    eye = np.array([(49.6 + 1.0 * math.cos(q), -1.2 + 1.0 * math.sin(q)) for q in np.linspace(0, 2 * math.pi, 9)])
    return o, cuts + [eye, eye * 0.6 + np.array([49.6, -1.2]) * 0.4, curve([(44.6, -0.8), (46.4, -5.0), (44.6, -9.8)], 5), np.array([(57.6, -3.4), (58.4, -4.0)])]


def blunderbuss(preview=None, view='front', keep=None):
    """A deck gun, 78 cm: a cast brass barrel, eight-sided at the breech and opening into an oval bell with a rope cast round its lip; a short club butt, its cracked wrist
    whipped with tarred cord."""
    S = M.Solids('blunderbuss')
    L = 420.0
    n = 64
    th = np.arange(n) / n * 2 * math.pi
    eight = 1 / np.cos((th + math.pi / 8) % (math.pi / 4) - math.pi / 8)
    ring = lambda x, r, sy=1.0, sz=1.0: np.stack([np.full(n, float(x)), r * np.cos(th) * sy, r * np.sin(th) * sz], 1)
    S.skin('_eight', [ring(x, np.minimum(a * eight, a * 1.0824 - 0.35)) for x, a in ((-3.4, 17.0), (-2.8, 17.9), (-1.6, 18.55), (60, 18.15), (122.6, 17.6), (123.6, 17.2), (124.0, 16.4))])
    wide = lambda x: (1 + 0.17 * ease(285, L - 4, x), 1 - 0.05 * ease(285, L - 4, x))
    out = [(119, 15.0), (124.6, 17.6), (126.4, 18.9), (128.8, 19.3), (131.0, 18.7), (132.4, 17.0), (134.0, 16.6), (137, 16.5), (138.6, 17.3), (140.4, 17.5), (142, 17.0), (143.2, 16.1), (150, 15.95), (200, 15.1), (250, 14.6), (285, 14.55),
           (310, 15.0), (332, 16.4), (352, 18.7), (370, 21.7), (386, 25.0), (398, 27.9), (404, 29.4), (405.6, 30.9), (408.4, 31.3), (410.6, 30.9), (412.0, 30.6), (416.4, 31.6), (418.6, 31.4), (L, 30.2)]
    S.skin('_tube', [ring(x, r, *wide(x)) for x, r in out])
    inn = [(L + 2, 29.4), (L - 0.3, 27.9), (L - 2.4, 26.9), (L - 8, 25.0), (L - 20, 21.8), (L - 36, 18.4), (L - 55, 15.7), (L - 80, 13.9), (L - 120, 13.1), (L - 240, 13.0), (L - 248, 6.0)]
    S.skin('_bore', [ring(x, r, *(np.array(wide(x)) ** 1.0)) for x, r in inn])
    S('barrel = _eight | add(_tube) | cut(_bore) | cut(cyl(1.2, 12, segs=12, axis=y) | move(9,-17.5,3.6)) | mat("barrel")')
    rope_ring(S, 'lip', L - 4.8, 31.2 * wide(L)[0], 31.2 * wide(L)[1], 4.0, 26, per=6, deep=0.30, mat='barrel')
    # ---- the stock
    k = Gunstock([(-4, 292, 0, 0, 0.8, 23.0, 18.0, 9, 2.5), (0, 288, 0, 0, 0.8, 23.0, 18.0, 9, 2.5), (60, 228, 0, 0, 1.0, 23.3, 18.6, 9, 2.5), (112, 176, 0, 0, 1.4, 24.2, 20.2, 9, 2.5), (132, 156, 0, 0, 1.6, 28.2, 21.4, 9, 2.45), (152, 136, 0, 0, 1.8, 31.6, 22.3, 9, 2.45),
                  (210, 78, 0, 0, 2.6, 34.2, 23.2, 9, 2.6), (283, 5, 0, 0, 3.6, 37.0, 23.7, 9, 2.8), (287.4, 0.6, 0, 0, 4.4, 37.0, 23.7, 7, 2.8), (290.6, -2.6, 0, 0, 18.1, 37.0, 23.7, 2.45, 2.8), (299, -11, 0, 0, 18.0, 36.8, 23.6, 2.4, 2.8),
                  (326, -38, -2.4, 5, 16.6, 34.8, 23.3, 2.35, 2.7), (355, -66.5, -8.2, 14, 16.2, 29.8, 22.2, 2.25, 2.5), (384, -94, -17.5, 21, 17.0, 24.6, 20.9, 2.2, 2.3), (412, -119.6, -28.8, 25, 18.0, 21.8, 19.8, 2.1, 2.2), (438, -143, -40.2, 25, 18.2, 22.0, 19.5, 2.05, 2.15),
                  (452, -155.8, -45.9, 24, 19.6, 23.6, 19.8, 2.0, 2.15), (462, -165.0, -49.8, 22.5, 25.6, 25.4, 20.3, 1.95, 2.15), (473, -175.2, -53.8, 21, 33.4, 28.4, 21.1, 1.9, 2.15), (500, -200.8, -62.6, 17, 40.0, 37.2, 22.6, 1.9, 2.15), (540, -239.4, -73.0, 13, 43.5, 47.0, 24.2, 1.95, 2.2),
                  (590, -288.4, -83.0, 9.5, 49.5, 54.0, 25.2, 2.0, 2.3), (636, -334, -89.6, 7, 57.5, 61.0, 26.0, 2.05, 2.35), (664, -361.8, -92.6, 5.5, 63.0, 67.0, 26.4, 2.05, 2.4)], 72, groove((-170, -33), (-262, -58), 5.0, (9.0, 12.0)), 7.0)
    s = np.unique(np.concatenate([np.linspace(0, 100, 5), np.linspace(108, 160, 14), np.linspace(170, 283, 6), np.linspace(283.4, 291, 9), np.linspace(293, 440, 22), np.linspace(440, 500, 28), np.linspace(500, 654, 16), 654 + 9.9 * np.sin(np.linspace(0, math.pi / 2, 5))]))
    S.skin('_wood', k.rings(s[s <= 664]))
    y = 24.2
    lock_y = y + 1.0
    plate = curve([(57, -9), (54.6, -2.8), (46.5, 1.6), (30, 2.8), (8, 2.6), (-14, 2.2), (-34, 0.4), (-52, -4.2), (-71, -11.6), (-91, -22.6, 'c'), (-74, -26.6), (-53, -28.6), (-30, -29.4), (-6, -29.6), (18, -28.6), (38, -25.4), (51, -18.6)], 5, True)
    panel = curve([(64, -9), (60.8, 0.6), (49, 5.8), (30, 6.8), (8, 6.6), (-14, 6.0), (-36, 4.0), (-56, -0.8), (-76, -8.6), (-97, -19.0), (-117, -31.0, 'c'), (-94, -31.4), (-73, -32.6), (-52, -33.9), (-30, -34.7), (-6, -34.9), (19, -33.8), (41, -30.2), (56.6, -21.4)], 5, True)
    rod = -21.6
    chan = f'cyl(5.0, 176, segs=24, axis=x) | move(230,0,{rod})'
    S(f'stock = _wood | add({side_plate(panel, 10, y, 2.2, -1, 4)}) | add({side_plate(panel, 10, y, 2.2, 1, 4)}) | cut({chan}) | mat("wood")')
    flint_lock(S, lock_y, dict(plate=plate, bevel=2.8, round=4, crown=1.2, pan=(9.0, 2.6), size=(12.6, 17.5, 10.6), fence=8.4, pan_mat='steel', steel=45.0, lean=8.5, inner=19.4, outer=42.4, pivot=(31.4, -2.4), spring=(47.0, -15.0),
                               tumbler=(-31.0, -12.2), cock='swan', reach=47.0, tilt=6.0, jaw=(-9.5, 24.0, 11.6), body=9.0, jaw_out=0.8, flint=9.0, edge=7.0, boss=12.6, seed=9, bend=3.1))
    # ---- tang, trigger, guard
    inlay(S, 'tang', k, [(290.8, 7.6), (296, 8.6), (318, 8.0), (334, 7.4), (343, 6.6), (349, 4.6), (354, 0.6)], 0.6, 2.6, step=4.0, m=9, rim=0.9, mat='steel')
    p, u = k.top(np.array([334.0]), 0.7)
    screw_on(S, 'tang_screw', p[0], u[0], 4.4, 1.2, 65)
    inlay(S, 'trigger_plate', k, [(312, 0.6), (316, 3.8), (322, 6.2), (364, 6.2), (370, 3.8), (374, 0.6)], 0.3, 1.2, True, 4.0, 7, 0.6, 'steel')
    tr = np.concatenate([curve([(-48, -36, 'c'), (-52.4, -47), (-54.8, -56), (-52.6, -65.4), (-48.4, -71.4)], 5), curve([(-50.6, -73.0), (-56.4, -67.4), (-60.4, -57.0), (-59.4, -47), (-57.0, -36, 'c')], 5)])
    S(f'trigger = extrude2d({pts(tr)}, -4.6, 4.6) | bevel("sharp", 1.4, 3) | rot(90,0,0) | mat("steel")')
    guard(S, k, (186, 288), (398, 440), [(-5.0, -45.0), (-10.0, -56.0), (-21.0, -69.0), (-38.0, -78.4), (-57.0, -79.6), (-73.0, -74.4), (-85.0, -65.4), (-94.0, -57.0)],
          [(0, 0.8), (4, 2.6), (9, 5.2), (14, 6.6), (19, 5.4), (23, 3.4), (26, 5.6), (30, 6.4), (60, 7.4), (92, 8.2), ('b0', 8.6), ('b.10', 6.6), ('b.3', 9.0), ('b.5', 11.6), ('b.7', 9.4), ('b.92', 6.8), ('b1', 7.8), ('r14', 7.2), ('r28', 5.6), ('r35', 4.0), ('r42', 1.0)],
          [(0, 1.0), (20, 1.5), ('b0', 1.8), ('b.08', 2.1), ('b.5', 1.9), ('b.92', 2.1), ('b1', 1.7), ('r42', 1.0)])
    p, u = k.under(np.array([216.0]), 1.7)
    screw_on(S, 'guard_screw1', p[0], u[0], 3.4, 0.8, 30)
    # ---- brass: butt plate, serpent, nose, band, the one pipe of the ramrod
    butt_cap(S, '_heel', k, 652.0, 0.7, 2.4, -1.2, mat=None, soft=1.0)
    inlay(S, '_toe', k, [(600, 0.4), (606, 3.2), (614, 6.2), (624, 7.4), (632, 6.0), (638, 9.6), (654, 11.6)], 0.7, 1.8, mat=None)
    S('butt_plate = _heel | add(_toe) | mat("brass")')
    p, u = k.top(np.array([622.0]), 0.8)
    screw_on(S, 'butt_screw1', p[0], u[0], 3.8, 1.1, 20)
    e = k.at(np.array([k.span[1]]))
    a = math.radians(5.5)
    c, d, up = e[0][0], np.array([-math.cos(a), 0, -math.sin(a)]), np.array([-math.sin(a), 0, math.cos(a)])
    for i, h in enumerate((34.0, -40.0)):
        screw_on(S, f'butt_screw{i + 2}', c + up * h + d * 1.2, d, 4.6, 1.4, 15 + 70 * i)
    sp, _ = _serpent()
    slab(S, 'side_plate', sp, y - 1.0, y + 1.9, (0.0, 0.9), 1.3, 2, mat='brass', side=1)
    screw(S, 'side_nail1', (34.0, y + 1.8, -9.6), 5.0, 2.0, 1, slot=-65)
    screw(S, 'side_nail2', (-31.0, y + 1.8, -14.2), 5.0, 2.0, 1, slot=20)
    chan2 = f'cyl(5.0, 176, segs=24, axis=x) | move(230,0,{rod})'
    S.skin('_nose', k.rings(np.array([-1.3, -1.05, -0.4, 0.6, 12, 18.0, 18.8, 19.1]), np.array([-0.35, 0.2, 0.6, 0.8, 0.8, 0.8, 0.4, -0.4])))
    S(f'nose_cap = _nose | cut({chan2}) | mat("brass")')
    band(S, '_hoop', k, 66, 82, 14.75, 1.7, 0.7, mat='brass')
    S(f'hoop = _hoop | cut({chan2}) | mat("brass")')
    px = 158.0
    ri, ro = 4.75, 6.2
    S(f'pipe = revolve({pts([(ri + 0.5, -24), (ro - 0.3, -24), (ro, -8), (ro, 10), (ro + 0.9, 11.6), (ro + 1.1, 13.6), (ro + 0.3, 15.4), (ri + 0.7, 15.4), (ri, 14.0), (ri, -23), (ri + 0.5, -24)])}, segs=32) | rot(0,90,0) | move({px},0,{rod}) | mat("brass")')
    inlay(S, 'pipe_tail', k, [(110, 5.8), (122, 7.0), (140, 8.6), (152, 9.2), (163, 7.0), (170, 4.0), (177, 0.4)], 0.6, 1.7, True, 2.2, 13)
    prof = [(0, 0), (4.2, 0), (4.2, 190), (4.0, 207), (0, 207)]
    S(f'ramrod = revolve({pts(prof)}, segs=22) | rot(0,90,0) | move(140,0,{rod}) | mat("rod")')
    tip = [(0, -2), (4.3, -2), (4.6, -1.4), (4.6, 4), (4.25, 5.0), (4.25, 9), (5.2, 13.0), (5.9, 16.0), (5.9, 17.6), (5.2, 18.6), (0, 18.9)]
    S(f'rod_tip = revolve({pts(tip)}, segs=26) | rot(0,90,0) | move(336,0,{rod}) | mat("brass")')
    for i, px in enumerate((196.0,)):
        sx = k.at(np.array([288 - px]))
        flat_pin(S, f'pin{i + 1}', px, -7.0, float(sx[4][0]) * (1 - (7.0 / float(sx[3][0])) ** float(sx[6][0])) ** (1 / float(sx[6][0])), 1.7)
    # ---- the ring it was lashed by, and the whipping over the crack
    p, u = k.under(np.array([574.0]), 0.0)
    hanging_ring(S, 'sling_ring', p[0], u[0], 15.0, 2.3, 9.0)
    cord = whipping(S, 'whipping', k, 402.0, 442.0, 1.25, per=20, m=6, over=(-math.pi / 2, 0.42, 2.0))
    return S.build(preview=preview, view=view, keep=keep), dict(stock=k, plate=plate, cord=cord, L=L, rod=rod)


def recipe_musket():
    """Issued, numbered, cleaned by drill: bright barrel and brass, oiled walnut; worn where it is carried, grounded and fired."""
    parts, at = musket()
    along_x = (1, 0, 0)
    k = at['stock']
    vent, pan = (8.0, -17.0, 5.0), (10.0, -33.0, 3.0)
    seam = lambda t: np.exp(-((t.p[:, 2] - 1.5) / 3.2) ** 2) * (t.p[:, 0] > 2)          # damp stays along the edge of the wood
    barrel_ = iron(0.20, 0.62, along=along_x, marks=130, seed=3, wet=lambda t: 0.75 * seam(t) * H.step(0.35, 0.65, t.noise(34, 3, 50, (along_x, 3))) + near((vent, 16, 0.8))(t),
                   rub=near(((250, 0, 14), (130, 30, 30), 0.8), ((820, 0, 10), (90, 30, 30), 0.6)))
    barrel_ = sooted(barrel_, [(vent, 15, ((0.3, -0.2, 1), 1.5), 0.95), ((1062, 0, 0), 9, None, 0.75)])
    lock_ = iron(0.20, 0.40, marks=70, seed=11, wet=near((pan, (22, 20, 14), 0.75), ((-80, -24, -16), (26, 8, 8), 0.35)))
    lock_ = sooted(lock_, [((12, -30, 2), 17, ((0.2, 0, 1), 1.7), 0.80)])
    brass_ = yellow(0.20, 0.46, marks=60, seed=21)
    plate_ = H.engraved(iron(0.20, 0.38, marks=80, seed=12, wet=near((pan, (24, 20, 15), 0.7), ((-92, -24, -18), (30, 8, 8), 0.4))), [inset(at['plate'], 3.0)], 0.12, 0.34)
    plate_ = sooted(plate_, [((11, -24, -3), 15, ((0.4, 0, -1), 1.4), 0.75)])
    wood_ = timber(heart=(0, 165, -78), seed=2)
    wood_ = H.engraved(wood_, numerals('147', (-322, -96), 17.0, gap=0.88), 0.55, 0.85)
    rail = [np.stack([k.at(q)[0][:, 0], 0 * q - 5.2], 1) for q in [np.linspace(30, 606, 60)]]
    wood_ = H.engraved(H.engraved(wood_, rail, 0.32, 0.55, 1, -1), rail, 0.32, 0.55, 1, 1)
    wood_ = carved(wood_, curve([(10, 9.4, 'c'), (-30, 10.4), (-62, 12.2), (-78, 9.6), (-90, 4.0), (-102, 0), (-90, -4.0), (-78, -9.6), (-62, -12.2), (-30, -10.4), (10, -9.4, 'c')], 8, True), 0.55, 1.4)
    wood_ = handled(wood_, near(((-135, 0, -32), (46, 40, 34), 0.95), ((235, 0, -16), (105, 40, 30), 0.80), ((-265, 0, -34), (70, 40, 30), 0.55)))
    wood_ = sooted(wood_, [((8, -20, 7), 13, ((-0.5, 0, 1), 1.6), 0.55)])
    wood_ = scraped(wood_, lambda t: H.step(-120, -150, t.p[:, 2]) + H.step(-370, -412, t.p[:, 0]) * 0.7, 90, 16, 0.22, None, 1.0, 0.16, None, 0.75, 1)
    butt_ = scraped(yellow(0.26, 0.42, marks=90, seed=23, wet=near(((-414, 0, -150), (20, 30, 24), 0.6))), lambda t: 0.35 + 0.65 * H.step(-110, -150, t.p[:, 2]), 240, 20, 0.15, (0, 0.3, 1), 0.7, 0.05, (0.80, 0.56, 0.23), 0.25, 2)
    butt_ = H.engraved(butt_, numerals('147', (-352, 0), 6.0, right=(0, -1), up=(1, 0), gap=0.86, seed=8), 0.12, 0.28, 2, 1)
    thumb_ = H.engraved(yellow(0.14, 0.54, marks=60, seed=25, rub=near(((-116, 0, -4), 20, 0.9))), numerals('147', (-119.5, 0), 6.6, right=(0, -1), up=(1, 0), gap=0.86, seed=9), 0.12, 0.28, 2, 1)
    looks = dict(barrel=barrel_, steel=lock_, brass=brass_, wood=wood_, rod=iron(0.12, 0.50, along=along_x, marks=90, seed=31, rub=near(((1030, 0, -17), (50, 20, 20), 0.8))), iron=iron(0.45, 0.42, marks=20, seed=41, wet=lambda t: 0.4 * t.hollow2 + 0.15),
                 leather=H.leather((0.075, 0.036, 0.018), 0.6), flint=H.flint(), lock_plate=plate_, butt_plate=butt_, thumb_plate=thumb_, pan=sooted(yellow(0.35, 0.45, marks=30, seed=27), [((10, -34, 2), 13, None, 1.0)]),
                 frizzen=sooted(scraped(iron(0.22, 0.58, marks=40, seed=13), lambda t: H.step(0.2, 0.6, -t.n[:, 0]) * H.step(10, 18, t.p[:, 2]), 170, 26, 0.10, (0.12, 0, 1), 0.10, 0.03, (0.62, 0.61, 0.59), 0.0, 3), [((8, -30, 5), 13, None, 0.75)]))
    fine = [q for q in parts if q.startswith(('pin', 'guard_screw', 'butt_screw', 'swivel_front_screw', 'swivel_rear_screw', 'tang_screw'))]
    return dict(parts=parts, looks=looks, grip=(-128.0, -31.0), size=2048, reach=0.035, grime=0.85,
                moving=('cock', 'frizzen', 'top_jaw', 'jaw_screw', 'flint', 'leather', 'tumbler_screw', 'trigger', 'ramrod'), fine=fine,
                density={'lock_plate': 2.0, 'cock': 1.6, 'frizzen': 1.6, 'pan': 1.6, 'top_jaw': 1.4, 'jaw_screw': 1.4, 'tumbler_screw': 1.6, 'frizzen_spring': 1.5, 'flint': 1.4, 'leather': 1.4, 'thumb_plate': 1.7, 'side_plate': 1.2, 'butt_plate': 1.15, 'ramrod': 0.8},
                close=[dict(turn=(12, 0, 10), at=(-10, -25, 6), span=215, tall=0.60, label='Schloss'), dict(turn=(10, 0, 14), at=(-285, -15, -76), span=330, tall=0.50, label='Kolben mit Gestellnummer'),
                       dict(turn=(16, 0, 164), at=(-40, 20, -18), span=300, tall=0.46, label='Gegenseite'), dict(turn=(14, 0, -40), at=(985, 0, -6), span=210, tall=0.46, label='Muendung, Bajonetthalter, Ladestock')])


# ------------------------------------------------------------------ the flare pistol

def plate2(outline, half, r, segs=3):
    """Marmor text of a slab cut to a closed outline (x, z), standing half mm to both sides of the middle, all its rims rounded with r."""
    return f'extrude2d({pts(np.asarray(outline, float))}, {-half}, {half}) | bevel("sharp", {r}, {segs}) | rot(90,0,0)'


def bowed(S, name, P, half, thick, mat='steel', out=(0, -1), per=2.4, n=14, power=4.0):
    """A strap bent along (x, z) points: half width and half thickness as [(share of its length, mm)]. out: a direction that points away from the hand at its middle."""
    c = np.asarray(P, float)
    L = np.r_[0, np.cumsum(np.linalg.norm(np.diff(c, axis=0), axis=1))]
    w = np.linspace(0, L[-1], int(L[-1] / per) + 1)
    c = np.stack([np.interp(w, L, c[:, 0]), np.interp(w, L, c[:, 1])], 1)
    for _ in range(3):
        c[1:-1] = (c[:-2] + 2 * c[1:-1] + c[2:]) / 4
    T = unit(np.gradient(c, axis=0))
    N = np.stack([-T[:, 1], T[:, 0]], 1)
    if N[len(N) // 2] @ np.asarray(out, float) < 0:
        N = -N
    u = w / L[-1]
    strip(S, name, np.stack([c[:, 0], 0 * w, c[:, 1]], 1), np.stack([N[:, 0], 0 * w, N[:, 1]], 1), along(half, u), along(thick, u), n, power, mat)
    return c


def eightsided(x_a, n=64, soft=0.35):
    """Rings about the x axis with eight flats, their corners broken: x_a: [(x, distance of the flats from the axis)]."""
    th = np.arange(n) / n * 2 * math.pi
    e = 1 / np.cos((th + math.pi / 8) % (math.pi / 4) - math.pi / 8)
    return [np.stack([np.full(n, float(x)), np.minimum(a * e, a * 1.0824 - soft) * np.cos(th), np.minimum(a * e, a * 1.0824 - soft) * np.sin(th)], 1) for x, a in x_a]


def flarepistol(preview=None, view='front', keep=None):
    """An officer's signal pistol: a brass barrel of 27 mm bore that breaks open on a hinge, its tongue let into the breech block and held there by a lever on the left, a
    hammer to be cocked with the thumb, walnut cut in checks, a lanyard ring in the butt."""
    S = M.Solids('flarepistol')
    L = 132.0
    # ---- barrel: eight flats over the chamber, a ring, round, a swelling at the mouth
    S.skin('_eight', eightsided(((0.2, 16.1), (0.6, 16.9), (1.5, 17.4), (34, 17.1), (36.0, 16.9), (37.2, 16.4), (37.8, 15.4))))
    out = [(33, 0), (33, 14.6), (38.4, 16.4), (39.4, 17.5), (41.2, 18.0), (43.0, 17.5), (44.0, 16.5), (45.4, 16.2), (70, 15.8), (100, 15.5), (109, 15.6), (110.6, 15.9), (111.6, 16.9), (113.4, 17.4), (115.2, 16.9), (116.2, 16.0), (118.0, 15.9),
           (121, 16.5), (124.5, 17.8), (127.6, 18.6), (130.2, 18.6), (131.6, 18.0), (L, 17.2), (L, 0)]
    turned(S, '_round', out, segs=64)
    S(f'_bore = revolve({pts([(0, -2), (15.8, -2), (15.8, 2.0), (14.3, 2.1), (14.2, 46), (13.5, 49), (13.5, L - 4.5), (13.8, L - 2.2), (14.6, L - 0.6), (15.6, L + 1), (0, L + 1)])}, segs=64) | rot(0,90,0)')
    lump = curve([(23, -10, 'c'), (23, -26.5), (26, -30.2), (33, -32.2), (44, -33.6), (51, -31.6), (55.4, -26.0), (56, -19), (56, -10, 'c')], 5, True)
    S(f'_lump = {plate2(lump, 6.3, 0.8, 2)}')
    tongue = [(9, -4.4), (9, 4.4), (-3.4, 4.4), *[(-8.4 - 6.4 * math.cos(a), 6.4 * math.sin(a)) for a in np.linspace(math.pi - 0.76, 0, 9)[1:]], *[(-8.4 - 6.4 * math.cos(a), -6.4 * math.sin(a)) for a in np.linspace(0, math.pi - 0.76, 9)[1:-1]], (-3.4, -4.4)]
    tongue = np.asarray(tongue, float)
    S(f'_tongue = extrude2d({pts(tongue)}, 12.4, 18.9) | bevel(top_rim, 0.9, 3)')
    S('barrel = _eight | add(_round) | cut(_bore) | add(_lump) | cut(_bore) | add(_tongue | cut(cyl(14.2, 60, segs=64, axis=x))) | cut(cyl(1.1, 26, segs=12, axis=x) | move(2,0,19.2)) | mat("barrel")')
    S(f'sight = {plate2([(120.6, 16.2), (131.0, 16.2), (131.0, 18.6), (128.6, 21.9), (126.2, 22.4), (123.4, 20.4), (120.6, 18.0)], 1.1, 0.45, 2)} | mat("steel")')
    # ---- the frame: a breech block that runs down into the grip, a bar under the barrel to the hinge
    k = Gunstock([(0, -0.3, -7.5, 0, 24.0, 23.4, 17.4, 5.0, 4.2), (1.2, -1.5, -7.5, 0, 25.1, 24.0, 18.3, 5.0, 4.2), (3, -3.3, -7.5, 0, 25.4, 24.0, 18.6, 5.0, 4.2), (14, -14, -7.5, 0, 25.2, 24.0, 18.4, 4.6, 4.2), (22, -21.9, -8.2, 5, 23.2, 24.0, 17.6, 3.9, 3.8),
                  (30, -29.6, -10.0, 14, 18.6, 24.0, 15.8, 3.3, 3.4), (39, -37.7, -13.8, 27, 14.6, 22.2, 13.9, 2.9, 2.9), (48, -44.9, -19.2, 41, 13.8, 19.2, 13.0, 2.6, 2.6), (57, -51.0, -25.8, 52, 14.4, 17.2, 13.0, 2.45, 2.45),
                  (68, -57.4, -34.8, 58, 15.2, 16.4, 13.6, 2.4, 2.4), (82, -64.5, -46.8, 61, 15.4, 16.2, 14.4, 2.4, 2.4), (102, -73.8, -64.5, 63, 15.2, 16.6, 15.0, 2.4, 2.4), (122, -82.7, -82.4, 64, 16.4, 18.0, 15.2, 2.45, 2.4),
                  (138, -89.6, -96.8, 65, 19.6, 20.2, 15.4, 2.5, 2.45), (150, -94.6, -107.7, 65, 21.8, 21.6, 15.2, 2.5, 2.45)], 64, None, 5.0)
    cutx = 51.0
    S.skin('_block', k.rings(np.unique(np.r_[0, 0.35, 0.75, 1.2, np.linspace(3, cutx, 24)])))
    e = np.unique(np.r_[np.linspace(47, 144, 32), 145 + 4.9 * np.sin(np.linspace(0, math.pi / 2, 5))])
    S.skin('_strap', k.rings(e, np.full(len(e), 0.35)))
    S('_strap = _strap | intersect(box(220,6.4,220) | move(-60,0,-60))')
    under = curve([(-14, -26.0, 'c'), (-2, -30.4), (12, -31.6), (30, -33.4), (46, -36.6), (54, -34.8), (59.6, -29.0), (61.0, -21.5), (59.4, -14.0), (55.6, -8.8, 'c'), (-14, -8.8, 'c')], 6, True)
    S(f'_bar = {plate2(under, 15.0, 1.0, 3)}')
    # the block's cheeks run out over the bar in a wave, the hinge has a boss
    wave = curve([(-10, -18.0, 'c'), (-4.5, -23.0), (1.5, -28.4), (9, -30.8), (17, -30.2), (22.4, -26.4), (19.0, -21.6), (11.0, -20.0), (5.6, -15.0), (3.4, -9.0, 'c'), (-10, -7.0, 'c')], 6, True)
    S(f'_wave = {plate2(wave, 17.2, 1.3, 3)}')
    S('_boss = revolve([(0,-16.6),(9.6,-16.6),(10.4,-15.8),(10.4,15.8),(9.6,16.6),(0,16.6)], segs=48) | rot(90,0,0) | move(47,0,-25.4)')
    S.skin('_seat', eightsided(((-0.6, 17.35), (37.9, 17.05)), soft=0.10))
    S('_seat = _seat | add(cyl(18.3, 40, segs=64, axis=x) | move(57.6,0,0)) | add(cyl(16.8, 40, segs=64, axis=x) | move(63.6,0,0))')
    grown = tongue.copy()
    grown[:, 1] *= 1.045
    S(f'frame = _block | add(_strap) | add(_bar) | add(_wave) | add(_boss) | cut(_seat) | cut(box(44,13.0,40) | move(43.2,0,-24)) | cut(extrude2d({pts(grown + [(0, 0)])}, 12.1, 30)) | cut(box(35.6,8.6,60) | move(-32.2,0,17.0)) | cut(box(17,5.0,16) | move(-20,0,-33)) | mat("frame")')
    hinge = (47.0, -25.4)
    for s_, nm in ((-1, 'hinge_right'), (1, 'hinge_left')):
        screw(S, nm, (hinge[0], s_ * 16.5, hinge[1]), 6.6, 1.5, s_, slot=35 if s_ < 0 else -20)
    # ---- hammer, at half cock
    ham = curve([(-20.2, -22.0), (-27, -24.6), (-34.0, -21.6), (-36.0, -14.0), (-33.6, -6.0), (-32.4, 1.0), (-34.8, 8.6), (-41.0, 13.8), (-49.0, 16.0), (-54.4, 19.2), (-55.8, 22.2), (-52.6, 22.4), (-45.4, 20.6), (-36.6, 20.2), (-28.6, 17.8), (-23.4, 13.6, 'c'), (-17.6, 11.4, 'c'),
                 (-17.0, 3.6, 'c'), (-22.6, 1.6, 'c'), (-22.0, -5.0), (-18.6, -13.0)], 6, True)
    a = math.radians(19)
    piv = np.array([-27.0, -14.0])
    turn = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    ham = (ham - piv) @ turn.T + piv
    pad = curve([(-37.0, 13.6), (-46.0, 16.6), (-54.0, 19.0), (-57.4, 22.0), (-55.6, 24.0), (-51.0, 23.4), (-44.0, 21.6), (-37.0, 20.8)], 5, True)
    pad = (pad - piv) @ turn.T + piv
    S(f'hammer = {plate2(ham, 3.9, 0.9, 3)} | add({plate2(pad, 5.6, 1.1, 3)}) | mat("steel")')
    for s_, nm in ((-1, 'pivot_right'), (1, 'pivot_left')):
        y = float(k.point(np.array([26.0]), np.array([0.0 if s_ > 0 else math.pi]))[0, 1])
        S(f'{nm}_ring = revolve([(0,-3),(6.2,-3),(6.2,0.3),(5.7,0.85),(4.9,0.9),(4.7,0.2),(0,0.2)], segs=40) | rot({-90 * s_},0,0) | move(-26.2,{y - s_ * 0.35:.3f},-9.6) | mat("frame")')
        screw(S, nm, (-26.2, y - s_ * 0.1, -9.6), 4.4, 1.2, s_, slot=70 if s_ < 0 else 15)
    tr = np.concatenate([curve([(-14.6, -29, 'c'), (-17.2, -37), (-19.6, -45.0), (-18.6, -52.0), (-14.8, -57.0)], 5), curve([(-16.8, -58.6), (-22.2, -54.0), (-25.4, -46.0), (-24.6, -37.0), (-23.4, -29, 'c')], 5)])
    S(f'trigger = {plate2(tr, 3.3, 1.2, 3)} | mat("steel")')
    # ---- guard
    f1 = k.under(np.array([97.0, 104, 111, 118]), 1.0)[0][:, [0, 2]]
    path = np.concatenate([[(30.0, -34.6), (22, -33.8), (13.0, -33.3)], curve([(8.5, -34.4), (4.6, -40.0), (0.4, -49.6), (-8.0, -59.0), (-22.0, -64.6), (-37.0, -65.4), (-48.0, -65.2), (-54.0, -67.4), *map(tuple, f1)], 6)])
    bowed(S, 'guard', path, [(0, 0.8), (.03, 3.2), (.07, 4.8), (.13, 3.8), (.17, 3.0), (.3, 4.4), (.5, 6.6), (.72, 4.6), (.82, 3.6), (.90, 4.4), (.96, 3.4), (1, 0.8)], [(0, 0.8), (.08, 1.3), (.2, 1.6), (.5, 1.35), (.8, 1.6), (1, 0.8)], 'frame')
    # ---- walnut on both sides of the strap
    ends = k.span[1]
    s = np.unique(np.r_[np.linspace(cutx - 1.0, 144, 40), 145 + 4.9 * np.sin(np.linspace(0, math.pi / 2, 5))])
    S.skin('_wood', k.rings(s, np.full(len(s), -0.15)))
    for s_, nm in ((-1, 'grip_right'), (1, 'grip_left')):
        S(f'{nm} = _wood | intersect(box(220,30,220) | move(-60,{s_ * 18.1},-60)) | mat("wood")')
        c, U, *_r, w, _pu, _pd = k.at(np.array([101.0]))
        S(f'{nm[5:]}_plate = revolve([(0,-2),(5.4,-2),(5.4,0.25),(5.0,0.7),(3.6,0.85),(3.6,0.4),(0,0.4)], segs=32) | rot({-90 * s_},0,0) | move({c[0][0]:.3f},{s_ * (float(w[0]) - 0.35):.3f},{c[0][2]:.3f}) | mat("frame")')
        screw(S, f'{nm[5:]}_screw', (c[0][0], s_ * (float(w[0]) - 0.1), c[0][2]), 3.3, 1.1, s_, slot=50 if s_ < 0 else -35)
    butt_cap(S, 'cap', k, 141.0, 0.6, 1.8, -1.4, mat='frame', soft=0.9)
    C, U, *_ = k.at(np.array([ends]))
    d = unit(np.array([-math.cos(math.radians(65)), 0, -math.sin(math.radians(65))]))
    hanging_ring(S, 'lanyard', C[0] + d * 0.8, d, 9.5, 1.7, 6.0, 3.6, 'steel')
    # ---- the lever that lets the barrel go
    lever = curve([(-2.0, -10.0), (-4.6, -4.8), (-10.0, -3.4), (-15.6, -2.6), (-20.4, 1.0), (-23.6, 7.6), (-30.6, 11.4), (-37.4, 7.4), (-37.8, 0.0), (-32.0, -4.0), (-24.4, -4.4), (-18.6, -8.6), (-14.2, -15.0), (-8.4, -16.6), (-3.2, -14.4)], 6, True)
    slab(S, 'lever', lever, 18.2, 20.8, (0.3, 1.0), 1.2, 3, mat='steel', side=1)
    screw(S, 'lever_screw', (-8.4, 20.7, -10.0), 4.2, 1.3, 1, slot=-40)
    S('lever_knob = revolve([(0,-1),(5.3,-1),(5.3,0.4),(5.9,1.0),(5.9,3.6),(5.2,4.4),(3.6,4.8),(0,4.9)], segs=48) | cut(cyl(0.62, 12, segs=10) | move(6.15,0,0) | radial(18)) | rot(-90,0,0) | move(-30.6,20.5,3.6) | mat("steel")')
    return S.build(preview=preview, view=view, keep=keep), dict(stock=k, L=L, hinge=hinge, lever=lever, hammer=ham, pad=pad, bar=under)


# ------------------------------------------------------------------ the revolver

def revolver(preview=None, view='front', keep=None):
    """A six-shot of the eighties, its hammer drawn back with the thumb for every shot: a solid frame, a fluted cylinder with six real chambers, a gate on the right to load
    them one by one, a rod beside the barrel to push the cases out, a rifled bore, horn on both sides of the grip."""
    S = M.Solids('revolver')
    cz, L = -12.4, 186.0                                                        # the cylinder's axis; the muzzle
    # ---- barrel: eight flats to the end of the rod's tube, then round
    S.skin('_flats', eightsided(((56.0, 9.9), (57.4, 10.2), (100, 9.7), (103.4, 9.6), (104.6, 9.1), (105.0, 8.2)), 64, 0.30))
    turned(S, '_round', [(40.9, 0), (40.9, 7.2), (41.4, 7.7), (60, 7.8), (60, 7.0), (102, 7.0), (102, 8.8), (105.6, 9.2), (106.6, 10.3), (108.2, 10.8), (109.8, 10.3), (110.8, 9.3), (113, 9.1), (150, 8.7), (171, 8.5), (172.6, 8.8), (173.6, 9.7), (175.4, 10.1),
                         (177.2, 9.7), (178.2, 9.0), (182.6, 9.0), (185.0, 8.8), (L, 7.9), (L, 0)], segs=64)
    t = np.arange(72) / 72 * 2 * math.pi
    def bore(x):                                                                # six grooves that turn once in half a metre
        x_ = np.clip(x, 44, L - 1.6)
        q = 5.55 + 0.42 * ease(-0.25, 0.25, np.sin(6 * t + 2 * math.pi * 6 * x_ / 500)) * (x > 43) * (x < L - 1.2)
        q = q + (1.0 if x < 41 else 0.0) + (0.5 if x > L - 1.2 else 0.0) + (1.6 if x > L else 0.0)
        return np.stack([np.full(72, float(x)), q * np.cos(t), q * np.sin(t)], 1)
    S.skin('_bore', [bore(x) for x in (39, 40.9, 42.8, 44, *np.linspace(50, L - 2.2, 26), L - 1.5, L - 1.1, L - 0.4, L + 0.6)])
    S('barrel = _flats | add(_round) | cut(_bore) | mat("barrel")')
    S(f'sight = {plate2([(170.4, 8.6), (180.6, 8.6), (180.6, 11.0), (178.8, 14.6), (176.6, 15.8), (173.8, 13.8), (170.4, 11.6)], 1.0, 0.4, 2)} | mat("sight")')
    # ---- frame: one forging, with a window for the cylinder
    out = curve([(57.0, 9.6), (54.2, 13.4), (47, 14.9), (20, 15.4), (2, 15.3), (-6.6, 14.6), (-12.4, 12.0), (-16.4, 6.4), (-21.0, -0.4), (-27.4, -6.4), (-35.4, -10.4), (-44, -13.2), (-50.6, -16.8), (-52.6, -21.4), (-49.8, -26.6), (-47.8, -35), (-49.6, -48), (-55.0, -64),
                 (-62.0, -81), (-68.0, -96), (-70.8, -105.6), (-69.2, -111.4), (-62.0, -114.0), (-50.0, -113.2), (-42.0, -109.8), (-39.4, -103.6), (-39.2, -92), (-36.8, -77), (-31.8, -62), (-26.4, -50.6), (-21.4, -43.2), (-14.6, -39.8), (-4, -39.0), (16, -39.2), (36, -38.8),
                 (47, -36.8), (54.2, -32.0), (57.4, -25), (58.2, -14), (58.2, 0)], 5, True)
    win = curve([(-0.2, 7.6), (0.9, 9.0), (3, 9.2), (38, 9.2), (40.2, 9.0), (41.0, 7.6), (41.0, -32.0), (40.2, -33.6), (38, -33.9), (3, -33.9), (0.9, -33.6), (-0.2, -32.0)], 2, True)
    S(f'_frame = extrude2d({pts(out)}, -7.6, 7.6, holes=[{pts(win[::-1])}]) | bevel("sharp", 1.2, 3) | rot(90,0,0)')
    turned(S, '_boss', [(41.1, 0), (41.1, 11.8), (42.2, 12.8), (55.0, 12.8), (57.2, 11.8), (57.2, 0)], segs=56)
    turned(S, '_pinboss', [(41.1, 0), (41.1, 7.8), (42.0, 8.6), (55.6, 8.6), (57.8, 7.4), (57.8, 0)], at=(0, 0, cz), segs=48)
    dome = [(-0.15, 0), (-0.15, 20.5), (-0.8, 21.3), (-3.2, 21.8), (-7.0, 21.1), (-12.0, 18.6), (-17.0, 14.4), (-21.6, 8.8), (-24.2, 3.0), (-24.4, 0)]
    turned(S, '_dome', dome, at=(0, 0, cz), segs=80)
    gz, gy = cz + 6.2, -10.74
    S(f'_zone = cyl(8.3, 40, segs=48, axis=x) | move(-15,{gy - 2.0},{gz}) | add(box(40,16,16.6) | move(-15,{gy - 10.0},{gz}))')
    S(f'_zone_in = cyl(8.12, 40, segs=48, axis=x) | move(-15,{gy - 2.0},{gz}) | add(box(40,16,16.24) | move(-15,{gy - 10.0},{gz}))')
    S('_shield = _dome | cut(_zone)')
    S(f'frame = _frame | add(_boss) | add(_pinboss) | add(_shield) | cut(_bore) | cut(cyl(7.75, 30, segs=48, axis=x) | move(55.6,0,0)) | cut(cyl(3.25, 40, segs=32, axis=x) | move(50,0,{cz})) | cut(cyl(3.1, 40, segs=24, axis=x) | move(50,{gy},{gz}))'
      ' | cut(box(40,7.6,60) | move(-34.4,0,17.6)) | cut(box(13,5.0,14) | move(-3.5,0,-38.6)) | cut(cyl(1.05, 70, segs=14, axis=x) | move(20,0,15.6)) | mat("frame")')
    S(f'gate = _dome | intersect(_zone_in) | cut(box(60,60,60) | move(0,{-7.6 + 30},0)) | mat("frame")')
    S(f'gate_ear = sphere(1) | scale(4.4,2.3,3.0) | move(-8.2,-21.6,{gz + 3.0}) | mat("frame")')
    # ---- cylinder, its pin, the cartridges in it
    S(f'cylinder = revolve({pts([(0, 0.35), (19.3, 0.35), (20.2, 0.9), (20.6, 2.0), (20.5, 37.2), (19.8, 39.2), (18.2, 40.3), (0, 40.3)])}, segs=96) | rot(0,90,0) | cut(cyl(5.75, 60, segs=36, axis=x) | move(20,0,12.4) | radial(6, axis=x)) | cut(cyl(6.9, 3.4, segs=36, axis=x) | move(0.35,0,12.4) | radial(6, axis=x))'
      f' | cut(cyl(5.4, 34, segs=32, axis=x) | add(sphere(5.4, segs=32) | move(-17,0,0)) | move(33.6,0,22.7) | rot(30,0,0) | radial(6, axis=x)) | cut(box(4.4,3.4,3.0) | bevel("vertical", 0.6, 2) | move(7.2,0,20.9) | rot(13,0,0) | radial(6, axis=x))'
      f' | cut(box(3.4,3.0,1.1) | rot(14,0,0) | move(7.2,2.6,20.9) | rot(13,0,0) | radial(6, axis=x)) | move(0,0,{cz}) | mat("cylinder")')
    S(f'rims = revolve([(0,-0.2),(3.0,-0.2),(3.2,0),(6.2,0),(6.6,0.35),(6.6,1.3),(0,1.3)], segs=28) | rot(0,90,0) | move(0.75,0,12.4) | radial(6, axis=x) | move(0,0,{cz}) | mat("brass")')
    S(f'bullets = revolve([(0,20),(5.6,20),(5.6,29),(5.1,31.6),(3.8,33.8),(2.4,34.7),(0,34.9)], segs=28) | rot(0,90,0) | move(0,0,12.4) | radial(6, axis=x) | move(0,0,{cz}) | mat("lead")')
    S(f'pin = revolve([(0,40),(3.05,40),(3.05,60.4),(4.5,60.9),(4.9,61.6),(4.9,68.6),(4.3,69.6),(2.6,70.2),(0,70.4)], segs=40) | cut(cyl(0.45, 12, segs=8) | move(5.05,0,65.2) | radial(20)) | rot(0,90,0) | move(0,0,{cz}) | mat("steel")')
    # ---- the rod that pushes the cases out, in its tube beside the barrel
    out_ = unit(np.array([0, gy, gz]))
    turned(S, '_tube', [(56.6, 0), (56.6, 4.3), (112, 4.1), (116.4, 3.4), (119.4, 2.2), (121.0, 0.9), (121.2, 0)], at=(0, gy, gz), segs=36)
    a = math.degrees(math.atan2(-out_[1], out_[2]))
    S(f'ejector = _tube | cut(cyl(2.6, 58, segs=24, axis=x) | move(82,{gy},{gz})) | cut(box(44,2.0,12) | move(0,0,6) | rot({a:.3f},0,0) | move(88,{gy},{gz})) | mat("barrel")')
    S(f'rod = cyl(2.35, 50, segs=20, axis=x) | move(84,{gy},{gz}) | mat("steel")')
    S(f'rod_knob = revolve([(0,1.4),(1.0,1.4),(1.0,4.6),(4.6,4.8),(5.5,5.5),(5.6,6.6),(4.9,7.4),(2.6,7.0),(0,6.7)], segs=36) | scale(1,0.80,1) | rot({a:.3f},0,0) | move(104,{gy},{gz}) | mat("steel")')
    S(f'tube_screw = revolve([(0,-2),(2.4,-2),(2.4,0.1),(1.9,0.6),(0,0.8)], segs=24) | cut(box(8,0.7,1.0) | rot(0,0,40) | move(0,0,0.9)) | rot({a:.3f},0,0) | move(114.0,{gy + out_[1] * 3.6:.3f},{gz + out_[2] * 3.6:.3f}) | mat("steel")')
    # ---- hammer, trigger, guard
    ham = curve([(-13.6, -25.0), (-19, -27.0), (-25.2, -23.0), (-26.0, -14.0), (-24.4, -5.0), (-25.2, 2.4), (-29.8, 7.6), (-36.6, 10.0), (-43.6, 13.2), (-47.0, 17.0), (-44.6, 19.0), (-37.4, 17.0), (-30.0, 16.0), (-22.2, 13.8), (-15.8, 10.6, 'c'), (-13.0, 8.4, 'c'), (-12.4, 0.4, 'c'), (-15.2, -2.2, 'c'),
                 (-14.0, -10), (-12.4, -18)], 5, True)
    spur = curve([(-33.0, 9.6), (-41.4, 12.8), (-47.4, 16.0), (-48.6, 18.4), (-46.6, 20.0), (-42.0, 19.2), (-37.0, 17.8), (-33.0, 17.4)], 4, True)
    S(f'hammer = {plate2(ham, 3.45, 0.7, 3)} | add({plate2(spur, 5.3, 1.0, 3)}) | mat("steel")')
    tr = np.concatenate([curve([(1.6, -35, 'c'), (-0.6, -42), (-3.4, -48.4), (-4.0, -54.0), (-1.2, -59.0)], 5), curve([(-3.0, -60.4), (-8.0, -56.2), (-10.0, -49.4), (-9.0, -42.0), (-7.6, -35, 'c')], 5)])
    S(f'trigger = {plate2(tr, 2.3, 0.9, 3)} | mat("steel")')
    path = np.concatenate([[(46.0, -38.2), (39.0, -39.8), (33.6, -40.1), (29.6, -40.5)], curve([(26.4, -42.2), (23.4, -48.4), (17.0, -57.0), (7.0, -62.6), (-5.0, -63.6), (-15.0, -59.8), (-22.4, -52.8), (-29.0, -44.6)], 6)])
    bowed(S, 'guard', path, [(0, 0.8), (.05, 4.4), (.11, 5.8), (.19, 4.8), (.38, 4.0), (.62, 4.6), (.82, 4.2), (.93, 5.4), (1, 5.8)], [(0, 0.7), (.10, 1.5), (.2, 1.7), (.5, 1.5), (.8, 1.7), (1, 2.2)], 'frame', per=2.0)
    # ---- horn on both sides
    lv = np.array([-16.9, -17.6, -19.0, -21.5, -26, -35, -48, -64, -81, -96, -104, -108.4, -110.8, -112.0])             # slices from its top to its toe
    fx = np.array([-37.0, -33.6, -30.4, -27.8, -25.9, -25.2, -27.0, -33.8, -39.4, -41.0, -41.2, -43.2, -47.0, -52.5])
    bx = np.array([-39.6, -43.2, -46.8, -49.6, -49.6, -46.9, -48.8, -54.2, -61.2, -67.2, -69.8, -69.4, -66.0, -60.0])
    wd = np.array([6.2, 8.6, 11.0, 13.0, 14.4, 14.6, 13.6, 13.4, 14.2, 15.0, 14.8, 13.0, 10.4, 7.6])
    k = Gunstock([(-z, (a + b) / 2, z, 90, (a - b) / 2, (a - b) / 2, w, 2.7, 2.7) for z, a, b, w in zip(lv, fx, bx, wd)], 56)
    S.skin('_horn', k.rings(np.unique(np.r_[-lv, np.linspace(26, 104, 26)]))[::-1])
    for s_, nm in ((-1, 'grip_right'), (1, 'grip_left')):
        S(f'{nm} = _horn | intersect(box(140,20,140) | move(-50,{s_ * 17.45},-60)) | mat("horn")')
        y = float(k.point(np.array([73.0]), np.array([0.0]))[0, 1])
        S(f'{nm[5:]}_plate = revolve([(0,-3),(4.6,-3),(4.6,0.3),(4.2,0.7),(3.0,0.8),(3.0,0.35),(0,0.35)], segs=30) | rot({-90 * s_},0,0) | move(-47.6,{s_ * (y - 0.45):.3f},-73.0) | mat("steel")')
        screw(S, f'{nm[5:]}_screw', (-47.6, s_ * (y - 0.15), -73.0), 2.8, 0.9, s_, slot=40 if s_ < 0 else -25)
    for i, (x, z, q, s_) in enumerate(((-29.0, -12.6, 3.0, -1), (-29.0, -12.6, 3.0, 1), (3.4, -36.4, 2.3, -1), (3.4, -36.4, 2.3, 1), (22.0, -36.6, 2.3, -1), (49.4, -29.2, 2.5, -1))):
        screw(S, f'screw{i}', (x, s_ * 7.55, z), q, 0.9, s_, slot=25 + 50 * i)
    d = unit(np.array([-0.12, 0, -1.0]))
    hanging_ring(S, 'lanyard', np.array([-56.6, 0, -113.7]), d, 8.0, 1.5, 0.0, 3.2, 'steel')
    return S.build(preview=preview, view=view, keep=keep), dict(L=L, cz=cz, out=out, grip=k, hammer=ham)


# ------------------------------------------------------------------ recipes

def chequered(painter, outline, pitch=1.2, lean=31.0, turn=0.0, deep=0.17, worn=None, axis=1):
    """Checks cut into wood or horn inside a closed outline (in the two coordinates other than `axis`), on whichever side faces along that axis: two sets of grooves that
    cross at twice `lean` degrees about the direction `turn`, a border line round them. worn: 0..1 where hands have rubbed the points flat."""
    from scipy.spatial import cKDTree
    keep = [i for i in range(3) if i != axis]
    o = np.asarray(outline, float)
    tree = cKDTree(np.concatenate([a + (b - a) * np.linspace(0, 1, max(2, int(np.linalg.norm(b - a) / 0.2)), endpoint=False)[:, None] for a, b in zip(o, np.roll(o, -1, 0))]))
    def f(t):
        c, r, m, h, *more = painter(t)
        q = t.p[:, keep]
        d, _ = tree.query(q, distance_upper_bound=3.0, workers=-1)
        d = np.where(np.isfinite(d), d, 3.0) * np.where(_within(o, q), 1, -1)
        g = lambda a: np.abs((q @ (-math.sin(math.radians(a)), math.cos(math.radians(a))) / pitch) % 1.0 - 0.5) * 2         # 0 in a groove, 1 half way to the next
        v = np.minimum(g(turn + lean), g(turn - lean))
        w = np.zeros(len(t), np.float32) if worn is None else np.clip(worn(t), 0, 1)
        side = H.step(0.35, 0.6, np.abs(t.n[:, axis]))
        on, rim = side * H.step(0.1, 0.45, d), side * np.exp(-(d / 0.42) ** 2)
        cut = on * (1 - H.step(0.0, 0.85, v))
        c = H.lerp(c, (0.016, 0.010, 0.007), np.clip(0.80 * on * (1 - H.step(0.0, 0.55, v)) + 0.7 * rim, 0, 0.9))
        c = c * (1 + 0.28 * on * H.step(0.6, 1.0, v) * (0.4 + 0.6 * w))[:, None]
        return (c, r + 0.16 * cut - 0.14 * w * on * H.step(0.5, 0.9, v), m, h - deep * (cut * (1 - 0.45 * w) + 0.35 * on * w + 0.9 * rim), *more)
    return f


def anchor(at, size, lean=0.0):
    """The imperial navy's mark as strokes for hard.engraved(): an anchor, `size` mm tall."""
    c, q = math.cos(math.radians(lean)), math.sin(math.radians(lean))
    ring = [(0.10 * math.cos(a), 0.88 + 0.10 * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 13)]
    ln = [ring, [(0, 0.78), (0, 0.02)], [(-0.22, 0.64), (0.22, 0.64)], [(0.36 * math.sin(a), 0.36 - 0.36 * math.cos(a)) for a in np.linspace(-1.25, 1.25, 15)],
          [(-0.44, 0.22), (-0.34, 0.25), (-0.25, 0.17)], [(0.44, 0.22), (0.34, 0.25), (0.25, 0.17)]]
    return [(np.asarray(p, float) - (0, 0.5)) * size @ np.array([[c, q], [-q, c]]) + np.asarray(at, float) for p in ln]


def recipe_flarepistol():
    """Carried at a lieutenant's belt every day and fired at night: brass gone brown but for the high places, a white and black burnt mouth, checks worn smooth under the palm."""
    parts, at = flarepistol()
    k, L = at['stock'], at['L']
    along_x = (1, 0, 0)
    barrel_ = yellow(0.62, 0.44, along=along_x, marks=90, seed=3, grain=0.012, wave=0.03, bloom=0.5, wet=lambda t: 0.45 * t.noise(24, 3, 50) * H.step(0.2, -0.8, t.n[:, 2]),
                     rub=near(((78, 0, 14), (34, 20, 12), 0.8), ((20, -14, 6), (16, 9, 9), 0.5)))
    flat = [np.array([(3.4, z), (32.4, z)]) for z in (-6.0, 6.0)] + [np.array([(3.4, -6.0), (3.4, 6.0)]), np.array([(32.4, -6.0), (32.4, 6.0)])]
    barrel_ = H.engraved(H.engraved(barrel_, flat, 0.10, 0.30, 1, -1), flat, 0.10, 0.30, 1, 1)
    barrel_ = H.engraved(barrel_, anchor((18.0, 0.0), 9.6), 0.13, 0.42, 1, -1)
    barrel_ = sooted(barrel_, [((L - 2, 0, 0), 27, ((-1, 0, 0.25), 1.35), 0.95), ((L, 0, 0), 15, None, 1.0), ((0.5, 0, 0), 17, None, 0.35)], ash=(0.42, 0.41, 0.385))
    border = [inset(np.asarray(at['bar']), 2.2)]
    frame_ = gunmetal(0.42, 0.50, marks=110, seed=5, wave=0.04, bloom=0.4, wet=lambda t: 0.35 * t.noise(18, 3, 51), rub=near(((-24, 0, 2), (22, 22, 18), 0.6), ((46, 0, -25), (15, 20, 12), 0.6)))
    frame_ = H.engraved(H.engraved(frame_, border, 0.10, 0.30, 1, -1), border, 0.10, 0.30, 1, 1)
    frame_ = H.engraved(frame_, numerals('31', (30.6, -23.4), 6.6, seed=7), 0.13, 0.42, 1, -1)
    turnings = [scroll((-9.5, -20.5), 6.8, 0.2, -1), scroll((-12.0, 6.6), 7.4, 2.5, 1)]
    frame_ = H.engraved(frame_, [ln for q in turnings for ln in q], 0.10, 0.32, 1, -1)
    frame_ = sooted(frame_, [((0, 0, 6), 24, ((-1, 0, 0.4), 1.3), 0.45)])
    s = np.linspace(58, 134, 40)
    C, U, hu, hd, *_ = k.at(s)
    f = along([(0, 0.0), (.10, 0.52), (.2, 0.66), (.8, 0.70), (.90, 0.56), (1, 0.0)], np.linspace(0, 1, 40))
    panel = np.concatenate([C + U * (hu * f)[:, None], (C - U * (hd * f)[:, None])[::-1][1:-1]])[:, [0, 2]]
    turn = math.degrees(math.atan2(C[-1, 2] - C[0, 2], C[-1, 0] - C[0, 0]))
    palm = near(((-78, 14, -58), (18, 14, 28), 0.95), ((-62, -14, -50), (15, 12, 24), 0.8))
    w = timber(light=(0.150, 0.072, 0.034), dark=(0.040, 0.019, 0.010), along=(-0.42, 0, -0.91), heart=(60, 90, -60), ring=4.2, seed=3, oil=0.8, bruises=0.4)
    w = handled(chequered(w, panel, 1.25, 30, turn, 0.18, palm), palm, 0.72, 0.34)
    steel_ = iron(0.42, 0.44, marks=50, seed=11, wet=lambda t: 0.3 * t.noise(14, 3, 52) + 0.4 * t.hollow2)
    pad = lambda t: (np.abs(t.p[:, 1]) < 5.2) * H.step(-37, -39.5, t.p[:, 0]) * H.step(0.2, 0.6, t.n[:, 2])
    ham = sooted(steel_, [((-16, 0, 6), 10, None, 0.7)])
    def hammer_(t):                                                             # fine checks where the thumb draws it back
        c, r, m, h = ham(t)
        g = lambda a: np.abs(((t.p[:, 0] * math.cos(a) + t.p[:, 1] * math.sin(a)) / 1.0) % 1.0 - 0.5) * 2
        q = pad(t) * (1 - H.step(0.05, 0.8, np.minimum(g(0.75), g(-0.75))))
        return H.lerp(c, (0.030, 0.026, 0.022), 0.6 * q), r + 0.12 * q, m, h - 0.17 * q
    looks = dict(barrel=barrel_, frame=frame_, steel=steel_, wood=w, hammer=hammer_, cap=dented(scraped(gunmetal(0.45, 0.42, marks=60, seed=8), lambda t: H.step(-104, -112, t.p[:, 2]), 160, 9, 0.12, (1, 0.4, 0), 0.8, 0.05, (0.72, 0.46, 0.24), 0.2, 4), 8, 4.0, 0.14, 3))
    return dict(parts=parts, looks=looks, grip=(-70.5, -58.5), size=2048, reach=0.025, grime=0.95, moving=('barrel', 'sight', 'hammer', 'trigger', 'lanyard', 'lever', 'lever_knob', 'lever_screw'),
                fine=[q for q in parts if q.endswith(('_screw', '_plate')) or q.startswith('pivot')], density={'hammer': 1.2, 'lever_knob': 1.2, 'cap': 0.9, 'lanyard': 0.8, 'lanyard_eye': 0.8},
                close=[dict(turn=(14, 0, 16), at=(-6, -14, -8), span=120, tall=0.62, label='Verschluss, Regimentsnummer, Anker'), dict(turn=(16, 0, 160), at=(-10, 14, -8), span=120, tall=0.62, label='Entriegelungshebel'),
                       dict(turn=(12, 0, -46), at=(100, 0, 0), span=130, tall=0.62, label='ausgebrannte Muendung'), dict(turn=(6, 0, 10), at=(-72, -14, -62), span=130, tall=0.72, label='Fischhaut, Daumenrast')])


def recipe_blunderbuss():
    """Lashed under a gunwale for years: salt in the brass, green where the cord held it damp, rust on the lock, the stock scoured pale and knocked about, black at bell and pan."""
    parts, at = blunderbuss()
    k, L, rod = at['stock'], at['L'], at['rod']
    along_x = (1, 0, 0)
    vent, pan = (9.0, -17.5, 3.6), (9.0, -34.0, 2.6)
    rail = lambda t: np.exp(-((t.p[:, 2] - 1.5) / 3.4) ** 2) * (t.p[:, 0] > 0) * (t.p[:, 0] < 288)             # salt water stands along the edge of the wood
    under = lambda t: H.step(0.2, -0.7, t.n[:, 2]) * H.step(120, 300, t.p[:, 0])
    ring = lambda x, w: lambda t: np.exp(-((t.p[:, 0] - x) / w) ** 2)
    damp = lambda t: np.maximum.reduce([0.95 * rail(t) * H.step(0.3, 0.6, t.noise(26, 3, 50, (along_x, 3))), 0.55 * under(t) * t.noise(34, 3, 51), 0.8 * ring(132, 7)(t) * H.step(0.3, 0.6, t.noise(9, 3, 52)),
                                        0.75 * ring(L - 9, 4)(t)])
    barrel_ = yellow(0.80, 0.34, along=along_x, marks=150, seed=3, wet=damp, bloom=0.9, grain=0.020, wave=0.05, rub=near(((235, 0, 14), (95, 34, 20), 0.85), ((350, 0, 20), (40, 40, 20), 0.6)))
    barrel_ = dented(barrel_, 26, 5.0, 0.16, seed=4)
    leaves = [curve([(16 + 7 * i, 0, 'c'), (21 + 7 * i, 3.2 * s_), (27 + 7 * i, 3.6 * s_), (31 + 7 * i, 1.2 * s_)], 6) for i in range(9) for s_ in (-1, 1)] + [np.array([(12.0, 0.0), (86.0, 0.0)]), *(curve([(92, 0), (96, 3.4 * s_), (101, 0)], 5) for s_ in (-1, 1))]
    barrel_ = H.engraved(barrel_, leaves, 0.16, 0.36, 2, 1)                     # a laurel along the top flat, half rubbed away
    barrel_ = sooted(barrel_, [(vent, 17, ((0.3, -0.2, 1), 1.5), 1.0), ((L - 22, 0, 0), 30, None, 0.80)])
    lock_ = iron(0.48, 0.30, marks=60, seed=11, wet=near((pan, (24, 22, 16), 0.9), ((-70, -24, -14), (30, 9, 10), 0.7), ((-30, -26, -14), (18, 9, 16), 0.5)))
    lock_ = sooted(lock_, [((11, -31, 2), 18, ((0.2, 0, 1), 1.7), 0.95)])
    plate_ = H.engraved(iron(0.48, 0.30, marks=70, seed=12, wet=near((pan, (26, 20, 17), 0.9), ((-72, -24, -18), (30, 8, 10), 0.7), ((40, -24, -14), (12, 8, 10), 0.6))), [inset(at['plate'], 3.6)], 0.14, 0.40)
    plate_ = sooted(plate_, [((10, -25, -3), 17, ((0.4, 0, -1), 1.4), 0.9)])
    snake = yellow(0.62, 0.42, marks=70, seed=22, wet=near(((-90, 24, -20), (20, 9, 10), 0.8), ((55, 24, -8), (12, 9, 9), 0.6)), bloom=0.7, rub=near(((-10, 25, -9), (45, 9, 12), 0.7)))
    snake = H.engraved(snake, _serpent()[1], 0.30, 0.50, 1, 1)
    brass_ = yellow(0.80, 0.36, marks=70, seed=21, wet=lambda t: 0.35 * t.noise(20, 3, 53), bloom=0.7)
    w = timber(light=(0.215, 0.122, 0.064), dark=(0.060, 0.030, 0.016), heart=(0, 150, -84), seed=5, oil=0.35, bruises=1.0, pore=0.9)
    w = weathered(w, lambda t: 0.75 * H.step(0.35, 0.75, t.noise(60, 3, 54, (along_x, 2.5))) + 0.35 * t.ridge2)
    w = handled(w, near(((-128, 0, -30), (44, 40, 34), 0.95), ((190, 0, -14), (80, 40, 26), 0.75), ((-245, 0, -40), (70, 40, 26), 0.45)))
    crack = curve([(-172, -39), (-152, -33.6), (-134, -31.4), (-116, -23.0), (-98, -20.4), (-80, -12.4), (-66, -11.4)], 6)
    crack = crack + np.random.default_rng(6).normal(0, 0.35, crack.shape)
    w = H.engraved(H.engraved(w, [crack], 0.9, 0.42, 1, -1), [crack * (1, 1) + (2, 1.5)], 0.7, 0.36, 1, 1)     # why the wrist is whipped
    tally = [np.array([(-306 + 6.2 * i, -101 + 1.2 * (i % 2)), (-304.6 + 6.2 * i, -85.4 - 0.8 * (i % 3))]) for i in range(4)] + [np.array([(-309.5, -90.5), (-282.6, -96.0)])] + [np.array([(-272 + 6.4 * i, -98.6), (-270.8 + 6.4 * i, -83.4)]) for i in range(2)]
    w = H.engraved(w, tally, 0.75, 0.85, 1, -1)                                 # seven strokes, cut with a knife
    w = sooted(w, [((9, -20, 6), 14, ((-0.5, 0, 1), 1.6), 0.8)])
    w = scraped(w, lambda t: H.step(-104, -140, t.p[:, 2]) + 0.8 * H.step(-300, -352, t.p[:, 0]) + 0.35, 170, 17, 0.26, None, 1.0, 0.22, None, 0.7, 1)
    heel = scraped(yellow(0.80, 0.32, marks=90, seed=23, wet=near(((-360, 0, -130), (20, 34, 26), 0.8)), bloom=0.8), lambda t: 0.45 + 0.55 * H.step(-96, -140, t.p[:, 2]), 260, 18, 0.17, (0, 0.3, 1), 0.7, 0.07, (0.80, 0.56, 0.23), 0.3, 2)
    looks = dict(barrel=barrel_, steel=lock_, brass=brass_, wood=w, side_plate=snake, butt_plate=dented(heel, 14, 6.0, 0.22, seed=9), lock_plate=plate_,
                 rod=iron(0.40, 0.36, along=along_x, marks=70, seed=31, wet=lambda t: 0.6 * H.step(0.45, 0.7, t.noise(20, 3, 55, (along_x, 3)))), iron=iron(0.62, 0.30, marks=20, seed=41, wet=lambda t: 0.5 * t.hollow2 + 0.4),
                 cord=wound(at['cord'], 1.25), leather=H.leather((0.070, 0.034, 0.018), 0.7), flint=H.flint(),
                 pan=sooted(iron(0.5, 0.3, marks=30, seed=27), [((9, -35, 2), 14, None, 1.0)]),
                 frizzen=sooted(scraped(iron(0.42, 0.42, marks=40, seed=13, wet=near(((26, -30, 34), (12, 14, 12), 0.6))), lambda t: H.step(0.2, 0.6, -t.n[:, 0]) * H.step(10, 18, t.p[:, 2]), 170, 26, 0.10, (0.12, 0, 1), 0.10, 0.03, (0.60, 0.59, 0.57), 0.0, 3), [((8, -31, 5), 14, None, 0.85)]))
    fine = [q for q in parts if q.startswith(('pin', 'guard_screw', 'butt_screw', 'tang_screw', 'side_nail'))]
    return dict(parts=parts, looks=looks, grip=(-128.0, -29.0), size=2048, reach=0.035, grime=1.0, moving=('cock', 'frizzen', 'top_jaw', 'jaw_screw', 'flint', 'leather', 'tumbler_screw', 'trigger', 'ramrod', 'sling_ring'), fine=fine,
                density={'lock_plate': 1.7, 'cock': 1.4, 'frizzen': 1.4, 'pan': 1.4, 'top_jaw': 1.3, 'jaw_screw': 1.3, 'tumbler_screw': 1.4, 'frizzen_spring': 1.4, 'flint': 1.3, 'leather': 1.3, 'side_plate': 1.5, 'lip': 1.2, 'whipping': 1.1},
                close=[dict(turn=(12, 0, 12), at=(-6, -25, 4), span=235, tall=0.60, label='Schloss'), dict(turn=(6, 0, 168), at=(-24, 20, -14), span=280, tall=0.50, label='Seeschlange, umwickelter Kolbenhals'),
                       dict(turn=(14, 0, -44), at=(372, 0, 0), span=230, tall=0.62, label='Messingtrichter mit Taurand'), dict(turn=(10, 0, 16), at=(-262, -15, -62), span=280, tall=0.52, label='Kolben: gesprungen, umwickelt, sieben Kerben')])


RECIPES = {'Blunderbuss': recipe_blunderbuss, 'FlarePistol': recipe_flarepistol, 'Musket': recipe_musket}

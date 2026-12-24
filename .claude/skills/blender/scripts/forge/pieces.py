"""Pieces: what weapons and fittings of every kind are put together from. Everything here adds solids to a marmor.Solids sheet `S`; lengths in millimetres.

Script frame: x along the thing, z towards its edge or sights (up), the right side on -y. Curves are drawn in (x, z).

  Stock      a body with changing sections along a bent line (gun stocks, bow limbs, curved handles); its surface can be asked for
  handle     a straight grip or shaft with changing oval sections; wire(), strap(), cord() wind something round it, wound() any section
  strip, bar a flat or a round bar bent along a path (guards, hooks, springs, rings)
  shell      a dished guard with a hole for the blade
  turned     anything from the lathe, about the x axis; bead() is the profile of a ring or ferrule
  screw      a slotted screw head; side_plate: a plate cut to an outline, standing on a side; inset, scroll: lines for engraving"""
import math

import numpy as np

from marmor import curve, pts                                                   # noqa: F401


def unit(a):
    a = np.asarray(a, float)
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-12)


def ease(a, b, x):
    t = np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def table(rows, at):
    """Smoothly interpolated columns of a table of stations (first column: the parameter, rising)."""
    from scipy.interpolate import PchipInterpolator
    r = np.asarray(rows, float)
    return PchipInterpolator(r[:, 0], r[:, 1:])(at)


def along(rows, u):
    """A value given at some places of 0..1, smooth in between."""
    from scipy.interpolate import PchipInterpolator
    r = np.asarray(rows, float).reshape(-1, 2)
    return np.full_like(np.asarray(u, float), r[0, 1]) if len(r) == 1 else PchipInterpolator(r[:, 0], r[:, 1])(u)


def screw(S, name, at, r, h, side=-1, slot=17.0):
    """A slotted screw head on a side of the gun: at (x, y, z) of its seat, looking along y to `side`."""
    q = 90 if side < 0 else -90
    dome = [(0, -3), (r * 0.6, -3), (r * 0.6, 0), (r * 0.95, 0), (r, h * 0.12), (r, h * 0.42), (r * 0.93, h * 0.58), (r * 0.74, h * 0.80), (r * 0.42, h * 0.95), (0, h)]
    S(f'{name} = revolve({pts(dome)}, segs=28) | cut(box({r * 3:.3f},{max(0.7, r * 0.24):.3f},{h:.3f}) | rot(0,0,{slot}) | move(0,0,{h * 1.0:.3f}))'
      f' | rot({q},0,0) | move({at[0]:.3f},{at[1]:.3f},{at[2]:.3f}) | mat("steel")')


class Stock:
    """The wooden body of a firearm as sections along a bent line: every curve on it (its underside, its sides) can be asked for."""

    def __init__(self, rows, n=40):
        """rows: (s, x, z, tilt in degrees, up, down, half width, power of the upper half, power of the lower half)."""
        self.r = np.asarray(rows, float)
        self.n = n
        self.span = (self.r[0, 0], self.r[-1, 0])

    def at(self, s):
        x, z, tilt, hu, hd, w, pu, pd = table(self.r, np.atleast_1d(s)).T
        a = np.radians(tilt)
        C = np.stack([x, 0 * x, z], 1)
        U = np.stack([-np.sin(a), 0 * a, np.cos(a)], 1)                         # up in the section; the stock runs backwards (-x) and bends down
        return C, U, hu, hd, w, pu, pd

    def rings(self, s, grow=0.0):
        C, U, hu, hd, w, pu, pd = self.at(s)
        t = np.arange(self.n) / self.n * 2 * math.pi
        c, q = np.cos(t), np.sin(t)
        p = np.where(q >= 0, pu[:, None], pd[:, None])
        y = np.sign(c) * np.abs(c) ** (2 / p) * (w + grow)[:, None]
        h = np.sign(q) * np.abs(q) ** (2 / p) * np.where(q >= 0, (hu + grow)[:, None], (hd + grow)[:, None])
        return C[:, None] + np.stack([0 * y, y, 0 * y], -1) + U[:, None] * h[..., None]

    def point(self, s, t, grow=0.0):
        """The point at angle t (0: left side, pi/2: top) of the section at s, arrays of one shape."""
        s, t = np.broadcast_arrays(np.asarray(s, float), np.asarray(t, float))
        C, U, hu, hd, w, pu, pd = self.at(s.ravel())
        c, q = np.cos(t.ravel()), np.sin(t.ravel())
        p = np.where(q >= 0, pu, pd)
        y = np.sign(c) * np.abs(c) ** (2 / p) * (w + grow)
        h = np.sign(q) * np.abs(q) ** (2 / p) * (np.where(q >= 0, hu, hd) + grow)
        return (C + np.stack([0 * y, y, 0 * y], -1) + U * h[:, None]).reshape(s.shape + (3,))

    def under(self, s, off=0.0):
        """Points on the line along its belly, off mm outside the wood, and the outward direction there."""
        C, U, _, hd, *_ = self.at(s)
        return C - U * (hd + off)[:, None], -U

    def top(self, s, off=0.0):
        C, U, hu, *_ = self.at(s)
        return C + U * (hu + off)[:, None], U


def strip(S, name, P, N, half, thick, k=14, power=4.0, mat='brass'):
    """A flat bar bent along the path P in the xz plane; N: its outward normal; half width and half thickness per point."""
    P, N = np.asarray(P, float), unit(N)
    T = unit(np.gradient(P, axis=0))
    N = unit(N - T * (N * T).sum(1, keepdims=True))
    t = np.arange(k) / k * 2 * math.pi
    c, s = np.cos(t), np.sin(t)
    e = 2 / power
    a = (np.sign(c) * np.abs(c) ** e)[None] * np.broadcast_to(half, (len(P),))[:, None]
    b = (np.sign(s) * np.abs(s) ** e)[None] * np.broadcast_to(thick, (len(P),))[:, None]
    S.skin('_' + name, P[:, None] + a[..., None] * np.array([0, 1.0, 0]) + b[..., None] * N[:, None])
    S(f'{name} = _{name} | mat("{mat}")')


def bar(S, name, P, r, k=12, flat=1.0, up=(0, 1, 0), power=2.0, mat='steel', closed=False):
    """A bar bent along a path in space: r: radius at every point; flat: its width across `up` as a share of its height along `up` (one number or per point).
    closed: the last point runs on into the first (a ring)."""
    P = np.asarray(P, float)
    r, flat = np.broadcast_to(r, (len(P),)).astype(float), np.broadcast_to(flat, (len(P),)).astype(float)
    T = unit(np.roll(P, -1, 0) - np.roll(P, 1, 0)) if closed else unit(np.gradient(P, axis=0))
    N = np.empty_like(P)
    n = np.asarray(up, float)
    for i in range(len(P)):                                                     # the section is carried along without twisting
        n = n - T[i] * (n @ T[i])
        N[i] = n = n / np.linalg.norm(n)
    B = np.cross(T, N)
    t = np.arange(k) / k * 2 * math.pi
    c, s = np.sign(np.cos(t)) * np.abs(np.cos(t)) ** (2 / power), np.sign(np.sin(t)) * np.abs(np.sin(t)) ** (2 / power)
    q = P[:, None] + (r[:, None] * c)[..., None] * N[:, None] + (r[:, None] * flat[:, None] * s)[..., None] * B[:, None]
    (S.ring if closed else S.skin)('_' + name, q)
    S(f'{name} = _{name} | mat("{mat}")')


def side_plate(outline, y0, y1, bevel, side=-1, segs=2):
    """Marmor text of a plate cut to an outline drawn in (x, z), standing from |y| = y0 to y1 on one side of the gun, its outer rim rounded."""
    o = np.asarray(outline, float)
    if side > 0:
        o = o * [1, -1]
    return f'extrude2d({pts(o)}, {y0}, {y1}) | bevel(top_rim, {bevel}, {segs}) | rot({90 if side < 0 else -90},0,0)'


# ------------------------------------------------------------------ grips and shafts

def handle(S, name, rows, groove=None, n=36, per=1.6, mat='grip', power=2.2, wander=0.0, seed=1):
    """A grip or a shaft along the x axis. rows: (x, z of its middle, half height, half width). groove: (pitch, depth) of a channel wound round it for a wire. per: mm
    between its sections (a long plain shaft does with 12). wander: how far, in mm, it strays from the straight line, as split wood does.
    Returns what wire(), strap(), cord() and wound() need to lie on it."""
    from scipy.interpolate import PchipInterpolator
    r = np.asarray(rows, float)
    r = r[np.argsort(r[:, 0])]
    x = np.linspace(r[0, 0], r[-1, 0], max(4, int(round((r[-1, 0] - r[0, 0]) / per)) + 1))
    z, a, b = PchipInterpolator(r[:, 0], r[:, 1:])(x).T
    y = 0 * x
    if wander:
        g = np.random.default_rng(seed)
        for w in (1.0, 2.3, 4.1):
            y, z = (q + wander / w * np.sin(x / (r[-1, 0] - r[0, 0]) * 2 * math.pi * w * 0.8 + g.uniform(0, 6)) for q in (y, z))
    t = np.arange(n) / n * 2 * math.pi
    e = 2 / power
    g = 0.0
    if groove:
        ph = (t[None] / (2 * math.pi) - x[:, None] / groove[0]) % 1.0
        g = groove[1] * np.clip(1 - np.abs(ph - 0.5) * groove[0] / 1.5, 0, 1) ** 0.7 * (ease(x[0], x[0] + 3, x) * ease(x[-1], x[-1] - 3, x))[:, None]
    q = np.stack([np.broadcast_to(x[:, None], (len(x), n)), y[:, None] + np.sign(np.cos(t)) * np.abs(np.cos(t)) ** e * (b[:, None] - g),
                  z[:, None] + np.sign(np.sin(t)) * np.abs(np.sin(t)) ** e * (a[:, None] - g)], -1)
    S.skin('_' + name, q)
    S(f'{name} = _{name} | mat("{mat}")')
    return dict(x=x, y=y, z=z, a=a, b=b, power=power)


def wound(S, name, g, pitch, section, span=None, per=20, turn=0.0, mat='grip'):
    """Something wound round a handle(): section, a closed polygon of (along the grip, outwards from its surface) in mm, carried round it with `pitch` mm to a turn,
    `per` sections to a turn. span: from x to x (default: the whole handle). turn: where it starts, in turns."""
    sec = np.asarray(section, float)
    lo, hi = span or (g['x'][0], g['x'][-1])
    lo, hi = lo - sec[:, 0].min(), hi - sec[:, 0].max()
    s = lo + pitch / per * np.arange(max(4, int((hi - lo) / pitch * per) + 1))     # the same places in every turn, so that turns lying on each other stay apart
    t = 2 * math.pi * ((s - lo) / pitch + turn)[:, None]
    x = s[:, None] + sec[:, 0]
    a, b, y, z = (np.interp(x, g['x'], g[k]) for k in ('a', 'b', 'y', 'z'))
    e = 2 / g['power']
    c, q = np.cos(t), np.sin(t)
    P = np.stack([x, y + np.sign(c) * np.abs(c) ** e * b, z + np.sign(q) * np.abs(q) ** e * a], -1)
    N = unit(np.stack([0 * x, np.broadcast_to(c, x.shape) * a, np.broadcast_to(q, x.shape) * b], -1))          # the normal of the oval there
    S.skin('_' + name, P + N * sec[:, 1][None, :, None])
    S(f'{name} = _{name} | mat("{mat}")')


def _round(r, k, up=0.0):
    t = np.arange(k) / k * 2 * math.pi
    return np.stack([r * np.cos(t), up + r * np.sin(t)], 1)


def wire(S, name, g, pitch, r=0.55, sink=0.35, mat='brass', per=18):
    """A wire laid in the groove of handle(): the same pitch, half sunk into it."""
    lo = g['x'][0] + 3
    wound(S, name, g, pitch, _round(r, 6, -sink), (lo, g['x'][-1] - 3), per, (lo + r) / pitch + 0.5, mat)


def cord(S, name, g, r=1.1, span=None, mat='cord', per=20):
    """A cord wound turn beside turn. Its laid strands are paint: hard.cord()."""
    wound(S, name, g, 2 * r * 1.03, _round(r, 9, r * 0.86), span, per, 0.0, mat)


def strap(S, name, g, width=16.0, thick=1.5, lap=0.16, span=None, mat='leather', per=26):
    """A leather strap wound in turns that lap over each other: the edge of each one stands on the one before."""
    p = width / (1 + lap)
    k, e = 1.06 * thick / p, 0.30 * thick
    f = lambda u, h: (u, 0.05 + k * u + h)
    wound(S, name, g, p, [f(e, 0), f(width * 0.35, 0), f(width * 0.7, 0), f(width - e, 0), f(width, e), f(width - 0.1 * e, thick - e), f(width - 1.4 * e, thick), f(width * 0.7, thick), f(width * 0.35, thick),
                          f(e, thick), f(0, thick - e), f(0, e)][::-1], span, per, 0.0, mat)


def shell(S, name, radius, x=0.0, dish=14.0, thick=1.5, rim=1.5, hole=(4.5, 12.0), flutes=(0, 0.0), n=120, power=2.0, mat='brass', at=(0, 0)):
    """A dished guard round the blade: radius(angle) in mm, angle 0 towards the edge (+z) and rising towards +y; dish: how far its rim lies back towards the hand;
    rim: how much thicker its rolled edge is; hole: half sizes in y and z for the blade; flutes: (number, height) of ribs running out to the rim."""
    t = np.arange(n) / n * 2 * math.pi
    R = np.array([radius(a) for a in t])
    H0 = 1 / np.sqrt((np.sin(t) / hole[0]) ** 2 + (np.cos(t) / hole[1]) ** 2)
    k = np.concatenate([[0, 0.06], np.linspace(0.16, 0.86, 9), [0.91, 0.95, 0.975]])
    def side(s):
        r = H0 + (R - H0) * k[:, None]
        roll = rim * np.sin(np.clip((k - 0.86) / 0.14, 0, 1) * math.pi * 0.86) ** 0.8
        rib = flutes[1] * np.cos(flutes[0] * t)[None] * (ease(0.18, 0.55, k) * (1 - ease(0.84, 0.93, k)))[:, None] if flutes[0] else 0.0
        X = x - dish * (r / R.max()) ** power + s * (thick / 2 + roll[:, None]) + rib
        return np.stack([X, at[0] + r * np.sin(t), at[1] + r * np.cos(t)], -1)
    edge = np.stack([x - dish * (R / R.max()) ** power, at[0] + R * np.sin(t), at[1] + R * np.cos(t)], -1)[None]
    S.ring('_' + name, np.concatenate([side(1), edge, side(-1)[::-1]]))
    S(f'{name} = _{name} | mat("{mat}")')


def turned(S, name, profile, scale=(1.0, 1.0), at=(0, 0, 0), mat='brass', segs=40, more=''):
    """Something turned on the lathe about the x axis: profile (x, r) from front to back or back to front; scale: of its y and z."""
    q = np.asarray(profile, float)
    S(f'{name} = revolve({pts(q[:, ::-1])}, segs={segs}) | rot(0,90,0) | scale(1,{scale[0]},{scale[1]}) | move({at[0]},{at[1]},{at[2]}){more} | mat("{mat}")')


def bead(x, half, r, core=0.6):
    """The profile of a rounded ring or ferrule for turned(): its middle, half its length, its radius."""
    return [(x - half, core), (x - half, r - 1.1), (x - half * 0.7, r - 0.2), (x, r), (x + half * 0.7, r - 0.2), (x + half, r - 1.1), (x + half, core)]


# ------------------------------------------------------------------ lines to engrave

def inset(outline, d):
    """The line d mm inside a closed outline, without the loops a narrow tail would make."""
    from scipy.spatial import cKDTree
    o = np.asarray(outline, float)
    o = np.concatenate([o[i] + (o[(i + 1) % len(o)] - o[i]) * np.linspace(0, 1, 8, endpoint=False)[:, None] for i in range(len(o))])
    t = unit(np.roll(o, -1, 0) - np.roll(o, 1, 0))
    n = np.stack([-t[:, 1], t[:, 0]], 1)
    area = (o[:, 0] * np.roll(o[:, 1], -1) - np.roll(o[:, 0], -1) * o[:, 1]).sum()
    q = o + n * d * (1 if area > 0 else -1)
    q = q[cKDTree(o).query(q)[0] > d * 0.97]
    return np.concatenate([q, q[:1]])


def scroll(at, size, turn=0.0, hand=1, turns=1.35, leaves=3):
    """A C-scroll with leaves springing from its back, as a list of lines."""
    a = np.linspace(0, turns * 2 * math.pi, 60)
    r = size * np.exp(-0.32 * a)
    p = np.stack([r * np.cos(a), hand * r * np.sin(a)], 1)
    out = [p]
    for i in range(leaves):
        j = 4 + i * 9
        d, n = unit(p[j + 1] - p[j]), unit(p[j])
        u = np.linspace(0, 1, 12)[:, None]
        L = size * (0.62 - 0.12 * i)
        out += [p[j] + (-d * 0.55 + n * 0.55) * L * u + n * L * 0.30 * np.sin(u * math.pi) * k for k in (0.9, -0.35)]
    c, q = math.cos(turn), math.sin(turn)
    return [ln @ np.array([[c, q], [-q, c]]) + np.asarray(at, float) for ln in out]

"""Arms: the weapons of docs/design/physics/combat_physics.md 10 as they were built, part by part: solids from Marmor (marmor.py), paint and bake here.

Script frame of a firearm, millimetres: x along the barrel to the muzzle with 0 at the breech, z up, the lock on -y (the shooter's right). The game's
frame of a weapon in the hand: grip at the origin, barrel along +z, sights towards +x, metres."""
import math

import numpy as np
from scipy.spatial import ConvexHull

import marmor as M
from marmor import curve, pts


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


def side_plate(outline, y0, y1, bevel, side=-1, segs=2):
    """Marmor text of a plate cut to an outline drawn in (x, z), standing from |y| = y0 to y1 on one side of the gun, its outer rim rounded."""
    o = np.asarray(outline, float)
    if side > 0:
        o = o * [1, -1]
    return f'extrude2d({pts(o)}, {y0}, {y1}) | bevel(top_rim, {bevel}, {segs}) | rot({90 if side < 0 else -90},0,0)'


def flintlock_lock(S, y, x=0.0, z=0.0):
    """The lock of an 18th century pistol at half cock, its plate's outer face at |y| (lock side -y). x, z: where the touch hole is, minus (8, 4)."""
    at = f'move({x},0,{z})'
    plate = curve([(46, -6), (43, 0.5), (34, 4.2), (20, 4.6), (4, 4.6), (-10, 4.4), (-22, 2.2), (-36, -1.6), (-50, -4.6), (-66, -9.2, 'c'), (-52, -12.4), (-38, -14.6),
                   (-22, -16.2), (-4, -16.6), (14, -16.2), (30, -14.4), (42, -10.6)], 5, True)
    S(f'lock_plate = {side_plate(plate, y - 5.5, y, 0.9)} | {at} | mat("steel")')
    # pan: a trough with a fence behind it
    S(f'_bowl = sphere(1) | scale(6.6,5.9,4.6) | move(8,{-y - 4.8},4.9)')
    S(f'pan = sphere(1) | scale(10.2,12.2,9.0) | move(8,{-y - 0.6},4.3) | intersect(box(40,40,20) | move(8,{-y - 6},{4.3 - 10}))'
      f' | add(extrude2d({pts(curve([(-13.2, 3.6), (-13.2, 9.2), (-9, 11.6), (-3, 11.2), (-0.6, 8.2), (-0.6, 3.6, "c")], 4, True))}, -4.2, -1.9) | rot(90,0,90) | move(0,{-y - 0.4},0))'
      f' | cut(_bowl) | bevel("sharp", 0.35, 2) | {at} | mat("steel")')
    # the steel (frizzen): pan cover, face and tail in one outline, rounded like a shield seen from the front
    F = np.concatenate([curve([(-1.4, 4.6), (19.0, 4.6), (22.5, 2.2), (25.5, -0.6), (29.5, 0.2), (34.2, 3.2), (33.6, 5.0), (29.8, 5.4), (25.0, 8.2), (18.5, 9.6), (13.8, 13.0),
                               (11.2, 21), (11.6, 30), (14.6, 37.6), (12.6, 38.8), (8.6, 34.2), (6.0, 26), (4.8, 17), (3.6, 10.2), (-1.2, 8.2)], 4, True)])
    shield = curve([(-8.6, 0, 'c'), (-8.6, 14), (-8.8, 24), (-7.6, 33), (-4.2, 38.2), (0, 39.8), (4.2, 38.2), (7.6, 33), (8.8, 24), (8.6, 14), (8.6, 0, 'c'), (8.0, -4), (-8.0, -4)], 4, True)
    S(f'frizzen = extrude2d({pts(F)}, {y - 4.0}, {y + 13.0}) | rot(90,0,0) | intersect(extrude2d({pts(shield)}, -60, 60) | rot(90,0,90) | move(0,{-y - 4.9},0))'
      f' | bevel("sharp", 0.7, 2) | {at} | mat("steel")')
    screw(S, 'frizzen_screw', (x + 27.5, -y - 12.4, z + 2.4), 3.0, 1.5, slot=40)
    # its spring: a flat V lying on the plate
    c = curve([(47, -10.2), (40, -9.4), (30, -9.2), (21.5, -8.4), (17.2, -5.8), (20.2, -3.0), (27, -2.4), (34.5, -0.8)], 5)
    n = unit(np.stack([-np.gradient(c[:, 1]), np.gradient(c[:, 0])], 1))
    th = np.interp(np.linspace(0, 1, len(c)), [0, 0.12, 0.5, 1], [2.0, 1.0, 0.95, 0.6])[:, None]
    S(f'frizzen_spring = extrude2d({pts(np.concatenate([c + n * th, (c - n * th)[::-1]]))}, {y - 0.3}, {y + 6.2}) | bevel("sharp", 0.3, 1) | rot(90,0,0) | {at} | mat("steel")')
    screw(S, 'spring_screw', (x + 43.5, -y - 6.0, z - 9.8), 2.7, 1.3, slot=70)
    # the cock: a round-bodied swan neck from the tumbler to the jaws
    mid = -y - 5.6
    path = curve([(-18.4, -10.0), (-19.6, -4.0), (-21.8, 3.0), (-27.5, 10.5), (-31.4, 18.5), (-29.8, 26.0), (-24.0, 29.8), (-17.5, 30.2)], 7)
    k = np.linspace(0, 1, len(path))
    T = unit(np.gradient(path, axis=0))
    P3, T3 = np.stack([path[:, 0], 0 * k + mid, path[:, 1]], 1), np.stack([T[:, 0], 0 * k, T[:, 1]], 1)
    N3 = np.stack([-T3[:, 2], 0 * k, T3[:, 0]], 1)
    a, b = np.interp(k, [0, 0.12, 0.3, 0.5, 0.75, 0.9, 1], [2.6, 5.6, 5.3, 3.5, 3.0, 2.9, 1.9]), np.interp(k, [0, 0.14, 0.24, 0.36, 0.6, 1], [0.5, 0.8, 1.6, 3.2, 3.5, 3.6])
    t = np.arange(20) / 20 * 2 * math.pi
    S.skin('_neck', P3[:, None] + (a[:, None] * np.cos(t))[..., None] * N3[:, None] + (b[:, None] * np.sin(t))[..., None] * np.array([0, 1.0, 0]))
    jaw = curve([(-27, -6.4), (-14, -6.8), (-7.4, -4.6), (-6.2, 0), (-7.4, 4.6), (-14, 6.8), (-27, 6.4), (-29.4, 0)], 5, True)
    S(f'_base = revolve([(0,0),(8.6,0),(9.2,1.4),(8.8,3.6),(6.8,5.6),(6.2,6.2),(0,6.6)], segs=36) | rot(90,0,0) | move(-19.5,{-y - 0.4},-5.5)')
    spur = np.concatenate([curve([(-24.6, 27), (-25.2, 36), (-26.2, 44), (-29.6, 50.2), (-34.0, 51.0)], 5), curve([(-34.4, 49.4), (-31.0, 47.6), (-29.8, 42), (-29.6, 35), (-31.0, 26)], 5)])
    S(f'cock = _neck | add(_base) | add(extrude2d({pts(jaw)}, 28.6, 32.2) | bevel(all, 0.8, 2) | move(0,{mid},0))'
      f' | add(extrude2d({pts(spur)}, {-mid - 2.7}, {-mid + 2.7}) | bevel("sharp", 0.9, 2) | rot(90,0,0)) | fillet(1.0, edges="concave and z>20", segs=3) | {at} | mat("steel")')
    screw(S, 'tumbler_screw', (x - 19.5, -y - 6.8, z - 5.5), 4.3, 1.7, slot=112)
    S(f'top_jaw = extrude2d({pts(jaw)}, 41.4, 44.8) | cut(box(7,6.4,20) | move(-29.4,0,43)) | bevel("sharp", 0.8, 2) | move(0,{mid},0) | {at} | mat("steel")')
    S(f'jaw_screw = revolve([(0,-16),(2.2,-16),(2.2,0),(4.4,0),(4.9,1.2),(4.9,3.0),(3.4,4.6),(3.0,6.2),(4.0,7.6),(4.0,9.0),(2.8,10.4),(0,10.8)], segs=28) | cut(cyl(1.2, 20, axis=y) | move(0,0,2.1))'
      f' | cut(box(12,1.1,3) | move(0,0,10.6)) | rot(0,0,35) | move(-16,{mid},44.8) | {at} | mat("steel")')
    # leather round the flint, and the flint: the hull of a jittered wedge, which breaks into flat scars as knapped stone does
    pad = curve([(-6.4, 40.7), (-11, 41.1), (-19, 41.1), (-23.4, 40.2), (-24.4, 36.9), (-23.4, 33.6), (-19, 32.7), (-11, 32.7), (-6.0, 33.1)], 4)
    T2 = unit(np.gradient(pad, axis=0))
    N2 = np.stack([-T2[:, 1], T2[:, 0]], 1) * np.sign((np.stack([-T2[:, 1], T2[:, 0]], 1) * (pad - [-15, 36.9])).sum(1))[:, None]
    u = np.linspace(0, 1, len(pad))
    half = 7.3 + 0.5 * np.sin(u * 17) + 0.35 * np.sin(u * 41 + 1)
    puff = 0.75 + 0.12 * np.sin(u * 23 + 2)
    q8 = np.arange(12) / 12 * 2 * math.pi
    e = lambda q: np.sign(q) * np.abs(q) ** 0.5
    S.skin('_leather', np.stack([pad[:, 0], 0 * u + mid, pad[:, 1]], 1)[:, None] + (half[:, None] * e(np.cos(q8)))[..., None] * np.array([0, 1.0, 0])
           + (puff[:, None] * e(np.sin(q8)))[..., None] * np.stack([N2[:, 0], 0 * u, N2[:, 1]], 1)[:, None])
    S(f'leather = _leather | {at} | mat("leather")')
    rng = np.random.default_rng(5)
    v = []
    for yy in np.linspace(-6.3, 6.3, 6):
        for px, pz, j in ((-22.4, 33.6, .4), (-12, 33.2, .7), (-5.4, 34.2, .5), (-0.8, 36.7, .5), (-4.4, 39.0, .6), (-10, 40.4, .8), (-22.4, 40.2, .4)):
            v.append((px + rng.normal(0, j), mid + yy * (1 + rng.normal(0, 0.03)), pz + rng.normal(0, j * 0.45)))
    v = np.array(v)
    h = ConvexHull(v)
    used = np.unique(h.simplices)
    back = {int(u): i for i, u in enumerate(used)}
    c = v.mean(0)
    f = [tuple(back[int(i)] for i in (s if np.cross(v[s[1]] - v[s[0]], v[s[2]] - v[s[0]]) @ (v[s[0]] - c) > 0 else s[::-1])) for s in h.simplices]
    S.mesh('_flint', v[used], f)
    S(f'flint = _flint | bevel("sharp", 0.12, 1) | {at} | mat("flint")')
    return plate


def pistol(name='pistol', length=265.0, preview=None, view='front', keep=None):
    """A flintlock belt pistol of the sea service: iron barrel octagonal at the breech, walnut to the muzzle, brass furniture, a belt hook."""
    S = M.Solids(name)
    L = length
    # ---- barrel
    t8 = (np.arange(8) + 0.5) / 8 * 2 * math.pi
    eight = [np.stack([0 * t8 + x, r / math.cos(math.pi / 8) * np.cos(t8), r / math.cos(math.pi / 8) * np.sin(t8)], 1) for x, r in ((0, 13.2), (95.5, 11.4))]
    S.skin('_eight', eight)
    bead = lambda c, w, r0, g: [(r0 + g * math.sin(math.pi * u), c - w + 2 * w * u) for u in np.linspace(0, 1, 7)]
    round_ = np.array([(0, 92.0), (10.6, 92.0), (12.2, 95.0)] + bead(97.6, 1.4, 12.1, 0.9) + bead(102.0, 2.2, 11.9, 1.7) + bead(106.4, 1.4, 11.6, 0.9) + [(11.2, 109.5), (10.9, 112.0)]
                      + [(9.2, L - 12.5)] + bead(L - 10.6, 1.2, 9.3, 0.7) + [(9.3, L - 8.6), (9.9, L - 7.6), (11.0, L - 6.0), (11.6, L - 4.2), (11.5, L - 2.6), (10.9, L - 1.2), (9.9, L), (0, L)])
    S(f'barrel = _eight | bevel("sharp", 0.55, 2) | cut(cyl(0.9, 14, segs=12, axis=y) | move(8,-13,4.4)) | mat("steel")')
    S(f'barrel_round = revolve({pts(round_)}, segs=36) | rot(0,90,0) | cut(cyl(7.0, 150, segs=28, axis=x) | move({L + 5},0,0)) | bevel("sharp and x>{L - 2}", 0.35, 2) | mat("steel")')
    S(f'sight = extrude2d({pts(curve([(-7, 0, "c"), (-3, 1.4), (2, 3.0), (5, 3.1), (6, 0, "c")], 4, True))}, -1.1, 1.1) | bevel("sharp", 0.35, 2) | rot(90,0,0) | move({L - 26},0,9.0) | mat("brass")')
    # ---- stock: (s, x, z, tilt, up, down, half width, upper and lower power)
    k = Stock([(0, L - 13, 0, 0, 1.0, 15.0, 11.4, 9, 2.4), (45, L - 58, 0, 0, 1.0, 16.8, 12.6, 9, 2.4), (130, 118, 0, 0, 1.6, 19.4, 14.4, 9, 2.4), (185, 64, 0, 0, 2.6, 22.0, 16.2, 9, 2.5),
               (202, 47, 0, 0, 3.4, 23.2, 17.2, 9, 2.7), (238, 11, 0, 0, 4.4, 24.4, 17.6, 9, 2.8), (244.5, 4.5, 0, 0, 5.4, 24.4, 17.6, 7, 2.8), (251, -2, 0, 0, 12.9, 24.4, 17.5, 3.4, 2.8),
               (279, -30, -1.2, 3, 11.8, 23.6, 17.0, 2.9, 2.8), (307, -57, -5.0, 12, 11.6, 19.0, 15.6, 2.4, 2.5), (330, -79, -11.8, 23, 12.6, 15.0, 13.9, 2.2, 2.2), (352, -98, -22.4, 36, 13.6, 14.0, 13.6, 2.1, 2.1),
               (376, -115.5, -38.6, 49, 14.8, 14.6, 14.4, 2.1, 2.1), (400, -129.6, -58.0, 58, 17.4, 16.4, 16.6, 2.1, 2.1), (422, -140.4, -77.0, 62, 20.8, 18.6, 19.4, 2.1, 2.1), (436, -146.8, -89.4, 63, 21.6, 19.0, 20.4, 2.1, 2.1),
               (446, -151.3, -98.3, 63, 19.6, 17.4, 18.8, 2.1, 2.1), (452, -154.0, -103.7, 63, 15.2, 13.6, 14.6, 2.1, 2.1), (456, -155.8, -107.2, 63, 8.0, 7.2, 7.8, 2.1, 2.1)])
    s = np.unique(np.concatenate([np.linspace(0, 202, 14), np.linspace(202, 238, 5), np.linspace(238, 256, 8), np.linspace(256, 430, 30), np.linspace(430, 456, 9)]))
    S.skin('_wood', k.rings(s))
    y = 18.4                                                                    # the lock's flat
    lock_y = y + 1.2
    panel = curve([(53, -6), (50, 4.0), (38, 7.4), (10, 7.8), (-10, 7.6), (-26, 5.2), (-44, 1.0), (-60, -3.6), (-80, -10.4, 'c'), (-60, -15.4), (-42, -18.2), (-20, -19.8), (6, -20.0), (32, -18.2), (48, -13)], 5, True)
    rod0, rod1 = np.array([44.0, 0, -20.4]), np.array([L - 7.0, 0, -15.2])
    d = unit(rod1 - rod0)
    ry = math.degrees(math.atan2(d[2], d[0]))
    rl = np.linalg.norm(rod1 - rod0)
    S(f'stock = _wood | add({side_plate(panel, 10, y, 1.6, -1, 3)}) | add({side_plate(panel, 10, y, 1.6, 1, 3)})'
      f' | cut(cyl(4.3, 260, segs=24, axis=x) | rot(0,{-ry:.4f},0) | move({rod0[0] + 40 + 130:.3f},0,{rod0[2] + d[2] * 170 / d[0]:.3f})) | mat("wood")')
    plate = flintlock_lock(S, lock_y)
    # ---- breech tang with its screw, along the top of the wrist
    q = np.linspace(249.5, 299, 12)
    P, U = k.top(q, 0.25)
    P[0], P[1] = (1.0, 0, 11.6), (-2.5, 0, 12.6)
    strip(S, 'tang', P, U, np.interp(q, [249, 256, 290, 299], [6.4, 6.0, 4.6, 1.6]), 1.1, power=5, mat='steel')
    p, u = k.top(np.array([290.0]), 0.9)
    a = math.degrees(math.atan2(-u[0, 0], u[0, 2]))
    S(f'tang_screw = revolve([(0,-3),(3.2,-3),(3.2,0),(2.4,0.7),(0,0.9)], segs=24) | cut(box(9,0.9,1) | rot(0,0,28) | move(0,0,0.9)) | rot(0,{-a:.3f},0) | move({p[0, 0]:.3f},0,{p[0, 2]:.3f}) | mat("steel")')
    # ---- trigger and guard
    tr = np.concatenate([curve([(-27.6, -21, 'c'), (-31.2, -29), (-32.4, -36), (-30.4, -43), (-27.8, -46.6)], 5), curve([(-29.6, -47.6), (-33.6, -43.6), (-36.4, -36), (-36.0, -28), (-34.4, -21, 'c')], 5)])
    S(f'trigger = extrude2d({pts(tr)}, -3.0, 3.0) | bevel("sharp", 0.9, 2) | rot(90,0,0) | mat("steel")')
    f0, n0 = k.under(np.linspace(206, 246, 9), 0.7)                             # front finial, flush under the stock
    f1, n1 = k.under(np.linspace(329, 368, 9), 0.7)                            # rear strap along the wrist
    bow = curve([tuple(f0[-1][[0, 2]]), (-3.5, -31.0), (-8.5, -42.0), (-20, -51.6), (-36, -54.0), (-50, -49.4), (-59.5, -41.0), (-66.0, -33.4), tuple(f1[0][[0, 2]])], 4)
    path = np.concatenate([f0[:-1], np.stack([bow[:, 0], 0 * bow[:, 0], bow[:, 1]], 1), f1[1:]])
    T = unit(np.gradient(path, axis=0))
    N = np.stack([T[:, 2], 0 * T[:, 0], -T[:, 0]], 1)                           # outward: down where the strap runs backwards
    N = N * np.where((N * np.concatenate([n0[:-1], np.tile([0, 0, -1.0], (len(bow), 1)), n1[1:]])).sum(1) < 0, -1, 1)[:, None]
    w = np.cumsum(np.r_[0, np.linalg.norm(np.diff(path, axis=0), axis=1)])
    i0, i1 = w[len(f0) - 1], w[len(f0) + len(bow) - 2]
    half = np.interp(w, [0, 3, 8, 13, 16, 22, 30, i0 - 2, i0 + 8, (i0 + i1) / 2, i1 - 8, i1, i1 + 12, i1 + 30, w[-1] - 6, w[-1]], [0.8, 2.6, 5.0, 3.4, 2.2, 4.4, 4.2, 5.2, 4.2, 6.6, 4.4, 5.4, 5.2, 4.2, 3.2, 0.9])
    thick = np.interp(w, [0, i0, i0 + 6, i1 - 6, i1, w[-1]], [1.0, 1.4, 1.35, 1.35, 1.4, 0.9])
    strip(S, 'guard', path, N, half, thick)
    # ---- brass: butt cap with its spurs up the sides, wrist escutcheon, nose cap, ramrod pipes, side plate
    S.skin('_over', k.rings(s, 0.9))
    # the cap is a cup over the end of the stock; its rim runs up both sides of the grip in a long tongue
    n, m = 96, 16
    t = np.arange(n) / n * 2 * math.pi
    side = np.abs(np.arcsin(np.clip(np.sin(t), -1, 1)))                          # 0 on the middle of each side
    rim = np.interp(side, [0, 0.05, 0.10, 0.17, 0.26, 0.38, 0.55, 0.85, 1.2, math.pi / 2], [369, 370.5, 376, 390, 403, 412, 417, 419.5, 416.5, 414.5])
    u = np.linspace(0, 1, m) ** 0.8
    s_ = rim[None] + (455.9 - rim[None]) * u[:, None]
    outer = k.point(s_, np.broadcast_to(t, s_.shape), 1.0)
    inner = k.point(np.minimum(s_ + 0.0, 454.0), np.broadcast_to(t, s_.shape), -1.4)
    v = np.concatenate([outer.reshape(-1, 3), inner.reshape(-1, 3)])
    f, o2 = [], n * m
    for i in range(m - 1):
        for j in range(n):
            g = (i * n + j, i * n + (j + 1) % n, (i + 1) * n + (j + 1) % n, (i + 1) * n + j)
            f += [g, tuple(o2 + q for q in g[::-1])]
    f += [(j, o2 + j, o2 + (j + 1) % n, (j + 1) % n) for j in range(n)]
    f += [tuple((m - 1) * n + j for j in range(n)), tuple(o2 + (m - 1) * n + j for j in range(n))[::-1]]
    S.mesh('_cap', v, f)
    S('butt_cap = _cap | bevel("sharp", 0.45, 2) | mat("brass")')
    c1, u1, *_ = k.at(np.array([456.0]))
    dirn = unit(np.array([-math.cos(math.radians(63)), 0, -math.sin(math.radians(63))]))
    b = math.degrees(math.atan2(dirn[0], dirn[2]))
    S(f'butt_boss = revolve([(0,-6),(7.6,-6),(8.6,-0.4),(8.0,1.0),(6.4,1.2),(6.0,2.0),(5.0,3.6),(2.6,4.8),(0,5.1)], segs=32) | rot(0,{b:.3f},0) | move({c1[0, 0]:.3f},0,{c1[0, 2]:.3f}) | mat("brass")')
    esc = curve([(-15, 0, 'c'), (-10, 3.0), (-4, 6.4), (3, 6.8), (8, 4.2), (13, 0, 'c'), (8, -4.2), (3, -6.8), (-4, -6.4), (-10, -3.0)], 4, True)
    p, u = k.top(np.array([331.0]))
    a = math.degrees(math.atan2(-u[0, 0], u[0, 2]))
    S(f'escutcheon = _over | intersect(extrude2d({pts(esc)}, -7, 12) | rot(0,{-a:.3f},0) | move({p[0, 0]:.3f},0,{p[0, 2]:.3f})) | bevel("sharp", 0.3, 2) | mat("brass")')
    S(f'nose_cap = _over | intersect(box(12,60,60) | move({L - 13 - 5.4},0,-29.4)) | cut(cyl(4.3, 60, segs=24, axis=x) | rot(0,{-ry:.4f},0) | move({L - 13},0,{rod0[2] + d[2] * (L - 13 - rod0[0]) / d[0]:.3f})) | bevel("sharp", 0.4, 2) | mat("brass")')
    for i, (px, h) in enumerate(((206.0, 11.0), (150.0, 10.0))):
        ring = [(4.05, -h), (5.4, -h), (5.9, -h + 0.7), (5.4, -h + 1.6), (5.0, -h + 2.2), (5.0, -1.2), (5.5, 0), (5.0, 1.2), (5.0, h - 2.2), (5.4, h - 1.6), (5.9, h - 0.7), (5.4, h), (4.05, h), (4.05, -h)]
        S(f'pipe{i + 1} = revolve({pts(ring)}, segs=28) | rot(0,{90 - ry:.4f},0) | move({px},0,{rod0[2] + d[2] * (px - rod0[0]) / d[0]:.3f}) | mat("brass")')
    ring = [(4.05, -20), (4.6, -20), (5.0, -10), (5.2, 14.5), (5.8, 15.6), (5.8, 17), (5.2, 18), (4.05, 18), (4.05, -20)]
    S(f'pipe3 = revolve({pts(ring)}, segs=28) | rot(0,{90 - ry:.4f},0) | move(80,0,{rod0[2] + d[2] * 36 / d[0]:.3f}) | mat("brass")')
    prof = [(0, 0), (3.5, 0), (3.5, rl - 26), (3.7, rl - 25), (4.1, rl - 14), (4.6, rl - 2.0), (4.2, rl - 0.4), (0, rl)]
    S(f'ramrod = revolve({pts(prof)}, segs=24) | rot(0,{90 - ry:.4f},0) | move({rod0[0]},0,{rod0[2]}) | mat("rod")')
    sp = curve([(52, -7), (46, -1.2), (37, -0.6), (28, -4.2), (18, -5.4), (8, -1.8), (-2, 1.4), (-12, 0.4), (-20, -4.0), (-30, -5.4), (-38, -0.8), (-47, 0.6), (-54, -3.4), (-64, -9.8, 'c'), (-54, -11.6), (-46, -11.4),
                (-38, -9.4), (-30, -12.0), (-20, -12.6), (-10, -8.4), (0, -7.2), (10, -11.4), (20, -13.6), (30, -12.4), (38, -11.8), (46, -13.0)], 4, True)
    S(f'side_plate = {side_plate(sp, y - 1.5, y + 1.3, 0.6, 1)} | mat("brass")')
    screw(S, 'side_screw1', (40.0, y + 1.2, -6.6), 3.6, 1.5, 1, slot=-25)
    # ---- belt hook: a steel leaf on the left, held by the rear lock screw
    h = np.linspace(0, 1, 26)
    hx = -47.5 + 128 * h
    hy = y + 1.6 + np.interp(h, [0, 0.10, 0.22, 0.5, 0.85, 0.95, 1], [0.7, 0.7, 4.2, 5.4, 3.2, 4.4, 6.8])
    P = np.stack([hx, hy, -5.4 - 1.0 * h], 1)
    T = unit(np.gradient(P, axis=0))
    W = unit(np.cross(T, [0, 1.0, 0]))
    N = np.cross(W, T)
    a, b = np.interp(h, [0, 0.03, 0.07, 0.12, 0.3, 0.9, 0.98, 1], [3.0, 6.4, 7.0, 6.0, 5.2, 3.4, 2.8, 1.4]), np.interp(h, [0, 0.1, 1], [0.8, 0.95, 0.7])
    t = np.arange(12) / 12 * 2 * math.pi
    e = lambda q: np.sign(q) * np.abs(q) ** 0.45
    S.skin('_hook', P[:, None] + (a[:, None] * e(np.cos(t)))[..., None] * W[:, None] + (b[:, None] * e(np.sin(t)))[..., None] * N[:, None])
    S('belt_hook = _hook | mat("steel")')
    screw(S, 'side_screw2', (-40.5, y + 2.9, -5.6), 3.8, 1.6, 1, slot=60)
    return S.build(preview=preview, view=view, keep=keep), dict(stock=k, plate=plate, side=sp)


# ------------------------------------------------------------------ the engraver's hand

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


def pistol_looks(info):
    """The paint of a pistol: hard.py's materials, and the engraving on its lock and side plates."""
    import hard as H
    k = lambda **o: H.steel(**o)
    plate, side = info['plate'], info['side']
    lock = [inset(plate, 1.5), inset(plate, 2.2)] + scroll((-43, -7.6), 5.0, 0.4, 1) + scroll((-33.5, -9.8), 3.4, 2.6, -1, 1.1, 2)
    return {'steel': k(brown=.34, polish=.62), 'barrel': k(brown=.62, polish=.42, along=(1, 0, 0), scratch=70, tint=(0.36, 0.352, 0.342)), 'barrel_round': k(brown=.62, polish=.42, along=(1, 0, 0), scratch=90, tint=(0.36, 0.352, 0.342)),
            'frizzen': k(brown=.30, polish=.6, along=(0, 0, 1), scratch=140), 'lock_plate': H.engraved(k(brown=.32, polish=.62), lock), 'brass': H.brass(age=.42),
            'side_plate': H.engraved(H.brass(age=.40), [inset(side, 0.9)], 0.12, 0.26, 1, 1), 'wood': H.wood('walnut', along=(1, 0, 0.10)),
            'rod': H.wood('ash', along=(1, 0, 0), centre=(0, 5, -60), wear=.2, oil=.5, dents=.2), 'leather': H.leather((0.080, 0.038, 0.019), 0.7), 'flint': H.flint()}


def recipe_pistol():
    parts, info = pistol()
    return dict(parts=parts, looks=pistol_looks(info), grip=(-95, -30), moving=('cock', 'frizzen', 'top_jaw', 'jaw_screw', 'flint', 'leather', 'trigger', 'ramrod'),
                density={'lock_plate': 1.35, 'cock': 1.35, 'frizzen': 1.2, 'top_jaw': 1.3, 'jaw_screw': 1.3, 'tumbler_screw': 1.4, 'pan': 1.2, 'side_plate': 1.2},
                close=[dict(turn=(14, 0, 8), at=(2, -20, 8), span=190, label='Schloss')])


RECIPES = {'Pistol': recipe_pistol}

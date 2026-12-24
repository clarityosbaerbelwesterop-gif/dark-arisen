"""Blades: swords, sabres, daggers and knives. The blade is one forged solid through numpy sections (its bevels, fullers and distal taper are form, not paint);
the hilts are put together from pieces.py.

Script frame, millimetres: x along the weapon to the tip with 0 where the blade leaves the guard, z towards the edge, the right side on -y. The hilt lies at x < 0."""
import math

import numpy as np

import marmor as M
from marmor import curve
from pieces import along, bead, ease, handle, shell, strip, turned, unit, wire


FORMS = {   # half thickness against the way from the back (0) to the edge (1), and the places where the form has a crease
    'wedge': (lambda q: np.where(q < 0.36, 1.0, 1 - (np.clip(q - 0.36, 0, 1) / 0.64) ** 1.12), (0.0, 0.03, 0.36, 1.0)),
    'cleaver': (lambda q: np.where(q < 0.86, 1.0 - 0.45 * q, (1 - 0.45 * 0.86) * (1 - (np.clip(q - 0.86, 0, 1) / 0.14) ** 1.05)), (0.0, 0.02, 0.86, 1.0)),
    'diamond': (lambda q: 1 - np.abs(2 * q - 1), (0.0, 0.5, 1.0)),
    'hollow': (lambda q: (1 - np.abs(2 * q - 1)) ** 1.45, (0.0, 0.5, 1.0)),
    'lens': (lambda q: 1 - (2 * q - 1) ** 2, (0.0, 1.0)),
    'hex': (lambda q: np.clip((1 - np.abs(2 * q - 1)) / 0.55, 0, 1), (0.0, 0.275, 0.725, 1.0)),
}


class Blade:
    def __init__(self, length, width, thick, form='wedge', bend=0.0, power=2.0, tip=70.0, tip_back=None, tip_at=0.0, fullers=(), nicks=0, nick=0.7, start=-8.0, keen=0.16,
                 stations=80, seed=3):
        """width, thick: [(u, mm), ...] or one number, along the blade. bend: how far the middle of the tip lies back from the straight line (a sabre), growing with
        x^power. tip, tip_back: how long before the end the edge and the back start to run together, tip_at -1..1: where they meet between back and edge.
        fullers: (from q, to q, share of the half thickness taken away, from mm, to mm). nicks: how many; nick: their depth. keen: thickness left at the edge."""
        num = lambda a: [(0, a)] if np.isscalar(a) else a
        self.L, self.width, self.thick, self.form, self.bend, self.power = length, num(width), num(thick), form, bend, power
        self.tip, self.tip_back, self.tip_at = tip, tip if tip_back is None else tip_back, tip_at
        self.fullers, self.keen, self.start = fullers, keen, start
        rng = np.random.default_rng(seed)
        self.nicks = [(rng.uniform(0.12, 0.86) * length, rng.uniform(0.4, 1.0) * nick, rng.uniform(0.7, 1.8)) for _ in range(nicks)]
        x = np.concatenate([[start, 0.0], np.linspace(0, length - max(self.tip, self.tip_back), int(stations * 0.55)),
                            length - max(self.tip, self.tip_back) * (1 - np.linspace(0, 1, int(stations * 0.45)) ** 0.62),
                            *[[c - w, c - w * 0.3, c + w * 0.35, c + w] for c, _, w in self.nicks], *[[a, a + 14, b - 14, b] for *_, a, b in fullers]])
        x = np.unique(np.round(np.clip(x, start, length), 3))
        self.x = x[np.concatenate([[True], np.diff(x) > 0.12])]
        self.x[-1] = length

    def lines(self, x):
        """At x: the point of the middle line, its normal towards the edge (in x, z), the offsets of back and edge along it, the half thickness."""
        x = np.asarray(x, float)
        u = np.clip(x / self.L, 0, 1)
        c = np.stack([x, -self.bend * u ** self.power], -1)
        d = -self.bend * self.power * u ** (self.power - 1) / self.L
        n = np.stack([-d, np.ones_like(d)], -1) / np.sqrt(1 + d * d)[..., None]
        w = along(self.width, u) / 2
        run = lambda t: np.sqrt(1 - np.clip((x - (self.L - t)) / t, 0, 1) ** 2)
        at = self.tip_at * w
        e, b = at + (w - at) * run(self.tip), at + (-w - at) * run(self.tip_back)
        for p, deep, half in self.nicks:
            e = e - deep * np.clip(1 - np.abs(x - p) / half, 0, 1)
        thin = np.clip((e - b) / (2 * w), 0, 1)
        return c, n, b, e, along(self.thick, u) / 2 * np.where(x > self.L - max(self.tip, self.tip_back), thin ** 0.62, 1.0)

    def solid(self, S, name='blade', mat='blade'):
        f, creases = FORMS[self.form]
        q = set(np.round(np.linspace(0, 1, 15), 4)) | set(creases)
        for a, b, *_ in self.fullers:
            q |= set(np.round(np.concatenate([[a - 0.004], np.linspace(a, b, 9), [b + 0.004]]), 4))
        q = np.array(sorted(v for v in q if 0 <= v <= 1))
        q = q[np.concatenate([[True], np.diff(q) > 0.0035])]
        q[-1] = 1.0
        c, n, b, e, t = self.lines(self.x)
        y = np.broadcast_to(f(q), (len(self.x), len(q))).copy()
        for a, z, deep, x0, x1 in self.fullers:
            on = ease(x0, x0 + 14, self.x) * (1 - ease(x1 - 22, x1, self.x))
            y = y - deep * on[:, None] * np.sin(np.clip((q - a) / (z - a), 0, 1) * math.pi) ** 0.62
        y = np.maximum(y * t[:, None], self.keen / 2 * np.clip((self.L - self.x) / 6 + 0.5, 0.5, 1)[:, None])
        if self.form in ('wedge', 'cleaver'):
            y[:, 0] *= 0.80                                                     # the back's corners are broken, not sharp
        z = b[:, None] + np.maximum(e - b, 0.35)[:, None] * q
        half = lambda s: np.stack([c[:, None, 0] + n[:, None, 0] * z, s * y, c[:, None, 1] + n[:, None, 1] * z], -1)
        S.skin('_' + name, np.concatenate([half(1), half(-1)[:, ::-1]], 1))
        S(f'{name} = _{name} | mat("{mat}")')
        return self

    def where(self, p):
        """For points in mm: how far along (mm), the way from back to edge (0..1), and mm to the edge."""
        x = p[:, 0].astype(float)
        for _ in range(3):
            c, n, b, e, t = self.lines(np.clip(x, self.start, self.L))
            x = p[:, 0] - n[:, 0] * ((p[:, [0, 2]] - c) * n).sum(1)
        c, n, b, e, t = self.lines(np.clip(x, self.start, self.L))
        off = ((p[:, [0, 2]] - c) * n).sum(1)
        return x, (off - b) / np.maximum(e - b, 0.3), np.maximum(e - off, 0)

    def steel(self, age=0.3, polish=0.75, hone=2.6, tint=(0.50, 0.50, 0.495), pits=0.3, stain=0.5, **more):
        """The blade's painter: drawn along its length, darker in the fullers and towards the hilt, a bright honed edge with stone marks across it."""
        import hard as H
        base = H.steel(brown=age, polish=polish, pits=pits, along=(1, 0, 0), **dict(dict(scratch=60, tint=tint, flow=3.2), **more))
        def f(t):
            c, r, m, h = base(t)
            x, q, d = self.where(t.p)
            band = H.step(hone * 1.2, hone * 0.8, d + 0.45 * hone * (t.noise(38, 3, 41) - 0.5)) * (x > 6)
            stone = t.noise(0.14, 2, 42, ((0.25, 0, 1.0), 45))
            c = H.lerp(c, np.asarray(tint) * 1.22, 0.85 * band)
            r = r + band * (0.20 + 0.16 * (stone - 0.5) - r) * 0.8
            h = h * (1 - 0.6 * band) - 0.004 * band * stone
            old = stain * H.step(0.52, 0.80, t.noise(24, 4, 43, ((1, 0, 0), 4))) * (1 - band)
            c, r = H.lerp(c, np.asarray(tint) * (0.34, 0.33, 0.33), 0.55 * old), r + 0.10 * old
            damp = 0.45 * stain * H.step(70, 4, x) * t.noise(4, 4, 44)            # hands and wet sleeves darken it at the hilt
            return H.lerp(c, (0.10, 0.075, 0.055), damp), r + 0.18 * damp, m, h
        return f


def cutlass(preview=None, view='front', keep=None):
    """The sea's own sword: a broad slightly curved blade with a clipped point, a fluted brass shell drawn into a knuckle bow, a dark grip bound with wire."""
    S = M.Solids('cutlass')
    b = Blade(645, [(0, 38), (0.3, 36.5), (0.7, 38.5), (0.85, 41), (1, 42)], [(0, 6.6), (0.5, 4.6), (1, 3.0)], 'wedge', bend=34, tip=78, tip_back=165, tip_at=-0.28,
              fullers=((0.06, 0.38, 0.52, 26, 470),), nicks=9, nick=0.8)
    b.solid(S)
    # the shell: wider on the outside of the hand, drawn out towards the knuckles
    def r(a):
        c, s = math.cos(a), math.sin(a)
        return 1 / (abs(c / (50 if c > 0 else 34)) ** 2.3 + abs(s / (47 if s < 0 else 41)) ** 2.3) ** (1 / 2.3)
    shell(S, 'shell', r, x=-1.0, dish=15, thick=1.5, rim=1.35, hole=(4.0, 17.0), flutes=(17, 0.75))
    # knuckle bow, from the shell's lip round to the pommel
    p = curve([(-11.5, 40), (-19, 46.5), (-32, 50), (-58, 50.5), (-84, 46), (-104, 36), (-116, 23), (-120.5, 11)], 6)
    P = np.stack([p[:, 0], 0 * p[:, 0], p[:, 1]], 1)
    d = unit(np.gradient(p, axis=0))
    N = np.stack([d[:, 1], 0 * d[:, 0], -d[:, 0]], 1)
    u = np.linspace(0, 1, len(P))
    strip(S, 'bow', P, N, np.interp(u, [0, 0.18, 0.5, 0.85, 1], [12, 8.6, 7.4, 6.0, 4.6]), np.interp(u, [0, 0.2, 1], [1.4, 2.0, 1.6]), 16, 2.6)
    # rear quillon, rolled over towards the blade
    p = curve([(-6, -24), (-6.5, -33), (-3.5, -41), (3.5, -44.5), (10, -41.5), (10.5, -35.5)], 6)
    P = np.stack([p[:, 0], 0 * p[:, 0], p[:, 1]], 1)
    d = unit(np.gradient(p, axis=0))
    u = np.linspace(0, 1, len(P))
    strip(S, 'quillon', P, np.stack([-d[:, 1], 0 * d[:, 0], d[:, 0]], 1), np.interp(u, [0, 0.4, 0.8, 1], [8.0, 5.2, 4.2, 2.4]), np.interp(u, [0, 0.5, 0.85, 1], [2.6, 2.5, 2.9, 1.6]), 16, 2.2)
    # grip, its wire, ferrules, pommel
    g = handle(S, 'grip', [(-4, 0, 13.4, 10.6), (-26, 0.6, 14.4, 11.4), (-55, 1.6, 15.6, 12.2), (-84, 0.8, 14.2, 11.2), (-106, -0.6, 13.6, 10.8)], (7.4, 0.95))
    wire(S, 'binding', g, 7.4, 0.62, 0.45)
    turned(S, 'ferrule', bead(-6.4, 2.8, 14.6), (0.80, 1.0))
    turned(S, 'ferrule_back', bead(-104, 2.4, 14.6), (0.80, 1.0), at=(0, 0, -0.5))
    turned(S, 'pommel', np.concatenate([[(-104, 0.5)], curve([(-104, 13.4), (-107, 15.6), (-112, 16.9), (-118, 16.6), (-123, 14.2), (-126.6, 9.6), (-128, 5.6)], 4),
                                 [(-128.2, 5.0), (-131.5, 4.6), (-132.6, 3.4), (-133, 0.0)]]), (0.84, 1.0), at=(0, 0, -0.5), segs=56)
    parts = S.build(preview=preview, view=view, keep=keep)
    return parts, b


def recipe_cutlass():
    import hard as H
    parts, b = cutlass()
    return dict(parts=parts, looks={'blade': b.steel(age=.28, polish=.72), 'brass': H.brass(age=.46), 'grip': H.wood('ebony', along=(1, 0, 0), centre=(0, 30, 50), wear=.5, oil=.7, dents=.4)},
                grip=(-55, 1), density={'blade': 0.8, 'grip': 1.1}, reach=0.05, fine=('binding',),
                close=[dict(turn=(20, 0, 14), at=(-50, 0, 4), span=210, label='Gefäß'), dict(turn=(10, 0, 0), at=(520, 0, -20), span=300, label='Ort')])


RECIPES = {'Cutlass': recipe_cutlass}

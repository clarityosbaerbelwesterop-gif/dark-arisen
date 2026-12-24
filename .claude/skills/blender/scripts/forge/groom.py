"""People, part 3: hair. Locks grown on the scalp, combed, dropped by their weight, kept off the head and gathered into clumps, then
turned into the textured strips ("cards") a game can draw; brows, beards and lashes the same way.

A colour has one strand atlas (Atlas): thousands of drawn strands in cells from a dense root layer to single flyaways, with short cells for
beards, brows, lashes and cropped hair. Everyone with that hair colour shares it.

Groom(body, surface, name, atlas).hair(style) / .beard(style) / .brows() / .lashes() return Parts (skin.Part).
"""
import math
import os

import numpy as np
from numba import njit
from scipy.spatial import cKDTree

import forge as F
import human as H
import jit
import skin as K


# ------------------------------------------------------------------ the strand atlas

@njit(cache=True, fastmath=True)
def _strands(rgb, alpha, nx, occ, X0, X1, Y0, Y1, x0, x1, amp, freq, phase, length, hw, col, z, clump):
    """Draws strands (sorted back to front) into the cell [X0, X1) x [Y0, Y1); the root is the top row."""
    W, Ht = X1 - X0, Y1 - Y0
    for i in range(len(x0)):
        rows = int(length[i] * (Ht - 2))
        for r in range(rows):
            t = r / Ht
            s = r / max(rows - 1, 1)
            k = t ** clump
            wave = amp[i] * math.sin(6.2831853 * (freq[i] * t + phase[i])) + 0.4 * amp[i] * math.sin(6.2831853 * (2.7 * freq[i] * t + 1.7 * phase[i]))
            xc = X0 + (x0[i] + (x1[i] - x0[i]) * k + wave * min(1.0, 2.5 * t)) * W
            h = hw[i] * (1.0 - 0.72 * s ** 2.2)
            a0 = min(1.0, (rows - r) / 10.0) * min(1.0, 0.35 + r / 6.0)
            lo, hi = int(xc - h - 1), int(xc + h + 2)
            for x in range(max(lo, X0 + 1), min(hi, X1 - 1)):
                d = x + 0.5 - xc
                a = min(1.0, max(0.0, h + 0.5 - abs(d))) * a0
                if a <= 0:
                    continue
                y = Y0 + r
                q = max(-1.0, min(1.0, d / max(h, 0.5)))
                shade = (0.62 + 0.38 * z[i]) * (0.72 + 0.28 * min(1.0, t * 4.0)) * (1.0 + 0.22 * t) * (1.0 - 0.18 * q * q)
                for c in range(3):
                    rgb[y, x, c] = rgb[y, x, c] * (1 - a) + col[i, c] * shade * a
                alpha[y, x] = alpha[y, x] + a * (1 - alpha[y, x])
                nx[y, x] = nx[y, x] * (1 - a) + q * a
                occ[y, x] = occ[y, x] * (1 - a) + (0.45 + 0.55 * z[i]) * a


# kind -> cells (x0, x1, y0, y1 in parts of the atlas) and how their strands are drawn: count, half width px, root spread, tip spread, clump, amp, freq, shortest
CELLS = {
    'dense': ([(i / 8, (i + 1) / 8, 0, 0.75) for i in (0, 1)], (150, 1.9, 0.94, 0.80, 1.4, 0.020, 1.6, 0.62)),
    'medium': ([(i / 8, (i + 1) / 8, 0, 0.75) for i in (2, 3, 4)], (74, 1.8, 0.86, 0.46, 1.3, 0.026, 1.5, 0.60)),
    'loose': ([(i / 8, (i + 1) / 8, 0, 0.75) for i in (5, 6)], (30, 1.6, 0.80, 0.58, 1.2, 0.040, 1.7, 0.50)),
    'wisp': ([(7 / 8, 1.0, 0, 0.75)], (9, 1.45, 0.62, 0.80, 1.1, 0.060, 1.4, 0.45)),
    'beard': ([(i / 16, (i + 1) / 16, 0.75, 1) for i in range(0, 5)], (26, 1.6, 0.86, 0.70, 1.2, 0.070, 1.5, 0.45)),
    'brow': ([(i / 16, (i + 1) / 16, 0.75, 1) for i in range(5, 8)], (9, 1.7, 0.86, 0.62, 1.2, 0.016, 0.8, 0.50)),
    'lash': ([(i / 16, (i + 1) / 16, 0.75, 1) for i in range(8, 11)], (6, 3.0, 0.80, 0.92, 1.3, 0.010, 0.5, 0.70)),
    'crop': ([(i / 16, (i + 1) / 16, 0.75, 1) for i in range(11, 16)], (34, 1.7, 0.92, 0.80, 1.2, 0.020, 0.9, 0.55)),
}


class Atlas:
    """The strand atlas of one hair colour (sRGB). gray: share of grey strands. Written once per key into out."""

    def __init__(self, out, key, color, gray=0.0, size=2048, seed=7, warm=0.25):
        self.key, self.out, self.size = key, out, size
        self.base = os.path.join(out, f'T_Hair_{key}_base.png')
        self.normal = os.path.join(out, 'T_Hair_normal.jpg')
        self.orm = os.path.join(out, 'T_Hair_orm.jpg')
        rng = np.random.default_rng(seed)
        c0 = K.lin(color)
        rgb = np.zeros((size, size, 3), np.float32)
        alpha, nx, occ = np.zeros((size, size), np.float32), np.zeros((size, size), np.float32), np.zeros((size, size), np.float32)
        for kind, (cells, (n, hw, r0, r1, clump, amp, freq, short)) in CELLS.items():
            for (a, b, c, d) in cells:
                X0, X1, Y0, Y1 = int(a * size), int(b * size), int(c * size), int(d * size)
                k = size / 2048
                z = np.sort(rng.random(n)).astype(np.float32)
                x0 = 0.5 + (rng.random(n) - 0.5) * r0
                # strands gather into a few locks inside the cell; a lock is what the eye reads as hair
                locks = 0.5 + (np.linspace(-0.5, 0.5, 5) + rng.normal(0, 0.05, 5)) * r1
                near = np.abs(x0[:, None] - locks[None]).argmin(1)
                x1 = locks[near] + rng.normal(0, 0.045, n)
                edge = 1 - 0.35 * np.abs(x0 - 0.5) * 2
                ln = np.clip((short + (1 - short) * rng.random(n) ** 0.7) * edge, 0.2, 1.0)
                tint = np.clip(rng.normal(1.0, 0.20, n), 0.5, 1.7)[:, None]
                hue = rng.normal(0, 0.07, n)[:, None] * np.array([[1.0, 0.25, -0.6]])
                col = c0[None] * tint * (1 + hue + warm * (rng.random((n, 1)) ** 3) * np.array([[1.1, 0.55, 0.15]]))
                g = rng.random(n) < gray
                col[g] = np.array([0.42, 0.41, 0.39]) * rng.uniform(0.7, 1.2, (int(g.sum()), 1))
                f32 = lambda v: np.ascontiguousarray(v, np.float32)
                _strands(rgb, alpha, nx, occ, X0, X1, Y0, Y1, f32(x0), f32(x1), f32(rng.normal(0, amp, n)), f32(rng.uniform(0.6, 1.4, n) * freq), f32(rng.random(n)),
                         f32(ln), f32(rng.uniform(0.75, 1.25, n) * hw * k), f32(np.clip(col, 0, 1)), z, clump)
        on = alpha > 0.01
        full, _ = jit.dilate(rgb, on, 24)                          # colour bleeds under the transparent parts, so no dark fringe
        full[full.sum(2) <= 0] = c0
        out4 = np.concatenate([K.srgb(full), alpha[..., None]], -1)
        K.save(self.base, out4)
        if not (os.path.exists(self.normal) and os.path.exists(self.orm)):
            s = nx * 0.75
            nrm = np.stack([s, np.zeros_like(s), np.sqrt(np.clip(1 - s * s, 0.05, 1))], -1)
            nrm, _ = jit.dilate(np.where(on[..., None], nrm, 0).astype(np.float32), on, 24)
            nrm[np.abs(nrm).sum(2) <= 0] = (0, 0, 1)
            K.save(self.normal, nrm * 0.5 + 0.5, 90)
            o, _ = jit.dilate(np.where(on, occ, 0)[..., None].astype(np.float32), on, 24)
            o[o <= 0] = 0.7
            K.save(self.orm, np.concatenate([o, np.full_like(o, 0.56), np.zeros_like(o)], -1), 90)

    def mat(self, cutoff=0.35):
        return dict(name=f'M_Hair_{self.key}', base=self.base, normal=self.normal, orm=self.orm, alpha='MASK', cutoff=cutoff, double=True, kind='hair')


# ------------------------------------------------------------------ growing

def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


@njit(cache=True)
def _thin(order, start, nb, n):
    keep = np.ones(n, np.bool_)
    done = np.zeros(n, np.bool_)
    for i in order:
        if not keep[i]:
            continue
        done[i] = True
        for k in range(start[i], start[i + 1]):
            j = nb[k]
            if not done[j]:
                keep[j] = False
    return keep


def scatter(p, radius, seed):
    """Indices of a subset of points with no two closer than radius (dart throwing)."""
    rng = np.random.default_rng(seed)
    pairs = cKDTree(p).query_pairs(radius, output_type='ndarray')
    a = np.concatenate([pairs[:, 0], pairs[:, 1]])
    b = np.concatenate([pairs[:, 1], pairs[:, 0]])
    o = np.argsort(a, kind='stable')
    start = np.searchsorted(a[o], np.arange(len(p) + 1))
    return np.nonzero(_thin(rng.permutation(len(p)), start, b[o], len(p)))[0]


class Groom:
    def __init__(self, body, surface, name, atlas, seed=1):
        self.b, self.X, self.name, self.atlas, self.seed = body, surface, name, atlas, seed
        self.v = surface.S1 @ body.v
        self.n = surface.normal
        self.tri = np.concatenate([surface.q1[:, [0, 1, 2]], surface.q1[:, [0, 2, 3]]])
        self.masks = {k: np.asarray(surface.S1 @ m) for k, m in K.vertex_masks(body).items()}
        z = body.shoulder[0][2] - 0.10
        near = (self.v[:, 2] > z) & (np.abs(self.v[:, 1]) < 0.30)
        self.near = np.nonzero(near & (np.abs(self.n).sum(1) > 0))[0]
        self.tree = cKDTree(self.v[self.near])
        self.w = None

    # -------------------------------------------------- surface queries
    def close(self, p):
        """Nearest skin: distance along its normal, normal, surface vertex."""
        _, i = self.tree.query(p)
        i = self.near[i]
        n = self.n[i]
        return ((p - self.v[i]) * n).sum(1), n, i

    def roots(self, mask, radius, seed, floor=0.12, power=1.0):
        """Points spread over the skin where mask (per surface vertex) allows, thinning out as it falls."""
        rng = np.random.default_rng(seed)
        t = self.tri
        m = mask[t].mean(1)
        a = np.linalg.norm(np.cross(self.v[t[:, 1]] - self.v[t[:, 0]], self.v[t[:, 2]] - self.v[t[:, 0]]), axis=1) / 2
        w = a * np.where(m > floor, 1.0, 0.0)
        n = int(9 * w.sum() / (radius * radius))
        k = rng.choice(len(t), n, p=w / w.sum())
        r1, r2 = np.sqrt(rng.random(n)), rng.random(n)
        bary = np.stack([1 - r1, r1 * (1 - r2), r1 * r2], 1)
        p = (self.v[t[k]] * bary[..., None]).sum(1)
        i = scatter(p, radius, seed + 1)
        mm = (mask[t[k[i]]] * bary[i]).sum(1)
        i = i[rng.random(len(i)) < np.clip(mm, 0, 1) ** power]
        return dict(p=p[i], n=unit((self.n[t[k[i]]] * bary[i][..., None]).sum(1)), tri=t[k[i]], bary=bary[i], m=(mask[t[k[i]]] * bary[i]).sum(1))

    def grow(self, R, length, comb, lift, fall, clear, steps=12, turn=0.45, weight=1.0):
        """Locks from the roots R. length, lift (0 lies flat .. 1 stands up), fall (part of the length after which the weight takes over) per root;
        comb(p) -> direction field; clear: (at the root, further out) distance kept from the skin, metres."""
        p = R['p'] + R['n'] * 0.0004
        n = R['n']
        L = np.broadcast_to(np.asarray(length, float), (len(p),))
        lift = np.broadcast_to(np.asarray(lift, float), (len(p),))[:, None]
        fall = np.broadcast_to(np.asarray(fall, float), (len(p),))
        c1 = np.broadcast_to(np.asarray(clear[1], float), (len(p),))
        tang = lambda d, nn: unit(d - nn * (d * nn).sum(1, keepdims=True))
        d = unit(n * lift + tang(comb(p), n) * (1 - lift))
        out, nor = [p], [n]
        h = L / steps
        nn = n
        for k in range(steps):
            t = (k + 0.5) / steps
            g = (F.smoothstep(fall * 0.4, fall * 1.6, np.full(len(p), t)) * weight)[:, None]
            Ct = tang(comb(p), nn)
            goal = unit(Ct * (1 - 0.85 * g) + np.array([0, 0, -1.0]) * g + nn * lift * max(0.0, 0.55 - t) * 0.7)
            d = unit(d * (1 - turn) + goal * turn)
            q = p + d * h[:, None]
            for _ in range(2):
                sd, nn, _ = self.close(q)
                need = clear[0] + (c1 - clear[0]) * min(1.0, 3.2 * (k + 1) / steps)
                q = q + nn * np.clip(need - sd, 0, 0.02)[:, None]
            d = unit(q - p)
            p = q
            out.append(p)
            nor.append(nn)
        return np.stack(out, 1), np.stack(nor, 1)

    def wave(self, C, amp, scale, seed, start=0.15):
        """Loose movement: a smooth random field displaces the locks, more towards the tips, alike for neighbours."""
        n, m, _ = C.shape
        t = np.linspace(0, 1, m)[None, :]
        q = (C + np.array([3.1, 7.7, 1.3]) * seed).reshape(-1, 3).astype(np.float32)
        d = np.stack([jit.fbm(q, np.full(3, scale, np.float32), 3, 0.5, seed + 11 * i) - 0.5 for i in range(3)], 1).reshape(n, m, 3)
        amp = np.broadcast_to(np.asarray(amp, float), (n,))[:, None]
        return C + d * 2.0 * (amp * F.smoothstep(start * 0.3, 0.7, np.broadcast_to(t, (n, m))))[..., None]

    def clump(self, C, radius, strength, seed, keep=0.35):
        """Locks gather: each follows the leader of its neighbourhood, more towards the tip, keeping a share of its own offset."""
        lead = scatter(C[:, 0], radius, seed)
        _, i = cKDTree(C[lead, 0]).query(C[:, 0])
        G = C[lead][i]
        t = np.linspace(0, 1, C.shape[1])[None, :, None]
        off = (C[:, :1] - G[:, :1])
        w = strength * F.smoothstep(0.05, 0.85, t[..., 0])[..., None] if False else strength * np.clip((t - 0.05) / 0.8, 0, 1) ** 0.8
        return C * (1 - w) + (G + off * (1 - (1 - keep) * t)) * w

    def push(self, C, clear):
        """Keeps locks off the skin after they were moved."""
        n, m, _ = C.shape
        t = np.linspace(0, 1, m)
        need = (clear[0] + (clear[1] - clear[0]) * np.minimum(1, 3.2 * t))[None].repeat(n, 0).ravel()
        q = C.reshape(-1, 3)
        for _ in range(2):
            sd, nn, _ = self.close(q)
            q = q + nn * np.clip(need - sd, 0, 0.02)[:, None]
        q = q.reshape(n, m, 3)
        q[:, 0] = C[:, 0]
        return q

    # -------------------------------------------------- strips
    def cards(self, R, C, N, width, kinds, seed, roll=0.45, bulge=0.13, taper=(0.62, 0.34), round_=0.78, columns=3, axis=None):
        """Textured strips along the locks. width per lock (m); kinds: names of atlas cells to draw from."""
        rng = np.random.default_rng(seed)
        n, m, _ = C.shape
        T = unit(np.gradient(C, axis=1))
        O = N if axis is None else unit(N * 0.5 + unit(C - axis) * 0.5)
        O = unit(O - T * (O * T).sum(2, keepdims=True))
        B = np.cross(T, O)
        a = (rng.normal(0, roll, n)[:, None] + rng.normal(0, roll * 0.5, n)[:, None] * np.linspace(0, 1, m)[None])[..., None]
        U = B * np.cos(a) + O * np.sin(a)                                   # across the strip
        Z = np.cross(U, T)
        t = np.linspace(0, 1, m)
        prof = np.interp(t, [0, 0.25, 0.65, 1], [taper[0], 1.0, 0.92, taper[1]])
        w = np.broadcast_to(np.asarray(width, float), (n,))[:, None] * prof[None]
        cells = [c for k in kinds for c in CELLS[k][0]]
        pick = rng.integers(0, len(cells), n)
        box = np.array(cells)[pick]
        flip = rng.random(n) < 0.5
        cols = np.linspace(-0.5, 0.5, columns)
        P, NN, UV = [], [], []
        for c in cols:
            up = bulge * (1 - (2 * c) ** 2)
            P.append(C + U * (c * w)[..., None] + Z * (up * w)[..., None])
            NN.append(unit(unit(Z + U * (1.1 * c)) * (1 - round_) + O * round_ + U * (0.5 * c)))
            f = np.where(flip, 0.5 - c, 0.5 + c)[:, None]
            f = 0.02 + 0.96 * f
            UV.append(np.stack([np.broadcast_to(box[:, :1] + (box[:, 1:2] - box[:, :1]) * f, (n, m)),
                                1 - (box[:, 2:3] + (box[:, 3:4] - box[:, 2:3]) * (0.004 + 0.99 * t[None]))], -1))
        P, NN, UV = (np.stack(x, 2).reshape(-1, x[0].shape[-1]) for x in (P, NN, UV))
        i = np.arange(n * m * columns).reshape(n, m, columns)
        q = np.stack([i[:, :-1, :-1], i[:, :-1, 1:], i[:, 1:, 1:], i[:, 1:, :-1]], -1).reshape(-1, 4)      # wound so the outer side is the front
        tri = np.concatenate([q[:, [0, 1, 2]], q[:, [0, 2, 3]]])
        own = np.repeat(np.arange(n), m * columns)
        return dict(P=P, N=NN, UV=UV, tri=tri, own=own, R=R)

    def part(self, sets, name, morph=False, cutoff=0.35, hang=False):
        """Strips to one Part. morph: the strips follow the skin under their root when the face moves. hang: hair below the jaw follows neck and
        shoulders by the skin nearest to it, instead of the head alone."""
        X, b = self.X, self.b
        if self.w is None:
            self.w = np.asarray(X.S1 @ b.w)
        P, N, UV, TR, W, D = [], [], [], [], [], {}
        off = 0
        for s in sets:
            R, own = s['R'], s['own']
            wr = (self.w[R['tri']] * R['bary'][..., None]).sum(1)[own]
            if hang:
                _, _, i = self.close(s['P'])
                k = F.smoothstep(b.chin[2] + 0.01, b.neck_z, s['P'][:, 2])[:, None]
                wr = wr * (1 - k) + self.w[i] * k
            P.append(s['P']); N.append(s['N']); UV.append(s['UV']); TR.append(s['tri'] + off); W.append(wr)
            off += len(s['P'])
        P, N, UV, TR, W = (np.concatenate(x) for x in (P, N, UV, TR, W))
        if morph:
            for u in H.UNITS:
                d = np.asarray(X.S1 @ b.expression({u: 1.0}))
                e = np.concatenate([(d[s['R']['tri']] * s['R']['bary'][..., None]).sum(1)[s['own']] for s in sets])
                if np.abs(e).max() > 2e-5:
                    D[u] = e
        return K.Part(f'{self.name}_{name}', P, N, UV, TR, W, dict(self.atlas.mat(cutoff)), D)

    # -------------------------------------------------- styles
    def frame(self, p):
        """Where a point lies on the head: azimuth (0 front, + the person's left), elevation (0 at the crown's height, pi/2 on top)."""
        d = p - self.b.crown
        return np.arctan2(d[:, 1], d[:, 0]), np.arctan2(d[:, 2], np.hypot(d[:, 0], d[:, 1]))

    def hair(self, style='tousled', length=1.0, volume=1.0, density=1.0, part=0.35, columns=3):
        """style: tousled, short, cropped, slicked, tied, loose, pinned, tonsure, braid (the hair on the head; tails are added by tail())."""
        return getattr(self, '_' + style)(length, volume, density, part, columns)

    def _layers(self, layers, comb, name='hair', clump=(0.016, 0.6), wave=(0.006, 22.0), columns=3, hang=False, mask=None):
        """layers: dicts radius, length(az, el), lift(az, el), fall, clear, width, kinds and optional overrides."""
        sets = []
        mask = self.masks['scalp'] if mask is None else mask
        for i, l in enumerate(layers):
            m = mask * l['where'](*self.frame(self.v)) if 'where' in l else mask
            R = self.roots(m, l['radius'], self.seed * 97 + i * 13 + 5, power=l.get('power', 0.8))
            az, el = self.frame(R['p'])
            rng = np.random.default_rng(self.seed * 31 + i)
            f = lambda k: l[k](az, el) if callable(l[k]) else np.full(len(az), float(l[k]))
            jitter = rng.uniform(0.78, 1.16, len(az)) * (0.50 + 0.50 * F.smoothstep(0.1, 0.9, R['m']))
            C, N = self.grow(R, f('length') * jitter, comb, f('lift') * rng.uniform(0.7, 1.25, len(az)), f('fall'), l['clear'], l.get('steps', 11), l.get('turn', 0.45))
            c = l.get('clump', clump)
            if c[1] > 0:
                C = self.clump(C, c[0], c[1], self.seed * 7 + i)
            wv = l.get('wave', wave)
            C = self.wave(C, wv[0] * rng.uniform(0.5, 1.4, len(az)), wv[1], self.seed * 5 + i)
            C = self.push(C, l['clear'])
            _, nn, _ = self.close(C.reshape(-1, 3))
            fine = 0.55 + 0.45 * F.smoothstep(0.2, 0.95, R['m'])
            wide = np.minimum(l['width'] * fine * rng.uniform(0.75, 1.25, len(az)), 0.34 * f('length') * jitter)      # a short lock is a narrow one
            sets.append(self.cards(R, C, nn.reshape(C.shape), wide, l['kinds'], self.seed * 3 + i,
                                   roll=l.get('roll', 0.35), columns=l.get('columns', columns), axis=self.b.crown, taper=l.get('taper', (0.62, 0.34))))
        sets.append(self._down(mask, comb))
        n = sum(len(s['R']['p']) for s in sets)
        p = self.part(sets, name, hang=hang)
        print('groom', self.name, name, 'strips', n, 'tris', len(p.tri))
        return [p]

    def _down(self, mask, comb):
        """The fine short hairs along the hairline that keep it from looking like the edge of a cap."""
        edge = F.smoothstep(0.02, 0.35, mask) * F.smoothstep(1.0, 0.6, mask)
        R = self.roots(edge, 0.0040, self.seed * 97 + 77, floor=0.05, power=0.6)
        rng = np.random.default_rng(self.seed + 78)
        C, N = self.grow(R, rng.uniform(0.007, 0.019, len(R['p'])), comb, 0.30, 1.5, (0.0003, 0.0016), 4, 0.4)
        C = self.wave(C, 0.0016, 60.0, self.seed + 79)
        return self.cards(R, C, N, 0.0060, ['loose', 'wisp', 'brow'], self.seed + 80, roll=0.3, columns=3, axis=self.b.crown)

    def _whorl(self, sweep, forward=1.0):
        """The comb of hair worn as it falls: out of the crown's whorl, forward and across the brow on top, down the sides and the back."""
        b = self.b
        w = b.crown + np.array([-0.055, 0.012, 0.085])

        def comb(p):
            d = p - b.crown
            top = F.smoothstep(0.025, 0.075, d[:, 2])
            front = F.smoothstep(-0.06, 0.02, d[:, 0])
            out = unit((p - w) * np.array([1.0, 1.0, 0.35]))
            r = np.linalg.norm((p - w)[:, :2], axis=1)[:, None]                 # at the whorl itself the hair turns, and its middle is covered from behind
            turn = np.stack([-out[:, 1], out[:, 0], np.zeros(len(p))], 1)
            near = F.smoothstep(0.034, 0.008, r)
            out = unit(out * (1 - 0.6 * near) + turn * 0.8 * near + np.array([0.9, 0.0, 0.0]) * near * (p[:, :1] < w[0]))
            fwd = np.stack([np.full(len(p), 1.0 * forward), np.full(len(p), sweep), np.full(len(p), -0.05)], 1)
            side = np.stack([0.30 * np.ones(len(p)), 0.10 * np.sign(d[:, 1]), -np.ones(len(p))], 1)
            nape = np.stack([np.zeros(len(p)), -4.0 * d[:, 1], -np.ones(len(p))], 1)
            back = F.smoothstep(-0.02, -0.07, d[:, 0])
            low = side * (1 - back[:, None]) + nape * back[:, None]
            hi = out * (1 - 0.75 * front[:, None]) + unit(fwd) * 0.75 * front[:, None]
            return unit(hi * top[:, None] + low * (1 - top[:, None]))
        return comb

    def _tousled(self, k, vol, dens, part, columns):
        """Grown out and uncombed: volume on top, a fringe that falls across the brow, the sides over the tops of the ears, the nape tapering out."""
        deg = 180 / math.pi
        front = lambda az, el: F.smoothstep(78, 25, np.abs(az) * deg) * F.smoothstep(30, 46, el * deg)
        top = lambda az, el: F.smoothstep(25, 58, el * deg)
        nape = lambda az, el: F.smoothstep(6, -38, el * deg) * F.smoothstep(80, 115, np.abs(az) * deg)
        length = lambda a, b_: lambda az, el: k * (0.056 + a * top(az, el) + b_ * front(az, el)) * (1 - 0.62 * nape(az, el))
        lift = lambda s: lambda az, el: np.clip(s * vol * (0.15 + 0.32 * top(az, el) + 0.10 * front(az, el)) * (1 - 0.7 * nape(az, el)), 0, 0.9)
        r = 1 / math.sqrt(dens)
        fall = lambda az, el: 0.50 + 0.18 * top(az, el) - 0.18 * front(az, el)
        rear = lambda az, el: F.smoothstep(70, 120, np.abs(az) * deg) * F.smoothstep(-45, -5, el * deg)       # the back: longer, lying on itself, its ends thin
        long = lambda f_, a: lambda az, el: f_(az, el) + k * a * rear(az, el)
        flat = lambda f_: lambda az, el: f_(az, el) * (1 - 0.55 * rear(az, el))
        thin = (0.62, 0.10)
        L = [dict(radius=0.0068 * r, length=long(length(0.010, 0.0), 0.012), lift=flat(lift(0.50)), fall=fall, clear=(0.0008, 0.0030 * vol), width=0.0150, kinds=['dense'], clump=(0.016, 0.35), wave=(0.004, 22.0), columns=2, steps=6),
             dict(radius=0.0082 * r, length=long(length(0.040, 0.050), 0.018), lift=flat(lift(0.95)), fall=fall, clear=(0.0008, 0.0070 * vol), width=0.0140, kinds=['dense', 'medium'], columns=2, steps=8, taper=(0.62, 0.22)),
             dict(radius=0.0092 * r, length=long(length(0.050, 0.066), 0.026), lift=flat(lift(1.25)), fall=fall, clear=(0.0008, 0.0110 * vol), width=0.0125, kinds=['medium', 'loose'], wave=(0.009, 20.0), steps=9, taper=thin),
             dict(radius=0.0150 * r, length=long(length(0.058, 0.080), 0.030), lift=flat(lift(1.40)), fall=fall, clear=(0.0008, 0.0150 * vol), width=0.0110, kinds=['loose', 'wisp'], wave=(0.013, 20.0), clump=(0.02, 0.3), steps=9, taper=thin),
             # the fringe: heavier locks from the front of the crown that drop across the forehead
             dict(radius=0.0100 * r, length=lambda az, el: k * (0.095 + 0.055 * front(az, el)), lift=0.30 * vol, fall=0.30, clear=(0.0010, 0.0095 * vol), width=0.0130, kinds=['medium', 'medium', 'loose'],
                  wave=(0.012, 16.0), clump=(0.024, 0.75), steps=11, taper=(0.62, 0.14), where=lambda az, el: F.smoothstep(62, 40, np.abs(az) * deg) * F.smoothstep(33, 40, el * deg) * F.smoothstep(72, 60, el * deg))]
        return self._layers(L, self._whorl(-0.70), columns=columns)

    def _short(self, k, vol, dens, part, columns):
        deg = 180 / math.pi
        top = lambda az, el: F.smoothstep(25, 60, el * deg)
        length = lambda a: lambda az, el: k * (0.026 + a * top(az, el) - 0.010 * F.smoothstep(0, -40, el * deg))
        lift = lambda s: lambda az, el: np.clip(s * vol * (0.18 + 0.30 * top(az, el)), 0, 0.9)
        r = 1 / math.sqrt(dens)
        L = [dict(radius=0.0058 * r, length=length(0.008), lift=lift(0.6), fall=0.9, clear=(0.0006, 0.0025), width=0.0110, kinds=['dense'], clump=(0.012, 0.3), wave=(0.002, 30.0), steps=6),
             dict(radius=0.0064 * r, length=length(0.024), lift=lift(1.1), fall=0.9, clear=(0.0006, 0.0060 * vol), width=0.0100, kinds=['dense', 'medium'], clump=(0.012, 0.5), wave=(0.003, 30.0), steps=7),
             dict(radius=0.0105 * r, length=length(0.030), lift=lift(1.4), fall=0.9, clear=(0.0006, 0.0090 * vol), width=0.0090, kinds=['medium', 'loose'], clump=(0.012, 0.4), wave=(0.005, 30.0), steps=7)]
        return self._layers(L, self._whorl(-0.35 if part >= 0 else 0.35, 0.8), columns=columns)

    def _cropped(self, k, vol, dens, part, columns):
        r = 1 / math.sqrt(dens)
        L = [dict(radius=0.0042 * r, length=0.0075 * k, lift=0.35, fall=2.0, clear=(0.0003, 0.0010), width=0.0072, kinds=['crop'], clump=(0.01, 0.0), wave=(0.0, 30.0), steps=2, power=1.0),
             dict(radius=0.0044 * r, length=0.0105 * k, lift=0.62, fall=2.0, clear=(0.0003, 0.0030), width=0.0068, kinds=['crop'], clump=(0.01, 0.0), wave=(0.0006, 60.0), steps=2, power=1.0)]
        return self._layers(L, self._whorl(-0.2), columns=2)

    def _back(self, to, strength=1.0):
        """Everything combed back and towards one point (a tie, a bun)."""
        def comb(p):
            d = p - self.b.crown
            front = F.smoothstep(-0.02, 0.05, d[:, 0])[:, None]
            back = np.stack([-np.ones(len(p)), 0.10 * np.sign(d[:, 1]), 0.25 + 0 * p[:, 0]], 1)
            return unit(unit(to - p) * (1 - 0.65 * front) + unit(back) * 0.65 * front)
        return comb

    def _slicked(self, k, vol, dens, part, columns):
        to = self.b.crown + np.array([-0.10, 0.0, -0.075])
        dist = lambda az, el: 0.0
        deg = 180 / math.pi
        length = lambda a: lambda az, el: k * (0.045 + a * F.smoothstep(10, 60, el * deg))
        r = 1 / math.sqrt(dens)
        L = [dict(radius=0.0060 * r, length=length(0.03), lift=0.06, fall=1.4, clear=(0.0006, 0.0022), width=0.0130, kinds=['dense'], clump=(0.018, 0.3), wave=(0.0015, 25.0), roll=0.15),
             dict(radius=0.0072 * r, length=length(0.05), lift=0.16 * vol, fall=1.3, clear=(0.0006, 0.0050 * vol), width=0.0125, kinds=['dense', 'medium'], clump=(0.018, 0.5), wave=(0.002, 25.0), roll=0.18),
             dict(radius=0.0150 * r, length=length(0.055), lift=0.22 * vol, fall=1.2, clear=(0.0006, 0.0072 * vol), width=0.0105, kinds=['medium', 'loose'], clump=(0.018, 0.5), wave=(0.003, 25.0), roll=0.25)]
        return self._layers(L, self._back(to), columns=columns)

    def _tied(self, k, vol, dens, part, columns, to=None, name='hair'):
        """Combed back tight to a tie at the back of the head; the tail itself comes from tail()."""
        to = self.b.crown + np.array([-0.112, 0.0, -0.030]) if to is None else to
        self.tie = to
        r = 1 / math.sqrt(dens)
        sets = []
        for i, (rad, cl, wd, kinds, roll) in enumerate(((0.0062, 0.0024, 0.0130, ['dense'], 0.12), (0.0078, 0.0052, 0.0125, ['dense', 'medium'], 0.16), (0.017, 0.0072, 0.0100, ['medium', 'loose'], 0.3))):
            R = self.roots(self.masks['scalp'], rad * r, self.seed * 97 + i * 13 + 5, power=0.8)
            L = np.linalg.norm(R['p'] - to, axis=1) * 1.30 + 0.004
            C, N = self.grow(R, L, self._back(to), 0.10 * vol, 9.0, (0.0006, cl * vol), 12, 0.5)
            e = np.linspace(0, 1, C.shape[1])[None, :, None] ** 2.2
            C = C + (to + unit(C[:, -1:] - to) * 0.006 - C[:, -1:]) * e                      # every lock ends in the tie
            C = self.push(self.wave(C, 0.0016, 24.0, self.seed + i), (0.0006, cl * vol * 0.8))
            _, nn, _ = self.close(C.reshape(-1, 3))
            sets.append(self.cards(R, C, nn.reshape(C.shape), np.full(len(L), wd), kinds, self.seed * 3 + i, roll=roll, columns=columns, axis=self.b.crown, taper=(0.65, 0.45)))
        p = self.part(sets, name)
        print('groom', self.name, name, 'strips', sum(len(s['R']['p']) for s in sets), 'tris', len(p.tri))
        return [p]

    def _loose(self, k, vol, dens, part, columns):
        """Long hair hanging open, parted, over the shoulders: length is the hair's in metres."""
        deg = 180 / math.pi
        r = 1 / math.sqrt(dens)
        b = self.b

        def comb(p):
            d = p - b.crown
            s = np.where(d[:, 1] > part * 0.05, 1.0, -1.0)
            top = F.smoothstep(0.03, 0.09, d[:, 2])[:, None]
            across = np.stack([-0.35 * np.ones(len(p)), s, -0.1 * np.ones(len(p))], 1)
            down = np.stack([-0.30 * F.smoothstep(-0.02, 0.07, d[:, 0]), 0.05 * s, -np.ones(len(p))], 1)
            return unit(unit(across) * top + unit(down) * (1 - top))
        length = lambda a: lambda az, el: k * (0.80 + a) * (1.0 + 0.25 * F.smoothstep(20, 70, el * deg))
        L = [dict(radius=0.0064 * r, length=lambda az, el: np.minimum(0.10, k), lift=0.10, fall=0.8, clear=(0.0006, 0.003), width=0.0140, kinds=['dense'], clump=(0.018, 0.3), wave=(0.002, 20.0), roll=0.15),
             dict(radius=0.0092 * r, length=length(0.0), lift=0.22 * vol, fall=0.35, clear=(0.0006, 0.007 * vol), width=0.0165, kinds=['dense', 'medium'], wave=(0.012, 9.0), steps=18, clump=(0.022, 0.6)),
             dict(radius=0.0110 * r, length=length(0.12), lift=0.30 * vol, fall=0.35, clear=(0.0006, 0.013 * vol), width=0.0155, kinds=['medium', 'loose'], wave=(0.016, 9.0), steps=18, clump=(0.024, 0.6)),
             dict(radius=0.0220 * r, length=length(0.18), lift=0.36 * vol, fall=0.35, clear=(0.0006, 0.018 * vol), width=0.0130, kinds=['loose', 'wisp'], wave=(0.022, 9.0), steps=18, clump=(0.024, 0.3))]
        return self._layers(L, comb, columns=columns, hang=True)

    def _pinned(self, k, vol, dens, part, columns):
        """Combed back and up into a bun."""
        to = self.b.crown + np.array([-0.108, 0.0, 0.022])
        out = self._tied(k, vol, dens, part, columns, to)
        R = 0.034 * (0.8 + 0.2 * vol)
        c = to + np.array([-0.020, 0, 0.002])
        n, m = 150, 14
        rng = np.random.default_rng(self.seed + 5)
        i = np.arange(n)
        C = np.zeros((n, m, 3))
        t = np.linspace(0, 1, m)
        a0 = i / n * 2 * math.pi * 7.0
        tilt = rng.uniform(-1.0, 1.0, n)
        for j in range(m):                                                                # locks wound round the bun's axis (it points back)
            a = a0 + 2.6 * t[j] * (1 + 0.2 * tilt)
            rr = R * np.sqrt(np.clip(1 - (0.92 * tilt) ** 2, 0.05, 1)) * (1 + 0.05 * np.sin(3 * a))
            C[:, j] = c + np.stack([-0.72 * R * 0.92 * tilt, rr * np.cos(a), rr * np.sin(a)], 1)
        N = unit(C - c)
        tri = np.repeat(self.near[self.tree.query(to[None])[1]], n)
        root = dict(p=C[:, 0], n=N[:, 0], tri=np.stack([tri, tri, tri], 1), bary=np.tile([1.0, 0, 0], (n, 1)), m=np.ones(n))
        s = self.cards(root, C, N, 0.0125, ['dense', 'medium'], self.seed + 9, roll=0.12, columns=columns, taper=(0.8, 0.6))
        return out + [self.part([s], 'bun')]

    def _tonsure(self, k, vol, dens, part, columns):
        """The monk's ring: short hair with the crown shaved."""
        d = self.v - self.b.crown
        el = np.arctan2(d[:, 2], np.hypot(d[:, 0] + 0.01, d[:, 1])) * 180 / math.pi
        mask = self.masks['scalp'] * F.smoothstep(58, 48, el + 8 * (F.fbm(self.v * 70, 3) - 0.5))
        r = 1 / math.sqrt(dens)
        L = [dict(radius=0.0056 * r, length=0.024 * k, lift=0.12, fall=1.0, clear=(0.0006, 0.0024), width=0.0105, kinds=['dense'], clump=(0.012, 0.3), wave=(0.002, 30.0), steps=6),
             dict(radius=0.0072 * r, length=0.030 * k, lift=0.32 * vol, fall=0.9, clear=(0.0006, 0.0052 * vol), width=0.0095, kinds=['medium', 'loose'], clump=(0.012, 0.5), wave=(0.004, 30.0), steps=6)]
        return self._layers(L, self._whorl(-0.1, 0.35), columns=columns, mask=mask)

    def tail(self, length=0.25, radius=0.016, braid=False, n=90, columns=3):
        """The tail behind a tie (tied, pinned): loose, or a three-strand braid. It lies on the back, off the skin by its own radius."""
        b = self.b
        m = max(14, int(length / 0.012))
        p = self.tie.copy()
        d = np.array([-0.75, 0.0, -0.45])
        axis = [p.copy()]
        for k in range(m - 1):
            d = unit(d * 0.72 + np.array([0, 0, -1.0]) * 0.28)
            q = p + d * (length / (m - 1))
            for _ in range(3):
                sd, nn, _ = self.close(q[None])
                q = q + nn[0] * max(0.0, radius * 0.9 + 0.002 - sd[0])
            d = unit(q - p)
            p = q
            axis.append(p.copy())
        A = np.array(axis)
        T = unit(np.gradient(A, axis=0))
        _, nn, idx = self.close(A)
        O = unit(nn - T * (nn * T).sum(1, keepdims=True))
        B = np.cross(T, O)
        s = np.linspace(0, 1, m)
        rng = np.random.default_rng(self.seed + 21)
        C, N = [], []
        env = radius * np.interp(s, [0, 0.12, 0.75, 1], [0.55, 1.0, 0.8, 0.25])
        for i in range(n):
            if braid:
                j = i % 3
                turns = length / (radius * 5.2)
                ph = 2 * math.pi * (turns * s + j / 3)
                cx, cy = np.sin(ph) * 0.62, np.sin(2 * ph) * 0.30                              # the figure of eight of a flat braid
                a = 2 * math.pi * rng.random() + 1.5 * s
                rr = 0.46 * np.sqrt(rng.random() * 0.4 + 0.6)
                x, y = (cx + rr * np.cos(a)) * env, (cy + rr * np.sin(a)) * env
                C.append(A + B * x[:, None] + O * y[:, None])
                N.append(unit(B * np.cos(a)[:, None] + O * np.sin(a)[:, None]))
            else:
                a = 2 * math.pi * rng.random() + 0.5 * s * rng.normal()
                rr = (0.35 + 0.65 * math.sqrt(rng.random()))
                fl = 1 + 0.5 * s * rng.normal()
                x, y = rr * np.cos(a) * env * fl, 0.75 * rr * np.sin(a) * env
                C.append(A + B * x[:, None] + O * y[:, None])
                N.append(unit(B * np.cos(a)[:, None] + O * np.sin(a)[:, None]))
        C, N = np.array(C), np.array(N)
        if not braid:
            C = self.push(self.wave(C, 0.010 * length / 0.25, 12.0, self.seed + 3), (0.0, 0.003))
        i0 = self.near[self.tree.query(self.tie[None])[1]]
        R = dict(p=C[:, 0], n=N[:, 0], tri=np.repeat(i0[:, None], 3, 1).repeat(n, 0), bary=np.tile([1.0, 0, 0], (n, 1)), m=np.ones(n))
        st = self.cards(R, C, N, 0.0105 if braid else 0.013, ['dense', 'medium'] if braid else ['dense', 'medium', 'medium', 'loose'], self.seed + 31, roll=0.10 if braid else 0.3,
                        columns=columns, taper=(0.8, 0.4))
        return [self.part([st], 'braid' if braid else 'tail', hang=True)]

    # -------------------------------------------------- brows, beards, lashes
    def brows(self, thick=1.0, length=0.0088, dense=1.0):
        """Two brows on the brow ridge: hairs rise at the inner end and lie down outwards."""
        b = self.b
        mask = np.zeros(len(self.v))
        for e, s in zip(b.eye, (1, -1)):
            d = self.v - e
            x = d[:, 1] * s                                           # from the inner end (negative) out to the temple
            arc = 0.0172 + 0.0030 * np.interp(x, [-0.018, 0.004, 0.013, 0.027], [-0.45, 0.45, 0.80, -0.75])
            half = np.interp(x, [-0.020, -0.013, 0.004, 0.016, 0.029], [0.0026, 0.0040, 0.0037, 0.0026, 0.0010]) * thick
            m = F.smoothstep(half * 1.45, half * 0.6, np.abs(d[:, 2] - arc)) * F.smoothstep(-0.0215, -0.0165, x) * F.smoothstep(0.0305, 0.0225, x) * (d[:, 0] > 0)
            mask = np.maximum(mask, m)
        # the surface is coarse here: sample densely and weigh every point by the smooth mask itself
        R = self.roots(np.where(self.masks['brow'] > 0.02, 1.0, 0.0), 0.0016 / math.sqrt(dense), self.seed + 41, floor=0.05)
        keep, dirs = np.zeros(len(R['p'])), np.zeros((len(R['p']), 3))
        for e, s in zip(b.eye, (1, -1)):
            d = R['p'] - e
            x = d[:, 1] * s
            on = np.abs(x) < 0.034
            arc = 0.0172 + 0.0030 * np.interp(x, [-0.018, 0.004, 0.013, 0.027], [-0.45, 0.45, 0.80, -0.75])
            half = np.interp(x, [-0.020, -0.013, 0.004, 0.016, 0.029], [0.0026, 0.0040, 0.0037, 0.0026, 0.0010]) * thick
            off = d[:, 2] - arc
            m = F.smoothstep(half * 1.35, half * 0.7, np.abs(off)) * F.smoothstep(-0.0215, -0.0165, x) * F.smoothstep(0.0305, 0.0225, x) * on * (d[:, 0] > 0)
            up = np.interp(x, [-0.02, -0.010, 0.004, 0.02], [1.5, 0.75, 0.20, -0.35]) - 0.9 * np.clip(off / 0.003, -1, 1) * F.smoothstep(-0.012, 0.0, x)
            dd = np.stack([np.zeros(len(x)), np.full(len(x), float(s)), up], 1)
            keep = np.where(m > keep, m, keep)
            dirs = np.where((m > 0)[:, None], dd, dirs)
        rng = np.random.default_rng(self.seed + 42)
        k = rng.random(len(keep)) < keep
        R = {a: v[k] for a, v in R.items()}
        dirs = dirs[k] + rng.normal(0, 0.16, (int(k.sum()), 3))
        L = length * rng.uniform(0.7, 1.1, len(dirs))
        C, _ = self.grow(R, L, lambda p: dirs, 0.20, 9.0, (0.0001, 0.0008), 3, 0.5)
        _, nn, _ = self.close(C.reshape(-1, 3))
        s = self.cards(R, C, nn.reshape(C.shape), 0.0024, ['brow'], self.seed + 43, roll=0.25, columns=2, taper=(0.8, 0.6), round_=0.85)
        return [self.part([s], 'brows', morph=True, cutoff=0.3)]

    def beard(self, style='full', length=0.03, dense=1.0, columns=2):
        """style: full, trimmed (short, sharp edges), mustache, goatee. length: metres at the chin."""
        b = self.b
        p = self.v
        y = np.abs(p[:, 1] - b.mouth[1])
        m = self.masks['beard'].copy()
        lip = p[:, 2] > b.mouth[2] - 0.001
        stache = lip & (y < 0.036) & (p[:, 0] > b.mouth[0] - 0.035)
        if style == 'mustache':
            m = m * stache
        elif style == 'goatee':
            m = m * np.maximum(stache * 1.0, F.smoothstep(0.030, 0.022, y) * (p[:, 0] > b.mouth[0] - 0.05))
        r = 1 / math.sqrt(dense)
        front = lambda q: F.smoothstep(b.ear[0][0] + 0.02, b.mouth[0] - 0.01, q[:, 0])

        def comb(q):
            d = q - b.mouth
            yy = d[:, 1]
            up = (d[:, 2] > 0.0) & (np.abs(yy) < 0.04) & (q[:, 0] > b.mouth[0] - 0.035)
            mo = np.stack([0.15 * np.ones(len(q)), np.sign(yy) * (0.35 + np.minimum(np.abs(yy) / 0.012, 1.2)), -0.75 * np.ones(len(q))], 1)
            be = np.stack([0.35 * front(q), -0.6 * yy / 0.06 * (d[:, 2] < -0.03), -np.ones(len(q))], 1)
            return unit(np.where(up[:, None], mo, be))
        sets = []
        long = length > 0.02
        for i, (rad, kl, lift, cl, wd) in enumerate(((0.0034, 0.65, 0.25, 0.0014, 0.0068), (0.0040, 0.95, 0.45, 0.0035, 0.0072), (0.0085, 1.1, 0.55, 0.0055, 0.0068))):
            R = self.roots(m, rad * r * (1.25 if long else 1.0), self.seed * 11 + i * 7 + 60, floor=0.10)
            rng = np.random.default_rng(self.seed + 70 + i)
            q = R['p']
            chin = F.smoothstep(0.055, 0.0, np.abs(q[:, 1])) * front(q) * F.smoothstep(b.mouth[2] - 0.004, b.mouth[2] - 0.016, q[:, 2])
            onlip = (q[:, 2] > b.mouth[2]) & (q[:, 0] > b.mouth[0] - 0.035)
            base = min(length, 0.009 + 0.25 * length)
            L = np.where(onlip, np.clip(length * 0.7, 0.007, 0.020), base + (length - base) * chin ** 0.8) * kl * rng.uniform(0.75, 1.2, len(q))
            steps = 3 if length < 0.02 else 10
            C, _ = self.grow(R, L, comb, lift * (0.7 if onlip.any() and style == 'mustache' else 1.0), 1.6 if not long else 0.6, (0.0002, cl), steps, 0.4)
            if long:
                C = self.clump(C, 0.012, 0.55, self.seed + 80 + i)
            C = self.wave(C, min(0.0018 + 0.05 * length, 0.007), 55.0 if not long else 28.0, self.seed + 90 + i)
            C = self.push(C, (0.0002, cl))
            _, nn, _ = self.close(C.reshape(-1, 3))
            sets.append(self.cards(R, C, nn.reshape(C.shape), wd * (1.5 if long else 1.0), ['beard'] if not long else ['beard', 'medium', 'loose'], self.seed + 100 + i, roll=0.4, columns=columns,
                                   taper=(0.75, 0.5)))
        p = self.part(sets, 'beard', morph=True)
        print('groom', self.name, 'beard', style, 'strips', sum(len(s['R']['p']) for s in sets), 'tris', len(p.tri))
        return [p]

    def lashes(self, upper=0.0085, lower=0.0050):
        """Lashes along the lids, from the lash helpers of the base mesh (their root edge lies on the lid)."""
        q = H.Proxy(self.b, H.system('eyelashes', 'eyelashes01', 'eyelashes01.mhclo'))
        part, _ = K._proxy_part(self.b, q.path, f'{self.name}_lashes', dict(name='M_Lashes', base=q.texture, factor=(0.35, 0.3, 0.28), alpha='BLEND', rough=0.7, double=True, kind='hair'))
        d, n, i = self.close(part.v)
        foot = self.v[i]
        off = part.v - foot
        r = np.linalg.norm(off, axis=1)
        up = part.v[:, 2] > np.array(self.b.eye)[:, 2].mean() - 0.001
        far = np.maximum(r[up].max() if up.any() else 1, 1e-6), np.maximum(r[~up].max() if (~up).any() else 1, 1e-6)
        k = np.where(up, min(1.0, upper / far[0]), min(1.0, lower / far[1]))
        part.v = foot + off * k[:, None]
        return [part]

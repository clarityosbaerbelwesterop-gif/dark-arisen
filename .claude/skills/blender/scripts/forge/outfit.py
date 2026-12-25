"""People, part 7: finished clothes. The draped garments become what the game loads: one low mesh and one texture set per person.

Outfit.add() takes garments in the order of dressing, with a look; solid() takes buttons, buckles and soles. parts() then
1. presses every layer under the next (tailor.tuck) and drops what nobody can see, on the clothes and on the body (visible());
2. takes the low mesh straight from the first subdivision level, whose vertices lie on the draped cloth, and turns its open edges in, so cloth has thickness;
3. packs the visible panels into one atlas at one scale, and works out every texel: the folds as a normal map, seams with stitches and puckers, hems,
   weave, wear on the ridges, dirt in the valleys and at the hems, light lost in the folds.

Colours are sRGB, sizes metres.
"""
import math
import os

import bpy
import numpy as np
import scipy.sparse as sp
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from scipy import ndimage
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import ConvexHull, cKDTree

import cloth as C
import forge as F
import jit
import human as H
import skin as K
import tailor as T
from tailor import unit

# rough: roughness; fold: thickness of a doubled edge; hem: its width; step: how much of a fold shows beside it; pucker: waves along a seam;
# seam: plain (pressed open: a fine line), felled (one side laid over the other and stitched down), lapped (leather: a cut edge, two rows of thread);
# streak: how uneven the threads are (warp, weft); fuzz: isotropic grain; twill
SURFACE = {
    'linen': dict(rough=0.86, fold=0.0009, hem=0.012, step=0.00045, pucker=0.0008, seam='felled', streak=(0.16, 0.13), fuzz=0.05, twill=0.0, crinkle=0.00022),
    'cotton': dict(rough=0.84, fold=0.0008, hem=0.012, step=0.00040, pucker=0.0007, seam='felled', streak=(0.07, 0.06), fuzz=0.05, twill=0.0, crinkle=0.00015),
    'silk': dict(rough=0.42, fold=0.0005, hem=0.006, step=0.00022, pucker=0.0006, seam='plain', streak=(0.05, 0.02), fuzz=0.02, twill=0.0, crinkle=0.00005),
    'wool': dict(rough=0.93, fold=0.0018, hem=0.007, step=0.00060, pucker=0.0002, seam='plain', streak=(0.05, 0.05), fuzz=0.16, twill=0.05, crinkle=0.0),
    'canvas': dict(rough=0.88, fold=0.0014, hem=0.018, step=0.00075, pucker=0.0006, seam='felled', streak=(0.10, 0.10), fuzz=0.06, twill=0.12, crinkle=0.00016),
    'leather': dict(rough=0.52, fold=0.0012, hem=0.006, step=0.00080, pucker=0.0, seam='lapped', streak=(0.0, 0.0), fuzz=0.05, twill=0.0, crinkle=0.0),
}
SURFACE['sole leather'] = SURFACE['leather']
SWATCHES = {'brass': ((0.74, 0.58, 0.30), 0.32, 1.0), 'iron': ((0.36, 0.35, 0.34), 0.48, 1.0), 'steel': ((0.62, 0.62, 0.62), 0.28, 1.0), 'gold': ((0.86, 0.66, 0.30), 0.26, 1.0),
            'silver': ((0.80, 0.79, 0.76), 0.28, 1.0), 'sole': ((0.13, 0.085, 0.06), 0.62, 0.0), 'wood': ((0.30, 0.20, 0.12), 0.60, 0.0), 'bone': ((0.84, 0.79, 0.68), 0.45, 0.0),
            'black': ((0.05, 0.05, 0.05), 0.55, 0.0)}
TILE = 0.06                                                 # metres a swatch shows


def hemisphere(n=22, floor=0.12):
    i = np.arange(n) + 0.5
    z = 1 - (1 - floor) * i / n
    a = i * math.pi * (3 - math.sqrt(5))
    r = np.sqrt(1 - z * z)
    return np.stack([r * np.cos(a), r * np.sin(a), z], 1)


def escapes(tree, p, n, dirs, reach=0.30, off=0.0012):
    """Which points see the open: at least one ray gets away without meeting cloth."""
    t = unit(np.cross(n, np.where(np.abs(n[:, 2:3]) < 0.9, [[0, 0, 1.0]], [[1.0, 0, 0]])))
    b = np.cross(n, t)
    out = np.zeros(len(p), bool)
    for i in range(len(p)):
        o = Vector(p[i] + n[i] * off)
        for d in dirs:
            if tree.ray_cast(o, Vector(t[i] * d[0] + b[i] * d[1] + n[i] * d[2]), reach)[0] is None:
                out[i] = True
                break
    return out


def edges_of(q):
    """Undirected edges of quads: (sorted pairs, face, corner) for all four corners of every face."""
    e = np.stack([q, np.roll(q, -1, 1)], 2).reshape(-1, 2)
    return np.sort(e, 1), np.repeat(np.arange(len(q)), 4), e


class Outfit:
    def __init__(self, fit, name, out, size=2048, seed=1, peek=0.07):
        """peek: how far (m, along the skin) one can look into an opening. Skin further inside is left out of the game's body: it is not there to come through."""
        self.f, self.b, self.name, self.out, self.size, self.seed, self.peek = fit, fit.b, name, out, size, seed, peek
        self.g, self.look, self.solids = [], [], []

    def add(self, garment, plan=None, **look):
        """Drape a garment (unless it is) and take it into the outfit. look: color, pattern, pattern_color, wear, dirt, rough, thread (colour of the stitches)."""
        if getattr(garment, 'x', None) is None:
            garment.build(3)
            garment.drape(plan or garment.plan or (T.STRIP_PLAN if garment.parent is not None else T.PLAN))
            garment.wear()
        self.g.append(garment)
        self.look.append(dict(dict(color=(0.5, 0.5, 0.5), pattern=None, pattern_color=(0.2, 0.2, 0.3), wear=0.3, dirt=0.3, rough=None, thread=None), **look))
        return garment

    # -------------------------------------------------- hard parts
    def solid(self, v, faces, swatch, rigid=True, smooth=True, at=None):
        """A hard part in rest pose. It moves with the cloth or body nearest to its middle (rigid; at: to this point instead) or to each vertex. swatch: name in SWATCHES."""
        self.solids.append((np.asarray(v, float), [tuple(f) for f in faces], swatch, rigid, smooth, at))

    def on(self, garment, y, z, side=1.0):
        """The point of a garment seen from the front (side 1) or back (-1) at y, z: (position, normal)."""
        t = BVHTree.FromPolygons(garment.x.tolist(), garment.tri.tolist())
        h, n, _, _ = t.ray_cast(Vector((side * 0.6, y, z)), Vector((-side, 0, 0)), 1.2)
        if h is None:
            return None
        ring = garment.x[(np.abs(garment.x[:, 2] - z) < 0.012) & (garment.p.a['arms'].max() < 0.5 or np.abs(garment.x[:, 1]) < 0.16), 0]
        if (h[0] - 0.5 * (ring.min() + ring.max())) * side < 0:                       # through the neck opening onto the inside of the other half
            return None
        n = np.array(n)
        return np.array(h), n * (1 if n[0] * side > 0 else -1)

    def buttons(self, garment, z0, z1, count, y=-0.007, r=0.0075, swatch='brass'):
        top = [z for z in np.linspace(z0, z1, 60) if self.on(garment, y, z) is not None]
        if not top:
            raise SystemExit(f'outfit: {garment.name} has no front to put buttons on between {z0:.2f} and {z1:.2f}')
        z1 = min(z1, max(top) - 1.6 * r)                                             # the last one just below the opening
        for z in np.linspace(z0, z1, count):
            hit = self.on(garment, y, z)
            if hit is None:
                raise SystemExit(f'outfit: no cloth of {garment.name} under a button at {z:.3f}')
            p, n = hit
            u = unit(np.cross([0, 0, 1.0], n))
            w = np.cross(n, u)
            prof = [(0.45, -0.0005), (0.62, 0.0012), (1.0, 0.0016), (1.0, 0.0026), (0.90, 0.0031), (0.80, 0.0028), (0.45, 0.0040), (0.0, 0.0044)]
            m, V, fs = 14, [], []
            for k in range(m):
                a = 2 * math.pi * k / m
                for q, h in prof:
                    V.append(p + (u * math.cos(a) + w * math.sin(a)) * q * r + n * h)
            c = len(prof)
            for k in range(m):
                j = (k + 1) % m
                for i in range(c - 1):
                    fs.append((k * c + i, j * c + i, j * c + i + 1, k * c + i + 1))
            self.solid(V, fs, swatch)

    def soles(self, boots, swatch='sole', welt=0.0030, thick=0.010, heel=0.27):
        """Welted soles with a heel block under a pair of boots."""
        foot = boots.foot
        for k in (0, 1):
            s1 = 1 if k == 0 else -1
            x = boots.x[(boots.x[:, 1] * s1 > 0) & (boots.x[:, 2] < 0.10)]
            s = foot.along(x)
            x = x[x[:, 2] < foot.top(s) + 0.020]
            h = x[ConvexHull(x[:, :2]).vertices][:, :2]
            c = h.mean(0)
            d = np.linalg.norm(np.roll(h, -1, 0) - h, axis=1)
            cum = np.concatenate([[0], np.cumsum(d)])
            hh = np.vstack([h, h[:1]])
            m = 44
            u = np.linspace(0, cum[-1], m, endpoint=False)
            o = np.stack([np.interp(u, cum, hh[:, a]) for a in (0, 1)], 1)
            for _ in range(4):
                o = 0.5 * o + 0.25 * (np.roll(o, 1, 0) + np.roll(o, -1, 0))
            t = unit(np.roll(o, -1, 0) - np.roll(o, 1, 0))
            nn = np.stack([t[:, 1], -t[:, 0]], 1)                                   # the hull runs counter-clockwise: outward
            P3 = lambda q, z: np.concatenate([q, np.broadcast_to(z, (len(q),))[:, None]], 1)
            sv = foot.along(P3(o, 0.0) + [0, 1e-9 * s1, 0])
            waist = np.exp(-((sv - 0.42) / 0.13) ** 2) * 0.006                       # drawn in under the arch
            o = o - nn * waist[:, None]
            top = foot.top(sv)
            low = np.maximum(top - thick, 0.0)
            R = [P3(o - nn * 0.004, top + 0.0018), P3(o + nn * welt, top + 0.0018), P3(o + nn * (welt + 0.0006), top - 0.0012), P3(o + nn * welt * 0.6, low + 0.0008), P3(o + nn * welt * 0.2, low)]
            V, fs = [np.concatenate(R)], []
            for r in range(len(R) - 1):
                for i in range(m):
                    j = (i + 1) % m
                    fs.append((r * m + i, (r + 1) * m + i, (r + 1) * m + j, r * m + j))
            n = len(R) * m
            V.append(P3(c[None], float(np.interp(0.5, np.sort(sv), low[np.argsort(sv)]))))
            fs += [((len(R) - 1) * m + (i + 1) % m, (len(R) - 1) * m + i, n) for i in range(m)]
            n += 1
            on = sv < heel                                                            # the heel: the back of the outline, closed in front
            i0 = np.nonzero(on & ~np.roll(on, 1))[0][0]
            idx = [(i0 + i) % m for i in range(int(on.sum()))]
            q = o[idx] + nn[idx] * welt * 0.3
            cq = q.mean(0)
            mh = len(q)
            z0 = low[idx] + 0.001
            for z, inset in ((z0, 1.0), (z0 * 0.5, 0.965), (np.zeros(mh), 0.95)):
                V.append(P3(cq + (q - cq) * inset, z))
            for r in range(2):
                for i in range(mh):
                    j = (i + 1) % mh
                    fs.append((n + r * mh + i, n + (r + 1) * mh + i, n + (r + 1) * mh + j, n + r * mh + j))
            fs.append(tuple(n + 2 * mh + i for i in range(mh))[::-1])
            self.solid(np.concatenate(V), fs, swatch, rigid=False, smooth=False)

    def buckle(self, belt, height, swatch='brass', y=0.0, wide=0.052, tail=0.13):
        """A frame buckle in front of a belt, its prong, and the end of the belt pushed through."""
        z = belt.at_z
        hit = self.on(belt, y, z)
        p, n = hit
        n = unit(n * [1, 1, 0])
        u, w = np.cross([0, 0, 1.0], n), np.array([0, 0, 1.0])                        # u: to the person's left
        a, b, r = wide / 2, height / 2 + 0.006, 0.0028
        path = []
        for cx, cz, a0 in ((a, b, 0), (-a, b, 90), (-a, -b, 180), (a, -b, 270)):
            for q in (0, 30, 60, 90):
                g = math.radians(a0 + q)
                sx, sz = math.copysign(a - 0.007, cx), math.copysign(b - 0.007, cz)
                path.append(p + u * (sx + 0.007 * math.cos(g)) + w * (sz + 0.007 * math.sin(g)) + n * 0.0045)
        self._wire(np.array(path), r, swatch, True, n)
        self._wire(np.array([p + w * (b - 0.002) * k + n * 0.0040 - u * 0.004 for k in (-1, -0.3, 0.3, 1)]), 0.0018, swatch, False, n)
        self._wire(np.array([p + u * k + n * d for k, d in ((-0.004, 0.0065), (0.010, 0.0082), (a - 0.001, 0.0082), (a + 0.004, 0.0074))]), 0.0017, swatch, False, n)
        ys = np.linspace(-0.012, tail, 12)
        row = []
        for q in ys:
            h = self.on(belt, y + q, z)
            if h is None:
                break
            row.append((h[0], unit(h[1] * [1, 1, 0])))
        if len(row) > 4:
            V, fs, m = [], [], len(row)
            for i, (c, nn) in enumerate(row):
                t = 1.0 if i < m - 2 else (0.92 if i == m - 2 else 0.45)
                off = 0.0036 if i > 1 else 0.0022
                for s, d in ((-1, 0.0), (-1, 1.0), (1, 1.0), (1, 0.0)):
                    V.append(c + w * s * (height / 2 - 0.003) * t + nn * (off - 0.0014 + 0.0026 * d))
            for i in range(m - 1):
                for k in range(3):
                    fs.append((i * 4 + k, i * 4 + k + 1, (i + 1) * 4 + k + 1, (i + 1) * 4 + k))
            fs.append(tuple((m - 1) * 4 + k for k in (0, 1, 2, 3)))
            c0 = np.mean([V[i] for i in fs[4]], 0)
            nf = np.cross(np.array(V[fs[1][1]]) - V[fs[1][0]], np.array(V[fs[1][2]]) - V[fs[1][0]])
            if nf @ row[0][1] < 0:
                fs = [f[::-1] for f in fs]
            self.solid(V, fs, 'belt', rigid=False, smooth=False)

    def _wire(self, path, r, swatch, closed, normal, seg=8):
        m = len(path)
        V, fs = [], []
        for i in range(m):
            a, b = path[(i - 1) % m if closed else max(i - 1, 0)], path[(i + 1) % m if closed else min(i + 1, m - 1)]
            t = unit(b - a)
            s = unit(np.cross(t, normal))
            for k in range(seg):
                g = 2 * math.pi * k / seg
                V.append(path[i] + (s * math.cos(g) + np.cross(s, t) * math.sin(g)) * r)
        for i in range(m if closed else m - 1):
            j = (i + 1) % m
            for k in range(seg):
                fs.append((i * seg + k, i * seg + (k + 1) % seg, j * seg + (k + 1) % seg, j * seg + k))
        if not closed:
            fs += [tuple(range(seg))[::-1], tuple((m - 1) * seg + k for k in range(seg))]
        self.solid(np.array(V), fs, swatch)

    # -------------------------------------------------- what can be seen
    def settle(self):
        if getattr(self, 'seen', None) is not None:
            return self
        T.tuck(self.g, self.f.skin_field, gap=0.0016)
        self._press_low()
        self._bind()
        field = self.f.skin_field.copy()                                        # light, measured between the layers as they lie now; what is
        for g in self.g[::-1]:                                                  # underneath never shades what is on top of it
            field.add(g.x, g.tri, C.FABRICS[g.fabric]['thick'] * 0.5 + 0.0002)
            g.ao = field.occlusion(g.x, C.vertex_normals(g.x, g.tri), 0.055, 32)
        V, tri, k = [], [], 0
        for g in self.g:
            V.append(g.x)
            tri.append(g.tri + k)
            k += len(g.x)
        tree = BVHTree.FromPolygons(np.concatenate(V).tolist(), np.concatenate(tri).tolist())
        dirs = hemisphere()
        self.seen, self.low = [], []
        for g in self.g:
            L = g.levels[0]
            n1 = L['S'].shape[0]
            nrm = C.vertex_normals(g.x, g.tri)
            q = L['q']
            v = escapes(tree, g.x[:n1], nrm[:n1], dirs) | (escapes(tree, g.x[:n1], -nrm[:n1], dirs[:8]) & (g.parent is not None))
            f = v[q].any(1)
            for _ in range(3):                                                 # and what comes out from under an edge when somebody moves
                w = np.zeros(n1, bool)
                w[q[f].ravel()] = True
                f = w[q].any(1)
            self.seen.append(f)
            print(f'  {g.name}: {f.mean() * 100:.0f}% of the cloth can be seen')
        B = H.base()
        faces = [[i for i, _ in B.faces[j]] for j in B.groups['body']]
        used = np.unique(np.concatenate(faces))
        nb = C.vertex_normals(self.b.v, K.triangulate(faces))
        v, bare = np.zeros(len(self.b.v), bool), np.zeros(len(self.b.v), bool)
        v[used] = escapes(tree, self.b.v[used], nb[used], dirs, off=-0.004)       # from inside: where cloth lies tight, it can be a hair under the skin
        bare[used] = escapes(tree, self.b.v[used], nb[used], np.array([[0, 0, 1.0]]), reach=2.0, off=-0.004)
        e = np.concatenate([np.stack([f, np.roll(f, -1)], 1) for f in map(np.array, faces)])
        way = sp.csr_matrix((np.linalg.norm(self.b.v[e[:, 0]] - self.b.v[e[:, 1]], axis=1) / 2 + 1e-6, (e[:, 0], e[:, 1])), (len(v), len(v)))
        v &= dijkstra(way + way.T, indices=np.nonzero(bare)[0], min_only=True, limit=self.peek + 0.03) < self.peek
        open_ = v.astype(float)
        w = v.copy()
        for f in faces:
            if v[f].any():
                w[f] = True
        v = w
        for g in self.g:                                                        # a foot in a boot has given way to the sole; nobody may meet it there
            if g.name == 'boots':
                v &= ~((self.b.leg_t > 1.9) & (self.b.region['leg'] + self.b.region['foot'] > 0.5))
        self.body_seen = np.array([v[f].all() if (self.b.leg_t[f] > 1.9).any() and (self.b.region['foot'][f] > 0.2).any() else v[f].any() for f in faces])
        near = np.zeros(len(v))                                                 # what only shows when somebody moves lies a little deeper than it would
        cnt = np.zeros(len(v))
        for f in faces:
            near[f] += open_[f].mean()
            cnt[f] += 1
        near = np.maximum(near / np.maximum(cnt, 1), open_)
        self.body_in = 0.005 * (1 - F.smoothstep(0.0, 0.5, near)) * v
        # the skin is the lowest layer: under cloth it moves as the cloth over it does, and that runs out softly into the open skin
        b = self.b
        diff, hold = np.zeros_like(np.asarray(b.w, float)), v & (open_ < 0.5)
        hold = np.nonzero(hold)[0]
        diff[hold] = self.bones(b.v[hold], np.clip(b.region['arm'] + b.region['hand'], 0, 1)[hold], np.clip(b.region['leg'] + b.region['foot'], 0, 1)[hold]) - b.w[hold]
        hold = np.isin(np.arange(len(v)), hold)
        e = np.concatenate([np.stack([f, np.roll(f, -1)], 1) for f in map(np.array, faces)])
        A = sp.csr_matrix((np.ones(2 * len(e)), (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), (len(v), len(v)))
        A = sp.diags(1 / np.maximum(np.asarray(A.sum(1)).ravel(), 1)) @ A
        for _ in range(4):
            diff[~hold] = ((A @ diff) * 0.85)[~hold]
        self.body_w = np.maximum(b.w + diff, 0)
        self.body_w = (self.body_w / np.maximum(self.body_w.sum(1, keepdims=True), 1e-9)).astype(np.float32)
        print(f'  body: {self.body_seen.mean() * 100:.0f}% of the skin can be seen')
        return self

    def bones(self, x, arms, legs, near=160, soft=0.028):
        """Bone weights as a smooth field in space: the skin around the place, evened out over a few centimetres. Every layer reads the same field, so
        what lies on one another moves as one and nothing comes through. arms, legs: which limb the point belongs to; a sleeve beside the trunk
        does not listen to the trunk, a trouser leg not to the other leg. soft: how widely (m) it evens out, one number or one per point."""
        b = self.b
        if not hasattr(self, '_skin'):
            on = np.nonzero(b.is_body)[0]
            t = np.array(K.triangulate([[i for i, _ in H.base().faces[j]] for j in H.base().groups['body']]))
            ar = np.zeros(len(b.v))
            np.add.at(ar, t.ravel(), np.repeat(np.linalg.norm(np.cross(b.v[t[:, 1]] - b.v[t[:, 0]], b.v[t[:, 2]] - b.v[t[:, 0]]), axis=1), 3))
            self._skin = dict(on=on, tree=cKDTree(b.v[on]), area=ar[on], w=np.asarray(b.w, float)[on], side=np.sign(b.v[on, 1]),
                              arm=np.clip(b.region['arm'] + b.region['hand'], 0, 1)[on], leg=np.clip(b.region['leg'] + b.region['foot'], 0, 1)[on])
        k_ = self._skin
        d, i = k_['tree'].query(x, near)
        k = np.exp(-(d ** 2 - d[:, :1] ** 2) / (2 * np.reshape(soft, (-1, 1)) ** 2)) * k_['area'][i]
        k *= 1 - F.smoothstep(0.72, 0.96, np.abs(k_['arm'][i] - arms[:, None])) * 0.9999
        k *= 1 - F.smoothstep(0.5, 0.9, np.minimum(legs[:, None], k_['leg'][i])) * (k_['side'][i] != np.sign(x[:, 1:2])) * 0.9999
        k /= np.maximum(k.sum(1, keepdims=True), 1e-30)
        return np.einsum('nk,nkb->nb', k, k_['w'][i])

    def _bind(self, smooth=3):
        for g in self.g:
            L = g.levels[0]
            n1 = L['S'].shape[0]
            at = lambda k: np.asarray(L['S'] @ g.p.a[k].astype(float)).ravel()
            W = self.bones(g.x[:n1], at('arms'), at('legs'))
            if 'robe' in g.p.a:                                                 # what hangs mixes both legs and swings from the hips
                m = np.nonzero(at('robe') > 1e-4)[0]
                free, root = at('free')[m, None], np.asarray(L['S'] @ g.p.a['root'])[m]
                none = np.zeros(len(m))
                own = self.bones(g.x[m], none, none, 700, np.maximum(at('soft')[m], 0.028))
                W[m] = own * (1 - free) + self.bones(root, none, none, 700, 0.10) * free
            q = L['q']
            e = np.unique(np.sort(np.concatenate([q[:, [0, 1]], q[:, [1, 2]], q[:, [2, 3]], q[:, [3, 0]]]), 1), axis=0)
            A = sp.csr_matrix((np.ones(2 * len(e)), (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), (n1, n1))
            A = sp.diags(1 / np.maximum(np.asarray(A.sum(1)).ravel(), 1)) @ A
            for _ in range(smooth):
                W = 0.5 * W + 0.5 * (A @ W)
            g.bones = W / np.maximum(W.sum(1, keepdims=True), 1e-9)

    def _press_low(self, need=0.0022, rounds=3):
        """The game's triangles are coarser than the cloth. Where they would cut through the layer above, or stand over its edge, they give way."""
        def low(g):
            q = g.levels[0]['q']
            return q, np.concatenate([q[:, [0, 1, 2]], q[:, [0, 2, 3]]]), g.levels[0]['S'].shape[0]
        left = 0
        for j in range(len(self.g) - 2, -1, -1):
            g = self.g[j]
            q, tri, n1 = low(g)
            E = np.unique(np.sort(np.concatenate([q[:, [0, 1]], q[:, [1, 2]], q[:, [2, 3]], q[:, [3, 0]], q[:, [0, 2]]]), 1), axis=0)
            for o in self.g[j + 1:]:
                qo, to, m1 = low(o)
                xo = o.x[:m1]
                T_o = BVHTree.FromPolygons(xo.tolist(), to.tolist())
                no = C.vertex_normals(o.x, o.tri)[:m1]
                no *= np.where((no * self.f.skin_field.at(xo)[1]).sum(1, keepdims=True) < -0.2, -1, 1)
                e, _, d = edges_of(qo)
                key, c = np.unique(e[:, 0].astype(np.int64) * m1 + e[:, 1], return_counts=True)
                bd = np.stack([key[c == 1] // m1, key[c == 1] % m1], 1)
                if o.parent is not None:
                    tied = o.tied[:m1] >= 0
                    bd = bd[~(tied[bd[:, 0]] & tied[bd[:, 1]])]
                rim = np.concatenate([xo[bd[:, 0]] * (1 - t) + xo[bd[:, 1]] * t for t in (0.0, 0.34, 0.67)]) if len(bd) else np.zeros((0, 3))
                rn = unit(np.concatenate([no[bd[:, 0]] * (1 - t) + no[bd[:, 1]] * t for t in (0.0, 0.34, 0.67)])) if len(bd) else np.zeros((0, 3))
                lo, hi = xo.min(0) - 0.02, xo.max(0) + 0.02
                fixed = np.zeros(n1, bool)
                if o.parent is g:
                    t = o.tied[:m1]
                    fixed[t[(t >= 0) & (t < n1)]] = True
                for _ in range(rounds):
                    x = g.x[:n1]
                    push, way = np.zeros(n1), np.zeros((n1, 3))
                    smp = np.concatenate([x, (x[E[:, 0]] + x[E[:, 1]]) / 2])
                    own = np.concatenate([np.stack([np.arange(n1)] * 2, 1), E])
                    for i in np.nonzero(((smp > lo) & (smp < hi)).all(1))[0]:
                        h, _, k, _ = T_o.find_nearest(Vector(smp[i]), 0.016)
                        if h is None:
                            continue
                        m = unit(no[to[k]].sum(0))
                        r = smp[i] - np.array(h)
                        s = r @ m
                        if s > -need and np.linalg.norm(r - s * m) < 0.3 * abs(s) + 0.0008:
                            for a in own[i]:
                                if s + need > push[a]:
                                    push[a], way[a] = s + need, m
                    T_g = BVHTree.FromPolygons(x.tolist(), tri.tolist())
                    for p, m in zip(rim, rn):                                    # what stands above the edge of the outer layer
                        h, _, k, dist = T_g.ray_cast(Vector(p + m * 0.018), Vector(-m), 0.018 + need)
                        if h is not None:
                            deep = 0.018 - dist + need
                            for a in tri[k]:
                                if deep > push[a]:
                                    push[a], way[a] = deep, m
                    push[fixed] = 0
                    hit = push > 1e-5
                    left = int(hit.sum())
                    if not left:
                        break
                    y = x - way * push[:, None]
                    dd, gr = self.f.skin_field.at(y)
                    g.x[:n1] = y + gr * np.maximum(0.0006 - dd, 0)[:, None]
                if left:
                    print(f'  low {g.name} under {o.name}: {left} vertices still pressed in the last round')

    def visible(self):
        """Per face of the body: False where clothes hide it."""
        self.settle()
        return self.body_seen

    # -------------------------------------------------- atlas
    def _pack(self):
        """Pack the visible panels (level 1 uv vertices); returns per garment the packed uv (nan: not used) and the scale: metres per uv unit."""
        V, fs, off, spans = [], [], 0, []
        for g, f in zip(self.g, self.seen):
            uv = g.levels[0]['T'] @ g.uv
            t = g.levels[0]['t'][f]
            used, inv = np.unique(t, return_inverse=True)
            V.append(uv[used])
            fs.append(inv.reshape(-1, 4) + off)
            spans.append((off, used, len(uv)))
            off += len(used)
        names = list(dict.fromkeys(s[2] for s in self.solids))
        n = max(len(names), 1)
        V.append(np.array([(0, 0), (n * TILE, 0), (n * TILE, TILE), (0, TILE)], float))
        fs = [tuple(x) for x in np.concatenate(fs).tolist()] + [(off, off + 1, off + 2, off + 3)]
        V = np.concatenate(V)
        me = bpy.data.meshes.new('pack')
        me.from_pydata(np.concatenate([V, np.zeros((len(V), 1))], 1).tolist(), [], fs)
        me.uv_layers.new(name='UVMap')
        vi = np.zeros(len(me.loops), np.int32)
        me.loops.foreach_get('vertex_index', vi)
        me.uv_layers['UVMap'].data.foreach_set('uv', V[vi].astype(np.float32).ravel())
        ob = bpy.data.objects.new('pack', me)
        bpy.context.scene.collection.objects.link(ob)
        bpy.ops.object.select_all(action='DESELECT')
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.uv.select_all(action='SELECT')
        bpy.ops.uv.pack_islands(rotate=True, rotate_method='AXIS_ALIGNED', scale=True, margin_method='FRACTION', margin=5.0 / self.size, shape_method='CONCAVE')
        bpy.ops.object.mode_set(mode='OBJECT')
        uv = np.zeros(len(me.loops) * 2)
        me.uv_layers['UVMap'].data.foreach_get('uv', uv)
        P = np.zeros((len(V), 2))
        P[vi] = uv.reshape(-1, 2)
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
        area = lambda Q: sum(abs(np.cross(Q[f[1]] - Q[f[0]], Q[f[2]] - Q[f[0]])) for f in fs[::7])
        self.metre = math.sqrt(area(V) / max(area(P), 1e-12))
        out = []
        for a, used, n_ in spans:
            u = np.full((n_, 2), np.nan)
            u[used] = P[a:a + len(used)]
            out.append(u)
        c = P[off:off + 4]
        self.swatch = {k: (c[0] + (c[1] - c[0]) * i / n, (c[1] - c[0]) / n, c[3] - c[0]) for i, k in enumerate(names)}
        fill = area(P) * 7
        print(f'  atlas: {self.metre / self.size * 1000:.2f} mm per texel at {self.size}, about {fill * 100:.0f}% used')
        return out

    # -------------------------------------------------- the parts
    def parts(self):
        self.settle()
        packed = self._pack()
        size, mpp = self.size, self.metre / self.size
        VA, UA, QV, QT, G, comp_q = [], [], [], [], [], []
        LV, LN, LT, LU, LW = [], [], [], [], []
        lines = []
        nv = nt = 0
        sewn = {id(g): np.zeros(len(g.x), bool) for g in self.g}
        for g in self.g:
            if g.parent is not None and id(g.parent) in sewn:
                sewn[id(g.parent)][g.tied[g.tied >= 0]] = True
        for k, (g, seen, pk) in enumerate(zip(self.g, self.seen, packed)):
            L1, L3 = g.levels[0], g.levels[g.level - 1]
            S3 = L3['S']
            q3, t3 = L3['q'], L3['t']
            keep = seen[np.arange(len(q3)) // 4 ** (g.level - 1)]
            step = sp.identity(len(pk), format='csr')                           # uv of the finest level from the packed first level
            for j in range(1, g.level):
                step = _uvstep(g.levels[j]) @ step
            uv3 = np.asarray(step @ np.nan_to_num(pk))
            real = np.asarray(L3['T'] @ g.uv)
            nrm = C.vertex_normals(g.x, g.tri)
            a = g.p.a
            z = np.zeros(len(g.p.v))
            cur = _curvature(g, nrm)
            ao = g.ao
            at = [S3 @ a[n] if n in a else S3 @ z for n in ('arm', 'leg', 'arms', 'legs', 'f', 'strip', 'foot')]
            VA.append(np.column_stack([g.x, nrm, S3 @ (a['g'] if g.parent is None else g.p.v), *at, cur, ao]))
            UA.append(np.column_stack([uv3, real]))
            QV.append(q3[keep] + nv)
            QT.append(t3[keep] + nt)
            G.append(np.full(keep.sum(), k))
            nv, nt = nv + len(g.x), nt + len(uv3)
            low = self._low(k, g, seen, pk, nrm, sewn[id(g)], lines)
            for A, x in zip((LV, LN, LU, LW), low[:4]):
                A.append(x)
            LT.append(low[4])
        VA, UA = np.concatenate(VA).astype(np.float32), np.concatenate(UA).astype(np.float32)
        QV, QT, G = np.concatenate(QV), np.concatenate(QT), np.concatenate(G)
        two = lambda q: np.concatenate([q[:, [0, 1, 2]], q[:, [0, 2, 3]]])
        tri, ttri, gi = two(QV), two(QT), np.concatenate([G, G])
        px = np.stack([UA[:, 0] * size, (1 - UA[:, 1]) * size], 1).astype(float)
        ids, bary = jit.raster(px[ttri], size, size)
        on = ids >= 0
        ti, bi = ids[on], bary[on]
        A, U = jit.interp(ti, bi, tri, VA), jit.interp(ti, bi, ttri, UA)
        gid = gi[ti]
        # the low mesh's own frame at every texel
        off, V0, N0, U0, T0, W0 = 0, [], [], [], [], []
        for v, n, u, w, t in zip(LV, LN, LU, LW, LT):
            V0.append(v), N0.append(n), U0.append(u), W0.append(w), T0.append(t + off)
            off += len(v)
        V0, N0, U0, T0, W0 = np.concatenate(V0), np.concatenate(N0), np.concatenate(U0), np.concatenate(T0), np.concatenate(W0)
        tan = _tangents(V0, N0, U0, T0)
        lp = np.stack([U0[:, 0] * size, (1 - U0[:, 1]) * size], 1)
        main = np.concatenate([np.ones(len(t), bool) if m is None else m for t, m in zip(LT, self._outer)])
        lid, lb = jit.raster(lp[T0[main]], size, size)
        lt = lid[on]
        ok = lt >= 0
        lt = np.where(ok, lt, 0)
        fr = jit.interp(lt, lb[on], T0[main], np.concatenate([N0, tan], 1).astype(np.float32))
        n, t = unit(fr[:, :3]), fr[:, 3:]
        t = unit(t - n * (t * n).sum(1, keepdims=True))
        b = np.cross(n, t)
        hi = unit(A[:, 3:6])
        ts = np.stack([(hi * t).sum(1), (hi * b).sum(1), np.maximum((hi * n).sum(1), 0.15)], 1)
        ts[:, :2] *= np.minimum(1, 1.4 * ts[:, 2] / np.maximum(np.hypot(ts[:, 0], ts[:, 1]), 1e-9))[:, None]
        ts[~ok] = (0, 0, 1)
        col, rough, metal, h = self._paint(on, gid, A, U, lines, mpp)
        hd, _ = jit.dilate(_full(h[:, None], on, size), on, 4)
        hd = hd[..., 0]
        gx = ((np.roll(hd, -1, 1) - np.roll(hd, 1, 1)) / (2 * mpp))[on]
        gy = ((np.roll(hd, 1, 0) - np.roll(hd, -1, 0)) / (2 * mpp))[on]
        ts = unit(ts / ts[:, 2:3] - np.stack([np.clip(gx, -1.2, 1.2), np.clip(gy, -1.2, 1.2), np.zeros(len(gx))], 1))
        nor = np.full((size, size, 3), (0.5, 0.5, 1.0), np.float32)
        nor[on] = ts * 0.5 + 0.5
        base = _full(np.clip(K.srgb(col), 0, 1), on, size)
        ao = A[:, 17]
        orm = _full(np.stack([ao, np.clip(rough, 0.05, 1), metal], 1).astype(np.float32), on, size, (1, 0.8, 0))
        on = self._swatches(base, nor, orm, on, mpp)
        base, nor, orm = (jit.dilate(x, on, 8)[0] for x in (base, nor, orm))
        p = lambda s: os.path.join(self.out, f'T_{self.name}_outfit_{s}.jpg')
        mat = dict(name=f'M_{self.name}_outfit', base=K.save(p('base'), base), normal=K.save(p('normal'), nor), orm=K.save(p('orm'), orm), double=True)
        for s in self.solids:
            v, nn, u, w, t = self._solid(s, V0, W0)
            T0 = np.concatenate([T0, t + len(V0)])
            V0, N0, U0, W0 = np.concatenate([V0, v]), np.concatenate([N0, nn]), np.concatenate([U0, u]), np.concatenate([W0, w])
        used, t = np.unique(T0, return_inverse=True)
        print(f'  outfit: {len(T0)} triangles, {len(used)} vertices')
        return [K.Part(f'{self.name}_outfit', V0[used], N0[used], U0[used], t.reshape(-1, 3), W0[used], mat)]

    _outer = ()

    def _low(self, k, g, seen, pk, nrm, sewn, lines):
        """Level 1 as triangles with one vertex per (vertex, uv), its open edges turned in; collects the lines seams and hems run along."""
        if k == 0:
            self._outer = []
        L = g.levels[0]
        n1 = L['S'].shape[0]
        q, t = L['q'][seen], L['t'][seen]
        x, n = g.x[:n1], nrm[:n1].copy()
        e_all, f_all, d_all = edges_of(L['q'])
        key = lambda e: e[:, 0].astype(np.int64) * n1 + e[:, 1]
        u, count = np.unique(key(e_all), return_counts=True)
        open_ = u[count == 1]
        ut, tc = np.unique(np.sort(edges_of(L['t'])[2], 1)[:, 0].astype(np.int64) * len(pk) + np.sort(edges_of(L['t'])[2], 1)[:, 1], return_counts=True)
        panel_edge = ut[tc == 1]
        e, _, d = edges_of(q)
        et = edges_of(t)[2]
        st = np.sort(et, 1)
        kt = st[:, 0].astype(np.int64) * len(pk) + st[:, 1]
        vis_u, vis_c = np.unique(kt, return_counts=True)
        border = np.isin(kt, vis_u[vis_c == 1])
        is_panel, is_open = np.isin(kt, panel_edge), np.isin(key(e), open_)
        tied = sewn[:n1].copy()
        if g.parent is not None:
            tied |= g.tied[:n1] >= 0
        front, over = T.on_line(g, 'seam_front'), self._sides(g)[np.nonzero(np.repeat(seen, 4))[0]]
        for i in np.nonzero(border)[0]:
            a, b_ = d[i]
            if not is_panel[i]:
                c = 0
            elif is_open[i] and not (tied[a] and tied[b_]):
                c = 2
            elif front[a] and front[b_]:
                c = 3
            elif is_open[i]:
                c = 4
            else:
                c = 5 if over[i] else 1
            lines.append((pk[et[i, 0]], pk[et[i, 1]], c))
        # one vertex per (vertex, uv)
        pair = q.ravel().astype(np.int64) * len(pk) + t.ravel()
        up, first, inv = np.unique(pair, return_index=True, return_inverse=True)
        vi, ti = q.ravel()[first], t.ravel()[first]
        Q = inv.reshape(-1, 4)
        W = g.bones[vi]
        V, N, U = x[vi].copy(), n[vi].copy(), pk[ti].copy()
        tri = np.concatenate([Q[:, [0, 1, 2]], Q[:, [0, 2, 3]]])
        # turned-in edges
        th = SURFACE[g.fabric]['fold'] * 1.3 + C.FABRICS[g.fabric]['thick'] * 0.5
        m = is_open & ~(tied[d[:, 0]] & tied[d[:, 1]])
        ed = Q.ravel().reshape(-1, 4)
        A_, B_ = ed.ravel(), np.roll(ed, -1, 1).ravel()
        ea, eb = A_[m], B_[m]
        outer = np.ones(len(tri), bool)
        if len(ea):
            inn, inu, cnt = np.zeros_like(V), np.zeros_like(U), np.zeros(len(V))
            dv, du = unit(V[eb] - V[ea]), unit(U[eb] - U[ea])                       # the cloth lies to the left of its open edges
            for i in (ea, eb):
                np.add.at(inn, i, np.cross(N[i], dv))
                np.add.at(inu, i, np.stack([-du[:, 1], du[:, 0]], 1))
                np.add.at(cnt, i, 1)
            r = np.nonzero(cnt)[0]
            inn[r] = unit(inn[r] - N[r] * (inn[r] * N[r]).sum(1, keepdims=True))
            inu[r] = unit(inu[r])
            back = np.full(len(V), -1)
            back[r] = np.arange(len(r))
            m0 = len(V)
            m1, m2 = m0 + len(r), m0 + 2 * len(r)
            deep = 0.012
            nl = C.vertex_normals(V, tri)                                       # of the game's mesh itself: the fold has to lie behind that one
            tree, face_n = BVHTree.FromPolygons(V.tolist(), tri.tolist()), unit(np.cross(V[tri[:, 1]] - V[tri[:, 0]], V[tri[:, 2]] - V[tri[:, 0]]))
            tip = np.empty((len(r), 3))
            for a, i in enumerate(r):
                h, _, k, _ = tree.find_nearest(Vector(V[i] + inn[i] * deep))
                m = nl[tri[k]].sum(0) + face_n[k]
                tip[a] = np.array(h) - m / max(np.linalg.norm(m), 1e-9) * (th * 0.9 + 0.0004)
            nb = N[r].copy()
            V = np.concatenate([V, V[r], V[r] - unit(nl[r]) * th, tip])
            U = np.concatenate([U, U[r], U[r] + inu[r] * 0.002 / self.metre, U[r] + inu[r] * deep / self.metre])
            N = np.concatenate([N, unit(nb - inn[r] * 0.9), unit(-nb - inn[r] * 0.55), -nb])
            W = np.concatenate([W, W[r], W[r], W[r]])
            a1, b1 = back[ea], back[eb]
            rim = np.concatenate([np.stack([b1 + m0, a1 + m0, a1 + m1], 1), np.stack([b1 + m0, a1 + m1, b1 + m1], 1), np.stack([b1 + m1, a1 + m1, a1 + m2], 1), np.stack([b1 + m1, a1 + m2, b1 + m2], 1)])
            tri = np.concatenate([tri, rim])
            outer = np.concatenate([outer, np.zeros(len(rim), bool)])
        self._outer.append(outer)
        return V, N, U, W, tri

    @staticmethod
    def _sides(g):
        """Per corner edge of the first level: is this face on the side of a seam whose cloth lies on top (front over back, left over right)?"""
        L = g.levels[0]
        size = np.array([len(f) for f in g.p.faces])
        lab = np.repeat(g.p.label, size)
        s, face, _ = edges_of(L['q'])
        key = s[:, 0].astype(np.int64) * L['S'].shape[0] + s[:, 1]
        o = np.argsort(key, kind='stable')
        i = np.nonzero(key[o][1:] == key[o][:-1])[0]
        a, b = o[i], o[i + 1]
        mid = np.asarray(L['S'] @ g.p.a['g'])[L['q']].mean(1)
        la, lb = lab[face[a]], lab[face[b]]
        top = np.where(la != lb, la < lb, mid[face[a], 0] > mid[face[b], 0])
        out = np.zeros(len(key), bool)
        out[a], out[b] = top, ~top
        return out

    # -------------------------------------------------- texels
    def _paint(self, on, gid, A, U, lines, mpp):
        size = self.size
        n = len(gid)
        # nearest panel edge of every texel: its kind, its distance, and how far along it we are
        kind = np.full((size, size), -1, np.int8)
        dirx, diry = np.zeros((size, size), np.float32), np.zeros((size, size), np.float32)
        order = {0: 0, 4: 1, 1: 2, 5: 2, 3: 3, 2: 4}
        for a, b, c in sorted(lines, key=lambda x: order[x[2]]):
            p, q = np.array([a[0], 1 - a[1]]) * size, np.array([b[0], 1 - b[1]]) * size
            ln = np.linalg.norm(q - p)
            m = max(2, int(ln * 2) + 1)
            s = np.linspace(0, 1, m)[:, None]
            r = np.clip((p + (q - p) * s).astype(int), 0, size - 1)
            kind[r[:, 1], r[:, 0]] = c
            d = (q - p) / max(ln, 1e-9)
            if d[0] + d[1] * 0.31 < 0:                                         # one direction for both sides of a line
                d = -d
            dirx[r[:, 1], r[:, 0]], diry[r[:, 1], r[:, 0]] = d
        dist, (iy, ix) = ndimage.distance_transform_edt(kind < 0, return_indices=True)
        dist = np.maximum(dist[on] - 0.5, 0).astype(np.float32) * mpp
        iy, ix = iy[on], ix[on]
        ec = kind[iy, ix]
        yy, xx = np.nonzero(on)
        along = ((xx * dirx[iy, ix] + yy * diry[iy, ix]) * mpp).astype(np.float32)
        X, R = A[:, 0:3], A[:, 6:9]
        arm, leg, arms, legs, tf, strip, foot, cur = (A[:, i] for i in range(9, 17))
        real = U[:, 2:4]
        q2 = np.stack([real[:, 0], real[:, 1], gid * 1.0], 1).astype(np.float32)
        qs = np.stack([along, dist, gid * 1.0], 1).astype(np.float32)
        no = lambda p, s, o, sd: jit.fbm(p, np.broadcast_to(np.array(s, np.float32), (3,)).copy(), o, 0.5, self.seed * 100 + sd) - 0.5
        ss = F.smoothstep
        col, rough, h = np.zeros((n, 3), np.float32), np.zeros(n, np.float32), np.zeros(n, np.float32)
        big, mid = no(R, 1 / 0.16, 3, 1), no(R, 1 / 0.035, 4, 2)
        pit = self.f.pit
        for k, (g, L) in enumerate(zip(self.g, self.look)):
            m = gid == k
            if not m.any():
                continue
            fb = SURFACE[g.fabric]
            hide = 'leather' in g.fabric
            d, e, s = dist[m], ec[m], along[m]
            c = np.broadcast_to(K.lin(L['color']), (m.sum(), 3)).astype(np.float32).copy()
            r = np.full(m.sum(), L['rough'] or fb['rough'], np.float32)
            hh = np.zeros(m.sum(), np.float32)
            if L['pattern']:
                c = self._pattern(c, L, real[m])
            # thread and grain
            if hide:
                f1, f2, idc = jit.worley(q2[m] * 1.0, np.array([1 / 0.0042, 1 / 0.0042, 1], np.float32), 1.0, 5)
                crack = ss(0.12, 0.0, f2 - f1)
                hh -= crack * 0.00010
                c *= (1 - 0.20 * crack + 0.10 * (idc - 0.5))[:, None]
                r += 0.10 * crack
            else:
                warp = no(q2[m], (1 / 0.0011, 1 / 0.05, 1), 2, 11)
                weft = no(q2[m], (1 / 0.05, 1 / 0.0011, 1), 2, 12)
                th = fb['streak'][0] * warp + fb['streak'][1] * weft
                tw = np.sin((real[m, 0] + real[m, 1]) * 2 * math.pi / 0.0026) * fb['twill'] * ss(0.0016, 0.0009, mpp)
                fz = no(q2[m], 1 / 0.0022, 3, 13) * fb['fuzz']
                t_ = th + 0.5 * tw + fz
                hh += t_ * 0.00045
                c *= (1 + 1.3 * t_)[:, None]
                if fb['crinkle']:
                    rd = 1 - np.abs(no(q2[m], (1 / 0.016, 1 / 0.022, 1), 3, 14)) * 5
                    hh += fb['crinkle'] * np.clip(rd, 0, 1) ** 2 * (0.5 + np.clip(mid[m] * 3 + 0.5, 0, 1))
            # seams and hems
            step, hem, style = fb['step'], fb['hem'], fb['seam']
            top = e == 5                                                       # the side of a seam whose cloth lies on the other
            seam, edge, fr, tie = (e == 1) | top, e == 2, e == 3, e == 4
            over = fr & ((R[m, 1] < 0) == (self.b.spec['male'] > 0.5))                  # men button left over right
            pk = no(qs[m], (1 / 0.010, 1 / 0.045, 1), 2, 15)
            hh += (seam | edge) * pk * fb['pucker'] * ss(0.028, 0.004, d) * ss(0.0, 0.003, d)
            hh += edge * step * ss(hem + 0.0010, hem - 0.0006, d) + over * step * 1.6 * ss(0.0150, 0.0136, d)
            if style == 'plain':                                               # the allowance shows through as a breath, the line is a thread wide
                hh += seam * (step * 0.22 * ss(0.0105, 0.0065, d) - step * 0.8 * ss(max(0.0011, 1.2 * mpp), 0.0, d))
                rows = ((edge, hem - 0.0018),)
            else:
                band = 0.0066 if style == 'felled' else 0.0080
                hh += top * step * ss(band + 0.0012, band - 0.0002, d) - ((seam & ~top) | tie) * step * 0.7 * ss(max(0.0011, 1.2 * mpp), 0.0, d)
                rows = ((top, band - 0.0016), (edge, hem - 0.0024)) + (((top, 0.0016),) if style == 'lapped' or g.fabric == 'canvas' else ())
            rows += ((over, 0.0118),)
            groove = np.maximum.reduce([(seam & (style == 'plain')) * ss(max(0.0010, mpp), 0.0, d) * 0.7, ((seam & (style != 'plain')) | tie) * ss(0.0014, 0.0, d), edge * np.exp(-((d - hem - 0.0005) / 0.0009) ** 2) * 0.6,
                                        over * np.exp(-((d - 0.0150) / 0.0010) ** 2), (top & (style != 'plain')) * np.exp(-((d - 0.0072) / 0.0010) ** 2) * 0.5])
            c *= (1 - (0.45 if hide else 0.30) * groove)[:, None]
            st = np.zeros(m.sum(), np.float32)
            for on_, at in rows:
                st = np.maximum(st, on_ * ss(max(0.0009, 0.8 * mpp), 0.0003, np.abs(d - at)) * ss(0.36, 0.26, np.abs((s / 0.0046) % 1.0 - 0.5)))
                hh -= on_ * 0.00012 * np.exp(-((d - at) / 0.0011) ** 2)
            hh += st * 0.00042
            tc = K.lin(L['thread']) if L['thread'] is not None else K.lin(np.clip(np.array(L['color']) * (1.35 if max(L['color']) < 0.5 else 0.78), 0, 1))
            c = F.mix(c, np.broadcast_to(tc, c.shape), st * 0.65)
            # a life: faded and rubbed where cloth stands out, dirty where it lies in folds and near the ground
            lum = c.mean(1, keepdims=True)
            w, dirt = L['wear'], L['dirt']
            z = X[m, 2]
            knee = np.exp(-((leg[m] - 1.0) / 0.16) ** 2) * (legs[m] > 0.5)
            elbow = np.exp(-((arm[m] - 1.0) / 0.16) ** 2) * (arms[m] > 0.5)
            ridge = ss(4.0, 38.0, cur[m])
            rub = np.clip(ridge * 0.8 + 0.45 * np.clip(knee + elbow, 0, 1) + 0.55 * edge * ss(0.004, 0.0, d) + ((top & (style != 'plain')) | over) * 0.4 * ss(0.0075, 0.0045, d), 0, 1)
            rub = np.clip(rub * (0.75 + 1.8 * mid[m]) * (0.35 + 1.3 * w), 0, 1)
            if hide:
                toe = ss(0.55, 0.95, foot[m]) * ss(0.10, 0.02, z)
                scr = no(np.stack([real[m, 0] + 0.4 * real[m, 1], real[m, 1], gid[m]], 1).astype(np.float32), (1 / 0.0014, 1 / 0.018, 1), 3, 16)
                scuff = np.clip(rub + w * 0.8 * ss(0.10, 0.26, scr) * (0.35 + toe), 0, 1)
                c = F.mix(c, (c * 0.55 + 0.45 * lum) * 2.1 + 0.02, scuff * 0.55)
                r += 0.22 * scuff - 0.10 * (1 - scuff) * ss(0.0, 0.2, mid[m] + 0.1)
            else:
                c = F.mix(c, (c * 0.65 + 0.35 * lum) * 1.45 + 0.012, rub * 0.50)
            c *= (1 + 0.22 * big[m] + 0.16 * mid[m])[:, None]
            low = ss(0.42, 0.03, z) * 0.9
            sweat = 0.7 * np.exp(-(((np.abs(X[m, 1]) - pit[1]) / 0.055) ** 2 + ((z - pit[2] + 0.02) / 0.060) ** 2 + ((X[m, 0] - pit[0]) / 0.075) ** 2)) + 0.6 * strip[m] * (arms[m] < 0.5) + 0.35 * edge * ss(0.02, 0.0, d)
            blot = ss(0.02, 0.22, no(R[m], 1 / 0.07, 4, 17)) * 0.7
            dd = np.clip((0.35 * ss(-2.0, -30.0, cur[m]) + low * (0.6 + 1.6 * np.clip(mid[m] + 0.3, 0, 1)) + sweat + blot) * dirt, 0, 0.9)
            c = F.mix(c, c * np.array([0.60, 0.50, 0.38], np.float32) + np.array([0.012, 0.009, 0.006], np.float32) * low[:, None], dd)
            r += 0.06 * dd
            col[m], rough[m], h[m] = c, r, hh
        return col, rough, np.zeros(n, np.float32), h

    def _pattern(self, c, L, uv):
        """Stripes, checks and pinstripes woven in, at real size."""
        p = K.lin(L['pattern_color'])
        kind = L['pattern']
        w = {'Stripes': (0.016, 0.42), 'Check': (0.034, 0.40), 'Pinstripe': (0.011, 0.10)}[kind]
        s = lambda x: F.smoothstep(w[1] * 0.5 + 0.04, w[1] * 0.5 - 0.04, np.abs((x / w[0]) % 1.0 - 0.5))
        a = s(uv[:, 0])
        if kind == 'Check':
            a = 0.5 * a + 0.5 * s(uv[:, 1])
        return F.mix(c, np.broadcast_to(p, c.shape).astype(np.float32), a.astype(np.float32) * 0.85)

    # -------------------------------------------------- swatches for hard parts
    def _swatches(self, base, nor, orm, on, mpp):
        size = self.size
        yy, xx = np.mgrid[0:size, 0:size]
        on = on.copy()
        for i, (name, (o, a, b)) in enumerate(self.swatch.items()):
            c, r, metal = SWATCHES.get(name) or (self._of(name), 0.55, 0.0)
            P = np.stack([(xx + 0.5) / size - o[0], 1 - (yy + 0.5) / size - o[1]], -1)
            u, v = (P @ a) / (a @ a), (P @ b) / (b @ b)
            m = (u >= 0) & (u < 1) & (v >= 0) & (v < 1)
            if not m.any():
                continue
            q = np.stack([u[m], v[m], np.full(m.sum(), i * 3.7)], 1).astype(np.float32)
            n = jit.fbm(q, np.array([9, 9, 1], np.float32), 4, 0.5, 31 + i) - 0.5
            s = jit.fbm(q, np.array([4, 70, 1], np.float32), 3, 0.5, 51 + i) - 0.5
            cc = K.lin(c) * (1 + 0.5 * n + 0.35 * s)[:, None]
            if metal:                                                          # tarnish in patches
                cc = F.mix(cc, cc * np.array([0.45, 0.40, 0.34]), F.smoothstep(0.02, 0.25, n) * 0.6)
            base[m] = np.clip(K.srgb(cc), 0, 1)
            orm[m] = np.stack([np.ones(m.sum()), np.clip(r + 0.5 * n + 0.2 * s, 0.12, 0.95), np.full(m.sum(), metal)], 1)
            nor[m] = unit(np.stack([0.10 * n, 0.25 * s, np.ones(m.sum())], 1)) * 0.5 + 0.5
            on |= m
        return on

    def _of(self, name):
        for g, l in zip(self.g, self.look):
            if g.name == name:
                return l['color']
        raise SystemExit(f'outfit: no swatch and no garment called {name}')

    def _solid(self, s, V0, W0):
        v, faces, name, rigid, smooth, at = s
        if smooth:
            tri = K.triangulate(faces)
            key = np.round(v * 1e6).astype(np.int64)
            _, inv = np.unique(key, axis=0, return_inverse=True)
            nn = np.zeros((inv.max() + 1, 3))
            c = np.cross(v[tri[:, 1]] - v[tri[:, 0]], v[tri[:, 2]] - v[tri[:, 0]])
            for k in range(3):
                np.add.at(nn, inv.ravel()[tri[:, k]], c)
            vv, n = v, unit(nn[inv.ravel()])
        else:
            vv, n, tri, k = [], [], [], 0
            for f in faces:
                P = v[list(f)]
                q = np.zeros(3)
                for i in range(1, len(f) - 1):
                    q += np.cross(P[i] - P[0], P[i + 1] - P[0])
                vv.append(P), n.append(np.broadcast_to(unit(q), P.shape))
                tri += [(k, k + i, k + i + 1) for i in range(1, len(f) - 1)]
                k += len(f)
            vv, n, tri = np.concatenate(vv), np.concatenate(n), np.array(tri)
        lo, ext = vv.min(0), max(float(np.ptp(vv, axis=0).max()), TILE)
        w = (vv - lo) / ext * 0.92 + 0.04
        ax = np.abs(n).argmax(1)
        uv = np.where((ax == 0)[:, None], w[:, [1, 2]], np.where((ax == 1)[:, None], w[:, [0, 2]], w[:, [0, 1]]))
        if smooth:                                                             # one projection for a small smooth part: along its mean direction
            uv = w[:, [1, 2]]
        o, a, b = self.swatch[name]
        U = o + uv[:, :1] * a + uv[:, 1:] * b
        tree = cKDTree(V0)
        i = tree.query(vv if not rigid else np.repeat((vv.mean(0) if at is None else np.asarray(at, float))[None], len(vv), 0))[1]
        return vv, n, U, W0[i], tri


def _full(a, on, size, fill=0.0):
    out = np.empty((size, size, a.shape[1]), np.float32)
    out[:] = fill
    out[on] = a
    return out


def _uvstep(level):
    return level['uvs']


def _curvature(g, nrm):
    """Mean curvature (1/m) of the draped cloth: positive on ridges."""
    q = g.q
    e = np.unique(np.sort(np.concatenate([q[:, [0, 1]], q[:, [1, 2]], q[:, [2, 3]], q[:, [3, 0]]]), 1), axis=0)
    i, j = e[:, 0], e[:, 1]
    d = g.x[j] - g.x[i]
    k = ((nrm[j] - nrm[i]) * d).sum(1) / np.maximum((d * d).sum(1), 1e-10)
    s, c = np.zeros(len(g.x)), np.zeros(len(g.x))
    for a in (i, j):
        np.add.at(s, a, k)
        np.add.at(c, a, 1)
    s /= np.maximum(c, 1)
    A = T._neighbours(g)
    for _ in range(3):
        s = 0.5 * s + 0.5 * (A @ s)
    return s


def _tangents(v, n, uv, tri):
    """Per vertex tangents as MikkTSpace builds them: the uv's u direction, weighted by corner angle, in the plane of the normal."""
    p, u = v[tri], uv[tri]
    e1, e2, d1, d2 = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0], u[:, 1] - u[:, 0], u[:, 2] - u[:, 0]
    det = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
    t = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) * np.sign(det)[:, None]
    out = np.zeros_like(v)
    for k in range(3):
        a, b = unit(p[:, (k + 1) % 3] - p[:, k]), unit(p[:, (k + 2) % 3] - p[:, k])
        ang = np.arccos(np.clip((a * b).sum(1), -1, 1))
        nn = n[tri[:, k]]
        out_t = unit(t - nn * (t * nn).sum(1, keepdims=True)) * ang[:, None]
        np.add.at(out, tri[:, k], out_t)
    return unit(out)

"""Hard things, finished: the solids of marmor.py become one game mesh with an atlas, painted maps and levels of detail.

  parts = visible(parts, moving=('cock', 'frizzen'))      # without what nobody can ever see: the barrel inside the stock, the backs of plates
  T = Atlas('SM_Art_Weapon_Pistol', parts, size=2048, density={'lock_plate': 1.5})
  T.occlude(); T.edges()                                  # what light and hands reach: ambient occlusion, ridges and hollows, from the geometry itself
  T.paint({'steel': steel(), 'wood': wood('walnut', along=(1, 0, 0)), 'barrel': steel(brown=0.5)})     # by material label; a part's own name wins
  T.write(folder, frame=(R, t))                           # <name>.gltf, .bin and maps in the game's frame, levels _lod1.. on the same maps
  ob = T.object()                                         # the same thing in Blender, in the frame of the script

Lengths are millimetres on the painted side (a scratch is 0.05, a pore 0.3), metres in the mesh. Colours are linear RGB."""
import json
import math
import os

import bpy
import numpy as np
from PIL import Image
from scipy.spatial import cKDTree

import forge as F
import jit


def unit(a):
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-12)


def step(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def lerp(a, b, t):
    t = np.atleast_1d(np.asarray(t, np.float32))
    return np.asarray(a, np.float32) * (1 - t[:, None]) + np.asarray(b, np.float32) * t[:, None]


def srgb(c):
    """An sRGB colour ('#rrggbb' or 0..1 triple) as linear."""
    if isinstance(c, str):
        c = [int(c.lstrip('#')[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = np.asarray(c, float)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _encode(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.maximum(c, 1e-9) ** (1 / 2.4) - 0.055)


def visible(parts, moving=(), samples=24, reach=2.5):
    """The parts without the triangles no eye can reach from any side. moving: parts that will turn or come off (a cock, a frizzen, a ramrod): they stay whole,
    and what they cover counts as open. Cycles casts the rays: every triangle gets its own few texels and is kept if one of them sees out."""
    lost = [k for k in moving if k not in parts]
    if lost:
        raise SystemExit(f'hard.visible: no such moving part: {", ".join(lost)}')
    still = [k for k in parts if k not in moving]
    v = np.concatenate([parts[k].v for k in still])
    base = np.cumsum([0] + [len(parts[k].v) for k in still])
    tri = np.concatenate([parts[k].tri + b for k, b in zip(still, base)])
    n, cell = len(tri), 5
    side = math.ceil(math.sqrt(n))
    s = side * cell
    me = bpy.data.meshes.new('_seen')
    me.from_pydata(v.tolist(), [], tri.tolist())
    at = np.stack([np.arange(n) % side, np.arange(n) // side], 1)[:, None] * cell
    uv = (at + np.array([[0.1, 0.1], [cell - 0.1, 0.1], [0.1, cell - 0.1]])) / s
    me.uv_layers.new(name='UVMap').data.foreach_set('uv', uv.astype(np.float32).ravel())
    ob = F.link(bpy.data.objects.new('_seen', me))
    a = _bake_ao(ob, s, reach, samples, 0)[:, :, 0][::-1]                       # row 0 at v = 0
    bpy.data.objects.remove(ob)
    open_ = a.reshape(side, cell, side, cell).transpose(0, 2, 1, 3).reshape(side * side, -1)[:n].max(1) > 0.0
    if open_.mean() < 0.05:
        raise SystemExit(f'hard.visible: only {open_.mean() * 100:.1f} % of the surface sees out, so the bake did not work')
    # a long triangle may show no more than a corner, between two of its texels: what touches an open triangle of its own part stays too
    owner = np.repeat(np.arange(len(still)), [len(parts[k].tri) for k in still])
    _, spot = np.unique(np.concatenate([np.round(v[tri.ravel()] * 1e6), np.repeat(owner, 3)[:, None]], 1), axis=0, return_inverse=True)
    spot = spot.reshape(-1, 3)
    near = np.zeros(spot.max() + 1, bool)
    near[spot[open_]] = True
    open_ = open_ | near[spot].any(1)
    out, i = {}, 0
    for k, q in parts.items():
        if k in moving:
            out[k] = q
            continue
        on = open_[i:i + len(q.tri)]
        i += len(q.tri)
        if not on.any():
            print(f'  hard.visible: {k} is buried completely and was left out')
            continue
        use, t = np.unique(q.tri[on], return_inverse=True)
        out[k] = type(q)(q.name, q.v[use], q.n[use], t.reshape(-1, 3), q.label[on], q.thick)
    print(f'VISIBLE {open_.sum()} of {n} still triangles, {sum(len(parts[k].tri) for k in moving)} moving ones kept whole')
    return out


def simplify(v, tri, error, n, turn, prune=False, uv=None, slip=0.001):
    """Fewer triangles over the same vertices, seams kept: the surface may stray by `error` metres and its shading by `turn` radians. prune: pieces smaller
    than the error go altogether. uv: with the maps kept, `slip` bounds how far a point slides on them (a weight found by trial: the library counts it mildly);
    without it a long triangle leaves a bent chart and shows its neighbours."""
    import ctypes as C
    from meshoptimizer._loader import lib
    f = lib.meshopt_simplifyWithAttributes                                      # called here directly: the package's own wrapper passes the error wrongly
    f.restype = C.c_size_t
    f.argtypes = [C.c_void_p, C.c_void_p, C.c_size_t, C.c_void_p, C.c_size_t, C.c_size_t, C.c_void_p, C.c_size_t, C.c_void_p, C.c_size_t, C.c_void_p, C.c_size_t, C.c_float,
                  C.c_uint, C.c_void_p]
    i, p, a = np.ascontiguousarray(tri, np.uint32).ravel(), np.ascontiguousarray(v, np.float32), np.ascontiguousarray(n if uv is None else np.concatenate([n, uv], 1), np.float32)
    k = a.shape[1]
    w = np.array([1 / turn] * 3 + [1 / slip] * (k - 3), np.float32) * np.float32(error / float((p.max(0) - p.min(0)).max()))     # the library weighs them against the thing's length
    out = np.zeros_like(i)
    at = lambda x: x.ctypes.data_as(C.c_void_p)
    ABSOLUTE, PRUNE = 4, 8
    m = f(at(out), at(i), len(i), at(p), len(p), 12, at(a), 4 * k, at(w), k, None, 36, error, ABSOLUTE | (PRUNE if prune else 0), None)
    return out[:m].reshape(-1, 3).astype(int)


def _creased(v, tri, angle):
    """Corners grouped by vertex and by faces that meet at less than `angle` degrees: (vertex of every group, its normal, triangles over the groups)."""
    x = np.cross(v[tri[:, 1]] - v[tri[:, 0]], v[tri[:, 2]] - v[tri[:, 0]])
    f = unit(x)
    c = tri.ravel()
    o = np.argsort(c, kind='stable')
    first = np.concatenate([[0], np.cumsum(np.bincount(c, minlength=len(v)))])
    n = np.zeros((len(c), 3))
    for k in range(len(c)):
        near = o[first[c[k]]:first[c[k] + 1]] // 3
        near = near[f[near] @ f[k // 3] > math.cos(math.radians(angle))]
        n[k] = x[near].sum(0)
    n = unit(n)
    _, one, back = np.unique(np.concatenate([c[:, None], np.round(n * 200).astype(int)], 1), axis=0, return_index=True, return_inverse=True)
    return c[one], n[one], back.reshape(-1, 3)


def _bake_ao(ob, size, reach, samples, margin):
    """Ambient occlusion of an object in its own maps, as rows from the top."""
    sc = bpy.context.scene
    sc.render.engine = 'CYCLES'
    sc.cycles.device, sc.cycles.samples = 'CPU', samples
    if sc.world is None:
        sc.world = bpy.data.worlds.new('w')
    sc.world.light_settings.distance = reach
    m = bpy.data.materials.new('_ao')
    m.use_nodes = True
    node = m.node_tree.nodes.new('ShaderNodeTexImage')
    img = bpy.data.images.new('_ao', size, size, alpha=False, float_buffer=True)
    img.colorspace_settings.name = 'Non-Color'
    node.image = img
    m.node_tree.nodes.active = node
    ob.data.materials.append(m)
    hidden = [o for o in sc.objects if o is not ob and not o.hide_render]
    for o in hidden:
        o.hide_render = True
    F.activate(ob)
    bpy.ops.object.bake(type='AO', margin=margin)
    for o in hidden:
        o.hide_render = False
    a = np.empty(size * size * 4, np.float32)
    img.pixels.foreach_get(a)
    bpy.data.images.remove(img)
    bpy.data.materials.remove(m)
    return a.reshape(size, size, 4)[::-1].copy()


class Texels:
    """The covered texels of some triangles, as a painter sees them. p, n: position (mm) and normal in the script's frame; ao 0..1; ridge, hollow: worn edges
    and dirty corners 0..1 at hand's scale; ridge2, hollow2: the same a few millimetres wide."""

    def __init__(self, a, on, seed):
        for k in ('p', 'n', 'ao', 'ridge', 'hollow', 'ridge2', 'hollow2'):
            setattr(self, k, getattr(a, k)[on])
        self.seed, self.mm = seed, a.mm

    def __len__(self):
        return len(self.p)

    def noise(self, size, octaves=4, seed=0, stretch=None, gain=0.5):
        """0..1, features about `size` mm across. stretch: (direction, factor) draws them out along a line."""
        q = self.p.astype(np.float32)
        if stretch is not None:
            d = unit(np.asarray(stretch[0], np.float32))
            q = q + (q @ d)[:, None] * d[None] * (1.0 / stretch[1] - 1.0)
        return jit.fbm(q + np.float32(17.3 * (seed + self.seed)), np.full(3, 1.0 / size, np.float32), octaves, gain, int(seed + 31 * self.seed) % 9973)

    def spots(self, size, seed=0):
        """Distance to the nearest of scattered points, in units of their spacing `size`."""
        return jit.worley((self.p + 5.1 * (seed + self.seed)).astype(np.float32), np.full(3, 1.0 / size, np.float32), 1.0, int(seed + 7 * self.seed) % 9973)[0]

    def net(self, size, width, seed=0, stretch=None, warp=0.45):
        """0..1: a net of fine lines `width` mm wide with meshes about `size` mm across, wandering as veins and cracks do."""
        q = self.p.astype(np.float32)
        if stretch is not None:
            d = unit(np.asarray(stretch[0], np.float32))
            q = q + (q @ d)[:, None] * d[None] * (1.0 / stretch[1] - 1.0)
        q = q + warp * size * np.stack([self.noise(size * 0.8, 4, seed + 50 + i, stretch) - 0.5 for i in range(3)], 1) * 2
        f = jit.worley((q + 3.7 * (seed + self.seed)).astype(np.float32), np.full(3, 1.0 / size, np.float32), 1.0, int(seed + 13 * self.seed) % 9973)
        return step(1.0, 0.25, (f[1] - f[0]) * size / width)

    def scratches(self, count, length, width=0.06, along=None, spread=0.5, seed=0):
        """0..1: fine straight scratches lying on the surface, mostly along a direction."""
        rng = np.random.default_rng(1000 * self.seed + seed)
        out = np.zeros(len(self), np.float32)
        if not len(self):
            return out
        t = cKDTree(self.p[::7])
        for _ in range(count):
            i = rng.integers(len(self))
            c, n = self.p[i], self.n[i]
            d = rng.normal(0, 1, 3) * (spread if along is not None else 1) + (np.asarray(along, float) if along is not None else 0)
            d = unit(d - n * (d @ n))
            L = length * rng.uniform(0.3, 1.0)
            near = np.asarray(t.query_ball_point(c, L / 2 + 1), int) * 7
            if not len(near):
                continue
            near = (near[:, None] + np.arange(7)[None]).ravel()
            near = near[near < len(self)]
            q = self.p[near] - c
            a = q @ d
            b = q @ np.cross(n, d) + 0.02 * L * (a / L) ** 2 * rng.normal()
            s = np.clip(1 - np.abs(b) / (width * rng.uniform(0.6, 1.4) + self.mm * 0.5), 0, 1) * np.clip(1.2 - np.abs(a) / (L / 2), 0, 1) * (np.abs(q @ n) < 1.5) * (self.n[near] @ n > 0.6)
            out[near] = np.maximum(out[near], s * rng.uniform(0.4, 1.0))
        return out


class Atlas:
    def __init__(self, name, parts, size=2048, density=None, pad=4, seed=1):
        import xatlas
        self.name, self.size, self.seed = name, size, seed
        self.names = list(parts)
        v, n, t, self.part, self.label, base = [], [], [], [], [], 0
        self.thick = np.array([p.thick for p in parts.values()])
        self.crease = np.array([getattr(p, 'crease', 48) for p in parts.values()], float)      # degrees at which the far skins still break a part's shading
        for i, p in enumerate(parts.values()):
            v.append(p.v); n.append(p.n); t.append(p.tri + base)
            self.part += [i] * len(p.tri)
            self.label += list(p.label)
            base += len(p.v)
        v, n, t = np.concatenate(v), np.concatenate(n), np.concatenate(t)
        self.part, self.label = np.array(self.part), np.array(self.label)
        scale = np.ones(len(v))                                                  # more texels where the eye goes: xatlas shares them out by surface
        owner = np.zeros(len(v), int)
        owner[t] = self.part[:, None]
        for k, f in (density or {}).items():
            if k not in self.names:
                raise SystemExit(f'hard.Atlas: density for {k!r}, which is not a part of {name}: {", ".join(self.names)}')
            scale[owner == self.names.index(k)] = f
        fair = math.sqrt(np.linalg.norm(np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]), axis=1).sum() / 2 / 0.62) / size     # metres per texel if the sheet were well filled
        src, t, cuts = self._shorter(v, t, 0.80 * size * fair)
        v, n, scale, owner = v[src], n[src], scale[src], owner[src]
        a = xatlas.Atlas()
        co, po = xatlas.ChartOptions(), xatlas.PackOptions()
        co.max_cost, co.normal_deviation_weight, co.roundness_weight, co.straightness_weight, co.normal_seam_weight = 3.0, 1.2, 0.05, 4.0, 1.0
        po.resolution, po.padding, po.bilinear, po.rotate_charts = size, pad, True, True
        a.add_mesh((v * 1000 * scale[:, None]).astype(np.float32), t.astype(np.uint32), n.astype(np.float32))
        a.generate(co, po)
        m, tri, uv = a[0]
        if a.atlas_count != 1:
            raise SystemExit(f'hard.Atlas: {name} needs {a.atlas_count} atlases')
        self.v, self.n, self.tri, self.uv = v[m], unit(n[m]), tri.astype(int), uv.astype(float)          # v of the uv upwards
        self.owner = owner[m]
        e = self.uv[self.tri]
        flip = ((e[:, 1, 0] - e[:, 0, 0]) * (e[:, 2, 1] - e[:, 0, 1]) - (e[:, 1, 1] - e[:, 0, 1]) * (e[:, 2, 0] - e[:, 0, 0])) < 0
        if flip.mean() > 0.5:
            self.uv[:, 0] = 1 - self.uv[:, 0]
        px = np.stack([self.uv[:, 0] * size, (1 - self.uv[:, 1]) * size], 1)[self.tri]
        ids, bary = jit.raster(px.astype(np.float64), size, size)
        thin = self._slivers(px, ids, bary)
        self.on = ids >= 0
        self.ids, self.thin = ids[self.on], thin[self.on]
        g = lambda x: jit.interp(self.ids, bary[self.on], self.tri, np.ascontiguousarray(x, np.float32))
        self.p, self.nn = g(self.v * 1000), unit(g(self.n))
        area = np.linalg.norm(np.cross(self.v[self.tri[:, 1]] - self.v[self.tri[:, 0]], self.v[self.tri[:, 2]] - self.v[self.tri[:, 0]]), axis=1).sum() / 2 * 1e6
        self.mm = math.sqrt(area / max(1, len(self.ids)))
        self.lean = None
        self.ao = np.ones(len(self.ids), np.float32)
        self.ridge = self.hollow = self.ridge2 = self.hollow2 = np.zeros(len(self.ids), np.float32)
        print(f'ATLAS {name}: {len(self.tri)} tris, {a.chart_count} charts, {self.on.mean() * 100:.0f} % of {size} px used, {self.mm:.2f} mm per texel' + (f'; {cuts} seams across long parts' if cuts else ''))

    @staticmethod
    def _slivers(px, ids, bary):
        """Texels for the triangles that are so narrow that no texel's centre lies in them: a chart made of such would show the empty sheet, a black hairline on the
        thing. Fills ids and bary in place; returns which texels these are."""
        thin, n = np.zeros(ids.shape, bool), len(px)
        none = np.nonzero(np.bincount(ids[ids >= 0], minlength=n) == 0)[0]
        if not len(none):
            return thin
        P, at = px[none], np.arange(len(none))
        L = np.linalg.norm(P - np.roll(P, -1, 1), axis=2)
        e, k = L.argmax(1), np.ceil(L.max(1) / 0.5).astype(int) + 1
        i = np.repeat(at, k)
        t = (np.arange(k.sum()) - np.repeat(np.cumsum(k) - k, k)) / np.maximum(np.repeat(k, k) - 1, 1)
        w = np.zeros((len(i), 3))
        w[np.arange(len(i)), e[i]], w[np.arange(len(i)), (e[i] + 1) % 3] = 1 - t, t
        x, y = np.floor((P[i] * w[..., None]).sum(1)).astype(int).clip(0, ids.shape[0] - 1).T
        free = np.nonzero(ids[y, x] < 0)[0]
        ids[y[free], x[free]], bary[y[free], x[free]], thin[y[free], x[free]] = none[i[free]], w[free, :2], True
        return thin

    def _shorter(self, v, t, most):
        """Seams across every part longer than `most` metres, so that a blade lies on the sheet in lengths and does not shrink everything to fit in one piece. The
        corners along a seam are doubled with the same normals: it cannot be seen. Returns which corner each new one was, the triangles, how many seams."""
        cuts, src, t = 0, np.arange(len(v)), t.copy()
        for i in range(len(self.names)):
            on = np.nonzero(self.part == i)[0]
            if not len(on):
                continue
            c = v[t[on]].mean(1)
            ax = np.linalg.svd(c[:: max(1, len(c) // 4000)] - c.mean(0), full_matrices=False)[2][0]
            x = v[np.unique(t[on])] @ ax
            k = math.ceil((x.max() - x.min()) / most)
            if k < 2:
                continue
            slab = np.clip(((c @ ax - x.min()) / (x.max() - x.min()) * k).astype(int), 0, k - 1)
            key, back = np.unique(np.stack([t[on].ravel(), np.repeat(slab, 3)], 1), axis=0, return_inverse=True)
            t[on] = back.reshape(-1, 3) + len(src)
            src = np.concatenate([src, key[:, 0]])
            cuts += k - 1
        use, back = np.unique(t, return_inverse=True)
        return src[use], back.reshape(-1, 3), cuts

    # ---------------------------------------------- what the geometry says
    def mesh(self, name, level=None):
        """The thing, or one of its levels of detail, as a Blender object without a material. Every triangle has corners of its own: Blender stores given normals
        relative to the fan of faces round a vertex, and in a fan with slivers it loses them (up to 90 degrees off, wedges of light in the picture, not in the file)."""
        v, n, at, tri = (self.v, self.n, self.uv, self.tri) if level is None else self.levels[level]
        c = tri.ravel()
        me = bpy.data.meshes.new(name)
        me.from_pydata(v[c].tolist(), [], np.arange(len(c)).reshape(-1, 3).tolist())
        uv = me.uv_layers.new(name='UVMap')
        uv.data.foreach_set('uv', at[c].astype(np.float32).ravel())
        me.polygons.foreach_set('use_smooth', np.ones(len(tri), bool))
        me.normals_split_custom_set_from_vertices(n[c].tolist())
        return F.link(bpy.data.objects.new(name, me))

    def occlude(self, reach=0.03, samples=32):
        """Ambient occlusion of the whole thing, baked by Cycles."""
        ob = self.mesh('_ao')
        a = _bake_ao(ob, self.size, reach, samples, 6)[:, :, :1].copy()              # a smaller bake misses the smallest charts: they come out black
        bpy.data.objects.remove(ob)
        yy, xx = np.nonzero(self.on)
        self.ao = np.clip(jit.sample(np.ascontiguousarray(a), (xx + 0.5) / self.size, (yy + 0.5) / self.size)[:, 0], 0, 1)
        if self.thin.any():                                                     # the bake does not reach those either: they take the light of what lies beside them
            full = np.nonzero(~self.thin)[0]
            d, i = cKDTree(self.p[full]).query(self.p[self.thin], 4, workers=-1)
            k = (self.nn[full[i]] * self.nn[self.thin][:, None]).sum(-1).clip(0.02) ** 4 / (d + 0.05)
            self.ao[self.thin] = (self.ao[full[i]] * k).sum(1) / k.sum(1)
        return self

    def edges(self, fine=0.9, wide=3.5):
        """Ridges and hollows: how far the surface round a point falls below its tangent plane, or rises above it. Neighbouring parts count too, so dirt
        gathers where a plate meets the wood."""
        rng = np.random.default_rng(self.seed)
        P = self.v[self.tri] * 1000
        a = np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1) / 2
        for r, ka, kb in ((fine, 'ridge', 'hollow'), (wide, 'ridge2', 'hollow2')):
            m = min(1500000, int(a.sum() / (r * 0.28) ** 2))
            k = rng.choice(len(a), m, p=a / a.sum())
            r1, r2 = np.sqrt(rng.random(m)), rng.random(m)
            q = P[k, 0] * (1 - r1)[:, None] + P[k, 1] * (r1 * (1 - r2))[:, None] + P[k, 2] * (r1 * r2)[:, None]
            t = cKDTree(q)
            some = np.arange(0, len(self.p), max(1, int((r * 0.18 / self.mm) ** 2)))      # it varies slowly against r: sampled, then spread
            c = np.zeros(len(some), np.float32)
            for i in range(0, len(some), 200000):
                j = some[i:i + 200000]
                d, w = t.query(self.p[j], 26, distance_upper_bound=r, workers=-1)
                ok = np.isfinite(d)
                w = np.where(ok, w, 0)
                h = ((self.p[j][:, None] - q[w]) * self.nn[j][:, None]).sum(-1) * ok
                c[i:i + 200000] = h.sum(1) / np.maximum(ok.sum(1), 1) / r
            if len(some) < len(self.p):
                d, w = cKDTree(self.p[some]).query(self.p, 6, workers=-1)
                g = (self.nn[some[w]] * self.nn[:, None]).sum(-1).clip(0.02) ** 4 / (d + 0.05)
                c = (c[w] * g).sum(1) / g.sum(1)
            setattr(self, ka, step(0.025, 0.16, c).astype(np.float32))
            setattr(self, kb, step(0.02, 0.14, -c).astype(np.float32))
        return self

    # ---------------------------------------------- paint
    def paint(self, looks, grime=1.0):
        """looks: {part name or material label: painter}. A painter takes Texels and returns (linear colour, roughness, metal, height in mm), and, where the
        thing gives light of its own, that light (linear RGB) as a fifth."""
        n = len(self.ids)
        self.base, self.rough, self.metal, self.h = np.zeros((n, 3), np.float32), np.full(n, 0.5, np.float32), np.zeros(n, np.float32), np.zeros(n, np.float32)
        self.glow = None
        N, self.n = self.n, self.nn                                             # Texels reads the texel normals as n
        used = set()
        for i, name in enumerate(self.names):
            for lab in np.unique(self.label[self.part == i]):
                key = name if name in looks else lab
                if key not in looks:
                    raise SystemExit(f'hard.paint: no look for part {name!r} (label {lab!r}); have {", ".join(looks)}')
                used.add(key)
                on = np.nonzero((self.part[self.ids] == i) & (self.label[self.ids] == lab))[0]
                if not len(on):
                    continue
                t = Texels(self, on, self.seed * 100 + i)
                c, r, m, h, *light = looks[key](t)
                self.base[on], self.rough[on], self.metal[on], self.h[on] = c, r, m, h
                if light:
                    self.glow = np.zeros((n, 3), np.float32) if self.glow is None else self.glow
                    self.glow[on] = light[0]
        self.n = N
        if set(looks) - used:
            print('  hard.paint: looks never used:', ', '.join(sorted(set(looks) - used)))
        # grime where parts meet, whatever they are made of: hands and sea air leave it, cloth does not reach it
        g = grime * np.clip(0.75 * self.hollow + 0.5 * self.hollow2 + 0.6 * step(0.55, 0.15, self.ao), 0, 1)
        q = Texels.__new__(Texels)
        q.p, q.seed, q.mm = self.p, self.seed, self.mm
        g = (g * (0.45 + 0.75 * q.noise(2.2, 3, 77))).clip(0, 0.92)
        self.base = lerp(self.base, (0.022, 0.017, 0.012), g * 0.72)
        self.rough = self.rough + (0.78 - self.rough) * g * 0.7
        self.metal = self.metal * (1 - 0.7 * g)
        if self.glow is not None:
            self.glow = self.glow * (1 - 0.8 * g)[:, None]
        return self

    def image(self, a, fill):
        c = a.shape[1]
        out = np.zeros((self.size, self.size, c), np.float32)
        out[self.on] = a
        out, m = jit.dilate(out, self.on, 10)
        out[~m] = fill
        return out

    def normals(self):
        """Tangent space normals (OpenGL) of the painted height and of what the corners' shading lacks, one for every texel."""
        s = self.size
        H = np.zeros((s, s), np.float32)
        H[self.on] = self.h
        own = np.full((s, s), -1, np.int64)
        own[self.on] = self.ids
        def slope(axis):
            a, b = np.roll(H, -1, axis), np.roll(H, 1, axis)
            oa, ob = np.roll(self.on, -1, axis), np.roll(self.on, 1, axis)
            num = np.where(oa, a, H) - np.where(ob, b, H)
            return num / np.maximum(oa.astype(np.float32) + ob, 1) / self.mm
        gx, gy = slope(1)[self.on], -slope(0)[self.on]
        if self.lean is not None:                                               # and what the simplified corners' shading lacks of the full form
            gx, gy = gx - self.lean[:, 0], gy - self.lean[:, 1]
        return unit(np.stack([-gx, -gy, np.ones_like(gx)], -1)).astype(np.float32)

    def dulled(self, n):
        """The roughness, raised where the normals jump from texel to texel: what would glitter as single sparks gives one broad gleam (Toksvig's rule over 3 x 3 texels)."""
        from scipy.ndimage import uniform_filter
        a = np.zeros((self.size, self.size, 4), np.float32)
        a[self.on, :3], a[self.on, 3] = n, 1.0
        a = uniform_filter(a, (3, 3, 1), mode='constant')[self.on]
        L = np.clip(np.linalg.norm(a[:, :3], axis=1) / a[:, 3], 0.5, 1.0)
        return np.sqrt(self.rough.clip(0.04, 1) ** 2 + 0.5 * (1 - L) / L)

    def save(self, folder, stem, quality=92):
        """<stem>_BaseColor.jpg, _Normal.jpg, _ORM.jpg, and _Emissive.jpg for a thing that gives light."""
        os.makedirs(folder, exist_ok=True)
        out, n = {}, self.normals()
        for tag, a in (('BaseColor', self.image(_encode(self.base).astype(np.float32), 0.0)), ('Normal', self.image(n * 0.5 + 0.5, (0.5, 0.5, 1.0))),
                       ('ORM', self.image(np.stack([self.ao * 0.85 + 0.15, self.dulled(n).clip(0.04, 1), self.metal.clip(0, 1)], 1).astype(np.float32), 0.5)),
                       *([] if self.glow is None else [('Emissive', self.image(_encode(self.glow).astype(np.float32), 0.0))])):
            out[tag] = os.path.join(folder, f'{stem}_{tag}.jpg')
            Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)).save(out[tag], quality=quality - 8 * (tag == 'ORM'), subsampling=0)
        self.maps = out
        return out

    def lods(self, near=2, far=2, first=0.0006, far_size=256, fine=(), budget=36000):
        """Levels of detail as [(vertices, normals, uv, triangles)]: `near` ones share the vertices and the maps of the thing itself; each of the `far` ones, for when it
        is a hand long on the screen, is a skin of its own with small maps of its own, because the seams of the big atlas would hold thousands of triangles in
        place. Level k may stray from the form by first * 2^(k-1) of the thing's length, about a pixel where the engine takes that level, but never by more than a
        share of a part's own thickness: a blade stays a blade. Level 0 is as true as `budget` triangles allow. fine: parts too thin to be seen that far (wire, studs); the far skins leave them out and keep their colour."""
        ext = float((self.v.max(0) - self.v.min(0)).max())
        lost = [k for k in fine if k not in self.names]
        if lost:
            raise SystemExit(f'hard.lods: fine names no part of {self.name}: {", ".join(lost)}')
        out, note, self.far_maps = [], [], []
        self.lean = self.low = None                                             # what the last call of _shade left over belongs to other triangles
        for k in range(near):
            for f in [2 ** (k - 1)] if k else (0.06, 0.08, 0.11, 0.15, 0.20):
                err = ext * first * f
                t = np.concatenate([simplify(self.v, self.tri[self.part == i], min(err, 0.2 * h), self.n, 0.22 * 1.6 ** (k - 1) if k else 0.05 * f / 0.06, uv=self.uv, slip=0.02 / self.size)
                                    for i, h in enumerate(self.thick) if (self.part == i).any()])
                if len(t) <= budget:
                    break
            n, off = self._shade(t, keep=k == 0)
            out.append((self.v, n, self.uv, t))
            note.append(f'{len(t)} ({err * 1000:.2f} mm, shading off by {off:.1f} degrees)')
        for j in range(far):
            err = ext * first * 2 ** (near + j - 1)
            v, n, uv, t, maps, charts = self._far(err, 0.2 + 0.15 * j, far_size >> j, fine)
            out.append((v, n, uv, t))
            self.far_maps.append(maps)
            note.append(f'{len(t)} ({err * 1000:.2f} mm, {far_size >> j} px, {charts} charts)')
        print(f'LODS {self.name}: {len(self.tri)} ->', ', '.join(note) + (f'; far skins without {", ".join(fine)}' if fine else ''))
        self.levels, self.near = out, near
        return out

    def _shade(self, tri, keep=False):
        """Corner normals for a simplified level, so that across its larger triangles it shades as the full form does: the best fit over all texels. With the
        full form's own normals one bent corner throws a wedge of light over a whole flat side. keep: remember what is still missing, for the normal map; the next
        levels wear the same map, so they aim at the shading that level had without it. Corners that were one before the sheet was cut up stay one: no seam shows.
        Returns the normals and the shading's error in degrees that 99 % of the texels stay under."""
        from scipy.sparse import coo_matrix, diags
        from scipy.sparse.linalg import cg
        px = np.stack([self.uv[:, 0] * self.size, (1 - self.uv[:, 1]) * self.size], 1)
        ids, bary = jit.raster(px[tri].astype(np.float64), self.size, self.size)
        ids, bary = ids[self.on], bary[self.on]
        on = np.nonzero(ids >= 0)[0]
        c, w = tri[ids[on]], bary[on].astype(float)
        if w.shape[1] == 2:
            w = np.concatenate([w, 1 - w.sum(1, keepdims=True)], 1)
        goal = self.nn if keep or self.low is None else self.low
        _, first, one = np.unique(np.concatenate([np.round(self.v * 1e7), np.round(self.n * 1e4)], 1).astype(np.int64), axis=0, return_index=True, return_inverse=True)
        one, own = one.ravel(), self.n[first].astype(float)
        A = coo_matrix((w.ravel(), (np.repeat(np.arange(len(on)), 3), one[c].ravel())), (len(on), len(own))).tocsr()
        G = (A.T @ A).tocsr()
        hold = 0.02 * G.diagonal() + 0.05                                        # a corner that covers next to nothing keeps the form's own normal
        L, b = G + diags(hold), A.T @ goal[on].astype(float) + hold[:, None] * own
        n = np.stack([cg(L, b[:, i], own[:, i], rtol=1e-5, maxiter=300)[0] for i in range(3)], 1)
        bad = (unit(n) * own).sum(1) < 0.2                                       # never turned over
        n = np.where(bad[:, None], own, unit(n))
        low, n = unit(A @ n), n[one]
        if keep:
            self.low = self.nn.copy()
            self.low[on] = low
            self.lean = np.zeros((len(self.ids), 2), np.float32)
            P, Q = self.v[tri], self.uv[tri]
            e1, e2, d1, d2 = P[:, 1] - P[:, 0], P[:, 2] - P[:, 0], Q[:, 1] - Q[:, 0], Q[:, 2] - Q[:, 0]
            det = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
            s = np.where(det < 0, -1.0, 1.0)[:, None]
            tu, tv = unit((e1 * d2[:, 1:] - e2 * d1[:, 1:]) * s)[ids[on]], unit((e2 * d1[:, :1] - e1 * d2[:, :1]) * s)[ids[on]]
            tu = unit(tu - low * (tu * low).sum(1, keepdims=True))
            tv = tv - low * (tv * low).sum(1, keepdims=True)
            tv = unit(tv - tu * (tv * tu).sum(1, keepdims=True))
            q = self.nn[on]
            up = np.maximum((q * low).sum(1), 0.25)
            self.lean[on] = np.clip(np.stack([(q * tu).sum(1) / up, (q * tv).sum(1) / up], 1), -1.2, 1.2)
        return n, float(np.degrees(np.percentile(np.arccos(np.clip((low * goal[on]).sum(1), -1, 1)), 99)))

    def _far(self, err, share, size, fine):
        """One far level: its own skin, charts and maps, with the look of what lies under it."""
        import xatlas
        V, T, B, base = [], [], [], 0
        for i, h in enumerate(self.thick):                                      # every part by itself: what only touches must not be sewn together
            t = self.tri[self.part == i]
            if not len(t) or self.names[i] in fine:
                continue
            use, t = np.unique(t, return_inverse=True)
            _, one, back = np.unique(np.round(self.v[use] * 2e4).astype(int), axis=0, return_index=True, return_inverse=True)
            v, t = self.v[use][one], back.ravel()[t.reshape(-1, 3)]
            t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 2] != t[:, 0])]
            n = np.zeros_like(v)
            np.add.at(n, back.ravel(), self.n[use])
            t = simplify(v, t, min(err, share * h), unit(n), 0.6, True)
            if not len(t):
                continue
            g, n, t = _creased(v, t, self.crease[i])
            V.append((v[g], n))
            B.append(np.full(len(g), math.cos(math.radians(1.18 * self.crease[i]))))
            T.append(t + base)
            base += len(g)
        v, n, t, near = np.concatenate([a for a, _ in V]), np.concatenate([b for _, b in V]), np.concatenate(T), np.concatenate(B)
        a, co, po = xatlas.Atlas(), xatlas.ChartOptions(), xatlas.PackOptions()
        co.max_cost, co.normal_deviation_weight, co.roundness_weight, co.straightness_weight, co.normal_seam_weight = 30.0, 0.35, 0.01, 1.0, 0.0
        po.resolution, po.padding, po.bilinear, po.rotate_charts = size, 2, True, True
        a.add_mesh((v * 1000).astype(np.float32), t.astype(np.uint32), n.astype(np.float32))
        a.generate(co, po)
        if a.atlas_count != 1:
            raise SystemExit(f'hard.lods: a far skin of {self.name} does not fit into {size} px')
        m, t, uv = a[0]
        v, n, t, uv, near = v[m], n[m], t.astype(int), uv.astype(float), near[m]
        some = np.arange(0, len(self.p), 5)                                     # every far texel and corner takes the mean of what lies under it on the thing itself
        tree = cKDTree(self.p[some])
        def under(p, m, k):
            d, w = tree.query(p, k, workers=-1)
            w = some[w]
            return w, (self.nn[w] * m[:, None]).sum(-1).clip(0.03) ** 2 / (d + 0.3)
        w, k = under(v * 1000, n, 24)
        n = unit(n * 0.15 + (self.nn[w] * (k * ((self.nn[w] * n[:, None]).sum(-1) > near[:, None]))[..., None]).sum(1) / k.sum(1)[:, None])
        ids, bary = jit.raster((np.stack([uv[:, 0], 1 - uv[:, 1]], 1) * size)[t].astype(np.float64), size, size)
        on = ids >= 0
        g = lambda x: jit.interp(ids[on], bary[on], t, np.ascontiguousarray(x, np.float32))
        w, k = under(g(v * 1000), unit(g(n)), 48)
        k = k / k.sum(1)[:, None]
        mean = lambda x: (x[w] * (k[..., None] if x.ndim > 1 else k)).sum(1).astype(np.float32)
        light = self.base @ np.array([0.2126, 0.7152, 0.0722], np.float32) + 1e-4
        metal = mean(self.metal * light) / mean(light)                          # by the light each gives back: brass wire over black wood is not half-metal grey
        maps = {}
        for tag, c in (('BaseColor', _encode(mean(self.base)).astype(np.float32)), ('ORM', np.stack([mean(self.ao) * 0.85 + 0.15, mean(self.rough).clip(0.04, 1), metal.clip(0, 1)], 1)),
                       *([] if self.glow is None else [('Emissive', _encode(mean(self.glow)).astype(np.float32))])):
            img = np.zeros((size, size, 3), np.float32)
            img[on] = c
            img, ok = jit.dilate(img, on, 6)
            img[~ok] = c.mean(0)
            maps[tag] = img
        return v, n, uv, t, maps, a.chart_count

    def write(self, out_dir, frame, quality=90, **levels):
        """<out_dir>/<name>/<name>.gltf + .bin + maps. frame: (R, t) from the script's frame to the game's (metres, z up; the file's own axes are
        (-x, z, y), as in every model of the game). Levels are nodes <name>, <name>_lod1 ...: the endings O3DE's scene builder sorts by
        (Gems/SceneProcessing/Registry/SoftNameSettings.setreg, release 2605.0). Further words go to lods()."""
        from figure import _Bin, gltf_v
        R, t = np.asarray(frame[0], float), np.asarray(frame[1], float)
        if abs(np.linalg.det(R) - 1) > 1e-6:
            raise SystemExit('hard.write: the frame must be a pure rotation')
        self.lods(**levels)
        stem = self.name[3:] if self.name.startswith('SM_') else self.name
        folder = os.path.join(out_dir, self.name)
        for f in os.listdir(folder) if os.path.isdir(folder) else ():           # its own older files: a level that is gone must not leave its maps behind
            if f.startswith(('T_' + stem + '_', self.name + '.')):
                os.remove(os.path.join(folder, f))
        maps = self.save(folder, 'T_' + stem, quality)
        files = [maps[k] for k in ('BaseColor', 'ORM', 'Normal')]
        mats = [{'name': 'M_' + stem, 'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}, 'metallicRoughnessTexture': {'index': 1}, 'metallicFactor': 1.0, 'roughnessFactor': 1.0},
                 'occlusionTexture': {'index': 1}, 'normalTexture': {'index': 2}}]
        if self.glow is not None:
            mats[0] |= {'emissiveTexture': {'index': len(files)}, 'emissiveFactor': [1.0, 1.0, 1.0]}
            files.append(maps['Emissive'])
        for j, maps_ in enumerate(self.far_maps):
            i = len(files)
            for tag, im in maps_.items():
                files.append(os.path.join(folder, f'T_{stem}_Lod{self.near + j}_{tag}.jpg'))
                Image.fromarray((np.clip(im, 0, 1) * 255 + 0.5).astype(np.uint8)).save(files[-1], quality=quality, subsampling=0)
            light = {'emissiveTexture': {'index': i + 2}, 'emissiveFactor': [1.0, 1.0, 1.0]} if 'Emissive' in maps_ else {}
            mats.append(light | {'name': f'M_{stem}_Lod{self.near + j}', 'pbrMetallicRoughness': {'baseColorTexture': {'index': i}, 'metallicRoughnessTexture': {'index': i + 1}, 'metallicFactor': 1.0,
                                                                                       'roughnessFactor': 1.0}, 'occlusionTexture': {'index': i + 1}})
        b, meshes, nodes = _Bin(), [], []
        for k, (v, n, uv, tri) in enumerate(self.levels):
            use, i = np.unique(tri, return_inverse=True)
            name = self.name + (f'_lod{k}' if k else '')
            i = i.astype(np.uint16 if len(use) < 65535 else np.uint32).ravel()
            at = {'POSITION': b.add(gltf_v(v[use] @ R.T + t).astype(np.float32), 'VEC3', bounds=True), 'NORMAL': b.add(gltf_v(n[use] @ R.T).astype(np.float32), 'VEC3'),
                  'TEXCOORD_0': b.add(np.stack([uv[use, 0], 1 - uv[use, 1]], 1).astype(np.float32), 'VEC2')}
            meshes.append({'name': name, 'primitives': [{'attributes': at, 'indices': b.add(i, 'SCALAR', 34963), 'material': max(0, k - self.near + 1)}]})
            nodes.append({'name': name, 'mesh': k})
        g = {'asset': {'version': '2.0', 'generator': 'Dark Arisen forge (hard surfaces)'}, 'scene': 0, 'scenes': [{'nodes': list(range(len(nodes)))}], 'nodes': nodes, 'meshes': meshes,
             'materials': mats, 'textures': [{'source': i, 'sampler': 0} for i in range(len(files))], 'images': [{'uri': os.path.basename(f)} for f in files],
             'samplers': [{'magFilter': 9729, 'minFilter': 9987, 'wrapS': 33071, 'wrapT': 33071}],
             'accessors': b.acc, 'bufferViews': b.views, 'buffers': [{'uri': self.name + '.bin', 'byteLength': len(b.data)}]}
        with open(os.path.join(folder, self.name + '.bin'), 'wb') as f:
            f.write(bytes(b.data))
        with open(os.path.join(folder, self.name + '.gltf'), 'w') as f:
            f.write(json.dumps(g, indent=1) + '\n')
        print(f'WRITE {folder}: {sum(os.path.getsize(os.path.join(folder, f)) for f in os.listdir(folder)) / 1e6:.1f} MB')
        return folder

    def object(self, level=None):
        """The thing, or one of its levels, as a Blender object with its material on the saved maps."""
        far = level is not None and level >= self.near
        ob = self.mesh(self.name + ('' if level is None else f'_level{level}'), level)
        if far:
            m = bpy.data.materials.new(f'M_{self.name}_{level}')
            m.use_nodes = True
            nt, b = m.node_tree, m.node_tree.nodes['Principled BSDF']
            im = []
            for tag in self.far_maps[level - self.near]:
                x = self.far_maps[level - self.near][tag]
                i = bpy.data.images.new('far_' + tag, x.shape[1], x.shape[0], alpha=False)
                if tag == 'ORM':
                    i.colorspace_settings.name = 'Non-Color'
                i.pixels.foreach_set(np.concatenate([x[::-1], np.ones((*x.shape[:2], 1), np.float32)], 2).astype(np.float32).ravel())
                q = nt.nodes.new('ShaderNodeTexImage')
                q.image = i
                im.append(q)
            sep = nt.nodes.new('ShaderNodeSeparateColor')
            nt.links.new(im[0].outputs['Color'], b.inputs['Base Color'])
            nt.links.new(im[1].outputs['Color'], sep.inputs['Color'])
            nt.links.new(sep.outputs['Green'], b.inputs['Roughness'])
            nt.links.new(sep.outputs['Blue'], b.inputs['Metallic'])
            if len(im) > 2:
                nt.links.new(im[2].outputs['Color'], b.inputs['Emission Color'])
                b.inputs['Emission Strength'].default_value = 1.0
        else:
            im = []
            for tag in ('BaseColor', 'Normal', 'ORM', *(['Emissive'] if self.glow is not None else [])):
                i = bpy.data.images.load(self.maps[tag], check_existing=True)
                if tag in ('Normal', 'ORM'):
                    i.colorspace_settings.name = 'Non-Color'
                im.append(i)
            m = F.game_material('M_' + self.name, *im)
        ob.data.materials.append(m)
        return ob


# ------------------------------------------------------------------ materials
# Each maker takes its options and returns the painter. Colours linear, from measured metals and from photographs of the real thing.

def steel(brown=0.30, polish=0.55, pits=0.25, along=None, scratch=60, tint=(0.52, 0.515, 0.505), oxide=(0.115, 0.082, 0.060), flow=1.0):
    """Iron and steel that is cared for but used: grey-brown oxide in clouds, bright where hands and leather rub, pitted where it was let be. flow: how far the
    clouds are drawn out along the thing, as wiping it with an oily rag does."""
    def f(t):
        run = None if along is None or flow == 1 else (along, flow)
        cloud = t.noise(16, 5, 1, run) * 0.65 + t.noise(3.0, 4, 2, run) * 0.35
        m = np.clip(brown * 1.5 * step(0.36, 0.68, cloud) + 0.45 * brown * step(0.45, 0.62, t.noise(0.9, 3, 3)) + 0.55 * t.hollow + 0.35 * t.hollow2 - 0.75 * t.ridge - 0.25 * t.ridge2, 0, 1)
        c = lerp(tint, oxide, m)
        c = c * (0.90 + 0.20 * t.noise(5, 4, 4))[:, None]
        big = 0.25 + 1.5 * step(0.35, 0.75, t.noise(2.2, 2, 12))                 # of every size, ragged, and in company
        spots = step(0.30, 0.12, (t.spots(2.6, 5) + 0.22 * (t.noise(0.5, 3, 13) - 0.5)) / big) * step(0.54, 0.70, t.noise(11, 3, 6)) * pits * 1.6
        c = lerp(c, (0.060, 0.026, 0.012), step(0, 0.5, spots) * 0.92)            # dark first, dull after: no pale fringe where metal ends and rust begins
        r = 0.50 - 0.26 * polish + 0.26 * m + 0.13 * (t.noise(1.8, 4, 7) - 0.5) + 0.30 * spots - 0.06 * t.ridge
        s = t.scratches(scratch, 14, 0.05, along, 0.5, 8) if scratch else 0 * r
        c = lerp(c, np.asarray(tint) * 1.12, 0.45 * s * (1 - m * 0.4))
        r = r + 0.10 * s
        h = -0.030 * spots - 0.010 * s - 0.010 * m * t.noise(0.6, 3, 9) + 0.012 * (t.noise(6, 3, 10) - 0.5)
        if along is not None:                                                   # the draw file's and the stone's marks
            g = t.noise(0.16, 2, 11, (along, 60))
            h = h + 0.0035 * (g - 0.5)
            r = r + 0.10 * (g - 0.5)
        return c, r, 1 - 0.80 * step(0.45, 0.95, spots) - 0.25 * m, h
    return f


def brass(age=0.45, polish=0.6, scratch=40, clean=(0.78, 0.53, 0.205), patina=(0.215, 0.128, 0.046), verdigris=0.6):
    """Cast brass: honey bright on what is touched, brown in the open, nearly black in the corners, a breath of green where salt sat."""
    def f(t):
        cloud = t.noise(11, 5, 1) * 0.6 + t.noise(2.4, 4, 2) * 0.4
        m = np.clip(age * 1.45 * step(0.34, 0.70, cloud) + 0.75 * t.hollow + 0.45 * t.hollow2 - 0.70 * t.ridge - 0.30 * t.ridge2, 0, 1)
        c = lerp(clean, patina, m) * (0.92 + 0.16 * t.noise(4, 3, 3))[:, None]
        green = step(0.62, 0.78, t.noise(5, 4, 4)) * step(0.25, 0.8, t.hollow + t.hollow2) * verdigris
        c = lerp(c, (0.075, 0.115, 0.075), green)
        s = t.scratches(scratch, 9, 0.05, None, 1, 5) if scratch else np.zeros(len(t), np.float32)
        r = 0.44 - 0.24 * polish + 0.28 * m + 0.10 * (t.noise(1.4, 3, 6) - 0.5) + 0.25 * green + 0.10 * s
        h = 0.030 * (t.noise(5.5, 3, 7) - 0.5) - 0.010 * s - 0.012 * step(0.68, 0.8, t.noise(0.8, 2, 8))
        return c, r, 1 - 0.55 * green - 0.15 * m, h
    return f


def bronze(age=0.55, polish=0.5, scratch=40, verdigris=0.8):
    """Bell and gun metal: redder than brass, brown-black where it was left alone."""
    return brass(age, polish, scratch, (0.66, 0.385, 0.185), (0.105, 0.058, 0.028), verdigris)


def silver(age=0.35, polish=0.8, scratch=40):
    """Silver, bright where it is rubbed, brown and then black with tarnish in the corners."""
    return brass(age, polish, scratch, (0.84, 0.815, 0.77), (0.105, 0.080, 0.058), 0.0)


def gold(age=0.2, polish=0.8, scratch=30):
    """Gold does not tarnish: dirt in the corners is all its age."""
    return brass(age, polish, scratch, (0.94, 0.62, 0.235), (0.40, 0.215, 0.070), 0.0)


def blued(polish=0.7, wear=0.6, along=None):
    """Fire-blued steel, worn back to grey along every edge a holster or a hand rubs."""
    grey = steel(0.25, polish, 0.2, along)
    def f(t):
        c, r, m, h = grey(t)
        off = np.clip(wear * (1.1 * t.ridge + 0.5 * t.ridge2) + 0.5 * wear * step(0.60, 0.75, t.noise(9, 4, 21)), 0, 1)
        return lerp(np.asarray((0.036, 0.042, 0.062), np.float32)[None] * (0.8 + 0.4 * t.noise(18, 3, 22))[:, None], c, off), r * 0.9 + 0.04, m, h
    return f


def bone(color=(0.62, 0.515, 0.345), veins=0.0, vein=(0.085, 0.052, 0.034), along=(1, 0, 0), polish=0.6, sheen=0.0):
    """Bone and ivory: cream, worn pale on the ridges, brown in the hollows, with the fine dark pores that run along every bone. veins 0..1: a net of dark veins
    under the surface (dragon-bone). sheen 0..1: how metallic it is (dragon-bone alloy)."""
    def f(t):
        c = np.asarray(color, np.float32) * (0.80 + 0.40 * t.noise(24, 4, 1, (along, 3)))[:, None]
        c = lerp(c, np.asarray(color) * (0.50, 0.40, 0.29), np.clip(0.75 * t.hollow + 0.6 * t.hollow2 + 0.45 * step(0.52, 0.78, t.noise(13, 4, 2, (along, 2))), 0, 0.9))
        c = lerp(c, np.minimum(np.asarray(color) * 1.35, 0.9), 0.6 * np.clip(t.ridge + 0.5 * t.ridge2, 0, 1))
        pore = step(0.63, 0.80, t.noise(0.30, 2, 3, (along, 18))) * step(0.42, 0.60, t.noise(8, 3, 4))
        c = lerp(c, np.asarray(vein), 0.55 * pore)
        r = 0.62 - 0.34 * polish + 0.12 * (t.noise(4, 4, 5) - 0.5) + 0.2 * pore + 0.12 * t.hollow2
        h = -0.035 * pore + 0.03 * (t.noise(7, 3, 6) - 0.5)
        if veins:
            net = np.clip(t.net(30, 0.55, 7, (along, 2.2)) * (0.45 + 0.75 * t.noise(20, 3, 9)) + 0.6 * t.net(12, 0.30, 8, (along, 1.8)) * step(0.48, 0.64, t.noise(26, 3, 10)), 0, 1) * veins
            c = lerp(c, np.asarray(vein), 0.72 * net)
            h = h - 0.02 * net
        return c, r, np.full(len(t), sheen, np.float32), h
    return f


def horn(color=(0.040, 0.027, 0.018), streak=(0.26, 0.155, 0.070), along=(1, 0, 0), polish=0.75):
    """Polished horn: nearly black, with paler streaks that show through along its growth."""
    def f(t):
        g = step(0.48, 0.82, t.noise(9, 5, 1, (along, 9)))
        c = lerp(np.asarray(color, np.float32)[None] * (0.7 + 0.6 * t.noise(3, 3, 2, (along, 12)))[:, None], streak, 0.55 * g)
        return lerp(c, (0.30, 0.22, 0.14), 0.35 * t.ridge), 0.52 - 0.32 * polish + 0.12 * t.noise(3, 4, 3) + 0.10 * t.hollow2, np.zeros(len(t), np.float32), 0.02 * (t.noise(0.5, 2, 4, (along, 25)) - 0.5)
    return f


def rope(color=(0.30, 0.215, 0.120), axis=((0, 0, 0), (1, 0, 0)), pitch=2.3, lay=2.2, tar=0.0):
    """The strands of a cord wound round a grip by pieces.cord(). axis: a point on the grip's middle line and its direction; pitch: mm from turn to turn (2.06 * r);
    lay: mm from strand to strand; tar 0..1: marline is black with it."""
    def f(t):
        o, d = np.asarray(axis[0], np.float32), unit(np.asarray(axis[1], np.float32))
        q = t.p - o
        x = q @ d
        e = q - x[:, None] * d
        u = np.cross(d, (0, 0, 1) if abs(d[2]) < 0.9 else (1, 0, 0))
        u = unit(u)
        a = np.arctan2(e @ np.cross(d, u), e @ u)
        along = np.linalg.norm(e, axis=1).mean() * a                            # how far along the cord, and how far across it
        s = np.cos(2 * math.pi * (along / lay + 0.75 * x / pitch))
        fuzz = t.noise(0.35, 3, 1)
        c = np.asarray(color, np.float32) * (0.62 + 0.30 * (0.5 + 0.5 * s) + 0.35 * t.noise(6, 4, 2))[:, None]
        c = lerp(c, np.asarray(color) * 0.28, np.clip(0.8 * step(-0.45, -0.95, s) + 0.5 * t.hollow, 0, 0.9))
        c = lerp(c, (0.022, 0.018, 0.015), tar)
        return c, 0.90 - 0.30 * tar + 0.08 * (fuzz - 0.5), np.zeros(len(t), np.float32), 0.16 * s + 0.05 * (fuzz - 0.5)
    return f


def painted(under, color, rough=0.45, chips=0.5, thick=0.12):
    """A coat of paint over another painter's material, gone where things knocked against it."""
    def f(t):
        c, r, m, h, *more = under(t)
        off = step(0.52, 0.60, t.noise(6, 5, 31) * 0.55 + 0.45 * np.clip(chips * (0.9 * t.ridge + 0.6 * t.ridge2) + 0.55 * chips * t.noise(22, 3, 32) + 0.25, 0, 1.4))
        p = np.asarray(color, np.float32) * (0.72 + 0.50 * t.noise(9, 5, 33))[:, None]
        return lerp(p, c, off), lerp(np.full((len(t), 1), rough, np.float32) + 0.2 * (t.noise(3, 4, 34)[:, None] - 0.5), np.asarray(r)[:, None], off)[:, 0], m * off, h * (0.35 + 0.65 * off) + thick * (1 - off)
    return f


WOODS = {   # light and dark figure, late wood, pore darkness, ring spacing in mm, gloss
    'walnut': ((0.205, 0.094, 0.040), (0.062, 0.026, 0.012), 0.55, 4.6, 0.50),
    'oak': ((0.36, 0.215, 0.105), (0.165, 0.086, 0.036), 0.75, 3.0, 0.30),
    'ash': ((0.50, 0.345, 0.185), (0.27, 0.160, 0.075), 0.55, 3.4, 0.30),
    'ebony': ((0.034, 0.024, 0.019), (0.012, 0.008, 0.007), 0.30, 2.5, 0.60),
    'pine': ((0.52, 0.34, 0.165), (0.33, 0.165, 0.062), 0.10, 5.5, 0.22),
}


def wood(kind='walnut', along=(1, 0, 0), centre=(0, 40, 90), wear=0.4, oil=0.6, dents=0.5):
    """Oiled wood cut from a plank: rings about a pith that lay outside the piece, so the figure opens out over curves as real figure does."""
    light, dark, pore, ring, gloss = WOODS[kind]
    def f(t):
        d = unit(np.asarray(along, np.float32))
        q = t.p - np.asarray(centre, np.float32)
        x = q @ d
        e = q - x[:, None] * d
        warp = 13.0 * (t.noise(60, 3, 1, (d, 3.5)) - 0.5) + 2.6 * (t.noise(12, 3, 2, (d, 5)) - 0.5)
        r = np.linalg.norm(e, axis=1) + warp
        k = r / ring
        wide = 0.55 + 0.45 * np.interp(np.floor(k) % 7, np.arange(7), [0.2, 0.9, 0.5, 1.0, 0.1, 0.7, 0.4])
        frac = k - np.floor(k)
        late = step(0.35, 0.93, frac) * (1 - step(0.95, 1.0, frac)) * wide
        fig = 0.52 * late + 0.48 * step(0.30, 0.72, t.noise(17, 4, 3, (d, 5)))
        c = lerp(light, dark, np.clip(fig + 0.18 * (t.noise(0.5, 3, 4, (d, 14)) - 0.5), 0, 1))
        curl = 0.5 + 0.5 * np.sin((x + 9 * t.noise(22, 3, 5)) * 0.62)               # chatoyance across the grain
        c = c * (0.93 + 0.14 * curl)[:, None]
        pores = step(0.60, 0.78, t.noise(0.32, 2, 6, (d, 16))) * (0.35 + 0.65 * step(0.2, 0.8, 1 - frac))
        c = lerp(c, np.asarray(dark) * 0.35, pore * pores)
        w = np.clip(wear * (0.95 * t.ridge + 0.55 * t.ridge2) * step(0.32, 0.62, t.noise(3.2, 4, 7)), 0, 1)
        c = lerp(c, np.asarray(light) * 1.45, 0.75 * w)
        dirt = np.clip(0.55 * t.hollow2 + 0.35 * step(0.52, 0.75, t.noise(30, 4, 8)), 0, 1)
        c = c * (1 - 0.42 * dirt)[:, None]
        dent = step(0.24, 0.06, t.spots(15, 9)) * step(0.45, 0.6, t.noise(24, 2, 10)) * dents
        s = t.scratches(int(70 * dents), 11, 0.10, None, 1, 11) if dents else np.zeros(len(t), np.float32)
        c = lerp(c, np.asarray(dark) * 0.5, 0.45 * s + 0.35 * dent)
        rg = 0.62 - 0.36 * oil * gloss / 0.5 + 0.15 * (t.noise(7, 4, 12) - 0.5) + 0.22 * pores * pore + 0.10 * w + 0.12 * dirt + 0.12 * s
        h = -0.045 * pores * pore - 0.22 * dent - 0.05 * s + 0.010 * (t.noise(0.35, 2, 13, (d, 20)) - 0.5) - 0.02 * late * (1 - oil) + 0.05 * (t.noise(9, 3, 14) - 0.5)
        return c, rg, np.zeros(len(t), np.float32), h
    return f


def leather(color=(0.115, 0.052, 0.024), dry=0.4):
    def f(t):
        g = t.spots(1.1, 1)
        c = np.asarray(color, np.float32) * (0.72 + 0.56 * t.noise(5, 4, 2))[:, None]
        c = lerp(c, np.asarray(color) * 2.4, (0.55 * dry * t.ridge + 0.25 * dry * step(0.6, 0.8, t.noise(2.2, 3, 3))).clip(0, 1))
        c = c * (0.78 + 0.22 * step(0.05, 0.35, g))[:, None]
        return c, 0.62 + 0.16 * dry - 0.10 * t.ridge + 0.10 * (t.noise(1.5, 3, 4) - 0.5), np.zeros(len(t), np.float32), 0.05 * step(0.0, 0.4, g) + 0.05 * (t.noise(2.5, 3, 5) - 0.5)
    return f


def flint():
    """Dark chalcedony with a paler rind, waxy, its scars rippled like shell."""
    def f(t):
        a = t.noise(7, 4, 1)
        c = lerp((0.045, 0.041, 0.038), (0.110, 0.099, 0.086), step(0.40, 0.80, a))
        c = lerp(c, (0.34, 0.31, 0.26), (0.45 * step(0.78, 0.95, t.noise(14, 3, 2)) + 0.30 * t.ridge).clip(0, 0.6))
        rip = np.sin(np.linalg.norm(t.p - t.p.mean(0) + 6 * unit(t.n), axis=1) * 5.2 + 3 * a)
        return c, 0.30 + 0.14 * t.noise(1.5, 3, 3), np.zeros(len(t), np.float32), 0.030 * rip * step(0.4, 0.6, t.noise(4, 2, 4)) + 0.05 * (t.noise(1.2, 3, 5) - 0.5)
    return f


def engraved(painter, lines, depth=0.14, width=0.32, axis=1, side=-1):
    """A painter with lines cut into it. lines: polylines in the two coordinates other than `axis`; only surface facing `side` along that axis takes them."""
    from scipy.spatial import cKDTree as K
    keep = [i for i in range(3) if i != axis]
    P = []
    for ln in lines:
        ln = np.asarray(ln, float)
        for a, b in zip(ln[:-1], ln[1:]):
            m = max(2, int(np.linalg.norm(b - a) / 0.05))
            P.append(a + (b - a) * np.linspace(0, 1, m, endpoint=False)[:, None])
    tree = K(np.concatenate(P))
    def f(t):
        c, r, m, h = painter(t)
        d, _ = tree.query(t.p[:, keep], distance_upper_bound=width * 3, workers=-1)
        cut = np.clip(1 - np.where(np.isfinite(d), d, 9.0) / width, 0, 1).astype(np.float32) * step(0.75, 0.92, t.n[:, axis] * side)
        return lerp(c, (0.020, 0.015, 0.011), 0.85 * step(0.1, 0.8, cut)), r + 0.25 * cut, m * (1 - 0.6 * cut), h - depth * step(0, 1, cut)
    return f


# ------------------------------------------------------------------ looking at it

VIEWS = {'right': (0, 0, 0), 'left': (0, 0, 180), 'above': (90, 0, 0), 'below': (-90, 0, 0), 'front': (0, 0, -90), 'back': (0, 0, 90), 'quarter': (18, 0, -28)}


def present(things, path, rows, width=1600, samples=32, lens=85, exposure=0.0):
    """One labelled picture to judge a thing by, on a dark table under a warm key, a cool strip and a rim light.
    things: an object, or {name: object}, in the frame of the script (x along the thing, z up, seen from -y). rows: lists of views, each a dict of
      turn    a name in VIEWS or degrees about x, y, z by which the thing is turned before the camera
      at      the point looked at, mm (default: the middle); span: mm across the picture (default: all of it)
      of      which thing; tall: height over width (default: what the thing needs); label; far: metres away instead of a span, as the game's camera would see it."""
    from mathutils import Matrix, Vector
    from PIL import ImageDraw, ImageFont
    things = things if isinstance(things, dict) else {'': things}
    sc = bpy.context.scene
    keep = [o for o in sc.objects]
    for o in keep:
        o.hide_render = True
    sc.world = sc.world or bpy.data.worlds.new('w')
    sc.world.use_nodes = True
    bg = sc.world.node_tree.nodes['Background']
    bg.inputs['Color'].default_value, bg.inputs['Strength'].default_value = (0.30, 0.34, 0.40, 1), 0.35
    m = bpy.data.materials.new('table')
    m.use_nodes = True
    b = m.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value, b.inputs['Roughness'].default_value = (0.055, 0.050, 0.046, 1), 0.9
    bpy.ops.mesh.primitive_plane_add(size=9, location=(0, 0.24, 0), rotation=(math.pi / 2, 0, 0))
    bpy.context.object.data.materials.append(m)
    F.light('key', 'AREA', (-0.35, -0.75, 0.75), (0, 0, 0), 9, (1.0, 0.93, 0.84), 0.45)
    F.light('strip', 'AREA', (0.45, -0.35, 0.55), (0, 0, 0), 5, (0.86, 0.93, 1.0), 0.30)
    F.light('rim', 'AREA', (-0.2, 0.15, 0.6), (0, 0, 0), 4, (1, 0.95, 0.9), 0.5)
    try:
        font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', max(12, width // 80))
    except OSError:
        font = ImageFont.load_default()
    lines = []
    for row in rows:
        w, pics = width // len(row), []
        for q in row:
            ob = things[q.get('of', next(iter(things)))]
            P = np.empty(len(ob.data.vertices) * 3)
            ob.data.vertices.foreach_get('co', P)
            P = P.reshape(-1, 3)
            r = q.get('turn', 'right')
            r = VIEWS[r] if isinstance(r, str) else r
            R = Matrix.Rotation(math.radians(r[0]), 3, 'X') @ Matrix.Rotation(math.radians(r[1]), 3, 'Y') @ Matrix.Rotation(math.radians(r[2]), 3, 'Z')
            X = P @ np.array(R).T
            mid = np.array(R) @ (np.asarray(q['at'], float) / 1000) if 'at' in q else (X.max(0) + X.min(0)) / 2
            ext = X.max(0) - X.min(0)
            tall = q.get('tall') or min(1.2, max(0.16, ext[2] / ext[0] * 1.2))
            span = q['span'] / 1000 if 'span' in q else max(ext[0], ext[2] / tall) * 1.08
            dist = 0.46 * lens / 36.0 * max(1.0, tall)                           # the table is always half a metre of thing wide
            if 'far' in q:
                span = q['far'] * 2 * math.tan(math.radians(35)) * w / 1920      # seen in a 1920 px frame 70 degrees wide
            k = 0.46 / span
            ob.matrix_world = Matrix.Scale(k, 4) @ Matrix.Translation(-Vector(mid)) @ R.to_4x4()
            ob.hide_render = False
            tmp = f'{path}.part.png'
            F.shoot(tmp, (0, -dist, 0), (0, 0, 0), lens, (w, int(w * tall)), samples, None, exposure, 'AgX - Medium High Contrast')
            ob.hide_render = True
            ob.matrix_world = Matrix.Identity(4)
            im = Image.open(tmp).convert('RGB')
            ImageDraw.Draw(im).text((w // 60 + 4, w // 80 + 4), q.get('label', ''), font=font, fill=(225, 220, 210))
            pics.append(im.copy())
            os.remove(tmp)
        lines.append(pics)
    H_ = [max(i.height for i in p) for p in lines]
    out = Image.new('RGB', (width, sum(H_)), (30, 28, 26))
    y = 0
    for p, h in zip(lines, H_):
        for i, im in enumerate(p):
            out.paste(im, (i * (width // len(p)), y))
        y += h
    out.save(path, quality=90)
    for o in [o for o in sc.objects if o not in keep]:
        bpy.data.objects.remove(o)
    for o in keep:
        o.hide_render = False
    print('SHEET', path)

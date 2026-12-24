"""People, part 2: the skin. MakeHuman's CC0 photo skins carried up to a film-like close-up.

The photo skins hold real wrinkles, lips and stubble, but only 0.4 mm per texel on the face. Here the visible skin gets its own texture sets
(head and hands at 0.13 mm per texel at 4096), and every texel is worked out from the body itself: the photo for colour and folds, then
pores, the fine lines between them, creases of the lips, wrinkles, veins, stubble, freckles, weathering and scars from the person's
description. Colour, height (as a tangent-space normal map) and roughness all come from the same masks, so a scar is pale, smooth and
hairless in all three.

Skin(body, ...).parts() gives the mesh parts (Part) the game gets.
"""
import math
import os

import numpy as np
import scipy.sparse as sp
from PIL import Image

import forge as F
import human as H
import jit
import sources

Image.MAX_IMAGE_PIXELS = None


# ------------------------------------------------------------------ colour

def lin(c):
    c = np.asarray(c, np.float32)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(np.float32)


def srgb(c):
    c = np.clip(np.asarray(c, np.float32), 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055).astype(np.float32)


def load(path, channels=3):
    a = np.asarray(Image.open(path).convert('RGBA' if channels == 4 else 'RGB' if channels == 3 else 'L'), np.float32) / 255.0
    return np.ascontiguousarray(a if a.ndim == 3 else a[..., None])


def save(path, a, quality=93):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    b = (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)
    im = Image.fromarray(b[..., 0] if b.shape[-1] == 1 else b)
    im.save(path, **({'quality': quality, 'subsampling': 0} if path.endswith('.jpg') else {'compress_level': 6}))
    return path


# ------------------------------------------------------------------ parts: what a person is made of

class Part:
    """One material's worth of a person in rest pose, world frame. v float[n,3], n float[n,3], uv float[n,2] (v up), tri int[m,3],
    w: bone weights [n, bones]; delta: {expression unit: float[n,3]} or None; mat: dict(name, base, normal, orm, emit, alpha, double, rough...)."""

    def __init__(self, name, v, n, uv, tri, w, mat, delta=None):
        self.name, self.v, self.n, self.uv, self.tri = name, np.asarray(v, float), np.asarray(n, float), np.asarray(uv, float), np.asarray(tri, int)
        self.w, self.mat, self.delta = w, mat, delta


def normals(v, tri):
    n = np.zeros_like(v)
    c = np.cross(v[tri[:, 1]] - v[tri[:, 0]], v[tri[:, 2]] - v[tri[:, 0]])
    for k in range(3):
        np.add.at(n, tri[:, k], c)
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


def triangulate(faces):
    return np.array([(f[0], f[i], f[i + 1]) for f in faces for i in range(1, len(f) - 1)])


# ------------------------------------------------------------------ subdivision as a linear map

def catmull(faces, uvfaces, n, nuv):
    """One Catmull-Clark step. Returns the new quads, their uv quads, sparse maps S (vertices) and T (uv) with new = S @ old, the old edges
    (edge k's new point is row n + k) and each new quad's old face. Old points come first, so everything defined on the body (positions,
    morphs, weights) goes through the same two matrices."""
    flat = lambda fs: fs.ravel() if isinstance(fs, np.ndarray) else np.concatenate([np.array(f) for f in fs])

    def edges(fs):
        a = flat(fs)
        b = np.roll(fs, -1, 1).ravel() if isinstance(fs, np.ndarray) else np.concatenate([np.roll(np.array(f), -1) for f in fs])
        e = np.sort(np.stack([a, b], 1), 1)
        u, inv = np.unique(e, axis=0, return_inverse=True)
        return u, inv.ravel()
    size = np.full(len(faces), faces.shape[1]) if isinstance(faces, np.ndarray) else np.array([len(f) for f in faces])
    start = np.concatenate([[0], np.cumsum(size)[:-1]])
    corner_face = np.repeat(np.arange(len(faces)), size)
    corners = flat(faces)
    m = len(faces)
    U, inv = edges(faces)
    ne = len(U)
    Sf = sp.csr_matrix((1.0 / size[corner_face], (corner_face, corners)), (m, n))
    count = np.bincount(inv, minlength=ne)
    EF = sp.csr_matrix((np.ones(len(inv)), (inv, corner_face)), (ne, m))            # faces on an edge
    EV = sp.csr_matrix((np.ones(2 * ne), (np.repeat(np.arange(ne), 2), U.ravel())), (ne, n))
    inner = (count == 2).astype(float)
    Se = sp.diags(np.where(inner > 0, 0.25, 0.5)) @ EV + sp.diags(0.25 * inner) @ EF @ Sf
    VE = EV.T.tocsr()
    val = np.asarray(VE.sum(1)).ravel()
    onb = np.asarray((VE @ sp.diags(1 - inner)).sum(1)).ravel()
    interior = (onb == 0) & (val > 0)
    VF = sp.csr_matrix((np.ones(len(corners)), (corners, corner_face)), (n, m))
    nf = np.maximum(np.asarray(VF.sum(1)).ravel(), 1)
    k = np.maximum(val, 1)
    A = sp.diags(np.where(interior, 1.0 / k / nf, 0)) @ VF @ Sf
    Bm = sp.diags(np.where(interior, 2.0 / k / k, 0)) @ VE @ (EV * 0.5)
    Sv = A + Bm + sp.diags(np.where(interior, (k - 3.0) / k, 0))
    crease = onb == 2
    BE = VE @ sp.diags(1 - inner) @ EV                                             # on a border: 6/8 self + 1/8 of both border neighbours
    Sv = Sv + sp.diags(np.where(crease, 0.125, 0)) @ BE + sp.diags(np.where(crease, 0.5, 0)) + sp.diags(np.where(~interior & ~crease, 1.0, 0))
    S = sp.vstack([Sv, Se, Sf]).tocsr()
    uc = flat(uvfaces)
    UU, uinv = edges(uvfaces)
    T = sp.vstack([sp.identity(nuv), sp.csr_matrix((np.full(2 * len(UU), 0.5), (np.repeat(np.arange(len(UU)), 2), UU.ravel())), (len(UU), nuv)),
                   sp.csr_matrix((1.0 / size[corner_face], (corner_face, uc)), (m, nuv))]).tocsr()
    prev = np.arange(len(corners)) - 1
    prev[start] = start + size - 1
    q = np.stack([corners, n + inv, n + ne + corner_face, n + inv[prev]], 1)
    t = np.stack([uc, nuv + uinv, nuv + len(UU) + corner_face, nuv + uinv[prev]], 1)
    return q, t, S, T, U, corner_face


class Surface:
    """The whole body skin subdivided as one piece: parts cut from it share positions and normals along every cut."""

    def __init__(self, body):
        B = H.base()
        self.b = body
        fs = [B.faces[i] for i in B.groups['body']]
        self.faces = [tuple(v for v, _ in f) for f in fs]
        self.uvf = [tuple(t for _, t in f) for f in fs]
        self.n, self.nuv = len(body.v), len(B.uv)
        self.q1, self.t1, self.S1, self.T1, self.edge, self.of = catmull(self.faces, self.uvf, self.n, self.nuv)
        q2, _, S2, _, _, _ = catmull(self.q1, self.t1, self.S1.shape[0], self.T1.shape[0])
        fine = S2 @ (self.S1 @ body.v)
        self.normal = normals(fine, np.concatenate([q2[:, [0, 1, 2]], q2[:, [0, 2, 3]]]))[:self.S1.shape[0]]

    def cut(self, keep, level, other=None):
        """The faces of a boolean selection at level 0 or 1: (quads, uv quads, S, T, normals). Where a level 1 part meets faces that stay at level 0
        (other), its edge points are put on the straight edge, so no crack opens between them."""
        if level == 0:
            ids = np.nonzero(keep)[0]
            return [self.faces[i] for i in ids], [self.uvf[i] for i in ids], self.S1, self.T1, self.normal
        S, N = self.S1, self.normal
        if other is not None and other.any():
            key = lambda e: e[:, 0].astype(np.int64) * self.n + e[:, 1]
            side = lambda sel: np.unique(key(np.sort(np.array([(f[i], f[(i + 1) % len(f)]) for j in np.nonzero(sel)[0] for f in (self.faces[j],) for i in range(len(f))]), 1)))
            e = np.nonzero(np.isin(key(self.edge), np.intersect1d(side(keep), side(other))))[0]
            if len(e):
                M = sp.identity(S.shape[0], format='lil')
                N = N.copy()
                for k in e:
                    a, b = self.edge[k]
                    r = self.n + k
                    M[r, r], M[r, a], M[r, b] = 0.0, 0.5, 0.5
                    N[r] = N[a] + N[b]
                N = N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
                S = (M.tocsr() @ S).tocsr()
        k = keep[self.of]
        return self.q1[k], self.t1[k], S, self.T1, N


# ------------------------------------------------------------------ where things are on a face

def bump(p, c, r):
    """A soft ball: 1 at c, 0 beyond r (r may be per axis)."""
    d = np.linalg.norm((p - np.asarray(c)) / np.asarray(r), axis=-1)
    return F.smoothstep(1.0, 0.25, d)


def scalp_line(b, phi):
    """Elevation (radians, seen from the crown) of the hairline at azimuth phi (0 in front, pi behind); hair grows above it."""
    d = math.pi / 180
    return np.interp(np.abs(phi), np.array([0, 22, 40, 52, 64, 73, 80, 90, 97, 112, 126, 145, 180]) * d,
                     np.array([39, 40.5, 39, 30, 17, 5, -13, -17, 2, -14, -34, -44, -46]) * d)


def scalp(b, p, soft=0.09):
    """How much of a point of the head bears hair: 1 on the scalp, easing to 0 across the hairline."""
    d = p - b.crown
    phi = np.arctan2(d[:, 1], d[:, 0])
    el = np.arctan2(d[:, 2], np.hypot(d[:, 0], d[:, 1]))
    edge = scalp_line(b, phi)
    wob = (F.fbm(p * 160.0, 3) - 0.5) * 0.10
    m = F.smoothstep(-soft, soft, el - edge + wob)
    for e in b.ear:                                          # never on the ear itself
        m = m * F.smoothstep(0.018, 0.030, np.linalg.norm((p - e) * np.array([1.0, 0.8, 0.75]), axis=1))
    return m


def beard(b, p):
    """Where a beard can grow: moustache, chin, jaw and the upper neck, below a line from the sideburn to the corner of the mouth."""
    y = np.abs(p[:, 1] - b.mouth[1])
    f = (p[:, 0] - b.ear[0][0]) / (b.mouth[0] - b.ear[0][0])                       # 0 at the ear, 1 at the mouth
    top = np.interp(np.clip(f, 0, 1.2), [0.0, 0.12, 0.35, 0.7, 1.0, 1.2], b.mouth[2] + np.array([0.05, 0.036, 0.012, 0.008, 0.017, 0.017]))
    top = np.where((f > 0.75) & (y > 0.027), np.minimum(top, b.mouth[2] + 0.004), top)
    low = b.chin[2] - 0.030 - 0.02 * np.clip(1 - f, 0, 1)
    m = F.smoothstep(-0.003, 0.004, top - p[:, 2]) * F.smoothstep(-0.012, 0.012, p[:, 2] - low) * F.smoothstep(-0.12, 0.02, f)
    m = m * F.smoothstep(0.002, 0.007, np.maximum(b.nose[2] - 0.011 - p[:, 2], 0) + 0.02 * (y > 0.02))
    return np.clip(m, 0, 1)


def vertex_masks(b):
    """Per base vertex masks the texel work starts from; every one of them follows the person's own proportions."""
    p = b.v
    m = {}
    hd = np.clip(b.region['head'] + b.region['neck'], 0, 1)
    ex, ez = b.eye_mid[0], b.eye_mid[2]
    m['nose'] = np.maximum(bump(p, b.nose - [0.008, 0, -0.001], (0.022, 0.021, 0.017)), 0.75 * bump(p, (b.nose + b.eye_mid) / 2 + [0.004, 0, 0], (0.02, 0.015, 0.024))) * hd
    ch = [np.array([ex - 0.004, s * 0.038, b.nose[2] + 0.001]) for s in (1, -1)]
    m['cheek'] = np.maximum(*[bump(p, c, (0.032, 0.026, 0.026)) for c in ch]) * hd
    m['chin'] = bump(p, b.chin + [0.008, 0, 0.008], (0.022, 0.022, 0.016)) * hd
    m['forehead'] = F.smoothstep(ez + 0.018, ez + 0.032, p[:, 2]) * F.smoothstep(b.crown[0] + 0.015, b.crown[0] + 0.05, p[:, 0]) * hd
    m['underlid'] = np.maximum(*[bump(p, e + [0.012, 0, -0.012], (0.02, 0.019, 0.011)) for e in b.eye]) * hd
    m['ear'] = np.maximum(*[bump(p, e, (0.027, 0.03, 0.038)) for e in b.ear]) * hd
    m['neck'] = b.region['neck']
    m['scalp'] = scalp(b, p) * hd
    m['beard'] = beard(b, p) * hd
    m['hand'] = b.region['hand']
    kn = np.zeros(len(p))
    B = H.base()
    for i, n in enumerate(B.bones):
        if n.startswith('finger') and (n[7:9] in ('-1', '-2', '-3')):
            kn = np.maximum(kn, bump(p, b.head[i], 0.011))
    m['knuckle'] = kn * b.region['hand']
    m['brow'] = np.maximum(*[bump(p, e + [0.02, s * 0.003, 0.021], (0.03, 0.026, 0.009)) for e, s in zip(b.eye, (1, -1))]) * hd
    return m


# ------------------------------------------------------------------ the texture sets

def islands():
    """Connected pieces of the base mesh's UV layout: {kind: (face indices of the body group, uv box)}."""
    B = H.base()
    fs = [B.faces[i] for i in B.groups['body']]
    parent = np.arange(len(B.uv))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for f in fs:
        r = find(f[0][1])
        for _, t in f[1:]:
            parent[find(t)] = r
    label = np.array([find(f[0][1]) for f in fs])
    out = {}
    for l in np.unique(label):
        ids = np.nonzero(label == l)[0]
        uv = np.array([B.uv[t] for i in ids for _, t in fs[i]])
        lo, hi = uv.min(0), uv.max(0)
        c = (lo + hi) / 2
        kind = ('head' if c[0] > 0.6 and hi[1] - lo[1] > 0.4 else 'main' if hi[0] - lo[0] > 0.5 else 'mouth' if c[0] > 0.7 else
                'socket' if hi[0] - lo[0] < 0.09 and c[1] > 0.4 else 'hand' if c[0] > 0.355 else 'foot')
        k = kind if kind in ('head', 'main', 'mouth') else kind + ('A' if c[0] < {'socket': 0.08, 'hand': 0.565, 'foot': 0.19}[kind] else 'B')
        out[k] = (ids, lo, hi)
    return out


def warp(x, lo, hi, k, soft=0.10):
    """A smooth monotone map of 0..1 onto itself that spends k times the texels between lo and hi."""
    g = np.linspace(0, 1, 2001)
    d = 1 + (k - 1) * F.smoothstep(lo - soft, lo + soft, g) * F.smoothstep(hi + soft, hi - soft, g)
    c = np.concatenate([[0], np.cumsum((d[1:] + d[:-1]) / 2)])
    return np.interp(x, g, c / c[-1])


# island -> (scale u, scale v, corner u, corner v) in its set (v up). The head set carries the face and is a person's own; the body set (hands large,
# the covered rest small) can be shared by people of one build and skin.
LAYOUT = {'head': {'head': (2.44, 1.46, 0.004, 0.008), 'mouth': (0.62, 0.62, 0.880, 0.02), 'socketA': (0.6, 0.6, 0.880, 0.16), 'socketB': (0.6, 0.6, 0.880, 0.30)},
          'body': {'main': (0.62, 0.62, 0.006, 0.474), 'handA': (2.0, 2.0, 0.490, 0.605), 'handB': (2.0, 2.0, 0.490, 0.212), 'footA': (1.32, 1.32, 0.008, 0.245),
                   'footB': (1.32, 1.32, 0.008, 0.012)}}


def place(kind, island, uv, lo, hi):
    """Photo uv of an island to its place in the set."""
    su, sv, u0, v0 = LAYOUT[kind][island]
    q = (uv - lo) / (hi - lo)
    if island == 'head':
        q = np.stack([warp(q[:, 0], 0.45, 0.875, 2.2), warp(q[:, 1], 0.33, 0.67, 2.2)], 1)
    return q * (hi - lo) * (su, sv) + (u0, v0)


class Skin:
    """The visible skin of a body.

    look keys: photo (system skin folder), tone (sRGB albedo to pull the photo to), keep (how much of the photo's own colour stays),
    weathered, freckles, ruddy, wrinkles, veins, grime, sheen (0..1), stubble (0..1), hair (sRGB, colour of stubble and scalp follicles),
    shaved (scalp shows cropped hair 0..1), haired (hair grows over the scalp: what shows between its strips is hair in shade, not skin 0..1), scars [dict(a, b, width, kind)], brows (0..1, a painted under-layer for the brow cards)."""

    LOOK = dict(photo='young_caucasian_male', tone=None, keep=0.6, weathered=0.3, freckles=0.0, ruddy=0.15, wrinkles=0.3, veins=0.2, grime=0.15, sheen=0.35,
                stubble=0.0, hair=(0.13, 0.085, 0.055), shaved=0.0, haired=0.0, scars=(), brows=0.35, seed=1)

    def __init__(self, body, name, look, out, visible=None, levels=1, size=4096, body_size=2048, under=None):
        self.b, self.name, self.look, self.out = body, name, dict(self.LOOK, **look), out
        self.levels, self.size, self.body_size = levels, size, body_size
        self.visible = np.ones(len(H.base().groups['body']), bool) if visible is None else visible
        self.masks = vertex_masks(body)
        self.w = body.w if under is None else under.body_w                     # under clothes (an Outfit) the skin moves with them and lies a little deeper
        self.sunk = None if under is None else under.body_in
        if under is not None and visible is None:
            self.visible = under.visible()

    def parts(self):
        out = []
        isl = islands()
        n = len(self.visible)
        self.surface = Surface(self.b)
        kind_of = np.full(n, '', dtype=object)
        where = np.full(n, '', dtype=object)
        for kind, lay in LAYOUT.items():
            for k in lay:
                if k in isl:
                    kind_of[isl[k][0]], where[isl[k][0]] = kind, k
        if (kind_of == '').any():
            raise SystemExit(f'skin: {int((kind_of == "").sum())} faces belong to no texture set')
        for kind in LAYOUT:
            keep = (kind_of == kind) & self.visible
            if keep.sum() >= 8:
                out.append(self._part(kind, keep, where, isl, (kind_of != kind) & self.visible))
        return out

    # -------------------------------------------------- one set
    def _part(self, kind, keep, where, isl, other):
        B, b, X = H.base(), self.b, self.surface
        level = self.levels if kind == 'head' else 0
        gf, gu, S, T, nrm = X.cut(keep, level, other)
        uvn = np.zeros((len(B.uv), 2))
        for k in np.unique(where[keep]):
            t = np.unique(np.concatenate([np.array(X.uvf[i]) for i in np.nonzero(keep & (where == k))[0]]))
            uvn[t] = place(kind, k, B.uv[t], isl[k][1], isl[k][2])
        tri, ttri = triangulate(gf), triangulate(gu)
        used, tri = np.unique(tri, return_inverse=True)
        tused, ttri = np.unique(ttri, return_inverse=True)
        tri, ttri = tri.reshape(-1, 3), ttri.reshape(-1, 3)
        S, T, nrm = S[used], T[tused], nrm[used]
        v = S @ b.v
        if self.sunk is not None:
            v = v - nrm * np.asarray(S @ self.sunk).ravel()[:, None]
        uv, ph = T @ uvn, T @ B.uv
        attr = np.stack([S @ self.masks[k] for k in self.masks], 1).astype(np.float32)
        mat = self._textures(kind, v, nrm, tri, uv, ph, ttri, attr)
        # split vertices where the uv has a seam: one output vertex per (vertex, uv) pair
        pair = tri.ravel().astype(np.int64) * (len(uv) + 1) + ttri.ravel()
        u, first, inv = np.unique(pair, return_index=True, return_inverse=True)
        vi, ti = tri.ravel()[first], ttri.ravel()[first]
        w = np.asarray(S @ self.w)
        delta = {}
        for unit in H.UNITS:
            d = np.asarray(S @ b.expression({unit: 1.0}))
            if np.abs(d).max() > 2e-5:
                delta[unit] = d[vi]
        return Part(f'{self.name}_{kind}', v[vi], nrm[vi], uv[ti], inv.reshape(-1, 3), w[vi], mat, delta)

    # -------------------------------------------------- texels
    def _textures(self, kind, v, nrm, tri, uv, ph, ttri, attr):
        size = self.size if kind == 'head' else self.body_size
        L = self.look
        px = np.stack([uv[:, 0] * size, (1 - uv[:, 1]) * size], 1)                        # rows run down
        ids, bary = jit.raster(px[ttri], size, size)
        on = ids >= 0
        ti, bi = ids[on], bary[on]
        P = jit.interp(ti, bi, tri, v.astype(np.float32))
        N = jit.interp(ti, bi, tri, nrm.astype(np.float32))
        M = jit.interp(ti, bi, tri, attr)
        names = list(self.masks)
        m = {k: M[:, i] for i, k in enumerate(names)}
        uvp = jit.interp(ti, bi, ttri, ph.astype(np.float32))
        u0, v0 = uvp[:, 0], 1 - uvp[:, 1]
        tex = os.path.join(os.path.dirname(sources.ensure('mpfb2_targets')), 'textures')
        for k in ('lips', 'eyelids', 'ears', 'fingernails', 'toenails', 'inside-mouth'):
            m[k] = jit.sample(load(os.path.join(tex, f'mpfb_{k}.jpg'), 1), u0, v0)[:, 0]
        full = lambda a, fill=0.0: self._full(a, on, size, fill)
        # -- the photo
        img = lin(load(self._photo()))
        lum = img @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        hp = lum / np.maximum(jit.blur(lum, 5.0), 1e-3) - 1.0                              # folds and lines, 0.4 to 4 mm wide
        fold = jit.sample(np.ascontiguousarray(hp[..., None]), u0, v0)[:, 0]
        col = np.clip(jit.sample(img, u0, v0), 0.0, 1.0)
        ref = self._tone_ref(img)
        # -- height, metres
        g = lambda s, o=4, sd=0: jit.fbm(P, np.full(3, s, np.float32) if np.isscalar(s) else np.asarray(s, np.float32), o, 0.5, sd + 31 * L['seed'])
        w = lambda s, sd=0: jit.worley(P, np.full(3, s, np.float32) if np.isscalar(s) else np.asarray(s, np.float32), 1.0, sd + 57 * L['seed'])
        hairy = np.clip(np.maximum(m['scalp'], 0), 0, 1)
        beard_m = m['beard'] * (1 - np.clip(m['lips'] * 1.5, 0, 1))
        inner = m['inside-mouth']
        smooth = np.clip(m['lips'] + inner + m['fingernails'] + m['toenails'], 0, 1)
        h = np.zeros(len(P), np.float32)
        wr = 0.35 + 1.3 * L['wrinkles']
        h += np.clip(fold, -0.22, 0.12) * 0.0016 * wr * (1 - hairy) * (1 - 0.75 * beard_m) * (1 - 0.6 * m['lips']) * (1 - 0.8 * m['eyelids'])
        coarse = np.clip(m['nose'] * 1.1 + m['cheek'] * 0.75 + m['chin'] * 0.6 + m['forehead'] * 0.35, 0, 1)
        if kind == 'head':
            f1, f2, idp = w(1 / 0.00105)
            pit = F.smoothstep(0.36, 0.06, f1) * (0.25 + 0.75 * idp)
            lines = F.smoothstep(0.20, 0.0, f2 - f1)
            h -= (1 - smooth) * (0.00007 + 0.00016 * coarse) * pit
            h -= (1 - smooth) * 0.000045 * lines * (1 - 0.4 * coarse)
            f1, _, idn = w(1 / 0.0021, 3)                                                 # the few big pores of nose and cheeks
            big = F.smoothstep(0.26, 0.05, f1) * (idn > 0.35)
            h -= 0.00024 * big * np.clip(m['nose'] * 1.3 + 0.55 * m['cheek'] + 0.3 * m['chin'], 0, 1)
        else:
            f1, f2, _ = w(1 / 0.0021)
            h -= 0.00006 * F.smoothstep(0.2, 0.0, f2 - f1)
            pit = lines = big = np.zeros_like(h)
        h += (g(1 / 0.0030, 3) - 0.5) * 0.00030 * (1 - smooth)                            # soft unevenness under the light
        h += (g(1 / 0.012, 3, 5) - 0.5) * 0.00055 * (0.4 + L['weathered']) * (1 - smooth)
        # hands: skin lines across the knuckles, tendons and veins on the back
        back = np.clip(N[:, 2] * 1.4 + 0.1, 0, 1) * m['hand']
        f1, f2, _ = w((1 / 0.0045, 1 / 0.0045, 1 / 0.002), 9)
        h -= (0.00012 * m['hand'] + 0.00022 * m['knuckle']) * F.smoothstep(0.18, 0.0, f2 - f1) * (1 - smooth)
        vein = 1 - np.abs(g((22, 48, 60), 3, 77) * 2 - 1) * 9.0
        vein = np.clip(vein, 0, 1) ** 1.5
        h += vein * 0.0007 * L['veins'] * np.clip(back + 0.8 * (1 - m['hand']) * (kind == 'body'), 0, 1)
        # lips: fine vertical creases, a firm edge
        rid = lambda sy, sz, sd: 1 - np.abs(g((1 / 0.012, 1 / sy, 1 / sz), 2, sd) * 2 - 1)
        crease = np.clip(rid(0.0030, 0.020, 8) ** 5 + 0.6 * rid(0.0015, 0.010, 9) ** 5, 0, 1)
        h -= m['lips'] * crease * 0.00034
        h += F.smoothstep(0.05, 0.4, m['lips']) * F.smoothstep(0.95, 0.5, m['lips']) * 0.00008
        # wrinkles from the person's years: brow furrows, crow's feet, the glabella
        if kind == 'head' and L['wrinkles'] > 0.05:
            h -= self._furrows(P, m) * L['wrinkles']
        # -- colour
        ratio = col / np.maximum(ref, 1e-3)
        tone = lin(L['tone']) if L['tone'] is not None else ref
        c = tone[None] * (L['keep'] * ratio + (1 - L['keep']) * np.repeat((ratio @ np.array([0.3, 0.55, 0.15], np.float32))[:, None], 3, 1))
        c = np.where(m['lips'][:, None] > 0.02, F.mix(c, tone[None] * ratio, m['lips']), c)
        red = np.clip(m['nose'] * 0.8 + m['cheek'] * 0.8 + m['ear'] * 0.8 + m['chin'] * 0.3 + m['knuckle'] * 0.9, 0, 1) * (0.25 + L['ruddy']) * (0.6 + 0.8 * g(1 / 0.009, 3, 15))
        c = c * (1 + red[:, None] * np.array([0.10, -0.24, -0.26], np.float32))
        c = c * (1 + (g(1 / 0.02, 4, 21)[:, None] - 0.5) * np.array([0.10, 0.16, 0.20], np.float32))                 # mottling: blood and melanin are uneven
        c = c * (1 - 0.10 * m['underlid'][:, None] * np.array([0.6, 1.0, 0.7], np.float32) * (0.6 + L['wrinkles'] + L['weathered']))
        sun = np.clip(m['forehead'] * 0.7 + m['nose'] + m['cheek'] * 0.8 + m['ear'] * 0.4, 0, 1) * L['weathered']
        c = c * (1 - sun[:, None] * np.array([0.10, 0.22, 0.30], np.float32))
        if L['freckles'] > 0 or L['weathered'] > 0.25:
            f1, _, idf = w(1 / 0.0042, 33)
            dots = F.smoothstep(0.16 + 0.22 * idf, 0.03, f1) * (idf < 0.25 + 0.75 * L['freckles'])
            spread = np.clip(m['nose'] + m['cheek'] * 1.2 + 0.5 * m['forehead'] + 0.35 * m['hand'], 0, 1) * (1 - hairy)
            c = c * (1 - (dots * spread * (0.75 * L['freckles'] + 0.22 * L['weathered']))[:, None] * np.array([0.30, 0.52, 0.62], np.float32))
        c = c * (1 - 0.30 * (pit * (0.4 + 0.6 * coarse) + big * coarse)[:, None] * np.array([0.6, 1.0, 1.0], np.float32) * (1 - smooth[:, None]))
        cav = np.clip(-h / 0.0005, 0, 1)
        c = c * (1 - 0.28 * cav[:, None] * np.array([0.7, 1.0, 1.0], np.float32))
        if L['grime'] > 0:
            dirt = F.smoothstep(0.52, 0.75, g(1 / 0.03, 5, 41)) * (0.5 + 0.8 * m['neck'] + 0.8 * m['hand']) * (1 - 0.7 * np.clip(m['nose'] + m['cheek'], 0, 1))
            c = F.mix(c, c * np.array([0.52, 0.45, 0.38], np.float32), np.clip(dirt * L['grime'], 0, 0.85))
        nail = np.clip(m['fingernails'] + m['toenails'], 0, 1)
        c = F.mix(c, c * np.array([1.12, 0.98, 0.96], np.float32), nail)
        # -- roughness
        r = 0.50 - 0.34 * L['sheen'] * np.clip(m['nose'] + 0.75 * m['forehead'] + 0.5 * m['chin'], 0, 1) - 0.20 * L['sheen'] * np.clip(m['cheek'] + 0.5 * m['underlid'], 0, 1)
        r = r + 0.16 * (g(1 / 0.0016, 2, 51) - 0.5) + 0.12 * (g(1 / 0.011, 3, 52) - 0.5) + 0.14 * pit + 0.10 * L['weathered'] * m['forehead'] * 0.4 + 0.10 * m['neck'] + 0.10 * m['hand']
        r = F.mix(r[:, None], (0.30 + 0.25 * crease)[:, None].astype(np.float32), m['lips'] * 0.85)[:, 0]
        r = np.where(inner > 0.3, 0.18, r)
        r = F.mix(r[:, None], np.full((len(r), 1), 0.28, np.float32), nail)[:, 0]
        # -- hair in the skin: stubble, a shaved scalp, the ground under the brows
        hc = lin(L['hair'])
        free = np.ones(len(P), np.float32)
        for sc in L['scars']:
            h, c, r, free = self._scar(sc, P, g, h, c, r, free)
        if kind == 'head':
            grow = np.clip(L['stubble'] * beard_m, 0, 1) * free
            under = np.clip(0.55 * L['stubble'] * beard_m, 0, 0.5) * free                 # hair below the surface greys a shaved jaw
            c = F.mix(c, c * np.array([0.60, 0.66, 0.74], np.float32), under * 0.7)
            for amount, dens, long_, sd in ((grow, 1 / 0.00078, 0.45, 61), (np.clip(m['scalp'] * (0.35 + 0.65 * L['shaved']), 0, 1) * free, 1 / 0.0007, 0.5, 67)):
                if amount.max() <= 0.02:
                    continue
                f1, _, idh = w((dens, dens, dens * long_), sd)
                dot = F.smoothstep(0.34, 0.14, f1) * (idh < 0.15 + 0.85 * amount) * F.smoothstep(0.0, 0.25, amount)
                c = F.mix(c, np.broadcast_to(hc * 0.7, c.shape), dot * 0.85)
                h += dot * 0.00006
                r = r + 0.12 * dot
            if L['haired'] > 0:
                k = F.smoothstep(0.35, 0.95, m['scalp']) * (0.86 + 0.28 * (g(1 / 0.004, 3, 69) - 0.5)) * L['haired'] * free
                c = F.mix(c, np.broadcast_to(hc * 0.8, c.shape), np.clip(k, 0, 0.94).astype(np.float32))
            f1, _, idh = w((1 / 0.0011, 1 / 0.0006, 1 / 0.0011), 71)
            b_m = np.clip(m['brow'] * 1.3, 0, 1) * L['brows'] * free
            c = F.mix(c, np.broadcast_to(hc, c.shape), 0.55 * b_m * F.smoothstep(0.5, 0.2, f1))
        # -- maps
        base = np.concatenate([full(np.clip(srgb(c), 0, 1))], -1)
        base, _ = jit.dilate(base, on, 12)
        nor = self._normal(full(h[:, None])[..., 0], P, N, on, size)
        rough, _ = jit.dilate(full(np.clip(r, 0.05, 1.0)[:, None]), on, 12)
        tag = f'{self.name}_{kind}'
        p = lambda s, e='jpg': os.path.join(self.out, f'{tag}_{s}.{e}')
        orm = np.concatenate([np.ones_like(rough), rough, np.zeros_like(rough)], -1)
        return dict(name=f'M_{tag}', base=save(p('base'), base), normal=save(p('normal'), nor), orm=save(p('orm'), orm), skin=True)

    def _photo(self):
        d = self.look['photo']
        d = d if os.path.isabs(d) else H.system('skins', d)
        f = [x for x in sorted(os.listdir(d)) if x.lower().endswith('.png') and not any(k in x.lower() for k in ('nrm', 'norm', 'spec'))]
        if not f:
            raise SystemExit(f'skin: no photo in {d}')
        return os.path.join(d, f[0])

    def _tone_ref(self, img):
        h, w = img.shape[:2]                                 # cheeks in the photo's own layout
        return img[int(0.44 * h):int(0.60 * h), int(0.80 * w):int(0.86 * w)].reshape(-1, 3).mean(0)

    def _full(self, a, on, size, fill):
        out = np.full((size, size, a.shape[1]), fill, np.float32)
        out[on] = a
        return out

    def _normal(self, h, P, N, on, size):
        """Tangent-space normal map (green up) of a height field in metres over the uv layout, exact for stretched and turned islands."""
        hd, m2 = jit.dilate(h[..., None], on, 4)
        hd = hd[..., 0]
        Pm = np.zeros((size, size, 3), np.float32)
        Pm[on] = P
        Pd, _ = jit.dilate(Pm, on, 4)
        du = lambda a: (np.roll(a, -1, 1) - np.roll(a, 1, 1))[on] * 0.5
        dv = lambda a: (np.roll(a, 1, 0) - np.roll(a, -1, 0))[on] * 0.5                   # v runs up
        pu, pv, hu, hv = du(Pd), dv(Pd), du(hd), dv(hd)
        n = N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)
        a, b_, d = (pu * pu).sum(1), (pu * pv).sum(1), (pv * pv).sum(1)
        det = a * d - b_ * b_
        ok = det > 1e-20
        det = np.where(ok, det, 1.0)
        x, y = (d * hu - b_ * hv) / det, (a * hv - b_ * hu) / det
        g = np.where(ok[:, None], pu * x[:, None] + pv * y[:, None], 0.0)
        t = pu - n * (pu * n).sum(1, keepdims=True)
        t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-12)
        bt = np.cross(n, t)
        bt *= np.sign((bt * pv).sum(1, keepdims=True) + 1e-20)
        s = np.stack([-(g * t).sum(1), -(g * bt).sum(1), np.ones(len(n), np.float32)], 1)
        s = np.clip(s, -3, 3)
        s /= np.linalg.norm(s, axis=1, keepdims=True)
        out = np.full((size, size, 3), (0.5, 0.5, 1.0), np.float32)
        out[on] = s * 0.5 + 0.5
        return jit.dilate(out, on, 12)[0] if on.any() else out

    # -------------------------------------------------- marks of a life
    def _furrows(self, P, m):
        """Depth (m) of the lines a face earns: across the brow, between the brows, at the outer corners of the eyes."""
        b = self.b
        y = P[:, 1] - b.eye_mid[1]
        z = P[:, 2]
        wob = lambda s, sd: jit.fbm(P, np.full(3, s, np.float32), 3, 0.5, sd)
        d = np.zeros(len(P), np.float32)
        groove = lambda e, wdt: np.exp(-(e / wdt) ** 2) - 0.35 * np.exp(-((np.abs(e) - 2.0 * wdt) / wdt) ** 2)
        z0 = b.eye_mid[2] + 0.036
        for k in range(4):
            zz = z0 + 0.0085 * k - 0.35 * y * y / 0.05 + (wob(1 / 0.02, 200 + k) - 0.5) * 0.006
            on = F.smoothstep(0.046, 0.02 + 0.004 * (k % 2), np.abs(y + 0.004 * ((k % 3) - 1))) * m['forehead']
            d += groove(z - zz, 0.0010) * on * (0.00034 - 0.00005 * k)
        for s in (-1, 1):
            e = y - s * (0.0085 + 0.0009 * s) - (z - b.eye_mid[2] - 0.02) * 0.18 * s + (wob(1 / 0.01, 220) - 0.5) * 0.002
            on = F.smoothstep(0.002, 0.010, z - b.eye_mid[2] - 0.006) * F.smoothstep(0.040, 0.024, z - b.eye_mid[2]) * F.smoothstep(0.02, 0.012, np.abs(y))
            d += groove(e, 0.0010) * on * 0.00035
        for eye, s in zip(b.eye, (1, -1)):
            o = eye + np.array([0.004, s * 0.0185, 0.001])
            q = P - o
            out = np.sqrt(q[:, 0] ** 2 + q[:, 1] ** 2)                                      # along the temple
            a = np.arctan2(q[:, 2], np.maximum(out, 1e-5))
            side = F.smoothstep(0.0, 0.004, (P[:, 1] - o[1]) * s)
            on = side * F.smoothstep(0.003, 0.008, out) * F.smoothstep(0.026, 0.013, out)
            for an in (-0.62, -0.30, -0.02, 0.28, 0.58):
                d += groove((a - an - (wob(1 / 0.008, 240) - 0.5) * 0.35) * out, 0.0008) * on * 0.00026
        return d.astype(np.float32)

    def _scar(self, sc, P, g, h, c, r, free):
        """A healed cut (kind 'cut') or burn ('burn') along the segment a-b, points given relative to eye_mid (m) unless 'world'."""
        o = np.zeros(3) if sc.get('world') else self.b.eye_mid
        a, e = np.asarray(sc['a'], float) + o, np.asarray(sc['b'], float) + o
        w = sc.get('width', 0.0022)
        d = e - a
        t = np.clip((P - a) @ d / max(d @ d, 1e-12), 0, 1)
        q = np.linalg.norm(P - a - t[:, None] * d, axis=1) + (g(1 / 0.004, 3, 90) - 0.5) * w * 1.3
        taper = 0.45 + 0.55 * np.sin(np.clip(t, 0.03, 0.97) * math.pi)
        x = q / (w * taper)
        if sc.get('kind', 'cut') == 'burn':
            m = F.smoothstep(1.0, 0.7, x)
            rid = 1 - np.abs(g(1 / 0.006, 4, 91) * 2 - 1)
            h = h + m * (rid ** 2) * 0.0011
            c = F.mix(c, c * np.array([1.14, 0.80, 0.78], np.float32) * (0.75 + 0.5 * rid[:, None]), m * 0.85)
            return h, c, r - 0.12 * m, free * (1 - m)
        core, rim = F.smoothstep(1.0, 0.35, x), F.smoothstep(2.4, 1.0, x) * F.smoothstep(0.5, 1.1, x)
        h = h - core * 0.00045 + rim * 0.00018
        c = F.mix(c, np.clip(c * np.array([1.30, 1.16, 1.14], np.float32), 0, 0.9), core * 0.75)
        c = F.mix(c, c * np.array([1.08, 0.80, 0.80], np.float32), rim * 0.45)
        return h, c, r - 0.14 * core, free * (1 - core)


# ------------------------------------------------------------------ eyes

def eye_texture(path, iris, size=2048, seed=1, blood=0.25, age=0.2, up=((0, -1), (0, -1))):
    """An eye in the layout of MakeHuman's high-poly eyes: a fibrous iris with a dark limbus and collarette, a sclera with vessels, and the shade the
    lids and lashes throw on the ball. up: per eye, the direction in the picture (x right, y down) that points to the brow."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / size
    out = np.full((size, size, 3), 0.42, np.float32)
    ref = lin(iris)
    ref = 0.85 * (0.60 * ref + 0.40 * float(ref @ np.array([0.21, 0.72, 0.07])) * np.array([1.12, 1.0, 0.76], np.float32))      # no eye is as pure as its name
    for k, (cx, cy) in enumerate(((0.7055, 0.2960), (0.2925, 0.7010))):
        dx, dy = xx - cx, yy - cy
        rr = np.hypot(dx, dy) / 0.1125                                            # 1 at the limbus
        th = np.arctan2(dy, dx)
        on = rr < 2.62
        r, t = rr[on], th[on]
        polar = np.stack([np.cos(t) * 9, np.sin(t) * 9, r * 1.1], 1).astype(np.float32)
        one = np.ones(3, np.float32)
        fib = jit.fbm(polar * np.array([5, 5, 1.0], np.float32), one, 4, 0.6, seed + 7 * k)
        fine = jit.fbm(polar * np.array([14, 14, 1.6], np.float32), one, 3, 0.6, seed + 3 + 7 * k)
        fibre = np.clip(0.5 + 1.9 * (0.55 * fib + 0.45 * fine - 0.5), 0, 1)
        pupil = 0.300 + 0.012 * (fib - 0.5)
        col = ref[None] * (0.35 + 1.35 * fibre[:, None] ** 1.4)
        warm = np.exp(-((r - 0.42) / 0.10) ** 2) * (0.4 + 0.9 * fine)              # the collarette, warmer in light eyes
        col = F.mix(col, col * np.array([1.6, 1.10, 0.58], np.float32) + np.array([0.018, 0.010, 0.0], np.float32), np.clip(warm, 0, 1) * 0.7)
        crypt = F.smoothstep(0.36, 0.2, fib) * F.smoothstep(0.35, 0.5, r) * F.smoothstep(0.95, 0.75, r)
        col = col * (1 - 0.6 * crypt[:, None])
        col = col * (1 - 0.82 * F.smoothstep(0.72, 1.0, r + 0.06 * (fib - 0.5))[:, None])
        col = F.mix(col, np.full_like(col, 0.0012), F.smoothstep(pupil + 0.02, pupil - 0.01, r))
        sc = np.stack([dx[on], dy[on], np.zeros(on.sum(), np.float32)], 1).astype(np.float32)
        white = np.array([0.47, 0.42, 0.385], np.float32) * (0.90 + 0.20 * jit.fbm(sc, np.full(3, 24, np.float32), 4, 0.5, seed + 11)[:, None])
        white = white * (1 - 0.8 * age * np.array([0.0, 0.10, 0.32], np.float32))
        ridge = 1 - np.abs(jit.fbm(np.stack([np.cos(t) * 3.2, np.sin(t) * 3.2, r * 2.6], 1).astype(np.float32), one, 5, 0.62, seed + 19 + k) * 2 - 1)
        ves = F.smoothstep(0.955, 0.992, ridge) * F.smoothstep(1.15, 1.8, r)
        white = F.mix(white, np.broadcast_to(np.array([0.36, 0.085, 0.065], np.float32), white.shape), np.clip(ves * (0.25 + blood), 0, 0.8))
        white = white * (1 - F.smoothstep(1.35, 2.3, r)[:, None] * np.array([0.16, 0.42, 0.46], np.float32))
        edge = F.smoothstep(0.90, 1.10, r + 0.03 * (fib - 0.5))                     # the limbus is soft
        col = F.mix(col, white, edge)
        ux, uy = up[k]
        a = (dx[on] * ux + dy[on] * uy) / 0.1125                                  # towards the brow, in iris radii
        shade = 1 - 0.62 * F.smoothstep(0.15, 1.15, a) - 0.22 * F.smoothstep(-0.55, -1.25, a)
        side = np.abs(dx[on] * uy - dy[on] * ux) / 0.1125
        shade = shade * (1 - 0.45 * F.smoothstep(1.2, 2.2, side))
        out[on] = col * shade[:, None]
    r = np.hypot(xx - 0.935, yy - 0.935)
    out[r < 0.075] = 0.0
    return save(path, srgb(out))


def _proxy_part(body, path, name, mat, faces=None):
    """A MakeHuman proxy (eyes, lashes, teeth ...) as a Part, with weights and morphs taken from the base mesh it hangs on."""
    p = H.Proxy(body, path)
    fs = [f for i, f in enumerate(p.faces) if faces is None or faces[i]]
    pair = {}
    tri = []
    for f in fs:
        ids = [pair.setdefault(c, len(pair)) for c in f]
        tri += [(ids[0], ids[i], ids[i + 1]) for i in range(1, len(ids) - 1)]
    vi = np.array([c[0] for c in pair])
    ti = np.array([c[1] for c in pair])
    n = normals(p.v, triangulate([tuple(i for i, _ in f) for f in fs]))
    delta = {}
    for u in H.UNITS:
        d = p.follow(body.expression({u: 1.0}))
        if np.abs(d).max() > 2e-5:
            delta[u] = d[vi]
    return Part(name, p.v[vi], n[vi], p.uv[ti], np.array(tri), p.weights()[vi], mat, delta), p


def eyes(body, name, out, iris=(0.30, 0.20, 0.12), seed=1, blood=0.25, age=0.2, size=1024):
    """The eyeballs (textured) and, as a second part, the clear corneas in front of them."""
    path = H.system('eyes', 'high-poly', 'high-poly.mhclo')
    p = H.Proxy(body, path)
    uv = np.array([np.mean([p.uv[t] for _, t in f], 0) for f in p.faces])
    clear = (uv[:, 0] > 0.87) & (uv[:, 1] < 0.13)
    up = []
    for cx, cy in ((0.7055, 0.2960), (0.2925, 0.7010)):                       # which way the brow lies in the picture, read from the ball itself
        pairs = [(v, t) for i, f in enumerate(p.faces) if not clear[i] for v, t in f]
        vv, tt = np.array([p.v[v] for v, _ in pairs]), np.array([(p.uv[t][0], 1 - p.uv[t][1]) for _, t in pairs])
        near = np.hypot(tt[:, 0] - cx, tt[:, 1] - cy) < 0.14
        z = vv[near, 2] - vv[near, 2].mean()
        d = ((tt[near] - tt[near].mean(0)) * z[:, None]).sum(0)
        up.append(tuple(d / np.linalg.norm(d)))
    tex = eye_texture(os.path.join(out, f'{name}_eye.jpg'), iris, size, seed, blood, age, up)
    ball, _ = _proxy_part(body, path, f'{name}_eyes', dict(name=f'M_{name}_eyes', base=tex, rough=0.12, kind='eye'), ~clear)
    glass, _ = _proxy_part(body, path, f'{name}_cornea', dict(name=f'M_{name}_cornea', factor=(1, 1, 1), opacity=0.06, alpha='BLEND', rough=0.02, kind='cornea'), clear)
    return [ball, glass]


def mouth(body, name):
    """Teeth and tongue from MakeHuman's system assets."""
    t = H.Proxy(body, H.system('teeth', 'teeth_base', 'teeth_base.mhclo')).texture
    g = H.Proxy(body, H.system('tongue', 'tongue01', 'tongue01.mhclo')).texture
    return [_proxy_part(body, H.system('teeth', 'teeth_base', 'teeth_base.mhclo'), f'{name}_teeth', dict(name='M_Teeth', base=t, factor=(0.82, 0.74, 0.62), rough=0.22, kind='wet'))[0],
            _proxy_part(body, H.system('tongue', 'tongue01', 'tongue01.mhclo'), f'{name}_tongue', dict(name='M_Tongue', base=g, rough=0.28, kind='wet'))[0]]

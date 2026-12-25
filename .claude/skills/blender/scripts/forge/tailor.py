"""People, part 4: clothes. Garments are cut from MakeHuman's guide surfaces (the smooth suit and skirt around the base mesh), given the width and
length of a real garment, and dropped on the body with the cloth solver, layer over layer.

1. Piece: a coarse quad mesh cut along exact lines (necklines, armholes, hems, seams), with everything known about the body carried along.
2. Fit: what the body measures; a garment's ease is added to that, so the same coat fits a boy and a giant.
3. Drape: rest lengths come from the piece and its ease; bands are pinned or cinched; three levels of detail, each finer than the last.
4. finish(): low mesh, normal map from the draped cloth plus seams, weave, wear and dirt (cloth never repeats: one texture set per outfit).

Frame: world, metres, X forward, Y left, Z up (human.py).
"""
import math
import os

import bpy
import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu
from scipy.spatial import ConvexHull, cKDTree

import cloth as C
import forge as F
import human as H
import jit
import skin as K


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


# ------------------------------------------------------------------ pieces

class Piece:
    """Polygons with per vertex data (a: name -> array). Data follow every cut by interpolation. flags (0..1) mark vertices lying on a cut."""

    def __init__(self, v, faces, a, label=None):
        self.v, self.faces, self.a = np.asarray(v, float), [tuple(f) for f in faces], a
        self.flags = {}
        self.label = np.zeros(len(self.faces), int) if label is None else np.asarray(label, int)

    @classmethod
    def guide(cls, body, group='helper-tights'):
        """The guide surface as a piece: arm, leg: limb parameters (0 shoulder/hip, 1 elbow/knee, 2 wrist/ankle, 3 tips); f: height in the torso
        (0 hips, 1 neck); arms, legs: how much of a vertex belongs to a limb; w: bone weights; out: outward normals."""
        B = H.base()
        ids = B.verts_of(group)
        back = -np.ones(len(body.v), int)
        back[ids] = np.arange(len(ids))
        fs = [tuple(int(back[i]) for i, _ in B.faces[k]) for k in B.groups[group]]
        v = body.v[ids]
        r = {k: x[ids] for k, x in body.region.items()}
        a = dict(arm=body.arm_t[ids], leg=body.leg_t[ids], f=body.torso_f[ids], arms=np.clip(r['arm'] + r['hand'], 0, 1), legs=np.clip(r['leg'] + r['foot'], 0, 1),
                 foot=r['foot'], w=body.w[ids].astype(np.float32), g=v.copy())
        p = cls(v, fs, a)
        if group == 'helper-tights':
            p.even()
        p.a['out'] = p.normals()
        p.a['cover'] = np.zeros(len(v))
        return p

    def even(self, rounds=160, step=0.5):
        """Spread the vertices evenly over the surface they lie on (cloth needs threads of one length, the guide has narrow rows across the chest and
        long ones on the legs). Everything a vertex knows is read again at its new place."""
        from mathutils import Vector
        from mathutils.bvhtree import BVHTree
        T = self.tri()
        V0, A0 = self.v.copy(), {k: x.copy() for k, x in self.a.items()}
        tree = BVHTree.FromPolygons(V0.tolist(), T.tolist())
        E, c, _ = self.edges()
        n = len(V0)
        A = sp.csr_matrix((np.ones(2 * len(E)), (np.concatenate([E[:, 0], E[:, 1]]), np.concatenate([E[:, 1], E[:, 0]]))), (n, n))
        A = (sp.diags(1 / np.asarray(A.sum(1)).ravel()) @ A).tocsr()
        fixed = np.zeros(n, bool)
        fixed[E[c == 1].ravel()] = True
        fixed |= (self.a['foot'] > 0.5) | (np.abs(V0[:, 1]) < 1e-5)                 # feet keep their shape, the middle its line
        v = V0.copy()
        for k in range(rounds):
            nrm = C.vertex_normals(v, T)
            d = A @ v - v
            d -= nrm * (d * nrm).sum(1, keepdims=True)
            d[fixed] = 0
            v += d * step
            if k % 4 == 3 or k == rounds - 1:
                v = np.array([tree.find_nearest(Vector(q))[0] for q in v])
        idx = np.array([tree.find_nearest(Vector(q))[2] for q in v])
        t = T[idx]
        a, b, c_ = V0[t[:, 0]], V0[t[:, 1]], V0[t[:, 2]]
        w = np.array([C._closest(*q, x, y, z) for q, x, y, z in zip(v, a, b, c_)])
        self.v = v
        self.a = {k: (x[t] * w.reshape(-1, 3, *[1] * (x.ndim - 1)).astype(np.float32 if x.dtype == np.float32 else float)).sum(1) for k, x in A0.items()}
        self.a['g'] = v.copy()

    def tri(self):
        return K.triangulate(self.faces)

    def normals(self):
        return C.vertex_normals(self.v, self.tri())

    def edges(self):
        e = np.concatenate([np.stack([np.array(f), np.roll(np.array(f), -1)], 1) for f in self.faces])
        s = np.sort(e, 1)
        u, first, count = np.unique(s, axis=0, return_index=True, return_counts=True)
        return u, count, e[first]

    def _grow(self, i, j, t):
        """Append vertices lerp(i, j, t); returns their indices."""
        i, j, t = np.asarray(i, int), np.asarray(j, int), np.asarray(t, float)
        n = len(self.v)
        mix = lambda x: np.concatenate([x, (x[i] * (1 - t).reshape(-1, *[1] * (x.ndim - 1)) + x[j] * t.reshape(-1, *[1] * (x.ndim - 1))).astype(x.dtype)])
        self.v = mix(self.v)
        self.a = {k: mix(x) for k, x in self.a.items()}
        self.flags = {k: mix(x) for k, x in self.flags.items()}
        return np.arange(n, n + len(i))

    def cut(self, f, name, both=False, snap=0.22):
        """Cut along f = 0 and keep the side f > 0, or both (a seam). f: value per vertex. The line is exact; vertices close to it move onto it."""
        f = np.asarray(f, float).copy()
        E, _, _ = self.edges()
        bound = [x > 0.99 for x in self.flags.values()]
        moves = {}
        fa, fb = f[E[:, 0]], f[E[:, 1]]
        for (a, b), x, y in zip(E[fa * fb < 0], fa[fa * fb < 0], fb[fa * fb < 0]):
            t = x / (x - y)
            for i, j, s in ((a, b, t), (b, a, 1 - t)):
                if s < snap and not any(m[i] and not m[j] for m in bound):
                    d = s * np.linalg.norm(self.v[a] - self.v[b])
                    if i not in moves or d < moves[i][0]:
                        moves[i] = (d, j, s)
        if moves:
            i = np.array(list(moves))
            new = self._grow(i, [moves[k][1] for k in i], [moves[k][2] for k in i])
            for x in (self.v, *self.a.values(), *self.flags.values()):
                x[i] = x[new]
            n = len(self.v) - len(i)
            self.v = self.v[:n]
            self.a = {k: x[:n] for k, x in self.a.items()}
            self.flags = {k: x[:n] for k, x in self.flags.items()}
            f[i] = 0.0
        f[np.abs(f) < 1e-9] = 0.0
        fa, fb = f[E[:, 0]], f[E[:, 1]]
        X = E[fa * fb < 0]
        at = {}
        if len(X):
            t = f[X[:, 0]] / (f[X[:, 0]] - f[X[:, 1]])
            for (a, b), k in zip(X, self._grow(X[:, 0], X[:, 1], t)):
                at[(int(a), int(b))] = int(k)
        f = np.concatenate([f, np.zeros(len(self.v) - len(f))])
        self.flags[name] = np.maximum(self.flags.get(name, np.zeros(len(f))), (f == 0) * 1.0)
        faces, label = [], []
        for g, l in zip(self.faces, self.label):
            for side in ((1, -1) if both else (1,)):
                p = []
                for i, a in enumerate(g):
                    b = g[(i + 1) % len(g)]
                    if f[a] * side >= 0:
                        p.append(a)
                    if f[a] * f[b] < 0:
                        p.append(at[(min(a, b), max(a, b))])
                if len(p) >= 3 and max(f[i] * side for i in p) > 0:
                    faces.append(tuple(p))
                    label.append(l * 2 + (side < 0) if both else l)
        self.faces, self.label = faces, np.array(label, int)
        return self.compact()

    def compact(self):
        used = np.unique(np.concatenate([np.array(f) for f in self.faces]))
        back = -np.ones(len(self.v), int)
        back[used] = np.arange(len(used))
        self.v = self.v[used]
        self.a = {k: x[used] for k, x in self.a.items()}
        self.flags = {k: x[used] for k, x in self.flags.items()}
        self.faces = [tuple(int(back[i]) for i in f) for f in self.faces]
        return self

    def keep(self, faces):
        self.faces = [f for f, k in zip(self.faces, faces) if k]
        self.label = self.label[np.asarray(faces, bool)]
        return self.compact()

    def rim(self, flag):
        """Ordered border chains along a cut: lists of vertices, each edge running as its face runs; closed chains repeat their first vertex."""
        _, count, d = self.edges()
        m = self.flags[flag] > 0.99
        e = d[(count == 1) & m[d[:, 0]] & m[d[:, 1]]]
        nxt = {int(a): int(b) for a, b in e}
        starts = [a for a in nxt if a not in set(nxt.values())]
        out, left = [], dict(nxt)
        for s in starts + list(nxt):
            if s not in left:
                continue
            c = [s]
            while c[-1] in left:
                c.append(left.pop(c[-1]))
            out.append(c)
        return out

    def strip(self, chain, rows, name, label, lift=None):
        """Sew a strip to a border chain: rows [positions along the chain, ...] outward from the border. Flag name marks the sewn line, name + '_edge'
        the free one; attribute 'strip' runs 0..1 across it. lift: per row, how much further off the body it lies. Returns the rows' vertex indices."""
        closed = chain[0] == chain[-1]
        base = np.array(chain[:-1] if closed else chain)
        m = len(base)
        for k in (name, name + '_edge'):
            self.flags.setdefault(k, np.zeros(len(self.v)))
        self.a.setdefault('strip', np.zeros(len(self.v)))
        self.a.setdefault('lift', np.zeros(len(self.v)))
        self.flags[name][base] = 1.0
        prev = base
        out = [base]
        for r, P in enumerate(rows):
            ids = self._grow(base, base, np.zeros(m))
            self.v[ids] = P
            for f in self.flags.values():
                f[ids] = 0.0
            self.a['strip'][ids] = (r + 1) / len(rows)
            self.a['cut'][ids] = self.a['cut'][base] + (P - self.v[base])
            if lift is not None:
                self.a.setdefault('lift', np.zeros(len(self.v)))
                self.a['lift'][ids] = self.a['lift'][base] + lift[r]
            n = m if closed else m - 1
            for i in range(n):
                a, b = i, (i + 1) % m
                self.faces.append((int(prev[b]), int(prev[a]), int(ids[a]), int(ids[b])))
            self.label = np.concatenate([self.label, np.full(n, label)])
            prev = ids
            out.append(ids)
        self.flags[name + '_edge'][prev] = 1.0
        return out


# ------------------------------------------------------------------ measuring

def _hull(p):
    try:
        h = ConvexHull(p)
    except Exception:
        return 0.0
    return h.area                                            # in 2D the "area" of a hull is its perimeter


class Fit:
    """A body to dress: guide surface, girths, and the field of what is already worn."""

    def __init__(self, body, h=0.004):
        self.b = body
        self.guide = Piece.guide(body)
        g = self.guide
        B = H.base()
        faces = [tuple(i for i, _ in B.faces[k]) for k in B.groups['body']]
        used, tri = np.unique(K.triangulate(faces), return_inverse=True)
        self.field = C.Field(body.v[used], tri.reshape(-1, 3), h)
        self.true = self.field.copy()                                              # the same with the real folds: strips lie on them, light is measured in them
        self.zs = np.linspace(body.hip_z - 0.10, body.neck_z + 0.02, 60)
        E, _, _ = g.edges()
        on = (g.a['arms'] < 0.45)
        E = E[on[E[:, 0]] & on[E[:, 1]]]
        r = []
        for z in self.zs:
            a, b_ = g.v[E[:, 0]], g.v[E[:, 1]]
            m = (a[:, 2] - z) * (b_[:, 2] - z) < 0
            t = ((z - a[m, 2]) / (b_[m, 2] - a[m, 2]))[:, None]
            q = a[m] + (b_[m] - a[m]) * t
            r.append(_hull(q[:, :2]) if m.sum() > 6 else np.nan)
        r = np.array(r)
        r[r > 1.35 * np.nanmedian(r)] = np.nan                  # slices through the shoulders' caps
        self.torso = np.interp(self.zs, self.zs[np.isfinite(r)], r[np.isfinite(r)])
        self.ts = np.linspace(0, 2.6, 66)
        self.arm = self._limb(g, 'arm', 'arms', (body.shoulder, body.elbow, body.wrist, body.fingertip))
        self.leg = self._limb(g, 'leg', 'legs', (body.hip, body.knee, body.ankle, body.toetip))
        # the armpit: where the arm leaves the torso, seen from the front
        s = body.shoulder[0]
        u = (g.a['arms'] > 0.3) & (g.a['arms'] < 0.7) & (g.v[:, 1] > 0)
        self.pit = g.v[u][g.v[u][:, 2].argmin()]
        self.chest_z = self.pit[2] - 0.02
        self.chest = float(np.interp(self.chest_z, self.zs, self.torso))
        self.neck = body.head[B.index['neck01']]
        g.a['cut'] = self._cut_pose(g)
        self.guide.a['cover'] = np.zeros(len(g.v))
        self.skin_field = self.field.copy()

    def _cut_pose(self, g, lift=26.0, straight=0.85):
        """The guide with the arms further up and the elbows nearly straight. Clothes are cut for that: brought back to the rest pose, there is cloth to
        spare under the arm and in the bend of the elbow, and it folds where cloth folds on a person."""
        b = self.b
        pose = H.Pose(b)
        for s, k in (('.L', 0), ('.R', 1)):
            up, low = unit(b.elbow[k] - b.shoulder[k]), unit(b.wrist[k] - b.elbow[k])
            bend = math.degrees(math.acos(np.clip(up @ low, -1, 1)))
            for n in ('upperarm01', 'lowerarm01'):
                ax, deg = (np.array([1.0 if k == 0 else -1.0, 0, 0]), lift) if n == 'upperarm01' else (np.cross(low, up), bend * straight)
                pose.turn(n + s, ax, deg)
            pose.turn('upperleg01' + s, np.array([-1.0 if k == 0 else 1.0, 0, 0]), 6.5)
            pose.turn('lowerleg01' + s, np.array([0, 1.0, 0]), 11.0)
        v = pose.skin(g.v, g.a['w'].astype(float))
        E, _, _ = g.edges()
        A = sp.csr_matrix((np.ones(2 * len(E)), (np.concatenate([E[:, 0], E[:, 1]]), np.concatenate([E[:, 1], E[:, 0]]))), (len(v), len(v)))
        A = sp.diags(1 / np.maximum(np.asarray(A.sum(1)).ravel(), 1)) @ A
        moved = np.linalg.norm(v - g.v, axis=1)[:, None]
        k = 0.5 * F.smoothstep(0.0, 0.02, moved[:, 0])[:, None]
        for _ in range(3):                                                    # skinning pinches at the joints; the cut must not
            v = v * (1 - k) + (A @ v) * k
        return v

    def _limb(self, g, t, part, joints):
        out = []
        for x in self.ts:
            k = min(int(x), 2)
            a, d = joints[k][0], joints[k + 1][0] - joints[k][0]
            m = (np.abs(g.a[t] - x) < 0.055) & (g.a[part] > 0.55) & (g.v[:, 1] > 0)
            if m.sum() < 8:
                out.append(np.nan)
                continue
            d = d / np.linalg.norm(d)
            u = unit(np.cross(d, [0.3, 0.2, 1.0]))
            q = g.v[m] - a
            out.append(_hull(np.stack([q @ u, q @ np.cross(d, u)], 1)))
        out = np.array(out)
        ok = np.isfinite(out)
        s = np.interp(self.ts, self.ts[ok], out[ok])
        return np.convolve(np.pad(s, 2, mode='edge'), np.ones(5) / 5, 'valid')

    def worn(self, x, tri, arms, thick, reach=0.05, press=0.009):
        """After a garment is done: how far out from the guide the outermost cloth lies now. arms: arm share per cloth vertex, so that a sleeve hanging
        beside the trunk does not count as cloth on the trunk. press: an outer layer flattens the folds below it to this much (tuck() makes it true)."""
        from mathutils import Vector
        from mathutils.bvhtree import BVHTree
        t = BVHTree.FromPolygons(x.tolist(), tri.tolist())
        part = arms[tri].mean(1)
        g = self.guide
        n = g.normals()
        out = np.zeros(len(g.v))
        for i in range(len(g.v)):
            o, d, far = Vector(g.v[i] - n[i] * 0.004), Vector(n[i]), 0.0
            for _ in range(6):
                hit, nn, k, dist = t.ray_cast(o, d, reach - far)
                if hit is None:
                    break
                far += dist + 1e-4
                if nn.dot(d) > 0.15 and abs(part[k] - g.a['arms'][i]) < 0.6:
                    out[i] = max(out[i], far - 0.004)
                o = hit + d * 1e-4
        old = g.a['cover']
        out = np.where(out > 0, np.clip(out, old + thick, old + press), 0.0)
        E, _, _ = g.edges()
        for _ in range(3):                                                    # smooth over covered neighbours only: the edge of a garment stays put
            s, c = np.zeros(len(out)), np.zeros(len(out))
            for i, j in ((0, 1), (1, 0)):
                np.add.at(s, E[:, i], out[E[:, j]])
                np.add.at(c, E[:, i], out[E[:, j]] > 0)
            out = np.where((out > 0) & (c > 0), 0.5 * out + 0.5 * s / np.maximum(c, 1), out)
        out = np.maximum(out, old)
        g.a['cover'] = out
        on = np.array([min(out[list(f)]) > 5e-4 for f in g.faces])
        if on.any():
            q, _, S, _, _, _ = K.catmull([f for f, k in zip(g.faces, on) if k], [f for f, k in zip(g.faces, on) if k], len(g.v), len(g.v))
            y = S @ (g.v + n * out[:, None])
            used, t = np.unique(np.concatenate([q[:, [0, 1, 2]], q[:, [0, 2, 3]]]), return_inverse=True)
            self.field.add(y[used], t.reshape(-1, 3), 0.0003)

    def z(self, f):
        """Height of a torso fraction (0 hip joints, 1 neck base)."""
        return self.b.hip_z + f * (self.b.neck_z - self.b.hip_z)

    def piece(self):
        g = self.guide
        p = Piece(g.v.copy(), g.faces, {k: x.copy() for k, x in g.a.items()})
        p.a['out'] = g.normals()
        return p

    def robe(self, hem, join=None, flare=0.12, out=0.010, reach=0.40):
        """The guide with one skirt instead of two legs, for everything that hangs from the hips: coats, skirts, cassocks, aprons. Below join (m, just
        under the hip joints) it falls straight from the widest place above it, clear (out) of all that is worn by now, and widens by flare (m of radius
        per m of drop) down to hem (m above the ground). Where its columns get too wide they split in two.
        On the skirt: a['robe'] runs from 0 at the join to 1 at the hem, a['ring'] is the way round the guide (Garment.hang() sets the cloth's own),
        a['root'] the place on the join above; a['free'] = 0..1 lets it swing from there instead of following the legs, a['soft'] = how widely (m)
        it mixes what the two legs do. A coat open in front and slit behind keeps soft small, a closed skirt needs 0.10."""
        p, b = self.piece(), self.b
        z0 = b.hip_z - 0.015 if join is None else join
        trunk = p.a['arms'] <= 0.5
        k = (F.smoothstep(z0 + 0.24, z0 + 0.03, p.v[:, 2]) * trunk)[:, None]
        p.a['cut'] = p.a['cut'] * (1 - k) + p.v * k                                 # no spread legs in the cut of a skirt
        p.cut(np.where(trunk, p.v[:, 2] - z0, 1.0), 'join')
        n = len(p.v)
        p.a['robe'], p.a['ring'], p.a['free'], p.a['soft'], p.a['root'] = np.zeros(n), np.zeros(n), np.zeros(n), np.full(n, 0.028), p.v.copy()
        chain = p.rim('join')
        if len(chain) != 1 or chain[0][0] != chain[0][-1]:
            raise SystemExit(f'tailor: a skirt cannot be joined at {z0:.3f} m, the body is not one ring there ({len(chain)} pieces)')
        prev = np.array(chain[0][:-1])
        c = 0.5 * (p.v[prev, :2].min(0) + p.v[prev, :2].max(0))
        for f in (self.field, self.true, self.skin_field):
            f.widen([c[0] - 0.62, c[1] - 0.62, f.lo[2]], [c[0] + 0.62, c[1] + 0.62, f.lo[2]])
        step = np.linalg.norm(np.diff(p.v[np.r_[prev, prev[:1]]], axis=0), axis=1).mean()
        rows = max(2, int(round((z0 - hem) / (1.1 * step))))
        turn = np.linspace(0, 2 * math.pi, 96, endpoint=False)
        ways = np.stack([np.cos(turn), np.sin(turn)], 1)
        far = np.arange(0.02, reach, 0.004)
        polar = lambda q: (np.arctan2(q[:, 1] - c[1], q[:, 0] - c[0]), np.linalg.norm(q[:, :2] - c, axis=1))
        ang, r0 = polar(p.v[prev])
        o = np.argsort(ang)
        most = np.interp(turn, ang[o], r0[o] + p.a['cover'][prev][o], period=2 * math.pi)
        for r in range(1, rows + 1):
            z = z0 + (hem - z0) * r / rows
            q = np.stack([np.repeat(c[0] + ways[:, :1] * far, 1, 1).ravel(), (c[1] + ways[:, 1:] * far).ravel(), np.full(96 * len(far), z)], 1)
            hit = q[self.field.at(q)[0] < 0.002][:, :2]
            if len(hit) > 3:                                                      # the hull of both legs with all they wear, as a radius per direction
                h = hit[ConvexHull(hit).vertices] - c
                e = np.roll(h, -1, 0) - h
                w = ways[:, 0:1] * e[None, :, 1] - ways[:, 1:2] * e[None, :, 0]
                t = (h[None, :, 0] * e[None, :, 1] - h[None, :, 1] * e[None, :, 0]) / np.where(np.abs(w) < 1e-9, 1e-9, w)
                most = np.maximum(most, np.where(w > 1e-9, t, np.inf).min(1) + out)
            way = np.exp(-0.5 * (np.angle(np.exp(1j * (turn[:, None] - turn[None]))) / 0.16) ** 2)
            soft = (way @ most) / way.sum(1)
            rad = np.maximum(soft, most - 0.004) + flare * (z0 - z)
            a, _ = polar(p.v[prev])
            wide = 2 * math.pi * rad.mean() / len(prev) > 1.6 * step
            if wide:                                                              # five-sided faces: the new points sit between the columns
                nxt = np.roll(prev, -1)
                i, j, t = np.stack([prev, prev], 1).ravel(), np.stack([prev, nxt], 1).ravel(), np.tile([0.0, 0.5], len(prev))
            else:
                i, j, t = prev, prev, np.zeros(len(prev))
            ids = p._grow(i, j, t)
            a = np.arctan2(p.v[ids, 1] - c[1], p.v[ids, 0] - c[0])
            rr = np.interp(a, turn, rad, period=2 * math.pi)
            v = np.stack([c[0] + rr * np.cos(a), c[1] + rr * np.sin(a), np.full(len(a), z)], 1)
            p.v[ids], p.a['cut'][ids], p.a['g'][ids] = v, v, v
            p.a['out'][ids] = np.stack([np.cos(a), np.sin(a), np.zeros(len(a))], 1)
            for x in ('arms', 'arm', 'legs', 'leg', 'foot', 'cover', 'f'):
                p.a[x][ids] = 0.0
            for f in p.flags.values():
                f[ids] = 0.0
            p.a['robe'][ids] = r / rows
            p.a['ring'][ids] = np.linalg.norm(np.roll(v, -1, 0) - v, axis=1).sum()
            m = len(prev)
            for k in range(m):
                k1 = (k + 1) % m
                p.faces.append((int(prev[k1]), int(prev[k]), int(ids[2 * k]), int(ids[2 * k + 1]), int(ids[(2 * k + 2) % (2 * m)])) if wide else (int(prev[k1]), int(prev[k]), int(ids[k]), int(ids[k1])))
            p.label = np.concatenate([p.label, np.zeros(m, int)])
            prev = ids
        p.flags['foot'] = np.zeros(len(p.v))
        p.flags['foot'][prev] = 1.0
        return p

    def girth(self, kind, x):
        return np.interp(x, self.zs if kind == 'torso' else self.ts, getattr(self, kind))


# ------------------------------------------------------------------ a garment

def sew(parent, flag, rows, name, edge=None, flip=False, tied=True):
    """A strip sewn to the borders marked flag of a draped garment. rows(P, N, away, T, base) -> list of position arrays outward from the border:
    P the border as it hangs now, N its outward normal, away: off the garment along the cloth, T along the border, base: vertex indices in the
    parent's piece. The first row is the border itself and stays tied to it on every level. flip: the cloth folds back, its inside is what is seen."""
    p = parent.p
    n0 = len(p.v)
    x = parent.x[:n0]
    nrm = C.vertex_normals(parent.x, parent.tri)[:n0]
    E, _, _ = p.edges()
    V, faces, base_all, tie, step, off = [], [], [], [], [], 0
    for c in p.rim(flag):
        closed = c[0] == c[-1]
        base = np.array(c[:-1] if closed else c)
        m = len(base)
        if m < 3:
            continue
        P, N = x[base], nrm[base]
        T = np.roll(P, -1, 0) - np.roll(P, 1, 0)
        if not closed:
            T[0], T[-1] = P[1] - P[0], P[-1] - P[-2]
        T = unit(T)
        away = np.cross(T, N)                                                 # faces run counter-clockwise: off the garment is to the right of its border
        R = ([P] if tied else []) + list(rows(P, N, unit(away), T, base))
        for r, Q in enumerate(R):
            V.append(Q)
            base_all.append(base)
            tie.append(base if r == 0 and tied else np.full(m, -1))
            step.append(np.full(m, r / (len(R) - 1)))
            if r:
                for i in range(m if closed else m - 1):
                    j = (i + 1) % m
                    faces.append((off + (r - 1) * m + j, off + (r - 1) * m + i, off + r * m + i, off + r * m + j))
        off += len(R) * m
    base = np.concatenate(base_all)
    if flip:
        faces = [f[::-1] for f in faces]
    q = Piece(np.concatenate(V), faces, {k: a[base].copy() for k, a in p.a.items()})
    q.a['strip'], q.a['tie'] = np.concatenate(step), np.concatenate(tie).astype(float)
    q.a['cut'] = q.v.copy()
    q.a['cover'] = np.zeros(len(q.v))
    q.a.pop('lift', None)
    q.flags = {'seam_' + name: (q.a['tie'] >= 0) * 1.0, (edge or name + '_edge'): (q.a['strip'] > 0.999) * 1.0}
    return q


class Garment:
    """A piece on its way to become cloth. ease(piece) -> (around, along): factors on the guide's own widths and lengths per vertex.
    pins: per vertex 0/1 (held where the band lies); cinch: per vertex largest distance to what is under it (inf: free)."""

    def __init__(self, fit, piece, fabric, name, parent=None):
        self.fit, self.p, self.fabric, self.name, self.parent = fit, piece, fabric, name, parent
        n = len(piece.v)
        self.around, self.along = np.ones(n), np.ones(n)
        self.pin, self.cinch = np.zeros(n), np.full(n, np.inf)
        self.stiff, self.shape, self.fixed = np.ones(n), np.zeros(n), np.zeros(n, bool)
        self.start = piece.v + piece.a['out'] * (piece.a['cover'][:, None] + 0.002)
        self.levels = None
        self.creased, self.seed, self.field, self.plan = 1.0, 1, None, None
        self.gather = np.zeros(n)                                                  # 0..1: cloth drawn together here (into a band): it starts in small folds
        self.smooth_after = 0
        if parent is not None:                                                     # a strip: starts where it is sewn on, lies on the real folds
            self.start, self.field = piece.v.copy(), fit.true

    # -------------------------------------------------- the directions of the threads
    def axis(self, p=None):
        """Along the limb or the trunk, per vertex."""
        b, a = self.fit.b, self.p.a

        def limb(t, joints, side):
            d = np.zeros((len(t), 3))
            for s in (0, 1):
                seg = np.array([unit(joints[k + 1][s] - joints[k][s]) for k in range(3)])
                x = np.clip(t, 0, 2.999)
                i = x.astype(int)
                fr = x - i
                j = np.where(fr > 0.5, np.minimum(i + 1, 2), np.maximum(i - 1, 0))
                w = 0.5 * F.smoothstep(0.22, 0.0, np.minimum(fr, 1 - fr))
                w = np.where((i == 0) & (fr < 0.5), 0, w)
                q = unit(seg[i] * (1 - w[:, None]) + seg[j] * w[:, None])
                m = side == (1 if s == 0 else -1)
                d[m] = q[m]
            return d
        side = np.where(a['g'][:, 1] >= 0, 1, -1)
        arm = limb(a['arm'], (b.shoulder, b.elbow, b.wrist, b.fingertip), side)
        leg = limb(a['leg'], (b.hip, b.knee, b.ankle, b.toetip), side)
        wa, wl = F.smoothstep(0.35, 0.65, a['arms'])[:, None], F.smoothstep(0.55, 0.95, a['legs'])[:, None]
        down = np.array([0, 0, -1.0])
        return unit(arm * wa + (leg * wl + down * (1 - wl)) * (1 - wa))

    def widths(self, kind, xs, target, where):
        """Around-factors from girths: target (m) at the parameters xs; where: per vertex weight."""
        x = self.p.v[:, 2] if kind == 'torso' else self.p.a[kind]
        k = np.interp(x, xs, target) / np.maximum(self.fit.girth(kind, x), 1e-3)
        where = where * (self.p.a.get('ring', np.zeros(len(self.p.v))) == 0)        # the skirt of a robe has hang()
        self.around = self.around * (1 - where) + np.clip(k, 0.6, 3.5) * where

    def hang(self, zs, target):
        """Around-factors for the skirt of a robe: its own way round (m) at the heights zs (m, rising)."""
        ring = self.p.a['ring']
        m = ring > 0
        self.around[m] = np.clip(np.interp(self.p.v[m, 2], zs, target) / ring[m], 0.5, 3.5)

    # -------------------------------------------------- levels of detail
    def build(self, top=3, uv=True):
        """The subdivision levels: quads, uv quads and maps from the coarse piece."""
        p = self.p
        n = len(p.v)
        if uv:
            self.unwrap()
        else:
            self.uv, self.uvf = np.zeros((n, 2)), p.faces
        self.levels = []
        q, t, S, T, nv, nt = p.faces, self.uvf, sp.identity(n, format='csr'), sp.identity(len(self.uv), format='csr'), n, len(self.uv)
        for k in range(top):
            old = nv
            q, t, s, u, U, _ = K.catmull(q, t, nv, nt)
            S, T = (s @ S).tocsr(), (u @ T).tocsr()
            nv, nt = S.shape[0], T.shape[0]
            self.levels.append(dict(q=q, t=t, S=S, T=T, up=s, uvs=u, U=U, old=old))
        return self

    def unwrap(self):
        """Flat panels: the piece is opened along its seams (flags named seam_*, strips) and laid out without distortion worth mentioning."""
        p = self.p
        me = bpy.data.meshes.new('uv')
        me.from_pydata(self.flat().tolist(), [], p.faces)
        ob = bpy.data.objects.new('uv', me)
        bpy.context.scene.collection.objects.link(ob)
        fl = [x > 0.99 for k, x in p.flags.items() if k.startswith('seam')]
        ev = np.zeros(len(me.edges) * 2, np.int32)
        me.edges.foreach_get('vertices', ev)
        ev = ev.reshape(-1, 2)
        lab = {}
        for f, l in zip(p.faces, p.label):
            for i in range(len(f)):
                lab.setdefault((min(f[i], f[(i + 1) % len(f)]), max(f[i], f[(i + 1) % len(f)])), set()).add(int(l))
        seam = np.array([any(m[a] and m[b] for m in fl) or len(lab[(min(a, b), max(a, b))]) > 1 for a, b in ev])
        me.edges.foreach_set('use_seam', seam)
        me.uv_layers.new(name='UVMap')
        bpy.ops.object.select_all(action='DESELECT')
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.uv.unwrap(method='ANGLE_BASED', margin=0.0)
        bpy.ops.object.mode_set(mode='OBJECT')
        uv = np.zeros(len(me.loops) * 2)
        me.uv_layers['UVMap'].data.foreach_get('uv', uv)
        uv = uv.reshape(-1, 2)
        vi = np.zeros(len(me.loops), np.int32)
        me.loops.foreach_get('vertex_index', vi)
        key = np.concatenate([vi[:, None], np.round(uv * 1e5).astype(np.int64)], 1)
        _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
        inv = inv.ravel()
        self.uv = uv[first]
        self.uv_vertex = vi[first]
        k, self.uvf = 0, []
        for f in p.faces:
            self.uvf.append(tuple(int(x) for x in inv[k:k + len(f)]))
            k += len(f)
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
        self._islands()

    def flat(self):
        """The shape the panels are laid out from."""
        return self.p.v

    def _islands(self):
        """Panels: connected parts of the uv layout, brought to real size (metres) and turned so the thread runs up."""
        n = len(self.uv)
        par = np.arange(n)

        def find(a):
            while par[a] != a:
                par[a] = par[par[a]]
                a = par[a]
            return a
        for f in self.uvf:
            r = find(f[0])
            for t in f[1:]:
                par[find(t)] = r
        root = np.array([find(i) for i in range(n)])
        _, self.island = np.unique(root, return_inverse=True)
        self.island = self.island.ravel()
        X, ax = self.flat(), self.axis()
        for k in range(self.island.max() + 1):
            fs = [(f, t) for f, t in zip(self.p.faces, self.uvf) if self.island[t[0]] == k]
            a3 = a2 = 0.0
            J = np.zeros(2)
            for f, t in fs:
                P, Q = X[list(f)], self.uv[list(t)]
                for i in range(1, len(f) - 1):
                    e1, e2, d1, d2 = P[i] - P[0], P[i + 1] - P[0], Q[i] - Q[0], Q[i + 1] - Q[0]
                    s3, s2 = np.linalg.norm(np.cross(e1, e2)) / 2, (d1[0] * d2[1] - d1[1] * d2[0]) / 2
                    a3, a2 = a3 + s3, a2 + abs(s2)
                    h = -(X[[f[0], f[i], f[i + 1]]] @ ax[f[0]])                      # height against the axis; its uv gradient points up the thread
                    det = 2 * s2
                    if abs(det) > 1e-14:
                        g = np.array([(h[1] - h[0]) * d2[1] - (h[2] - h[0]) * d1[1], -(h[1] - h[0]) * d2[0] + (h[2] - h[0]) * d1[0]]) / det
                        J += unit(g) * s3
            m = self.island == k
            s = math.sqrt(a3 / max(a2, 1e-12))
            J = J / max(np.linalg.norm(J), 1e-9) if np.linalg.norm(J) > 1e-6 else np.array([0.0, 1.0])
            R = np.array([[J[1], -J[0]], [J[0], J[1]]])                               # turns J onto (0, 1)
            q = (self.uv[m] - self.uv[m].mean(0)) @ R.T * s
            self.uv[m] = q - q.min(0)

    # -------------------------------------------------- dropping it
    def ties(self, level):
        """Which vertices of a level are sewn to which vertex of the parent's same level (-1: free)."""
        t = np.round(self.p.a['tie']).astype(int)
        for k in range(level):
            U, V = self.levels[k]['U'], self.parent.levels[k]
            n = V['old'] + len(V['U'])
            key = V['U'][:, 0].astype(np.int64) * n + V['U'][:, 1]
            a, b = t[U[:, 0]], t[U[:, 1]]
            q = np.minimum(a, b).astype(np.int64) * n + np.maximum(a, b)
            i = np.clip(np.searchsorted(key, q), 0, len(key) - 1)
            e = np.where((a >= 0) & (b >= 0) & (key[i] == q), V['old'] + i, -1)
            t = np.concatenate([t, e, np.full(self.levels[k]['S'].shape[0] - len(t) - len(e), -1)])
        return t

    def drape(self, plan, log=True):
        """plan: [(level 1..3, [stage dicts for Sheet.run])]. Rest lengths of every level come from the piece and its ease."""
        fit, p = self.fit, self.p
        ax = self.axis()
        x = self.start
        last = 0
        for level, stages in plan:
            L = self.levels[level - 1]
            for k in range(last, level):
                x = self.levels[k]['up'] @ x
            last = level
            S, q = L['S'], L['q']
            R = S @ p.a['cut']
            here = S @ p.v
            e = np.unique(np.sort(np.concatenate([q[:, [0, 1]], q[:, [1, 2]], q[:, [2, 3]], q[:, [3, 0]]]), 1), axis=0)
            d = np.concatenate([q[:, [0, 2]], q[:, [1, 3]]])
            E = np.concatenate([e, d])
            au, al, A = S @ self.around, S @ self.along, unit(S @ ax)
            v, h = R[E[:, 1]] - R[E[:, 0]], here[E[:, 1]] - here[E[:, 0]]
            m = unit(A[E[:, 0]] + A[E[:, 1]])
            t = np.abs((h * m).sum(1)) / np.maximum(np.linalg.norm(h, axis=1), 1e-9)      # how far the thread runs along the limb
            ln = np.linalg.norm(v, axis=1)
            t, r = ln * t, ln * np.sqrt(np.maximum(1 - t * t, 0))
            rest = np.sqrt((r * (au[E[:, 0]] + au[E[:, 1]]) / 2) ** 2 + (t * (al[E[:, 0]] + al[E[:, 1]]) / 2) ** 2)
            odd = (np.arange(len(q)) % 2 == 0)[:, None]
            tri = np.concatenate([np.where(odd, q[:, [0, 1, 2]], q[:, [0, 1, 3]]), np.where(odd, q[:, [0, 2, 3]], q[:, [1, 2, 3]])])
            s = C.Sheet(x, tri, E, np.maximum(rest, 2e-4), np.arange(len(E)) >= len(e), self.fabric)
            s.rest = here
            # the threads of the coarser levels: each is the sum of its two halves one level finer
            fine_e, fine_L, nn = e, np.maximum(rest[:len(e)], 2e-4), len(x)
            for k in range(level - 1, -1, -1):
                U, old = self.levels[k]['U'], self.levels[k]['old']
                key = fine_e[:, 0].astype(np.int64) * nn + fine_e[:, 1]
                mid = old + np.arange(len(U))
                half = lambda j: fine_L[np.searchsorted(key, U[:, j].astype(np.int64) * nn + mid)]
                fine_L, fine_e = half(0) + half(1), U
                s.hold(fine_e, fine_L)
            st = S @ self.stiff
            s.stiffen(st)
            sh = S @ self.shape
            if sh.max() > 0:
                y = s.x
                s.x = here
                s.keep_shape(np.clip(sh, 0, 1))
                s.x = y
            cr = CREASED.get(self.fabric, 0.0) * self.creased
            if cr > 0 and level > 1:
                m = (here[s.b[:, 2]] + here[s.b[:, 3]]) / 2
                for size, amp, wd, sd in ((0.060, 1.0, 0.0045, 3), (0.032, 0.6, 0.0030, 8)):
                    q3 = (m + 0.35 * size * (np.stack([jit.fbm(m.astype(np.float32), np.full(3, 1 / size, np.float32), 2, 0.5, sd + k) for k in range(3)], 1) - 0.5)).astype(np.float32)
                    f1, f2, ident = jit.worley(q3, np.full(3, 1 / size, np.float32), 1.0, sd + self.seed)
                    s.ba = s.ba + amp * cr * np.exp(-((f2 - f1) * size / wd) ** 2) * np.where((ident * 7.13) % 1.0 > 0.45, 1.0, -0.8)
            fr = self.p.a.get('lift')
            if fr is not None:
                s.near = s.near + S @ fr
            pin = (S @ self.pin) > 0.5
            held = (S @ self.fixed.astype(float)) > 0.75
            tie = self.ties(level) if self.parent is not None else None
            free = np.isinf(self.cinch)
            c = S @ np.where(free, 0.0, 1.0)
            far = S @ np.where(free, 0.0, self.cinch) / np.maximum(c, 1e-9)
            s.far = np.where(c > 0.5, np.maximum(far, s.near + 0.0004), 1e9)
            nz = C.vertex_normals(s.x, s.tri)
            q3 = (here * 1.0).astype(np.float32)
            for size, amp in ((0.055, 0.0045), (0.022, 0.0018)):
                s.x = s.x + nz * ((jit.fbm(q3, np.full(3, 1 / size, np.float32), 3, 0.5, 7 * level + int(size * 1000)) - 0.5) * 2 * amp / level)[:, None]
            ga = S @ self.gather
            if ga.max() > 0 and level > 1:                                          # as deep as the spare width needs, 3 cm apart, 8 cm further away
                u = np.zeros((len(s.x), 2))
                u[q.ravel()] = (L['T'] @ self.uv)[L['t'].ravel()]
                f3 = (here * 1.0).astype(np.float32)
                deep = np.sqrt(np.clip(au - 1.02, 0, 0.5)) / math.pi / level ** 0.5
                for lam, k, sd in ((0.028, ga, 41), (0.075, np.sqrt(ga) * (1 - ga), 43)):
                    ph = 9.0 * (jit.fbm(f3, np.full(3, 1 / 0.10, np.float32), 2, 0.5, sd + self.seed) - 0.5)
                    s.x = s.x + nz * (lam * deep * k * (1 + np.sin(2 * math.pi * u[:, 0] / lam + ph)))[:, None]
            s.x = self.settle(s.x, s.near, pin, s.near + 0.0003)
            if tie is not None:
                s.x[tie >= 0] = self.parent.x[tie[tie >= 0]]
                pin = pin | (tie >= 0)
                if level == max(l for l, _ in plan):
                    self.tied = tie
            s.x[held] = (S @ self.start)[held]
            s.target = s.x.copy()
            s.w[pin | held] = 0.0
            heavy = s.f['weight'] / 0.16
            for stage in stages:
                s.run(self.field or fit.field, **scaled(stage, heavy))
            x = s.x
            self.sheet = s
            if log:
                th = np.linalg.norm(x[e[:, 0]] - x[e[:, 1]], axis=1) / np.maximum(rest[:len(e)], 1e-9)
                dist, _ = (self.field or fit.field).at(x)
                bad = th > 1.15
                if bad.mean() > 0.01:
                    m = (x[e[bad, 0]] + x[e[bad, 1]]) / 2
                    print(f'    {bad.mean() * 100:.1f}% of the threads carry more than 15%: around', np.round(np.median(m, 0), 2), 'pinned', round(float(pin[e[bad]].any(1).mean()), 2))
                print(f'  {self.name} level {level}: {len(x)} vertices, thread strain p1/p50/p99 {np.round(np.percentile(th, [1, 50, 99]), 3)}, under the surface {(dist < 0).mean() * 100:.2f}%')
        self.x, self.q, self.level = x, L['q'], level
        if self.parent is None and plan[-1][1]:
            self.iron(pin | held)
        if self.smooth_after:
            A, keep = _neighbours(self), (tie >= 0) if tie is not None else pin
            for _ in range(self.smooth_after):
                y = 0.5 * self.x + 0.5 * (A @ self.x)
                self.x = np.where(keep[:, None], self.x, y)
        self.tri = np.concatenate([L['q'][:, [0, 1, 2]], L['q'][:, [0, 2, 3]]])
        return self

    def iron(self, fixed, limit=78.0, rounds=5):
        """Folds the game's mesh cannot show (sharper than limit degrees from one of its faces to the next) are smoothed out where they are, nowhere else."""
        L = self.levels[0]
        q, n1 = L['q'], L['S'].shape[0]
        e = np.stack([q, np.roll(q, -1, 1)], 2).reshape(-1, 2)
        face = np.repeat(np.arange(len(q)), 4)
        s = np.sort(e, 1)
        o = np.lexsort((s[:, 1], s[:, 0]))
        s, face = s[o], face[o]
        i = np.nonzero((s[1:] == s[:-1]).all(1))[0]
        pair, ends = np.stack([face[i], face[i + 1]], 1), s[i]
        A = _neighbours(self, border=True)
        first = 0
        for r in range(rounds):
            x1 = self.x[:n1]
            n = unit(np.cross(x1[q[:, 2]] - x1[q[:, 0]], x1[q[:, 3]] - x1[q[:, 1]]))
            bad = (n[pair[:, 0]] * n[pair[:, 1]]).sum(1) < math.cos(math.radians(limit))
            first = first or int(bad.sum())
            if not bad.any():
                break
            m = np.zeros(n1)
            m[ends[bad].ravel()] = 1
            for _ in range(2):
                w = m.copy()
                np.maximum.at(w, s[:, 0], m[s[:, 1]] * 0.8)
                np.maximum.at(w, s[:, 1], m[s[:, 0]] * 0.8)
                m = w
            for k in range(1, self.level):
                m = self.levels[k]['up'] @ m
            m = (m * ~fixed)[:, None]
            for _ in range(70):
                self.x = self.x + (A @ self.x - self.x) * m * 0.6
        d, g = (self.field or self.fit.field).at(self.x)
        self.x = self.x + g * np.clip(self.sheet.near - d, 0, 0.01)[:, None]
        if first:
            print(f'  {self.name}: ironed {first} sharp folds, {int(bad.sum())} left')

    def settle(self, x, near, pin, at):
        """Everything outside what is under it; pinned bands exactly on it."""
        f = self.field or self.fit.field
        x = x.copy()
        for _ in range(6):
            d, g = f.at(x)
            k = np.where(pin, at - d, np.maximum(near - d, 0))
            x += g * np.clip(k, -0.01, 0.01)[:, None]
        return x

    def wear(self):
        """Add the finished cloth to what is worn: the next layer lies on a smooth envelope of it, never caught in its folds."""
        thick = C.FABRICS[self.fabric]['thick']
        S = self.levels[self.level - 1]['S']
        if self.parent is None:
            self.fit.worn(self.x, self.tri, S @ self.p.a['arms'], thick)
            if 'robe' in self.p.a:                                                 # a skirt hangs too far off the body for that: it goes in as it is
                on = ((S @ self.p.a['robe']) > 0.01)[self.tri].any(1)
                used, t = np.unique(self.tri[on], return_inverse=True)
                self.fit.field.add(self.x[used], t.reshape(-1, 3), thick * 0.5 + 0.0003)
        self.fit.true.add(self.x, self.tri, thick * 0.5 + 0.0003)
        return self


# ------------------------------------------------------------------ cutting lines

def smax(a, b, k):
    h = np.clip(0.5 + 0.5 * (a - b) / k, 0, 1)
    return b + (a - b) * h + k * h * (1 - h)


def smin(a, b, k):
    return -smax(-a, -b, k)


class Lines:
    """The lines garments are cut along, as functions over a piece (positive: stays)."""

    def __init__(self, fit):
        self.f, self.b = fit, fit.b
        g = fit.guide
        neck = g.v[np.abs(g.v[:, 2] - (fit.b.neck_z - 0.02)) < 0.03]
        c = neck[np.abs(neck[:, 1]) < 0.03]
        self.xf, self.xb = c[:, 0].max(), c[:, 0].min()

    def neck(self, p, drop=0.0, front=0.055):
        """The base of the neck: high at the nape, low at the pit of the throat. drop: further down all round."""
        x = np.clip((p.v[:, 0] - self.xb) / (self.xf - self.xb), -0.5, 1.6)
        return self.b.neck_z + 0.012 - drop - front * x - p.v[:, 2]

    def vee(self, p, depth, half, power=1.0):
        """An opening from the throat down: half wide at the top, closing at depth below the pit."""
        zt = self.b.neck_z - 0.045
        t = np.clip((p.v[:, 2] - (zt - depth)) / depth, -4, 1.5)
        w = half * np.sign(t) * np.abs(t) ** power
        front = p.v[:, 0] > (self.xf + self.xb) / 2 - 0.02
        return np.where(front, np.abs(p.v[:, 1]) - w, 1.0)

    def sleeve(self, p, t):
        return np.where(p.a['arms'] > 0.3, t - p.a['arm'], 1.0)

    def armhole(self, p, inset=0.0, drop=0.02, tilt=0.30):
        """Positive on the trunk's side of the armhole."""
        s = np.where(p.a['g'][:, 1] >= 0, 1.0, -1.0)
        o = np.where((s > 0)[:, None], self.b.shoulder[0], self.b.shoulder[1])
        n = unit(np.stack([np.zeros(len(s)), s, np.full(len(s), -tilt)], 1))
        d = -((p.v - o) * n).sum(1) - inset
        low = np.where(p.a['arms'] > 0.5, -1.0, (self.f.pit[2] - drop) - p.v[:, 2])
        return np.where(p.a['arms'] > 0.98, np.minimum(d, -0.002), smax(d, low, 0.03))

    def under_arm(self, p):
        """Zero along the underside of the arm (and along its top)."""
        s = np.where(p.a['g'][:, 1] >= 0, 0, 1)
        J = [np.array([j[k] for j in (self.b.shoulder, self.b.elbow, self.b.wrist)]) for k in (0, 1)]
        out = np.zeros(len(p.v))
        for k in (0, 1):
            m = s == k
            t = np.clip(p.a['arm'][m], 0, 1.999)
            i = t.astype(int)
            a, d = J[k][i], J[k][i + 1] - J[k][i]
            n = unit(np.cross(d, np.array([0, 0, 1.0])))                          # sideways to the arm, level
            n = n * np.sign(n[:, :1] + 1e-9)
            out[m] = ((p.v[m] - a) * n).sum(1)
        return out

    def leg_side(self, p):
        """Zero along the inner and outer seam of the leg, up to the waist."""
        z = p.v[:, 2]
        zz = [self.b.ankle[0][2] - 0.1, self.b.ankle[0][2], self.b.knee[0][2], self.b.hip[0][2], self.f.z(0.4)]
        return p.v[:, 0] - np.interp(z, zz, [self.b.ankle[0][0], self.b.ankle[0][0], self.b.knee[0][0] - 0.004, self.b.hip[0][0] + 0.02, self.b.hip[0][0] + 0.03])


# how sharply a fabric keeps the creases of being worn (radians)
CREASED = {'linen': 0.40, 'cotton': 0.28, 'silk': 0.10, 'wool': 0.12, 'canvas': 0.30, 'leather': 0.08, 'sole leather': 0.03}
INFLATE = dict(seconds=0.5, pressure=lambda s: 9 * (1 - s) ** 0.5, gravity=0.3, drag=5.0)             # Pa; linen weighs 1.6 of them
FALL = dict(seconds=0.8, drag=3.0)
SET = dict(seconds=0.45, drag=6.0)


def scaled(stage, k):
    p = stage.get('pressure', 0)
    return dict(stage, pressure=(lambda s: k * p(s)) if callable(p) else k * p)


# ------------------------------------------------------------------ garments

def side_seams(p, L, fit, x=0.008):
    """Side and shoulder seams of the trunk, and the one seam along the underside of the sleeves (seam_side)."""
    n = len(p.v)
    trunk = np.zeros(n, bool)
    trunk[np.unique(np.concatenate([np.array(f) for f, l in zip(p.faces, p.label) if l % 2 == 0]))] = True
    p.cut(np.where(trunk, p.v[:, 0] - x, L.under_arm(p)), 'seam_side', both=True)
    mid = np.interp(p.a['arm'], [0, 1, 2], [fit.b.shoulder[0][2], fit.b.elbow[0][2], fit.b.wrist[0][2]])
    sleeve = (p.a['arms'] > 0.5) & (p.flags['seam_arm'] < 0.99) & (L.armhole(p, 0.012, 0.004) < 0)
    p.flags['seam_side'][sleeve & (p.v[:, 2] > mid)] = 0.0                        # the line along the top of a sleeve is no seam
    lab = p.label.copy()
    p.label = np.where((lab // 2) % 2 == 1, 2 + (np.array([p.v[list(f), 1].mean() for f in p.faces]) < 0), lab % 2)      # 0 front, 1 back, 2 and 3 sleeves


def under(g, zone, gap=0.0045):
    """Where an outer garment will lie (zone: metres inside its edge) the cloth below is pressed to the body; it swells again outside."""
    m = zone > 0.012
    g.cinch[m] = np.minimum(g.cinch[m], gap)
    return g


def vest_zone(p, L, vee=0.13, half=0.066):
    """Metres inside the edge of a waistcoat, for a piece below it."""
    return np.minimum.reduce([L.armhole(p, 0.030, 0.030), L.neck(p, 0.005, 0.048), L.vee(p, vee, half, 1.0)])


def collar(shirt, stand=0.028, fall=0.050, points=1.35, fabric=None):
    """A turned-down collar on the neckline: it stands, folds over and falls on whatever is worn by then; longer towards the points in front."""
    fit = shirt.fit

    def rows(P, N, away, T, base):
        up = unit(np.array([0.20, 0.0, 1.0]))
        o = P - (fit.neck + (P[:, 2:3] - fit.neck[2]) * up)
        o[:, 2] = 0
        o = unit(o)
        s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))])
        s = np.abs(s / s[-1] * 2 - 1)[:, None]                                     # 0 at the nape, 1 at the points
        w = fall * (1 + (points - 1) * s ** 3)
        h = stand * (1 - 0.35 * s ** 2)
        top = P + up * h + o * 0.0085
        down = unit(o * 0.80 + np.array([0, 0, -1.0]) * 0.80 + np.array([1.0, 0, 0]) * 0.30 * s ** 2)
        out = [P + up * h * u + o * d for u, d in ((0.45, 0.0005), (0.90, 0.0015), (1.10, 0.0045))]
        return out + [top + down * w * q for q in (0.03, 0.27, 0.52, 0.76, 1.0)]
    p = sew(shirt, 'neck', rows, 'collar', flip=True)
    p.label[:] = 0
    g = Garment(fit, p, fabric or shirt.fabric, 'collar', shirt)
    g.stiff[:], g.shape[:], g.creased = 40.0, 0.9, 0.2
    g.fixed = p.a['strip'] < 0.45                                              # the stand is sewn double and holds itself up
    return g


def roll(shirt, width=0.044, flag='cuff', layers=0.0045):
    """Sleeves turned up at the ends: the cloth runs back over itself in a soft, uneven band."""
    rng = np.random.default_rng(3)
    x = shirt.x

    def rows(P, N, away, T, base):
        c, ax = P.mean(0), unit(away.mean(0))
        e1 = unit(np.cross(ax, [0.0, 0.0, 1.0]))
        e2 = np.cross(ax, e1)
        polar = lambda q: (np.arctan2((q - c) @ e2, (q - c) @ e1), np.hypot((q - c) @ e2, (q - c) @ e1), (q - c) @ ax)
        ang, r, h = polar(P)
        near = lambda t, s: np.exp(-0.5 * (np.angle(np.exp(1j * (ang[:, None] - t[None]))) / s) ** 2)
        k = near(ang, 0.30)
        r0, h0 = (k @ r) / k.sum(1), (k @ h) / k.sum(1)
        cloth = x[np.linalg.norm(x - c, axis=1) < 0.16]
        t, rr, hh = polar(cloth)
        ph = rng.uniform(0, 6, 4)
        w = width * (1 + 0.10 * np.sin(ang + ph[0]) + 0.05 * np.sin(2 * ang + ph[1]))
        o = np.cos(ang)[:, None] * e1 + np.sin(ang)[:, None] * e2
        ri = np.maximum((near(ang, 0.30) @ r) / near(ang, 0.30).sum(1) - 0.0012, 0)
        out = [c + o * ri[:, None] + ax * (h0 - 0.016)[:, None], c + o * ri[:, None] + ax * (h0 + 0.0015)[:, None],
               c + o * (r0 + layers * 0.6)[:, None] + ax * (h0 + 0.0048)[:, None], c + o * (r0 + layers * 1.25)[:, None] + ax * (h0 - 0.0010)[:, None]]
        for q in (0.3, 0.55, 0.8, 1.0):
            g = h0 - w * q
            m = np.abs(hh[None] - g[:, None]) < 0.008
            k = near(t, 0.16) * m
            u = (k @ rr) / np.maximum(k.sum(1), 1e-6)                             # the sleeve under it, evened out and pressed
            d = np.clip(np.where(k.sum(1) > 1e-3, u, r0) + layers * 0.6, r0 + layers, r0 + layers + 0.004 + 0.013 * q)
            k = near(ang, 0.22)
            d = (k @ d) / k.sum(1) + 0.0009 * np.sin(5 * ang + 9 * q + ph[2]) + 0.0006 * np.sin(8 * ang - 14 * q + ph[3])
            out.append(c + o * d[:, None] + ax * g[:, None])
        return out
    p = sew(shirt, flag, rows, 'roll', flip=True, tied=False)
    p.label[:] = (p.v[:, 1][[f[0] for f in p.faces]] < 0) * 1
    g = Garment(shirt.fit, p, shirt.fabric, 'roll', shirt)
    g.fixed[:] = True
    g.plan = [(1, []), (2, []), (3, [])]                                       # it lies on the sleeve as that lies: nothing to simulate
    return g


def shirt(fit, sleeve=1.9, neck=0.05, fabric='linen', loose=1.0, waist=0.28, over=None, tail=None):
    """A pulled-over shirt, wide in body and sleeve. sleeve < 1.8: rolled up to there. neck: depth of the open slit (m).
    Tucked in: it is put on before the trousers and drawn together in small folds where their band will lie; waist: the torso fraction that band
    ends at. over (a zone function like vest_zone): a waistcoat or coat will hide the body, so no folds are cut there at all.
    tail (m): not tucked in, a smock put on after the trousers that ends this far below the hip joints, slit at the sides."""
    b, L = fit.b, Lines(fit)
    p = fit.piece()
    p.cut(L.sleeve(p, sleeve), 'cuff')
    zw = b.hip_z - tail if tail is not None else fit.z(waist)
    p.cut(np.where(p.a['arms'] > 0.5, 1.0, p.v[:, 2] - (zw if tail is not None else zw - 0.030)), 'hem')
    if tail is not None:                                                          # open at the sides up to a hand's breadth
        p.cut(np.where(p.a['arms'] <= 0.5, np.abs(p.v[:, 0] - 0.008) - 0.010 * np.clip((zw + 0.075 - p.v[:, 2]) / 0.05, -1, 1), 1.0), 'slit_side')
    p.cut(L.neck(p), 'neck')
    if neck > 0.015:
        p.cut(L.vee(p, neck, 0.012 + 0.32 * neck, 0.8), 'slit')
    p.cut(L.armhole(p, 0.012, 0.004), 'seam_arm', both=True)
    side_seams(p, L, fit)
    wrist = sleeve - 0.14 if sleeve > 1.8 else 9.0
    if sleeve > 1.8:                                                              # a wristband, one strip closed at the seam below
        lab = p.label.copy()
        p.label = np.arange(len(p.faces))
        p.cut(np.where(p.a['arms'] > 0.5, wrist - p.a['arm'], 1.0), 'seam_cuff', both=True)
        p.label = lab[p.label // 2] + 4 * (np.array([p.a['arm'][list(f)].mean() * (p.a['arms'][list(f)].mean() > 0.5) for f in p.faces]) > wrist)
    g = Garment(fit, p, fabric, 'shirt')
    a = p.a
    st = a.get('strip', np.zeros(len(p.v))) > 0
    arm = F.smoothstep(0.4, 0.7, a['arms'])
    z = p.v[:, 2]
    top_of = np.clip(p.normals()[:, 2], 0, 1)                                     # the yoke lies on the shoulders and stays narrow
    c, G = fit.chest, lambda q: float(fit.girth('torso', q))
    neckish = st & (a['arms'] < 0.5)
    if tail is not None:                                                          # straight down from the chest, wide enough to walk in
        hip = max(c, float(np.max(fit.torso[fit.zs < b.hip_z + 0.06])))
        xs, ws = [zw, b.hip_z + 0.03, fit.z(0.35)], [hip + 0.17 * loose, hip + 0.15 * loose, c + 0.14 * loose]
    else:
        xs, ws = [zw - 0.02, zw + 0.005, zw + 0.035, zw + 0.075], [G(zw), G(zw) + 0.006, G(zw + 0.035) + 0.055 * loose, G(zw + 0.075) + 0.12 * loose]     # the folds open out of the band
    g.widths('torso', xs + [fit.chest_z - 0.06, fit.chest_z + 0.03, fit.chest_z + 0.12, b.neck_z], np.array(ws + [c + 0.15 * loose, c + 0.13 * loose, G(fit.chest_z + 0.12) + 0.06, G(b.neck_z)]),
             (1 - arm) * (1 - 0.85 * F.smoothstep(0.35, 0.8, top_of)))
    g.around[neckish] = 1.02
    u = float(fit.girth('arm', 0.5))
    e = min(sleeve, 1.95)
    cuff = float(fit.girth('arm', e))
    if sleeve > 1.8:
        g.widths('arm', [0.0, 0.35, 1.0, wrist - 0.12, wrist - 0.01, wrist + 0.01, e], np.array([u + 0.13, u + 0.12, u + 0.10, cuff + 0.12, cuff + 0.10, cuff + 0.030, cuff + 0.030]) + (loose - 1) * np.array([.1, .1, .1, .1, .1, 0, 0]), arm)
        g.gather = arm * F.smoothstep(wrist - 0.45, wrist - 0.05, a['arm']) * (a['arm'] < wrist + 0.01)
    else:
        g.widths('arm', [0.0, 0.35, 1.0, e - 0.25, e], np.array([u + 0.13, u + 0.12, u + 0.10, cuff + 0.11, cuff + 0.022]) + (loose - 1) * 0.1, arm)
    g.along = 1 + (0.055 if sleeve > 1.8 else 0.015) * arm * ~st + (0.012 if tail is None else 0) * (1 - arm) * F.smoothstep(fit.chest_z, zw, z) * ~st
    trunk = a['arms'] < 0.5
    if tail is not None:
        g.stiff[(p.flags['hem'] > 0.99) | (p.flags['slit_side'] > 0.99)] = 2.0
    else:                                                                         # drawn into the band: tight inside it, free to stand off further up
        g.pin[(p.flags['hem'] > 0.99) | ((z < zw - 0.014) & trunk)] = 1
        up = np.maximum(z - (zw - 0.006), 0)
        near = trunk & (up < 0.10)
        g.cinch[near] = 0.0045 + 1.3 * up[near]
        g.gather = np.maximum(g.gather, (1 - arm) * F.smoothstep(0.20, 0.02, up))
        g.plan = [(1, [scaled(INFLATE, 0.4), dict(FALL, sway=10.0)]), (2, [scaled(INFLATE, 0.12), dict(FALL, sway=7.0, self_r=0.0045)]), PLAN[2]]
    g.pin[(p.flags['neck'] > 0.99) & ~st] = 1
    if over is not None:                                                          # below a waistcoat there is no room for folds, so none are cut
        zone = np.where(st, -1.0, over(p, L))
        under(g, zone)
        k = F.smoothstep(-0.035, 0.010, zone) * (1 - arm)
        g.around = g.around * (1 - k) + np.minimum(g.around, 1.035) * k
        g.along = g.along * (1 - k) + 1.0 * k
        g.gather = g.gather * (1 - k)
        g.plan = None
    g.stiff[neckish] = 9.0
    g.shape[neckish] = 0.9
    if sleeve > 1.8:
        band = (a['arm'] > wrist - 0.02) & (a['arms'] > 0.5)
        g.cinch[band] = 0.004
        g.stiff[band] = 5.0
    else:                                                                        # rolled up: the roll grips the forearm, the sleeve bags above it
        p.a['lift'] = np.zeros(len(p.v))
        p.a['lift'][p.flags['cuff'] > 0.99] = 0.0025
        g.pin[p.flags['cuff'] > 0.99] = 1
    return g


def vest(fit, fabric='wool', vee=0.13, hem=0.14, fit_ease=1.0, belt=None, top=3):
    """A waistcoat: close at the waist, V-necked, two points below the last button. Buttoned: the front is one cloth, its edge a seam."""
    b, L = fit.b, Lines(fit)
    p = fit.piece()
    zh = fit.z(hem)
    p.a['cut'] = p.v.copy()                                                       # no sleeves: cut on the body as it stands
    p.cut(L.armhole(p, 0.030, 0.030), 'armhole')
    y = np.abs(p.v[:, 1])
    front = F.smoothstep(-0.02, 0.05, p.v[:, 0])
    p.cut(p.v[:, 2] - (zh - front * 0.045 * np.interp(y, [0, 0.045, 0.14], [0.75, 1.0, 0.0])), 'hem')
    p.cut(L.neck(p, 0.005, 0.048), 'neck')
    p.cut(L.vee(p, vee, 0.066, 1.0), 'vee')
    front = p.v[:, 0] > 0
    p.cut(np.where(front, np.abs(p.v[:, 1]) - 0.020 * np.clip((zh + 0.022 - p.v[:, 2]) / 0.05, -1, 1), 1.0), 'point')
    p.cut(np.where(np.ones(len(p.v), bool), p.v[:, 0] - 0.004, 0), 'seam_side', both=True)
    p.cut(p.v[:, 1], 'seam_front', both=True)                                     # the overlap in front, a plain seam down the back
    back = p.v[:, 0] < 0.004 + 1e-6
    p.flags['seam_back'] = p.flags['seam_front'] * back
    p.flags['seam_front'] = p.flags['seam_front'] * ~back
    cx = np.array([p.v[list(f), 0].mean() for f in p.faces])
    cy = np.array([p.v[list(f), 1].mean() for f in p.faces])
    p.label = (cx < 0.004) * 2 + (cy < 0)
    g = Garment(fit, p, fabric, 'vest')
    z = p.v[:, 2]
    up = np.clip(p.normals()[:, 2], 0, 1)
    zb = fit.z(0.25)
    g.widths('torso', [zh - 0.05, zh, zb, zb + 0.05, fit.chest_z, fit.chest_z + 0.12, b.neck_z],
             np.array([fit.girth('torso', zh - 0.05) + 0.070, fit.girth('torso', zh) + 0.070, fit.girth('torso', zb) + 0.070, fit.girth('torso', zb + 0.05) + 0.080, fit.chest + 0.085, fit.girth('torso', fit.chest_z + 0.12) + 0.05,
                       fit.girth('torso', b.neck_z)]) * fit_ease, 1 - 0.8 * F.smoothstep(0.35, 0.8, up))
    g.along = 1 + 0.012 * F.smoothstep(fit.chest_z, zb, z)
    g.shape[:] = 0.5
    edge = np.maximum.reduce([p.flags[k] for k in ('armhole', 'hem', 'neck', 'vee', 'point')])
    g.stiff = 1 + 2 * edge
    g.cinch[p.flags['armhole'] > 0.99] = 0.0045
    g.cinch[(p.flags['vee'] > 0.99) | (p.flags['neck'] > 0.99)] = 0.006
    g.pin[(p.flags['neck'] > 0.99) & (p.v[:, 0] < 0.5 * (L.xf + L.xb))] = 1        # cut to the neck, it does not slide down the back
    if belt is not None:
        g.cinch = np.minimum(g.cinch, np.where(np.abs(z - fit.z(belt)) < 0.075, 0.0032 + 0.35 * np.clip(np.abs(z - fit.z(belt)) - 0.030, 0, 1), np.inf))
    return g


def trousers(fit, end=1.9, fabric='canvas', waist=0.3, loose=1.0, tucked=None, below=None, top=3):
    """Trousers or breeches: a high waistband, room in the seat, legs to end (limb parameter). tucked: they disappear in boots from there on."""
    b, L = fit.b, Lines(fit)
    p = fit.piece()
    p.cut(np.where(p.a['arms'] > 0.3, -1.0, fit.z(waist) - p.v[:, 2]), 'waist')
    p.cut(np.where(p.a['legs'] > 0.5, end - p.a['leg'], 1.0), 'hem')
    p.cut(L.leg_side(p), 'seam_side', both=True)
    p.cut(np.where(p.a['legs'] > 0.98, np.sign(p.a['g'][:, 1]) * 1.0, p.v[:, 1]), 'seam_mid', both=True)
    mid = p.flags['seam_mid'] > 0.99
    crotch = p.v[mid, 2].min()
    p.flags['seam_front'] = (mid & (p.v[:, 0] > 0.02) & (p.v[:, 2] > crotch + 0.055)) * 1.0     # the fly
    p.cut(p.v[:, 2] - (fit.z(waist) - 0.040), 'seam_band', both=True)
    cx = L.leg_side(p)
    fx = np.array([cx[list(f)].mean() for f in p.faces])
    cy = np.array([p.v[list(f), 1].mean() for f in p.faces])
    cz = np.array([p.v[list(f), 2].mean() for f in p.faces])
    p.label = np.where(cz > fit.z(waist) - 0.040, 4, (fx < 0) * 2 + (cy < 0))
    inside = p.v[:, 2] > fit.z(waist) - 0.040 + 1e-5                               # the waistband: one strip all round, open at the fly
    p.flags['seam_side'][inside] = 0.0
    p.flags['seam_mid'][inside & (p.v[:, 0] < 0)] = 0.0
    g = Garment(fit, p, fabric, 'trousers')
    a, z = p.a, p.v[:, 2]
    zt = fit.z(waist)
    leg = F.smoothstep(0.75, 1.0, a['legs'])
    hip = fit.b.hip_z
    G = lambda q: float(fit.girth('torso', q))
    g.widths('torso', [hip - 0.12, hip - 0.04, hip + 0.03, zt - 0.05, zt - 0.03, zt], np.array([G(hip - 0.1) + 0.09, G(hip - 0.04) + 0.09, G(hip + 0.03) + 0.085, G(zt - 0.05) + 0.06, G(zt - 0.03) + 0.045, G(zt) + 0.03]) + (loose - 1) * 0.1, 1 - leg)
    H_ = lambda q: float(fit.girth('leg', q))
    g.widths('leg', [0.0, 0.3, 0.7, 1.0, 1.3, 1.6, 1.9, 2.1], np.array([H_(0.25) + 0.08, H_(0.3) + 0.085, H_(0.7) + 0.09, H_(1.0) + 0.105, H_(1.3) + 0.085, H_(1.6) + 0.085, H_(1.9) + 0.115, H_(1.9) + 0.115]) + (loose - 1) * 0.12, leg)
    g.along = 1 + 0.075 * leg + 0.035 * (1 - leg)
    band = (z > zt - 0.034) & (a['legs'] < 0.9)
    g.pin[band] = 1
    g.stiff[band] = 3.0
    if below is not None:                                                         # a waistcoat or coat hangs over the top
        under(g, z - below, 0.005)
    if tucked is not None:
        t = a['leg'] - tucked                                                     # drawn in towards the top of the boot, tight inside it
        g.cinch = np.where((t > -0.22) & (a['legs'] > 0.5), 0.0045 + 0.20 * np.clip(-0.03 - t, 0, 1), g.cinch)
        g.along = g.along + 0.05 * leg * F.smoothstep(0.75, 1.15, a['leg'])
    elif end < 1.4:                                                                # breeches: gathered into a band below the knee
        k = (a['leg'] > end - 0.10) & (a['legs'] > 0.5)
        g.cinch[k] = 0.003
        g.stiff[k] = 4.0
    return g


PLAN = [(1, [INFLATE, dict(FALL, sway=14.0)]), (2, [scaled(INFLATE, 0.35), dict(FALL, sway=9.0, self_r=0.0045)]), (3, [dict(seconds=0.5, drag=3.0, self_r=0.0028), SET])]


def belt(fit, at=0.25, height=0.045, fabric='leather', slack=0.0):
    """A band around the waist, over everything worn so far. at: torso fraction."""
    p = fit.piece()
    z = fit.z(at)
    p.cut(np.where(p.a['arms'] > 0.3, -1.0, p.v[:, 2] - (z - height / 2)), 'hem')
    p.cut(z + height / 2 - p.v[:, 2], 'top')
    p.cut(np.where(p.v[:, 0] < 0, p.v[:, 1], 1.0), 'seam_back', both=True)
    p.label[:] = 0
    ang = np.arctan2(p.v[:, 1], p.v[:, 0] - p.v[:, 0].mean())
    r = np.linalg.norm(p.v[:, :2] - [p.v[:, 0].mean(), 0], axis=1) + p.a['cover'] + 0.0022
    k = np.exp(-0.5 * ((np.angle(np.exp(1j * (ang[:, None] - ang[None]))) / 0.16) ** 2))
    r1 = (k * r).sum(1) / k.sum(1)
    k = np.exp(-0.5 * ((np.angle(np.exp(1j * (ang[:, None] - ang[None]))) / 0.10) ** 2))
    r1 = r1 + np.maximum((k * np.maximum(r - r1, 0)).max(1), 0)                    # nowhere inside what it lies on
    c = p.v[:, 0].mean()
    p.v = np.stack([c + r1 * np.cos(ang), r1 * np.sin(ang), p.v[:, 2]], 1)
    p.a['cut'], p.a['cover'] = p.v.copy(), np.zeros(len(p.v))
    g = Garment(fit, p, fabric, 'belt')
    g.start = p.v.copy()
    g.shape[:], g.stiff[:], g.cinch[:] = 0.95, 12.0, 0.004
    g.at_z, g.plan = z, [(3, [])]
    return g


# ------------------------------------------------------------------ footwear

class Foot:
    """The ground a boot stands on: a sole with a heel under the foot. The foot inside gives way to it (nobody sees it)."""

    def __init__(self, fit, heel=0.024, ball=0.010, sole=0.007):
        self.f, self.heel, self.ball, self.sole = fit, heel, ball, sole
        b = fit.b
        self.back, self.dir, self.len = [], [], []
        for k in (0, 1):
            m = (fit.guide.a['foot'] > 0.5) & ((fit.guide.v[:, 1] > 0) == (k == 0)) & (fit.guide.v[:, 2] < 0.08)
            q = fit.guide.v[m, :2]
            d = unit(b.toetip[k][:2] - b.ankle[k][:2])
            s = q @ d
            self.dir.append(d)
            self.back.append(q[s.argmin()] @ d)
            self.len.append(s.max() - s.min())

    def along(self, p):
        """0 at the heel, 1 at the tip of the toes."""
        k = (p[:, 1] < 0).astype(int)
        d, b0, ln = np.array(self.dir)[k], np.array(self.back)[k], np.array(self.len)[k]
        return ((p[:, :2] * d).sum(1) - b0) / ln

    def top(self, s):
        """Height of the upper side of the sole."""
        return np.interp(s, [-0.1, 0.24, 0.52, 0.80, 0.92, 1.05, 1.2], [self.heel, self.heel, self.ball + 0.002, self.ball, self.ball + 0.002, self.ball + 0.010, self.ball + 0.016])

    def warp(self, p, reach=0.10):
        h = self.top(self.along(p))
        z = p[:, 2]
        q = p.copy()
        q[:, 2] = np.where(z < reach, h + np.maximum(z, 0) * (1 - h / reach), z)
        return q


def boots(fit, high=1.35, fabric='sole leather', loose=1.0, toe=0.012, top=3):
    """Boots or shoes: from a shoe below the ankle (high > 1.9) to a shaft to the knee. The sole is built by sole()."""
    b = fit.b
    foot = Foot(fit)
    p = fit.piece()
    p.cut(np.where(p.a['legs'] + p.a['foot'] > 0.4, p.a['leg'] - high, -1.0), 'top')
    p.a['cut'] = p.v.copy()
    a = p.a
    s = foot.along(p.v)
    low = a['foot'] > 0.35
    k = (p.v[:, 1] < 0).astype(int)
    d = np.concatenate([np.array(foot.dir)[k], np.zeros((len(p.v), 1))], 1)
    # a last: no toes, room in front of them, a rounded cap
    E, _, _ = p.edges()
    n = len(p.v)
    A = sp.csr_matrix((np.ones(2 * len(E)), (np.concatenate([E[:, 0], E[:, 1]]), np.concatenate([E[:, 1], E[:, 0]]))), (n, n))
    A = (sp.diags(1 / np.asarray(A.sum(1)).ravel()) @ A).tocsr()
    w = (F.smoothstep(0.50, 0.70, s) * low)[:, None]
    v = p.v.copy()
    for i in range(14):
        v = v + (A @ v - v) * w * 0.5
        if i % 2:
            v = v - (A @ v - v) * w * 0.42
    nrm = C.vertex_normals(v, p.tri())
    v = v + d * (toe * F.smoothstep(0.45, 0.95, s) * low)[:, None] + nrm * (0.0035 * low)[:, None]
    v[:, 2] += 0.004 * F.smoothstep(0.62, 0.9, s) * low * (v[:, 2] > 0.02)
    p.v = foot.warp(v)
    p.a['cut'] = p.v.copy()
    p.a['lift'] = a['cover'] * F.smoothstep(2.0, 1.75, a['leg']) * (~low)
    p.cut(np.where(low, foot.along(p.v) - 0.30, -1.0) if False else np.where(p.v[:, 0] > -9, L_back(p, b), 1.0), 'seam_back', both=True)
    p.label = (np.array([p.v[list(f), 1].mean() for f in p.faces]) < 0) * 1
    g = Garment(fit, p, fabric, 'boots')
    a = p.a
    low = F.smoothstep(0.25, 0.6, a['foot'])
    shaft = 1 - low
    Hl = lambda q: float(fit.girth('leg', q))
    g.widths('leg', [1.0, 1.3, 1.6, 1.8, 1.95, 2.1], np.array([Hl(1.0) + 0.045, Hl(1.3) + 0.045, Hl(1.6) + 0.055, Hl(1.8) + 0.075, Hl(1.95) + 0.075, Hl(1.95) + 0.075]) + (loose - 1) * 0.08, shaft)
    g.around = g.around * (1 + 0.02 * low)
    g.along = 1 + 0.07 * F.smoothstep(1.55, 1.8, a['leg']) * F.smoothstep(2.3, 2.02, a['leg']) * (1 - 0.6 * low)
    s = foot.along(p.v)
    g.stiff = 1 + 5 * F.smoothstep(0.62, 0.80, s) * low + 5 * F.smoothstep(0.30, 0.15, s) * low + 1.5 * (p.flags['top'] > 0.99)
    g.shape = 0.75 * shaft + 0.95 * low
    g.cinch[(shaft > 0.9)] = 0.026
    q = p.v[:, 2] < foot.top(s) + 0.004
    g.fixed = (low > 0.6) & (q | (s > 0.62) | ((s < 0.24) & (p.v[:, 2] < 0.075)))
    g.pin[q & (low > 0.5)] = 1                                                       # the welt: held by the sole
    # the ground it is dropped on: legs with this foot
    G = fit.guide
    m = (G.a['leg'] > 0.8) & (G.a['legs'] + G.a['foot'] > 0.5)
    used, t = np.unique(K.triangulate([f for f in G.faces if all(m[i] for i in f)]), return_inverse=True)
    y = foot.warp(G.v[used])
    inner = y - C.vertex_normals(y, t.reshape(-1, 3)) * (0.003 * G.a['foot'][used])[:, None]
    g.field = C.Field(inner, t.reshape(-1, 3), 0.003, lo=np.r_[inner.min(0) - 0.06], hi=np.r_[inner.max(0) + 0.06])
    g.start = p.v + p.normals() * (p.a['lift'] + 0.002)[:, None]
    g.foot = foot
    return g


def L_back(p, b):
    """Zero along the back seam and the front line of the leg: a boot is closed behind."""
    k = (p.v[:, 1] < 0).astype(int)
    a, c = np.array([b.knee[0], b.knee[1]])[k], np.array([b.ankle[0], b.ankle[1]])[k]
    t = np.clip((p.v[:, 2] - c[:, 2]) / (a[:, 2] - c[:, 2]), 0, 1.5)
    y = c[:, 1] + (a[:, 1] - c[:, 1]) * t
    heel = p.v[:, 0] < c[:, 0] + (a[:, 0] - c[:, 0]) * t
    return np.where(heel, p.v[:, 1] - y, np.sign(p.v[:, 1] - y + 1e-9))


def on_line(g, name):
    """Which vertices of the first level lie on a cut: the old ones that did, and the middles of edges running along it. (Reading the flag through the
    subdivision's weights only works on borders; inside the cloth they mix in both sides.)"""
    L, f = g.levels[0], g.p.flags.get(name)
    out = np.zeros(L['S'].shape[0], bool)
    if f is not None:
        f = f > 0.99
        out[:len(f)] = f
        out[len(f):len(f) + len(L['U'])] = f[L['U']].all(1)
    return out


def tuck(garments, body_field, gap=0.0006, log=True):
    """What lies below stays below: every garment is pressed under those put on after it (list in the order of dressing)."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    for j in range(len(garments) - 2, -1, -1):
        g = garments[j]
        x = g.x
        for o in garments[j + 1:]:
            lo, hi = o.x.min(0) - 0.02, o.x.max(0) + 0.02
            near = np.nonzero(((x > lo) & (x < hi)).all(1))[0]
            if not len(near):
                continue
            t = BVHTree.FromPolygons(o.x.tolist(), o.tri.tolist())
            nv = C.vertex_normals(o.x, o.tri)
            nv *= np.where((nv * body_field.at(o.x)[1]).sum(1, keepdims=True) < -0.2, -1, 1)   # cloth folded back shows its other side
            need = gap + 0.5 * (C.FABRICS[g.fabric]['thick'] + C.FABRICS[o.fabric]['thick'])
            move = np.zeros((len(x), 3))
            for i in near:
                p = Vector(x[i])
                h, n, k, d = t.find_nearest(p, 0.022 if o.fabric not in ('leather', 'sole leather') else 0.045)
                if h is None:
                    continue
                m = nv[o.tri[k]].sum(0)
                m = m / max(np.linalg.norm(m), 1e-9)
                e = x[i] - np.array(h)
                s = e @ m
                if s > -need and np.linalg.norm(e - s * m) < 0.35 * abs(s) + 0.0012:
                    move[i] = -m * (s + need)
            if o.parent is g:
                move[o.tied[o.tied >= 0]] = 0
            hit = np.abs(move).max(1) > 0
            if not hit.any():
                continue
            A = _neighbours(g)
            for _ in range(9):                                                # the dent runs out softly beside the edge
                move = np.where(hit[:, None], move, (A @ move) * 0.96)
            y = x + move
            d, q = body_field.at(y)
            y += q * np.maximum(0.0008 - d, 0)[:, None]
            g.x = x = y
            if log:
                print(f'  tuck {g.name} under {o.name}: {hit.sum()} vertices, up to {np.linalg.norm(move, axis=1).max() * 1000:.1f} mm')


def _neighbours(g, border=False):
    """Average over the neighbours as a matrix. border: open edges listen only to their own kind, so smoothing does not shrink a garment."""
    n = len(g.x)
    e = np.sort(np.concatenate([g.q[:, [0, 1]], g.q[:, [1, 2]], g.q[:, [2, 3]], g.q[:, [3, 0]]]), 1)
    if border:
        e, c = np.unique(e, axis=0, return_counts=True)
        on = np.zeros(n, bool)
        on[e[c == 1].ravel()] = True
        i, j = np.concatenate([e[:, 0], e[:, 1]]), np.concatenate([e[:, 1], e[:, 0]])
        k = ~on[i] | np.concatenate([c == 1, c == 1])
        i, j = i[k], j[k]
    else:
        i, j = np.concatenate([e[:, 0], e[:, 1]]), np.concatenate([e[:, 1], e[:, 0]])
    A = sp.csr_matrix((np.ones(len(i)), (i, j)), (n, n))
    return sp.diags(1 / np.maximum(np.asarray(A.sum(1)).ravel(), 1)) @ A


STRIP_PLAN = [(1, [dict(seconds=0.25, drag=6.0)]), (2, [dict(seconds=0.3, drag=4.0)]), (3, [dict(seconds=0.35, drag=5.0, self_r=0.0025)])]
# leather this thick carries its own weight, which the finest level cannot feel (its threads are too short to pass a load on in time): no weight there
BOOT_PLAN = [(1, [scaled(INFLATE, 0.5), dict(FALL, seconds=0.6, sway=3.0)]), (2, [dict(FALL, seconds=0.5, sway=3.0, gravity=0.4)]), (3, [dict(seconds=0.3, drag=5.0, gravity=0.0, self_r=0.0028)])]

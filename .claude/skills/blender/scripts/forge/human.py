"""People, part 1: the body. MakeHuman's CC0 base mesh, morph targets, rig and system assets, brought into Blender as arrays and meshes.

The body is the one the native art kit builds (Tools/o3de/Ops/ArtKitHumanBody.cpp): same macro targets, same skeleton of 163 bones with
identity rest rotations, so every motion clip and face morph of the game drives what is built here. What the forge adds on top lives in
skin.py (face and skin), groom.py (hair) and tailor.py (clothes); cast.py puts people together.

Frame: Blender's, which is the game's world frame: metres, X forward (the person faces +X), Y left, Z up. MakeHuman's own frame is
decimetres, Y up, facing +Z, left +X; world = (z, x, y) / 10.

Sources, both CC0 1.0:
- ContentSource/ThirdParty/MakeHuman: base mesh, rig, weights and the targets the native kit uses;
- the forge cache (sources.py fetches and verifies it): MakeHuman's system assets (skins, eyes, teeth, lashes) and the full target set.
"""
import gzip
import functools
import json
import math
import os

import bpy
import numpy as np

import forge as F
import sources

MH = os.path.join(F.ROOT, 'ContentSource', 'ThirdParty', 'MakeHuman')
RACES = ('african', 'asian', 'caucasian')
UNITS = ('eye-left-closure', 'eye-left-opened-up', 'eye-left-slit', 'eye-right-closure', 'eye-right-opened-up', 'eye-right-slit',
         'eyebrows-left-down', 'eyebrows-left-extern-up', 'eyebrows-left-inner-up', 'eyebrows-left-up', 'eyebrows-right-down',
         'eyebrows-right-extern-up', 'eyebrows-right-inner-up', 'eyebrows-right-up', 'mouth-compression', 'mouth-corner-puller',
         'mouth-depression-retraction', 'mouth-depression', 'mouth-elevation', 'mouth-eversion', 'mouth-open', 'mouth-parling',
         'mouth-part-later', 'mouth-protusion', 'mouth-pursing', 'mouth-retraction', 'mouth-upward-retraction', 'neck-platysma',
         'nose-compression', 'nose-depression', 'nose-left-dilatation', 'nose-left-elevation', 'nose-right-dilatation', 'nose-right-elevation')


def world(p):
    """MakeHuman (dm, Y up, facing +Z) to the world frame (m, Z up, facing +X)."""
    p = np.asarray(p, float)
    return np.stack([p[..., 2], p[..., 0], p[..., 1]], -1) * 0.1


# ------------------------------------------------------------------ source data

class Base:
    """The hm08 base mesh, its groups, the default rig and its weights."""

    def __init__(self):
        v, t, faces, groups = [], [], [], {}
        g = ''
        for line in open(os.path.join(MH, '3dobjs', 'base.obj')):
            c = line.split()
            if not c:
                continue
            if c[0] == 'v':
                v.append([float(x) for x in c[1:4]])
            elif c[0] == 'vt':
                t.append([float(x) for x in c[1:3]])
            elif c[0] == 'g':
                g = c[1]
            elif c[0] == 'f':
                ids = [tuple(int(i) - 1 for i in k.split('/')[:2]) for k in c[1:]]
                groups.setdefault(g, []).append(len(faces))
                faces.append(ids)
        self.v = np.array(v)                    # MakeHuman frame, decimetres
        self.uv = np.array(t)
        self.faces = faces
        self.groups = groups
        rig = json.load(open(os.path.join(MH, 'rigs', 'default.mhskel')))
        wts = json.load(open(os.path.join(MH, 'rigs', 'default_weights.mhw')))['weights']
        self.joints = {k: np.array(i, int) for k, i in rig['joints'].items()}
        names, pending = [], list(rig['bones'])
        while pending:                          # parents before children, otherwise document order (as the native kit)
            later = []
            for n in pending:
                p = rig['bones'][n].get('parent')
                (names if not p or p in names else later).append(n)
            if len(later) == len(pending):
                raise SystemExit('human: the rig has a bone without its parent')
            pending = later
        self.bones = names
        self.index = {n: i for i, n in enumerate(names)}
        self.parent = np.array([self.index.get(rig['bones'][n].get('parent') or '', -1) for n in names])
        self.head_joint = [rig['bones'][n]['head'] for n in names]
        self.tail_joint = [rig['bones'][n]['tail'] for n in names]
        w = np.zeros((len(self.v), len(names)), np.float32)
        for n, pairs in wts.items():
            if n in self.index and pairs:
                a = np.array(pairs, float)
                w[a[:, 0].astype(int), self.index[n]] += a[:, 1]
        s = w.sum(1)
        w[s <= 0, self.index['root']] = 1.0
        self.w = w / np.maximum(w.sum(1, keepdims=True), 1e-9)

    def verts_of(self, group):
        return np.array(sorted({i for f in self.groups[group] for i, _ in self.faces[f]}))


_BASE = None
_TARGETS = {}


def base():
    global _BASE
    if _BASE is None:
        _BASE = Base()
    return _BASE


def target(name):
    """(indices, offsets) of a MakeHuman morph target: from the repository when it is there, else from the forge cache's full set."""
    if name not in _TARGETS:
        p = os.path.join(MH, 'targets', name + '.target')
        if os.path.exists(p):
            text = open(p).read()
        else:
            z = os.path.join(sources.ensure('mpfb2_targets'), name + '.target.gz')
            if not os.path.exists(z):
                raise SystemExit(f'human: no MakeHuman target {name}')
            text = gzip.open(z, 'rt').read()
        rows = [r.split() for r in text.splitlines() if r and not r.startswith('#')]
        a = np.array([[float(x) for x in r[:4]] for r in rows if len(r) >= 4])
        _TARGETS[name] = (a[:, 0].astype(int), a[:, 1:4])
    return _TARGETS[name]


def _tri(v):
    v = min(1.0, max(0.0, v))
    lo, hi = max(0.0, 1.0 - 2.0 * v), max(0.0, 2.0 * v - 1.0)
    return lo, 1.0 - lo - hi, hi


REGIONS = {'neck': ('neck',), 'torso': ('root', 'spine', 'breast', 'clavicle', 'pelvis'), 'arm': ('shoulder', 'upperarm', 'lowerarm'),
           'hand': ('wrist', 'metacarpal', 'finger'), 'leg': ('upperleg', 'lowerleg'), 'foot': ('foot', 'toe')}


def region_of(bone):
    for r, starts in REGIONS.items():
        if bone.startswith(starts):
            return r
    return 'head'


# ------------------------------------------------------------------ a body

class Body:
    """A person's body in rest pose: every base mesh vertex in the world frame, the skeleton, regions and landmarks.

    spec keys (defaults in SPEC): male, age, muscle, weight, proportions, breast, african, asian, caucasian, height (m), detail
    {target: weight}, expression {unit: weight}, asymmetry (0..1, how far the two halves of the face differ)."""

    SPEC = dict(male=1.0, age=30.0, muscle=0.5, weight=0.5, proportions=0.8, breast=0.5, african=0.0, asian=0.0, caucasian=1.0,
                height=1.75, detail={}, expression={}, asymmetry=0.35, seed=1)

    def __init__(self, **spec):
        if set(spec) - set(self.SPEC):
            raise SystemExit(f'human: a body has no {sorted(set(spec) - set(self.SPEC))}; it knows {sorted(self.SPEC)}')
        self.spec = s = dict(self.SPEC, **spec)
        B = base()
        male = s['male']
        old = min(1.0, max(0.0, (s['age'] - 25.0) / 65.0))
        race = np.array([s['african'], s['asian'], s['caucasian']], float)
        self.race = race = race / race.sum()
        mus, wei = _tri(s['muscle']), _tri(s['weight'])
        MN, WN = ('minmuscle', 'averagemuscle', 'maxmuscle'), ('minweight', 'averageweight', 'maxweight')
        T = []
        for gw, gender in ((1.0 - male, 'female'), (male, 'male')):
            for aw, age in ((1.0 - old, 'young'), (old, 'old')):
                k = gw * aw
                if k <= 0:
                    continue
                T += [(f'macrodetails/{RACES[r]}-{gender}-{age}', race[r] * k) for r in range(3) if race[r] > 0]
                T += [(f'macrodetails/universal-{gender}-{age}-{MN[m]}-{WN[w]}', k * mus[m] * wei[w])
                      for m in range(3) for w in range(3) if mus[m] * wei[w] > 0 and not (m == 1 and w == 1)]
                ideal = min(1.0, max(0.0, (s['proportions'] - 0.5) * 2.0))
                if ideal > 0:
                    T.append((f'macrodetails/proportions/{gender}-{age}-averagemuscle-averageweight-idealproportions', k * ideal))
                cup = (s['breast'] - 0.5) * 2.0
                if gender == 'female' and cup:
                    T.append((f'breast/female-{age}-averagemuscle-averageweight-{"maxcup" if cup > 0 else "mincup"}-averagefirmness', k * abs(cup)))
        T += list(s['detail'].items())
        v = B.v.copy()
        for n, w in T:
            i, d = target(n)
            v[i] += d * w
        self.is_body = np.zeros(len(v), bool)
        self.is_body[B.verts_of('body')] = True
        lo, hi = v[self.is_body, 1].min(), v[self.is_body, 1].max()
        self.scale = k = s['height'] * 10.0 / (hi - lo)
        v = np.stack([v[:, 0], v[:, 1] - lo, v[:, 2]], 1) * k
        self.mh = v                                                   # MakeHuman frame, decimetres (the proxies are fitted in it)
        jp = lambda n: v[B.joints[n]].mean(0)
        self.head = world([jp(n) for n in B.head_joint])
        self.tail = world([jp(n) for n in B.tail_joint])
        if s['expression']:
            self.mh = v = v + self.expression_mh(s['expression'])
        if s['asymmetry'] > 0:
            self.mh = v = v + self._asymmetry(s['asymmetry'], s['seed'])
        self.v = world(v)
        self.w = B.w
        self._regions()
        self._landmarks()

    # -------------------------------------------------- shape
    def expression_mh(self, units):
        """Per vertex offset (MakeHuman frame, dm) of weighted expression units, blended over the person's ethnicity."""
        out = np.zeros_like(base().v)
        for u, w in units.items():
            for r in range(3):
                if self.race[r] > 0:
                    i, d = target(f'expression/units/{RACES[r]}/{u}')
                    out[i] += d * w * self.race[r] * self.scale
        return out

    def expression(self, units):
        return world(self.expression_mh(units))

    def _asymmetry(self, amount, seed):
        """No face is a mirror: a slow displacement of the head, different left and right, eased out at the eyes so lids still fit the balls."""
        B = base()
        v = self.mh
        hw = B.w[:, [i for i, n in enumerate(B.bones) if region_of(n) == 'head']].sum(1)
        q = v * 0.9 + np.array([13.1, 7.7, 3.3]) * (seed + 1)
        d = np.stack([F.fbm(q + o, 3) - 0.5 for o in (0.0, 31.7, 77.1)], 1) * np.array([0.11, 0.11, 0.05])
        eyes = np.concatenate([B.verts_of('helper-l-eye'), B.verts_of('helper-r-eye')])
        for c in (v[eyes[eyes < eyes.mean()]].mean(0), v[eyes[eyes >= eyes.mean()]].mean(0)):
            near = np.linalg.norm(v - c, axis=1)
            i = near.argmin()
            hold = F.smoothstep(0.42, 0.2, near)                       # the eye region moves as one with its ball
            d = d * (1 - hold[:, None]) + d[i] * hold[:, None]
        return d * hw[:, None] * amount

    # -------------------------------------------------- anatomy
    def _regions(self):
        B = base()
        kinds = np.array([region_of(n) for n in B.bones])
        self.region = {r: self.w[:, kinds == r].sum(1) for r in ('head', 'neck', 'torso', 'arm', 'hand', 'leg', 'foot')}
        J = lambda n, tail=False: (self.tail if tail else self.head)[B.index[n]]
        self.shoulder, self.elbow, self.wrist, self.fingertip, self.hip, self.knee, self.ankle, self.toetip = \
            [], [], [], [], [], [], [], []
        for x in ('.L', '.R'):
            for lst, n, t in ((self.shoulder, 'upperarm01', 0), (self.elbow, 'lowerarm01', 0), (self.wrist, 'wrist', 0), (self.fingertip, 'finger3-3', 1),
                              (self.hip, 'upperleg01', 0), (self.knee, 'lowerleg01', 0), (self.ankle, 'foot', 0), (self.toetip, 'toe3-3', 1)):
                lst.append(J(n + x, bool(t)))
        self.hip_z = (self.hip[0][2] + self.hip[1][2]) / 2
        self.neck_z = J('neck01')[2]
        self.side = np.where(self.v[:, 1] >= 0, 1, -1)
        self.arm_t = self.chain(self.v, (self.shoulder, self.elbow, self.wrist, self.fingertip))
        self.leg_t = self.chain(self.v, (self.hip, self.knee, self.ankle, self.toetip))
        self.torso_f = (self.v[:, 2] - self.hip_z) / (self.neck_z - self.hip_z)

    def chain(self, p, joints):
        """Parameter of points along a limb of their own side: 0 at the first joint, 1 at the second and so on."""
        out = np.zeros(len(p))
        for s, side in enumerate((1, -1)):
            m = (p[:, 1] >= 0) if side > 0 else (p[:, 1] < 0)
            q = p[m]
            best, par = np.full(len(q), 1e9), np.zeros(len(q))
            for k in range(3):
                a, d = joints[k][s], joints[k + 1][s] - joints[k][s]
                t = np.clip((q - a) @ d / (d @ d), 0, 1)
                e = np.linalg.norm(q - a - t[:, None] * d, axis=1)
                c = e < best
                best[c], par[c] = e[c], k + t[c]
            out[m] = par
        return out

    def _landmarks(self):
        B = base()
        c = lambda g: self.v[B.verts_of(g)].mean(0)
        J = lambda n, tail=False: (self.tail if tail else self.head)[B.index[n]]
        self.eye = [c('helper-l-eye'), c('helper-r-eye')]
        self.eye_mid = (self.eye[0] + self.eye[1]) / 2
        self.mouth = (J('oris01') + J('oris05')) / 2
        self.chin = J('jaw', True)
        b = self.v[self.is_body]
        self.top = b[b[:, 2].argmax()]
        n = b[(b[:, 2] > self.mouth[2]) & (b[:, 2] < self.eye_mid[2]) & (np.abs(b[:, 1] - self.eye_mid[1]) < 0.03)]
        self.nose = n[n[:, 0].argmax()]
        hd = b[(b[:, 2] > self.eye_mid[2] - 0.02)]
        self.crown = np.array([(hd[:, 0].min() + self.nose[0]) / 2 - 0.012, self.eye_mid[1], (self.eye_mid[2] + self.top[2]) / 2 - 0.012])
        self.ear = []
        for s in (1, -1):
            e = b[(b[:, 2] > self.eye_mid[2] - 0.045) & (b[:, 2] < self.eye_mid[2] + 0.015) & (b[:, 0] < self.eye_mid[0])]
            self.ear.append(e[(e[:, 1] * s).argmax()] - np.array([0, 0.012 * s, 0.005]))

    # -------------------------------------------------- meshes
    def mesh(self, name, faces=None, uv=True):
        """The body surface (or a boolean selection of its faces) as a Blender mesh; point attribute 'src' keeps the base mesh index."""
        B = base()
        fs = [B.faces[i] for i in B.groups['body']]
        if faces is not None:
            fs = [f for f, k in zip(fs, faces) if k]
        used = np.array(sorted({i for f in fs for i, _ in f}))
        back = -np.ones(len(self.v), int)
        back[used] = np.arange(len(used))
        ob = F.new_obj(name, self.v[used], [tuple(int(back[i]) for i, _ in f) for f in fs])
        if uv:
            layer = ob.data.uv_layers.new(name='UVMap')
            layer.data.foreach_set('uv', np.array([B.uv[t] for f in fs for _, t in f], np.float32).ravel())
        a = ob.data.attributes.new('src', 'INT', 'POINT')
        a.data.foreach_set('value', used.astype(np.int32))
        for p in ob.data.polygons:
            p.use_smooth = True
        return ob

    def face_mask(self, test):
        """Boolean per body face: test(indices of the face's vertices) for the 'body' group."""
        B = base()
        return np.array([bool(test(np.array([i for i, _ in B.faces[f]]))) for f in B.groups['body']])


def source(ob):
    """The base mesh index of every vertex of a mesh made by Body.mesh."""
    a = np.zeros(len(ob.data.vertices), np.int32)
    ob.data.attributes['src'].data.foreach_get('value', a)
    return a


# ------------------------------------------------------------------ proxies (eyes, teeth, lashes, hair and clothes made for the base mesh)

class Proxy:
    """A .mhclo asset fitted to a body: verts (world, m), faces [(vertex, uv), ...], uv, texture path, and the binding to the base mesh."""

    def __init__(self, body, path):
        self.path = path
        here = os.path.dirname(path)
        obj, mat, scales, rows, on = None, None, {}, [], False
        self.delete = np.zeros(len(body.mh), bool)
        deleting = False
        for line in open(path, encoding='utf8', errors='replace'):
            c = line.split()
            if not c or c[0].startswith('#'):
                continue
            if c[0] == 'obj_file':
                obj = os.path.join(here, line.split(None, 1)[1].strip())
            elif c[0] == 'material':
                mat = os.path.normpath(os.path.join(here, line.split(None, 1)[1].strip()))
            elif c[0] in ('x_scale', 'y_scale', 'z_scale'):
                scales[c[0][0]] = (int(c[1]), int(c[2]), float(c[3]))
            elif c[0] == 'verts':
                on, deleting = True, False
            elif c[0] == 'delete_verts':
                on, deleting = False, True
            elif deleting:
                self._delete(c)
            elif on and (c[0].lstrip('-').isdigit()):
                rows.append([float(x) for x in c])
        n = len(rows)
        self.ref = np.zeros((n, 3), int)
        self.bary = np.zeros((n, 3))
        off = np.zeros((n, 3))
        for i, r in enumerate(rows):
            if len(r) == 1:
                self.ref[i] = int(r[0])
                self.bary[i] = (1.0, 0.0, 0.0)
            else:
                self.ref[i] = [int(x) for x in r[:3]]
                self.bary[i] = r[3:6]
                off[i] = r[6:9] if len(r) >= 9 else 0.0
        v = body.mh
        k = np.array([abs(v[scales[a][0], i] - v[scales[a][1], i]) / scales[a][2] if a in scales else 1.0 for i, a in enumerate('xyz')])
        self.v = world((v[self.ref] * self.bary[..., None]).sum(1) + off * k)
        vt, self.faces = [], []
        for line in open(obj, encoding='utf8', errors='replace'):
            c = line.split()
            if not c:
                continue
            if c[0] == 'vt':
                vt.append([float(x) for x in c[1:3]])
            elif c[0] == 'f':
                self.faces.append([tuple(int(i) - 1 for i in (k.split('/') + ['1'])[:2] if i) for k in c[1:]])
        self.uv = np.array(vt) if vt else np.zeros((1, 2))
        self.texture = None
        if mat and os.path.exists(mat):
            for line in open(mat, encoding='utf8', errors='replace'):
                if line.startswith('diffuseTexture'):
                    self.texture = os.path.normpath(os.path.join(os.path.dirname(mat), line.split(None, 1)[1].strip()))

    def _delete(self, c):
        i = 0
        while i < len(c):
            if i + 2 < len(c) and c[i + 1] == '-':
                self.delete[int(c[i]):int(c[i + 2]) + 1] = True
                i += 3
            else:
                self.delete[int(c[i])] = True
                i += 1

    def weights(self):
        """Bone weights of the proxy's vertices, from the base vertices they hang on."""
        w = (base().w[self.ref] * np.abs(self.bary)[..., None]).sum(1)
        return w / np.maximum(w.sum(1, keepdims=True), 1e-9)

    def follow(self, delta):
        """Offsets of the proxy's vertices when the base mesh moves by delta (world frame)."""
        return (delta[self.ref] * self.bary[..., None]).sum(1)

    def mesh(self, name):
        ob = F.new_obj(name, self.v, [tuple(i for i, _ in f) for f in self.faces])
        layer = ob.data.uv_layers.new(name='UVMap')
        layer.data.foreach_set('uv', np.array([self.uv[t] for f in self.faces for _, t in f], np.float32).ravel())
        for p in ob.data.polygons:
            p.use_smooth = True
        return ob


def system(*parts):
    """A path inside MakeHuman's CC0 system assets in the forge cache."""
    return os.path.join(sources.ensure('makehuman_system_assets'), *parts)


# ------------------------------------------------------------------ poses

def qmul(a, b):
    aw, ax, ay, az = np.moveaxis(a, -1, 0)
    bw, bx, by, bz = np.moveaxis(b, -1, 0)
    return np.stack([aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
                     aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw], -1)


def qmat(q):
    w, x, y, z = np.moveaxis(q / np.linalg.norm(q, axis=-1, keepdims=True), -1, 0)
    return np.stack([np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)], -1),
                     np.stack([2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)], -1),
                     np.stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], -1)], -2)


def axis_angle(axis, deg):
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    h = math.radians(deg) / 2
    return np.array([math.cos(h), *(a * math.sin(h))])


class Pose:
    """Local rotations (world-frame axes, since every rest rotation is the identity) of the skeleton, and the root's travel.

    Pose.clip(path, t) reads a frame of one of the game's motion clips; turn(bone, axis, degrees) adds a rotation by hand."""

    def __init__(self, body):
        self.b = body
        n = len(base().bones)
        self.q = np.tile(np.array([1.0, 0, 0, 0]), (n, 1))
        self.move = np.zeros(3)

    @classmethod
    def clip(cls, body, path, t, ground=True):
        self = cls(body)
        g = json.load(open(path))
        import base64
        uri = g['buffers'][0]['uri']
        raw = base64.b64decode(uri.split(',', 1)[1]) if uri.startswith('data:') else open(os.path.join(os.path.dirname(path), uri), 'rb').read()

        def acc(i):
            a = g['accessors'][i]
            v = g['bufferViews'][a['bufferView']]
            k = {'SCALAR': 1, 'VEC3': 3, 'VEC4': 4}[a['type']]
            return np.frombuffer(raw, np.float32, a['count'] * k, v.get('byteOffset', 0) + a.get('byteOffset', 0)).reshape(a['count'], k)
        an = g['animations'][0]
        for ch in an['channels']:
            name = g['nodes'][ch['target']['node']]['name']
            if name not in base().index:
                continue
            s = an['samplers'][ch['sampler']]
            tt, out = acc(s['input'])[:, 0], acc(s['output'])
            f = np.interp(t, tt, np.arange(len(tt)))
            i0, i1 = int(f), min(int(f) + 1, len(tt) - 1)
            a, b = out[i0], out[i1]
            if ch['target']['path'] == 'rotation':
                if a @ b < 0:
                    b = -b
                q = a + (b - a) * (f - i0)
                # glTF (-z, y, x) of the MakeHuman frame; the world frame is (z, x, y)
                self.q[base().index[name]] = np.array([q[3], -q[0], q[2], q[1]]) / np.linalg.norm(q)
            else:
                m = a + (b - a) * (f - i0)
                self.move = np.array([-m[0], m[2], m[1]]) - body.head[base().index[name]]
        self.ground = ground
        return self

    def turn(self, bone, axis, deg, pre=True):
        i = base().index[bone]
        r = axis_angle(axis, deg)
        self.q[i] = qmul(r, self.q[i]) if pre else qmul(self.q[i], r)
        return self

    def solve(self):
        """World rotation matrices and posed head positions."""
        B = base()
        n = len(B.bones)
        R, H = np.zeros((n, 3, 3)), np.zeros((n, 3))
        L = qmat(self.q)
        for i in range(n):
            p = B.parent[i]
            if p < 0:
                R[i], H[i] = L[i], self.b.head[i] + self.move
            else:
                R[i] = R[p] @ L[i]
                H[i] = H[p] + R[p] @ (self.b.head[i] - self.b.head[p])
        return R, H

    def skin(self, p, w):
        """Linear blend skinning of rest points p (world, m) with bone weights w."""
        R, H = self.solve()
        out = np.zeros_like(p)
        for i in np.nonzero(w.max(0) > 1e-4)[0]:
            m = w[:, i] > 1e-5
            out[m] += w[m, i:i + 1] * ((p[m] - self.b.head[i]) @ R[i].T + H[i])
        return out


MOTIONS = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../../../../Engine/O3DE/DarkArisen/Assets/Art/Characters/Motions'))
OWN_LIFE = ('jaw', 'eye', 'tongue', 'finger', 'toe', 'metacarpal', 'levator', 'orbicularis', 'oris', 'risorius', 'temporalis', 'special', 'head', 'neck02', 'neck03')


@functools.lru_cache(None)
def carried():
    """Per bone the bone that really moves it: itself, or its nearest ancestor that turns in at least one clip of the game's library. The game has four
    bones per vertex; a bone that never turns against its parent must not take one of those places. Face, fingers and toes keep their own (OWN_LIFE)."""
    B = base()
    clips = sorted(f for f in os.listdir(MOTIONS) if f.endswith('.gltf'))
    if len(clips) < 20:
        raise SystemExit(f'human.carried: only {len(clips)} clips in {MOTIONS}; the list of moving bones cannot be worked out')
    turn = np.zeros(len(B.bones))
    for f in clips:
        g = json.load(open(os.path.join(MOTIONS, f)))
        uri = g['buffers'][0]['uri']
        raw = __import__('base64').b64decode(uri.split(',', 1)[1]) if uri.startswith('data:') else open(os.path.join(MOTIONS, uri), 'rb').read()
        for an in g['animations']:
            for ch in an['channels']:
                name = g['nodes'][ch['target']['node']]['name']
                if ch['target']['path'] != 'rotation' or name not in B.index:
                    continue
                a = g['accessors'][an['samplers'][ch['sampler']]['output']]
                v = g['bufferViews'][a['bufferView']]
                q = np.frombuffer(raw, np.float32, a['count'] * 4, v.get('byteOffset', 0) + a.get('byteOffset', 0)).reshape(-1, 4)
                i = B.index[name]
                turn[i] = max(turn[i], 2 * math.degrees(math.asin(min(1.0, float(np.linalg.norm(q[:, :3], axis=1).max())))))
    to = np.arange(len(B.bones))
    for i, n in enumerate(B.bones):                                            # parents come before children
        if B.parent[i] >= 0 and turn[i] < 0.5 and not n.startswith(OWN_LIFE):
            to[i] = to[B.parent[i]]
    print('  bones carried by their parents in all', len(clips), 'clips:', ', '.join(f'{B.bones[i]}>{B.bones[to[i]]}' for i in range(len(to)) if to[i] != i))
    return to


def relax_fingers(pose, curl=0.35):
    """The clips carry no fingers: a loose hand, each finger a little more closed than the last."""
    for s, side in (('.L', 1), ('.R', -1)):
        for f in range(2, 6):
            for k in (1, 2, 3):
                n = f'finger{f}-{k}{s}'
                if n in base().index:
                    b = pose.b
                    i = base().index[n]
                    d = b.tail[i] - b.head[i]
                    palm = np.cross(d, np.array([1.0, 0, 0]))        # fingers bend about the palm's width
                    ax = np.cross(d, np.cross(np.array([0, side * -0.55, -0.84]), d))
                    pose.turn(n, ax if np.linalg.norm(ax) > 1e-9 else palm, (18 + 6 * f) * curl * (1.0 if k == 1 else 1.3))
    return pose

"""Marmor bridge: hard things (weapons, fittings, hardware) as closed solids with exact cuts and real bevels.

Marmor (github.com/AndreaDev3D/Marmor, npm marmor-3d, GPL-3.0-or-later) is a free, headless solid modeller. It is a tool like Blender: nothing of it is kept
in this repository or shipped with the game, and what it writes from our scripts is our own geometry. Its built-in decals, block font and smart materials
are not used, so nothing of its own ends up in an asset. It does solids; cloth, skin and hair stay with cloth.py, skin.py and groom.py.

Get it once, outside the repository (needs node 18 or newer), and say where it is:
  npm pack marmor-3d@0.6.0 && tar -xzf marmor-3d-0.6.0.tgz && export MARMOR=$PWD/package/bin/marmor.mjs

  S = Solids('pistol')                                    # millimetres, right-handed, z up
  S.skin('_stock', sections)                              # a closed solid through numpy sections: free forms drawn here
  S('barrel = cyl(9, 265, axis=x) | cut(cyl(7, 90, axis=x))')
  parts = S.build(preview='pistol.png')                   # {name: Solid}; stops with Marmor's own message if a part is not watertight
"""
import json
import os
import shutil
import struct
import subprocess
import tempfile

import numpy as np

VERSION = '0.6.0'


def binary():
    p = os.environ.get('MARMOR', '')
    if not os.path.isfile(p):
        raise SystemExit(f'marmor: set MARMOR to the path of bin/marmor.mjs (now {p!r}). Get it with: npm pack marmor-3d@{VERSION}, see marmor.py')
    node = shutil.which('node')
    if not node:
        raise SystemExit('marmor: needs node 18 or newer on the PATH')
    cmd = [node, '--max-old-space-size=6000', p]
    if shutil.which('unshare') and subprocess.run(['unshare', '-rn', 'true'], capture_output=True).returncode == 0:
        cmd = ['unshare', '-rn'] + cmd                                          # it needs no network, so it gets none
    v = subprocess.run(cmd + ['version'], capture_output=True, text=True).stdout.split()
    if v[-1:] != [VERSION]:
        raise SystemExit(f'marmor: expected version {VERSION}, found {" ".join(v) or "nothing"}; models are only the same with the same version')
    return cmd


def pts(p):
    """A numpy path as Marmor's list of points."""
    return '[' + ','.join('(' + ','.join(f'{x:.4f}'.rstrip('0').rstrip('.') for x in q) + ')' for q in np.asarray(p, float)) + ']'


def curve(points, per=6, closed=False):
    """A smooth path through points (centripetal Catmull-Rom); a point given with a trailing 'c' as (x, y, 'c') stays a corner."""
    corner = [len(p) > 2 and p[-1] == 'c' for p in points]
    P = np.array([p[:-1] if c else p for p, c in zip(points, corner)], float)
    n = len(P)
    out = []
    for i in range(n if closed else n - 1):
        a, b = P[i], P[(i + 1) % n]
        p0 = P[i - 1] if (closed or i > 0) and not corner[i] else a - (b - a)
        p3 = P[(i + 2) % n] if (closed or i + 2 < n) and not corner[(i + 1) % n] else b + (b - a)
        t = [0.0]
        for u, v in ((p0, a), (a, b), (b, p3)):
            t.append(t[-1] + max(np.linalg.norm(v - u) ** 0.5, 1e-9))
        for s in np.linspace(t[1], t[2], per + 1)[:-1]:
            A1 = p0 + (a - p0) * (s - t[0]) / (t[1] - t[0])
            A2 = a + (b - a) * (s - t[1]) / (t[2] - t[1])
            A3 = b + (p3 - b) * (s - t[2]) / (t[3] - t[2])
            B1 = A1 + (A2 - A1) * (s - t[0]) / (t[2] - t[0])
            B2 = A2 + (A3 - A2) * (s - t[1]) / (t[3] - t[1])
            out.append(B1 + (B2 - B1) * (s - t[1]) / (t[2] - t[1]))
    if not closed:
        out.append(P[-1])
    return np.array(out)


class Solid:
    """One part as Marmor returned it, in metres, in the frame of the script. v, n: per corner group (split where shading breaks); tri; label: material
    name of every triangle ('' where none was given); thick: its mean thickness (twice volume over surface: a plate's own, a wire's radius)."""

    def __init__(self, name, v, n, tri, label, thick=None):
        self.name, self.v, self.n, self.tri, self.label = name, v, n, tri, label
        if thick is None:
            a, b, c = (np.asarray(v, float)[tri[:, i]] for i in range(3))
            x = np.cross(b - a, c - a)
            thick = 2 * abs((a * x).sum() / 6) / max(np.linalg.norm(x, axis=1).sum() / 2, 1e-12)
        self.thick = thick

    def moved(self, R, t=(0, 0, 0)):
        R = np.asarray(R, float)
        if np.linalg.det(R) < 0:
            raise SystemExit(f'marmor: {self.name} would be mirrored by this frame')
        return Solid(self.name, self.v @ R.T + np.asarray(t, float), self.n @ R.T, self.tri, self.label, self.thick)


class Solids:
    def __init__(self, name, unit='mm'):
        self.name, self.unit, self.code = name, unit, []
        self.dir = tempfile.mkdtemp(prefix=f'marmor_{name}_')

    def __call__(self, text):
        self.code.append(text.strip('\n'))
        return self

    def skin(self, name, sections):
        """sections: float[k, n, 3], each a closed loop. The solid through them, with flat ends; wound outwards whichever way the loops run."""
        S = np.asarray(sections, float)
        k, n, _ = S.shape
        f = [(i * n + j, i * n + (j + 1) % n, (i + 1) * n + (j + 1) % n, (i + 1) * n + j) for i in range(k - 1) for j in range(n)]
        f += [tuple(range(n))[::-1], tuple((k - 1) * n + j for j in range(n))]
        return self.mesh(name, S.reshape(-1, 3), f)

    def ring(self, name, grid):
        """A solid whose surface closes both ways, like a tyre: grid float[k, n, 3], loops of n points, the last loop joined to the first. For shells with a
        hole through them (a guard round its blade) and anything bent into a ring."""
        G = np.asarray(grid, float)
        k, n, _ = G.shape
        return self.mesh(name, G.reshape(-1, 3), [(i * n + j, i * n + (j + 1) % n, (i + 1) % k * n + (j + 1) % n, (i + 1) % k * n + j) for i in range(k) for j in range(n)])

    def mesh(self, name, v, faces):
        v = np.asarray(v, float)
        vol = sum(np.dot(v[f[0]], np.cross(v[f[i]], v[f[i + 1]])) for f in faces for i in range(1, len(f) - 1)) / 6
        if abs(vol) < 1e-9:
            raise SystemExit(f'marmor: {name} encloses nothing')
        with open(os.path.join(self.dir, name + '.obj'), 'w') as o:
            o.writelines('v %.6f %.6f %.6f\n' % tuple(p) for p in v)
            o.writelines('f ' + ' '.join(str(i + 1) for i in (f if vol > 0 else f[::-1])) + '\n' for f in faces)
        return self(f'{name} = load("{name}.obj")')

    def build(self, preview=None, view='iso', size=900, keep=None):
        script = os.path.join(self.dir, self.name + '.marmor')
        open(script, 'w').write(f'units("{self.unit}")\n' + '\n'.join(self.code) + '\n')
        cmd = binary() + ['eval', '--scene', '--strict', '--json', '--out', self.name + '.glb', script]
        if preview:
            cmd[-1:-1] = ['--render', os.path.abspath(preview), '--view', view, '--size', str(size)]
        r = subprocess.run(cmd, cwd=self.dir, capture_output=True, text=True)
        try:
            rep = json.loads(r.stdout)
        except json.JSONDecodeError:
            rep = {'ok': False, 'error': (r.stderr or r.stdout)[-2000:]}
        if r.returncode or not rep.get('ok', True) or not os.path.isfile(os.path.join(self.dir, self.name + '.glb')):
            raise SystemExit(f'marmor: {self.name} failed (exit {r.returncode}): {rep.get("error") or rep.get("text") or r.stderr[-2000:]}\n  script: {script}')
        for line in (rep.get('text') or '').splitlines():
            if line.startswith(('WARN', 'NOTE')):
                print('  marmor', line[:300])
        if keep:
            os.makedirs(keep, exist_ok=True)
            for f in os.listdir(self.dir):
                shutil.copy(os.path.join(self.dir, f), keep)
        out = read(os.path.join(self.dir, self.name + '.glb'))
        shutil.rmtree(self.dir)
        print('MARMOR', self.name, len(out), 'parts,', sum(len(p.tri) for p in out.values()), 'tris:', ', '.join(f'{k} {len(p.tri)}' for k, p in out.items()))
        return out


def shade(v, n, tri):
    """Normals weighted by the area and the angle of the faces round a corner. Marmor counts every face alike, so one sliver left by a cut bends the light over
    the whole flat side it touches; weighted, slivers have no say, flats stay flat and the bevels between them carry the turn. Where shading breaks stays as it is."""
    a, b, c = (v[tri[:, i]] for i in range(3))
    x = np.cross(b - a, c - a)
    e = [b - a, c - b, a - c]
    long = [np.linalg.norm(q, axis=1).clip(1e-12) for q in e]
    out = np.zeros_like(n)
    for i in range(3):
        np.add.at(out, tri[:, i], x * np.arccos(np.clip(-(e[i] * e[i - 1]).sum(1) / (long[i] * long[i - 1]), -1, 1))[:, None])
    size = np.linalg.norm(out, axis=1)
    new = out / np.maximum(size, 1e-30)[:, None]
    good = (size > 1e-14) & ((new * n).sum(1) > 0.5)                             # nothing but slivers round a corner: what Marmor said
    return np.where(good[:, None], new, n)


def read(path):
    """Parts of a .glb Marmor wrote: metres, turned back into the script's frame (z up)."""
    b = open(path, 'rb').read()
    k = struct.unpack('<I', b[12:16])[0]
    g, raw = json.loads(b[20:20 + k]), b[28 + k:]

    def acc(i):
        a = g['accessors'][i]
        v = g['bufferViews'][a['bufferView']]
        t = {5126: np.float32, 5125: np.uint32, 5123: np.uint16, 5121: np.uint8}[a['componentType']]
        w = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}[a['type']]
        if v.get('byteStride') not in (None, w * t().itemsize):
            raise SystemExit('marmor.read: interleaved buffers are not handled')
        return np.frombuffer(raw, t, a['count'] * w, v.get('byteOffset', 0) + a.get('byteOffset', 0)).reshape(a['count'], w)

    def stand(nd):                                                              # the node's own matrix
        if 'matrix' in nd:
            return np.asarray(nd['matrix'], float).reshape(4, 4).T
        A, (x, y, z, w) = np.eye(4), nd.get('rotation', (0, 0, 0, 1))
        A[:3, :3] = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                              [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]) * np.asarray(nd.get('scale', (1, 1, 1)), float)
        A[:3, 3] = nd.get('translation', (0, 0, 0))
        return A

    up = {c: i for i, nd in enumerate(g['nodes']) for c in nd.get('children', ())}
    def place(i):
        A = stand(g['nodes'][i])
        return place(up[i]) @ A if i in up else A

    out = {}
    for at, nd in enumerate(g['nodes']):
        if 'mesh' not in nd:
            continue
        A = place(at)
        if np.linalg.det(A[:3, :3]) <= 0:
            raise SystemExit(f'marmor.read: node {nd["name"]} is mirrored or flattened by its transform')
        v, n, t, lab, base = [], [], [], [], 0
        for p in g['meshes'][nd['mesh']]['primitives']:
            x, m, i = (acc(j) for j in (p['attributes']['POSITION'], p['attributes']['NORMAL'], p['indices']))
            v.append(x); n.append(m); t.append(i.reshape(-1, 3).astype(int) + base)
            lab += [g['materials'][p['material']].get('name', '') if 'material' in p else ''] * (len(i) // 3)
            base += len(x)
        v, n = np.concatenate(v).astype(float) @ A[:3, :3].T + A[:3, 3], np.concatenate(n).astype(float) @ np.linalg.inv(A[:3, :3])
        n /= np.linalg.norm(n, axis=1, keepdims=True).clip(1e-12)
        n = shade(v, n, np.concatenate(t))
        back = lambda a: np.stack([a[:, 0], -a[:, 2], a[:, 1]], 1)              # glTF (x, z, -y) of the script's frame
        out[nd['name']] = Solid(nd['name'], back(v), back(n), np.concatenate(t), np.array(lab))
    return out

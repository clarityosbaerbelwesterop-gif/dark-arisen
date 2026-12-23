"""People, part 5: a person's parts as Blender meshes to look at, and as the actor the game loads.

look(parts) builds the Blender side: skin with subsurface scattering, eyes with a real cornea, hair cards with their own shading.
portrait / standing set light and camera for the evidence images. write_actor(path, body, parts) writes the skinned glTF: the same 163
joints with identity rest rotations and the same 34 face morphs as the native actors (Tools/o3de/Ops/ArtKitHumanActor.cpp), which is why
it is written here byte by byte and not by Blender's exporter: that one would give every bone a rest rotation and break the motion library.
"""
import json
import math
import os

import bpy
import numpy as np
from mathutils import Matrix, Vector

import forge as F
import human as H


# ------------------------------------------------------------------ Blender side

def _image(nt, path, data=False):
    t = nt.nodes.new('ShaderNodeTexImage')
    t.image = bpy.data.images.load(path, check_existing=True)
    if data:
        t.image.colorspace_settings.name = 'Non-Color'
    return t


def material(mat):
    """A Cycles material for a part's mat dict (see skin.Part). kind: skin, eye, cornea, wet, hair or None (plain PBR)."""
    m = bpy.data.materials.get(mat['name'])
    if m:
        return m
    m = bpy.data.materials.new(mat['name'])
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes['Principled BSDF']
    kind = mat.get('kind') or ('skin' if mat.get('skin') else None)
    L = nt.links.new
    if kind == 'cornea':                                      # clear and curved; light passes to the iris without waiting for caustics
        g = nt.nodes.new('ShaderNodeBsdfGlass')
        g.inputs['IOR'].default_value = 1.376
        g.inputs['Roughness'].default_value = 0.0
        t = nt.nodes.new('ShaderNodeBsdfTransparent')
        lp = nt.nodes.new('ShaderNodeLightPath')
        mx = nt.nodes.new('ShaderNodeMixShader')
        ad = nt.nodes.new('ShaderNodeMath'); ad.operation = 'MAXIMUM'
        L(lp.outputs['Is Shadow Ray'], ad.inputs[0]); L(lp.outputs['Is Diffuse Ray'], ad.inputs[1])
        L(ad.outputs[0], mx.inputs[0]); L(g.outputs[0], mx.inputs[1]); L(t.outputs[0], mx.inputs[2])
        L(mx.outputs[0], nt.nodes['Material Output'].inputs['Surface'])
        return m
    if mat.get('base'):
        t = _image(nt, mat['base'])
        out = t.outputs['Color']
        if mat.get('factor'):
            mul = nt.nodes.new('ShaderNodeMix'); mul.data_type = 'RGBA'; mul.blend_type = 'MULTIPLY'; mul.inputs['Factor'].default_value = 1.0
            mul.inputs['B'].default_value = (*mat['factor'][:3], 1)
            L(out, mul.inputs['A'])
            out = mul.outputs['Result']
        if mat.get('orm'):
            sep = nt.nodes.new('ShaderNodeSeparateColor')
            L(_image(nt, mat['orm'], True).outputs['Color'], sep.inputs['Color'])
            ao = nt.nodes.new('ShaderNodeMix'); ao.data_type = 'RGBA'; ao.blend_type = 'MULTIPLY'; ao.inputs['Factor'].default_value = 0.8
            L(out, ao.inputs['A']); L(sep.outputs['Red'], ao.inputs['B'])
            out = ao.outputs['Result']
            L(sep.outputs['Green'], b.inputs['Roughness']); L(sep.outputs['Blue'], b.inputs['Metallic'])
        L(out, b.inputs['Base Color'])
        if mat.get('alpha'):
            L(t.outputs['Alpha'], b.inputs['Alpha'])
    else:
        b.inputs['Base Color'].default_value = (*mat.get('factor', (0.5, 0.5, 0.5))[:3], 1)
    if not mat.get('orm'):
        b.inputs['Roughness'].default_value = mat.get('rough', 0.5)
        b.inputs['Metallic'].default_value = mat.get('metal', 0.0)
    if mat.get('normal'):
        nm = nt.nodes.new('ShaderNodeNormalMap')
        L(_image(nt, mat['normal'], True).outputs['Color'], nm.inputs['Color'])
        L(nm.outputs['Normal'], b.inputs['Normal'])
    if kind in ('skin', 'wet', 'eye'):
        b.inputs['Subsurface Weight'].default_value = {'skin': 1.0, 'wet': 0.6, 'eye': 0.5}[kind]
        b.inputs['Subsurface Radius'].default_value = (1.0, 0.36, 0.20)
        b.inputs['Subsurface Scale'].default_value = {'skin': 0.0045, 'wet': 0.004, 'eye': 0.003}[kind]
        b.inputs['Specular IOR Level'].default_value = 0.42 if kind == 'skin' else 0.5
    if kind == 'hair':
        b.inputs['Anisotropic'].default_value = 0.35
        b.inputs['Specular IOR Level'].default_value = 0.15
        b.inputs['Transmission Weight'].default_value = 0.0
    m.use_backface_culling = False
    return m


def four(w):
    """The game's four bones per vertex: (index, weight). What the fifth one had is taken off all of them, so a bone fades in and out along a surface
    and never drops out from one vertex to the next (cloth over skin would tear open there)."""
    to = H.carried()
    m = np.zeros_like(w)
    for i in range(w.shape[1]):
        m[:, to[i]] += w[:, i]
    w = m
    top = np.argsort(-w, axis=1, kind='stable')[:, :5]
    ww = np.take_along_axis(w, top, 1).astype(np.float32)
    ww = np.maximum(ww[:, :4] - ww[:, 4:5], 0)
    ww[ww < 0.004] = 0
    return top[:, :4], ww / np.maximum(ww.sum(1, keepdims=True), 1e-9)


def mesh(part, pose=None, expression=None):
    """A part as a Blender mesh, optionally with an expression ({unit: weight}) and posed (human.Pose)."""
    v, n = part.v, part.n
    if expression and part.delta:
        v = v.copy()
        for u, k in expression.items():
            if u in part.delta:
                v += part.delta[u] * k
        if len(part.tri):
            n0 = _weld_normals(part.v, part.tri)
            n = n + _weld_normals(v, part.tri) - n0
    if pose is not None:
        top, ww = four(np.asarray(part.w, np.float32))                            # exactly what the game will do
        w = np.zeros_like(part.w, dtype=np.float32)
        np.put_along_axis(w, top, ww, 1)
        q = pose.skin(v + 0.0, w)
        n = pose.skin(v + n * 0.001, w) - q
        v = q
    n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    me = bpy.data.meshes.new(part.name)
    me.from_pydata(v.tolist(), [], part.tri.tolist())
    layer = me.uv_layers.new(name='UVMap')
    idx = np.zeros(len(me.loops), np.int32)
    me.loops.foreach_get('vertex_index', idx)
    layer.data.foreach_set('uv', part.uv[idx].astype(np.float32).ravel())
    me.polygons.foreach_set('use_smooth', np.ones(len(me.polygons), bool))
    me.normals_split_custom_set_from_vertices(n.tolist())
    ob = bpy.data.objects.new(part.name, me)
    bpy.context.scene.collection.objects.link(ob)
    ob.data.materials.append(material(part.mat))
    return ob


def _weld_normals(v, tri):
    """Vertex normals that ignore uv seams (vertices at the same place share one)."""
    key = np.round(v * 1e6).astype(np.int64)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    inv = inv.ravel()
    c = np.cross(v[tri[:, 1]] - v[tri[:, 0]], v[tri[:, 2]] - v[tri[:, 0]])
    n = np.zeros((inv.max() + 1, 3))
    for k in range(3):
        np.add.at(n, inv[tri[:, k]], c)
    n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    return n[inv]


def look(parts, pose=None, expression=None):
    obs = [mesh(p, pose, expression) for p in parts]
    skin = [o for o, p in zip(obs, parts) if p.mat.get('skin') or p.mat.get('kind') == 'skin']
    if len(skin) > 1:                                         # light wanders below the skin within one object only: as two, the neck shows a line
        bpy.ops.object.select_all(action='DESELECT')
        for o in skin:
            o.select_set(True)
        bpy.context.view_layer.objects.active = skin[0]
        bpy.ops.object.join()
        obs = [o for o in obs if o not in skin[1:]]
    return obs


def world(color=(0.05, 0.055, 0.065), strength=1.0):
    w = bpy.data.worlds.new('w')
    bpy.context.scene.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes['Background']
    bg.inputs['Color'].default_value = (*color, 1)
    bg.inputs['Strength'].default_value = strength


def studio(at, scale=1.0, key=1.0):
    """Portrait light around a point: a big warm key from the person's left, a weak cool fill, a rim from behind."""
    e = np.asarray(at, float)
    p = lambda *d: tuple(e + np.array(d) * scale)
    k = scale * scale
    F.light('key', 'AREA', p(1.15, 1.05, 0.75), tuple(e), 42 * k * key, (1.0, 0.93, 0.84), 0.55 * scale)
    F.light('fill', 'AREA', p(1.4, -1.5, 0.1), tuple(e), 9 * k * key, (0.74, 0.85, 1.0), 1.3 * scale)
    F.light('rim', 'AREA', p(-1.2, -0.8, 0.8), tuple(e), 38 * k * key, (0.80, 0.90, 1.0), 0.5 * scale)


def portrait(path, at, side=0.0, up=0.0, dist=1.0, lens=85, res=(1080, 1350), samples=96, fstop=5.6, exposure=0.0):
    """side: degrees the camera walks round the head (positive: towards the person's left)."""
    a = math.radians(side)
    e = np.asarray(at, float)
    eye = e + np.array([math.cos(a), math.sin(a), up]) * dist
    F.shoot(path, tuple(eye), tuple(e), lens, res, samples, fstop=fstop, exposure=exposure, look='AgX - Base Contrast')


# ------------------------------------------------------------------ the game's actor

def gltf_v(p):
    """World frame (m) to the actor file's frame."""
    p = np.asarray(p, float)
    return np.stack([-p[..., 0], p[..., 2], p[..., 1]], -1)


class _Bin:
    def __init__(self):
        self.data, self.views, self.acc = bytearray(), [], []

    def view(self, a, target=None):
        while len(self.data) % 4:
            self.data.append(0)
        v = {'buffer': 0, 'byteOffset': len(self.data), 'byteLength': a.nbytes}
        if target:
            v['target'] = target
        self.data += a.tobytes()
        self.views.append(v)
        return len(self.views) - 1

    def add(self, a, kind, target=34962, bounds=False):
        ct = {np.dtype('float32'): 5126, np.dtype('uint16'): 5123, np.dtype('uint32'): 5125, np.dtype('uint8'): 5121}[a.dtype]
        d = {'bufferView': self.view(a, target), 'componentType': ct, 'count': len(a), 'type': kind}
        if a.dtype == np.uint8 and kind == 'VEC4' and target == 34962 and not bounds:
            d['normalized'] = True
        if bounds:
            d['min'], d['max'] = [float(x) for x in np.atleast_1d(a.min(0))], [float(x) for x in np.atleast_1d(a.max(0))]
        self.acc.append(d)
        return len(self.acc) - 1

    def sparse(self, d, eps=2e-5):
        """A morph target: only the vertices that move."""
        i = np.nonzero(np.abs(d).max(1) > eps)[0]
        if not len(i):
            i = np.array([0])
        a = d[i].astype(np.float32)
        lo, hi = np.minimum(a.min(0), 0), np.maximum(a.max(0), 0)
        self.acc.append({'componentType': 5126, 'count': len(d), 'type': 'VEC3', 'min': [float(x) for x in lo], 'max': [float(x) for x in hi],
                         'sparse': {'count': len(i), 'indices': {'bufferView': self.view(i.astype(np.uint32)), 'componentType': 5125},
                                    'values': {'bufferView': self.view(a)}}})
        return len(self.acc) - 1


def write_actor(path, body, parts, generator='Dark Arisen forge (MakeHuman CC0 base)', image_dir=None):
    """The skinned actor glTF (+ .bin). Textures stay where the materials point; their uris are written relative to the file."""
    B = H.base()
    name = os.path.splitext(os.path.basename(path))[0]
    here = os.path.dirname(os.path.abspath(path))
    os.makedirs(here, exist_ok=True)
    b = _Bin()
    images, textures, materials, prims, index = [], [], [], [], {}

    def tex(p):
        if p not in index:
            images.append({'uri': os.path.relpath(p, here).replace(os.sep, '/')})
            textures.append({'sampler': 0, 'source': len(images) - 1})
            index[p] = len(textures) - 1
        return {'index': index[p]}
    mats = {}
    for part in parts:
        m = part.mat
        if m['name'] not in mats:
            pbr = {'baseColorFactor': [*(float(x) for x in (m.get('factor') or (1, 1, 1))[:3]), float(m.get('opacity', 1.0))],
                   'metallicFactor': 1.0 if m.get('orm') else float(m.get('metal', 0.0)), 'roughnessFactor': 1.0 if m.get('orm') else float(m.get('rough', 0.5))}
            d = {'name': m['name'], 'pbrMetallicRoughness': pbr}
            if m.get('base'):
                pbr['baseColorTexture'] = tex(m['base'])
            if m.get('orm'):
                pbr['metallicRoughnessTexture'] = tex(m['orm'])
                d['occlusionTexture'] = tex(m['orm'])
            if m.get('normal'):
                d['normalTexture'] = tex(m['normal'])
            if m.get('alpha'):
                d['alphaMode'] = m['alpha']
                if m['alpha'] == 'MASK':
                    d['alphaCutoff'] = float(m.get('cutoff', 0.4))
            if m.get('double'):
                d['doubleSided'] = True
            mats[m['name']] = len(materials)
            materials.append(d)
        w = np.asarray(part.w, np.float32)
        top, ww = four(w)
        top = np.where(ww > 0, top, 0)
        n = part.n / np.maximum(np.linalg.norm(part.n, axis=1, keepdims=True), 1e-12)
        uv = np.stack([part.uv[:, 0], 1 - part.uv[:, 1]], 1)
        pr = {'attributes': {'POSITION': b.add(gltf_v(part.v).astype(np.float32), 'VEC3', bounds=True),
                             'NORMAL': b.add(gltf_v(n).astype(np.float32), 'VEC3'), 'TEXCOORD_0': b.add(uv.astype(np.float32), 'VEC2'),
                             'JOINTS_0': b.add(top.astype(np.uint16), 'VEC4'), 'WEIGHTS_0': b.add(ww.astype(np.float32), 'VEC4')},
              'indices': b.add(part.tri.astype(np.uint32).ravel(), 'SCALAR', 34963), 'material': mats[m['name']]}
        zero = np.zeros_like(part.v)
        pr['targets'] = [{'POSITION': b.sparse(gltf_v((part.delta or {}).get(u, zero)))} for u in H.UNITS]
        prims.append(pr)
    nodes = [{'name': name, 'mesh': 0, 'skin': 0}]
    head = gltf_v(body.head)
    for i, bone in enumerate(B.bones):
        p = B.parent[i]
        d = {'name': bone, 'translation': [float(x) for x in (head[i] - (head[p] if p >= 0 else 0))]}
        kids = [int(k) + 1 for k in np.nonzero(B.parent == i)[0]]
        if kids:
            d['children'] = kids
        nodes.append(d)
    ibm = np.tile(np.eye(4, dtype=np.float32), (len(B.bones), 1, 1))
    ibm[:, 3, :3] = -head                                     # column-major: the translation is the last row of the array
    ib = b.add(ibm.reshape(-1, 16), 'MAT4', None)
    g = {'asset': {'version': '2.0', 'generator': generator}, 'scene': 0, 'scenes': [{'nodes': [0, 1]}], 'nodes': nodes,
         'skins': [{'name': name + '_Skeleton', 'inverseBindMatrices': ib, 'skeleton': 1, 'joints': list(range(1, len(B.bones) + 1))}],
         'meshes': [{'name': name, 'extras': {'targetNames': list(H.UNITS)}, 'primitives': prims}], 'materials': materials,
         'samplers': [{'magFilter': 9729, 'minFilter': 9987, 'wrapS': 10497, 'wrapT': 10497}], 'textures': textures, 'images': images,
         'accessors': b.acc, 'bufferViews': b.views, 'buffers': [{'byteLength': len(b.data), 'uri': name + '.bin'}]}
    for k in ('textures', 'images'):
        if not g[k]:
            del g[k]
    open(os.path.join(here, name + '.bin'), 'wb').write(bytes(b.data))
    open(path, 'w').write(json.dumps(g, separators=(',', ':')) + '\n')
    tris = sum(len(p.tri) for p in parts)
    print('ACTOR', name, 'parts', len(parts), 'verts', sum(len(p.v) for p in parts), 'tris', tris, 'bin', len(b.data))
    return path

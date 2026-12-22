"""Rexa's town houses: TC1 Casa urbana V0-V5 (production/levels/rexa-city/layout.md 4; docs/design/region_02_rexa_city.md 1).

Spanish colonial architecture rotting under salt air. Thick rubble walls under lime plaster, white, ochre or blue; the paint
flaking to the stone and to older coats beneath; a mould line at 1.2 m with salt above it; rain streaks under every sill and
the eave. An arched door 1.2 x 2.6 in a raised surround. Wrought-iron rejas 0.9 x 1.4 on the ground windows, one per 3 m of
facade. Shutters green, blue or ochre. On two of the three two-storey houses, a wooden balcony 1.1 deep and 0.6 of the
frontage wide at +3.4 m. A barrel-tiled roof rises 2.4 m, its eave 0.6 deep on carved rafter ends.

Sizes are the art kit's Colonial variants (W 6/7.5/9 x D 8/10 x H 6/8.5). The origin is the footprint centre on the ground
and the door faces -Y. Everything is real geometry or baked from geometry: the walls from a voxel high-poly painted
vertex by vertex, the roof from a dense tile sheet, the joinery and ironwork from their parts densified. The district decay
(layout.md 4: 0.15 Noble to 0.9 Slums) is baked at the kit's middle value, 0.6.

  <python with bpy> kit.py -- [--variant N|all] [--quick] [--out DIR] [--shots DIR] [--tmp DIR]
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy  # first: the bpy wheel provides mathutils
import bmesh
import numpy as np

import forge as F

OPT = F.args()
QUICK = OPT['quick']
A = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
VARIANTS = list(range(6)) if 'all' in A or '--variant' not in A else [int(A[A.index('--variant') + 1])]
OUT = OPT['out'] if '--out' in A else os.path.join(F.ASSETS, 'Art', 'Buildings')
SHOTS = OPT['shots'] if '--shots' in A else os.path.join(F.ROOT, 'Docs', 'Images', 'Buildings')
Z = np.array([0.0, 0.0, 1.0])

# plaster: white 40%, ochre 35%, blue 25% over the street (layout.md TC1); six variants carry two of each
PLASTER = ['white', 'ochre', 'blue', 'white', 'ochre', 'blue']
SHUTTERS = ['green', 'green', 'ochre', 'blue', 'blue', 'green']
BALCONY = [False, True, False, False, False, True]        # two of the three two-storey houses (V1, V3, V5)
PAINT = {'white': (0.62, 0.6, 0.54), 'ochre': (0.56, 0.31, 0.085), 'blue': (0.16, 0.3, 0.47), 'green': (0.05, 0.17, 0.1)}
TRIM = {'white': (0.42, 0.36, 0.26), 'ochre': (0.64, 0.62, 0.56), 'blue': (0.66, 0.64, 0.58)}      # pilasters, cornice, surrounds
UNDER = {'white': (0.5, 0.36, 0.17), 'ochre': (0.6, 0.58, 0.52), 'blue': (0.5, 0.42, 0.26)}       # the older coat under the flaking one
DECAY = 0.6


def size(v):
    return 6.0 + 1.5 * (v % 3), 8.0 + 2.0 * (v // 3), 6.0 + 2.5 * (v % 2)


# ------------------------------------------------------------------ geometry in a facade's frame

class Face:
    """A facade: o at its foot in the middle, t along it (to the right seen from outside), n out of it."""

    def __init__(self, key, o, t, n, width):
        self.key, self.o, self.t, self.n, self.width = key, np.array(o, float), np.array(t, float), np.array(n, float), width

    def at(self, u, z, d=0.0):
        return self.o + self.t * u + Z * z + self.n * d


def facades(W, D):
    return [Face('front', (0, -D / 2, 0), (1, 0, 0), (0, -1, 0), W), Face('back', (0, D / 2, 0), (-1, 0, 0), (0, 1, 0), W),
            Face('right', (W / 2, 0, 0), (0, 1, 0), (1, 0, 0), D), Face('left', (-W / 2, 0, 0), (0, -1, 0), (-1, 0, 0), D)]


def cuboid(name, corner):
    """Eight corners from corner(i, j, k), i, j, k in {0, 1}; normals are recalculated, so any handedness will do."""
    v = [tuple(map(float, corner(i, j, k))) for k in (0, 1) for j in (0, 1) for i in (0, 1)]
    return F.new_obj(name, v, [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)])


def abox(name, lo, hi):
    return cuboid(name, lambda i, j, k: (hi[0] if i else lo[0], hi[1] if j else lo[1], hi[2] if k else lo[2]))


def obox(name, c, axes, half):
    c, a = np.array(c, float), [np.array(x, float) for x in axes]
    return cuboid(name, lambda i, j, k: c + a[0] * half[0] * (2 * i - 1) + a[1] * half[1] * (2 * j - 1) + a[2] * half[2] * (2 * k - 1))


def fbox(name, f, u0, u1, z0, z1, d0, d1):
    return cuboid(name, lambda i, j, k: f.at(u1 if i else u0, z1 if k else z0, d1 if j else d0))


def fprism(name, f, poly, d0, d1):
    """A polygon in a facade's (u, z) plane pushed out from depth d0 to d1."""
    n = len(poly)
    v = [f.at(u, z, d0) for u, z in poly] + [f.at(u, z, d1) for u, z in poly]
    faces = [tuple(range(n)), tuple(range(2 * n - 1, n - 1, -1))] + [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
    return F.new_obj(name, v, faces)


def arch(u, z0, w, h, grow=0.0, seg=18):
    """An arched opening's outline (round head), grown outward by grow (the bottom stays where it is)."""
    r = w / 2 + grow
    spring = z0 + h - w / 2
    return [(u - r, z0), (u + r, z0)] + [(u + r * math.cos(a), spring + r * math.sin(a)) for a in np.linspace(0, math.pi, seg + 1)[:-1]] + \
        [(u - r, spring)]


def rect(u, z0, w, h, grow=0.0):
    return [(u - w / 2 - grow, z0 - grow), (u + w / 2 + grow, z0 - grow), (u + w / 2 + grow, z0 + h + grow), (u - w / 2 - grow, z0 + h + grow)]


def boolean(ob, others, op):
    col = bpy.data.collections.new('operands')
    bpy.context.scene.collection.children.link(col)
    for o in others:
        for uc in list(o.users_collection):
            uc.objects.unlink(o)
        col.objects.link(o)
    m = ob.modifiers.new('bool', 'BOOLEAN')
    m.operation = op
    m.solver = 'EXACT'
    m.operand_type = 'COLLECTION'
    m.collection = col
    F.apply_modifier(ob, m)
    for o in list(col.objects):
        bpy.data.objects.remove(o)
    bpy.data.collections.remove(col)
    return ob


def turned(name, base, top, profile, n=10):
    """A lathe-turned baluster from base to top: profile is a list of (fraction of the height, radius)."""
    base, top = np.array(base, float), np.array(top, float)
    path = [base + (top - base) * f for f, _ in profile]
    return F.tube(name, path, [r for _, r in profile], n)


def densify(ob, step):
    """Split every edge longer than step so a flat face carries paint (a plank's grain, a stud) at the resolution of a bake."""
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    for _ in range(3):
        groups = {}
        for e in bm.edges:
            c = int(math.ceil(e.calc_length() / step)) - 1
            if c > 0:
                groups.setdefault(min(c, 64), []).append(e)
        if not groups:
            break
        for c, es in groups.items():
            bmesh.ops.subdivide_edges(bm, edges=[e for e in es if e.is_valid], cuts=c, use_grid_fill=True)
    bm.to_mesh(ob.data)
    bm.free()
    return ob


def tag(ob, grain=(0, 0, 1), painted=0.0, kind=0.0):
    """What the joinery paint needs to know of a part: its grain direction, whether it is painted, what it is."""
    n = len(ob.data.vertices)
    F.set_attr(ob, 'Grain', np.tile(np.array(grain, float), (n, 1)))
    F.set_floats(ob, 'Painted', np.full(n, painted))
    F.set_floats(ob, 'Kind', np.full(n, kind))
    ob['tag'] = [float(x) for x in grain] + [float(painted), float(kind)]
    return ob


def unwrap(ob, margin=0.004):
    F.activate(ob)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=margin)
    bpy.ops.object.mode_set(mode='OBJECT')
    return ob


def bake_pair(high, low, paint, material, res, extrusion):
    """low gets maps baked from high once paint(points, normals, high) has carved and coloured it."""
    unwrap(low)
    q, nq = F.co(high), F.normals(high)
    out = paint(q, nq, high)
    h, col, rough = out[:3]
    if h is not None:
        F.push(high, h)
    F.set_attr(high, 'Col', col)
    F.set_attr(high, 'Rough', np.repeat(np.clip(rough, 0.03, 1.0)[:, None], 3, 1))
    if len(out) > 3 and out[3] is not None:
        F.set_attr(high, 'Metal', np.repeat(np.clip(out[3], 0.0, 1.0)[:, None], 3, 1))
    maps = F.bake_maps(high, low, res, extrusion, 8 if QUICK else 24, OPT['tmp'])
    bpy.data.objects.remove(high)
    for p in low.data.polygons:
        p.use_smooth = False
    low.data.materials.clear()
    low.data.materials.append(F.game_material(material, *maps[:3]))
    return low


def hash01(*ints):
    """A float in [0, 1) for each tuple of integers (a tile's column and course, a plank's index)."""
    a = [np.asarray(x, np.float64) for x in ints]
    a += [np.zeros_like(a[0])] * (3 - len(a))
    return F._hash(np.stack(a[:3], -1))[..., 0]


def voxel(ob, size, name):
    """A dense, even high-poly of a closed part (the walls, a door leaf): remeshed in voxels, the shape kept to size/2."""
    hi = F.duplicate(ob, name)
    m = hi.modifiers.new('vox', 'REMESH')
    m.mode = 'VOXEL'
    m.voxel_size = size
    m.adaptivity = 0.0
    F.apply_modifier(hi, m)
    return hi


# ------------------------------------------------------------------ the house

def openings(W, D, H):
    """Every opening by facade: (face, u, sill, width, height, kind). The door and the rejas follow TC1; the upper storey
    repeats the bays of the ground."""
    two = H > 7.0
    out = []
    for key, width in (('front', W), ('back', W), ('right', D), ('left', D)):
        bays = [-(width / 2 - 1.3), width / 2 - 1.3] if key in ('front', 'back') else \
            [-width / 2 + width * (i + 0.5) / max(1, int(width / 3.0)) for i in range(max(1, int(width / 3.0)))]
        if key == 'front':
            out.append((key, 0.0, 0.0, 1.2, 2.6, 'door'))
        if key == 'back':
            out.append((key, 0.0, 0.0, 1.1, 2.3, 'backdoor'))
        for u in bays:
            out.append((key, u, 1.0, 0.8, 1.3, 'reja'))
        uppers = bays + ([0.0] if key in ('front', 'back') else [])
        for u in uppers:
            if two:
                out.append((key, u, 3.4, 1.0, 2.6, 'french') if key == 'front' else (key, u, 4.0, 0.95, 1.9, 'window'))
            else:
                out.append((key, u, 3.55, 0.9, 1.5, 'window'))
    return out


FOOT = 1.2                                       # how far the house is footed below its street: Rexa climbs its hill


def build(v):
    W, D, H = size(v)
    rng = np.random.default_rng(1000 + v)
    plaster, shutter = PLASTER[v], SHUTTERS[v]
    FACES = {f.key: f for f in facades(W, D)}
    OPEN = openings(W, D, H)
    ridge_under = H + 2.25                       # the boards' underside at the ridge; tiles and ridge tiles finish +2.4
    slope = (ridge_under - (H + 0.3)) / (D / 2)
    EAVE = 0.6

    def board_z(y):
        return ridge_under - slope * abs(y)

    # -------------------------------------------------- the walls: a gabled block, pilasters, plinth, cornice, surrounds
    yz = [(-D / 2, -FOOT), (D / 2, -FOOT), (D / 2, H + 0.3), (0.0, ridge_under), (-D / 2, H + 0.3)]   # footed below the street for a slope
    walls = F.new_obj('walls', [(x, y, z) for x in (-W / 2, W / 2) for y, z in yz],
                      [(0, 1, 2, 3, 4), (9, 8, 7, 6, 5)] + [(i, (i + 1) % 5, 5 + (i + 1) % 5, 5 + i) for i in range(5)])
    adds = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            x0, y0 = sx * (W / 2 + 0.04), sy * (D / 2 + 0.04)
            adds.append(abox('pilaster', (min(x0, sx * (W / 2 - 0.45)), min(y0, sy * (D / 2 - 0.45)), -FOOT),
                             (max(x0, sx * (W / 2 - 0.45)), max(y0, sy * (D / 2 - 0.45)), H - 0.3)))
    ring = [(-0.06, -FOOT), (0.025, -FOOT), (0.025, 0.78), (0.0, 0.82), (-0.06, 0.82)]                   # the zocalo
    cornice = [(-0.06, H - 0.42), (0.05, H - 0.42), (0.05, H - 0.3), (0.09, H - 0.26), (0.09, H - 0.18), (0.16, H - 0.12),
               (0.2, H - 0.02), (0.2, H + 0.06), (-0.06, H + 0.06)]
    for prof, nm in ((ring, 'zocalo'), (cornice, 'cornice')):
        rings = [[(sx * (W / 2 + o), sy * (D / 2 + o), z) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))] for o, z in prof]
        adds.append(F.loft(nm, rings))
    for key, u, z0, w, h, kind in OPEN:
        f = FACES[key]
        if kind == 'door':
            adds.append(fprism('surround', f, arch(u, 0.0, w, h, 0.2), -0.1, 0.05))
        elif kind in ('reja', 'window', 'french', 'backdoor'):
            g = 0.13
            adds.append(fprism('surround', f, rect(u, z0 + (g if z0 < 0.01 else 0.0), w, h - (g if z0 < 0.01 else 0.0), g), -0.1, 0.03))
    walls = boolean(walls, adds, 'UNION')
    cuts = []
    for key, u, z0, w, h, kind in OPEN:
        f = FACES[key]
        poly = arch(u, -0.05, w, h + 0.05) if kind == 'door' else rect(u, z0, w, h) if z0 > 0.01 else rect(u, -0.05, w, h + 0.05)
        cuts.append(fprism('cut', f, poly, -0.3, 0.5))
    walls = boolean(walls, cuts, 'DIFFERENCE')
    sills = []
    for key, u, z0, w, h, kind in OPEN:
        if kind in ('reja', 'window'):
            f = FACES[key]
            sills.append(fbox('sill', f, u - w / 2 - 0.12, u + w / 2 + 0.12, z0 - 0.07, z0 + 0.01, -0.3, 0.09))
    walls_low = F.join('walls_low', [walls] + sills)

    def paint_walls(p, nrm, high):
        n = len(p)
        rel = [(p - f.o) for f in FACES.values()]
        dist = np.stack([r @ f.n for r, f in zip(rel, FACES.values())], 1)
        owner = np.argmax(dist, 1)
        fl = list(FACES.values())
        u = np.choose(owner, [r @ f.t for r, f in zip(rel, fl)])
        d = dist[np.arange(n), owner]
        z = p[:, 2]
        width = np.array([f.width for f in fl])[owner]
        base = np.tile(np.array(PAINT[plaster]), (n, 1))
        trim = np.zeros(n)
        trim = np.maximum(trim, (np.abs(u) > width / 2 - 0.47) * (z < H - 0.28))                                  # pilasters
        trim = np.maximum(trim, F.smoothstep(H - 0.44, H - 0.42, z) * (z < H + 0.3))                              # cornice
        inside = np.zeros(n)
        streak_src = np.zeros(n)
        for key, uo, z0, w, h, kind in OPEN:
            k = [f.key for f in fl].index(key)
            on = owner == k
            du, dz = np.abs(u - uo) - w / 2, np.maximum(z0 - z, z - (z0 + h))
            if kind == 'door':
                spring = h - w / 2
                rr = np.hypot(u - uo, np.maximum(z - spring, 0.0))
                ring_d = np.where(z > spring, rr - w / 2, np.maximum(du, -z))
                band = (ring_d > -0.005) * (ring_d < 0.2)
                hole = ring_d <= 0.0
            else:
                ring_d = np.maximum(du, dz)
                band = (ring_d > -0.005) * (ring_d < 0.13)
                hole = ring_d <= 0.0
            trim = np.maximum(trim, on * band)
            inside = np.maximum(inside, on * hole * (d < -0.02))
            if z0 > 0.5:                                                             # rain off the sill runs down the wall
                below = on * (np.abs(u - uo) < w / 2 + 0.1) * (z < z0) * F.smoothstep(z0 - 2.6, z0 - 0.05, z)
                streak_src = np.maximum(streak_src, below)
        trim = np.clip(trim + inside, 0, 1)
        col = F.mix(base, np.array(TRIM[plaster]), trim)
        big = F.fbm(p * 0.35 + 3.1 * v, 3)
        wash = F.fbm(np.stack([u * 1.4, z * 1.1, owner * 7.0], 1), 3)                  # limewash laid on unevenly, patched
        patch = F.smoothstep(0.6, 0.62, F.fbm(np.stack([u * 0.5, z * 0.5, owner * 4.0 + v], 1), 3)) * (1 - trim)
        col = col * (0.86 + 0.2 * big + 0.06 * (wash - 0.5) + 0.07 * patch)[:, None]
        fade = F.smoothstep(1.5, H, z) * 0.18 * (1 - inside)                            # bleached toward the top
        col = F.mix(col, np.array([0.7, 0.68, 0.62]), fade)
        # the paint flaking: an older coat in a thin ring, the rubble and lime mortar in the middle; worst low and at the edges
        line = 1.2 + (F.fbm(np.stack([u * 1.3, owner * 3.0, np.zeros(n)], 1), 3) - 0.5) * 0.5
        damp = F.smoothstep(line + 0.05, line - 0.35, z) * (1 - inside) * DECAY / 0.6
        edge = F.smoothstep(width / 2 - 0.9, width / 2 - 0.2, np.abs(u))
        m = F.fbm(p * 0.9 + 17.0 * v, 4) + 0.05 * damp + 0.05 * edge + 0.04 * (1 - trim) - 0.04 * F.smoothstep(4.0, 7.0, z)
        t_peel = 0.75 - 0.08 * DECAY
        old = F.smoothstep(t_peel - 0.018, t_peel - 0.01, m) * (1 - inside)
        bare = F.smoothstep(t_peel, t_peel + 0.008, m) * (1 - inside)
        f1, f2, cid = F.worley(np.stack([u, z * 1.3, owner * 5.0], 1) / 0.17)
        stone = np.array([0.2, 0.18, 0.15]) * (0.65 + 0.7 * cid)[:, None] * (0.85 + 0.3 * F.fbm(p * 8.0, 2))[:, None]
        mortar = F.smoothstep(0.04, 0.1, f2 - f1)
        rubble = F.mix(np.tile(np.array([0.36, 0.34, 0.3]), (n, 1)), stone, mortar)
        col = F.mix(col, np.array(UNDER[plaster]) * (0.85 + 0.2 * big)[:, None], old * (1 - bare))
        col = F.mix(col, rubble, bare)
        # grime: the rain streaks under every sill and down from the eave, dirt thrown up from the street, soot under the cornice
        sx = F.fbm(np.stack([u * 6.0, z * 0.12, owner * 2.0], 1), 3)
        drip = 0.6 + 2.6 * F.fbm(np.stack([u * 2.2, owner * 5.0, np.full(n, 3.0)], 1), 2)      # each run off the cornice its own length
        eave = F.smoothstep(H - 0.45 - drip, H - 0.5, z) * (z < H - 0.42) * (1 - trim)
        streaks = F.smoothstep(0.55, 0.7, sx) * (streak_src + 0.8 * eave)
        col = col * (1 - 0.5 * np.clip(streaks, 0, 1) * DECAY / 0.6)[:, None]
        street = F.smoothstep(2.2, 0.0, z) * (0.25 + 0.15 * F.fbm(p * 2.0, 2))
        col = col * (1 - street * (1 - inside))[:, None]
        # damp rising from the street: the mould line at 1.2 m, ragged, dark and green over plaster and stone alike; salt above it
        mould = np.array([0.04, 0.05, 0.028]) * (0.6 + 0.8 * F.fbm(p * 3.0, 3))[:, None]
        col = F.mix(col, mould, np.clip(damp * (0.62 + 0.38 * F.smoothstep(line, 0.2, z)), 0, 0.93))
        salt = F.smoothstep(0.64, 0.76, F.fbm(p * 2.2 + 9.0, 3)) * F.smoothstep(line - 0.25, line + 0.05, z) * F.smoothstep(line + 0.8, line + 0.15, z)
        col = F.mix(col, np.array([0.62, 0.61, 0.56]), salt * 0.45 * DECAY / 0.6 * (1 - inside))
        # cracks from the corners of the openings and in the plaster at large
        cf1, cf2, _ = F.worley(np.stack([u * 1.2, z * 0.9, owner * 3.0], 1))
        crack = (1 - F.smoothstep(0.0, 0.025, cf2 - cf1)) * F.smoothstep(0.62, 0.7, F.fbm(p * 0.6 + 4.0, 3)) * (1 - bare)
        col = col * (1 - 0.55 * crack)[:, None]
        # the surface: plaster lumps, the step down where it has flaked, the joints of the rubble, the zocalo's edge
        lumps = (F.fbm(p * 4.0, 3) - 0.5) * 0.004 + (F.fbm(p * 18.0, 2) - 0.5) * 0.0012
        h = lumps - bare * (0.016 + (1 - mortar) * 0.006) - old * 0.003 - crack * 0.004 + F.smoothstep(t_peel - 0.004, t_peel, m) * F.smoothstep(t_peel + 0.008, t_peel, m) * 0.002
        rough = 0.9 - 0.08 * trim * (1 - bare) - 0.06 * damp + 0.05 * bare
        return h, np.clip(col, 0, 1), rough

    high = voxel(walls_low, 0.05 if QUICK else 0.022, 'walls_high')
    walls_low = bake_pair(high, walls_low, paint_walls, f'M_Bld_Rexa_TC1_V{v}_Walls', 1024 if QUICK else 2048, 0.06)

    # -------------------------------------------------- the roof: boards on rafters, barrel tiles, ridge, verge beads
    P, L = 0.34, 0.42                    # the period of cover and channel across the roof, a course down it
    x0, x1 = -W / 2 - 0.25, W / 2 + 0.25
    run = D / 2 + EAVE
    sl = math.hypot(1.0, slope)

    def sheet(name, cols_per, rows):
        xs = np.linspace(x0, x1, int((x1 - x0) / P * cols_per) + 1)
        verts, faces = [], []
        for side in (-1, 1):
            base = len(verts)
            ys = np.linspace(0.0, run, rows)
            for y in ys:
                for x in xs:
                    zb = board_z(y) + 0.03
                    verts.append((x, side * y, zb + 0.045 + 0.045 * math.cos(2 * math.pi * (x - x0) / P)))
            for y in ys:
                for x in xs:
                    verts.append((x, side * y, board_z(y) + 0.03))
            nx, ny = len(xs), len(ys)
            top, bot = base, base + nx * ny
            for j in range(ny - 1):
                for i in range(nx - 1):
                    a = j * nx + i
                    faces.append((top + a, top + a + 1, top + a + nx + 1, top + a + nx))
                    faces.append((bot + a, bot + a + nx, bot + a + nx + 1, bot + a + 1))
            for j in (0, ny - 1):                                                      # ridge and eave ends
                for i in range(nx - 1):
                    a = j * nx + i
                    faces.append((top + a, bot + a, bot + a + 1, top + a + 1))
            for i in (0, nx - 1):                                                      # the verges
                for j in range(ny - 1):
                    a = j * nx + i
                    faces.append((top + a, top + a + nx, bot + a + nx, bot + a))
        return F.new_obj(name, verts, faces)

    def ridge(name, per):
        xs = np.linspace(x0 - 0.05, x1 + 0.05, max(2, int((x1 - x0) / per)))
        return F.tube(name, [(x, 0.0, board_z(0.0) + 0.13) for x in xs], [0.125] * len(xs), 12, flat=0.85)

    def verges(per):
        out = []
        for sx in (x0, x1):
            for side in (-1, 1):
                ys = np.linspace(0.0, run, max(2, int(run / per)))
                out.append(F.tube('verge', [(sx, side * y, board_z(y) + 0.12) for y in ys], [0.07] * len(ys), 8))
        return out

    roof_low = F.join('roof_low', [sheet('tiles', 6, 2), ridge('ridge', 0.4)] + verges(1.0))
    parts = [tag(sheet('tiles_h', 14, int(run / 0.022)), kind=0), tag(ridge('ridge_h', 0.03), kind=1)] + [tag(o, kind=2) for o in verges(0.03)]
    roof_high = F.join('roof_high', parts)

    def paint_roof(p, nrm, high):
        kind = F.floats(high, 'Kind')
        n = len(p)
        x, y, z = p[:, 0], np.abs(p[:, 1]), p[:, 2]
        t = y * sl                                                    # down the slope from the ridge
        col_i = np.floor((x - x0) / P + 0.5).astype(np.int64)       # a cover tile on each crest, a channel between
        cover = 0.5 + 0.5 * np.cos(2 * math.pi * (x - x0) / P)
        stagger = (col_i % 2) * 0.5 * L
        crs = np.floor((t + stagger) / L).astype(np.int64)
        fr = ((t + stagger) / L) % 1.0
        rnd = hash01(col_i, crs, np.sign(p[:, 1]).astype(np.int64) + 2)
        rnd2 = hash01(crs, col_i + 7)
        clay = np.stack([0.42 + 0.14 * rnd, 0.16 + 0.08 * rnd, 0.075 + 0.04 * rnd2], 1)
        clay = F.mix(clay, np.array([0.3, 0.2, 0.15]), (rnd2 > 0.82) * 0.6)                   # a few older, browner tiles
        grime = F.fbm(np.stack([x * 1.5, t * 0.25, np.sign(p[:, 1])], 1), 3)
        col = clay * (0.75 + 0.4 * grime)[:, None]
        col = col * (1 - 0.35 * F.smoothstep(0.55, 0.85, F.fbm(np.stack([x * 6.0, t * 0.4, z], 1), 3)))[:, None]  # rain-dark runs
        lichen = F.smoothstep(0.7, 0.76, F.fbm(p * 3.5 + 2.0, 3)) * (0.4 + 0.6 * cover)
        col = F.mix(col, np.array([0.5, 0.48, 0.34]), lichen * 0.7 * DECAY / 0.6)
        moss = F.smoothstep(0.55, 0.75, F.fbm(p * 1.2 + 5.0, 3)) * (1 - cover) * F.smoothstep(0.3, 0.8, fr) * DECAY / 0.6
        col = F.mix(col, np.array([0.05, 0.07, 0.025]), moss * 0.85)
        # every tile's lower end stands on the one beneath: the step at each course, the end a little chipped
        chip = F.smoothstep(0.7, 0.8, F.fbm(p * 12.0, 2)) * F.smoothstep(0.85, 1.0, fr)
        h = 0.014 * fr - 0.012 * F.smoothstep(0.97, 1.0, fr) + (rnd - 0.5) * 0.006 * fr - chip * 0.006 + (F.fbm(p * 20.0, 2) - 0.5) * 0.0015
        rough = 0.72 + 0.12 * grime + 0.1 * moss - 0.08 * cover
        # the ridge tiles bedded in lime mortar, and the mortar beads down the verges
        ridge_k, verge_k = kind > 0.5, kind > 1.5
        seg = (x - x0) / 0.4 % 1.0
        rcol = np.array([0.4, 0.17, 0.08]) * (0.75 + 0.4 * F.fbm(p * 2.0, 3))[:, None]
        mortar = np.array([0.6, 0.58, 0.52]) * (0.7 + 0.4 * F.fbm(p * 5.0, 3))[:, None]
        foot = F.smoothstep(0.06, 0.0, z - (board_z(0.0) + 0.06))
        rcol = F.mix(rcol, mortar, np.clip(foot + F.smoothstep(0.9, 1.0, seg) * 0.8, 0, 1))
        col = np.where(ridge_k[:, None] & ~verge_k[:, None], rcol, col)
        col = np.where(verge_k[:, None], mortar * (1 - 0.4 * F.smoothstep(0.6, 0.8, F.fbm(p * 2.0, 3)))[:, None], col)
        h = np.where(ridge_k & ~verge_k, 0.012 * seg - 0.01 * F.smoothstep(0.95, 1.0, seg) + (F.fbm(p * 15.0, 2) - 0.5) * 0.002, h)
        h = np.where(verge_k, (F.fbm(p * 8.0, 3) - 0.5) * 0.012, h)
        rough = np.where(ridge_k, 0.85, rough)
        return h, np.clip(col, 0, 1), rough

    roof_low = bake_pair(roof_high, roof_low, paint_roof, f'M_Bld_Rexa_TC1_V{v}_Roof', 1024 if QUICK else 2048, 0.05)

    # -------------------------------------------------- joinery: doors, casements, shutters, the balcony, rafters, boards
    wood, iron, glass = [], [], []
    for side in (-1, 1):
        dirn = np.array([0.0, side * 1.0, -slope]) / sl
        across = np.array([1.0, 0.0, 0.0])
        upv = np.cross(across, dirn) * side
        for x in np.arange(x0 + 0.15, x1 - 0.1, 0.55):                                  # rafter ends under the eave
            y_mid = D / 2 - 0.3 + (EAVE + 0.3) / 2
            c = np.array([x, side * y_mid, board_z(y_mid) - 0.065])
            wood.append(tag(obox('rafter', c, (across, dirn, upv), (0.045, (EAVE + 0.32) / 2, 0.065)), grain=dirn, kind=4))
        yb = run / 2
        c = np.array([0.0, side * yb, board_z(yb) + 0.015])
        wood.append(tag(obox('boards', c, (across, dirn, upv), ((x1 - x0) / 2 + 0.03, run * sl / 2, 0.015)), grain=dirn, kind=5))

    sh_col = PAINT[shutter]
    for key, u, z0, w, h, kind in OPEN:
        f = FACES[key]
        R = 0.24                                                   # the joinery stands 0.24 back in the 0.3 reveal
        if kind in ('door', 'backdoor'):
            g, r = 0.006, w / 2
            for s in (-1, 1):                                          # two leaves, a hair apart, each with its half of the arch
                if kind == 'door':
                    spring, a0 = h - r, math.acos(g / r)
                    arc = np.linspace(math.pi - a0, math.pi, 10) if s < 0 else np.linspace(0.0, a0, 10)
                    leaf = ([(u - r, 0.0), (u - g, 0.0)] if s < 0 else [(u + g, 0.0), (u + r, 0.0)]) + \
                        [(u + r * math.cos(a), spring + r * math.sin(a)) for a in arc]
                else:
                    leaf = [(u - r, 0.0), (u - g, 0.0), (u - g, h), (u - r, h)] if s < 0 else [(u + g, 0.0), (u + r, 0.0), (u + r, h), (u + g, h)]
                ob = tag(fprism('door', f, leaf, -R - 0.08, -R), grain=(0, 0, 1), painted=1.0, kind=1)
                ob['voxel'] = 0.006
                wood.append(ob)
            if kind == 'door':
                for zz in (0.9, 1.6):
                    iron.append(fbox('hinge', f, u - w / 2 + 0.05, u - w / 2 + 0.45, zz, zz + 0.05, -R, -R + 0.012))
                    iron.append(fbox('hinge', f, u + w / 2 - 0.45, u + w / 2 - 0.05, zz, zz + 0.05, -R, -R + 0.012))
                iron.append(F.tube('ring', [tuple(f.at(u + 0.18 + 0.06 * math.cos(a), 1.15 + 0.06 * math.sin(a), -R + 0.03))
                                            for a in np.linspace(0, 2 * math.pi, 13)], [0.009] * 13, 6))
            continue
        # the frame in the reveal
        for a0, a1, b0, b1 in ((u - w / 2, u - w / 2 + 0.07, z0, z0 + h), (u + w / 2 - 0.07, u + w / 2, z0, z0 + h),
                               (u - w / 2, u + w / 2, z0, z0 + 0.07), (u - w / 2, u + w / 2, z0 + h - 0.07, z0 + h)):
            wood.append(tag(fbox('frame', f, a0, a1, b0, b1, -R - 0.06, -R), grain=(0, 0, 1) if a1 - a0 < 0.1 else f.t, painted=1.0, kind=0))
        if kind == 'reja':
            # inside, plank postigos, closed or set ajar; outside, the reja: a box of bars standing off the wall
            for s in (-1, 1):
                ang = rng.choice([0.0, 0.0, 0.35, 0.9])
                hinge = f.at(u + s * (w / 2 - 0.07), z0 + 0.07, -R - 0.03)
                dirv = -f.t * s * math.cos(ang) - f.n * math.sin(ang)
                lw = w / 2 - 0.08
                c = hinge + dirv * lw / 2 + Z * (h - 0.14) / 2
                wood.append(tag(obox('postigo', c, (dirv, np.cross(Z, dirv), Z), (lw / 2, 0.02, (h - 0.14) / 2)), grain=Z, painted=1.0, kind=2))
            rw, rh, out = 0.9, 1.4, 0.13
            zb = z0 + h / 2 - rh / 2
            for k in range(9):
                uu = u - rw / 2 + 0.05 + (rw - 0.1) * k / 8
                iron.append(fbox('bar', f, uu - 0.011, uu + 0.011, zb, zb + rh, out - 0.011, out + 0.011))
            for zz in (zb, zb + 0.45, zb + rh - 0.45, zb + rh - 0.02):
                iron.append(fbox('rail', f, u - rw / 2, u + rw / 2, zz, zz + 0.035, out - 0.016, out + 0.016))
            for s in (-1, 1):
                for zz in (zb, zb + rh - 0.02):
                    iron.append(fbox('return', f, u + s * rw / 2 - 0.016, u + s * rw / 2 + 0.016, zz, zz + 0.035, 0.0, out))
                iron.append(fbox('stile', f, u + s * rw / 2 - 0.016, u + s * rw / 2 + 0.016, zb, zb + rh, out - 0.016, out + 0.016))
            for k in range(9):                                                         # spear tips along the top
                uu = u - rw / 2 + 0.05 + (rw - 0.1) * k / 8
                iron.append(F.cone('tip', tuple(f.at(uu, zb + rh, out)), tuple(f.at(uu, zb + rh + 0.09, out)), 0.02, 6))
            continue
        # glazed casements behind, shutters on the wall outside, open at whatever angle the household left them
        glass.append(fbox('glass', f, u - w / 2 + 0.07, u + w / 2 - 0.07, z0 + 0.07, z0 + h - 0.07, -R - 0.035, -R - 0.03))
        for k in range(1, 3):
            zz = z0 + 0.07 + (h - 0.14) * k / 3
            wood.append(tag(fbox('muntin', f, u - w / 2 + 0.07, u + w / 2 - 0.07, zz - 0.018, zz + 0.018, -R - 0.05, -R - 0.02), grain=f.t, painted=1.0))
        wood.append(tag(fbox('mullion', f, u - 0.025, u + 0.025, z0 + 0.07, z0 + h - 0.07, -R - 0.05, -R - 0.02), grain=(0, 0, 1), painted=1.0))
        for s in (-1, 1):
            ang = float(rng.choice([0.25, 1.4, 2.6, 3.0, 3.05]))
            lw = w / 2 + 0.03
            hinge = f.at(u + s * (w / 2 + 0.02), z0, 0.035)
            dirv = -f.t * s * math.cos(ang) + f.n * math.sin(ang)
            c = hinge + dirv * lw / 2 + Z * h / 2
            wood.append(tag(obox('shutter', c, (dirv, np.cross(Z, dirv), Z), (lw / 2, 0.02, h / 2)), grain=Z, painted=1.0, kind=3))
            for zz in (z0 + 0.25, z0 + h - 0.25):
                iron.append(F.blob('pintle', tuple(f.at(u + s * (w / 2 + 0.02), zz, 0.03)), (0.02, 0.02, 0.03), seg=8))

    if BALCONY[v]:
        f = FACES['front']
        half, deep, zf = 0.3 * W, 1.1, 3.4
        wood.append(tag(fbox('deck', f, -half, half, zf - 0.1, zf, 0.0, deep), grain=f.t, kind=5))
        for uu in np.linspace(-half + 0.12, half - 0.12, max(3, int(2 * half / 0.75) + 1)):     # carved canes under it
            prof = [(0.0, zf - 0.1), (deep - 0.04, zf - 0.1), (deep - 0.04, zf - 0.2), (deep - 0.3, zf - 0.24), (0.55, zf - 0.33),
                    (0.25, zf - 0.42), (0.0, zf - 0.48)]
            v3 = [f.at(uu - 0.06, z, d) for d, z in prof] + [f.at(uu + 0.06, z, d) for d, z in prof]
            m = len(prof)
            ob = tag(F.new_obj('cane', v3, [tuple(range(m)), tuple(range(2 * m - 1, m - 1, -1))] +
                               [(i, (i + 1) % m, m + (i + 1) % m, m + i) for i in range(m)]), grain=f.n, kind=4)
            ob['voxel'] = 0.008                                                    # its carved sides are one n-gon each: remeshed even
            wood.append(ob)
        prof = [(0.0, 0.028), (0.08, 0.03), (0.12, 0.02), (0.2, 0.036), (0.3, 0.022), (0.55, 0.03), (0.7, 0.02), (0.85, 0.028), (1.0, 0.026)]
        posts = []
        for uu in np.arange(-half + 0.06, half - 0.02, 0.13):
            posts.append(f.at(uu, zf, deep - 0.06))
        for s in (-1, 1):
            for dd in np.arange(0.08, deep - 0.1, 0.13):
                posts.append(f.at(s * (half - 0.06), zf, dd))
        for b in posts:
            wood.append(tag(turned('baluster', b, b + Z * 0.92, prof, 8), grain=(0, 0, 1), painted=1.0, kind=6))
        wood.append(tag(fbox('rail', f, -half, half, zf + 0.92, zf + 1.0, deep - 0.12, deep), grain=f.t, painted=1.0))
        wood.append(tag(fbox('rail', f, -half, half, zf, zf + 0.06, deep - 0.1, deep - 0.02), grain=f.t, painted=1.0))
        for s in (-1, 1):
            wood.append(tag(fbox('rail', f, s * half - 0.06 * (s + 1) / 2 - 0.0 * s, s * half + 0.06 * (1 - s) / 2, zf + 0.92, zf + 1.0, 0.0, deep),
                            grain=f.n, painted=1.0))

    def paint_wood(q, nq, high):
        grain = F.get_attr(high, 'Grain')
        grain = grain / np.maximum(np.linalg.norm(grain, axis=1, keepdims=True), 1e-6)
        painted, kind = F.floats(high, 'Painted'), F.floats(high, 'Kind')
        across = np.cross(grain, nq)
        across /= np.maximum(np.linalg.norm(across, axis=1, keepdims=True), 1e-6)
        g0, g1 = np.sum(q * grain, 1), np.sum(q * across, 1)
        pw = np.where(kind == 5, 0.16, 0.12)
        plank = np.floor(g1 / pw)
        fr = (g1 / pw) % 1.0
        gap = (1 - F.smoothstep(0.0, 0.04, fr)) + F.smoothstep(0.96, 1.0, fr)
        gap = gap * ((kind == 1) | (kind == 2) | (kind == 5))
        rnd = hash01(plank.astype(np.int64), (kind * 3).astype(np.int64))
        streak = F.fbm(np.stack([g0 * 0.7, g1 * 26.0, rnd * 10], 1), 3)
        timber = np.array([0.2, 0.15, 0.1]) * (0.7 + 0.5 * streak + 0.2 * rnd)[:, None]
        grey = F.mix(timber, np.array([0.3, 0.29, 0.26]) * (0.8 + 0.4 * streak)[:, None], np.full(len(q), 0.6 * DECAY / 0.6))  # silvered
        chips = F.smoothstep(0.6, 0.66, F.fbm(q * 3.0 + 3.0, 4) + 0.15 * F.smoothstep(1.2, 0.0, q[:, 2]) - 0.1 * painted)
        paint = np.array(sh_col) * (0.8 + 0.3 * F.fbm(q * 1.5, 3) + 0.08 * (streak - 0.5))[:, None]
        paint = F.mix(paint, np.array([0.55, 0.56, 0.5]), F.smoothstep(2.0, 6.0, q[:, 2]) * 0.25)          # sun-faded high up
        col = np.where((painted > 0.5)[:, None], F.mix(paint, grey, chips), grey)
        col = col * (1 - 0.6 * gap)[:, None]
        h = (streak - 0.5) * 0.002 - gap * 0.006 - (painted > 0.5) * (1 - chips) * 0.0 + (painted > 0.5) * chips * -0.0008
        # louvres on the shutters, iron studs on the door, the cut ends of the rafters and canes
        louv = (kind == 3) * (0.5 + 0.5 * np.cos(q[:, 2] / 0.06 * 2 * math.pi))
        h = h + louv * 0.006
        col = col * (1 - 0.25 * (kind == 3) * (1 - louv))[:, None]
        sx, sz = (g1 / 0.24) % 1.0 - 0.5, (q[:, 2] / 0.3) % 1.0 - 0.5
        stud = (kind == 1) * F.smoothstep(0.03, 0.015, np.hypot(sx * 0.24, sz * 0.3))
        h = h + stud * 0.012
        col = F.mix(col, np.array([0.03, 0.028, 0.026]), stud)
        rough = 0.78 - 0.18 * (painted > 0.5) * (1 - chips) + 0.1 * gap - 0.3 * stud
        return h, np.clip(col, 0, 1), rough, stud * 0.8

    def paint_iron(q, nq, high):
        rust = F.smoothstep(0.5, 0.7, F.fbm(q * 4.0, 4) + 0.25 * F.smoothstep(1.6, 0.9, q[:, 2]))
        col = F.mix(np.array([0.025, 0.024, 0.023]) * (0.8 + 0.4 * F.fbm(q * 9.0, 2))[:, None], np.array([0.2, 0.085, 0.035]), rust)
        return (F.fbm(q * 30.0, 2) - 0.5) * 0.0015 + rust * (F.fbm(q * 60.0, 2) - 0.5) * 0.002, col, 0.45 + 0.4 * rust, 0.7 * (1 - rust)

    def hard(objs, material, paint, res, step):
        highs = []
        for o in objs:                                   # a big flat leaf is remeshed even; the rest have their long edges split
            if o.get('voxel'):
                hi = voxel(o, o['voxel'], o.name + '_h')
                t = list(o['tag'])
                tag(hi, tuple(t[:3]), t[3], t[4])
            else:
                hi = densify(F.duplicate(o, o.name + '_h'), step)
            highs.append(hi)
        high = F.join(material + '_high', highs)         # no subdivision modifier here: it runs out of memory on the canes' n-gons
        low = F.join(material + '_low', objs)
        return bake_pair(high, low, paint, material, res, 0.012)

    wood_low = hard(wood, f'M_Bld_Rexa_TC1_V{v}_Wood', paint_wood, 512 if QUICK else 2048, 0.025 if QUICK else 0.0125)
    iron_low = hard(iron, f'M_Bld_Rexa_TC1_V{v}_Iron', paint_iron, 256 if QUICK else 1024, 0.02)
    glass_low = F.join('glass', glass)
    F.assign(glass_low, F.flat_material(f'M_Bld_Rexa_TC1_V{v}_Glass', (0.012, 0.016, 0.02), rough=0.12))
    for ob in (wood_low, iron_low):
        for nm in ('Grain', 'Painted', 'Kind'):
            F.strip(ob, (nm,))
    name = f'SM_Bld_Rexa_TC1_V{v}'
    house = F.join(name, [walls_low, roof_low, wood_low, iron_low, glass_low])
    for nm in ('Col', 'Rough', 'Metal', 'Kind', 'Grain', 'Painted'):
        F.strip(house, (nm,))
    nbytes = F.export_gltf(OUT, name, [house])
    print('FORGE', name, 'W x D x H', W, D, H, 'tris', sum(len(p.vertices) - 2 for p in house.data.polygons), 'bytes', nbytes)
    return house, (W, D, H)


def present(v, dims):
    W, D, H = dims
    F.stage(ground='cobble', fog=0.0, hdri_strength=1.0, tint=(1.0, 1.0, 1.0), relief=0.04)
    F.light('sun', 'SUN', (-30, -40, 40), (0, 0, 0), 4.5, (1.0, 0.93, 0.82), 1.2)
    shots = [('', (-W * 0.9 - 5.0, -D / 2 - 11.0, 1.7), (0.0, 0.0, H * 0.55), 28),
             ('_Door', (2.2, -D / 2 - 4.2, 1.6), (-0.4, -D / 2, 1.6), 32),
             ('_Eave', (-W / 2 - 1.5, -D / 2 - 4.5, 1.7), (-W / 2 + 1.5, -D / 2, H - 0.2), 28)]
    os.makedirs(SHOTS, exist_ok=True)
    detail = '--all-shots' in A or (not QUICK and v == 1)                 # the balcony house carries the close-ups
    for suffix, eye, target, lens in shots[:None if detail else 1]:
        F.shoot(os.path.join(SHOTS, f'Rexa_TC1_V{v}{suffix}.png'), eye, target, lens, (960, 540) if QUICK else (1920, 1080), 24 if QUICK else 96)


if __name__ == '__main__':                      # stilt.py and the other kits borrow the joinery above without building Rexa
    for v in VARIANTS:
        F.reset()
        house, dims = build(v)
        present(v, dims)
    F.done()

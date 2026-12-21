"""The Jungle Warden (docs/design/bosses/jungle_warden.md, section 2).

Four and a half metres, vaguely humanoid, built from twisted vines, ancient stone slabs and weathered armour fragments;
his skeleton is ironwood roots grown over and through stone artefacts. A carved wooden mask with no eyes, only two black
hollows. Moss and small flowers on his back and shoulders. The left arm much larger than the right. A hollow chest where a
green light pulses slowly. Vines run from his feet into the temple floor. Faces +X, +Y is his left, z = 0 is the floor.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy  # first: the bpy wheel provides mathutils
import numpy as np
from mathutils import Vector

import forge as F

OPT = F.args()
QUICK = OPT['quick']
rng = np.random.default_rng(0x57A2)
Z = Vector((0, 0, 1))

F.reset()
parts, SLABS = [], []


def stone(name, c, half, rot=(0, 0, 0)):
    ob, inv, hf = F.slab(name, c, half, rot)
    SLABS.append((inv, hf))
    parts.append(ob)


# legs of root, a slight stride; the feet's roots run out into the floor
LEG_L = [(0.0, 0.34, 2.2), (0.3, 0.46, 1.25), (0.08, 0.48, 0.2)]
LEG_R = [(0.0, -0.34, 2.2), (0.12, -0.46, 1.2), (-0.14, -0.48, 0.2)]
parts += F.bundle('leg', LEG_L, 5, 0.13, 0.1, 0.11, 0.085, 0.7, 11)
parts += F.bundle('leg', LEG_R, 5, 0.12, 0.1, 0.11, 0.085, -0.6, 12)
for ankle in (LEG_L[-1], LEG_R[-1]):
    for k in range(8):
        a = 2 * math.pi * k / 8 + rng.uniform(-0.25, 0.25)
        reach = rng.uniform(0.6, 1.15)
        ank = Vector(ankle)
        pts = [ank, ank + Vector((0.35 * reach * math.cos(a), 0.35 * reach * math.sin(a), -0.02)),
               ank + Vector((0.75 * reach * math.cos(a + 0.2), 0.75 * reach * math.sin(a + 0.2), -0.12)),
               ank + Vector((reach * math.cos(a + 0.3), reach * math.sin(a + 0.3), -0.3))]
        parts.append(F.tube('root', F.spline(pts, 4), [0.085 - 0.005 * i for i in range(13)], 10))
# the pelvis: temple blocks the roots have grown round
stone('pelvis', (-0.05, 0.12, 2.2), (0.3, 0.33, 0.2), (0.06, 0.1, 0.25))
stone('pelvis', (0.03, -0.27, 2.26), (0.22, 0.22, 0.16), (0.2, -0.12, -0.4))
parts += F.bundle('girdle', [(0.0, -0.58, 2.3), (0.36, 0.0, 2.18), (0.0, 0.58, 2.3)], 3, 0.04, 0.04, 0.06, 0.06, 1.0, 13)
# the trunk: a spine of roots, ribs round a hollow chest
parts += F.bundle('spine', [(-0.27, 0.0, 2.2), (-0.34, 0.0, 2.95), (-0.14, 0.0, 3.6), (0.2, 0.0, 3.98)], 5, 0.11, 0.08, 0.09, 0.07, 0.8, 30)
HEART = Vector((0.08, 0.0, 3.0))
for rib in range(6):
    z = 2.5 + 0.21 * rib + rng.uniform(-0.035, 0.035)
    lean = 0.22 * ((z - 2.25) / 1.6) ** 2
    depth, wide = 0.5 - 0.03 * rib, 0.56 + 0.045 * rib
    for s in (1, -1):
        arc = []
        drop = rng.uniform(0.28, 0.42)                     # ribs fall toward the front, each its own way
        reach = rng.uniform(0.42, 0.62)                    # and stop short at different places round the hollow
        wob = rng.uniform(0, 6.0)
        for k in range(8):
            a = math.pi - (math.pi - reach) * k / 7
            arc.append((-0.07 + lean + depth * math.cos(a), s * wide * math.sin(a) * (1 + 0.05 * math.sin(k + wob)), z - drop * (k / 7) ** 1.6 + 0.03 * math.sin(k * 1.3 + wob)))
        parts += F.bundle('rib', arc, 2, 0.028, 0.01, 0.058, 0.026, 0.5, 40 + rib * 2 + (s > 0), 3)   # thick at the spine, thin at the tip
        if rib < 5:                                                  # a rootlet down to the rib below, gripping it
            k0 = int(rng.integers(2, 5))
            top = Vector(arc[k0])
            pts = [top, top + Vector((0.02, s * 0.02, -0.1)), top + Vector((rng.uniform(-0.03, 0.03), s * rng.uniform(0.0, 0.05), -0.21))]
            parts.append(F.tube('rootlet', F.spline(pts, 4), [0.026 - 0.0012 * i for i in range(9)], 8))
# fine roots grown across the hollow, caging the heart's light (it shows between them)
for k in range(5):
    s = 1 if k % 2 else -1
    yk = -0.09 + 0.045 * k
    pts = [HEART + Vector((-0.06, s * 0.2, 0.2 - 0.03 * k)), HEART + Vector((0.12, yk + s * 0.05, 0.05 - 0.02 * k)),
           HEART + Vector((0.15, yk, -0.04 * k + 0.02)), HEART + Vector((-0.04, -s * 0.19, -0.2 + 0.02 * k))]
    parts.append(F.tube('cage', F.spline(pts, 5), [0.022 + 0.004 * math.sin(i * 0.7) for i in range(16)], 8))
# the back: stone grown into him
stone('back', (-0.5, 0.18, 3.35), (0.1, 0.32, 0.36), (0.18, -0.32, 0.12))
stone('back', (-0.47, -0.24, 2.95), (0.09, 0.24, 0.28), (-0.25, -0.22, -0.1))
# shoulders and arms; the left grown far heavier over the centuries, an artefact caught in its forearm
SH_L, SH_R = Vector((0.12, 0.8, 3.64)), Vector((0.1, -0.64, 3.52))
stone('shoulder', SH_L + Vector((-0.05, 0.02, 0.2)), (0.32, 0.26, 0.1), (-0.45, 0.15, 0.3))
parts += F.bundle('yoke', [(0.0, 0.0, 3.62), SH_L], 4, 0.08, 0.12, 0.08, 0.1, 0.4, 31)
parts += F.bundle('yoke', [(0.0, 0.0, 3.56), SH_R], 3, 0.06, 0.07, 0.07, 0.065, -0.4, 32)
ARM_L = [SH_L, (0.4, 1.1, 2.62), (0.62, 1.04, 1.45), (0.68, 1.0, 1.02)]
parts += F.bundle('arm', ARM_L, 7, 0.19, 0.14, 0.12, 0.1, 0.9, 33)
stone('artefact', (0.52, 1.08, 2.02), (0.15, 0.21, 0.25), (0.4, -0.35, 0.6))
for k in range(5):
    a = -0.9 + 0.45 * k
    w = Vector(ARM_L[-1])
    kn = w + Vector((0.16 * math.cos(a), 0.16 * math.sin(a), -0.08))
    tip = w + Vector((0.42 * math.cos(a) + 0.06, 0.42 * math.sin(a), -0.6 + (0.25 if k == 0 else 0.0)))
    parts.append(F.tube('finger', F.spline([w, kn, kn.lerp(tip, 0.5) + Vector((0.07, 0, 0.06)), tip], 4), [0.11 - 0.006 * i for i in range(13)], 10))
ARM_R = [SH_R, (0.22, -0.84, 2.72), (0.48, -0.76, 2.08), (0.56, -0.72, 1.86)]
parts += F.bundle('arm', ARM_R, 3, 0.065, 0.05, 0.07, 0.055, -0.8, 34)
for k in range(4):
    a = -0.6 + 0.4 * k
    w = Vector(ARM_R[-1])
    parts.append(F.tube('finger', [w, w + Vector((0.08 * math.cos(a), 0.08 * math.sin(a), -0.12)), w + Vector((0.12 * math.cos(a), 0.14 * math.sin(a), -0.3))], [0.045, 0.035, 0.018], 8))
# the head: a knot of root behind the mask, roots swept back like a crown
FACE = Vector((0.58, 0.0, 4.16))
parts.append(F.blob('knot', (0.3, 0.0, 4.14), (0.3, 0.29, 0.36)))
for k in range(9):
    y = -0.26 + 0.065 * k + rng.uniform(-0.02, 0.02)
    ln = rng.uniform(0.7, 1.15)
    pts = [(0.4, y * 0.7, 4.36), (0.12, y * 1.2, 4.52 - 0.3 * abs(y)), (-0.2 * ln, y * 1.45, 4.32 - 0.25 * ln), (-0.32 * ln, y * 1.5, 3.98 - 0.3 * ln)]
    parts.append(F.tube('crown', F.spline(pts, 4), [0.05 - 0.003 * i for i in range(13)], 8))
# moss clods on the back and shoulders
BEDS = [(-0.58, 0.0, 3.74), (-0.6, 0.36, 3.66), (-0.58, -0.36, 3.6), (0.05, 0.86, 3.96), (0.12, -0.64, 3.76), (-0.34, 0.1, 3.92), (-0.5, 0.0, 3.3)]
for b in BEDS:
    parts.append(F.blob('clod', b, (rng.uniform(0.2, 0.3), rng.uniform(0.2, 0.3), rng.uniform(0.07, 0.12)), seg=14))

skin = F.fuse('warden_skin', parts, 0.035 if QUICK else 0.017, smooth=3)
low = F.retopo(skin, 'SM_Boss_JungleWarden', 30000 if QUICK else 85000)
high = F.subdivide(skin, 1 if QUICK else 2)
print('FORGE high verts', len(high.data.vertices), 'low tris', len(low.data.polygons))

# ------------------------------------------------------------------ sculpt and paint: bark, stone, moss

p = F.co(high)
n = F.normals(high)
is_stone = np.zeros(len(p))
for inv, hf in SLABS:
    is_stone = np.maximum(is_stone, F.box_mask(p, inv, hf, 0.03))
clod = np.zeros(len(p))
for b in BEDS:
    clod = np.maximum(clod, F.smoothstep(0.34, 0.2, np.linalg.norm((p - np.array(b)) / np.array([1.0, 1.0, 0.45]), axis=1)))
clod *= 1 - is_stone * 0.5
# bark: long furrows down the grain, plates that crack across, knots
furrow = np.abs(F.fbm(p * np.array([22.0, 22.0, 3.5]), 4) - 0.5) * 2
plate_d, plate_c, plate_id = F.cells(p * np.array([9.0, 9.0, 3.0]), 0.2)
knot = F.smoothstep(0.75, 0.9, F.fbm(p * 3.5 + 7.0, 3))
h_bark = -(1 - furrow) ** 2 * 0.014 + plate_d * 0.006 - plate_c * 0.008 + knot * 0.015 + (F.fbm(p * 60, 2) - 0.5) * 0.003
# stone: worn faces, chipped arrises, old carving lines, pits
chip = F.smoothstep(0.62, 0.8, F.fbm(p * 6.0 + 3.0, 4))
carve = F.smoothstep(0.035, 0.0, np.abs(((p[:, 2] * 5.5 + p[:, 1] * 1.2) % 1.0) - 0.5)) * F.smoothstep(0.4, 0.6, F.fbm(p * 1.5 + 20, 2))
h_stone = -chip * 0.03 - carve * 0.012 + (F.fbm(p * 30, 3) - 0.5) * 0.006 - F.smoothstep(0.7, 0.85, F.fbm(p * 45, 2)) * 0.006
h_clod = (F.fbm(p * 14, 4) - 0.5) * 0.05 + (F.fbm(p * 50, 2) - 0.5) * 0.012
h = h_bark * (1 - is_stone) + h_stone * is_stone
h = h * (1 - clod) + h_clod * clod
F.push(high, h)

bark = np.tile(np.array([0.075, 0.052, 0.035]), (len(p), 1)) * (0.6 + 0.9 * F.fbm(p * 4, 4))[:, None]
bark = F.mix(bark, np.array([0.2, 0.15, 0.1]), furrow ** 2 * 0.55)                                   # weathered ridges
bark *= (1 - 0.6 * (1 - furrow) ** 3)[:, None]
grey = np.tile(np.array([0.3, 0.31, 0.27]), (len(p), 1)) * (0.7 + 0.6 * F.fbm(p * 3, 4))[:, None]
grey = F.mix(grey, np.array([0.1, 0.11, 0.09]), np.clip(chip * 0.7 + carve * 0.8, 0, 1))
grey = F.mix(grey, np.array([0.52, 0.54, 0.4]), F.smoothstep(0.62, 0.7, F.fbm(p * 11 + 5, 3)) * 0.7)   # lichen
col = F.mix(bark, grey, is_stone)
up = F.smoothstep(0.2, 0.8, n[:, 2])
high_up = F.smoothstep(2.6, 3.6, p[:, 2])
moss = np.clip(clod + up * high_up * F.smoothstep(0.4, 0.6, F.fbm(p * 5 + 9, 4)) + up * F.smoothstep(0.6, 0.75, F.fbm(p * 2.5 + 1, 3)) * 0.7, 0, 1)
col = F.mix(col, np.array([0.07, 0.13, 0.03]) * (0.6 + 0.9 * F.fbm(p * 35, 2))[:, None], moss)
damp = F.smoothstep(0.6, 0.0, p[:, 2])
col *= (1 - 0.4 * damp)[:, None]
# the heart's light on everything that faces it inside the chest
to_heart = np.array(HEART) - p
dist = np.linalg.norm(to_heart, axis=1)
facing = np.clip(np.sum(n * to_heart, axis=1) / np.maximum(dist, 1e-6), 0, 1)
bathed = F.smoothstep(0.85, 0.2, dist) * (0.25 + 0.75 * facing)
col = F.mix(col, np.array([0.2, 0.7, 0.2]), bathed * 0.25)              # a stain of it; the stage lights do the rest
F.set_attr(high, 'Col', col)
F.set_attr(high, 'Rough', np.repeat(np.clip(0.75 + 0.2 * moss - 0.15 * is_stone * (1 - moss) - 0.2 * damp, 0.2, 1)[:, None], 3, 1))
F.set_attr(high, 'Emit', np.outer(bathed ** 2 * 0.25, np.array([0.25, 1.0, 0.22])))   # faint: the light is the heart's, not the wood's

maps = F.bake_maps(high, low, 1024 if QUICK else 4096, 0.03, 8 if QUICK else 32, OPT['tmp'])
F.assign(low, F.game_material('M_Boss_Warden_Body', *maps[:3], emit=maps[3], emit_strength=1.5))
bpy.data.objects.remove(high)

# ------------------------------------------------------------------ the mask, the armour, the heart

extra = []
def face_width(z):
    """Half width of the mask at height z (face space): a long face, broad at the brow, tapering to a narrow chin."""
    return np.interp(z, [-0.4, -0.37, -0.3, -0.2, -0.06, 0.08, 0.2, 0.27, 0.3], [0.0, 0.045, 0.12, 0.185, 0.232, 0.252, 0.258, 0.245, 0.0])


def mask_outline(y, z):
    """Inside the mask's silhouette: the face, a crown of three flames rising from the diadem, a chip broken from the right jaw."""
    inside = np.abs(y) < face_width(z)
    for cy, top, half in ((0.0, 0.58, 0.075), (-0.145, 0.48, 0.058), (0.145, 0.48, 0.058)):
        t = np.clip((z - 0.25) / (top - 0.25), 0.0, 1.0)
        hw = half * (1.0 - t) ** 0.75 * (1.0 + 0.22 * np.sin(t * 7.5 + cy * 20))       # the flame's wavering edge
        lean = 0.025 * t * t * np.sign(cy)                                              # the side flames lean out
        inside |= (z >= 0.25) & (z <= top) & (np.abs(y - cy - lean) < hw)
    chip = ((y + 0.205) / 0.05) ** 2 + ((z + 0.15) / 0.075) ** 2 < 1.0
    return inside & ~chip


def almond(y, z, s):
    """Distance measure for the eyeless hollow on side s: below 1 inside an almond slanted up and out."""
    cy, cz, ang = s * 0.098, 0.068, s * 0.3
    u = (y - cy) * math.cos(ang) + (z - cz) * math.sin(ang)
    v = -(y - cy) * math.sin(ang) + (z - cz) * math.cos(ang)
    half = 0.031 * np.clip(1.0 - (u / 0.074) ** 2, 1e-4, 1.0)
    return np.where(np.abs(u) < 0.074, np.abs(v) / half, 9.0)


def mask_forms(y, z):
    """The deep carving that must be real geometry: the hollows, the brow, the nose, the mouth, cheekbones, the diadem."""
    gauss = lambda cy, cz, r: np.exp(-(((y - cy) ** 2 + (z - cz) ** 2) / (r * r)))
    h = np.zeros_like(y)
    hollow = np.zeros_like(y)
    for s in (-1, 1):
        d = almond(y, z, s)
        hol = F.smoothstep(1.0, 0.8, d)
        hollow = np.maximum(hollow, hol)
        h += F.smoothstep(1.55, 1.12, d) * (1 - hol) * 0.009            # the carved lid round each hollow
        h += gauss(s * 0.15, -0.02, 0.055) * 0.011                       # cheekbones
    h -= hollow * 0.058
    zb = 0.152 - 0.55 * (np.abs(y) - 0.1) ** 2                           # the brow ridge arching over both hollows
    h += F.smoothstep(0.024, 0.007, np.abs(z - zb)) * F.smoothstep(0.235, 0.2, np.abs(y)) * 0.017
    h += F.smoothstep(0.032, 0.012, np.abs(y) + np.abs(z - 0.178)) * 0.013  # the urna between the brows
    t = np.clip((0.12 - z) / 0.2, 0.0, 1.0)                              # the nose: a long ridge from the brow, broad at the tip
    w = 0.016 + 0.024 * t
    h += F.smoothstep(w, w * 0.35, np.abs(y)) * F.smoothstep(0.14, 0.1, z) * F.smoothstep(-0.1, -0.065, z) * (0.012 + 0.026 * t)
    for s in (-1, 1):
        h += gauss(s * 0.034, -0.068, 0.018) * 0.012                     # the wings of the nose
        h -= gauss(s * 0.019, -0.083, 0.007) * 0.008                     # nostrils
    h -= F.smoothstep(0.006, 0.0, np.abs(y)) * F.smoothstep(-0.09, -0.11, z) * F.smoothstep(-0.155, -0.135, z) * 0.004  # philtrum
    zm = -0.162 - 0.3 * y * y                                            # the closed mouth, corners down: solemn, not smiling
    lips = F.smoothstep(0.092, 0.07, np.abs(y))
    h += F.smoothstep(0.02, 0.006, z - zm - 0.012) * (z > zm) * lips * 0.01 * (1 + 0.4 * np.cos(y * 70))
    h += F.smoothstep(0.024, 0.008, zm - z - 0.014) * (z < zm) * lips * 0.012
    h -= F.smoothstep(0.0045, 0.0015, np.abs(z - zm)) * lips * 0.011
    h += gauss(0.0, -0.3, 0.045) * 0.012                                 # the chin
    band = F.smoothstep(0.196, 0.206, z) * F.smoothstep(0.282, 0.27, z)  # the diadem band under the flames
    h += band * 0.009
    h += F.smoothstep(0.27, 0.3, z) * 0.012                              # the flames stand proud of the brow
    return h, hollow


def build_mask(res):
    """The mask on a polar grid about the face's centre, so its silhouette follows mask_outline exactly (no stair steps)."""
    na, nr = res
    cy, cz = 0.0, 0.04
    angles = np.linspace(0.0, 2 * math.pi, na, endpoint=False)
    reach = np.zeros(na)
    for k, a in enumerate(angles):                     # march out to the first exit, then bisect it
        dy, dz = math.cos(a), math.sin(a)
        t = 0.0
        while t < 0.8 and mask_outline(np.array([cy + dy * (t + 0.002)]), np.array([cz + dz * (t + 0.002)]))[0]:
            t += 0.002
        lo, hi = t, t + 0.002
        for _ in range(8):
            mid = (lo + hi) / 2
            if mask_outline(np.array([cy + dy * mid]), np.array([cz + dz * mid]))[0]:
                lo = mid
            else:
                hi = mid
        reach[k] = lo
    # the reach is smoothed a little round the rim, so the silhouette reads as cut wood, not a jagged plot
    reach = np.convolve(np.concatenate([reach[-2:], reach, reach[:2]]), np.ones(5) / 5.0, mode='valid')
    fr = (np.arange(1, nr + 1) / nr)
    Yg = cy + np.outer(fr, reach * np.cos(angles))
    Zg = cz + np.outer(fr, reach * np.sin(angles))
    big, _ = mask_forms(Yg, Zg)
    curve = 0.12 * np.sqrt(np.clip(1 - (Yg / 0.33) ** 2, 0, 1)) * np.sqrt(np.clip(1 - ((Zg - 0.02) / 0.68) ** 2, 0, 1))
    X = FACE.x + curve + big
    c0 = mask_forms(np.array([cy]), np.array([cz]))[0][0]
    verts = [(FACE.x + 0.12 * math.sqrt(max(0.0, 1 - ((cz - 0.02) / 0.68) ** 2)) + c0, FACE.y + cy, FACE.z + cz)]
    for r in range(nr):
        for k in range(na):
            verts.append((X[r, k], FACE.y + Yg[r, k], FACE.z + Zg[r, k]))
    vid = lambda r, k: 1 + r * na + (k % na)
    faces = [(0, vid(0, k), vid(0, k + 1)) for k in range(na)]
    for r in range(nr - 1):
        for k in range(na):
            faces.append((vid(r, k), vid(r + 1, k), vid(r + 1, k + 1), vid(r, k + 1)))
    ob = F.new_obj('mask', verts, faces)
    sol = ob.modifiers.new('thick', 'SOLIDIFY')
    sol.thickness = 0.03
    sol.offset = -1.0
    sol.use_even_offset = False                 # even thickness can spike at the sharp corners of the outline
    F.apply_modifier(ob, sol)
    return ob


def paint_mask(q, nq):
    """Old temple carving: patra scrolls on the cheeks, leaves on the diadem, flame lines in the crown, grain, a split down
    the left side, chisel facets; dark wood with lime still in the cuts, red ochre worn from the lips, moss in the low places."""
    y, z = q[:, 1] - FACE.y, q[:, 2] - FACE.z
    front = F.smoothstep(-0.2, 0.3, nq[:, 0])
    _, hollow = mask_forms(y, z)
    grooves = np.zeros(len(q))
    for s in (-1, 1):                                                    # patra scrolls: a spiral cut on each cheek
        dy, dz = y - s * 0.168, z + 0.088
        r = np.sqrt(dy * dy + dz * dz) / 0.062
        th = np.arctan2(dz, dy * s) / (2 * math.pi)
        spiral = np.abs(((r * 3.2 - th) % 1.0) - 0.5)
        grooves = np.maximum(grooves, F.smoothstep(0.14, 0.05, spiral) * F.smoothstep(1.05, 0.9, r) * F.smoothstep(0.08, 0.2, r))
    band = F.smoothstep(0.198, 0.206, z) * F.smoothstep(0.28, 0.272, z)
    for k in range(-4, 5):                                               # a row of carved leaves on the diadem
        ly, lz = (y - k * 0.052) / 0.022, (z - 0.239) / 0.032
        leaf = np.abs(ly) - 0.75 * np.clip(1 - lz * lz, 0, 1) ** 0.5
        grooves = np.maximum(grooves, F.smoothstep(0.16, 0.04, np.abs(leaf)) * band * (np.abs(lz) < 1))
    grooves = np.maximum(grooves, F.smoothstep(0.0025, 0.0008, np.abs(z - 0.2)) * (np.abs(y) < 0.25))
    grooves = np.maximum(grooves, F.smoothstep(0.0025, 0.0008, np.abs(z - 0.278)) * (np.abs(y) < 0.24))
    crown = F.smoothstep(0.29, 0.32, z)                                  # flame lines following each flame upward
    for cy in (0.0, -0.145, 0.145):
        lines = np.abs((((y - cy) / 0.012 + (z - 0.3) * 2.0 * np.sign(y - cy + 1e-9)) % 1.0) - 0.5)
        grooves = np.maximum(grooves, F.smoothstep(0.12, 0.04, lines) * crown * (np.abs(y - cy) < 0.06))
    grain = F.fbm(np.stack([y * 90.0, z * 9.0, q[:, 0] * 30.0], 1), 4)
    split = F.smoothstep(0.003, 0.0, np.abs(y - (0.118 + 0.012 * np.sin(z * 19) + 0.01 * (F.fbm(q * 9.0, 2) - 0.5)))) * F.smoothstep(-0.1, 0.05, z)
    facets = F.cells(q / 0.011, 0.25)[0]
    h = (-grooves * 0.0035 - split * 0.007 + (grain - 0.5) * 0.0016 + (facets - 0.5) * 0.0009) * front
    wood = np.tile(np.array([0.2, 0.125, 0.07]), (len(q), 1)) * (0.65 + 0.7 * grain)[:, None]
    high = F.smoothstep(0.004, 0.02, q[:, 0] - (FACE.x + 0.12 * np.sqrt(np.clip(1 - (y / 0.33) ** 2, 0, 1)) * np.sqrt(np.clip(1 - ((z - 0.02) / 0.68) ** 2, 0, 1))))
    c = F.mix(wood, np.array([0.42, 0.3, 0.18]), high * 0.55)                                             # handled high points
    lime = F.smoothstep(0.45, 0.6, F.fbm(q * 23.0 + 5.0, 3))
    c = F.mix(c, np.array([0.05, 0.03, 0.02]), np.clip(grooves + split, 0, 1) * 0.85)                    # grime in the cuts
    c = F.mix(c, np.array([0.62, 0.6, 0.52]), np.clip(grooves, 0, 1) * lime * 0.75)                      # old lime left in some
    zm = -0.162 - 0.3 * y * y
    lips = F.smoothstep(0.03, 0.01, np.abs(z - zm)) * F.smoothstep(0.095, 0.07, np.abs(y))
    c = F.mix(c, np.array([0.24, 0.07, 0.04]), lips * F.smoothstep(0.45, 0.62, F.fbm(q * 40.0, 3)) * 0.6)  # red ochre, mostly worn away
    c = F.mix(c, np.array([0.0, 0.0, 0.0]), hollow)
    rim = F.smoothstep(1.7, 1.0, np.minimum(almond(y, z, -1), almond(y, z, 1))) * (1 - hollow)
    c = F.mix(c, np.array([0.02, 0.015, 0.012]), rim * 0.7)                                              # soot round the hollows
    moss = np.clip(F.smoothstep(0.55, 0.7, F.fbm(q * 14.0 + 9.0, 3)) * (F.smoothstep(-0.18, -0.36, z) + grooves * 0.5), 0, 1)
    c = F.mix(c, np.array([0.06, 0.11, 0.03]), moss * (1 - hollow) * 0.85)
    c = F.mix(c, np.array([0.1, 0.07, 0.045]), (1 - front) * 0.8)                                       # the unseen back
    return h, c, 0.55 + 0.3 * grain + 0.15 * np.clip(grooves, 0, 1) - 0.25 * high


mask = build_mask((180, 26) if QUICK else (240, 40))           # the fine carving is baked; the game mesh keeps the forms
extra.append(F.bake_part(mask, 'M_Boss_Warden_Mask', paint_mask, 512 if QUICK else 2048, 1 if QUICK else 2, 0.015, OPT['tmp']))


def leg_frame(top, bottom, at_z):
    """A frame on a leg at height at_z: its axis up the leg, ez to the front, ey to his left."""
    top, bottom = np.array(top, float), np.array(bottom, float)
    up = (top - bottom) / np.linalg.norm(top - bottom)
    o = bottom + (top - bottom) * (at_z - bottom[2]) / (top[2] - bottom[2])
    fwd = np.array([1.0, 0.0, 0.0]) - up * up[0]
    fwd /= np.linalg.norm(fwd)
    return o, (up, np.cross(up, fwd), fwd)


# armour fragments, plate that was made to be worn: a pauldron with its lames on the right shoulder, a broken piece of cuirass,
# a greave on the left shin, a hoop round the right thigh. Rivets where plates were joined; rolled edges where they were finished.
armour, RIVETS = [], []
PS = np.array(SH_R) + np.array([0.0, -0.06, 0.06])
PAX = ((1, 0, 0), (0, -1, 0), (0, 0, 1))                             # along the shoulder, out to his right, up


def paul_r(x, b, k=0):
    return ((0.27 - 0.011 * k) + (0.05 * float(F.smoothstep(-0.22, -0.42, b)) if k == 0 else 0.0)) * math.sqrt(max(0.05, 1 - (x / (0.34 - 0.012 * k)) ** 2))


paul_edge = lambda x: 1.12 - 0.26 * math.exp(-((x - 0.13) / 0.045) ** 2)  # a bite broken from the lower edge, forward
armour.append(F.shell('pauldron', PS, PAX, paul_r, (-0.26, 0.26), lambda x: (-0.42 + 0.12 * (x / 0.26) ** 2, paul_edge(x)), (44, 32), 0.018))
for k in (1, 2, 3):
    hx = 0.25 - 0.02 * k
    armour.append(F.shell('lame', PS, PAX, lambda x, b, k=k: paul_r(x, b, k), (-hx, hx), lambda x, k=k: (0.98 + 0.27 * (k - 1), 1.3 + 0.27 * (k - 1)), (30, 10), 0.014))
    for s in (-1, 1):                                                # each lame hangs on a rivet at either end
        b = 1.14 + 0.27 * (k - 1)
        x = s * (hx - 0.035)
        RIVETS.append(PS + np.array(PAX[0]) * x + (paul_r(x, b, k) + 0.002) * (math.cos(b) * np.array(PAX[2]) + math.sin(b) * np.array(PAX[1])))
for xs in ((-0.25, 0.075), (0.185, 0.25)):                          # the rolled lower edge, broken where the bite is
    pts = [PS + np.array(PAX[0]) * x + (paul_r(x, paul_edge(x)) + 0.004) * (math.cos(paul_edge(x)) * np.array(PAX[2]) + math.sin(paul_edge(x)) * np.array(PAX[1]))
           for x in np.linspace(*xs, 10)]
    armour.append(F.tube('roll', [tuple(p) for p in pts], [0.011] * len(pts), 8))
for x in (-0.19, -0.09, 0.01, 0.22):
    b = paul_edge(x) - 0.06
    RIVETS.append(PS + np.array(PAX[0]) * x + (paul_r(x, b) + 0.002) * (math.cos(b) * np.array(PAX[2]) + math.sin(b) * np.array(PAX[1])))
# the cuirass piece: the left breast of a plate grown into his chest, its edges broken, not cut
armour.append(F.shell('breast', (-0.05, 0.0, 3.2), ((0, 0, 1), (0, 1, 0), (1, 0, 0)), lambda x, b: 0.55 + 0.05 * ((x + 0.05) / 0.3) ** 2,
                      (-0.27, 0.24), lambda x: (0.62 + 0.07 * math.sin(x * 21) + 0.04 * math.sin(x * 47 + 1), 1.18 - 0.09 * math.sin(x * 17 + 2) - 0.04 * math.sin(x * 41)), (34, 26), 0.016))
# the greave: a keel down the shin, flaring at knee and ankle, its upper left corner torn away
go, gax = leg_frame(LEG_L[1], LEG_L[2], 0.72)
armour.append(F.shell('greave', go, gax, lambda x, b: 0.215 + 0.03 * (x / 0.3) ** 2 + 0.014 * math.exp(-(b / 0.14) ** 2),
                      (-0.3, 0.26), lambda x: (-1.1 + 0.06 * math.sin(x * 19), 1.1 - 0.55 * max(0.0, (x - 0.04) / 0.22) ** 1.5 + 0.03 * math.sin(x * 53)), (36, 30), 0.016))
for x in (-0.22, 0.0, 0.18):
    RIVETS.append(go + gax[0] * x + 0.232 * (math.cos(-0.95) * gax[2] + math.sin(-0.95) * gax[1]))
# the hoop round the right thigh: dented, flanged top and bottom, open at the back where its hinge rusted through
ho, hax = leg_frame(LEG_R[0], LEG_R[1], 1.76)
armour.append(F.shell('hoop', ho, hax, lambda x, b: 0.235 + 0.01 * math.sin(b * 3 + 1) + 0.009 * float(F.smoothstep(0.075, 0.11, abs(x))),
                      (-0.11, 0.11), lambda x: (-2.45, 2.3), (16, 48), 0.014))
for b in (-1.6, -0.55, 0.55, 1.6):
    RIVETS.append(ho + 0.25 * (math.cos(b) * hax[2] + math.sin(b) * hax[1]))
RIVETS = np.array(RIVETS)


def paint_rust(q, nq):
    """Armour fragments centuries in the damp: hammered iron, pitted, rust blooming over what is left of it, rivet heads."""
    dents = F.fbm(q * 9.0, 4)
    pits = F.smoothstep(0.6, 0.8, F.fbm(q * 40.0, 3))
    bloom = F.smoothstep(0.38, 0.62, F.fbm(q * 5.0 + 13.0, 4))
    rivet = np.zeros(len(q))
    for r in RIVETS:
        rivet = np.maximum(rivet, F.smoothstep(0.015, 0.006, np.linalg.norm(q - r, axis=1)))
    c = F.mix(np.tile(np.array([0.07, 0.07, 0.075]), (len(q), 1)), np.array([0.16, 0.07, 0.035]), bloom)
    c = F.mix(c, np.array([0.3, 0.14, 0.05]), F.smoothstep(0.6, 0.8, F.fbm(q * 16 + 2, 3)) * bloom)
    c = F.mix(c, np.array([0.12, 0.05, 0.025]), rivet * 0.8)
    c = F.mix(c, np.array([0.06, 0.1, 0.03]), F.smoothstep(0.3, 0.8, nq[:, 2]) * F.smoothstep(0.5, 0.65, F.fbm(q * 7 + 30, 3)) * 0.8)
    return (dents - 0.5) * 0.008 - pits * 0.004 + rivet * 0.008, c, 0.45 + 0.45 * bloom


extra.append(F.bake_part(F.join('armour', armour), 'M_Boss_Warden_Armour', paint_rust, 512 if QUICK else 2048, 2 if QUICK else 3, 0.02, OPT['tmp']))



def paint_heart(q, nq):
    """A seed of light: segments like a fruit's, the light strongest in the seams between them and faint on their skins."""
    d = q - np.array(HEART)
    dome, seam, cid = F.cells(d / 0.034, 0.2)
    flicker = F.fbm(d * 30.0, 3)
    glow = np.clip(0.18 + 0.3 * dome * (0.5 + 0.5 * cid) + 0.9 * seam, 0, 1) * (0.75 + 0.5 * flicker)
    col = F.mix(np.tile(np.array([0.02, 0.07, 0.02]), (len(q), 1)), np.array([0.3, 0.95, 0.25]), np.clip(glow, 0, 1))
    emit = np.outer(np.clip(glow, 0, 1.2) ** 1.6, np.array([0.28, 1.0, 0.22]))
    return (dome - 0.5) * 0.01 - seam * 0.008, col, 0.3 + 0.2 * dome, emit


extra.append(F.bake_part(F.blob('heart', HEART, (0.13, 0.13, 0.16), seg=32), 'M_Boss_Warden_Heart', paint_heart, 256 if QUICK else 1024, 2, 0.008, OPT['tmp'], emit_strength=4.0))

# small flowers on the moss, vines draped from the shoulders
petal = [F.flat_material('M_Boss_Warden_FlowerPale', (0.85, 0.8, 0.5), 0.6), F.flat_material('M_Boss_Warden_FlowerViolet', (0.5, 0.36, 0.7), 0.6)]
stem_m = F.flat_material('M_Boss_Warden_Vine', (0.04, 0.07, 0.02), 0.7)
leaf_m = F.flat_material('M_Boss_Warden_Leaf', (0.06, 0.14, 0.03), 0.55)
stems, blooms, leaves = [], [[], []], []
for bi, b in enumerate(BEDS):
    for f in range(6):
        base = Vector(b) + Vector((rng.uniform(-0.2, 0.2), rng.uniform(-0.2, 0.2), 0.05))
        head = base + Vector((rng.uniform(-0.03, 0.03), rng.uniform(-0.03, 0.03), rng.uniform(0.07, 0.14)))
        stems.append(F.tube('stem', [base, head], [0.006, 0.004], 5))
        for k in range(5):
            a = 2 * math.pi * k / 5
            d = Vector((math.cos(a), math.sin(a), 0.25)).normalized() * 0.03
            sd = Vector((-math.sin(a), math.cos(a), 0)) * 0.012
            blooms[(bi + f) % 2].append(F.new_obj('petal', [head, head + d * 0.5 + sd, head + d, head + d * 0.5 - sd], [(0, 1, 2, 3)]))
for k in range(10):
    s = 1 if k % 2 else -1
    x = rng.uniform(-0.45, 0.1)
    pts = [(x, s * rng.uniform(0.2, 0.5), 3.78), (x + 0.1, s * rng.uniform(0.6, 0.8), rng.uniform(3.2, 3.45)), (x + rng.uniform(0.0, 0.25), s * rng.uniform(0.55, 0.7), rng.uniform(2.3, 2.9))]
    sp = F.spline(pts, 6)
    stems.append(F.tube('vine', sp, [0.022 - 0.0012 * i for i in range(len(sp))], 6))
    for q in sp[3::3]:
        d = Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-0.6, 0.1))).normalized() * 0.11
        sd = d.cross(Z).normalized() * 0.04
        leaves.append(F.new_obj('leaf', [q, q + d * 0.5 + sd, q + d, q + d * 0.5 - sd], [(0, 1, 2, 3)]))
extra.append(F.assign(F.join('stems', stems), stem_m))
extra.append(F.assign(F.join('leaves', leaves), leaf_m))
for k in (0, 1):
    extra.append(F.assign(F.join('petals', blooms[k]), petal[k]))

boss = F.join('SM_Boss_JungleWarden', [low] + extra)
size = F.export_gltf(OPT['out'], 'SM_Boss_JungleWarden', [boss])
print('FORGE gltf bytes', size, 'tris', sum(len(q.vertices) - 2 for q in boss.data.polygons))

# ------------------------------------------------------------------ present (redo alone with present.py)

import present

present.run('JungleWarden', OPT)
F.done()

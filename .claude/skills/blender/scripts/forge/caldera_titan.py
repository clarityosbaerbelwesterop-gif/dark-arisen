"""The Caldera Titan, Ibu's Grief (docs/design/bosses/caldera_titan.md, section 2).

Fifteen metres, humanoid, feminine, asymmetrical: one arm of cooled black basalt, the other a flowing river of active
magma; the torso cracked stone with glowing veins of molten rock beneath; the face a smooth stone funeral mask with no
eyes, only two black hollows where tears of molten rock drip; hair of obsidian glass strands. As in Phase 1 (section 5):
slow and sad, the head bowed. Faces +X, +Y is her left, z = 0 is the floor.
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
rng = np.random.default_rng(0x1B0)
Z = Vector((0, 0, 1))

F.reset()
parts = []


# ------------------------------------------------------------------ the body: a woman of the mountain's stone, bowed

TORSO = [  # height, forward offset (the upper body rounds forward in grief), half width, depth to the front, to the back
    (6.45, -0.02, 0.75, 0.5, 0.55), (6.95, 0.0, 1.4, 0.82, 0.95), (7.6, 0.0, 1.95, 1.0, 1.18), (8.45, 0.03, 1.8, 0.95, 1.02), (9.35, 0.1, 1.3, 0.82, 0.76),
    (10.25, 0.2, 1.5, 0.9, 0.84), (11.0, 0.3, 1.72, 0.95, 0.9), (11.7, 0.38, 1.92, 0.9, 0.9), (12.25, 0.42, 1.85, 0.76, 0.8),
    (12.7, 0.52, 0.88, 0.58, 0.6), (13.2, 0.72, 0.58, 0.5, 0.52)]
secs = []
SAG = lambda z: -0.28 * max(0.0, (z - 8.5) / 4.7) ** 1.4      # the basalt arm's weight drags her shoulders down to her right
for z, x, w, fr, bk in TORSO:
    lean = math.radians(6 + 14 * max(0.0, (z - 9.0) / 4.0))
    secs.append(dict(c=(x * 1.6, SAG(z), z), w=w, hu=fr, hd=bk, right=(0, 1, 0), up=(math.cos(lean), 0, -math.sin(lean)), pu=2.2, pd=2.4))
parts.append(F.body('torso', secs, 36))
for s in (-1, 1):
    dz = 0.25 if s < 0 else 0.0                    # her right shoulder carried lower
    parts.append(F.blob('breast', (1.12, s * 0.7 + SAG(10.95), 10.95), (0.46, 0.5, 0.46), seg=24))
    parts.append(F.blob('deltoid', (0.6, s * 1.98 + SAG(12.0), 12.0 - dz), (0.74, 0.74, 0.78), seg=24))
    parts.append(F.blob('blade', (-0.2, s * 0.95 + SAG(11.6), 11.6 - dz * 0.6), (0.38, 0.62, 0.7)))
    parts.append(F.blob('glute', (-0.6, s * 0.78, 7.7), (0.66, 0.82, 0.8)))
    parts.append(F.tube('collar', [(1.2, s * 0.22 + SAG(12.5), 12.55), (1.05, s * 0.95 + SAG(12.5), 12.48 - dz * 0.4), (0.85, s * 1.65 + SAG(12.4), 12.35 - dz * 0.8)],
                        [0.14, 0.13, 0.12], 10))
parts.append(F.blob('belly', (0.8, SAG(9.0), 9.0), (0.48, 0.9, 0.62)))

# the head, bowed and tipped toward her basalt side; the mask is made apart, below
PITCH, ROLL = math.radians(40), math.radians(13)
HF = Vector((math.cos(PITCH), 0, -math.sin(PITCH)))
HU = (Vector((math.sin(PITCH), 0, math.cos(PITCH))) * math.cos(ROLL) - Vector((0, 1, 0)) * math.sin(ROLL)).normalized()
HL = HU.cross(HF).normalized()
HC = Vector((1.75, -0.42, 13.55))
parts.append(F.blob_in('skull', HC, (HF, HL, HU), (0.82, 0.82, 1.08), 32))
parts.append(F.blob_in('jaw', HC + HF * 0.2 - HU * 0.5, (HF, HL, HU), (0.58, 0.56, 0.55)))
parts.append(F.tube('neck', [(0.75, SAG(12.55), 12.55), (1.2, -0.25, 13.05), HC - HU * 0.55 - HF * 0.2], [0.64, 0.54, 0.48], 18))

# legs: her weight on the right, the left knee loosened and forward
LEGS = {-1: [Vector((0.0, -1.1, 7.3)), Vector((0.2, -1.35, 4.15)), Vector((-0.25, -1.55, 0.8))],      # braced under the weight
        1: [Vector((0.05, 1.1, 7.3)), Vector((1.25, 1.3, 4.45)), Vector((1.05, 1.5, 0.85))]}        # the left knee loosened, forward
for s, (hip, knee, ank) in LEGS.items():
    path = [hip + Vector((0, 0, 0.3)), hip.lerp(knee, 0.5) + Vector((0.08, s * 0.08, 0)), knee, knee.lerp(ank, 0.3) + Vector((-0.12, 0, 0)), knee.lerp(ank, 0.75), ank]
    parts.append(F.tube('leg', F.spline(path, 5), list(np.interp(np.linspace(0, 1, 26), [0, 0.2, 0.42, 0.55, 0.8, 1], [1.25, 1.0, 0.7, 0.8, 0.52, 0.44])), 24))
    parts.append(F.blob('kneecap', knee + Vector((0.5, 0, 0.05)), (0.28, 0.34, 0.34)))
    turn = 0.12 * s
    fwd, side = Vector((math.cos(turn), math.sin(turn), 0)), Vector((-math.sin(turn), math.cos(turn), 0))
    foot = [(-0.4, 0.42, 0.42, 0.36, 0.4), (0.4, 0.46, 0.52, 0.42, 0.42), (1.2, 0.32, 0.62, 0.26, 0.3), (1.75, 0.22, 0.6, 0.15, 0.2), (2.02, 0.17, 0.46, 0.11, 0.16)]
    parts.append(F.body('foot', [dict(c=tuple(Vector((ank.x, ank.y, 0)) + fwd * a + Z * h), w=w, hu=hu, hd=hd, right=tuple(side), up=(0, 0, 1)) for a, h, w, hu, hd in foot]))
    for k in range(5):
        c = Vector((ank.x, ank.y, 0)) + fwd * (1.95 - 0.08 * abs(k - 1.2)) + side * ((k - 2) * 0.22 * -s) + Z * 0.14
        parts.append(F.blob('toe', tuple(c), (0.23 - 0.022 * k, 0.1 - 0.009 * k, 0.12 - 0.011 * k), seg=12))

# the basalt arm (her right): a limb of cooled basalt, its surface the hexagonal ends of columns (painted below), broken
# columns standing out of it at shoulder, elbow and fist (made apart)
SH_R = Vector((0.6, -2.3, 11.8))
ARM_R = [SH_R, Vector((0.75, -2.75, 10.45)), Vector((0.95, -3.0, 9.0)), Vector((1.35, -3.0, 7.75)), Vector((1.7, -2.9, 6.5)), Vector((1.95, -2.8, 5.6))]
ARM_RAD = [0.62, 0.6, 0.46, 0.5, 0.4, 0.38]           # a core: the limb itself is the columns bundled round it (below)
arm_path = F.spline(ARM_R, 6)
arm_r = list(np.interp(np.linspace(0, 1, len(arm_path)), np.linspace(0, 1, len(ARM_R)), ARM_RAD))
parts.append(F.tube('basalt_limb', arm_path, arm_r, 24))
FIST = ARM_R[-1] + Vector((0.03, -0.02, -0.1))
parts.append(F.blob_in('fist', FIST, (Vector((0.8, 0.05, -0.6)).normalized(), Vector((0, 1, 0)), Vector((0.6, 0.0, 0.8)).normalized()), (0.56, 0.5, 0.54)))
ARM_COORD = arm_path + [ARM_R[-1] + (ARM_R[-1] - ARM_R[-2]).normalized() * 0.9]

# the magma arm (her left): a river of molten rock from the shoulder, ropes of it twisting down, drips from hand and elbow
SH_L = Vector((0.6, 1.75, 12.05))
MAG = [SH_L + Vector((0.0, 0.1, 0.1)), Vector((0.68, 2.25, 10.85)), Vector((0.72, 2.3, 9.7)), Vector((1.2, 1.75, 9.75)), Vector((1.6, 1.05, 10.1)), Vector((1.75, 0.45, 10.4))]
MAG_R = [0.7, 0.6, 0.54, 0.48, 0.42, 0.44]            # down to the elbow, then across: the molten hand pressed over her heart
mag_path = F.spline(MAG, 6)
mag_r = list(np.interp(np.linspace(0, 1, len(mag_path)), np.linspace(0, 1, len(MAG)), MAG_R))
parts.append(F.tube('magma', mag_path, mag_r, 22))
parts += F.bundle('flow', MAG, 6, 0.4, 0.28, 0.22, 0.15, 0.7, 91, 5)
HAND_L = MAG[-1] + Vector((0.1, -0.12, -0.05))
parts.append(F.blob('molten_hand', HAND_L, (0.55, 0.46, 0.5)))
DRIPS = []
for k in range(5):                               # the fingers have run: five drips hang from the hand
    a = -1.0 + 0.5 * k
    b = HAND_L + Vector((0.3 * math.cos(a), 0.3 * math.sin(a), -0.28))
    ln = 0.9 + 0.35 * k % 1.3 + rng.uniform(0.0, 0.6)
    pts = [b, b + Vector((0.08 * math.cos(a), 0.06 * math.sin(a), -ln * 0.5)), b + Vector((0.1 * math.cos(a), 0.08 * math.sin(a), -ln))]
    DRIPS.append(pts)
for t in (0.45, 0.72):                           # and two from under the forearm
    k = int(t * (len(mag_path) - 1))
    b = mag_path[k] - Z * (mag_r[k] * 0.8)
    ln = rng.uniform(1.0, 1.9)
    DRIPS.append([b, b + Vector((0.05, 0.0, -ln * 0.55)), b + Vector((0.06, 0.02, -ln))])
for pts in DRIPS:
    sp = F.spline(pts, 6)
    parts.append(F.tube('drip', sp, [0.16 * (1 - 0.7 * j / (len(sp) - 1)) for j in range(len(sp))], 12))
    parts.append(F.blob('drop', sp[-1] - Z * 0.06, (0.1, 0.1, 0.14), seg=14))

skin = F.fuse('titan_skin', parts, 0.085 if QUICK else 0.04, smooth=4)
low = F.retopo(skin, 'SM_Boss_CalderaTitan', 30000 if QUICK else 85000)
high = F.subdivide(skin, 1 if QUICK else 2)
print('FORGE high verts', len(high.data.vertices), 'low tris', len(low.data.polygons))

# ------------------------------------------------------------------ sculpt and paint: cracked stone over fire, the molten arm

p = F.co(high)
n = F.normals(high)
md, marc = F.polyline(p, mag_path)
mrad = np.interp(marc, np.linspace(0, marc.max() + 1e-6, len(mag_r)), mag_r)
magma = F.smoothstep(mrad + 0.45, mrad + 0.12, md) * F.smoothstep(0.0, 0.9, marc)
drip = np.zeros(len(p))
for pts in DRIPS:
    dd, _ = F.polyline(p, F.spline(pts, 6))
    drip = np.maximum(drip, F.smoothstep(0.34, 0.16, dd))
drip = np.maximum(drip, F.smoothstep(0.75, 0.45, np.linalg.norm(p - np.array(HAND_L), axis=1)))
magma = np.maximum(magma, drip)
heat = np.clip(F.smoothstep(2.0, 6.0, marc) + magma * F.smoothstep(9.0, 7.0, p[:, 2]) * 0.5, 0, 1)    # hotter toward the hand
bd, barc, bang = F.limb_coords(p, ARM_COORD, np.array([0.0, -1.0, 0.0]))
brad = np.interp(barc, np.linspace(0, barc.max() + 1e-6, len(arm_r)), arm_r)
basalt = F.smoothstep(brad + 0.5, brad + 0.18, bd) * F.smoothstep(-0.7, 0.3, barc)
basalt = np.maximum(basalt, F.smoothstep(0.95, 0.7, np.linalg.norm(p - np.array(FIST), axis=1)))
hx_e, hx_a, hx_b, _, _ = F.hexcells(bang * brad, barc + (F.fbm(p * 0.8, 2) - 0.5) * 0.08, 0.26)    # the ends of the columns
feet = F.smoothstep(1.7, 0.25, p[:, 2])                                   # she has just risen from the molten rock
HEART = np.array([1.5, 0.15, 10.4])                                       # "her heart is buried deep": under her hand
heart = F.smoothstep(3.0, 0.4, np.linalg.norm(p - HEART, axis=1))

# stone: plates of cooled rock, each struck at its own level; few great fissures down to the fire, finer cracks that stay
# dark, crazing over all; scoria pits and grain
warp = p + (F.fbm(p * 0.3, 3)[:, None] - 0.5) * 0.9
f1, f2, cid1 = F.worley(warp / 1.35)
crack1 = 1.0 - F.smoothstep(0.0, 0.06 + 0.05 * heart, f2 - f1)   # the seams gape toward the fire
opened = F.smoothstep(0.3, 0.55, F.fbm(p * 0.45 + 31.0, 3))                # most plate seams are closed; some stand open
crack1o = crack1 * opened
dome2, crack2, cid2 = F.cells(warp / 0.42, 0.065)
_, crack3, _ = F.cells(warp / 0.13, 0.09)
pits = F.smoothstep(0.66, 0.8, F.fbm(p * 7.0, 3))
h_stone = (dome2 * 0.03 + (cid2 - 0.5) * 0.04 + (cid1 - 0.5) * 0.12 - f1 * 0.12 - crack1o * 0.25 - crack1 * (1 - opened) * 0.03
           - crack2 * 0.05 - crack3 * 0.01 - pits * 0.012 + (F.fbm(p * 3.0, 3) - 0.5) * 0.04 + (F.fbm(p * 22, 2) - 0.5) * 0.01)
# magma: a crust of cooling plates drifting on the flow, ropes of it pulled along the arm, the light in the gaps between
_, marc_l, mang = F.limb_coords(p, mag_path, np.array([0.0, 1.0, 0.0]))
mflow = np.stack([mang * mrad / 0.34, marc_l / (0.34 * 2.6), np.zeros(len(p))], 1) + (F.fbm(p * 0.9 + 4.0, 3)[:, None] - 0.5) * 0.6
mdome, mcrack, mid_ = F.cells(mflow, 0.2)
crust = F.smoothstep(0.02, 0.14, mdome) * (1 - drip * 0.5) * (1 - 0.35 * F.smoothstep(2.0, 6.0, marc))
ropes = np.sin(marc * 9.0 + F.fbm(p * 2.0, 2) * 6.0) * 0.5 + 0.5
h_mag = crust * 0.045 - (1 - crust) * 0.02 + ropes * 0.012 * (1 - crust)
joint = F.smoothstep(0.12, 0.02, hx_e)
h_bas = (hx_a - 0.5) * 0.2 + 0.06 - joint * 0.1 - F.smoothstep(0.7, 0.85, F.fbm(p * 24.0, 2)) * 0.008 + (F.fbm(p * 9.0, 2) - 0.5) * 0.008
h = h_stone * (1 - basalt) + h_bas * basalt
h = h * (1 - magma) + h_mag * magma
F.push(high, h)

live = F.smoothstep(0.42, 0.62, F.fbm(p * 0.28 + 21.0, 3))                    # stretches of a fissure still open to the fire
vein = F.smoothstep(0.022, 0.0, np.abs(F.fbm(p * 0.2 + 3.0, 4) - 0.5)) * F.smoothstep(0.45, 0.65, F.fbm(p * 0.4 + 8.0, 3))
fire_s = crack1o ** 1.2 * np.clip(live * (0.03 + 0.85 * heart) + feet * 0.7 + heart ** 1.5 * 0.5, 0, 1) + crack2 ** 2 * heart ** 2 * 0.4 + vein * heart * 0.5
fire_s = np.clip(fire_s, 0, 1) * (1 - basalt * 0.9)
rock = np.tile(np.array([0.05, 0.046, 0.043]), (len(p), 1)) * (0.6 + 0.8 * F.fbm(p * 1.3, 4))[:, None] * (0.78 + 0.44 * cid2)[:, None]
rock = F.mix(rock, np.array([0.12, 0.055, 0.034]), F.smoothstep(0.58, 0.75, F.fbm(p * 0.6 + 12.0, 4)) * 0.55)    # iron rust in the rock
rock = F.mix(rock, np.array([0.2, 0.19, 0.18]), F.smoothstep(0.35, 0.9, n[:, 2]) * F.smoothstep(0.4, 0.7, F.fbm(p * 2.2 + 6.0, 3)) * 0.6)  # ash settled
rock *= (1 - 0.6 * np.clip(crack1o * 0.8 + crack1 * (1 - opened) * 0.15 + crack2 * 0.3 + crack3 * 0.15, 0, 1))[:, None]
bas = np.tile(np.array([0.034, 0.034, 0.038]), (len(p), 1)) * (0.7 + 0.6 * hx_b)[:, None] * (0.8 + 0.4 * F.fbm(p * 12.0, 2))[:, None]
bas = F.mix(bas, np.array([0.1, 0.098, 0.095]), F.smoothstep(0.05, 0.2, hx_e) * F.smoothstep(0.32, 0.2, hx_e) * 0.55)   # worn arrises
bas = F.mix(bas, np.array([0.008, 0.008, 0.009]), joint)
bas = F.mix(bas, np.array([0.19, 0.18, 0.17]), F.smoothstep(0.4, 0.9, n[:, 2]) * F.smoothstep(0.45, 0.7, F.fbm(p * 3.0 + 5.0, 3)) * 0.55)
rock = F.mix(rock, bas, basalt)
glow_s = F.mix(np.tile(np.array([0.45, 0.06, 0.01]), (len(p), 1)), np.array([1.0, 0.45, 0.08]), np.clip(heart * 1.4 + feet, 0, 1))
glow_s = F.mix(glow_s, np.array([1.0, 0.82, 0.45]), F.smoothstep(0.7, 0.95, heart) * crack1o)          # white-hot at the heart
col_s = F.mix(rock, glow_s, fire_s)
molten = F.mix(np.tile(np.array([0.8, 0.16, 0.02]), (len(p), 1)), np.array([1.0, 0.52, 0.1]), heat)
col_m = F.mix(molten, np.array([0.03, 0.025, 0.024]) * (0.7 + 0.6 * mid_)[:, None], crust)
col_m = F.mix(col_m, np.array([0.38, 0.06, 0.015]), F.smoothstep(0.08, 0.16, mdome) * (1 - F.smoothstep(0.16, 0.3, mdome)) * 0.8)  # red-hot rims
col = F.mix(col_s, col_m, magma)
emit_s = (fire_s ** 1.3)[:, None] * F.mix(np.tile(np.array([0.8, 0.18, 0.03]), (len(p), 1)), np.array([1.0, 0.55, 0.18]), np.clip(heart * 1.3 + feet * 0.6, 0, 1))
emit_m = np.outer((1 - crust) ** 2 * (0.3 + 0.3 * heat + 0.2 * drip) * 0.4, np.array([1.0, 0.42, 0.07]))
F.set_attr(high, 'Col', col)
F.set_attr(high, 'Rough', np.repeat(np.clip((0.88 - 0.25 * fire_s - 0.08 * pits) * (1 - magma) + (0.35 + 0.45 * crust) * magma, 0.1, 1)[:, None], 3, 1))
F.set_attr(high, 'Emit', emit_s * (1 - magma)[:, None] + emit_m * magma[:, None])

maps = F.bake_maps(high, low, 1024 if QUICK else 4096, 0.3, 8 if QUICK else 32, OPT['tmp'])
F.assign(low, F.game_material('M_Boss_Titan_Body', *maps[:3], emit=maps[3], emit_strength=4.0))
bpy.data.objects.remove(high)
extra = []

# ------------------------------------------------------------------ broken basalt columns standing out of the arm

def prism(a, b, r, spin, rings):
    """A hexagonal column from a to b, circumradius r, turned spin about its own axis; rings along it for the sculpt."""
    a, b = Vector(a), Vector(b)
    ax = (b - a).normalized()
    u = ax.cross(Vector((1, 0, 0)) if abs(ax.x) < 0.9 else Vector((0, 1, 0))).normalized()
    v = ax.cross(u)
    verts = []
    for k in range(rings + 1):
        c = a.lerp(b, k / rings)
        for i in range(6):
            t = spin + math.pi / 6 + i * math.pi / 3
            verts.append(c + (u * math.cos(t) + v * math.sin(t)) * r)
    faces = [(k * 6 + i, k * 6 + (i + 1) % 6, (k + 1) * 6 + (i + 1) % 6, (k + 1) * 6 + i) for k in range(rings) for i in range(6)]
    faces += [tuple(range(5, -1, -1)), tuple(range(rings * 6, rings * 6 + 6))]
    return F.new_obj('column', verts, faces)


stubs = []
DELT = Vector((0.6, -2.23, 11.75))
for k in range(12):                               # an epaulette of broken pillars standing out all over the shoulder's cap
    d = Vector((rng.uniform(-0.5, 0.5), -0.75 - rng.uniform(0.0, 0.35), 0.3 + rng.uniform(0.0, 0.65))).normalized()
    base = DELT + d * 0.55
    top = rng.uniform(0.3, 0.75)
    stubs.append(prism(base, base + d * top, rng.uniform(0.17, 0.23), rng.uniform(0, 1), 1))
    if rng.uniform() < 0.4:                       # a second drum, cooled apart from the first
        b2 = base + d * (top + 0.03)
        stubs.append(prism(b2, b2 + d * rng.uniform(0.15, 0.32), 0.16, rng.uniform(0, 1), 1))
EL = ARM_R[2]
elbow_ax = ((ARM_R[2] - ARM_R[1]).normalized() - (ARM_R[3] - ARM_R[2]).normalized()).normalized()   # out the back of the joint
for k in range(5):
    d = (elbow_ax + Vector((rng.uniform(-0.35, 0.35), rng.uniform(-0.35, 0.35), rng.uniform(-0.3, 0.3)))).normalized()
    base = EL + d * 0.35
    stubs.append(prism(base, base + d * rng.uniform(0.3, 0.6), rng.uniform(0.13, 0.17), rng.uniform(0, 1), 1))
fist_fwd = Vector((0.8, 0.05, -0.6)).normalized()
for k in range(4):                                # the fingers curled under: short columns across the front of the fist
    c = FIST + Vector((0.32, -0.27 + 0.18 * k, -0.22 - 0.05 * abs(k - 1.5)))
    stubs.append(prism(c - fist_fwd * 0.2, c + fist_fwd * rng.uniform(0.28, 0.42), 0.15, 0.3 * k, 1))


for a, b, core, count in ((SH_R + (SH_R - ARM_R[2]).normalized() * 0.2, ARM_R[2], ARM_RAD[0], 9), (ARM_R[2], ARM_R[5], ARM_RAD[3], 8)):
    ax = (b - a).normalized()                     # the limb itself: columns bundled lengthwise round the core, each its own
    u = ax.cross(Vector((0, 0, 1)) if abs(ax.z) < 0.9 else Vector((1, 0, 0))).normalized()     # girth, cooled in drums,
    v = ax.cross(u)                               # and broken off at its own length at the joints
    span = (b - a).length
    for k in range(count):
        ang = 2 * math.pi * k / count + rng.uniform(-0.18, 0.18)
        off = (u * math.cos(ang) + v * math.sin(ang)) * (core * rng.uniform(0.6, 0.78))
        rad = rng.uniform(0.17, 0.24) * core / 0.55
        t0, t1 = rng.uniform(-0.18, 0.06) * span, rng.uniform(0.82, 1.1) * span
        cuts = sorted(rng.uniform(t0 + 0.6, t1 - 0.4, size=int(rng.integers(0, 3)))) if t1 - t0 > 1.4 else []
        edges = [t0] + list(cuts) + [t1]
        spin = rng.uniform(0, 1)
        for e0, e1 in zip(edges[:-1], edges[1:]):
            drift = Vector((rng.uniform(-0.03, 0.03), rng.uniform(-0.03, 0.03), rng.uniform(-0.03, 0.03)))
            stubs.append(prism(a + ax * (e0 + 0.025) + off + drift, a + ax * (e1 - 0.025) + off + drift, rad, spin + rng.uniform(-0.06, 0.06),
                               max(1, int((e1 - e0) / 0.7))))
basalt_stubs = F.join('basalt_stubs', stubs)
bev = basalt_stubs.modifiers.new('arris', 'BEVEL')
bev.width = 0.022
bev.segments = 1
bev.limit_method = 'ANGLE'
bev.angle_limit = math.radians(40)
F.apply_modifier(basalt_stubs, bev)


def paint_basalt(q, nq):
    """Cooled basalt: the column faces dark and close-grained, cross-joints where each cooled in stages, vesicles, the arrises
    chipped to a fresher black, ash settled on whatever faces up; the last heat still dull red deep in the shoulder."""
    joint = F.smoothstep(0.012, 0.0, np.abs(F.fbm(q * np.array([2.0, 2.0, 6.0]), 2) - 0.5))      # hairline cross-joints
    grain = F.fbm(q * 18.0, 3)
    ves = F.smoothstep(0.68, 0.8, F.fbm(q * 26.0 + 3.0, 3))
    chip = F.smoothstep(0.62, 0.78, F.fbm(q * 5.0 + 9.0, 4))
    c = np.tile(np.array([0.036, 0.036, 0.04]), (len(q), 1)) * (0.75 + 0.5 * grain)[:, None] * (0.8 + 0.4 * F.fbm(q * 0.8, 3))[:, None]
    c = F.mix(c, np.array([0.11, 0.105, 0.1]), F.smoothstep(0.45, 0.85, F.fbm(q * 3.0 + 1.0, 3)) * 0.35)     # weathered skin
    c = F.mix(c, np.array([0.012, 0.012, 0.014]), np.clip(joint + ves * 0.8 + chip * 0.5, 0, 1))
    c = F.mix(c, np.array([0.2, 0.19, 0.18]), F.smoothstep(0.4, 0.9, nq[:, 2]) * F.smoothstep(0.45, 0.7, F.fbm(q * 4.0 + 5.0, 3)) * 0.6)
    ember = F.smoothstep(1.1, 0.5, np.linalg.norm(q - np.array(DELT), axis=1)) * joint
    c = F.mix(c, np.array([0.6, 0.12, 0.02]), ember)
    h = -joint * 0.012 - ves * 0.006 - chip * 0.014 + (grain - 0.5) * 0.003
    return h, c, 0.62 + 0.25 * grain - 0.2 * chip, np.outer(ember, np.array([1.0, 0.35, 0.05]))


extra.append(F.bake_part(basalt_stubs, 'M_Boss_Titan_Basalt', paint_basalt, 1024 if QUICK else 4096, 1 if QUICK else 3, 0.03, OPT['tmp'], emit_strength=2.0,
                         simple=True))             # the facets stay flat and the arrises sharp

# ------------------------------------------------------------------ the funeral mask: smooth stone, two hollows, molten tears

MO = HC + HF * 0.6
MS = 1.32                                          # the mask's forms are drawn at 1, made at MS


def face_width(v):
    return np.interp(v, [-0.82, -0.78, -0.68, -0.5, -0.25, 0.0, 0.3, 0.5, 0.62, 0.7, 0.72], [0.0, 0.1, 0.24, 0.38, 0.47, 0.51, 0.52, 0.48, 0.38, 0.2, 0.0])


def hollow_d(u, v, s):
    """Below 1 inside the eyeless hollow on side s: an almond whose outer corner falls, as grief draws it down."""
    cu, cv, ang = s * 0.2, 0.1, -s * 0.18
    a = (u - cu) * math.cos(ang) + (v - cv) * math.sin(ang)
    b = -(u - cu) * math.sin(ang) + (v - cv) * math.cos(ang)
    half = 0.052 * np.clip(1.0 - (a / 0.145) ** 2, 1e-4, 1.0)
    return np.where(np.abs(a) < 0.145, np.abs(b) / half, 9.0)


TEAR = {s: [(s * 0.115, 0.06), (s * 0.135, -0.12), (s * 0.165, -0.32), (s * 0.19, -0.52), (s * 0.2, -0.64)] for s in (-1, 1)}


def tear_d(u, v, s):
    pts = np.array(TEAR[s])
    best = np.full(u.shape, 9.0)
    for a, b in zip(pts[:-1], pts[1:]):
        ab = b - a
        f = np.clip(((u - a[0]) * ab[0] + (v - a[1]) * ab[1]) / (ab @ ab), 0, 1)
        best = np.minimum(best, np.hypot(u - (a[0] + f * ab[0]), v - (a[1] + f * ab[1])))
    return best


def mask_forms(u, v):
    g = lambda cu, cv, r: np.exp(-(((u - cu) ** 2 + (v - cv) ** 2) / (r * r)))
    h = np.zeros_like(u)
    hollow = np.zeros_like(u)
    for s in (-1, 1):
        d = hollow_d(u, v, s)
        hol = F.smoothstep(1.15, 0.7, d)
        hollow = np.maximum(hollow, hol)
        h += F.smoothstep(1.6, 1.1, d) * (1 - hol) * 0.018                          # the lids, carved round each hollow
        h += g(s * 0.31, -0.08, 0.14) * 0.03                                        # high cheekbones
        h -= F.smoothstep(0.022, 0.006, tear_d(u, v, s)) * 0.012                    # the channel the tears have worn
    h -= hollow * 0.13
    zb = 0.25 + 0.18 * np.maximum(0.0, 0.22 - np.abs(u)) - 0.25 * np.maximum(0.0, np.abs(u) - 0.22)  # brows raised inward: sorrow
    h += F.smoothstep(0.04, 0.012, np.abs(v - zb)) * F.smoothstep(0.44, 0.36, np.abs(u)) * 0.022
    t = np.clip((0.2 - v) / 0.4, 0.0, 1.0)                                          # a long straight nose
    w = 0.03 + 0.045 * t
    h += F.smoothstep(w, w * 0.3, np.abs(u)) * F.smoothstep(0.24, 0.18, v) * F.smoothstep(-0.24, -0.17, v) * (0.03 + 0.055 * t)
    for s in (-1, 1):
        h += g(s * 0.06, -0.18, 0.04) * 0.025
        h -= g(s * 0.034, -0.205, 0.014) * 0.016
    vm = -0.4 - 0.5 * u * u                                                         # closed lips, the corners a little down
    lips = F.smoothstep(0.16, 0.12, np.abs(u))
    h += F.smoothstep(0.045, 0.012, v - vm - 0.02) * (v > vm) * lips * 0.02
    h += F.smoothstep(0.05, 0.014, vm - v - 0.024) * (v < vm) * lips * 0.026
    h -= F.smoothstep(0.014, 0.004, np.abs(v - vm)) * lips * 0.02
    h += g(0.0, -0.64, 0.1) * 0.025                                                 # the chin
    band = F.smoothstep(0.45, 0.47, v) * F.smoothstep(0.58, 0.56, v)                 # the band of the funeral crown
    h += band * 0.016
    return h, hollow


def build_mask(res, forms=True):
    na, nr = res
    cu, cv = 0.0, -0.04
    angles = np.linspace(0.0, 2 * math.pi, na, endpoint=False)
    reach = np.zeros(na)
    for k, a in enumerate(angles):
        du, dv = math.cos(a), math.sin(a)
        lo, hi = 0.0, 1.0
        for _ in range(24):                          # the outline is star-shaped about the centre: bisect its edge
            mid = (lo + hi) / 2
            if abs(cu + du * mid) < face_width(cv + dv * mid):
                lo = mid
            else:
                hi = mid
        reach[k] = lo
    for a0 in (0.6, 2.2, 3.9, 5.1):                  # the rim chipped where it has been struck and dropped
        reach *= 1.0 - 0.05 * np.exp(-((np.angle(np.exp(1j * (angles - a0)))) / 0.07) ** 2)
    fr = np.arange(1, nr + 1) / nr
    U = cu + np.outer(fr, reach * np.cos(angles))
    V = cv + np.outer(fr, reach * np.sin(angles))
    forms = mask_forms(U, V)[0] if forms else 0.0
    curve = 0.3 * np.sqrt(np.clip(1 - (U / 0.66) ** 2, 0, 1)) * np.sqrt(np.clip(1 - ((V + 0.02) / 0.95) ** 2, 0, 1))
    rim = F.smoothstep(0.93, 1.0, np.outer(fr, np.ones(na))) * 0.02                  # the edge turned back
    D = curve + forms - rim
    c0 = 0.3 * math.sqrt(1 - ((cv + 0.02) / 0.95) ** 2) + (float(mask_forms(np.array([cu]), np.array([cv]))[0][0]) if forms else 0.0)
    verts = [MO + (HF * c0 + HL * cu + HU * cv) * MS]
    for r in range(nr):
        for k in range(na):
            verts.append(MO + (HF * float(D[r, k]) + HL * float(U[r, k]) + HU * float(V[r, k])) * MS)
    vid = lambda r, k: 1 + r * na + (k % na)
    faces = [(0, vid(0, k), vid(0, k + 1)) for k in range(na)]
    faces += [(vid(r, k), vid(r + 1, k), vid(r + 1, k + 1), vid(r, k + 1)) for r in range(nr - 1) for k in range(na)]
    ob = F.new_obj('mask', verts, faces)
    sol = ob.modifiers.new('thick', 'SOLIDIFY')
    sol.thickness = 0.2                         # a slab of stone, deep enough for the hollows carved in it
    sol.offset = -1.0
    sol.use_even_offset = False                 # even thickness spikes at the sharp chin
    F.apply_modifier(ob, sol)
    return ob


def face_uv(q):
    rel = (q - np.array(MO)) / MS
    return rel @ np.array(HL), rel @ np.array(HU), rel @ np.array(HF)


def paint_mask(q, nq):
    """Pale funeral stone, polished where hands once touched it; a row of mountains cut in the crown band; soot in the hollows;
    the tear on her right still molten down to the chin, the older one on her left cooled to a black glass streak; and a crack
    from brow to jaw, where the mask will break (section 7)."""
    u, v, w = face_uv(q)
    front = F.smoothstep(-0.2, 0.3, nq @ np.array(HF))
    forms, hollow = mask_forms(u, v)
    grain = F.fbm(q * 40.0, 3)
    _, craze, _ = F.cells(q / 0.06, 0.06)                                           # the glaze of age crazed fine all over
    band = F.smoothstep(0.45, 0.47, v) * F.smoothstep(0.58, 0.56, v)
    peaks = np.abs(((u / 0.07) % 1.0) - 0.5) * 2                                     # mountains: a row of carved triangles
    mount = F.smoothstep(0.08, 0.02, np.abs((v - 0.465) / 0.09 - (1 - peaks))) * band
    lines = F.smoothstep(0.004, 0.0015, np.abs(v - 0.455)) + F.smoothstep(0.004, 0.0015, np.abs(v - 0.575))
    grooves = np.clip(mount + lines * (np.abs(u) < 0.48), 0, 1)
    crack = F.smoothstep(0.004, 0.0012, np.abs(u - (0.1 - 0.62 * (0.72 - v) + 0.025 * np.sin(v * 31) + 0.02 * (F.fbm(q * 6.0, 2) - 0.5))))
    crack *= F.smoothstep(0.72, 0.6, v) * F.smoothstep(-0.6, -0.4, v)
    td = tear_d(u, v, -1)
    fresh = np.clip(F.smoothstep(0.014, 0.004, td) + F.smoothstep(0.022, 0.008, td) * F.smoothstep(0.55, 0.8, np.sin(v * 55.0) * 0.5 + 0.5) * 0.6, 0, 1)   # a thread, beaded
    old = F.smoothstep(0.024, 0.008, tear_d(u, v, 1))
    h = (forms * MS - grooves * 0.006 - crack * 0.008 - craze * 0.0012 + (grain - 0.5) * 0.0015 + old * 0.004 + fresh * 0.006) * front
    stone = np.tile(np.array([0.15, 0.14, 0.128]), (len(q), 1)) * (0.75 + 0.45 * F.fbm(q * 3.0, 4))[:, None] * (0.9 + 0.2 * grain)[:, None]
    stone = F.mix(stone, np.array([0.23, 0.22, 0.2]), F.smoothstep(0.015, 0.05, forms) * 0.5)      # polished on the high points
    stone = F.mix(stone, np.array([0.06, 0.05, 0.045]), craze * 0.35)
    stone = F.mix(stone, np.array([0.035, 0.03, 0.028]), F.smoothstep(-0.25, -0.8, v) * 0.55)       # smoked from below by the fire
    stone = F.mix(stone, np.array([0.22, 0.1, 0.04]), F.smoothstep(0.1, 0.03, tear_d(u, v, -1)) * 0.6)   # scorched round the live tear
    c = F.mix(stone, np.array([0.05, 0.047, 0.044]), np.clip(grooves * 0.3 + crack, 0, 1))          # the carving in relief only
    rim = F.smoothstep(1.9, 1.0, np.minimum(hollow_d(u, v, -1), hollow_d(u, v, 1))) * (1 - hollow)
    c = F.mix(c, np.array([0.03, 0.025, 0.022]), rim * 0.75)                          # soot round the hollows
    c = F.mix(c, np.array([0.0, 0.0, 0.0]), hollow)
    c = F.mix(c, np.array([0.015, 0.012, 0.012]), old)                                # the old tear, cooled to glass
    cool = F.smoothstep(0.02, -0.38, v)                                              # the fresh one crusts over as it runs down
    tear_col = F.mix(np.tile(np.array([1.0, 0.62, 0.16]), (len(q), 1)), np.array([0.7, 0.12, 0.02]), cool)
    c = F.mix(c, tear_col, fresh)
    c = F.mix(c, np.array([0.12, 0.11, 0.1]), (1 - front) * 0.8)
    emit = np.outer(fresh * (1 - 0.85 * cool), np.array([1.0, 0.45, 0.08]))
    return h, c, 0.42 + 0.25 * grain - 0.3 * old + 0.3 * hollow, emit


mask = build_mask((160, 32), forms=False)
bead = F.blob_in('tear_bead', MO + (HF * 0.205 + HL * (-0.2) + HU * (-0.665)) * MS, (HF, HL, HU), (0.045, 0.04, 0.056), 14)
extra.append(F.bake_part(F.join('mask', [mask, bead]), 'M_Boss_Titan_Mask', paint_mask, 1024 if QUICK else 2048, 2 if QUICK else 3, 0.2, OPT['tmp'], emit_strength=3.5))

# ------------------------------------------------------------------ hair of obsidian glass: stiff strands swept back from the crown

strands = []
for k in range(30 if QUICK else 56):
    a = rng.uniform(-1.75, 1.75)                               # round the back of the head (0 is straight behind)
    t = rng.uniform(0.3, 1.35)                                 # from the crown down to the nape
    d = (-HF * math.cos(a) * math.sin(t) + HL * math.sin(a) * math.sin(t) + HU * math.cos(t)).normalized()
    root = HC + d * 0.78
    side = math.sin(a)
    ln = rng.uniform(2.6, 5.4) * (1.0 if abs(side) < 0.8 else 0.7)
    p1 = root + d * 0.12 - HF * 0.55 - HU * 0.15                # laid back along the skull
    p2 = Vector((min(p1.x - 0.55, -0.62 + 0.3 * abs(side)), p1.y * 1.1 + side * 0.3, p1.z - ln * 0.33))
    p3 = Vector((min(p2.x - 0.15, -0.8 + 0.35 * abs(side)), p2.y * 1.05 + side * 0.18, p2.z - ln * 0.67 + rng.uniform(-0.2, 0.2)))
    sp = F.spline([root - d * 0.25, root + d * 0.05, p1, p2, p3], 9)
    w0 = rng.uniform(0.09, 0.16)
    strands.append(F.tube('glass', sp, [w0 * (1 - j / (len(sp) - 1)) ** 0.7 + 0.004 for j in range(len(sp))], 6, flat=0.36))
for s in (-1, 1):                                              # and some fallen forward over her shoulders as she bows
    for k in range(4 if QUICK else 6):
        a = s * rng.uniform(1.45, 2.0)
        t = rng.uniform(0.75, 1.2)
        d = (-HF * math.cos(a) * math.sin(t) + HL * math.sin(a) * math.sin(t) + HU * math.cos(t)).normalized()
        root = HC + d * 0.78
        ln = rng.uniform(1.8, 3.4)
        y = s * rng.uniform(1.25, 1.7)
        p1 = root + d * 0.2 - Z * 0.45
        p2 = Vector((rng.uniform(1.05, 1.3), y, 12.35 + rng.uniform(-0.1, 0.15)))
        p3 = Vector((p2.x + rng.uniform(0.0, 0.15), y * 1.03, p2.z - ln))
        sp = F.spline([root - d * 0.25, root + d * 0.05, p1, p2, p3], 9)
        w0 = rng.uniform(0.08, 0.13)
        strands.append(F.tube('glass', sp, [w0 * (1 - j / (len(sp) - 1)) ** 0.7 + 0.004 for j in range(len(sp))], 6, flat=0.36))


def paint_glass(q, nq):
    """Obsidian: black glass with conchoidal ripples, a violet and bronze sheen where it is thin, near-mirror smooth."""
    ripple = F.fbm(q * np.array([9.0, 9.0, 3.0]), 3)
    shell = np.abs(np.sin(F.fbm(q * 2.5 + 7.0, 3) * 40.0))                                   # conchoidal: shell-like ribs of fracture
    sheen = F.smoothstep(0.45, 0.8, F.fbm(q * 1.6 + 2.0, 3))
    c = F.mix(np.tile(np.array([0.008, 0.008, 0.01]), (len(q), 1)), np.array([0.03, 0.018, 0.04]), sheen * 0.7)
    c = F.mix(c, np.array([0.045, 0.03, 0.016]), F.smoothstep(0.6, 0.85, ripple) * 0.4)
    return (ripple - 0.5) * 0.003 + shell * 0.0025, c, 0.08 + 0.1 * ripple + 0.06 * shell


extra.append(F.bake_part(F.join('hair', strands), 'M_Boss_Titan_Obsidian', paint_glass, 512 if QUICK else 2048, 1, 0.01, OPT['tmp'], simple=True))

boss = F.join('SM_Boss_CalderaTitan', [low] + extra)
size = F.export_gltf(OPT['out'], 'SM_Boss_CalderaTitan', [boss])
print('FORGE gltf bytes', size, 'tris', sum(len(q.vertices) - 2 for q in boss.data.polygons))

# ------------------------------------------------------------------ present (redo alone with present.py)

import present

present.run('CalderaTitan', OPT)
F.done()

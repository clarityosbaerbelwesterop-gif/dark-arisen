"""Havfrue Modor, the Sea-Mother (docs/design/bosses/havfrue_modor.md, section 2.1).

About two hundred metres from head to tail tip: serpentine but soft, whale and sea serpent and something without earthly
parallel, without a hard edge anywhere. Her skin is iridescent, deep ocean blue, moonlit silver-white and a pale green-gold
(made in her calm, when it runs to silver); her light is her own, a bioluminescence of blue-green (3.3). Eight eyes, each two
metres across, in a row of four along either side of her head; a face of roughly human proportions whose features do not quite
resolve; a mouth that is plainly there and never shows its teeth. Along her left flank and on her tail, the long pale wounds of
the 1847 dragon-bone harpoons, not fully healed. She is made as she rises beside La Liberacion (3.3): her head and upper body
out of the water, bowed toward the ship, the rest of her going down into the dark. Faces +X, +Y is her left, z = 0 is the sea.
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
rng = np.random.default_rng(0x4A7F)

F.reset()
GROUPS = {'head': [], 'body': []}


def part(group, ob):
    GROUPS[group].append(ob)


# ------------------------------------------------------------------ the head: a face of human proportions, eight eyes

PITCH = math.radians(16)                     # her head bowed to look at the ship
HF = Vector((math.cos(PITCH), 0, -math.sin(PITCH)))
HL = Vector((0, 1, 0))
HU = HF.cross(HL)
HC = Vector((2.0, 0.0, 26.0))
AX = (HF, HL, HU)
CRANIUM = (9.0, 6.2, 5.6)
part('head', F.blob_in('cranium', HC, AX, CRANIUM, 40))
part('head', F.blob_in('face', HC + HF * 5.4 - HU * 0.4, AX, (4.2, 5.0, 4.6), 32))
for s in (-1, 1):                            # a brow, cheeks: the face is there, softly, and will not quite come clear
    part('head', F.blob_in('brow', HC + HF * 7.0 + HU * 2.5 + HL * (s * 2.2), AX, (2.3, 2.5, 1.05), 24))
    part('head', F.blob_in('cheek', HC + HF * 6.1 - HU * 1.3 + HL * (s * 3.5), AX, (2.6, 1.9, 2.2), 24))
part('head', F.tube('nose', [HC + HF * 8.1 + HU * 1.9, HC + HF * 9.0 + HU * 0.6, HC + HF * 9.3 - HU * 0.7], [0.7, 0.8, 0.95], 20))
part('head', F.blob_in('jaw', HC + HF * 5.2 - HU * 3.5, AX, (4.6, 4.7, 2.5), 32))
part('head', F.blob_in('chin', HC + HF * 8.2 - HU * 3.8, AX, (1.6, 2.3, 1.5), 20))
part('head', F.blob_in('throat', HC - HF * 1.5 - HU * 4.4, AX, (6.0, 5.2, 3.6), 32))
EYES = []
for s in (-1, 1):                            # eight: a row of four along either side, each two metres across
    for k in range(4):
        a, b = 4.6 - 2.55 * k, 1.1 - 0.25 * k
        lat = CRANIUM[1] * math.sqrt(max(0.05, 1 - (a / CRANIUM[0]) ** 2 - (b / CRANIUM[2]) ** 2))
        nrm = (HF * (a / CRANIUM[0] ** 2) + HL * (s * lat / CRANIUM[1] ** 2) + HU * (b / CRANIUM[2] ** 2)).normalized()
        EYES.append((HC + HF * a + HU * b + HL * (s * (lat - 0.3)), nrm))

# ------------------------------------------------------------------ the body: rising out of the sea, then down into the dark

CTRL = [HC - HF * 4.0, Vector((-8, 0, 22)), Vector((-13, 0, 12)), Vector((-16, 0, 2)), Vector((-20, 0, -10)), Vector((-30, 0, -26)),
        Vector((-46, 2, -40)), Vector((-68, 6, -52)), Vector((-90, 10, -60)), Vector((-115, 18, -66)), Vector((-140, 26, -70)),
        Vector((-155, 30, -72))]
SPINE = F.spline(CTRL, 8)
SP = np.array([tuple(v) for v in SPINE])
ARC = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(SP, axis=0), axis=1))])
LEN = float(ARC[-1])
R_T = [0.0, 0.04, 0.095, 0.19, 0.33, 0.47, 0.61, 0.75, 0.87, 0.94, 1.0]   # her girth along her length, as a fraction of it
R_V = [5.2, 5.6, 6.4, 7.6, 8.2, 7.6, 6.0, 4.0, 2.2, 0.9, 0.3]
secs = []
for sv in np.arange(0.0, LEN + 1e-6, 2.5):
    t = sv / LEN
    r = float(np.interp(t, R_T, R_V))
    fl = float(F.smoothstep(0.86, 1.0, t))      # the tail flattens into a soft paddle
    c = tuple(float(np.interp(sv, ARC, SP[:, k])) for k in range(3))
    secs.append(dict(c=c, w=r * (1.05 + 1.3 * fl), hu=r * 0.95 * (1 - 0.6 * fl), hd=r * 0.9 * (1 - 0.6 * fl), pu=2.0, pd=2.0))
part('body', F.body('body', secs, 40))
print('FORGE length', round(LEN + 13.0, 1), 'm head to tail tip')

trees = [F.bvh(GROUPS[g]) for g in ('head', 'body')]
skin = F.fuse('havfrue_skin', [o for g in GROUPS.values() for o in g], 0.3 if QUICK else 0.12, smooth=4)
w = F.region_weights(skin, trees, soft=0.6)
F.set_attr(skin, 'RegA', np.stack([w[:, 0], w[:, 1], np.zeros(len(w))], 1))
low = F.retopo(skin, 'SM_Boss_HavfrueModor', 30000 if QUICK else 100000)
F.strip(low, ('RegA',))
high = F.subdivide(skin, 1)
print('FORGE high verts', len(high.data.vertices), 'low tris', len(low.data.polygons))

# ------------------------------------------------------------------ skin: iridescent, scaled, her light in rows along her

DEEP = np.array([0.012, 0.04, 0.1])          # deep ocean blue
SILVER = np.array([0.52, 0.57, 0.63])        # silver-white, moonlight on water
PALE = np.array([0.66, 0.7, 0.72])
GOLD = np.array([0.4, 0.46, 0.24])           # pale green-gold, phosphorescent algae
GLOW = np.array([0.25, 1.0, 0.85])           # her bioluminescence
SCAR = np.array([0.78, 0.74, 0.72])
RAW = np.array([0.42, 0.22, 0.24])
SPINE_C = F.spline(CTRL, 4)
SCARS = [(9.0, 24.0, 1.35, 0.0), (11.0, 21.0, 1.75, 1.3), (14.0, 27.0, 1.1, 2.1),            # the left flank, above the water
         (0.8 * LEN, 0.9 * LEN, 1.5, 0.7), (0.83 * LEN, 0.92 * LEN, 1.9, 2.9)]              # and the tail


def skin_colour(p, dorsal, lateral):
    """Blue on the back, silver on the flanks and paler under her, the iridescence drifting through it in broad soft bands."""
    c = F.mix(np.tile(PALE, (len(p), 1)), SILVER, F.smoothstep(-0.8, -0.2, dorsal))
    c = F.mix(c, DEEP, F.smoothstep(0.1, 0.75, dorsal))
    drift = F.fbm(p * 0.04 + 7.0, 3)
    c = F.mix(c, GOLD, F.smoothstep(0.55, 0.75, drift) * 0.45 * F.smoothstep(0.95, 0.2, np.abs(dorsal)))
    c = F.mix(c, DEEP * 1.8, F.smoothstep(0.6, 0.8, F.fbm(p * 0.07 + 2.0, 3)) * 0.35 * F.smoothstep(-0.3, 0.3, dorsal))
    return c


def scales(p, size):
    f1, f2, cid = F.worley(p / size)
    edge = f2 - f1
    return (F.smoothstep(0.0, 0.5, edge) - 0.5) * 0.006 - (1.0 - F.smoothstep(0.0, 0.06, edge)) * 0.004, cid


def paint_body(p):
    d, arc, ang = F.limb_coords(p, SPINE_C, np.array([0.0, 0.0, 1.0]))
    dorsal, lateral = np.cos(ang), np.sin(ang)
    h, cid = scales(p, 0.3)
    col = skin_colour(p, dorsal, lateral) * (0.93 + 0.14 * cid)[:, None]
    rough = 0.26 + 0.08 * cid
    # her light: photophores in rows down both flanks and under her, speckles scattered low on her sides
    glow = np.zeros(len(p))
    for k, line in enumerate((1.25, 1.95, 2.6)):
        du = (np.abs(ang) - line) * d
        ds = ((arc + 0.5 * k) % 1.6) - 0.8
        glow = np.maximum(glow, F.smoothstep(0.34, 0.12, np.hypot(du, ds)))
    glow = np.maximum(glow, F.smoothstep(0.8, 0.88, F.fbm(p * 0.6, 3)) * F.smoothstep(-0.2, -0.6, dorsal))
    glow *= F.smoothstep(0.0, 6.0, arc)
    # the pleated throat of a whale, under the neck
    throat = F.smoothstep(-0.45, -0.75, dorsal) * F.smoothstep(38.0, 26.0, arc)
    pleat = 0.5 + 0.5 * np.cos(lateral * d / 0.55 * 2 * math.pi)
    h = h - throat * pleat * 0.05
    col = F.mix(col, col * 0.7, throat * pleat * 0.5)
    # the harpoon wounds of 1847: pale, long, the edges raised in scar, the middle still raw
    for s0, s1, line, ph in SCARS:
        taper = F.smoothstep(s0, s0 + 2.0, arc) * F.smoothstep(s1, s1 - 2.0, arc)
        dist = np.abs(ang - (line + 0.08 * np.sin(arc * 0.35 + ph))) * d
        wd = 0.55 * taper + 1e-3
        scar = F.smoothstep(wd, wd * 0.3, dist) * taper
        raw = F.smoothstep(wd * 0.35, 0.0, dist) * taper
        h = h - scar * 0.12 + F.smoothstep(wd * 1.6, wd, dist) * F.smoothstep(wd * 0.8, wd * 1.1, dist) * 0.05 * taper
        col = F.mix(col, SCAR, scar)
        col = F.mix(col, RAW, raw * 0.7)
        rough = rough * (1 - scar) + 0.55 * scar
        glow *= 1 - scar
    return h, col, rough, glow


def paint_head(p):
    """The face in mother-of-pearl: pale and shifting where the features are, never quite settling into them; her eyes in
    soft lids with a ring of light about each; the long closed mouth."""
    rel = p - np.array(HC)
    a, l, b = rel @ np.array(HF), rel @ np.array(HL), rel @ np.array(HU)
    front = F.smoothstep(2.5, 6.5, a)
    h, cid = scales(p, 0.16)
    h = h * (1 - front)
    up = b / CRANIUM[2]
    col = skin_colour(p, np.clip(up * 1.3, -1, 1), np.sign(l))
    nacre = 0.5 + 0.5 * np.sin(a * 1.2 + F.fbm(p * 0.2, 3) * 6.0)       # the face that will not resolve
    face = F.mix(np.tile(SILVER * 1.1, (len(p), 1)), GOLD * 1.3, nacre * 0.35)
    col = F.mix(col * (0.93 + 0.14 * cid)[:, None], face, front * F.smoothstep(4.5, -1.5, b))
    rough = 0.24 + 0.06 * cid * (1 - front)
    glow = np.zeros(len(p))
    for c, ax in EYES:
        de = np.linalg.norm(p - np.array(c), axis=1)
        lid = F.smoothstep(1.02, 1.22, de) * F.smoothstep(1.6, 1.3, de)
        h = h - F.smoothstep(1.15, 0.9, de) * 0.12 + lid * 0.09
        col = F.mix(col, DEEP * 1.4, F.smoothstep(1.7, 1.15, de) * 0.6)
        ring = F.smoothstep(0.12, 0.03, np.abs(de - 1.75)) * F.smoothstep(0.55, 0.75, 0.5 + 0.5 * np.sin(np.arctan2(b - (np.array(c) - np.array(HC)) @ np.array(HU), a - (np.array(c) - np.array(HC)) @ np.array(HF)) * 9.0))
        glow = np.maximum(glow, ring)
    bm = -2.45 + 0.035 * l ** 2                                          # the mouth, closed; its corners turned a little up
    corner = F.smoothstep(4.4, 3.6, np.abs(l)) * F.smoothstep(4.5, 6.5, a)
    gap = F.smoothstep(0.2, 0.04, np.abs(b - bm)) * corner
    lips = (F.smoothstep(0.7, 0.2, b - bm) * (b > bm) + F.smoothstep(0.8, 0.25, bm - b) * (b < bm)) * corner
    h = h - gap * 0.16 + lips * 0.06
    col = F.mix(col, np.array([0.1, 0.13, 0.17]), gap * 0.85)
    freck = F.smoothstep(0.8, 0.9, F.fbm(p * 0.9 + 4.0, 3)) * F.smoothstep(0.0, 2.0, b) * (1 - front * 0.6)
    glow = np.maximum(glow, freck * 0.8)
    return h, col, rough, glow


p = F.co(high)
RA = F.get_attr(high, 'RegA')
total = np.maximum(RA[:, 0] + RA[:, 1], 1e-6)
HGT, COL, RGH, EMT = np.zeros(len(p)), np.zeros((len(p), 3)), np.zeros(len(p)), np.zeros(len(p))
for weight, paint in ((RA[:, 0], paint_head), (RA[:, 1], paint_body)):
    wgt = weight / total
    idx = np.nonzero(wgt > 2e-3)[0]
    if len(idx):
        h, c, r, g = paint(p[idx])
        HGT[idx] += wgt[idx] * h
        COL[idx] += wgt[idx, None] * c
        RGH[idx] += wgt[idx] * r
        EMT[idx] += wgt[idx] * g
F.push(high, HGT + (F.fbm(p * 6.0, 2) - 0.5) * 0.004)
F.set_attr(high, 'Col', F.mix(COL, GLOW * 0.6, EMT * 0.5))
F.set_attr(high, 'Rough', np.repeat(np.clip(RGH, 0.08, 1.0)[:, None], 3, 1))
F.set_attr(high, 'Emit', np.outer(EMT, GLOW))
maps = F.bake_maps(high, low, 1024 if QUICK else 4096, 0.3, 8 if QUICK else 32, OPT['tmp'])
F.assign(low, F.game_material('M_Boss_Havfrue_Skin', *maps[:3], emit=maps[3], emit_strength=3.0))
bpy.data.objects.remove(high)
extra = []

# ------------------------------------------------------------------ the eyes: kind, and older than human time


def paint_eyes(q, nq):
    """Sea-glass irises, deepening toward a wide dark pupil, flecked silver, under a wet lens; a little of her light in them."""
    best, r = np.full(len(q), 1e9), np.zeros(len(q))
    for c, ax in EYES:
        rel = q - np.array(c)
        along = rel @ np.array(ax)
        dist = np.linalg.norm(rel, axis=1)
        near = dist < best
        best = np.where(near, dist, best)
        r = np.where(near, np.linalg.norm(rel - along[:, None] * np.array(ax), axis=1), r)
    fibres = F.fbm(q * 14.0, 3)
    c = F.mix(np.tile(np.array([0.1, 0.42, 0.44]), (len(q), 1)), np.array([0.62, 0.72, 0.74]), F.smoothstep(0.55, 0.92, r))
    c = c * (0.7 + 0.55 * fibres)[:, None]
    c = F.mix(c, np.array([0.02, 0.05, 0.07]), F.smoothstep(0.9, 0.99, r))
    pupil = F.smoothstep(0.42, 0.36, r)
    c = F.mix(c, np.array([0.004, 0.008, 0.012]), pupil)
    return None, c, np.full(len(q), 0.03), np.outer((1 - pupil) * F.smoothstep(0.95, 0.5, r) * 0.35, GLOW)


eyes = F.join('eyes', [F.blob_in(f'eye{k}', c, (HU.cross(ax).normalized(), ax.cross(HU.cross(ax)).normalized(), ax), (1.0, 1.0, 0.42), 32)
                       for k, (c, ax) in enumerate(EYES)])
extra.append(F.bake_part(eyes, 'M_Boss_Havfrue_Eye', paint_eyes, 512 if QUICK else 2048, 2, 0.02, OPT['tmp'], emit_strength=2.0))

boss = F.join('SM_Boss_HavfrueModor', [low] + extra)
size = F.export_gltf(OPT['out'], 'SM_Boss_HavfrueModor', [boss])
print('FORGE gltf bytes', size, 'tris', sum(len(q.vertices) - 2 for q in boss.data.polygons))

# ------------------------------------------------------------------ present (redo alone with present.py)

import present

present.run('HavfrueModor', OPT)
F.done()

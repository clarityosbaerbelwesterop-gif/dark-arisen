"""Sturmkralle, the Sky Terror (docs/design/bosses/sturmkralle_sky_terror.md, section 2).

A massive raptor, part eagle, part condor, part something older: eight metres tall standing, twenty metres across the wings;
blue-black feathers streaked with silver, every one of them looking sharpened; talons the length of a man's forearm, curved and
golden; amber eyes, twin suns. She is made reared up with her wings spread wide (the windup of her Feather Storm, 5.4), the pose
she shows whoever climbs to her nest. The storm clouds at her wing tips and the lightning between her primaries are effects of
the fight, not of the model, and are not made here. Faces +X, +Y is her left, z = 0 is the floor.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy  # first: the bpy wheel provides mathutils
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

import forge as F

OPT = F.args()
QUICK = OPT['quick']
rng = np.random.default_rng(0x5778)
Z = Vector((0, 0, 1))

F.reset()
GROUPS = {'head': [], 'wing': [], 'thigh': [], 'foot': [], 'body': []}   # the forms of the skin, by what grows on them


def part(group, ob):
    GROUPS[group].append(ob)
    return ob


# ------------------------------------------------------------------ the body: reared up from the hips, a deep keel of breast

SPINE = [Vector(v) for v in ((-1.95, 0, 2.15), (-1.45, 0, 3.0), (-0.85, 0, 4.0), (-0.35, 0, 4.95), (0.0, 0, 5.8), (0.25, 0, 6.5), (0.6, 0, 7.05), (1.15, 0, 7.42))]
SEC = [(0.6, 0.4, 0.5), (1.15, 0.75, 1.1), (1.35, 0.88, 1.28), (1.4, 0.9, 1.35), (1.2, 0.8, 1.1), (0.75, 0.55, 0.65), (0.52, 0.46, 0.5), (0.36, 0.34, 0.36)]
SPINE_PATH = F.spline(SPINE, 5)
SPINE_LEN = sum((b - a).length for a, b in zip(SPINE_PATH[:-1], SPINE_PATH[1:]))
keys = np.linspace(0, 1, len(SPINE))
ts = np.linspace(0, 1, len(SPINE_PATH))
SECTIONS = []
for k, c in enumerate(SPINE_PATH):
    t = (SPINE_PATH[min(k + 1, len(SPINE_PATH) - 1)] - SPINE_PATH[max(k - 1, 0)]).normalized()
    r0 = t.cross(Z).normalized()
    up = r0.cross(t).normalized()
    SECTIONS.append(dict(c=c, right=-r0, up=up if up.z >= 0 else -up, w=float(np.interp(ts[k], keys, [s[0] for s in SEC])),
                         hu=float(np.interp(ts[k], keys, [s[1] for s in SEC])), hd=float(np.interp(ts[k], keys, [s[2] for s in SEC]))))
part('body', F.body('body', SECTIONS, 32))
part('body', F.blob('rump', (-1.95, 0.0, 2.2), (0.6, 0.65, 0.55), seg=20))


def body_surface(k, a, inset=0.94):
    """The point on body section k at angle a: 0 her left flank, pi/2 her back, -pi/2 her breast."""
    s = SECTIONS[k]
    ca, sa = math.cos(a), math.sin(a)
    p, h = (2.3, s['hu']) if sa >= 0 else (2.6, s['hd'])
    return s['c'] + s['right'] * (inset * s['w'] * math.copysign(abs(ca) ** (2 / p), ca)) + s['up'] * (inset * h * math.copysign(abs(sa) ** (2 / p), sa))


def section_at(z):
    return int(np.argmin([abs(s['c'].z - z) for s in SECTIONS]))


# the head: an eagle's, looking down at what climbs to her; brow shields of horn jut over the eyes (the something older)
PITCH = math.radians(22)
HF = Vector((math.cos(PITCH), 0, -math.sin(PITCH)))
HL = Vector((0, 1, 0))
HU = HF.cross(HL)
HC = Vector((1.3, 0.0, 7.5))
SKULL = (0.72, 0.42, 0.4)                  # long and flat-crowned, the brow ridge running straight from beak to nape
part('head', F.blob_in('skull', HC, (HF, HL, HU), SKULL, 28))
part('head', F.blob_in('jowl', HC + HF * 0.12 - HU * 0.2, (HF, HL, HU), (0.45, 0.42, 0.32)))
BROWS = [HC + HF * 0.3 + HU * 0.12 + HL * (s * 0.34) for s in (-1, 1)]
for b in BROWS:                             # hooded over the upper half of each eye: the frown is in the bone
    part('head', F.blob_in('brow', b, (HF, HL, HU), (0.42, 0.18, 0.1), 18))
EYES = []
for s in (-1, 1):                           # set deep under the brow shield, as a raptor's are: the glare comes from the shadow
    ax = (HF * 0.62 + HL * (s * 0.78)).normalized()
    EYES.append((HC + HF * 0.2 + HL * (s * 0.35), ax))

# the legs: thighs in feathered trousers, the bare scaled shank, three toes forward and one back, a pad under every joint
LEGS, TOES, FOOT_LIMBS = {}, [], []
for s in (-1, 1):
    hip, ank, foot = Vector((-0.35, s * 0.82, 3.9)), Vector((-0.45, s * 1.0, 1.3)), Vector((-0.1, s * 1.05, 0.4))   # hips deep in the belly
    LEGS[s] = (hip, ank, foot)
    thigh = F.spline([hip, hip.lerp(ank, 0.5) + Vector((0.12, s * 0.06, 0)), ank - Z * 0.12], 5)
    part('thigh', F.tube('thigh', thigh, list(np.interp(np.linspace(0, 1, len(thigh)), [0, 0.5, 0.85, 1], [0.7, 0.6, 0.48, 0.3])), 22))
    part('foot', F.tube('tarsus', [ank + (ank - foot).normalized() * 0.25, ank, ank.lerp(foot, 0.5), foot], [0.24, 0.22, 0.19, 0.18], 16))
    part('foot', F.blob('palm', tuple(foot - Z * 0.08), (0.26, 0.26, 0.17), seg=16))
    FOOT_LIMBS.append(([ank, foot], (1.0, 0.0, 0.0)))
    for a, ln, sc in ((-0.42, 1.05, 0.85), (0.05, 1.2, 0.9), (0.55, 1.05, 0.85), (math.pi - 0.2, 0.75, 1.1)):
        d = Vector((math.cos(a), s * math.sin(a), 0.0))
        tip = foot + d * ln - Z * (foot.z - 0.12)
        path = F.spline([foot, foot + d * (0.3 * ln) - Z * 0.13, foot + d * (0.68 * ln) - Z * 0.2, tip], 4)
        part('foot', F.tube('toe', path, list(np.interp(np.linspace(0, 1, len(path)), [0, 0.5, 1], [0.13, 0.1, 0.075])), 12))
        for f in (0.38, 0.74):
            c = foot.lerp(tip, f)
            part('foot', F.blob('pad', (c.x, c.y, 0.12), (0.11, 0.11, 0.075), seg=14))
        TOES.append((tip, d, sc))
        FOOT_LIMBS.append((path, (0.0, 0.0, 1.0)))

# the wings, raised and spread wide toward her foe: the arm (shoulder, elbow, wrist, hand) along the leading edge, and behind it
# a wedge of flesh and coverts, thick at the bone and thin at its edge, out of which the flight feathers grow
CHORD = Vector((-0.34, 0.0, -0.94)).normalized()            # from the leading edge down and back to the trailing edge
DEPTH_U, DEPTH_V = [0.0, 0.36, 0.8, 1.0], [1.5, 1.35, 0.7, 0.3]
WING = {}


def wing_frame(s, u):
    """At fraction u along the arm of the wing on side s: the point, the arm's direction, the chord toward the trailing edge,
    the wing's front (the face she shows her foe) and the depth of the covert wedge there."""
    arm, arcs = WING[s]['arm'], WING[s]['arcs']
    x = u * arcs[-1]
    i = min(max(int(np.searchsorted(arcs, x, side='right')) - 1, 0), len(arm) - 2)
    f = (x - arcs[i]) / (arcs[i + 1] - arcs[i])
    a = (arm[i + 1] - arm[i]).normalized()
    c = (CHORD - a * CHORD.dot(a)).normalized()
    nf = a.cross(c)
    nf = nf if nf.x > 0 else -nf
    return arm[i].lerp(arm[i + 1], f), a, c, nf, float(np.interp(u, DEPTH_U, DEPTH_V))


for s in (-1, 1):
    S, E, W, H = Vector((-0.15, s * 1.1, 6.0)), Vector((-0.8, s * 3.3, 6.85)), Vector((-0.35, s * 5.9, 8.35)), Vector((0.1, s * 7.15, 8.9))
    arm = F.spline([S, E, W, H], 6)
    arcs = np.concatenate([[0.0], np.cumsum([(b - a).length for a, b in zip(arm[:-1], arm[1:])])])
    WING[s] = dict(arm=arm, arcs=arcs)
    us = arcs / arcs[-1]
    part('wing', F.tube('arm', arm, list(np.interp(us, [0, 0.36, 0.8, 1], [0.42, 0.3, 0.22, 0.12])), 16))
    rings = []
    for i, u in enumerate(us):
        pt, a, c, nf, dep = wing_frame(s, u)
        vs = np.linspace(0, 1, 7)
        th = 0.3 * (1 - vs) + 0.08
        rings.append([arm[i] + c * (dep * v) + nf * (h / 2) for v, h in zip(vs, th)] + [arm[i] + c * (dep * v) - nf * (h / 2) for v, h in zip(vs[::-1], th[::-1])])
    part('wing', F.loft('panel', rings))

# ------------------------------------------------------------------ the skin: fused, its regions remembered, sculpted and painted

trees = [F.bvh(GROUPS[g]) for g in ('head', 'wing', 'thigh', 'foot', 'body')]
skin = F.fuse('sturm_skin', [o for g in GROUPS.values() for o in g], 0.06 if QUICK else 0.03, smooth=4)
w = F.region_weights(skin, trees)
F.set_attr(skin, 'RegA', w[:, 0:3])
F.set_attr(skin, 'RegB', np.stack([w[:, 3], w[:, 4], np.zeros(len(w))], 1))
low = F.retopo(skin, 'SM_Boss_Sturmkralle', 30000 if QUICK else 80000)
for nm in ('RegA', 'RegB'):
    low.data.color_attributes.remove(low.data.color_attributes[nm])
high = F.subdivide(skin, 1 if QUICK else 2)
print('FORGE high verts', len(high.data.vertices), 'low tris', len(low.data.polygons))

DARK = np.array([0.014, 0.017, 0.028])           # blue-black
SHEEN = np.array([0.032, 0.048, 0.09])           # the blue on a feather's free end
SILVER = np.array([0.5, 0.52, 0.56])
HONE = np.array([0.24, 0.27, 0.32])              # a whetted edge


def plumage(q, x, y, size, seed, stretch=1.0, honed=1.0, point=0.8):
    """Contour feathers shingled on coordinates in metres (x across the flow, y along it; every feather's free end toward
    -y), each about 1/stretch times as long as it is wide: staggered rows, each feather lying over the roots of the two
    behind it so that only its free end shows, drawn out to a point as far as `point`; the step where it ends is the only
    edge there is, a shadow under it. The barbs run off the shaft toward the end; the end frays where it is not whetted and
    carries a honed rim as far as `honed`; silver in streaks along the shafts (bands that run with the flow) and on the tips
    of a scattered few."""
    size = np.broadcast_to(np.asarray(size, float), (len(x),))
    L = size * 0.62 / stretch
    e, fa, fb, px, py, under = F.shingles(x, y, size, L, seed, 1.0 - 0.7 * honed, point)
    ramp = np.clip(0.5 - 0.5 * py, 0.0, 1.0)                           # 0 at the covered root, 1 at the free end
    across, tipward = np.abs(px) * 0.64 * size, -py * 1.3 * L             # metres from the shaft, and toward the free end
    shaft = F.smoothstep(0.012, 0.004, across) * F.smoothstep(0.3, 0.6, ramp) * F.smoothstep(0.0, 0.1, e)
    barbs = (0.5 + 0.5 * np.cos((tipward - 0.75 * across) / np.maximum(size * 0.12, 0.012) * 2 * math.pi)) * F.smoothstep(0.06, 0.1, size)
    clump = F.smoothstep(0.35, 0.65, F.fbm(np.stack([(tipward - 0.75 * across) * 6.0 / size, fa * 40.0, px * 0.5], 1), 2))
    lip = F.smoothstep(0.1, 0.0, e)                                       # the free end rolls over onto the next
    small = F.smoothstep(0.05, 0.09, size)              # the fine feathers of the head stay plain: no flecks, little play
    band = F.smoothstep(0.58, 0.7, F.fbm(np.stack([x * 1.4 + seed * 7.1, y * 0.28, np.full(len(x), seed)], 1), 3))
    silver = np.clip(shaft * (0.25 + 0.75 * band) * F.smoothstep(0.35, 0.75, fa) * (0.3 + 0.7 * small)
                     + F.smoothstep(0.9, 0.97, fa) * F.smoothstep(0.75, 0.95, ramp) * 0.5 * small, 0, 1) * F.smoothstep(0.25, 0.55, honed)
    hone = lip * F.smoothstep(0.6, 0.95, ramp) * honed
    h = (ramp * 0.016 * (0.5 + 0.5 * honed) - px ** 2 * 0.003 - lip * 0.003 + shaft * 0.001
         + (barbs - 0.5) * 0.0008 * (0.4 + 0.6 * clump)) * np.clip(size / 0.1, 0.35, 1.0)
    big = F.fbm(q * 0.6 + seed, 3)
    col = DARK[None, :] * ((0.85 + 0.3 * fb) * (0.62 + 0.38 * ramp) * (0.8 + 0.4 * big) * (0.9 + 0.2 * barbs * clump)
                           * (1.0 - 0.5 * under))[:, None]
    col = F.mix(col, SHEEN, F.smoothstep(0.45, 0.95, ramp) * (1.0 - under) * (0.2 + 0.25 * honed))
    col = F.mix(col, HONE, hone * 0.45)
    col = F.mix(col, SILVER, silver)
    return h, col, 0.66 - 0.12 * ramp - 0.12 * silver - 0.1 * hone + 0.08 * under


def scutes(q, x, y, size):
    """The bare shank and toes: domed slate scutes, dark in the seams between them."""
    e, fa, fb, px, py = F.hexcells(x, y, size)
    dome = F.smoothstep(0.0, 0.4, e)
    col = F.mix(np.tile(np.array([0.012, 0.012, 0.014]), (len(q), 1)), np.array([0.06, 0.062, 0.068])[None, :] * (0.75 + 0.5 * fa)[:, None], dome)
    return (dome - 0.5) * 0.012, col, 0.62 - 0.2 * dome


def paint_body(q):
    d, arc, ang = F.limb_coords(q, SPINE_PATH, np.array([1.0, 0.0, 0.0]))
    return plumage(q, ang * np.clip(d, 0.35, 1.5), arc, np.interp(arc / SPINE_LEN, [0.0, 0.6, 0.82, 1.0], [0.11, 0.1, 0.075, 0.055]), 1.0, 0.4, 0.2)


BEAK_ROOT = HC + HF * 0.42 + HU * 0.04


def paint_head(q):
    rel = q - np.array(HC)
    along, lat, up = rel @ np.array(HF), rel @ np.array(HL), rel @ np.array(HU)
    r = np.hypot(lat, up)
    h, col, rough = plumage(q, np.arctan2(lat, up) * np.clip(r, 0.2, 0.5), along, 0.035, 2.0, 0.6, 0.15, 0.4)
    lines = F.fbm(np.stack([along * 25.0, up * 4.0, lat * 4.0], 1), 3)
    for c, ax in EYES:                                     # the bare lid ring lying over the eyeball's rim
        de = np.linalg.norm(q - np.array(c), axis=1)
        lid = F.smoothstep(0.11, 0.135, de) * F.smoothstep(0.2, 0.15, de)
        h = h * (1 - lid) + lid * 0.006 - F.smoothstep(0.17, 0.1, de) * 0.015
        col = F.mix(col, np.array([0.02, 0.019, 0.022]), lid * 0.95)
        rough = rough * (1 - lid) + 0.5 * lid
    u_gape = -0.16 + (along - 0.12) / 0.35 * 0.045                                     # the gape, running back under the eye
    gape = F.smoothstep(0.03, 0.01, np.abs(up - u_gape)) * F.smoothstep(0.1, 0.18, along) * F.smoothstep(0.5, 0.44, along) * F.smoothstep(0.15, 0.25, np.abs(lat))
    h = h - gape * 0.014
    col = F.mix(col, np.array([0.008, 0.008, 0.01]), gape)
    cere = F.smoothstep(0.42, 0.3, np.linalg.norm(q - np.array(BEAK_ROOT), axis=1))   # the bare skin at the root of the beak
    col = F.mix(col, np.array([0.03, 0.03, 0.033]), cere)
    return h + cere * (lines - 0.5) * 0.004, col, rough * (1 - cere) + 0.55 * cere


def paint_wing(s):
    def paint(q):
        d, arc, ang = F.limb_coords(q, WING[s]['arm'], np.array(CHORD))
        return plumage(q, arc, -d * np.cos(ang), 0.09, 3.0 + s, 0.5, 0.6)
    return paint


def paint_thigh(s):
    hip, ank, foot = LEGS[s]

    def paint(q):
        d, arc, ang = F.limb_coords(q, [hip, ank], np.array([1.0, 0.0, 0.0]))
        return plumage(q, ang * np.clip(d, 0.3, 0.7), -arc, 0.08, 5.0 + s, 0.4, 0.2)
    return paint


def paint_foot(q):
    best, X, Y = np.full(len(q), 1e9), np.zeros(len(q)), np.zeros(len(q))
    for path, out in FOOT_LIMBS:
        d, arc, ang = F.limb_coords(q, path, np.array(out))
        near = d < best
        best, X, Y = np.where(near, d, best), np.where(near, ang * np.clip(d, 0.1, 0.25), X), np.where(near, arc, Y)
    return scutes(q, X, Y, 0.055)


p = F.co(high)
RA, RB = F.get_attr(high, 'RegA'), F.get_attr(high, 'RegB')
total = np.maximum(RA.sum(1) + RB[:, 0] + RB[:, 1], 1e-6)
HGT, COL, RGH = np.zeros(len(p)), np.zeros((len(p), 3)), np.zeros(len(p))
left = (p[:, 1] > 0).astype(float)
for weight, paint in ((RA[:, 0], paint_head), (RA[:, 1] * left, paint_wing(1)), (RA[:, 1] * (1 - left), paint_wing(-1)),
                      (RA[:, 2] * left, paint_thigh(1)), (RA[:, 2] * (1 - left), paint_thigh(-1)), (RB[:, 0], paint_foot), (RB[:, 1], paint_body)):
    wgt = weight / total
    idx = np.nonzero(wgt > 2e-3)[0]
    if len(idx):
        h, c, r = paint(p[idx])
        HGT[idx] += wgt[idx] * h
        COL[idx] += wgt[idx, None] * c
        RGH[idx] += wgt[idx] * r
F.push(high, HGT + (F.fbm(p * 40.0, 2) - 0.5) * 0.0015)
F.set_attr(high, 'Col', COL)
F.set_attr(high, 'Rough', np.repeat(np.clip(RGH, 0.15, 1.0)[:, None], 3, 1))
maps = F.bake_maps(high, low, 1024 if QUICK else 4096, 0.06, 8 if QUICK else 32, OPT['tmp'])
F.assign(low, F.game_material('M_Boss_Sturm_Plumage', *maps[:3]))
bpy.data.objects.remove(high)
extra = []

# ------------------------------------------------------------------ the flight feathers and the coverts: blades, every one sharpened

FEATHER_ATTRS = ('ft', 'fe', 'fm', 'fL', 'fs', 'fk')
FLIGHT, COVERT, RUFF, HACKLE, CONTOUR = 0, 1, 2, 3, 4


def feather(root, d, up, length, width, bend=0.05, lead=0.4, kind=FLIGHT, lead_dir=None, twist=0.0, span=None, notch=0.0, hug=None):
    """A feather as a blade: a narrow leading vane and a broad trailing one either side of a raised shaft, drawn out to a
    sharp point. up is the face it shows; the narrow vane turns toward lead_dir; twist tilts it about its shaft so that each
    feather of a row stands over the next along span, as flight feathers lie. Each vertex carries where it is along and across
    the feather, which the paint reads off the high-poly. With hug (a point -> skin point and normal) the feather is laid along
    the skin it grows from, rising as it runs out so that its free end lies over the root of the next, as plumage lies."""
    root, d, up = Vector(root), Vector(d).normalized(), Vector(up)
    side = d.cross(up).normalized()
    nm = side.cross(d).normalized()
    lat_dir = -side if (lead_dir is not None and side.dot(Vector(lead_dir)) > 0) else side
    sp = Vector(span).normalized() if span is not None else None
    seg = max(6, int(round(length / 0.2)))
    seed = float(rng.uniform())
    rings, ft, fe, fm = [], [], [], []
    for k in range(seg + 1):
        t = k / seg
        c = root + d * (length * t) - nm * (bend * length * t * t)
        n_k, l_k = nm, lat_dir
        if hug is not None:
            on, n_k = hug(c)
            c = on + n_k * (0.012 + 0.03 * t)
            l_k = (lat_dir - n_k * lat_dir.dot(n_k)).normalized()
        base = min(1.0, 0.45 + 5.5 * t) * (1.0 - notch * float(F.smoothstep(0.35, 0.55, t)))
        if kind == CONTOUR:                                                         # a body feather: broad, both vanes alike, round-ended
            wl = wt = width * base * math.sqrt(max(0.0, 1.0 - max(0.0, (t - 0.5) / 0.5) ** 2)) + 0.003
        else:
            wl = width * base * (1.0 - max(0.0, (t - 0.45) / 0.55) ** 1.5) + 0.003     # parallel vanes, the leading one cut back first:
            wt = width * base * (1.0 - max(0.0, (t - 0.62) / 0.38) ** 1.5) + 0.003     # the point is an oblique, whetted edge
        th = 0.012 * (1.0 - 0.7 * t) + 0.003
        lat = [-wl * lead, -wl * lead * 0.4, 0.0, wt * (1 - lead) * 0.4, wt * (1 - lead), 0.0]
        lift = [0.0, th, th * 1.5, th, 0.0, -th * 0.7]
        ring = []
        for m, l in zip(lat, lift):
            o = l_k * m
            ring.append(c + o + n_k * (l - (twist * o.dot(sp) if sp is not None else 0.0)))
        rings.append(ring)
        ft += [t] * 6
        fe += [-1.0, -0.4, 0.0, 0.4, 1.0, 0.0]
        fm += lat
    ob = F.loft('feather', rings)
    for name, vals in (('ft', ft), ('fe', fe), ('fm', fm), ('fL', [length] * len(ft)), ('fs', [seed] * len(ft)), ('fk', [float(kind)] * len(ft))):
        F.set_floats(ob, name, vals)
    return ob


REMIGES, COVERTS = [], []
P_LEN = [2.75, 2.85, 3.0, 3.15, 3.35, 3.55, 3.65, 3.6, 3.4, 3.0]
for s in (-1, 1):
    for k in range(10):                     # primaries from the hand: P1 hangs along the chord, P10 runs out along the leading edge
        pt, a, c, nf, dep = wing_frame(s, 0.8 + 0.2 * k / 9)
        phi = math.radians(90 - 9.0 * k)
        lead_dir = a * math.sin(phi) - c * math.cos(phi)
        d = a * math.cos(phi) + c * math.sin(phi)
        REMIGES.append(feather(pt + c * min(0.2, dep * 0.4) + nf * (0.006 * k), d, nf, P_LEN[k], 0.54 if k >= 5 else 0.64, 0.05,
                               0.3 if k >= 5 else 0.38, FLIGHT, lead_dir, 0.12, lead_dir, 0.3 if k >= 5 else 0.0))
        COVERTS.append(feather(pt + c * 0.08 + nf * 0.13, d, nf, 1.15 - 0.03 * k, 0.4, 0.05, 0.4, COVERT, lead_dir, 0.12, lead_dir))
    for k in range(18):                     # secondaries along the forearm
        f = k / 17
        pt, a, c, nf, dep = wing_frame(s, 0.36 + 0.44 * f)
        REMIGES.append(feather(pt + c * (0.3 * dep), (c + a * (0.04 + 0.2 * f)).normalized(), nf, 2.7 - 0.3 * f + rng.uniform(-0.06, 0.06), 0.7,
                               0.04, 0.42, FLIGHT, a, 0.16, a))
    for k in range(6):                      # tertials, close to the body
        f = k / 5
        pt, a, c, nf, dep = wing_frame(s, 0.1 + 0.25 * f)
        REMIGES.append(feather(pt + c * (0.32 * dep), (c - a * 0.12).normalized(), nf, 2.35 - 0.15 * f, 0.66, 0.04, 0.45, FLIGHT, a, 0.16, a))
    for k in range(30):                     # lesser coverts over the leading edge, small and close
        f = k / 29
        pt, a, c, nf, dep = wing_frame(s, 0.05 + 0.85 * f)
        rad = float(np.interp(0.05 + 0.85 * f, [0, 0.36, 0.8, 1], [0.42, 0.3, 0.22, 0.12]))
        COVERTS.append(feather(pt - c * (rad * 0.7) + nf * (rad * 0.75), (c + nf * 0.25).normalized(), nf, 0.4 + 0.25 * rad, 0.2, 0.15, 0.45, COVERT, a, 0.12, a))
    pt, a, c, nf, dep = wing_frame(s, 0.79)
    for k in range(3):                      # the alula, the thumb's stiff little fan at the wrist
        REMIGES.append(feather(pt - c * 0.08 + nf * (0.05 + 0.02 * k), (a * 0.92 - c * (0.25 + 0.08 * k)).normalized(), nf, 1.05 - 0.15 * k, 0.2,
                               0.03, 0.35, FLIGHT, -c, 0.1, -c))
    for face in (1, -1):                    # greater coverts over the roots of the flight feathers, on both faces
        for k in range(20):
            f = k / 19
            pt, a, c, nf, dep = wing_frame(s, 0.04 + 0.76 * f)
            COVERTS.append(feather(pt + c * (0.2 * dep) + nf * (face * 0.17), (c + a * 0.06).normalized(), nf * face, 0.92 * dep + 0.1, 0.46 - 0.08 * f,
                                   0.08, 0.45, COVERT, a, 0.14, a))
    for k in range(24):                     # median coverts, on the face she shows
        f = k / 23
        pt, a, c, nf, dep = wing_frame(s, 0.03 + 0.79 * f)
        COVERTS.append(feather(pt + c * (0.02 * dep) + nf * 0.21, c, nf, 0.5 * dep + 0.12, 0.34, 0.1, 0.45, COVERT, a, 0.14, a))
N_WING = len(COVERTS)                       # the wings' coverts bake on a sheet of their own; the body's plumage on another
for k in range(12):                         # the tail, fanned and braced toward the rock
    a = math.radians(-48 + 96 * k / 11)
    REMIGES.append(feather(SPINE[0] + Vector((-0.1, math.sin(a) * 0.3, 0.15)), Vector((-0.55, math.sin(a) * 0.62, -0.84)), Vector((-0.84, 0, 0.55)),
                           2.5 + 0.2 * math.cos(a) + rng.uniform(-0.06, 0.06), 0.5, 0.05, 0.47, FLIGHT, Vector((0, 1 if a >= 0 else -1, 0)), 0.12,
                           Vector((0, 1, 0))))
t_neck = (SPINE[6] - SPINE[4]).normalized()
u_neck = Vector((0, 1, 0)).cross(t_neck).normalized()
v_neck = t_neck.cross(u_neck)
for row, (count, ln, back) in enumerate(((30, 0.8, 0.0), (26, 0.62, 0.2), (22, 0.48, 0.38))):   # the condor's ruff at the root of the neck
    for k in range(count):
        a = 2 * math.pi * (k + 0.5 * row) / count
        ca, sa = math.cos(a), math.sin(a)
        rad = 0.9 / math.sqrt((ca / (0.65 if ca > 0 else 0.55)) ** 2 + (sa / 0.75) ** 2)
        radial = u_neck * ca + v_neck * sa
        COVERTS.append(feather(SPINE[5] + radial * rad + t_neck * back, (radial * 0.75 - t_neck * 0.66).normalized(), radial, ln * rng.uniform(0.85, 1.1),
                               0.24, 0.12, 0.5, RUFF))
NECK = (-HF * 0.58 - HU * 0.82).normalized()
for row in range(4):                        # the lanceolate feathers of the nape, lying flat down the back of the head
    for k in range(11):
        a, y = -(0.05 + 0.15 * row), (-0.32 + 0.064 * k) * (1.0 - 0.12 * row)
        up = SKULL[2] * math.sqrt(max(0.05, 1 - (a / SKULL[0]) ** 2 - (y / SKULL[1]) ** 2)) - 0.02
        n = (HF * (a / SKULL[0] ** 2) + HL * (y / SKULL[1] ** 2) + HU * (up / SKULL[2] ** 2)).normalized()
        COVERTS.append(feather(HC + HF * a + HU * up + HL * y, NECK - n * n.dot(NECK), n, rng.uniform(0.26, 0.36) * (1 + 0.25 * row), 0.15,
                               0.45, 0.5, HACKLE))
for s in (-1, 1):
    hip, ank, foot = LEGS[s]
    for k in range(13):                     # the ragged hem of the trousers over the shank
        a = 2 * math.pi * k / 13 + rng.uniform(-0.15, 0.15)
        radial = Vector((math.cos(a), math.sin(a), 0.0))
        COVERTS.append(feather(ank + radial * 0.38 + Z * 0.3, (-Z + radial * rng.uniform(0.1, 0.35)).normalized(), radial, rng.uniform(0.45, 0.8),
                               rng.uniform(0.18, 0.26), 0.08, 0.5, COVERT))
    for tier, f in enumerate((0.15, 0.28, 0.41, 0.54, 0.67, 0.8)):   # the trousers: a soft pelt in tiers down the thigh, each over the next
        c = hip.lerp(ank, f)
        rad = float(np.interp(f, [0, 0.5, 0.85, 1], [0.7, 0.6, 0.48, 0.3]))
        for k in range(18):
            a = 2 * math.pi * (k + 0.5 * tier) / 18 + rng.uniform(-0.12, 0.12)
            radial = Vector((math.cos(a), math.sin(a), 0.0))
            COVERTS.append(feather(c + radial * (rad * 0.88), (-Z + radial * rng.uniform(0.08, 0.3) + Vector((0, 0, 0))).normalized(), radial,
                                   rng.uniform(0.75, 1.15), rng.uniform(0.22, 0.28), rng.uniform(0.08, 0.2), 0.5, CONTOUR))
    for z in (4.4, 3.75):                   # flank feathers hanging over the thighs
        k = section_at(z)
        t_b = (SPINE_PATH[min(k + 1, len(SPINE_PATH) - 1)] - SPINE_PATH[k - 1]).normalized()
        for a in (-0.75, -0.4, -0.05, 0.3):
            root = body_surface(k, a if s > 0 else math.pi - a)
            out = (root - SECTIONS[k]['c']).normalized()
            COVERTS.append(feather(root, (-t_b + out * 0.15).normalized(), out, rng.uniform(1.6, 2.0), 0.45, 0.1, 0.45, COVERT))
for z in (3.95, 3.6):                       # the belly's skirt, hanging over the tops of the thighs
    k = section_at(z)
    t_b = (SPINE_PATH[min(k + 1, len(SPINE_PATH) - 1)] - SPINE_PATH[k - 1]).normalized()
    for a in np.linspace(-math.pi / 2 - 1.3, -math.pi / 2 + 1.3, 9):
        root = body_surface(k, a)
        out = (root - SECTIONS[k]['c']).normalized()
        COVERTS.append(feather(root, (-t_b + out * 0.1).normalized(), out, rng.uniform(1.2, 1.6), 0.45, 0.1, 0.5, COVERT))
ARC_S = np.concatenate([[0.0], np.cumsum([(b - a).length for a, b in zip(SPINE_PATH[:-1], SPINE_PATH[1:])])])
SKIN = BVHTree.FromObject(low, bpy.context.evaluated_depsgraph_get())       # the fused skin as it is, not the sections it grew from


def on_skin(p):
    hit, nrm = SKIN.find_nearest(p)[:2]
    return hit, (nrm if nrm.dot(p - hit) >= 0 else -nrm)


for row, sa in enumerate(np.arange(0.45, SPINE_LEN - 0.75, 0.2)):   # the contour feathers over the whole trunk, each row over the next
    k = int(np.argmin(np.abs(ARC_S - sa)))
    sec = SECTIONS[k]
    t_b = (SPINE_PATH[min(k + 1, len(SPINE_PATH) - 1)] - SPINE_PATH[max(k - 1, 0)]).normalized()
    perim = math.pi * (1.5 * (sec['w'] + 0.5 * (sec['hu'] + sec['hd'])) - math.sqrt((sec['w'] * (sec['hu'] + sec['hd']) * 0.5) * 1.0))
    count = max(14, int(perim / 0.2))
    scale = float(np.clip(sec['w'] / 1.3, 0.6, 1.0))
    for j in range(count):
        a = 2 * math.pi * (j + 0.5 * (row % 2) + rng.uniform(-0.2, 0.2)) / count
        probe = body_surface(k, a, 0.5)
        ray = (body_surface(k, a, 1.0) - probe).normalized()
        hit, nrm, _, _ = SKIN.ray_cast(probe, ray, 4.0)
        if hit is None:
            continue
        out = nrm if nrm.dot(ray) > 0 else -nrm
        root = hit + out * 0.012
        down = (-t_b - out * out.dot(-t_b)).normalized()                    # down the body, in the plane of the skin
        yaw = rng.uniform(-0.25, 0.25)                                           # no two lie quite alike
        down = (down * math.cos(yaw) + out.cross(down) * math.sin(yaw)).normalized()
        COVERTS.append(feather(root, down, out, rng.uniform(0.46, 0.62) * scale, rng.uniform(0.24, 0.3) * scale, 0.0, 0.5, CONTOUR, hug=on_skin))
print('FORGE feathers', len(REMIGES), 'flight', len(COVERTS), 'coverts')


def paint_feather(q, nq, ob):
    """Blue-black vanes with the barbs drawn off the shaft in clumps, a split here and there, the shaft pale; an oil-blue sheen
    mid-vane; silver in broken streaks along the broad vane of some, at the tips of a few, the ruff silver throughout; and on every
    one a bright honed edge, as if each had been whetted."""
    t, e, m, ln, seed, kind = (F.floats(ob, k) for k in FEATHER_ATTRS)
    arc = t * ln
    ae, am = np.abs(e), np.abs(m)
    flight, covert, ruff, hackle, contour = (np.abs(kind - k) < 0.5 for k in (FLIGHT, COVERT, RUFF, HACKLE, CONTOUR))
    shaft = F.smoothstep(0.03, 0.01, am) * F.smoothstep(1.0, 0.55, t)
    phase = (arc - am * 0.85) / 0.11 * 2 * math.pi
    clump = 0.5 + 0.5 * np.cos(phase)
    split = F.smoothstep(0.93, 0.99, np.cos(phase / 5.0 + seed * 40.0)) * F.smoothstep(0.3, 0.6, ae)
    edge = F.smoothstep(0.8, 0.97, ae) * (1.0 - 0.8 * contour)                 # the body's own feathers soft, not whetted
    fray = contour * F.smoothstep(0.55, 0.75, F.fbm(np.stack([arc * 9.0, e * 3.0, seed * 31.0], 1), 2)) * F.smoothstep(0.5, 0.9, ae)
    streak = flight * (seed > 0.6) * F.smoothstep(0.2, 0.32, e) * F.smoothstep(0.62, 0.48, e) * F.smoothstep(0.2, 0.45, t) * F.smoothstep(0.95, 0.75, t)
    streak = streak * F.smoothstep(0.38, 0.62, F.fbm(np.stack([arc * 1.5, e * 2.0, seed * 50.0], 1), 3))   # broken, as a streak is
    tipband = covert * (seed > 0.72) * F.smoothstep(0.82, 0.93, t)
    silver = np.clip(streak * 0.75 + tipband * 0.6 + ruff * (0.35 + 0.5 * clump) * F.smoothstep(0.15, 0.65, t), 0, 1)
    col = DARK[None, :] * (0.75 + 0.45 * clump - 0.15 * contour * clump + 0.1 * contour * (seed - 0.5))[:, None]
    col = F.mix(col, SHEEN, F.smoothstep(0.15, 0.7, ae) * (1 - edge) * (0.55 - 0.35 * contour) * F.smoothstep(0.2, 0.7, t * contour + (1 - contour)))
    col = F.mix(col, np.array([0.006, 0.007, 0.01]), np.clip(split * 0.8 + fray * 0.7, 0, 1))
    col = F.mix(col, SILVER, silver)
    col = F.mix(col, HONE * 1.2, edge * 0.7)
    col = F.mix(col, np.array([0.3, 0.3, 0.32]), shaft * (1 - ruff) * 0.8)
    h = shaft * 0.002 + (clump - 0.5) * (0.0008 + 0.0012 * contour) - split * 0.0015 - edge * 0.0006 - fray * 0.0015
    return h, col, 0.42 - 0.14 * edge - 0.08 * silver + 0.08 * clump * (1 - silver) + 0.2 * contour


for group, material in ((REMIGES, 'M_Boss_Sturm_Remiges'), (COVERTS[:N_WING], 'M_Boss_Sturm_Coverts'), (COVERTS[N_WING:], 'M_Boss_Sturm_Contour')):
    blades = F.bake_part(F.join(material, group), material, paint_feather, 2048 if QUICK else 4096, 2 if QUICK else 3, 0.006, OPT['tmp'],
                         two_sided=True, simple=True)     # rays short of the feather lying over this one
    extra.append(F.strip(blades, FEATHER_ATTRS))

# ------------------------------------------------------------------ the beak, the eyes, the talons

c0 = BEAK_ROOT
upper = F.spline([c0, c0 + HF * 0.3 + HU * 0.06, c0 + HF * 0.58 - HU * 0.02, c0 + HF * 0.72 - HU * 0.18, c0 + HF * 0.7 - HU * 0.36], 6)
m0 = HC + HF * 0.42 - HU * 0.15
lower = F.spline([m0, m0 + HF * 0.28 - HU * 0.03, m0 + HF * 0.44 - HU * 0.01], 5)


def raptor_section(f, cu, cv):
    """A raptor's upper beak in section: a narrow rounded culmen, sides that flare down to the cutting edges, the underside
    open and shallow over the mandible; toward the hook it thins to a blade."""
    cv = cv * (0.5 + 0.5 * (1.0 - cu) * 0.5) * (1.0 - 0.35 * F.smoothstep(0.7, 1.0, f))
    return cu * (0.725 + 0.275 * math.tanh(cu * 3.0)), cv                  # no crease where the flat underside begins


beak = [F.tube('beak', upper, list(np.interp(np.linspace(0, 1, len(upper)), [0, 0.35, 0.65, 0.85, 1], [0.3, 0.26, 0.17, 0.08, 0.012])), 20,
               flat=0.62, profile=raptor_section),
        F.tube('mandible', lower, list(np.interp(np.linspace(0, 1, len(lower)), [0, 0.6, 1], [0.1, 0.065, 0.015])), 12, flat=0.75)]
BEAK_AXES = ([np.array(c0), np.array(m0)], [np.array(upper[-1]), np.array(lower[-1])])
UPPER, LOWER = [np.array(p) for p in upper], [np.array(p) for p in lower]


def paint_beak(q, nq):
    """Horn near black at the cere and slate toward the hook, with the growth lines of keratin; the cutting edge of the upper
    beak and the point of the hook whetted pale, like everything else on her."""
    t = F.along_axes(q, *BEAK_AXES)
    du, _, ang = F.limb_coords(q, UPPER, np.array(-HU))
    dl = F.limb_coords(q, LOWER, np.array(-HU))[0]
    lines = F.fbm(np.stack([t * 4.0, ang * 22.0, np.full(len(q), 3.0)], 1), 3)        # keratin grows from the root: fine lines run lengthwise
    flake = F.smoothstep(0.62, 0.7, F.fbm(np.stack([t * 9.0, ang * 3.0, np.full(len(q), 7.0)], 1), 2))   # old horn lifting in layers
    c = F.mix(np.tile(np.array([0.009, 0.0095, 0.011]), (len(q), 1)), np.array([0.018, 0.019, 0.022]), F.smoothstep(0.5, 0.98, t)) * (0.8 + 0.4 * lines)[:, None]
    up_side = (du < dl)
    cere = up_side * F.smoothstep(0.2, 0.3, t) * F.smoothstep(0.5, 0.38, t)             # the bare waxy skin round the root, the nostril in it
    nare = up_side * F.smoothstep(1.0, 0.6, np.hypot((t - 0.34) / 0.045, (np.abs(ang) - 2.0) / 0.28))
    hone = F.smoothstep(0.88, 0.99, t) * 0.4                                           # the point of the hook worn to steel
    c = F.mix(c, np.array([0.013, 0.0125, 0.013]), cere)
    c = F.mix(c, np.array([0.004, 0.004, 0.005]), nare)
    c = F.mix(c, np.array([0.045, 0.047, 0.052]), hone)
    h = (lines - 0.5) * 0.006 - flake * 0.002 + cere * 0.004 - nare * 0.03
    return h, c, np.clip(0.7 + 0.2 * (lines - 0.5) + 0.1 * flake - 0.16 * hone + 0.06 * cere, 0.35, 0.92)


extra.append(F.bake_part(F.join('beak', beak), 'M_Boss_Sturm_Beak', paint_beak, 512 if QUICK else 2048, 2, 0.012, OPT['tmp']))


def paint_eyes(q, nq):
    """Amber, twin suns: round a black pupil a white-gold corona, deepening to amber and orange at the rim of the iris."""
    best, r = np.full(len(q), 1e9), np.zeros(len(q))
    for c, ax in EYES:
        rel = q - np.array(c)
        along = rel @ np.array(ax)
        dist = np.linalg.norm(rel, axis=1)
        near = dist < best
        best = np.where(near, dist, best)
        r = np.where(near, np.linalg.norm(rel - along[:, None] * np.array(ax), axis=1) / 0.14, r)
    rays = F.fbm(q * 90.0, 3)
    c = F.mix(np.tile(np.array([0.98, 0.62, 0.12]), (len(q), 1)), np.array([0.85, 0.36, 0.03]), F.smoothstep(0.38, 0.6, r))
    c = F.mix(c, np.array([0.3, 0.08, 0.0]), F.smoothstep(0.62, 0.84, r)) * (0.75 + 0.45 * rays)[:, None]
    c = F.mix(c, np.array([0.03, 0.01, 0.0]), F.smoothstep(0.84, 0.94, r))
    pupil = F.smoothstep(0.38, 0.33, r)
    c = F.mix(c, np.array([0.0, 0.0, 0.0]), pupil)
    return None, c, np.full(len(q), 0.04), c * ((1 - pupil) * F.smoothstep(0.9, 0.7, r) * 0.5)[:, None]


eyes = F.join('eyes', [F.blob_in(f'eye{k}', c, (HU.cross(ax), HU, ax), (0.14, 0.14, 0.085), 24) for k, (c, ax) in enumerate(EYES)])
extra.append(F.bake_part(eyes, 'M_Boss_Sturm_Eye', paint_eyes, 256 if QUICK else 512, 3, 0.006, OPT['tmp'], emit_strength=3.0))
TALON_AXES, talons = ([], []), []
for tip, d, sc in TOES:                     # gold, curved, a forearm long, the hind one the killing claw
    base = tip + d * 0.03 + Z * 0.035
    pts = [base, base + d * (0.23 * sc) + Z * (0.08 * sc), base + d * (0.46 * sc) - Z * (0.02 * sc), base + d * (0.54 * sc) - Z * (base.z - 0.01)]
    sp = F.spline(pts, 4)
    talons.append(F.tube('talon', sp, [0.09 * sc * (1 - k / (len(sp) - 1)) ** 0.85 + 0.004 for k in range(len(sp))], 10, flat=0.72))
    TALON_AXES[0].append(np.array(base))
    TALON_AXES[1].append(np.array(pts[-1]))


def paint_talon(q, nq):
    """Gold over amber keratin: dull and dark where the claw leaves the toe, bright and hard along its curve, the point honed."""
    t = F.along_axes(q, *TALON_AXES)
    grain = F.fbm(q * 60.0, 3)
    gold = F.smoothstep(0.05, 0.35, t)
    honed = F.smoothstep(0.85, 1.0, t)
    c = F.mix(np.tile(np.array([0.42, 0.27, 0.08]), (len(q), 1)), np.array([1.0, 0.72, 0.3]), gold)
    c = F.mix(c, np.array([1.0, 0.86, 0.6]), honed) * (0.85 + 0.3 * grain)[:, None]
    return (grain - 0.5) * 0.0015, c, 0.42 - 0.2 * gold - 0.08 * honed + 0.1 * (grain - 0.5), None, 0.35 + 0.55 * gold


extra.append(F.bake_part(F.join('talons', talons), 'M_Boss_Sturm_Talon', paint_talon, 512 if QUICK else 2048, 3, 0.01, OPT['tmp']))

boss = F.join('SM_Boss_Sturmkralle', [low] + extra)
size = F.export_gltf(OPT['out'], 'SM_Boss_Sturmkralle', [boss])
print('FORGE gltf bytes', size, 'tris', sum(len(q.vertices) - 2 for q in boss.data.polygons))

# ------------------------------------------------------------------ present (redo alone with present.py)

import present

present.run('Sturmkralle', OPT)
F.done()

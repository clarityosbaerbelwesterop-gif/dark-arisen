"""Havfrue Modor, the Sea-Mother (docs/design/bosses/havfrue_modor.md 2.1, 3.3).

About two hundred metres from head to tail tip: serpentine but soft, whale and sea serpent and something without earthly
parallel, without a hard edge anywhere. Her skin is iridescent, deep ocean blue, moonlit silver-white and a pale green-gold
(made in her calm, when it runs to silver); her light is her own, a bioluminescence of blue-green (3.3). Eight eyes, each two
metres across, in a row of four along either side of her head; a face of roughly human proportions whose features do not quite
resolve; a mouth that is plainly there and never shows its teeth. Along her left flank and on her tail, the long pale wounds of
the 1847 dragon-bone harpoons, not fully healed. She is made as she rises beside La Liberacion (3.3): her head and upper body
out of the water in one long bow toward the ship, the rest of her going down into the dark. Faces +X, +Y is her left, z = 0 is
the sea.

Three texture sets, by how close the eye comes: the head (4096), her body down to some thirty metres under the sea (4096) and
the long rest of her in the dark (2048). The head's high-poly is cut finer than the body's so that its paint holds up in the
close shots; the eyelids and the mouth are sculpted into the game mesh itself, not only into its maps.

  <python with bpy> havfrue_modor.py -- [--quick] [--clay] [--out DIR] [--shots DIR] [--tmp DIR]

--clay renders the sculpted form alone, without maps, for work on her shape (Havfrue_clay*.png in the shots folder).
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy  # first: the bpy wheel provides mathutils
import bmesh
import numpy as np
from mathutils import Vector

import forge as F

OPT = F.args()
QUICK = OPT['quick']
ARGV = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
CLAY = '--clay' in ARGV
Z = np.array([0.0, 0.0, 1.0])

F.reset()
GROUPS = {'head': [], 'body': []}


def part(group, ob):
    GROUPS[group].append(ob)
    return ob


# ------------------------------------------------------------------ the head: bowed to the ship, tilted a little, as one who asks

PITCH, ROLL, YAW = math.radians(32), math.radians(8), math.radians(-14)   # turned a little toward the ship, off her right bow
HF = Vector((math.cos(PITCH) * math.cos(YAW), math.cos(PITCH) * math.sin(YAW), -math.sin(PITCH)))
L0 = Vector((-math.sin(YAW), math.cos(YAW), 0.0))
U0 = HF.cross(L0)
HL = (L0 * math.cos(ROLL) + U0 * math.sin(ROLL)).normalized()
HU = HF.cross(HL).normalized()
HC = Vector((8.0, 0.0, 19.5))
AX = (HF, HL, HU)
GAZE = Vector((95.0, -30.0, 7.0))            # La Liberacion's deck, some hundred metres off (3.3): where all eight of them look


def at(a, l, b):
    """A point in her head's frame: a forward along her face's gaze, l to her left, b up her brow."""
    return HC + HF * a + HL * l + HU * b


def lump(name, a, l, b, r, seg=28):
    return part('head', F.blob_in(name, at(a, l, b), AX, r, seg))


# a whale's head more than a neck's: as broad as the body behind it, the brow domed like a beluga's, the face a smooth mask on the
# front of it where the features are only suggested (a ridge between the first eyes, the long closed line of the mouth)
lump('cranium', 0.0, 0.0, 0.3, (9.5, 7.4, 7.0), 48)
lump('nape', -8.5, 0.0, 0.6, (6.5, 7.2, 7.0), 40)
lump('melon', 4.5, 0.0, 3.0, (5.0, 6.0, 4.0), 36)
lump('face', 5.8, 0.0, -1.2, (3.9, 6.2, 5.2), 40)
lump('upper_lip', 8.7, 0.0, -2.75, (1.1, 3.6, 0.75), 28)
lump('lower_lip', 8.4, 0.0, -3.65, (1.05, 3.3, 0.8), 28)
lump('jaw', 5.2, 0.0, -4.0, (4.6, 5.8, 2.9), 36)
lump('chin', 8.1, 0.0, -4.9, (1.4, 2.6, 1.3), 20)
lump('throat', -1.5, 0.0, -5.0, (7.5, 6.8, 4.5), 36)
# eight eyes (2.1): the first pair where a woman's would be, the rest running back along either side of her head like a diadem
EYE_PLAN = [(8.6, 3.1, 1.0), (6.4, 5.9, 1.9), (3.6, 7.1, 2.7), (0.6, 7.5, 3.2)]

# ------------------------------------------------------------------ the body: up out of the sea in one bow, then down into the dark

CTRL = [HC - HF * 5.0, Vector((-3.5, -0.5, 21.5)), Vector((-11.0, -2.0, 15.0)), Vector((-16.0, -3.5, 6.0)),
        Vector((-19.0, -4.5, 0.0)), Vector((-24.0, -4.5, -14.0)), Vector((-34.0, -1.0, -30.0)), Vector((-48.0, 5.0, -46.0)),
        Vector((-64.0, 11.0, -62.0)), Vector((-82.0, 10.0, -78.0)), Vector((-100.0, 3.0, -92.0)), Vector((-116.0, -4.0, -104.0)),
        Vector((-128.0, -8.0, -112.0))]
SPINE = F.spline(CTRL, 8)
SP = np.array([tuple(v) for v in SPINE])
ARC = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(SP, axis=0), axis=1))])
LEN = float(ARC[-1])
R_T = [0.0, 0.04, 0.11, 0.2, 0.33, 0.5, 0.65, 0.78, 0.86, 1.0]   # her girth along her length, as a fraction of it
R_V = [7.2, 7.8, 10.5, 12.0, 12.8, 11.5, 9.0, 6.0, 3.8, 0.5]
SPINE_C = F.spline(CTRL, 4)


def axes_at(sv):
    """Her own frame sv metres along her: toward the tail, her back (world up laid square to her) and her right."""
    i = int(np.clip(np.searchsorted(ARC, sv), 1, len(SP) - 1))
    t = SP[i] - SP[i - 1]
    t = t / np.linalg.norm(t)
    up = Z - t * (t @ Z)
    up = up / np.linalg.norm(up)
    return t, up, np.cross(up, t)


secs = []
for sv in np.arange(0.0, LEN + 1e-6, 2.5):
    f = sv / LEN
    r = float(np.interp(f, R_T, R_V))
    x = float(np.clip((f - 0.84) / 0.16, 0.0, 1.0))         # the tail spreads into a soft round paddle, a sea-cow's, not a fluke
    w = max(r * 1.05, 17.0 * x ** 0.9 * math.sqrt(max(0.0, 1.0 - x ** 4)))
    th = max(r * (1.0 - 0.55 * float(F.smoothstep(0.0, 0.5, x))), 0.35)
    c = tuple(float(np.interp(sv, ARC, SP[:, k])) for k in range(3))
    t, up, right = axes_at(sv)
    secs.append(dict(c=c, right=tuple(right), up=tuple(up), w=w, hu=th * 0.95, hd=th * 0.92, pu=2.0, pd=2.0))
part('body', F.body('body', secs, 40))
HEAD_LEN = (at(9.8, 0, -1.9) - CTRL[0]).length
print('FORGE length', round(LEN + HEAD_LEN, 1), 'm head to tail tip')

trees = [F.bvh(GROUPS[g]) for g in ('head', 'body')]
skin = F.fuse('havfrue_skin', [o for g in GROUPS.values() for o in g], 0.3 if QUICK else 0.12, smooth=4)
w = F.region_weights(skin, trees, soft=0.6)
F.set_attr(skin, 'RegA', np.stack([w[:, 0], w[:, 1], np.zeros(len(w))], 1))

# ------------------------------------------------------------------ the eyes found on her skin, the lids and the mouth sculpted

STREE = F.bvh([skin])
EYE_R, EYE_SINK = 1.15, 0.75                # each eye a ball 2.3 m across sunk to show a 2 m almond (2.1)
EYES = []                                    # per eye: surface point, normal, toward its outer corner, up its face, its gaze
for s in (-1, 1):
    for a, l, b in EYE_PLAN:
        loc = STREE.find_nearest(at(a, s * l, b))[0]
        nrm = Vector((0.0, 0.0, 0.0))
        for hit in STREE.find_nearest_range(loc, 1.2):
            nrm += hit[1]
        nrm.normalize()
        back = -HF - nrm * nrm.dot(-HF)
        back.normalize()
        up = HU - nrm * nrm.dot(HU) - back * back.dot(HU)
        up.normalize()
        gaze = (nrm * 0.55 + (GAZE - (loc - nrm * EYE_SINK)).normalized() * 0.45).normalized()
        EYES.append(tuple(np.array(v) for v in (loc, nrm, back, up, gaze)))


def mouth_line(l):
    """Where the lips meet, by l across the face: level in the middle, down a little toward corners far back along the jaw."""
    return -3.15 - 0.012 * l ** 2 - 0.25 * F.smoothstep(2.5, 4.8, np.abs(l))


def sculpt(q):
    """The forms too big for a normal map: her eyes sunk in soft lids, heavy above (kind, and very old), the closed mouth, and
    the folds where her bowed head presses into her throat."""
    h = np.zeros(len(q))
    best = np.full(len(q), 9.0)
    for S, N, BK, UP, G in EYES:
        rel = q - S
        x, y = rel @ BK, rel @ UP
        r = np.hypot(x, y)
        sel = np.nonzero((r < 2.0) & (np.abs(rel @ N) < 1.5) & (r < best))[0]
        if not len(sel):
            continue
        xs, ys, rs = x[sel], y[sel], r[sel]
        ball = -EYE_SINK + np.sqrt(np.maximum(EYE_R ** 2 - rs ** 2, 0.0))   # the eyeball's surface, over the skin it replaces
        xx = np.clip(np.abs(xs), 0.0, 1.0)
        yc = -0.12 * xs                                  # the opening falls a little toward the outer corner: kind, and sad
        yu = yc + 0.45 * (1 - xx ** 2) ** 0.8            # an almond, two metres across: the upper lid heavy over it
        yl = yc - 0.4 * (1 - xx ** 2) ** 0.9
        opening = F.smoothstep(0.0, 0.08, yu - ys) * F.smoothstep(0.0, 0.08, ys - yl) * F.smoothstep(1.0, 0.9, np.abs(xs))
        lids = np.maximum(ball + 0.12, 0.12 * F.smoothstep(1.75, 1.1, rs))   # the lids lie on the ball and ease into the skin
        h[sel] = (opening * (ball - 0.3) + (1 - opening) * lids) * F.smoothstep(2.0, 1.6, rs)
        best[sel] = rs
    rel = q - np.array(HC)
    a, l, b = rel @ np.array(HF), rel @ np.array(HL), rel @ np.array(HU)
    bm = mouth_line(l)                                   # the closed mouth, long, its corners a little down
    span = F.smoothstep(5.2, 4.2, np.abs(l)) * F.smoothstep(5.5, 7.0, a)
    h += -0.2 * F.smoothstep(0.22, 0.0, np.abs(b - bm)) * span
    fold = F.smoothstep(-2.6, -4.2, b) * F.smoothstep(-5.0, -2.0, a) * F.smoothstep(3.5, 1.0, a) * F.smoothstep(5.5, 3.0, np.abs(l))
    h += 0.16 * np.sin(a * 2.2 + 0.3 * l) * fold
    return h


F.push(skin, sculpt(F.co(skin)))

if CLAY:
    import present

    pre = present.PRESETS['HavfrueModor']
    F.assign(skin, F.flat_material('clay', (0.42, 0.45, 0.5), 0.35, 0.3))
    for k, (S, N, BK, UP, G) in enumerate(EYES):
        e = F.blob_in(f'eye{k}', Vector(S - N * EYE_SINK), (Vector(np.cross(UP, N)), Vector(UP), Vector(N)), EYE_R, 24)
        F.assign(e, F.flat_material('eye_clay', (0.05, 0.22, 0.24), 0.05))
    F.stage(**pre['stage'])
    present.place_lights(pre)
    for suffix, eye, target, lens in pre['shots']:
        F.shoot(os.path.join(OPT['shots'], 'Havfrue_clay' + suffix + '.png'), eye, target, lens, (960, 540), 16, exposure=pre['exposure'])
    F.done()

# ------------------------------------------------------------------ the game mesh: three regions, three texture sets

SPLIT = 75.0                                 # metres along her: where the second set ends, some thirty metres under the sea
SETS = [('Head', 1024 if QUICK else 4096), ('Body', 1024 if QUICK else 4096), ('Deep', 512 if QUICK else 2048)]


def regions(ob):
    """Per vertex: 0 the head, 1 her body down to SPLIT, 2 the rest of her."""
    head = F.get_attr(ob, 'RegA')[:, 0] > 0.5
    arc = F.limb_coords(F.co(ob), SPINE_C, Z)[1]
    return np.where(head, 0, np.where(arc < SPLIT, 1, 2))


def face_values(ob, per_vertex):
    """A per-vertex value read at each face's first corner, and each face's triangle count."""
    me = ob.data
    ls = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get('loop_start', ls)
    lt = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get('loop_total', lt)
    lv = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get('vertex_index', lv)
    return per_vertex[lv[ls]], lt - 2


def game_mesh(base, name, budgets):
    """The fused skin decimated region by region (the head kept densest): while one region is brought down to its triangle
    budget the others are held (a vertex group the decimation may not touch)."""
    low = F.duplicate(base, name)
    for k in (2, 1, 0):
        reg = regions(low)
        freg, ntri = face_values(low, reg)
        have, total = int(ntri[freg == k].sum()), int(ntri.sum())
        if have <= budgets[k]:
            continue
        vg = low.vertex_groups.new(name=f'dec{k}')
        vg.add(np.nonzero(reg == k)[0].tolist(), 1.0, 'REPLACE')
        m = low.modifiers.new('dec', 'DECIMATE')
        m.ratio = (total - have + budgets[k]) / total
        m.vertex_group = vg.name
        F.apply_modifier(low, m)
        low.vertex_groups.remove(vg)
    F.apply_modifier(low, low.modifiers.new('tri', 'TRIANGULATE'))
    for p in low.data.polygons:
        p.use_smooth = True
    return low


def unwrap_sets(low):
    """Each region unwrapped into a texture set of its own; returns the region of every face."""
    freg = face_values(low, regions(low))[0]
    F.activate(low)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_mode(type='FACE')
    me = low.data
    for k, (_, size) in enumerate(SETS):
        bpy.ops.mesh.select_all(action='DESELECT')
        bm = bmesh.from_edit_mesh(me)
        bm.faces.ensure_lookup_table()
        for i in np.nonzero(freg == k)[0]:
            bm.faces[int(i)].select_set(True)
        bmesh.update_edit_mesh(me)
        bpy.ops.uv.smart_project(angle_limit=math.radians(66), margin_method='FRACTION', island_margin=4.0 / size)
    bpy.ops.object.mode_set(mode='OBJECT')
    return freg


def refine(ob, times):
    """The head's high-poly cut finer than the rest of her: its paint is carried at the vertices and has to hold up close."""
    for _ in range(times):
        me = ob.data
        fw = face_values(ob, F.get_attr(ob, 'RegA')[:, 0])[0]
        pick = np.nonzero(fw > 0.3)[0]
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        edges = set()
        for i in pick:
            edges.update(bm.faces[int(i)].edges)
        bmesh.ops.subdivide_edges(bm, edges=list(edges), cuts=1, use_grid_fill=True, smooth=1.0)
        bm.to_mesh(me)
        bm.free()
        me.update()


def bake_sets(high, low, freg, sizes, extrusion, ao_samples, tmp):
    """forge.bake_maps for a game mesh in several texture sets: every face bakes into its own set's images (material slot k
    holds set k's target), all the sets of one map in one pass. Returns per set (base, normal, orm, emit)."""
    sc = bpy.context.scene
    sc.render.engine = 'CYCLES'
    sc.cycles.device = 'CPU'
    sc.render.bake.margin = 12
    em = F._emit_material('Col')
    high.data.materials.clear()
    high.data.materials.append(em)
    low.data.materials.clear()
    nodes = []
    for k in range(len(sizes)):
        bm = bpy.data.materials.new(f'forge_bake_target{k}')
        bm.use_nodes = True
        node = bm.node_tree.nodes.new('ShaderNodeTexImage')
        bm.node_tree.nodes.active = node
        low.data.materials.append(bm)
        nodes.append(node)
    low.data.polygons.foreach_set('material_index', freg.astype(np.int32))

    def run(kind, label, samples, colorspace, div):
        imgs = []
        for k, node in enumerate(nodes):
            s = sizes[k] // div
            img = bpy.data.images.new(f'{label}_{SETS[k][0].lower()}', s, s, alpha=False, float_buffer=False)
            img.colorspace_settings.name = colorspace
            node.image = img
            imgs.append(img)
        sc.cycles.samples = samples
        F.activate(low, [high])
        bpy.ops.object.bake(type=kind, use_selected_to_active=True, cage_extrusion=extrusion, max_ray_distance=extrusion * 2.5, margin=12)
        return imgs

    normal = run('NORMAL', 'normal', 1, 'Non-Color', 1)
    ao = run('AO', 'ao', ao_samples, 'Non-Color', 2)
    base = run('EMIT', 'base', 1, 'sRGB', 1)
    em.node_tree.nodes['attr'].attribute_name = 'Rough'
    rough = run('EMIT', 'rough', 1, 'Non-Color', 2)
    em.node_tree.nodes['attr'].attribute_name = 'Metal'
    metal = run('EMIT', 'metal', 1, 'Non-Color', 2)
    em.node_tree.nodes['attr'].attribute_name = 'Emit'
    emit = run('EMIT', 'emit', 1, 'sRGB', 2)

    def px(img):
        a = np.empty(img.size[0] * img.size[1] * 4, np.float32)
        img.pixels.foreach_get(a)
        return a.reshape(img.size[1], img.size[0], 4)

    out = []
    for k in range(len(sizes)):
        o = px(ao[k])
        orm = bpy.data.images.new(f'orm_{SETS[k][0].lower()}', sizes[k] // 2, sizes[k] // 2, alpha=False)
        orm.colorspace_settings.name = 'Non-Color'
        packed = np.ones_like(o)
        packed[..., 0] = np.clip(o[..., 0] * 1.15, 0, 1)
        packed[..., 1] = px(rough[k])[..., 0]
        packed[..., 2] = px(metal[k])[..., 0]
        orm.pixels.foreach_set(packed.ravel())
        for img in (base[k], normal[k], orm, emit[k]):
            if tmp:
                img.filepath_raw = os.path.join(tmp, low.name + '_' + img.name + '.png')
                img.file_format = 'PNG'
                img.save()
            else:
                img.pack()
        out.append((base[k], normal[k], orm, emit[k]))
    return out


low = game_mesh(skin, 'SM_Boss_HavfrueModor', [12000, 12000, 8000] if QUICK else [30000, 42000, 28000])
FREG = unwrap_sets(low)
F.strip(low, ('RegA',))
high = F.subdivide(skin, 1)
refine(high, 2 if QUICK else 1)
print('FORGE high verts', len(high.data.vertices), 'low tris', len(low.data.polygons), 'per set', np.bincount(FREG, minlength=3).tolist())

# ------------------------------------------------------------------ her skin: iridescent, finely scaled, her light in it

DEEP = np.array([0.006, 0.024, 0.065])       # deep ocean blue, on her back
SILVER = np.array([0.62, 0.66, 0.7])         # silver-white, moonlight on water: her calm (a metal's reflectance)
TEAL = np.array([0.28, 0.55, 0.6])           # the blue running into the green
GOLD = np.array([0.52, 0.58, 0.3])           # pale green-gold, like phosphorescent algae
PEARL = np.array([0.72, 0.74, 0.76])         # mother-of-pearl, over her face
GLOW = np.array([0.25, 1.0, 0.85])           # her bioluminescence (3.3: soft blue-green)
ALGAE = np.array([0.6, 0.9, 0.4])            # the green-gold's own faint light
SCAR = np.array([0.72, 0.74, 0.75])
RAW = np.array([0.38, 0.26, 0.28])
DUSK = np.array([0.03, 0.045, 0.07])         # the dark of her lids and of the line of her mouth
SCARS = [(14.0, 36.0, 1.3, 0.0, 0.85), (18.0, 42.0, 1.62, 1.3, 1.05), (24.0, 44.0, 1.95, 2.1, 0.7),     # left flank, above the sea
         (0.8 * LEN, 0.9 * LEN, 1.5, 0.7, 0.8), (0.83 * LEN, 0.92 * LEN, 1.9, 2.9, 0.9)]                 # and on her tail


def iridescence(p, phase):
    """Silver running to blue-green and here and there to the pale green-gold, in broad bands that drift across her."""
    ph = phase + 5.0 * F.fbm(p * 0.02 + 1.7, 3)
    c = F.mix(np.tile(SILVER, (len(p), 1)), TEAL, (0.5 + 0.5 * np.sin(ph)) * 0.55)
    return F.mix(c, GOLD, F.smoothstep(0.55, 0.92, 0.5 + 0.5 * np.sin(ph * 0.53 + 2.1)) * 0.7)


def paint_body(p, nrm):
    d, arc, ang = F.limb_coords(p, SPINE_C, Z)
    dorsal = np.cos(ang)
    girth = np.interp(arc / LEN, R_T, R_V)
    u = ang * girth                                      # metres round her from the line of her back
    across = np.sin(ang) * girth                         # across her belly, unbroken through its middle
    back = F.smoothstep(0.1, 0.75, dorsal)
    belly = F.smoothstep(-0.45, -0.85, dorsal)
    # scales, small against her size and laid toward the tail; none on the pleated belly or on the face
    E, FA, FB, PX, PY, under = F.shingles(u, -arc, 0.55, 0.42, seed=3.0)
    scaled = (1 - belly) * F.smoothstep(2.0, 6.0, arc)
    h = (0.012 * F.smoothstep(0.0, 0.3, E) - 0.006 * under) * scaled
    # a whale's pleated throat and belly, from the chin down past where she breaks the sea
    pleat = 0.5 + 0.5 * np.cos(across / 0.75 * 2 * math.pi)
    pl = belly * F.smoothstep(95.0, 60.0, arc)
    h = h - pleat * pl * 0.05
    col = iridescence(p, arc * 0.11 + u * 0.09 + (FA - 0.5) * 0.9 * scaled)
    col = F.mix(col, DEEP, back)
    col = F.mix(col, PEARL * 0.82, belly * 0.65)
    col = col * ((0.86 + 0.28 * FB * scaled) * (1 - 0.25 * under * scaled) * (1 - 0.25 * pleat * pl))[:, None]
    metal = 0.85 - 0.5 * back - 0.4 * belly
    rough = 0.2 + 0.08 * back + 0.06 * under * scaled + 0.05 * pl
    alg = F.smoothstep(0.62, 0.78, F.fbm(p * 0.05 + 9.0, 4)) * F.smoothstep(-0.3, 0.4, dorsal)
    col = F.mix(col, GOLD * 0.85, alg * 0.6)
    metal = metal * (1 - 0.6 * alg)
    rough = rough + 0.15 * alg
    glow = np.outer(alg * 0.1, ALGAE)
    # photophores: small lights scattered down her flanks and thick under her, no two of a size; and a soft band of light low on
    # either flank, so that she reads as lit from within at a distance
    f1, _, cid = F.worley(p / 0.85)
    rad = 0.1 + 0.18 * cid
    where = np.maximum(F.smoothstep(0.5, 0.0, np.abs(np.abs(ang) - 1.9)) * 0.7, belly)
    lights = F.smoothstep(rad, rad * 0.3, f1 * 0.85) * where * (cid > 0.45 + 0.4 * (1 - where)) * F.smoothstep(4.0, 10.0, arc)
    band = F.smoothstep(0.45, 0.0, np.abs(np.abs(ang) - 2.05)) * (0.6 + 0.4 * F.fbm(p * 0.08 + 4.0, 3)) * F.smoothstep(4.0, 12.0, arc)
    glow = glow + np.outer(lights + band * 0.12, GLOW)
    col = F.mix(col, np.array([0.5, 0.75, 0.7]), lights * 0.5)
    # the harpoon wounds of 1847: long and pale, the scar raised at their edges and puckered round them, the middle still raw
    for s0, s1, line, ph, wd0 in SCARS:
        taper = F.smoothstep(s0, s0 + 2.5, arc) * F.smoothstep(s1, s1 - 2.5, arc)
        dist = np.abs(ang - (line + 0.06 * np.sin(arc * 0.3 + ph))) * girth
        wd = wd0 * (0.35 + 0.65 * np.sin(np.pi * np.clip((arc - s0) / (s1 - s0), 0, 1))) + 1e-3
        scar = F.smoothstep(wd, wd * 0.45, dist) * taper
        raw = F.smoothstep(wd * 0.4, 0.0, dist) * taper
        ridge = F.smoothstep(wd * 1.5, wd, dist) * F.smoothstep(wd * 0.75, wd, dist) * taper
        pucker = F.smoothstep(wd * 3.0, wd, dist) * taper * (0.5 + 0.5 * np.sin((arc - s0) * 5.0 + ph))
        h = h * (1 - scar) - raw * 0.09 + ridge * 0.05 + pucker * 0.012
        col = F.mix(F.mix(col, SCAR, scar), RAW, raw * 0.75)
        rough = rough * (1 - scar) + (0.55 - 0.2 * raw) * scar
        metal = metal * (1 - scar)
        glow = glow * (1 - scar)[:, None]
    return h, col, rough, glow, metal


def paint_head(p, nrm):
    """Mother-of-pearl over the face, its layers running across features they will not settle into; the deep blue of her
    crown; the lids darker, finely creased at the outer corners as old faces are; the long closed line of the mouth."""
    rel = p - np.array(HC)
    a, l, b = rel @ np.array(HF), rel @ np.array(HL), rel @ np.array(HU)
    up = nrm @ np.array(HU)
    face = F.smoothstep(3.5, 7.5, a) * F.smoothstep(4.0, 1.8, b)
    crown = F.smoothstep(0.2, 0.75, up) * (1 - face)
    nac = 0.5 + 0.5 * np.sin((a * 0.8 + b * 0.45 + l * 0.1) * 2.4 + F.fbm(p * 0.22, 3) * 7.0)
    pearl = F.mix(np.tile(PEARL, (len(p), 1)), TEAL * 1.2, nac * 0.28)
    pearl = F.mix(pearl, GOLD * 1.15, F.smoothstep(0.7, 0.95, nac) * 0.35)
    col = F.mix(F.mix(iridescence(p, a * 0.25 + b * 0.3), DEEP, crown), pearl, face)
    metal = 0.75 - 0.4 * crown - 0.2 * face
    rough = 0.2 + 0.06 * crown - 0.04 * face
    h = (F.fbm(p * 1.4, 3) - 0.5) * 0.01
    E, FA, FB, PX, PY, under = F.shingles(l, -a, 0.5, 0.38, seed=5.0)
    sc = F.smoothstep(1.0, -3.0, a) * (1 - face)
    h = h + (0.01 * F.smoothstep(0.0, 0.3, E) - 0.005 * under) * sc
    col = col * (1 + (0.28 * FB - 0.14) * sc)[:, None]
    for S, N, BK, UP, G in EYES:
        rel_e = p - S
        x, y = rel_e @ BK, rel_e @ UP
        r = np.hypot(x, y)
        near = np.abs(rel_e @ N) < 1.5
        lidz = F.smoothstep(1.9, 1.2, r) * near
        col = F.mix(col, DUSK * 2.0, lidz * 0.55)
        metal = metal * (1 - 0.5 * lidz)
        crease = F.smoothstep(1.0, 1.25, r) * F.smoothstep(2.4, 1.6, r) * F.smoothstep(0.2, 0.9, x) * near
        h = h - crease * 0.012 * (0.5 + 0.5 * np.sin(np.arctan2(y, x) * 16.0))
    bm = mouth_line(l)
    span = F.smoothstep(5.2, 4.3, np.abs(l)) * F.smoothstep(5.5, 7.0, a)
    line = F.smoothstep(0.1, 0.0, np.abs(b - bm)) * span
    lips = F.smoothstep(0.75, 0.15, np.abs(b - bm)) * span
    col = F.mix(F.mix(col, DUSK, line * 0.9), col * np.array([0.8, 0.84, 0.92]), lips * 0.5)
    rough = rough - 0.08 * lips
    h = h - line * 0.03
    return h, col, rough, np.zeros((len(p), 3)), metal


p = F.co(high)
nrm = F.normals(high)
RA = F.get_attr(high, 'RegA')
bad = np.nonzero(RA[:, :2].sum(1) < 0.9)[0]          # anything the refinement left without its region, asked again
if len(bad):
    d = np.stack([F.surface_distance(t, p[bad]) for t in trees], 1)
    e = np.exp(-(d - d.min(1, keepdims=True)) / 0.6)
    RA[bad, :2] = e / e.sum(1, keepdims=True)
total = np.maximum(RA[:, 0] + RA[:, 1], 1e-6)
HGT, COL, RGH, EMT, MTL = np.zeros(len(p)), np.zeros((len(p), 3)), np.zeros(len(p)), np.zeros((len(p), 3)), np.zeros(len(p))
for weight, paint in ((RA[:, 0], paint_head), (RA[:, 1], paint_body)):
    wgt = weight / total
    idx = np.nonzero(wgt > 2e-3)[0]
    if len(idx):
        h, c, r, g, m = paint(p[idx], nrm[idx])
        HGT[idx] += wgt[idx] * h
        COL[idx] += wgt[idx, None] * c
        RGH[idx] += wgt[idx] * r
        EMT[idx] += wgt[idx, None] * g
        MTL[idx] += wgt[idx] * m
F.push(high, HGT + (F.fbm(p * 6.0, 2) - 0.5) * 0.003)
F.set_attr(high, 'Col', COL)
F.set_attr(high, 'Rough', np.repeat(np.clip(RGH, 0.06, 1.0)[:, None], 3, 1))
F.set_attr(high, 'Metal', np.repeat(np.clip(MTL, 0.0, 1.0)[:, None], 3, 1))
F.set_attr(high, 'Emit', EMT)
SETMAPS = bake_sets(high, low, FREG, [s for _, s in SETS], 0.3, 8 if QUICK else 32, OPT['tmp'])
bpy.data.objects.remove(high)
low.data.materials.clear()
for (label, _), maps in zip(SETS, SETMAPS):
    low.data.materials.append(F.game_material('M_Boss_Havfrue_' + label, *maps[:3], emit=maps[3], emit_strength=3.0))
low.data.polygons.foreach_set('material_index', FREG.astype(np.int32))

# ------------------------------------------------------------------ the eyes: kind, and older than human time


def paint_eyes(q, nq):
    """Sea-glass irises deepening toward a wide dark pupil, under a wet lens, a little of her light in them; all eight turned
    toward the ship."""
    best, r, fwd = np.full(len(q), 1e9), np.zeros(len(q)), np.zeros(len(q))
    for C, G in EYE_GEOM:
        rel = q - C
        dist = np.linalg.norm(rel, axis=1)
        near = dist < best
        along = rel @ G
        best = np.where(near, dist, best)
        r = np.where(near, np.linalg.norm(rel - along[:, None] * G, axis=1), r)
        fwd = np.where(near, along, fwd)
    r = np.where(fwd > 0.0, r, 1.0)
    iris = F.smoothstep(0.56, 0.49, r)
    c = F.mix(np.tile(np.array([0.06, 0.3, 0.33]), (len(q), 1)), np.array([0.5, 0.66, 0.64]), F.smoothstep(0.22, 0.52, r))
    c = c * (0.72 + 0.5 * F.fbm(q * 18.0, 3))[:, None]
    c = F.mix(np.tile(np.array([0.012, 0.02, 0.03]), (len(q), 1)), c, iris)
    pupil = F.smoothstep(0.25, 0.21, r)
    c = F.mix(c, np.array([0.003, 0.006, 0.01]), pupil)
    return None, c, np.full(len(q), 0.04), np.outer(iris * (1 - pupil) * 0.3, GLOW)


EYE_GEOM, eye_objs = [], []
for k, (S, N, BK, UP, G) in enumerate(EYES):
    C = S - N * EYE_SINK
    EYE_GEOM.append((C, G))
    eye_objs.append(F.blob_in(f'eye{k}', Vector(C), (Vector(np.cross(UP, N)), Vector(UP), Vector(N)), EYE_R, 32))
eyes = F.join('eyes', eye_objs)
extra = [F.bake_part(eyes, 'M_Boss_Havfrue_Eye', paint_eyes, 512 if QUICK else 2048, 2, 0.02, OPT['tmp'], emit_strength=2.0)]

boss = F.join('SM_Boss_HavfrueModor', [low] + extra)
size = F.export_gltf(OPT['out'], 'SM_Boss_HavfrueModor', [boss])
print('FORGE gltf bytes', size, 'tris', sum(len(q.vertices) - 2 for q in boss.data.polygons))

# ------------------------------------------------------------------ present (redo alone with present.py)

import present

present.run('HavfrueModor', OPT)
F.done()

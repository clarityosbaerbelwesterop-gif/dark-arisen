"""Arena shots of a forged boss, from its GLB alone (so a render can be redone without rebuilding the boss).

  <python with bpy> present.py -- <Name> [--quick] [--out DIR] [--shots DIR]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy  # first: the bpy wheel provides mathutils

import forge as F

# stage, lights (name, kind, location, target, energy, colour, size), shots (file suffix, eye, target, lens), exposure
PRESETS = {
    'JawOfTheMire': dict(
        stage=dict(ground='mud', fog=0.004, hdri_strength=0.22, tint=(0.42, 0.5, 0.46)),
        lights=[('rim', 'SUN', (-30, 24, 14), (0, 0, 1), 4.0, (1.0, 0.8, 0.58), 2.0),
                ('fill', 'AREA', (12, -9, 5), (5, 0, 1), 350, (0.6, 0.75, 1.0), 9.0),
                ('eye', 'SPOT', (9.5, -5.5, 2.4), (5.4, -0.6, 1.5), 900, (1.0, 0.9, 0.75), 18)],
        shots=[('', (11.6, -5.2, 1.25), (5.2, 0.1, 1.15), 32), ('_Side', (1.5, -15.5, 3.2), (0.5, 0, 0.9), 35), ('_Head', (8.3, -2.6, 1.9), (5.9, -0.3, 1.25), 50)],
        exposure=0.0, file='Jaw_of_the_Mire'),
    'AshenWyrm': dict(
        stage=dict(ground='obsidian', fog=0.003, hdri_strength=0.0, tint=(0.5, 0.42, 0.36), relief=0.08),
        lights=[('vent', 'SPOT', (6, -2, 60), (7, 0, 2), 120000, (0.62, 0.72, 1.0), 20),
                ('rim', 'AREA', (-14, 16, 9), (2, 0, 3), 5000, (1.0, 0.55, 0.25), 14.0),
                ('face', 'AREA', (19, -9, 5), (12, -0.4, 5.5), 1800, (0.7, 0.8, 1.0), 6.0)],
        shots=[('', (23.0, -13.0, 2.2), (6.5, 0.0, 4.2), 30), ('_Head', (17.5, -4.6, 4.6), (12.0, -0.4, 5.6), 50), ('_Side', (0.0, -30.0, 6.0), (0.0, 0.0, 3.0), 28)],
        exposure=0.3, file='Ashen_Wyrm'),
    # the Inner Sanctum (jungle_warden.md 3): cracked polished stone, vine-hung pillars, shafts of gold through the broken roof
    'JungleWarden': dict(
        stage=dict(ground='rock', fog=0.02, hdri_strength=0.03, tint=(0.6, 0.62, 0.45), relief=0.06, columns=(9, 9.5, 0.7, 11.0)),
        lights=[('shaft', 'SPOT', (-5, 7, 22), (0.5, -0.5, 1.5), 90000, (1.0, 0.86, 0.55), 16),
                ('shaft2', 'SPOT', (6, -9, 24), (4, -4, 0), 40000, (1.0, 0.86, 0.55), 9),
                ('fill', 'AREA', (7, -4, 3), (0, 0, 2.5), 260, (0.55, 0.75, 0.7), 6.0),
                # the heart's light, from inside the hollow chest above and below the seed (a light inside it would be shut in)
                ('heart_hi', 'POINT', (0.1, 0.0, 3.26), (0, 0, 0), 14, (0.32, 1.0, 0.26)),
                ('heart_lo', 'POINT', (0.1, 0.0, 2.74), (0, 0, 0), 10, (0.32, 1.0, 0.26))],
        shots=[('', (6.8, -3.4, 1.5), (0.1, 0.1, 2.5), 32), ('_Mask', (2.7, -1.0, 4.35), (0.55, 0.0, 4.22), 50), ('_Back', (-6.0, 4.0, 2.6), (0, 0, 2.4), 35)],
        exposure=0.4, file='Jungle_Warden'),
    # the Caldera Rim (caldera_titan.md 3): cracked volcanic rock, the lava pit she rose from glowing behind her, ash in the air
    'CalderaTitan': dict(
        stage=dict(ground='ash', fog=0.0016, hdri_strength=0.04, tint=(0.62, 0.42, 0.34), relief=0.15, lava=(-17.0, 3.0, 11.0)),
        lights=[('pit', 'AREA', (-10, 3, 1.0), (0, 0, 9), 22000, (1.0, 0.32, 0.06), 16.0),
                ('key', 'AREA', (14, -16, 20), (0, 0, 9), 9000, (0.75, 0.8, 1.0), 10.0),
                ('sky', 'SUN', (30, -20, 30), (0, 0, 6), 0.5, (0.62, 0.68, 0.85), 3.0),
                ('fill', 'AREA', (18, -10, 6), (0, 0, 9), 2500, (1.0, 0.55, 0.3), 14.0)],
        shots=[('', (17.5, -9.0, 2.0), (0.8, -0.2, 8.0), 26), ('_Mask', (7.4, -3.0, 10.96), (2.21, -0.42, 13.16), 70), ('_Magma', (17.0, 19.0, 4.0), (1.3, 1.3, 9.6), 32)],
        exposure=0.0, file='Caldera_Titan'),
    # the Peak Nest (sturmkralle_sky_terror.md 3): a broken rock platform on the summit falling away into cloud on every side, her
    # nest of charred branches and bones behind her, a storm-dark sky (the storm at her wing tips and the lightning are the fight's)
    'Sturmkralle': dict(
        stage=dict(ground='basalt', fog=0.0022, hdri_strength=0.16, tint=(0.4, 0.46, 0.58), relief=0.2, peak=(8.0, -5.0, 22.0, 19.0, 40.0),
                   nest=(-10.5, 4.0, 5.5)),
        lights=[('key', 'AREA', (18, -20, 22), (0, 0, 6), 9000, (0.8, 0.86, 1.0), 10.0),
                ('rim', 'AREA', (-22, 14, 16), (0, 0, 7), 22000, (0.6, 0.72, 1.0), 12.0),
                ('rim2', 'AREA', (-18, -18, 12), (0, -3, 7), 12000, (0.7, 0.78, 1.0), 10.0),
                ('sky', 'SUN', (30, -10, 40), (0, 0, 6), 0.6, (0.55, 0.62, 0.8), 3.0),
                ('fill', 'AREA', (14, -4, 2), (0, 0, 4), 1500, (0.7, 0.75, 0.9), 8.0)],
        shots=[('', (22.0, -16.0, 2.6), (-0.6, -0.5, 6.0), 30), ('_Head', (4.6, -3.4, 7.0), (1.4, -0.1, 7.45), 55),
               ('_Talons', (4.2, -5.2, 0.7), (0.0, -1.0, 0.35), 45), ('_Wing', (12.0, 9.0, 5.0), (-0.8, 7.5, 7.5), 40)],
        exposure=0.1, file='Sturmkralle'),
    # the Deep Trench at night (havfrue_modor.md 3.2-3.3): the air dead still, the sea dark blue to almost black and lit from
    # below by her own light; she has risen some hundred metres off La Liberacion (the ship and its crew are the arena's)
    'HavfrueModor': dict(
        stage=dict(sea=dict(size=1600.0, swell=0.35, water=(0.05, 0.3, 0.34), density=0.014, depth=320.0), fog=0.004,
                   hdri_strength=0.02, tint=(0.35, 0.45, 0.6)),
        lights=[('moon', 'SUN', (-40, 60, 120), (0, 0, 0), 0.35, (0.62, 0.7, 0.9), 2.0),
                ('glow_under', 'AREA', (-26, -5, -36), (-20, -5, 0), 90000, (0.25, 1.0, 0.85), 50.0, {'hidden': True}),
                ('glow_deep', 'AREA', (-55, 4, -70), (-40, 0, 0), 220000, (0.25, 1.0, 0.85), 60.0, {'hidden': True}),
                ('rim', 'AREA', (-60, -40, 50), (0, 0, 22), 120000, (0.55, 0.7, 1.0), 25.0),
                ('fill', 'AREA', (70, -30, 15), (2, 0, 24), 25000, (0.4, 0.6, 0.8), 20.0)],
        shots=[('', (74.0, -70.0, 8.0), (-6.0, -3.0, 13.0), 32), ('_Face', (38.0, -22.0, 4.0), (15.5, -1.5, 13.5), 50),
               ('_Scars', (0.0, 50.0, 7.0), (-14.0, 0.0, 11.0), 40)],
        exposure=0.6, file='Havfrue_Modor'),
}


def place_lights(pre):
    """The preset's lights. A light given an eighth item {'hidden': True} lights the scene without being seen as itself, by the
    camera or through the sea's surface (her glow under the water is a glow, not a lamp)."""
    for args in pre['lights']:
        ob = F.light(*args[:7])
        if len(args) > 7 and args[7].get('hidden'):
            ob.visible_camera = False
            ob.visible_transmission = False


def run(name, opt, load=False):
    pre = PRESETS[name]
    if load:
        F.reset()
        base = os.path.join(opt['out'], 'SM_Boss_' + name)
        path = os.path.join(base, 'SM_Boss_' + name + '.gltf')
        bpy.ops.import_scene.gltf(filepath=path if os.path.exists(path) else base + '.glb')
    F.stage(**pre['stage'])
    place_lights(pre)
    quick = opt['quick']
    for suffix, eye, target, lens in pre['shots'][:1 if quick else None]:
        out = os.path.join(opt['shots'], pre['file'] + suffix + '.png')
        if opt.get('only') and suffix not in opt['only']:
            continue
        F.shoot(out, eye, target, lens, (960, 540) if quick else (1920, 1080), 24 if quick else 96, exposure=pre['exposure'])


if __name__ == '__main__':
    a = sys.argv[sys.argv.index('--') + 1:]
    opt = F.args()
    if '--only' in a:                            # re-shoot some of a preset's views: --only _Back,_Mask
        opt['only'] = a[a.index('--only') + 1].split(',')
    run(a[0], opt, load=True)
    F.done()

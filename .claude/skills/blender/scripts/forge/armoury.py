"""The armoury: builds, paints, writes and shows the game's weapons. Every module beside this one with RECIPES = {name: function} takes part.

  python armoury.py                                       # which weapons the game's kit knows, and which of them are forged
  python armoury.py Pistol --sheets <folder>              # writes Assets/Art/Weapons/SM_Art_Weapon_Pistol/ and a picture to judge it by
  python armoury.py Pistol --sheets <folder> --dry        # the picture only

A recipe returns a dict:
  parts    {name: marmor.Solid}, in the script frame of every weapon: millimetres in the script, x along it to the tip or muzzle, z towards the edge or the
           sights, the right side (a lock, a guard's outer branch) on -y
  looks    {part or material label: painter of hard.py}
  grip     (x, z) in mm: the middle of the fist, which becomes the game's origin (grip at 0, tip towards +z, edge or sights towards +x, right side on +y)
  moving   parts that turn or come off; density {part: factor}; size of the maps in px (2048); reach of the shadowed corners in metres (0.03)
  fine     parts too thin to be seen from three metres (wire, studs): the far levels leave them out
  close    views of hard.present() for the places a player looks at
"""
import importlib
import os
import re
import sys

import bpy                                                                      # noqa: F401  before mathutils
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import forge as F
import hard as H

TURN = np.array([[0, 0, 1], [0, -1, 0], [1, 0, 0]], float)                      # the script's x, y, z to the game's z, -y, x


def recipes():
    """{weapon: recipe} of every module here that has RECIPES; a weapon with two recipes is an error, not a matter of luck."""
    out = {}
    for f in sorted(os.listdir(HERE)):
        if f.endswith('.py') and re.search(r'^RECIPES = \{', open(os.path.join(HERE, f), encoding='utf-8').read(), re.M):
            new = importlib.import_module(f[:-3]).RECIPES
            if set(new) & set(out):
                raise SystemExit(f'armoury: {f} has a second recipe for {", ".join(sorted(set(new) & set(out)))}')
            out.update(new)
    return out


def known():
    """The weapons the native kit builds (Tools/o3de/Ops/ArtKitWeapons.cpp), which is what the design documents ask for."""
    src = os.path.join(HERE, *['..'] * 5, 'Tools', 'o3de', 'Ops', 'ArtKitWeapons.cpp')
    return sorted(set(re.findall(r'SM_Art_Weapon_([A-Za-z0-9]+)', open(src).read())))


def listing():
    r = recipes()
    for n in sorted(set(known()) | set(r)):
        there = os.path.isfile(os.path.join(F.ASSETS, 'Art', 'Weapons', 'SM_Art_Weapon_' + n, 'SM_Art_Weapon_' + n + '.gltf'))
        print(f'{n:18s} {"recipe" if n in r else "NO RECIPE":10s} {"written" if there else "NOT WRITTEN"}' + ('' if n in known() else '   (not in the native kit)'))
    print(f'{len([n for n in known() if n in r])} of {len(known())} weapons of the native kit have a recipe')


def make(name, sheets=None, dry=False, out=None, samples=32, size=None):
    r = recipes()
    if name not in r:
        raise SystemExit(f'armoury: no recipe for {name}; have {", ".join(sorted(r))}')
    F.reset()
    q = r[name]()
    parts = H.visible(q['parts'], q.get('moving', ()))
    T = H.Atlas('SM_Art_Weapon_' + name, parts, size=size or q.get('size', 2048), density=q.get('density'))
    T.occlude(q.get('reach', 0.03)).edges().paint(q['looks'], q.get('grime', 1.0))
    folder = out or (os.path.join(sheets, 'dry') if dry else os.path.join(F.ASSETS, 'Art', 'Weapons'))
    x, z = q['grip']
    T.write(folder, (TURN, (-z / 1000, 0, -x / 1000)), fine=q.get('fine', ()))
    if sheets:
        os.makedirs(sheets, exist_ok=True)
        obs = {'': T.object()} | {str(k): T.object(k) for k in range(len(T.levels))}
        n = [len(t[3]) for t in T.levels]
        rows = [[dict(turn='right', of='0', label=f'{name}, rechts, {n[0]} Dreiecke, {T.mm:.2f} mm je Texel')], [dict(turn='left', of='0', label='links'), dict(turn='above', of='0', label='oben')]]
        rows += [[c | {'of': '0'}] for c in q.get('close', [])]
        rows += [[dict(turn='right', of=str(k), label=f'Stufe {k}: {n[k]}') for k in range(1, len(n))]]
        rows += [[dict(turn='quarter', of=str(k), far=d, tall=0.42, label=f'{d} m, Stufe {k}') for k, d in ((0, 0.8), (1, 2.5), (2, 6), (3, 14)) if k < len(n)]]
        H.present(obs, os.path.join(sheets, name + '.jpg'), rows, samples=samples)
    return T


if __name__ == '__main__':
    import argparse
    a = argparse.ArgumentParser()
    a.add_argument('names', nargs='*')
    a.add_argument('--sheets')
    a.add_argument('--dry', action='store_true')
    a.add_argument('--out')
    a.add_argument('--samples', type=int, default=32)
    a.add_argument('--size', type=int)
    o = a.parse_args(sys.argv[1:])
    if not o.names:
        listing()
    for n_ in o.names:
        make(n_, o.sheets, o.dry, o.out, o.samples, o.size)
    F.done()

---
name: blender
description: "Render and inspect Dark Arisen in Blender: levels, the open world, models, characters with a pose, motion clips. Visual evidence for every milestone, checked against the design documents."
argument-hint: "[what to render or inspect, e.g. 'Rexa cathedral district from the harbour' | 'asset sheet tree_a tree_b']"
user-invocable: true
allowed-tools: Read, Glob, Grep, Write, Bash
---

# Blender for the studio

Blender is the studio's eye. Any CCGS skill or agent that changes how the game looks or moves renders the result here
and compares it with the governing design document before it reports. The C++ ArtKit writes the base of the world, the
settlements, the cast and the props byte-identically (`materialize --check`), and outside material enters only through
the CC0 import pipeline (`import-glb`).

**What must look triple-A is forged instead (owner's decision, 2026-11-11: "look at Elden Ring ... make them in
Blender", and the whole game after them).** The forge scripts in section 6 build bosses, buildings, people and weapons;
their glTF files are committed under `Assets/Art/` (`Creatures`, `Buildings`, `Characters`, `Weapons`) and supersede the ArtKit's piece
by piece. Nothing is edited by hand: everything is rebuilt by running its script, which is written from its design document.
**Hard things (weapons, fittings, hardware) are modelled in Marmor (owner's request, 2026-12-24), section 7;** Blender
paints, bakes and shows them.

The scripts below are development tooling for the assistant. They live outside `Source/` and `Tools/`
(`Docs/NATIVE_CPP_POLICY.md`), the build never uses them, and a render is evidence of the look, never runtime proof
(the GameLauncher on a GPU host is).

## 1. Setup (idempotent)

1. Blender: `blender --version` (the container's apt package, 4.0+). If missing: `apt-get install -y blender`, or a
   Python venv with the `bpy` wheel (`python3 -m venv <scratch>/bpyenv && <scratch>/bpyenv/bin/pip install bpy==4.2.0`)
   and run the scripts with `<scratch>/bpyenv/bin/python <script> -- <args>`. The forge (section 6) also needs
   `scipy`, `scikit-image`, `pillow` and `numba` in the same environment.
2. The ops tool: `cmake -S Tools/o3de -B build/ops -DCMAKE_BUILD_TYPE=Release && cmake --build build/ops`.
3. Content the renders read (git-ignored or fetched, never hand-made):
   - `build/ops/DarkArisenO3DE fetch-art`: the CC0 scans and the HDRI sky pinned in `ContentSource/ThirdParty/PolyHaven/Scanned.lock`;
   - `build/ops/DarkArisenO3DE decimate-art`: game-ready scans;
   - `build/ops/DarkArisenO3DE materialize`: levels, models, materials;
   - `build/ops/DarkArisenO3DE world-build`: the open world's tiles, plantings and settlements (`Assets/World`, ~360 MB, about a minute).

## 2. Commands

All positions are in the O3DE frame: metres, X east, Y north, Z up.

| What | Command |
|---|---|
| A shot (level, world or items) | `blender -b --factory-startup -P .claude/skills/blender/scripts/preview.py -- <shot.json> <out.png>` |
| A row of scanned assets | `blender -b --factory-startup -P .claude/skills/blender/scripts/assets_sheet.py -- <out.png> <id> [<id> ...]` |
| A motion clip as a contact sheet | `blender -b --factory-startup -P .claude/skills/blender/scripts/bvh_sheet.py -- <clip.bvh> <out.png> <t0> <t1> <count> [cols]` |

Write shot files and renders to the scratchpad; copy only the images worth keeping to `Docs/Images/<Area>/`.

### Shot file

```json
{
  "level": "L_RexaHarbor",
  "world": {"tiles": 5000, "plants": 900, "small": 200, "grass": 40, "coarse_biome": "tropical"},
  "items": [{"gltf": "Assets/Art/Characters/SK_Art_jake.gltf", "at": [x, y, z], "yaw": 90, "motion": "Assets/...gltf", "frame": 12, "scale": 1}],
  "hide": ["Jake"],
  "eye": [x, y, z], "target": [x, y, z], "hfov": 70,
  "jake": [x, y, z], "look": [x, y, z], "pitch": -10, "arm": 3.5,
  "sun": [azimuth, elevation], "sun_energy": 4.0,
  "hdri": "kloofendal_48d_partly_cloudy_puresky_4k.hdr", "hdri_strength": 0.8, "hdri_rot": 30,
  "sea": true, "wave": 0.4, "fog": 3e-05, "fog_extent": 40000, "fog_color": [0.8, 0.86, 0.92, 1],
  "engine": "CYCLES", "samples": 48, "res": [2560, 1440], "look_cm": "AgX - Punchy"
}
```

- `level` loads a materialised prefab. `world` streams the open world around the camera instead; its numbers are
  radii in metres per layer.
- Use either `eye`/`target` or the third-person rig (`jake`, `look`, `pitch`, `arm`).
- `items` places extra models, posed with a motion clip if one is given.
- For the open world, take each element's position and height from `Assets/World/WorldTiles.json`: tile structures
  are `[structure index, x cm, y cm, z cm, yaw]`, and `structures[i].model.hint` names the model.

## 3. Verdict

Every Blender check ends in exactly one verdict, with the image path and the design source:

| Verdict | Meaning | Rank |
|---|---|---|
| `DEPARTS` | The render ran and differs from the design document. List each difference. | highest: known problems first |
| `NOT ASSESSED — <reason>` | The render did not run or shows nothing usable. Give the reason: no Blender, scans not fetched, not materialised, world not built, crash, black or empty frame. | outranks a match |
| `MATCHES` | The render ran, the subject is in frame and lit, and it follows the named document. | lowest |

A check that could not render never reports `MATCHES`. If the log has no `WROTE <path>` line, or the image is
missing, the verdict is `NOT ASSESSED`.

## 4. Before a render is shown to anyone

- **Camera:** the eye is above the ground and outside buildings. Take ground heights from the tile data, or start
  30 m up and come down.
- **Light:** daylight checks use a sun elevation of 25° or more and a sun that lights the subject's front. A black
  frame or a black subject means the camera or the light is wrong; it is not the art.
- **Design document:** name the document and section the subject is built from, and list what in the frame departs
  from it.
- **Bar:** the owner's bar is AAA (RDR2, Elden Ring). Report what falls short plainly; never call a render finished
  because it rendered.
- **Long jobs:** run renders over about a minute in the background. If a world shot crashes Blender, shrink the
  `world` radii.

## 5. Use per milestone

| Milestone | Studio skill / agents | Blender check |
|---|---|---|
| M2 regions | `/team-level`; level-designer, art-director, world-builder | Aerial and street-level shots of every settlement and site, against its `docs/design/region_*.md` |
| M3 characters and creatures | technical-artist, art-director | Turntables of each actor and boss with skin, hair and cloth, against `docs/characters/` and `docs/design/bosses/` |
| M4 gameplay | `/team-combat`; gameplay-programmer, technical-artist | Posed stills and motion sheets of traversal and combat clips (climb, vault, roll, parry) |
| M5 main quests | `/team-narrative`; level-designer | Set-piece layouts of mission places in the world |
| M6 side quests, living world | `/team-narrative`, `/team-level` | NPCs posed at their schedule anchors in the settlements |
| M7 cutscenes and map | technical-artist, art-director | Stills of each cutscene's camera (static hold, slow push, anchored wide), against `cutscene catalog.md` |
| M8 audio | `/team-audio` | Acoustic spaces (cathedral, caves, docks) framed for reference |
| M9 voice and lip sync | technical-artist | Face shapes and visemes as a sheet |
| M10 polish | `/team-polish`; performance-analyst, technical-artist | A before-and-after pair for every polish change |

## 6. The boss forge

`scripts/forge/forge.py` is the library; one script per boss beside it, written from `docs/design/bosses/<boss>.md`.

| Step | What happens |
|---|---|
| Block-out | Closed forms (lofts, tubes, ellipsoids) placed from the document's anatomy |
| Fuse | One voxel remesh into a single organic skin, relaxed |
| Sculpt | Subdivided, then displaced in numpy: scales, plates, cracks, folds (the high-poly, 1-3 M faces) |
| Paint | Colour and roughness as point attributes on the high-poly, from the same masks |
| Retopo | The fused skin decimated to the game mesh (60-90 k triangles), unwrapped |
| Bake | Normal, ambient occlusion, colour and roughness from the high-poly to the game mesh (4K) |
| Export | `Engine/O3DE/DarkArisen/Assets/Art/Creatures/SM_Boss_<Name>/SM_Boss_<Name>.gltf` with its `.bin` and JPEG maps (not a `.glb`: the repository sends `*.glb` to Git LFS, which this environment cannot reach) |
| Present | Arena shots of the game mesh into `Docs/Images/Creatures/` |

Run a boss: `<python with bpy> .claude/skills/blender/scripts/forge/<boss>.py -- [--quick] [--out DIR] [--shots DIR]`.

- Use the `bpy` wheel (setup step 1): the distribution's Blender package is built without OpenImageDenoise. With it the
  render still runs, prints `NOT DENOISED` and raises the samples; do not present such a render as final.
- `--quick` is a coarse pass to check forms and lighting (about two minutes). A quick render is never the evidence.
- The verdict vocabulary of section 4 applies. What a still cannot show (rig, motion, fight effects) is NOT ASSESSED.
- **Buildings:** `kit.py` forges the pieces of `production/levels/rexa-city/layout.md` 4 on the ArtKit's footprints
  (`-- --variant 0..5`) into `Assets/Art/Buildings/`.
- **People:** `human.py` (MakeHuman's CC0 body, targets, proxies, poses), `skin.py` (per-texel skin and eyes),
  `figure.py` (Blender look and the skinned actor glTF with the game's 163 joints and 34 face morphs), `jit.py` (numba
  kernels). `sources.py` fetches every outside CC0 pack by URL and SHA-256 into `FORGE_CACHE`; a pack that is missing
  or altered stops the run, it is never skipped.
- The forge output is not byte-identical across Blender versions, so the glTF is committed and `materialize --check`
  does not cover it. Rebuild a boss only on purpose, and say which Blender built it in the commit.

## 7. Hard things: Marmor

[Marmor](https://github.com/AndreaDev3D/Marmor) is a free, headless solid modeller: closed solids, exact cuts, bevels and fillets, and a strict
check that names the spot where a part is not watertight. It takes the parts Blender's modifiers do badly (locks, guards,
bevelled plates, screws). It does not do cloth, skin, hair or anatomy; those stay with the forge.

- **Get it** (once, outside the repository; node 18 or newer): `npm pack marmor-3d@0.6.0 && tar -xzf marmor-3d-0.6.0.tgz`, then
  `export MARMOR=<dir>/package/bin/marmor.mjs`. SHA-256 of the archive:
  `be2230a276122532c81ec84ec74575c182933ceefed2e5befa9fcbf52d1bd67a`. The bridge refuses any other version and runs it without a network.
- **Licence:** GPL-3.0-or-later. It is a tool like Blender: nothing of it is stored here or shipped, and what it writes from our scripts is
  our geometry. Its built-in decals, block font and smart materials are not used, so nothing of its own enters an asset.
- **Python side** (also needs `xatlas` and `meshoptimizer` in the environment of section 1):

| Module | Does |
|---|---|
| `marmor.py` | Runs a Marmor script, takes numpy forms into it (`Solids.skin`, `.mesh`), returns `{part: Solid}` in metres; stops on any part that is not watertight |
| `pieces.py` | What everything is put together from: changing sections along a bent line, grips and shafts, wire, straps and cord wound round them, bars, shells, turned parts, screws, lines to engrave |
| `arms.py`, `blades.py`, … | The recipes, one module per family: every module with `RECIPES = {name: function}` takes part |
| `hard.py` | What nobody can see is cut away, one atlas, shadow and wear read from the geometry, painted steel, brass, wood, leather; levels of detail; the glTF; the inspection sheet |
| `armoury.py` | The driver: `armoury.py` lists every weapon of the kit with and without a recipe; `armoury.py <Name> --sheets <dir>` writes `Assets/Art/Weapons/SM_Art_Weapon_<Name>/` and a picture to judge it by |

- **Frame of a weapon:** the grip at the origin, tip or muzzle along +Z, edge or sights towards +X, right side on +Y, metres.
- **Levels of detail** are the nodes `<name>_lod1` … `_lod5`; O3DE 2605.0 sorts by that ending
  (`Gems/SceneProcessing/Registry/SoftNameSettings.setreg`) and takes the next one each time the share of the screen halves. A level may stray from
  the form by about a pixel at that size; the coarse ones have a small atlas of their own.
- A forged weapon supersedes the kit's of the same name as soon as its file lies in the tree (`Materializer.cpp`, `Forged`);
  `DarkArisenConversionTests` checks its frame, maps and levels.

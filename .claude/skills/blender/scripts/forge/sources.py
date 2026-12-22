"""The forge's free source material: every pack the scripts read that is too large for the repository.

Each entry names where it comes from, its licence and the SHA-256 of the exact file, so a build can be repeated years later and a changed
or tampered file is refused, never used. Packs land unpacked in the cache (FORGE_CACHE, default ~/.cache/dark-arisen-forge).
Only CC0 1.0 (public domain) material is listed here; what the game ships from it is recorded in ContentSource/ThirdParty/README.md.

    python sources.py            list the packs and whether they are cached
    python sources.py fetch      fetch and verify all of them
"""
import hashlib
import json
import os
import shutil
import sys
import urllib.request
import zipfile

CACHE = os.environ.get('FORGE_CACHE') or os.path.expanduser('~/.cache/dark-arisen-forge')
MHC = 'https://files.makehumancommunity.org/asset_packs/{0}/{0}_cc0.zip'
AGENT = {'User-Agent': 'forge-sources/1.0'}

# name: (url or pypi:package==version, sha256, licence, folder inside the archive that is the pack's root)
PACKS = {
    'makehuman_system_assets': (MHC.format('makehuman_system_assets'), 'b542127a8e25547c7c29c19f2d1d2adb9a664c80396ecd694095dbc8028a0107', 'CC0-1.0', ''),
    'mpfb2_targets': ('pypi:anny==0.6.2', 'bad70bdc2be0dfa9880d60129c3a1339678f08f493184f637dc2825c3e27b8d2', 'CC0-1.0 (the package\'s MPFB2/MakeHuman data)',
                      'anny/data/mpfb2/targets'),
    'eyebrows01': (MHC.format('eyebrows01'), '5425891dce613bef85c7117f7843cd49d57d1fb28127e76d77d2a2eaccb4fe78', 'CC0-1.0', ''),
    'eyelashes01': (MHC.format('eyelashes01'), 'b7b5eb97cfb930d93e8c067885801443bcab2dcbbe6c2c2cfff7ad87992077e8', 'CC0-1.0', ''),
    'skins01': (MHC.format('skins01'), '7495ab99287053bd19ff1636114e64b608994d9f7437fea6cc75ea387f96dba9', 'CC0-1.0', ''),
    'skins02': (MHC.format('skins02'), '1613f1ef3afca53094511d26620ed7cf1d2dedc29ed3d384d60bdebe250698ae', 'CC0-1.0', ''),
    'shoes01': (MHC.format('shoes01'), 'ded3f70428505eabbf1f6d7b5f61196a7366ef20757103d276ad0ed336c35ada', 'CC0-1.0', ''),
    'hair01': (MHC.format('hair01'), '49445d69848a313ec41a9970f6a0fe4bcf925c9f1c6ef40a76f119c2e07940c9', 'CC0-1.0', ''),
}


def _url(where):
    if not where.startswith('pypi:'):
        return where
    pkg, ver = where[5:].split('==')
    meta = json.load(urllib.request.urlopen(urllib.request.Request(f'https://pypi.org/pypi/{pkg}/{ver}/json', headers=AGENT), timeout=60))
    want = [p for n, p in PACKS.items() if p[0] == where][0][1]
    for f in meta['urls']:
        if f['digests']['sha256'] == want:
            return f['url']
    raise SystemExit(f'sources: {where} offers no file with the recorded hash {want}')


def _hash(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def ensure(name):
    """The folder of a pack, fetched, verified and unpacked on first use. Refuses a file whose hash is not the recorded one."""
    where, want, _, inner = PACKS[name]
    here = os.path.join(CACHE, name)
    done = os.path.join(here, '.verified')
    if not (os.path.exists(done) and open(done).read().strip() == want):
        os.makedirs(CACHE, exist_ok=True)
        z = os.path.join(CACHE, name + '.zip')
        if not os.path.exists(z):
            url = _url(where)
            print('FORGE fetching', name, 'from', url, flush=True)
            with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=900) as r, open(z + '.part', 'wb') as f:
                shutil.copyfileobj(r, f)
            os.replace(z + '.part', z)
        got = _hash(z)
        if got != want:
            raise SystemExit(f'sources: {name} has hash {got}, recorded is {want}; not used')
        shutil.rmtree(here, ignore_errors=True)
        with zipfile.ZipFile(z) as f:
            for m in f.namelist():                      # an archive may not write outside its folder
                if m.startswith('/') or '..' in m.split('/'):
                    raise SystemExit(f'sources: {name} holds an unsafe path {m}')
            f.extractall(here)
        with open(done, 'w') as f:
            f.write(want)
    return os.path.join(here, inner) if inner else here


if __name__ == '__main__':
    for n, (w, h, lic, _) in PACKS.items():
        if 'fetch' in sys.argv[1:]:
            ensure(n)
        ok = os.path.exists(os.path.join(CACHE, n, '.verified'))
        print(f'{n:26} {lic:12.60} {"cached" if ok else "NOT CACHED"}  {w}')

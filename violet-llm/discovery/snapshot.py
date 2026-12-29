"""Restore a verified, private snapshot without touching existing experiments."""
import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

VERSION = 'v0.1.0'
REPO = 'project-violet/violet-dev'
MANIFEST = 'c89e2ff59923ec1ee45829b359a00f49420f165400c62d798e750958c6a3252c'
HERE = Path(__file__).resolve().parent
DEFAULT = HERE.parent/'outputs/discovery/snapshots'/VERSION


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def check(path, info):
    if path.stat().st_size != info['bytes'] or digest(path) != info['sha256']:
        raise ValueError(f'Integrity check failed for {path.name}')


def extract(archive, info, root):
    check(archive, info)
    expected = info['files']
    with ZipFile(archive) as z:
        if sorted(z.namelist()) != sorted(expected):
            raise ValueError(f'Unexpected file list in {archive.name}')
        for name, spec in expected.items():
            parts = PurePosixPath(name).parts
            if not parts or '..' in parts or '\\' in name or ':' in name or name.startswith('/'):
                raise ValueError(f'Invalid member path {name}')
            if z.getinfo(name).file_size != spec['bytes']:
                raise ValueError(f'Invalid byte count for {name}')
            dest = root.joinpath(*parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(name) as src, dest.open('xb') as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
            check(dest, spec)


def restore(dest, assets=None, catalog_only=False):
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f'Choose an unused --dest. Already exists: {dest}')
    dest.parent.mkdir(exist_ok=True, parents=True)
    names = ['catalog.zip']
    if not catalog_only:
        names.extend(['works.zip', 'by-work.zip', 'review.zip'])
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        tmp = Path(tmp)
        ready = tmp/'verified'
        if assets is None:
            assets = tmp/'downloads'
            cmd = ['gh','release','download',VERSION,'-R',REPO,'--dir',str(assets)]
            for name in ['manifest.json', *names]:
                cmd.extend(['--pattern',name])
            subprocess.run(cmd,check=True)
        meta = assets/'manifest.json'
        if digest(meta) != MANIFEST:
            raise ValueError('Snapshot manifest differs from pinned release')
        manifest = json.loads(meta.read_text())
        if (manifest['repository'],manifest['version']) != (REPO,VERSION):
            raise ValueError('Wrong release')
        for name in names:
            extract(assets/name,manifest['assets'][name],ready)
            print('Verified',name,flush=True)
        shutil.copyfile(meta, ready/'manifest.json')
        ready.rename(dest)
    print(dest/'lex-works-all/index.html')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dest',type=Path,default=DEFAULT)
    parser.add_argument('--assets',type=Path,help='Read local release assets instead of calling gh')
    parser.add_argument('--catalog-only',action='store_true',help='Both search pages, dictionaries and statistics')
    args = parser.parse_args()
    restore(args.dest,args.assets,args.catalog_only)

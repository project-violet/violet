"""Build a new OCR snapshot from an append-only FSCM. Never edit the source snapshot."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import struct
import sys
from tempfile import TemporaryDirectory

import numpy as np

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / 'discovery'))
if not (BASE / 'discovery/lex_works.py').exists():
    sys.path.insert(0, str(BASE / '.runtime/ocr-tooling/violet-llm/discovery'))
import lex_works as lex
from snapshot import digest

HEADER = struct.Struct('<8sIIQQ')
RECORD = np.dtype([('id','<u4'),('page','<u4'),('off','<u8'),('size','<u4'),
                   ('raw','<u8'),('raw_size','<u4'),('rest','V20')])


def stream(source, n):
    while n:
        b = source.read(min(n, 8 << 20))
        if not b:
            raise ValueError('Truncated FSCM')
        n -= len(b)
        yield b


def extract(source, old_lines, old_sha, out):
    """Reconstruct and verify the original header, records and text, then rebase new offsets."""
    with source.open('rb') as f:
        header = f.read(HEADER.size)
        magic, version, flags, lines, size = HEADER.unpack(header)
        if (magic, version, flags) != (b'FSCMMSG1', 1, 0) or not 0 < old_lines <= lines:
            raise ValueError('Expected a compatible FSCM with original works first')
        if HEADER.size + lines * RECORD.itemsize + size != source.stat().st_size:
            raise ValueError('Incorrect FSCM length')
        if lines == old_lines:
            if digest(source) != old_sha:
                raise ValueError('Source changed without appended rows')
            return None
        f.seek(HEADER.size + old_lines * RECORD.itemsize)
        offset = int(np.frombuffer(f.read(RECORD.itemsize), RECORD)['off'][0])
        if offset >= size:
            raise ValueError('Invalid appended text offset')
        f.seek(HEADER.size)
        prior = hashlib.sha256(HEADER.pack(magic, version, flags, old_lines, offset))
        full = hashlib.sha256(header)
        for b in stream(f, old_lines * RECORD.itemsize):
            prior.update(b)
            full.update(b)
        with out.open('xb') as dst:
            dst.write(HEADER.pack(magic, version, flags, lines-old_lines, size-offset))
            remaining = lines - old_lines
            position = offset
            while remaining:
                count = min(remaining, 100000)
                buf = f.read(count * RECORD.itemsize)
                full.update(buf)
                rows = np.frombuffer(buf, RECORD).copy()
                end = rows['off'] + rows['size']
                if (rows['raw_size'].any() or rows['raw'].any() or not rows['size'].all()
                        or rows['off'][0] != position or not np.array_equal(end[:-1], rows['off'][1:])
                        or np.any(end < rows['off']) or end[-1] > size):
                    raise ValueError('New records require a full scan')
                position = int(end[-1])
                rows['off'] -= offset
                dst.write(rows.tobytes())
                remaining -= count
            if position != size:
                raise ValueError('Unexpected end of text')
            for b in stream(f, offset):
                prior.update(b)
                full.update(b)
            if prior.hexdigest() != old_sha:
                raise ValueError('Existing OCR changed. Refusing an incremental update.')
            for b in stream(f, size-offset):
                dst.write(b)
                full.update(b)
        return full.hexdigest(), lines


def combine(db, folder):
    """Reuse the existing evidence alongside new matches for the regular snapshot exporter."""
    pairfile = folder / 'pairs.bin'
    additions = {work: (lines, len(rows)) for work, lines, rows in lex.blocks(pairfile)}
    previous = db.execute('SELECT id, lines, tags FROM work ORDER BY id')
    evidence = iter(db.execute('SELECT work,tag,first_form,hits,pages,first_page,1-added '
                               'FROM assignment ORDER BY work,tag'))
    with pairfile.open('ab') as f:
        for work, lines, n in previous:
            if work in additions:
                raise ValueError(f'Existing work in appended data: {work}')
            f.write(lex.HEADER.pack(work, lines, n))
            for _ in range(n):
                i, *row = next(evidence)
                if i != work:
                    raise ValueError('Unexpected work ordering')
                f.write(lex.PAIR.pack(*row))
        if next(evidence, None) is not None:
            raise ValueError('Unconsumed evidence')
    file = folder / 'counts.tsv'
    old = np.array(db.execute('SELECT works,hits,repeated_works FROM form ORDER BY id').fetchall())
    new = np.loadtxt(file, dtype=np.int64, ndmin=2)
    if old.shape != new.shape:
        raise ValueError('Vocabulary changed')
    np.savetxt(file, old+new, fmt='%d', delimiter='\t')
    return dict(works=len(additions), lines=sum(a for a,b in additions.values()),
                tagged=sum(b > 0 for a,b in additions.values()), pairs=sum(b for a,b in additions.values()))


def update(previous, source, dest):
    previous, source, dest = map(Path, (previous, source, dest))
    before = previous/'lex-works-all'
    old = json.loads((before/'summary.json').read_text())
    target = dest/'lex-works-all'
    if target.exists():
        raise FileExistsError(target)
    dest.mkdir(parents=True, exist_ok=True)
    dictionaries = [previous/d/'lexicon.sqlite' for d in ('lex-dictionary','lex-100k')]
    for k,p in zip(('old','new','scanner'), [*dictionaries,lex.HERE/'lex_work_scan.rs']):
        if digest(p) != old['scan'][k]:
            raise ValueError(f'Changed {k}, cannot reuse matches')
    with TemporaryDirectory(dir=dest) as tmp:
        root = Path(tmp)
        delta, folder, ready = root/'delta.fscm', root/'scan', root/'ready'
        result = extract(source, old['lines'], old['scan']['source'], delta)
        if result is None:
            print('Already current')
            return False
        sha, lines = result
        lex.scan(folder, delta, *dictionaries)
        with closing(lex.readonly(before/'works.sqlite')) as db:
            changes = combine(db, folder)
        print('New matches:', changes, flush=True)
        scan_file = folder/'scan.json'
        meta = json.loads(scan_file.read_text())
        meta.update(delta=meta['source'], source=sha, previous=old['scan']['source'])
        scan_file.write_text(json.dumps(meta))
        checks = dict(verified_prefix=True, appended=changes)
        summary = lex.export(folder,ready,checks,previous)
        if summary['lines'] != lines or any(summary[k] != old[k]+changes[k] for k in ('works','lines','pairs')):
            raise ValueError('Mismatch in incremental totals')
        if summary['matched_works'] != old['matched_works'] + changes['tagged']:
            raise ValueError('Unexpected tagged work count')
        lex.catalog(folder, ready)
        for p in dictionaries:
            path = dest/p.parent.name/p.name
            path.parent.mkdir(exist_ok=True)
            if path.exists() and digest(path) != digest(p):
                raise ValueError('Output dictionary mismatch')
            if not path.exists():
                shutil.copyfile(p,path)
        ready.rename(target)
    return True


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('previous', type=Path)
    parser.add_argument('source', type=Path)
    parser.add_argument('dest', type=Path)
    args = parser.parse_args()
    update(args.previous, args.source, args.dest)

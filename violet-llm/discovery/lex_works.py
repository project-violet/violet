"""Assign the expanded dictionary to all works. Pure OCR substring matches, no model."""
from contextlib import closing
from pathlib import Path
import json
import csv
import sqlite3
import tempfile
from statistics import median
import struct
import subprocess
import time

from snapshot import DEFAULT, HERE, digest


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'))


def readonly(path):
    return sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)


BASE = DEFAULT / 'lex-dictionary/lexicon.sqlite'
LEX = DEFAULT / 'lex-100k/lexicon.sqlite'
HEADER = struct.Struct('<III')
PAIR = struct.Struct('<HHIIIB')


def vocabulary(path):
    with closing(readonly(path)) as db:
        return dict(db.execute('select word,tag from lookup order by word'))


def terms(old, new):
    if old.items() - new.items():
        raise ValueError('Baseline lookup changed. Re-evaluate the two dictionaries separately.')
    tags = sorted(set(new.values()))
    if len(tags) > 32768 or len(new) > 65536:
        raise ValueError('Dictionary exceeds packed ids')
    ids = {tag: i for i, tag in enumerate(tags)}
    return ''.join(f'{w}\t{ids[t]}\t{int(w in old)}\n' for w, t in new.items())


def scan(folder, source, old=BASE, new=LEX):
    start = time.monotonic()
    folder.mkdir(exist_ok=False)
    words = terms(vocabulary(old), vocabulary(new))
    (folder/'words.tsv').write_text(words)
    binary = folder/'scan'
    subprocess.run(['rustc','--edition','2021','-O',HERE/'lex_work_scan.rs','-o',binary], check=True)
    with (folder/'pairs.bin').open('wb') as out:
        subprocess.run([binary, source, folder/'words.tsv', folder/'counts.tsv'], stdout=out, check=True)
    meta = dict(seconds=round(time.monotonic()-start,2), source=digest(source),
                old=digest(old), new=digest(new), scanner=digest(HERE/'lex_work_scan.rs'))
    (folder/'scan.json').write_text(compact(meta))
    print(meta, flush=True)


def blocks(path):
    """Use the small directory of offsets to insert sorted work IDs into SQLite."""
    offsets = {}
    with path.open('rb') as f:
        while (header := f.read(HEADER.size)):
            work, lines, count = HEADER.unpack(header)
            if work in offsets or not lines:
                raise ValueError(f'Duplicate or empty record block {work}')
            offsets[work] = f.tell(), lines, count
            f.seek(count * PAIR.size, 1)
        if f.tell() != path.stat().st_size:
            raise ValueError('Incomplete scan')
        for work in sorted(offsets):
            offset, lines, count = offsets[work]
            f.seek(offset)
            yield work, lines, list(PAIR.iter_unpack(f.read(count * PAIR.size)))


def verify(folder, snapshot):
    """Validate the frozen release without any earlier experiment DB or OCR samples."""
    base = snapshot/'lex-dictionary/lexicon.sqlite'
    lex = snapshot/'lex-100k/lexicon.sqlite'
    reference = snapshot/'lex-works-all'
    old, new = vocabulary(base), vocabulary(lex)
    expected = json.loads((reference/'summary.json').read_text())
    meta = json.loads((folder/'scan.json').read_text())
    if (meta['old'], meta['new'], meta['scanner']) != (digest(base),digest(lex),digest(HERE/'lex_work_scan.rs')):
        raise ValueError('Stale scan inputs')
    if any(meta[k] != expected['scan'][k] for k in ('old','new','source')):
        raise ValueError('The dictionaries or OCR source differ from the pinned snapshot')
    if terms(old,new) != (folder/'words.tsv').read_text():
        raise ValueError('Form order changed')
    counts = [tuple(map(int, s.split())) for s in (folder/'counts.tsv').read_text().splitlines()]
    if len(counts) != len(new):
        raise ValueError('Missing form totals')
    hist = dict(zip(new, counts))
    with closing(readonly(lex)) as db:
        checked = 0
        for word, works, hits, repeated in db.execute('select word,works,hits,repeated_works from occurrence'):
            if hist[word] != (works,hits,repeated):
                raise ValueError('Occurrence statistics changed')
            checked += 1
    with closing(readonly(reference/'works.sqlite')) as db:
        works = db.execute('select id,lines,tags,added from work order by id')
        assignments = db.execute('select work,tag,first_form,hits,pages,first_page,1-added '
                                 'from assignment order by work,tag')
        forms = list(db.execute('select word,works,hits,repeated_works from form order by id'))
        tags = [t for t, in db.execute('select name from tag order by id')]
        if tags != sorted(set(new.values())) or forms != [(w,*hist[w]) for w in new]:
            raise ValueError('Tag or form table changed')
        n = pairs = lines = 0
        for work, size, rows in blocks(folder/'pairs.bin'):
            if next(works,None) != (work,size,len(rows),sum(1-r[-1] for r in rows)):
                raise ValueError(f'Work summary mismatch for {work}')
            for row in rows:
                if next(assignments,None) != (work,*row):
                    raise ValueError(f'Assignment mismatch for {work}')
            n += 1
            pairs += len(rows)
            lines += size
        if next(works,None) or next(assignments,None):
            raise ValueError('Incomplete result set')
        if (n,pairs,lines) != (expected['works'],expected['pairs'],expected['lines']):
            raise ValueError('Snapshot totals changed')
    return dict(checked_forms=checked,checked_assignments=pairs,all_work_ids_and_line_counts_match=True)


# SQLite stores CREATE TABLE text verbatim. Preserve the v0.1.0 space before the line break.
SCHEMA = """
PRAGMA cache_size=-49152;
PRAGMA temp_store=FILE;
PRAGMA foreign_keys=ON;
CREATE TABLE work(id INTEGER PRIMARY KEY, lines INTEGER, tags INTEGER, added INTEGER);
CREATE TABLE tag(id INTEGER PRIMARY KEY, name TEXT UNIQUE, new_tag INTEGER);
CREATE TABLE form(id INTEGER PRIMARY KEY, word TEXT UNIQUE, tag INTEGER REFERENCES tag,
                  new_form INTEGER, works INTEGER, hits INTEGER, repeated_works INTEGER);
CREATE TABLE assignment(work INTEGER REFERENCES work, tag INTEGER REFERENCES tag,\x20
                  first_form INTEGER REFERENCES form, hits INTEGER, pages INTEGER,
                  first_page INTEGER, added INTEGER,
                  PRIMARY KEY(work,tag)) WITHOUT ROWID;
CREATE VIEW matches AS
 SELECT work, t.name AS tag, a.hits, pages, first_page, f.word AS example, added, t.new_tag
 FROM assignment a JOIN tag t ON a.tag=t.id JOIN form f ON a.first_form=f.id;
"""


def export(folder, directory, checks, snapshot):
    start = time.monotonic()
    old = vocabulary(snapshot/'lex-dictionary/lexicon.sqlite')
    new = vocabulary(snapshot/'lex-100k/lexicon.sqlite')
    words = list(new)
    tags = sorted(set(new.values()))
    ids = {name: i for i,name in enumerate(tags)}
    old_tags = set(old.values())
    is_new = [int(t not in old_tags) for t in tags]
    counts = [tuple(map(int, s.split())) for s in (folder/'counts.tsv').read_text().splitlines()]
    per_tag = [0] * len(tags)
    added = [0] * len(tags)
    occurrences = [0] * len(tags)
    sizes, gains = [], []
    nlines = 0
    directory.mkdir(exist_ok=False)
    with closing(sqlite3.connect(directory/'works.sqlite')) as db:
        db.executescript(SCHEMA)
        db.executemany('insert into tag values(?,?,?)', ((i,t,is_new[i]) for i,t in enumerate(tags)))
        db.executemany('insert into form values(?,?,?,?,?,?,?)',
                       ((i,w,ids[new[w]],int(w not in old),*counts[i]) for i,w in enumerate(words)))
        with (directory/'by-work.json').open('w') as out:
            out.write('{')
            for work, lines, rows in blocks(folder/'pairs.bin'):
                nlines += lines
                pairs = []
                gain = 0
                for tag, word, hits, pages, page, prior in rows:
                    if (not 0 < pages <= hits or not page or new[words[word]] != tags[tag]
                            or prior not in (0,1) or (prior and is_new[tag])
                            or (not prior and words[word] in old)):
                        raise ValueError(f'Invalid evidence {work}, {tag}')
                    per_tag[tag] += 1
                    added[tag] += 1 - prior
                    gain += 1 - prior
                    occurrences[tag] += hits
                    pairs.append((work,tag,word,hits,pages,page,1-prior))
                db.execute('insert into work values(?,?,?,?)',(work,lines,len(rows),gain))
                db.executemany('insert into assignment values(?,?,?,?,?,?,?)',pairs)
                if sizes:
                    out.write(',')
                out.write(f'\n"{work}":' + compact([tags[row[0]] for row in rows]))
                sizes.append(len(rows))
                gains.append(gain)
                if len(sizes)%30000 == 0:
                    print(len(sizes),'saved',flush=True)
            out.write('\n}\n')
        if sum(occurrences) != sum(c[1] for c in counts):
            raise ValueError('Mismatch between form and tag hits')
        db.execute('create index by_tag on assignment(tag,work)')
        db.commit()
    with (directory/'tags.csv').open('w',encoding='utf-8-sig',newline='') as f:
        out = csv.writer(f)
        out.writerow(['태그','일치 작품','기존 사전','추가 작품','등장 횟수','신규 대표어'])
        for t in sorted(range(len(tags)),key=lambda i:-per_tag[i]):
            out.writerow([tags[t],per_tag[t],per_tag[t]-added[t],added[t],occurrences[t],is_new[t]])
    pairs, extra, works = sum(sizes),sum(gains),len(sizes)
    prior = pairs-extra
    old_sizes = [a-b for a,b in zip(sizes,gains)]
    summary = dict(works=works,lines=nlines,forms=len(words),concepts=len(tags),
                   matched_forms=sum(c[0]>0 for c in counts),matched_tags=len(tags)-per_tag.count(0),
                   pairs=pairs,old_pairs=prior,added=extra,growth_pct=round(extra*100/prior,2),
                   added_from_new_tags=sum(n for i,n in enumerate(added) if is_new[i]),
                   added_from_new_forms=sum(n for i,n in enumerate(added) if not is_new[i]),
                   matched_works=works-sizes.count(0),empty_works=sizes.count(0),
                   old_matched_works=works-old_sizes.count(0),gained_works=works-gains.count(0),
                   mean=round(pairs/works,3),old_mean=round(prior/works,3),median=median(sizes),
                   old_median=median(old_sizes),max=max(sizes),hits=sum(occurrences),
                   checks=checks,scan=json.loads((folder/'scan.json').read_text()),
                   export_seconds=round(time.monotonic()-start,2))
    (directory/'summary.json').write_text(json.dumps(summary, indent=2,ensure_ascii=False)+'\n')
    print(summary,flush=True)
    return summary


def catalog(folder, directory):
    """Pack IDs plus the hit count and first matching page for an offline HTML file."""
    import base64
    from array import array
    import sys

    summary = json.loads((directory/'summary.json').read_text())
    with closing(readonly(directory/'works.sqlite')) as db:
        names = [r[0] for r in db.execute('select name from tag order by id')]
        aliases = dict(db.execute('select word,f.tag from form f join tag t on f.tag=t.id where word!=name'))
    packed = array('I')
    overflow = {}
    if packed.itemsize != 4:
        raise RuntimeError('Expected 32-bit integers')
    # Each block has three header fields, then one uint32 per tag. For unusually
    # large counts/pages keep the real values in a separate sparse table.
    for work, lines, rows in blocks(folder/'pairs.bin'):
        packed.extend((work,lines,len(rows)))
        for tag, _, hits, _, first, prior in rows:
            if hits > 127 or first > 511:
                overflow[len(packed)] = (hits,first)
                hits = first = 0
            packed.append(tag | ((1-prior)<<15) | (hits<<16) | (first<<23))
    if sys.byteorder != 'little':
        packed.byteswap()
    if len(packed) != 3*summary['works'] + summary['pairs']:
        raise ValueError('Catalog size mismatch')
    meta = compact(dict(names=names,aliases=aliases,overflow=overflow,summary=summary))
    template = (HERE/'lex_works.html').read_text()
    head, tail = template.replace('__META__',meta.replace('<', r'\u003c')).split('__INDEX__')
    with (directory/'index.html').open('wb') as f:
        f.write(head.encode())
        f.write(base64.b64encode(packed))
        f.write(tail.encode())


def build(source, snapshot=DEFAULT, dest=None):
    dest = dest or snapshot/'replayed-works'
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f'Already saved at {dest}. Choose a new output directory.')
    if not (snapshot/'lex-works-all/works.sqlite').is_file():
        raise FileNotFoundError('Restore the complete snapshot with snapshot.py first')
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        folder = Path(tmp)/'scan'
        ready = Path(tmp)/'ready'
        scan(folder,source,snapshot/'lex-dictionary/lexicon.sqlite',snapshot/'lex-100k/lexicon.sqlite')
        export(folder,ready,verify(folder,snapshot),snapshot)
        catalog(folder,ready)
        ready.rename(dest)
    print(dest/'index.html')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True, help='Original FSCM file for this release')
    parser.add_argument('--snapshot', type=Path, default=DEFAULT)
    parser.add_argument('--dest', type=Path, help='New directory, by default <snapshot>/replayed-works')
    args = parser.parse_args()
    build(args.source,args.snapshot,args.dest)

"""Report throughput and label agreement for the two independent OCR comparisons."""
import argparse
from collections import defaultdict
import json
from pathlib import Path


def groups(paths):
    runs = defaultdict(list)
    for path in paths:
        for line in path.read_text().splitlines():
            wave = json.loads(line)
            runs[wave['mode'] + '-' + wave['fmt']].append(wave)
    return runs


def rows_for(waves):
    rows = {}
    for wave in waves:
        for row in wave['rows']:
            case = row['case']
            if case in rows or row['fmt'] != wave['fmt']:
                raise ValueError(f'Duplicate case or inconsistent format in {case}')
            if 'labels' in row and len(row['labels']) != row['n']:
                raise ValueError(f'Label count mismatch in {case}')
            rows[case] = row
    return rows


def summarize(runs):
    baseline = rows_for(runs['off-korean'])
    if not baseline or any('labels' not in r for r in baseline.values()):
        raise ValueError('Missing Korean baseline labels')
    total = sum(r['n'] for r in baseline.values())
    base_rate = total / sum(w['seconds'] for w in runs['off-korean'])
    scores = []
    for name, waves in runs.items():
        rows = rows_for(waves)
        if rows.keys() != baseline.keys() or any(rows[k]['n'] != baseline[k]['n'] for k in rows):
            raise ValueError(f'Unmatched candidate batches in {name}')
        duration = sum(w['seconds'] for w in waves)
        pairs = [(a,b) for k,r in rows.items() if 'labels' in r
                 for a,b in zip(baseline[k]['labels'], r['labels'])]
        if not pairs:
            raise ValueError(f'No comparable labels in {name}')
        ref = sum(a > 0 for a,b in pairs)
        selected = sum(b > 0 for a,b in pairs)
        same = sum(a == b for a,b in pairs)
        both = sum(a > 0 and b > 0 for a,b in pairs)
        hit = sum(a == b and a > 0 for a,b in pairs)

        def count(key):
            return sum(r.get(key, 0) for r in rows.values())

        rate = len(pairs) / duration
        scores.append(dict(
            name=name, batches=len(rows), errors=sum('labels' not in r for r in rows.values()),
            retries=count('retries'), empty_batches=sum('labels' in r and not any(r['labels']) for r in rows.values()),
            n=len(pairs), seconds=round(duration, 3), candidates_s=round(rate, 2),
            gain_pct=round(100 * (rate / base_rate - 1), 2),
            tokens=count('tokens'), prompt=count('prompt'), selected=selected,
            reference=ref, omitted=ref-both, added=selected-both, changed=both-hit,
            agreement=round(same / len(pairs), 4),
            selection_f1=round(2 * both / max(ref + selected, 1), 4),
            category_f1=round(2 * hit / max(ref + selected, 1), 4),
            out_of_range=count('bad'), duplicate=count('dup'), ambiguous=count('conflicts'),
            drafts=count('draft'), accepted=count('accepted'),
            acceptance=round(count('accepted') / count('draft'), 4) if count('draft') else None))
    return scores


def compare(folder):
    formats = groups([folder / 'formats.jsonl'])
    mtp = groups([folder / (mode + '.jsonl') for mode in ('off', 'mtp1', 'mtp2')])
    if set(formats) != {'off-korean','off-letters','off-wrapped','off-array'}:
        raise ValueError('Expected all four output formats')
    if set(mtp) != {'off-korean','mtp1-korean','mtp2-korean'}:
        raise ValueError('Expected all three MTP settings')
    if any(len(group) != 3 for group in formats.values()) or any(len(group) != 2 for group in mtp.values()):
        raise ValueError('Incomplete run')
    mtp['initial-korean'] = [w for w in formats['off-korean'] if w['tag'] in ('0', '1')]
    return dict(formats=summarize(formats), mtp=summarize(mtp))


if __name__ == '__main__':
    arg = argparse.ArgumentParser()
    arg.add_argument('folder', type=Path)
    print(json.dumps(compare(arg.parse_args().folder), indent=2))

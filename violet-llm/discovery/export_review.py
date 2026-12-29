"""Join every ranked input to the two-pass results, including omissions."""
import csv
from collections import Counter
from itertools import islice
from scale import BLOCK, LIMIT, DEST, OUT, save, parse_mode, destination


def export(dest=DEST):
    with (dest / 'tags.csv').open(encoding='utf-8-sig') as handle:
        results = list(csv.DictReader(handle))
    by_term = {row['term']: row for row in results}
    assert len(by_term) == len(results)
    with (OUT / 'ranked.tsv').open() as handle:
        rows = list(islice(csv.DictReader(handle, delimiter='\t'), LIMIT))
    assert len(rows) == LIMIT
    counts = Counter()
    for rank, row in enumerate(rows, 1):
        match = by_term.pop(row['term'], None)
        if match:
            assert all(match[field] == value for field, value in row.items())
        row.update(rank=rank, category=match['category'] if match else '',
                   second_category=match['second_category'] if match else '',
                   review=match['review'] if match else '1차 미선택')
        counts[((rank - 1) // BLOCK, row['review'])] += 1
    assert not by_term
    fields = ['rank','term','works','hits','repeated_works','score','category',
              'second_category','review']
    save('all.csv', rows, fields, dest)
    save('shortlist.csv', [r for r in rows if r['second_category']], fields, dest)
    stages = ['일치', '분류 차이', '보류', '1차 미선택']
    summary = []
    for block in range(LIMIT // BLOCK):
        totals = {key: counts[block, key] for key in stages}
        assert sum(totals.values()) == BLOCK
        summary.append(dict(start=block*BLOCK + 1, end=(block+1)*BLOCK, **totals))
    save('summary.csv', summary, ['start','end'] + stages, dest)
    print(Counter(row['review'] for row in rows))


if __name__ == '__main__':
    export(destination(parse_mode(__doc__)))

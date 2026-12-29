"""Score terms for noun-like boundaries and within-work concentration."""
import csv
import math
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / 'outputs' / 'discovery'


def rank():
    candidates = []
    with (OUT / 'terms.tsv').open() as f:
        for row in list_reader(f):
            word = row[0]
            df, hits, repeat, left, right, particle, end = map(int, row[1:])
            # Exclude fragments dominated by one longer phrase.
            boundary = (1 - left / hits) * (1 - right / hits)
            noun = (particle + 0.08 * end) / hits
            concentration = (repeat + 1) / (df + 12)
            score = (boundary ** 1.6 * (noun + .035) * (concentration + .03)
                     * math.log1p(df) ** 1.45 * min(len(word) / 2, 1.7))
            if word.endswith(("군","씨","짱","님")) and len(word)>2:
                score *= .28
            candidates.append((score, word, df, hits, repeat))
    candidates.sort(reverse=True)
    with (OUT / 'ranked.tsv').open('w') as f:
        w = csv.writer(f, delimiter='\t')
        w.writerow(['score','term','works','hits','repeated_works'])
        for score, *row in candidates:
            w.writerow([round(score, 7), *row])


def list_reader(f):
    rows = csv.reader(f, delimiter='\t')
    next(rows)
    return rows


if __name__ == '__main__':
    rank()

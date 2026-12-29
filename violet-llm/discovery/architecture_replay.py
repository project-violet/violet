"""Read-only replay for architecture.md, using the fixed local OCR experiment.

Compile v4_match.rs into a temporary directory. Print aggregate counts only.
The reference is the experimental output, not an independent set of labels.
"""
import csv
import json
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / 'outputs/discovery'
V4 = DATA / 'quality-v4'
FINAL = DATA / 'free-tags/transfer'
SAMPLE = DATA / 'works-1000/sample.tsv'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def make_terms():
    lex = [json.loads(line) for line in (V4/'lexicon.jsonl').read_text().splitlines()]
    terms = {r['word']: (r['tag'], r['fuzzy']) for r in lex}
    assert len(terms) == len(lex)
    # Include the readable forms of legacy strings as well as the observed forms.
    for tag in sorted({r['tag'] for r in lex} | set(read(FINAL/'dictionary.json'))):
        assert terms.setdefault(tag, (tag, False))[0] == tag
    return [(w, t, fuzzy) for w, (t, fuzzy) in terms.items()]


def scan(tmp, terms, ids):
    binary = tmp/'match'
    subprocess.run(['rustc', '--edition', '2021', '-O', HERE/'v4_match.rs', '-o', binary], check=True)
    (tmp/'ids').write_text(''.join(k+'\n' for k in sorted(ids)))
    (tmp/'words').write_text(''.join(f'{w}\t{int(fuzzy)}\n' for w, _, fuzzy in terms))
    output = subprocess.run([binary, tmp/'words', V4/'confusion.tsv', tmp/'ids', SAMPLE],
                            check=True, capture_output=True, text=True)
    return output.stdout.splitlines(), json.loads(output.stderr)


def main():
    reference = read(FINAL/'by-work.json')
    pairs = {(k, t) for k, tags in reference.items() for t in tags}
    assert len(reference) == 1000 and len(pairs) == sum(map(len, reference.values()))
    terms = make_terms()
    assert {t for _, t in pairs} <= {t for _, t, _ in terms}
    with tempfile.TemporaryDirectory() as tmp:
        hits, meta = scan(Path(tmp), terms, reference)
    pages = {}
    sizes = Counter()
    with SAMPLE.open(encoding='utf-8') as f:
        for row in csv.DictReader(f, delimiter='\t', quoting=csv.QUOTE_NONE):
            k = row['work_id']
            if k in reference:
                pages[k, row['line']] = row['page']
                sizes[k] += 1
    assert set(sizes) == set(reference) and meta['lines'] == len(pages)
    by_route = [set(), set(), set()]
    exact_pages = defaultdict(set)
    for hit in hits:
        work, line, _, _, i, support = hit.split('\t')
        word, tag, _ = terms[int(i)]
        key = (work, tag)
        route = 2 if int(support) else int(word != tag)
        by_route[route].add(key)
        if route < 2:
            exact_pages[key].add(pages[work, line])
    routes = {}
    covered = set()
    for name, keys in zip(('literal', 'alternate', 'jamo'), by_route):
        added = keys - covered
        routes[name] = {'candidate_pairs': len(added), 'in_reference': len(added & pairs)}
        covered.update(keys)
    repeated = {key for key, p in exact_pages.items() if len(p) >= 2}
    assert len(exact_pages) == len(by_route[0] | by_route[1])
    order = sorted(reference, key=lambda k: (sizes[k], int(k)))
    usage = Counter(t for _, t in pairs)
    print(json.dumps({
        'works': len(reference), 'lines': len(pages), 'lookup_strings': len(terms),
        'canonical_strings': len({t for _, t, _ in terms}), 'raw_hits': len(hits),
        'routes_exclusive': routes, 'unmatched_reference': len(pairs-covered),
        'literal_or_alternate': {'candidate_pairs': len(exact_pages),
                                 'in_reference': len(pairs & exact_pages.keys())},
        'two_page_minimum': {'candidate_pairs': len(repeated), 'in_reference': len(pairs & repeated)},
        'pairs': len(pairs), 'types': len(usage), 'single_work_types': sum(n==1 for n in usage.values()),
        'median': median(map(len, reference.values())), 'max': max(map(len, reference.values())),
        'quartile_medians_by_ocr_lines': [median(len(reference[k]) for k in order[i:i+250])
                                        for i in range(0, 1000, 250)],
        'longest_100_pairs': sum(len(reference[k]) for k in order[-100:]),
    }, indent=2))


if __name__ == '__main__':
    main()

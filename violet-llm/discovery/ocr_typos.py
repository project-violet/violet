"""Read-only OCR repair experiment on V4's fixed cohort. No model or DB writes."""
import csv
import hashlib
import json
import random
from collections import Counter, defaultdict

from v4_candidates import DEST as V4, canonical
from v4_candidates import read_jsonl, write_jsonl, excerpt, V3
from v4_learn import TABLE, decompose, difference
from v4_policy import NON_TAGS, NON_STORY
from work_candidates import HANGUL, OUT, TURBO_DEST, works

DEST = OUT / 'ocr-typos'
MIN_GAIN = 9
MIN_PAGES = 3
SEED = 271263
NOUN = {'NNG', 'NNP'}
SUFFIX = {'님', '생', '장', '씨', '관', '원', '실'}
ROUTES = {'legacy', 'spelling', 'fuzzy'}


def noun_span(tokens, start, end):
    """Do not promote a string embedded in a longer token or split across a particle."""
    overlap = [t for t in tokens if t.start < end and start < t.end]
    if not overlap or overlap[0].start != start or overlap[-1].end != end:
        return False
    pos = start
    for j, t in enumerate(overlap):
        if t.start != pos or t.oov:
            return False
        if t.tag not in NOUN and not (j and t.tag == 'XSN' and t.form in SUFFIX):
            return False
        pos = t.end
    return pos == end


def near_forms(t):
    """Enumerate one jamo, not one whole syllable. No substitutions on short words."""
    if not 3 <= len(t) <= 5 or not HANGUL.fullmatch(t):
        return
    for i, ch in enumerate(t):
        for axis, old in enumerate(decompose(ch)):
            step = (588, 28, 1)[axis]
            for j in range(len(TABLE[axis])):
                if j != old:
                    yield t[:i] + chr(ord(ch) + step * (j-old)) + t[i+1:]


def identifier(r):
    return str(r['work_id']), r['tag']


def lexicon(kiwi):
    lex = list(read_jsonl(V4 / 'lexicon.jsonl'))
    blocked = {r['word'] for r in lex}
    with (TURBO_DEST / 'all.csv').open(encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            if int(row['works']) >= 150:
                blocked.add(row['term'])
    eligible = sorted({r['tag'] for r in lex if r['word'] == r['tag']
                       and r['tag'] not in NON_TAGS and 3 <= len(r['tag']) <= 5})
    words = [t for t, toks in zip(eligible, kiwi.tokenize(eligible))
             if noun_span(toks, 0, len(t))]
    variants = {}
    for t in words:
        for w in near_forms(t):
            if w in blocked:
                continue
            # A spelling with two possible targets cannot be resolved from edit distance.
            variants[w] = t if w not in variants else None
    return words, variants


def raw_matches(text, variants):
    for m in HANGUL.finditer(text):
        for a in range(m.start(), m.end()-2):
            for b in range(a+3, min(a+5, m.end())+1):
                w = text[a:b]
                t = variants.get(w)
                if t:
                    yield a, w, t


def features(kiwi, text, a, w, t):
    b = a + len(w)
    assert len(w) == len(t) and text[a:b] == w
    revised = text[:a] + t + text[b:]
    original, old_score = kiwi.analyze(text, top_n=1)[0]
    changed, new_score = kiwi.analyze(revised, top_n=1)[0]
    valid = noun_span(changed, a, b)
    exact = any(z.start == a and z.end == b and not z.oov and z.tag in NOUN | {'VV', 'VA'}
                for z in original)
    return dict(gain=round(new_score-old_score, 4), noun=valid, known_word=exact)


def reason(item):
    if item['tag'] in NON_TAGS:
        return '불완전한 표현'
    if NON_STORY.search(item['quote']):
        return '본문 외 가능성'
    if item['known_word']:
        return '기존 단어 우선'
    if not item['noun']:
        return '명사 경계 불일치'
    if item['gain'] < MIN_GAIN:
        return '문장 점수 차이 작음'
    return '검토 추천'


def competing_forms(lines, items):
    """Look for alternatives at the edited syllable, even outside the tag lexicon.

    Count distinct pages. These are hints for a reviewer, never automatic edits.
    """
    masks = defaultdict(set)
    for item in items:
        w, t = item['word'], item['tag']
        diff = [j for j, (x, y) in enumerate(zip(w, t)) if x != y]
        if len(w) == len(t) and len(diff) == 1:
            masks[len(w), diff[0]].add((w[:diff[0]], w[diff[0]+1:]))
    found = defaultdict(lambda: defaultdict(set))
    for line in lines:
        for run in HANGUL.findall(line['text']):
            for (n, j), keys in masks.items():
                for start in range(len(run)-n+1):
                    mask = (run[start:start+j], run[start+j+1:start+n])
                    if mask in keys:
                        found[mask][run[start:start+n]].add(line['page'])
    for item in items:
        w, t = item['word'], item['tag']
        j = next((i for i, (a, b) in enumerate(zip(w, t)) if a != b), None)
        matches = found.get((w[:j], w[j+1:]), {}) if j is not None else {}
        pages, word = max(((len(p), s) for s, p in matches.items()
                           if s not in (w, t) and len(p) >= MIN_PAGES), default=(0, ''))
        item.update(alternative=word, alternative_pages=pages)


def row(kiwi, k, ls, j, a, w, t, route, selected):
    data = ls[j]
    d = difference(w, t)
    change = ''
    if d:
        axis, left, right = d
        change = '초중종'[axis]+'성 '+TABLE[axis][left]+'→'+TABLE[axis][right]
    return dict(work_id=k, tag=t, word=w, route=route, model=selected, change=change,
                page=data['page'], line=data['line'], start=a, confidence=data['confidence'],
                quote=excerpt(ls, j, a, w),
                **features(kiwi, data['text'], a, w, t))


def run():
    from kiwipiepy import Kiwi
    kiwi = Kiwi(num_workers=1)
    DEST.mkdir(exist_ok=True)
    raw = json.loads((V4 / 'by-work.json').read_text())
    old = defaultdict(list)
    skip = defaultdict(set)
    for r in read_jsonl(V4 / 'context.jsonl'):
        skip[r['work_id']].add(r['tag'])
        if r['route'] in ROUTES:
            old[r['work_id']].append(r)
    with (V3 / 'decisions.csv').open(encoding='utf-8-sig') as f:
        for d in csv.DictReader(f):
            skip[int(d['work_id'])].add(canonical(d['term']))
    words, variants = lexicon(kiwi)
    print('target nouns', len(words), 'unique variants', sum(t is not None for t in variants.values()), flush=True)
    seen, result = set(), []
    counter = Counter()
    counts = Counter()
    for k, ls in works():
        if str(k) not in raw:
            continue
        assert k not in seen
        seen.add(k)
        counter['lines'] += len(ls)
        for line in ls:
            counts.update(line['text'])
        first = len(result)
        byline = {l['line']:j for j,l in enumerate(ls)}
        for r in old[k]:
            options = [row(kiwi, k, ls, byline[e['line']], e['start'], e['term'], r['tag'],
                           r['route'], int(r['selected'])) for e in r['evidence']]
            result.append(max(options, key=lambda x: (reason(x)=='검토 추천', x['gain'])))
        # Hold out all pairs seen in V3 or any route of V4. Also skip literal hits.
        candidates = []
        for j, line in enumerate(ls):
            for a, w, t in raw_matches(line['text'], variants):
                if t not in skip[k]:
                    candidates.append((j, a, w, t))
        corpus = '\n'.join(l['text'] for l in ls)
        literal = {t for _, _, _, t in candidates if t in corpus}
        best = {}
        for j, a, w, t in candidates:
            if t in literal:
                continue
            counter['extra_matches'] += 1
            item = row(kiwi, k, ls, j, a, w, t, 'extra', None)
            if reason(item) != '검토 추천':
                continue
            if t not in best or best[t]['gain'] < item['gain']:
                best[t] = item
        result.extend(best.values())
        if first < len(result):
            competing_forms(ls, result[first:])
    assert len(seen) == len(raw) == 1000 and counter['lines'] == 354776
    assert len({identifier(r) for r in result}) == len(result)
    print(counter, Counter(r['route'] for r in result))
    print('shortlist', Counter(r['route'] for r in result if reason(r)=='검토 추천'))
    write_jsonl(DEST / 'scored.jsonl', result)
    counter.update(target_nouns=len(words), variants=sum(t is not None for t in variants.values()),
                   syllables=sum(n for s,n in counts.items() if '가' <= s <= '힣'),
                   final_ch=sum(n for s,n in counts.items() if '가' <= s <= '힣' and decompose(s)[2] == 23))
    (DEST / 'scan.json').write_text(json.dumps(dict(counter, characters={s:counts[s] for s in '꽃빛몇 '}),
                                              ensure_ascii=False, indent=2)+'\n')
    with (V4 / 'audit.csv').open(encoding='utf-8-sig') as f:
        reviewed = {identifier(r) for r in csv.DictReader(f)}
    pending = [r for r in result if identifier(r) not in reviewed]
    assert sum(r['route']=='fuzzy' for r in pending) == 411
    random.Random(SEED).shuffle(pending)
    review = [dict(id=i, tag=r['tag'], quote=r['quote']) for i,r in enumerate(pending, 1)]
    write_jsonl(DEST / 'blind.jsonl', review)
    print('to read',len(pending),hashlib.sha256((DEST/'blind.jsonl').read_bytes()).hexdigest())


if __name__ == '__main__':
    run()

"""Join the fixed cohort's OCR-only readings with the search experiment."""
import csv
import hashlib
import json
import random
from collections import Counter
from pathlib import Path
from statistics import median

from ocr_typos import DEST, SEED, V4, identifier, read_jsonl, reason, difference, NON_TAGS
from v4_audit import LABELS

# V4 audit IDs. These are annotations for this cohort, never search conditions.
# Keep the V4 semantic judgment. Split its positives by likely source of the match.
V4_TYPOS = {1295, 521, 1353, 1212, 1381, 5, 397, 1291, 1290, 340, 1430,
            1230, 1242, 1440, 1516, 1264, 1257, 1361, 1370}
CHECKS = {
    V4/'audit.csv': '5914ec80d3ccdbfddbc2f65dab34d6c158150b1e3ab418ea651aceaa462aa37a',
    V4/'by-work.json': 'eeced3fee0999fa58ca5fec8da487f5fd603dcd48eb355d4a2aa6a65cbe84a42',
    DEST/'blind.jsonl': '19eed8b48108e939dec6153b3d602e1361a5a8d3e37d3f3971da320825f46c9d',
    DEST/'reviewed.txt': '8dd78c157e23f8ca371d595ac74ed86870ceab10d8a6746bde32374534897d0f',
}
NAMES = ['불명', '오탈자 추정·뜻 확인', '다른 뜻·조각', '부정·가정·요청 등', '이름·본문 외',
         '활용·표기 등·뜻 확인', '옛 인덱스 복원·뜻 확인']


def review_ids(text, n):
    out = {}
    for l in text.splitlines():
        label, *ids = map(int, l.split())
        for i in ids:
            if label not in range(6) or i in out:
                raise ValueError('Invalid or duplicate label')
            out[i] = label
    if set(out) != set(range(1, n+1)):
        raise ValueError('Incomplete review')
    return out


def annotate(rows):
    for path, digest in CHECKS.items():
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'Review not valid for {path}')
    with (V4/'audit.csv').open(encoding='utf-8-sig') as f:
        old = {identifier(d):d for d in csv.DictReader(f)}
    with (V4/'confusion.tsv').open() as f:
        learned = {(int(d['axis']), int(d['src']), int(d['dst']))
                   for d in csv.DictReader(f, delimiter='\t')
                   if min(int(d['works']), int(d['contexts'])) >= 2}
    assert len(learned) == 62
    pending = [r for r in rows if identifier(r) not in old]
    random.Random(SEED).shuffle(pending)
    blind = list(read_jsonl(DEST/'blind.jsonl'))
    if blind != [dict(id=i, tag=r['tag'], quote=r['quote']) for i,r in enumerate(pending, 1)]:
        raise ValueError('Search output changed, do not reuse old labels')
    readings = review_ids((DEST/'reviewed.txt').read_text(), len(pending))
    index = {identifier(r):i for i,r in enumerate(pending, 1)}
    for r in rows:
        k = identifier(r)
        if k in old:
            ref = old[k]
            i = int(ref['id'])
            y = LABELS.index(ref['reference'])
            if y == 1:
                if r['route'] == 'legacy':
                    y = 6
                elif r['route'] == 'fuzzy' and i not in V4_TYPOS:
                    y = 5
            r.update(review='V4', review_id=i, in_v4=int(ref['published']))
        else:
            i = index[k]
            y = readings[i]
            r.update(review='추가', review_id=i, in_v4=0)
        r.update(label=y, reading=NAMES[y], supported=int(y in (1,5,6)),
                 direction_seen=int(difference(r['word'],r['tag']) in learned),
                 screening=reason(r))
    assert {r['review_id'] for r in rows if r['route']=='fuzzy'
            and r['review']=='V4' and r['label']==1} == V4_TYPOS


def trace(rows):
    """Distinguish no Rust match from a hit dropped later in V4 at the same position."""
    terms = list(read_jsonl(V4/'lexicon.jsonl'))
    targets = {r['word']:r for r in terms if r['word']==r['tag']}
    matches = {}
    with (V4/'hits.tsv').open() as f:
        for line in f:
            k, lineno, a, _, i, q = map(int, line.split())
            if q:
                matches[k,lineno,a,terms[i]['tag']] = q
    for r in rows:
        t = r['tag']
        q = matches.get((r['work_id'],r['line'],r['start'],t))
        if r['route'] != 'extra':
            why = '기존 후보'
        elif not r['direction_seen']:
            assert q is None
            why = '62개 치환 방향 밖'
        elif not targets[t]['fuzzy']:
            assert q is None
            why = '기존 유사 검색 대상 밖'
        else:
            assert q
            if len(t)==3 and (q<3 or (q<5 and targets[t]['category'] in ('사건·상황','취향·행동'))):
                why = '3음절 지지 작품 수 미달'
            else:
                why = '검색 후 문맥 후보에서 제외'
        r.update(v4_search=why)


def hold(r, base, candidates):
    if r['tag'] in NON_TAGS or r['tag'] == '닦아주':
        return '조사 포함 또는 미완성'
    if r['alternative']:
        return '같은 작품의 경쟁 표기'
    if {'와이프':'아내', '알바중':'아르바이트'}.get(r['tag']) in base:
        return '기존 태그와 의미 중복'
    for other in candidates:
        if (other['work_id'] == r['work_id'] and other['line'] == r['line']
                and len(other['word']) > len(r['word'])
                and other['start'] <= r['start']
                and other['start']+len(other['word']) >= r['start']+len(r['word'])
                and r['tag'] in other['tag'] and other['tag'] not in NON_TAGS):
            return '같은 위치의 더 구체적인 표현'
    return ''


def stats(rows):
    counts = Counter(r['label'] for r in rows)
    n = len(rows)
    confirmed = sum(r['supported'] for r in rows)
    return dict(n=n, supported=confirmed, probable=counts[1], variant=counts[5],
                legacy=counts[6], wrong_word=counts[2], weak=counts[3], meta=counts[4],
                unknown=counts[0], pct=round(100*confirmed/(n-counts[0]),2) if n>counts[0] else None,
                added=sum(r['added'] for r in rows))


def totals(mapping):
    return dict(works=sum(bool(v) for v in mapping.values()), tags=len({t for ts in mapping.values() for t in ts}),
                pairs=sum(map(len,mapping.values())))


def write_csv(name, rows):
    fields = list(rows[0])
    with (DEST/name).open('w',encoding='utf-8-sig',newline='') as f:
        w = csv.DictWriter(f,fields)
        w.writeheader()
        w.writerows(rows)


def run():
    rows = list(read_jsonl(DEST/'scored.jsonl'))
    assert len(rows) == len(set(map(identifier, rows))) == 1039
    annotate(rows)
    trace(rows)
    base = json.loads((V4/'by-work.json').read_text())
    result = {k:v.copy() for k,v in base.items()}
    proposals = [r for r in rows if r['review']=='추가' and r['label']==1]
    for r in rows:
        k,t = identifier(r)
        assert (t in base[k]) == bool(r['in_v4'])
        if r['review']=='V4':
            note = 'V4 유지'
        elif r['label'] != 1:
            note = '추가 보류'
        else:
            note = hold(r, base[k], proposals)
        r.update(added=int(not note), decision=note or '검토판 추가')
        if r['added']:
            result[k].append(t)
    added = [r for r in rows if r['added']]
    assert all(len(ts)==len(set(ts)) and ts[:len(base[k])]==base[k] for k,ts in result.items())
    assert set(result) == set(base) and totals(result)['pairs']-totals(base)['pairs'] == len(added)
    fuzzy = [r for r in rows if r['route']=='fuzzy']
    extra = [r for r in rows if r['route']=='extra']
    gate = [r for r in fuzzy if r['screening']=='검토 추천']
    report = dict(
        scan=json.loads((DEST/'scan.json').read_text()), before=totals(base), after=totals(result),
        added_works=len({r['work_id'] for r in added}), added_tags=len({r['tag'] for r in added}),
        fuzzy=stats(fuzzy), qwen=stats([r for r in fuzzy if r['model']]),
        gate=stats(gate), both=stats([r for r in gate if r['model']]),
        reviewed_before=stats([r for r in fuzzy if r['in_v4']]),
        newly_read=stats([r for r in fuzzy if r['review']=='추가']),
        extra=stats(extra), alternative=stats([r for r in extra if r['alternative']]),
        unlearned=stats([r for r in extra if not r['direction_seen']]),
        probable_confidence_median=median(r['confidence'] for r in proposals),
        probable_confidence_ge90=sum(r['confidence']>=.90 for r in proposals),
        added_by_stage=Counter(r['v4_search'] for r in added),
        held=Counter(r['decision'] for r in proposals if not r['added']))
    for route in ('spelling','legacy'):
        report[route] = stats([r for r in rows if r['route']==route])
    for name,data in [('by-work.json',result), ('evaluation.json',report)]:
        (DEST/name).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    write_csv('decisions.csv',rows)
    write_csv('additions.csv',added)
    template = Path(__file__).with_name('typo_review.html')
    if template.exists():
        data = json.dumps([report,rows], ensure_ascii=False).replace('<', r'\u003c')
        html = template.read_text().replace('<!--REVIEW-->',data)
        (DEST/'index.html').write_text(html)
    print(json.dumps(report,ensure_ascii=False))


if __name__ == '__main__':
    run()

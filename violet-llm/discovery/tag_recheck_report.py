"""Export unaltered ranked predictions with optional, separate evidence review."""
from html import escape
from tag_recheck_eval import ROOT,read,pool,grade_dev,review,organize,choices,compact
from collections import Counter
import json,random
from statistics import mean

def export():
    docs=read(ROOT/'inputs.json')
    labels=grade_dev()
    for i in (24,28,32):labels.update(review(i))
    out={str(x['work']):organize(pool(i)) for i,(x,p) in enumerate(docs)}
    (ROOT/'by-work.json').write_text(compact(out))
    recovery={str(x['work']):[r for r in pool(i) if 'either' in choices(r)] for i,(x,p) in enumerate(docs)}
    (ROOT/'recovery.json').write_text(compact(recovery))
    summary=read(ROOT/'summary.json')
    assert 'fresh' in summary
    costs={k:round(sum(read(ROOT/f'{i:02}{k}.json')['seconds'] for i in range(24,36)),2) for k in 'CDV'}
    print('seconds',costs)
    metrics={}
    for method in ('wide','standard','priority','either'):
        diffs=[]
        for i in range(24,36):
            delta=0
            for row in pool(i):
                methods=choices(row)
                for name,sign in (('C',-1),(method,1)):
                    if name in methods and labels[i,row['tag'],str(methods[name]['line'])]=='Y':
                        delta+=sign
            diffs.append(delta)
        rng=random.Random(331)
        boot=sorted(mean(rng.choices(diffs,k=12)) for _ in range(4000))
        metrics[method]=dict(delta=diffs,mean=mean(diffs),interval=[boot[99],boot[3899]])
    print(metrics)
    (ROOT/'paired.json').write_text(json.dumps(dict(seconds=costs,paired=metrics),indent=2))
    html=['''<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>OCR 태그 재검증</title>
<style>
body{max-width:920px;margin:auto;padding:30px 16px;background:#f7f7f3;color:#243238;font:16px/1.6 system-ui}
article,table{background:white;border-radius:14px;padding:16px;width:100%;box-sizing:border-box;margin-bottom:18px}
td,th{text-align:right;padding:6px}td:first-child,th:first-child{text-align:left}
summary{cursor:pointer}section{display:flex;gap:7px;flex-wrap:wrap;margin:12px 0}
details[open]{width:100%;overflow-wrap:anywhere}
summary{background:#e2efec;color:#155548;border-radius:6px;padding:4px 8px}
.standard summary{background:#ebeaf9;color:#383567}.wide summary{background:#f8ecd2;color:#674820}
.review summary{background:#eef0f1;color:#394347}p,small{color:#526067}
</style>
<h1>OCR 태그 재검증</h1>
<p>새 표본 12편 · Qwen4-35B-A3B · 로컬 실험</p>
<p>표는 위쪽 범위를 포함한 누적 결과야. 정밀도는 불명을 제외했어. 보존 실험은 별도로 두 방식이 일치하거나 모델이 재확인한 결과야. 기존 C는 후기 근거를 제외한 비교 기준이야.</p>
<table><tr><th>범위</th><th>확인</th><th>오류</th><th>불명</th><th>정밀도</th></tr>''']
    levels=dict(priority='우선',standard='일반',wide='확장',review='보류')
    for k,name in list(levels.items())[:3]+[('either','보존 실험'),('C','기존 C'),('D','페이지 D')]:
        s=Counter(summary['fresh'][k])
        html.append(f"<tr><td>{name}</td><td>{s['Y']}</td><td>{s['N']}</td><td>{s['?']}</td><td>{s['Y']/max(1,s['Y']+s['N']):.1%}</td></tr>")
    html.append('</table><p>작품별로는 각 범위에서 추가되는 태그만 표시해. 태그를 열면 근거와 별도 판독 결과가 보여. 성인용 표현과 OCR 오타가 포함될 수 있어.</p>')
    for i in [*range(24,36),*range(24)]:
        if i==0:html.append('<h2>개발에 쓴 24편</h2>')
        w=str(docs[i][0]['work'])
        html.append(f'<article><b>작품 #{w}</b>')
        before={r['tag'] for r in pool(i) if any(opt['source']=='C' for opt in r['options'])}
        current={r['tag'] for level in ('priority','standard') for r in out[w][level]}
        def names(ts):return escape(', '.join(sorted(ts)) or '없음')
        html.append(f'<p>일반 범위에서 C보다 추가　{names(current-before)}<br>확장·보류로 이동　{names(before-current)}</p>')
        recover={r['tag'] for r in recovery[w]}
        html.append(f'<small>일반에서 보존 실험으로 바꾸면 추가　{names(recover-current)}<br>제외　{names(current-recover)}</small>')
        for k,items in out[w].items():
            if not items:continue
            html.append(f'<section class="{k}"><small>{levels[k]} · {len(items)}</small>')
            for r in items:
                tag=escape(r['tag'])
                mark={'Y':'근거 충분','N':'부적합','?':'불명'}[labels[i,r['tag'],str(r['line'])]]
                origin='C+D' if r['both'] else r['source']
                vote='지지' if r['verified'] else '미선택'
                html.append(f"<details><summary>{tag}</summary><small>{origin} · 모델 재검증 {vote} · 별도 판독 {mark}</small>")
                for x in r['options']:
                    html.append(f"<p>{x['source']} · {x['page']}쪽 {x['line']}행　{escape(x['evidence'])}</p>")
                html.append('</details>')
            html.append('</section>')
        html.append('</article>')
    (ROOT/'index.html').write_text(''.join(html)+'</html>')

if __name__=='__main__':export()

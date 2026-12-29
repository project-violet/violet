from implicit_check import *
def read(name,sha):
    p=DEST/(name+'.jsonl')
    assert hashlib.sha256(p.read_bytes()).hexdigest()==sha
    rows=list(read_jsonl(p))
    labels={}
    for line in (DEST/('labels.txt' if name=='plans' else 'holdout.txt')).read_text().splitlines():
        label,*ids=map(int,line.split())
        for i in ids:
            assert 1<=i<=len(rows)
            labels[i]=label
    return [dict(r,id=i,label=labels.get(i,2),auto=int(strict(r))) for i,r in enumerate(rows,1)]
def data():
    return (read('plans','006e906f9085ed9d940c32a7f58dba3bdbe76a7b86544cafae8bcab2bb7f2caa'),
            read('holdout','095daf65dad69cf7cbb90b94070e57f4d4f888431e418c7844061ca3617f4923'))

# Mark close alternative labels separately. The full edition preserves narrower terms.
NEAR={'교사':'선생님 담임 담임선생님 선생 여교사 교원 가정교사',
      '동급생':'반친구 같은반 같은반친구 동창','연인':'남친 여친 남자친구 여자친구 애인 커플 연애',
      '부부':'기혼 남편 아내 유부녀 유부남 와이프','휴대폰':'스마트폰 핸드폰 휴대전화',
      '식당':'레스토랑','전철':'지하철','카페':'찻집 메이드카페','협박':'공갈',
      '술자리':'회식 음주 술집','촬영':'몰카 도촬 녹화 사진촬영 동영상촬영',
      '목욕':'목욕탕 입욕 샤워','운동부':'야구부 축구부 농구부 배구부 육상부 수영부 테니스부',
      '해변':'해수욕장 바닷가','출산':'분만','학교':'고등학교 중학교 초등학교 대학교',
      '직장인':'회사원 직장여성 사원 신입사원','상사':'직장상사','경찰':'여경 경찰관 형사',
      '가족':'부모 부모님 모녀 모자 부자 부녀 부녀관계','동거':'동거중'}
def dump(name,rows):
    with (DEST/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader();w.writerows(rows)
def total(b):
    return dict(pairs=sum(map(len,b.values())),unique=len(set(t for ts in b.values() for t in ts)),works=sum(bool(v) for v in b.values()))
def rates(rows):
    c=Counter(r['label'] for r in rows)
    return dict(count=len(rows),yes=c[1],no=c[2],uncertain=c[0],works=len(set(r['work_id'] for r in rows)))
def render(accepted,report):
    from html import escape
    page="""<!doctype html><html lang="ko"><meta charset=utf-8><meta name="viewport" content="width=device-width,initial-scale=1">
<title>문맥으로 찾은 태그 · Violet</title>
<style>body{background:#f5f6fa;color:#242731;font:15px/1.6 system-ui;max-width:1000px;margin:28px auto;padding:0 18px}details,header{background:white;border-radius:12px;border:1px solid #dfe3eb;padding:14px 18px;margin:8px 0}h1{font-size:25px;margin:0}small{color:#56637b}b{color:#176454;display:inline-block;min-width:100px}input,select{border:1px solid #aaa;border-radius:7px;font:inherit;padding:6px 10px;max-width:100%}summary{cursor:pointer}p{overflow-wrap:anywhere}nav{margin:18px 0}em{font-style:normal;color:#764488}</style>"""
    page+=f"""<header><h1>대사에서 추론한 태그</h1>1,000편 중 {report['changed']}편에 {len(accepted)}건 추가 · 태그 명칭이 작품 OCR에 직접 나오지 않은 경우만 포함<br>
<small>표시된 단서는 검색에 사용한 표현이다. 펼치면 쪽수와 대사를 볼 수 있다. 성인용 표현이 포함될 수 있다.</small></header>
<nav><input id="q" type="search" placeholder="작품 번호, 태그, 단서 검색"> <select id="kind"><option value="">전체</option><option value="new">유사 태그 없음</option><option value="near">유사 태그 있음</option></select> <span id="count"></span></nav>"""
    for r in sorted(accepted,key=lambda r:(r['tag'],r['work_id'])):
        near=r['near']
        page+=f"""<details data-kind="{'near' if near else 'new'}"><summary><b>{escape(r['tag'])}</b> {escape(' + '.join(r['cues']))}　<small>작품 {r['work_id']}　</small><em>{'기존 '+escape(near) if near else ''}</em></summary><p>{escape(r['quote'])}</p><small>근거 위치　{' · '.join(f'{p}쪽 {l}행' for p,l in zip(r['pages'],r['lines']))}</small></details>"""
    page+="""<script>
const q=document.querySelector('#q'), k=document.querySelector('#kind')
function update(){let n=0;for(const d of document.querySelectorAll('details')){
 d.hidden=!!((k.value&&d.dataset.kind!==k.value)||!d.textContent.includes(q.value.trim()));if(!d.hidden)n++
}document.querySelector('#count').textContent=n+'건'}
q.oninput=k.onchange=update;update()
</script></html>"""
    (DEST/'index.html').write_text(page)

def run():
    a,b=data()
    base=json.loads(BASE.read_text())
    assert total(base)['pairs']==16330
    lookup=defaultdict(list)
    for r in a+b:lookup[r['work_id']].append(r)
    checked=0
    for k,ls in works():
        if k not in lookup:continue
        src='\n'.join(l['text'] for l in ls)
        byline={l['line']:l for l in ls}
        for r in lookup[k]:
            assert r['tag'] not in src
            for c,p,j in zip(r['cues'],r['pages'],r['lines']):
                assert c in byline[j]['text'] and p==byline[j]['page']
            checked+=1
    assert checked==len(a+b) and not set(r['work_id'] for r in a)&set(r['work_id'] for r in b)
    assert len(a)==len({(r['work_id'],r['tag']) for r in a})
    for r in a:
        r['near']=' '.join(sorted(set(base[str(r['work_id'])])&set(NEAR.get(r['tag'],'').split())))
    yes=[r for r in a if r['label']==1]
    report=dict(before=total(base),candidates=rates(a),auto_dev=rates([r for r in a if r['auto']]),
                validation=rates([r for r in b if r['auto']]),held_sample=rates([r for r in b if not r['auto']]),
                changed=len(set(r['work_id'] for r in yes)),added=Counter(r['tag'] for r in yes))
    for name,selected in [('by-work',yes),('distinct',[r for r in yes if not r['near']])]:
        out={k:v.copy() for k,v in base.items()}
        for r in selected:out[str(r['work_id'])].append(r['tag'])
        assert all(ts[:len(base[k])]==base[k] and len(ts)==len(set(ts)) for k,ts in out.items())
        report[name]=total(out)
        (DEST/(name+'.json')).write_text(json.dumps(out,ensure_ascii=False,indent=2))
    dump('additions.csv',yes);dump('decisions.csv',a);dump('holdout.csv',b)
    render(yes,report)
    (DEST/'evaluation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(report)
if __name__=='__main__':run()

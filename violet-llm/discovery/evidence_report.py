from free_evidence import baseline,D,DEST,ordered,json,Counter
from html import escape
import hashlib
# Decisions refer only to the frozen candidate sequence, never to another run.
REJECT={3,102,111,131,189,200,6,24,37,39,42,44,47,48,49,58,67,72,75,78,80,81,85,86,89,94,95,97,107,114,115,121,123,125,140,142,144,152,155,161,167,168,171,180,191,194,195,198,214,228,233,240,248,251}
UNSURE={18,23,25,29,43,54,59,68,69,79,92,108,120,129,133,148,149,160,166,175,183,184,199,205,210,215,232}
DUP={2,10,12,13,28,30,35,38,40,41,61,62,65,87,90,91,103,106,109,110,116,118,126,127,134,141,143,146,147,150,159,170,178,182,193,217,218,230,231,234,237}
def report():
    BASE=baseline()
    raw=(DEST/'rows.json').read_bytes()
    assert hashlib.sha256(raw).hexdigest()=='4bbfd1ff83cedd0b213630ed5472674db5b0c6f49366ece1452b97ba6ab2e03e'
    a=ordered(json.loads(raw))
    assert len(a)==251 and not (REJECT&UNSURE or DUP&(REJECT|UNSURE))
    b={k:list(v) for k,v in BASE.items()}
    for i,r in enumerate(a,1):
        r['id']=i
        r['label']='기각' if i in REJECT else '불명' if i in UNSURE else '중복' if i in DUP else '추가'
        if r['label']=='추가':
            assert r['tag'] not in b[r['work']]
            b[r['work']].append(r['tag'])
    ids={p.stem for p in (D/'raw').glob('*.json')}
    assert len(ids)==457
    for i in b:
        assert b[i][:len(BASE[i])]==BASE[i]
        if i not in ids:assert b[i]==BASE[i]
    stats={}
    for key,group in [('all',a),('held',[r for r in a if not r['dev']])]:
        add=[r for r in group if r['label']=='추가']
        stats[key]=dict(labels=Counter(r['label'] for r in group),works=len(set(r['work'] for r in add)),types=len(set(r['tag'] for r in add)),novel=len(set(r['tag'] for r in add if r['novel'])),implicit=sum(r['implicit'] for r in add))
    for key,source in [('before',BASE),('after',b)]:
        stats[key]=dict(pairs=sum(len(source[k]) for k in ids),unique=len({t for k in ids for t in source[k]}))
    print(stats)
    for key,data in [('by-work',b),('audit',a),('summary',stats)]:
        (DEST/(key+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2))
    page="""<!doctype html><html lang=ko><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Violet · OCR 추가 검토</title><style>body{font:16px/1.6 system-ui;background:#f4f4fa;color:#24243a;max-width:900px;margin:3em auto;padding:0 15px}details{background:white;margin:6px 0;padding:12px;border-radius:9px;overflow-wrap:anywhere}b{color:#5334a2}input,select{padding:9px;font:inherit}summary{cursor:pointer}</style><h2>457편 · 추가 태그 검토</h2>근거를 펼치면 성인용 표현을 포함한 OCR 원문이 표시됩니다. 중복에는 의미가 가까운 기존 태그도 포함됩니다.<p><input id=q placeholder="작품 번호 또는 태그"> <select id=s><option>추가</option><option>중복</option><option>기각</option><option>불명</option><option value="">전체</option></select> <span id=n></span></p>"""
    for r in a:
        page+=f"""<details data-label="{r['label']}"><summary><b>{escape(r['tag'])}</b>　작품 {r['work']} · {r['label']} {' · 사전 밖' if r['novel'] else ''}</summary>"""
        page+=''.join(f'<p>{p}쪽 {l}행　{escape(t)}</p>' for p,l,t in r['hits'])
        page+='<small>기존 태그　'+escape(', '.join(BASE[r['work']]))+'</small></details>'
    page+="""<script>const [q,s,n]=['q','s','n'].map(id=>document.getElementById(id));function show(){let cnt=0;for(const d of document.querySelectorAll('details')){d.hidden=(s.value&&d.dataset.label!==s.value)||!d.firstChild.textContent.includes(q.value.trim());if(!d.hidden)cnt++}n.textContent=cnt+'건'}document.oninput=show;show()</script></html>"""
    (DEST/'index.html').write_text(page)
if __name__=='__main__':report()

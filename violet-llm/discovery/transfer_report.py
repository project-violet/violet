from transfer_tags import *
import hashlib
def signature(a):
    return hashlib.sha256(json.dumps(a,sort_keys=True).encode()).hexdigest()
HOLD=set(map(int,"""3 5 7 8 9 11 12 17 18 20 21 23 26 28 34 37 38 42 49 58 67 70 79 85 91 93 96 97 99 100 110 112 127 131 132 134 139 141 143 149 152 154 155 156 157 159 162 163 164 167 168 171 173 177 182 183 184 185 186 190 195 197 202
211 212 217 219 220 223 228 230 233 242 244 245 246 250 252 256 257 259 270 272 275 277 278 282 283 284 287 288 289 290 292 298 302 308 315 316 317 318 319 331 332 335 337 339 341 344 346 348 351 352 354 355 356 358 361 367 370 371 372 375 380 381 383 385 386 390 392 393 394 395 402 404 409 410 411 412 414 416 418 419 421 422 423 425 427 429 430""".split()))

def build():
    base, vocab = baseline(), vocabulary()
    from html import escape
    a=ordered()
    assert signature(a)=='e647e045706fa357221c30d6bec7b6bcad1f286466b9837d7d265588b94a1886'
    assert len(base)==1000 and len(seen)==457 and seen<=base.keys()
    merged={i:list(tags) for i,tags in base.items()}
    for i,r in enumerate(a,1):
        r.update(id=i,accepted=i not in HOLD,priority=strong(r))
        if r['accepted']:
            assert r['tag'] not in merged[r['work']]
            merged[r['work']].append(r['tag'])
    stats={}
    for group,keys in [('all',set(base)),('fresh',set(base)-seen),('prior',seen)]:
        group_rows=[r for r in a if r['work'] in keys]
        yes=[r for r in group_rows if r['accepted']]
        counts=Counter(r['tag'] for r in yes)
        stats[group]=dict(works=len(keys),changed=len({r['work'] for r in yes}),candidates=len(group_rows),
            priority=sum(r['priority'] for r in group_rows),priority_yes=sum(r['priority'] for r in yes),
            added=len(yes),types=len(counts),top=counts.most_common(6),
            before=sum(len(base[i]) for i in keys),after=sum(len(merged[i]) for i in keys),
            unique_before=len({t for i in keys for t in base[i]}),unique_after=len({t for i in keys for t in merged[i]}))
        print(group,stats[group])
    for key,obj in [('by-work',merged),('audit',a),('summary',stats),('dictionary',vocab)]:
        (OUT/(key+'.json')).write_text(json.dumps(obj,ensure_ascii=False,indent=2))
    page="""<!doctype html><html lang=ko><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Violet · 사전 확장</title><style>body{max-width:920px;margin:3em auto;background:#f5f6fa;color:#242333;font:16px/1.65 system-ui;padding:0 12px}header,details{padding:13px 18px;background:white;border-radius:12px;margin:6px 0;overflow-wrap:anywhere}summary{cursor:pointer}b{display:inline-block;min-width:140px;color:#613caa}input,select{font:inherit;padding:7px;margin:6px 1px}small{color:#52637c}</style>"""
    page+=f"""<header><h2>사전 확장 · 1,000편</h2>101개 단어로 검색해 {stats['all']['changed']}편에 {stats['all']['added']}건 추가. 우선 검토는 문장에 강한 근거가 있는 후보로, 최종 판정과 다를 수 있어요.<br><small>펼치면 성인용 표현을 포함한 OCR 원문이 표시됩니다.</small></header>
<input id=q placeholder="작품 번호 또는 태그"><select id=s><option value="1">채택</option><option value="0">보류·제외</option><option value="">전체</option></select><select id=g><option value="">전체 작품</option><option value="1">추가 543편</option><option value="0">기존 457편</option></select> <label><input type=checkbox id=p>우선 검토</label> <span id=n></span>"""
    for r in a:
        page+=f"""<details data-a="{int(r['accepted'])}" data-f="{int(r['fresh'])}" data-p="{int(r['priority'])}"><summary><b>{escape(r['tag'])}</b> 작품 {r['work']}　<small>{'추가 543편' if r['fresh'] else '기존 457편'} · {'채택' if r['accepted'] else '보류·제외'}</small></summary>"""
        page+=''.join(f'<p>{p}쪽 {l}행　{escape(t)}</p>' for p,l,t in r['proof'])
        page+='<small>기존 태그　'+escape(', '.join(base[r['work']]))+'</small></details>'
    page+="""<script>const [q,s,g,p,n]=['q','s','g','p','n'].map(i=>document.getElementById(i));function show(){let c=0;for(let d of document.querySelectorAll('details')){d.hidden=!!((s.value&&d.dataset.a!=s.value)||(g.value&&d.dataset.f!=g.value)||(p.checked&&d.dataset.p!='1')||!d.firstChild.textContent.includes(q.value.trim()));if(!d.hidden)c++}n.textContent=c+'건'}document.oninput=show;show()</script></html>"""
    (OUT/'index.html').write_text(page)
if __name__=='__main__':build()

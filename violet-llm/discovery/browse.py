"""Build an offline, searchable review table from the export."""
import json
import csv
from rank import OUT
from pathlib import Path
import sys

if __name__ == "__main__" and len(sys.argv) > 1:
    OUT = Path(sys.argv[1])

with (OUT / 'tags.csv').open(encoding='utf-8-sig') as f:
    rows = list(csv.DictReader(f))
assert len(set(r['term'] for r in rows)) == len(rows)
assert all(int(r['repeated_works'])<=int(r['works'])<=int(r['hits']) for r in rows)
page = """<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Violet · OCR 태그 후보</title>
<style>
*{box-sizing:border-box}body{margin:auto;padding:4vw;max-width:1090px;background:#f9f8fc;color:#241b36;font:15px/1.6 system-ui}
b{color:#7241bd;letter-spacing:2px}h1{margin:6px 0;font-size:clamp(24px,4vw,40px)}
p{color:#665d75;margin:4px 0 22px}input,select{background:white;border:1px solid #ddd6e8;padding:11px;border-radius:8px;color:inherit;font:inherit}
nav{display:flex;gap:8px;flex-wrap:wrap}input{flex:1;min-width:130px}
section{overflow:auto;border:1px solid #e9e4ef;border-radius:12px;max-height:65vh}
table{width:100%;white-space:nowrap;background:white;border-spacing:0;font-variant-numeric:tabular-nums}
td,th{padding:10px 16px;text-align:right;border-bottom:1px solid #f1eef7}
td:first-child,th:first-child,td:nth-child(2),th:nth-child(2){text-align:left}td:first-child{font-weight:650;color:#5c2a9c}
th{position:sticky;top:0;background:#ebe5f6}aside{margin:15px 0 8px;color:#674696}small{display:block;margin-top:12px}
</style>
<b>VIOLET / OCR</b><h1>작품 소재 태그 후보</h1>
<p>작품 수는 해당 표현이 한 번이라도 나온 작품 수입니다. 실제 소재로 확인된 작품 수와는 다릅니다.</p>
<nav><input id="query" placeholder="후보 검색" aria-label="후보 검색"><select id="cat" aria-label="분류"><option value="">전체 분류</option></select>
<select id="state" aria-label="검토 결과"><option value="both">두 번 선택</option><option>일치</option><option>분류 차이</option><option>보류</option><option value="">1차 전체</option></select>
<select id="order" aria-label="정렬"><option value="score">후보 점수순</option><option value="works">작품 수순</option><option value="repeated_works">반복 작품 수순</option><option value="term">가나다순</option></select></nav>
<aside id="count"></aside><section><table><thead><tr><th>표현</th><th>분류 (1차 → 2차)</th><th>작품 수</th><th>등장 횟수</th><th>2회 이상 나온 작품</th><th>검토 결과</th></tr></thead><tbody id="list"></tbody></table></section>
<small>같은 모델로 두 번 검토했습니다. ‘분류 차이’는 두 번 선택됐지만 분류가 달랐던 표현입니다. ‘보류’는 1차에서만 선택된 표현입니다.</small>
<script>
const rows=DATA, el=id=>document.getElementById(id);
for(const name of new Set(rows.flatMap(r=>[r.category,r.second_category]).filter(Boolean)))el('cat').add(new Option(name,name));
function render(){
 const [q,c,s,o]=['query','cat','state','order'].map(id=>el(id).value.trim());
 const a=rows.filter(r=>r.term.includes(q)&&(!c||r.category===c||r.second_category===c)&&(!s||(s==='both'?r.review!=='보류':s===r.review)));
 a.sort((x,y)=>o==='term'?x.term.localeCompare(y.term,'ko'):y[o]-x[o]);
 el('count').textContent=a.length.toLocaleString()+'개 표시 / 1차 후보 '+rows.length.toLocaleString()+'개';
 el('list').replaceChildren();
 for(const r of a){let tr=el('list').insertRow();for(const v of [r.term,r.review==='분류 차이'?r.category+' → '+r.second_category:r.category,+r.works,+r.hits,+r.repeated_works,r.review])tr.insertCell().textContent=v.toLocaleString('ko-KR')}
 document.querySelector('section').scrollTop=0;
}
document.querySelector('nav').oninput=render;render();
</script></html>"""
(OUT / 'index.html').write_text(page.replace('DATA',json.dumps(rows,ensure_ascii=False).replace('<','\\u003c')))

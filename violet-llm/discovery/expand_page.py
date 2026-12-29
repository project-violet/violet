"""Self-contained, local text-only expansion review."""
from html import escape
from typo_expand import DEST,records
import json
def build():
    rows=list(records(DEST/'additions.csv'))
    totals=json.loads((DEST/'evaluation.json').read_text())
    names={'short':'두 글자','multi':'한 음절의 자모 2개','double':'두 음절의 자모 2개','missing':'글자 누락','inserted':'글자 삽입'}
    page="""<!doctype html><html lang="ko"><meta charset=utf-8><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>추가 복구 검토 · Violet</title><style>
    body{background:#f6f7fa;color:#242938;font:16px/1.6 system-ui,sans-serif;margin:auto;padding:24px;max-width:980px;word-break:keep-all}
    h1{font-size:26px;margin-bottom:0}details,section{border:1px solid #dce1ea;background:white;padding:14px 18px;border-radius:12px;margin:10px 0}
    summary{cursor:pointer}small{font-size:13px;color:#556278}b{color:#006458}span{display:inline-block;min-width:245px}
    p{overflow-wrap:anywhere;word-break:normal}section{background:#e0f4ee}a{color:#14588b}
    </style><h1>OCR 태그 추가 검토</h1>"""
    page+=f"""<section><b>{totals['changed_works']}편에 {len(rows)}건 추가</b>　배정 {totals['before']['assigned']:,} → {totals['after']['assigned']:,}　고유 태그 {totals['before']['unique']:,} → {totals['after']['unique']:,}</section>
    <p>저장된 OCR 대사를 근거로 검토한 결과다. 원본 이미지와 대조하지 않았다. Qwen은 제안 단어를 보지 않고 표시한 구간을 교정했다. 빈 답변은 모델이 해당 구간을 건너뛴 경우다.</p>
    <small>항목을 펼치면 OCR 대사가 나온다. 성인용 표현이 포함될 수 있다.　<a href="additions.csv">추가 목록</a>　<a href="by-work.json">1,000편 결과</a></small>"""
    for r in sorted(rows,key=lambda r:(list(names).index(r['kind']),r['tag'])):
        page+=f"""<details><summary><span>{escape(r['word'])} → <b>{escape(r['tag'])}</b></span>
        <small>{names[r['kind']]}　·　작품 {r['work_id']}　·　{r['page']}쪽 {r['line']}행</small></summary>
        <p>{escape(r['quote'])}</p><small>Qwen 구간 교정　{escape(r['llm']) or '답변 없음'}</small></details>"""
    (DEST/'index.html').write_text(page+'</html>')
if __name__=='__main__':build()

"""Small, auto-refreshing, local-only progress view for the long dictionary run."""
from contextlib import closing
from html import escape
import fcntl, time
from lex_scale import ROOT,read

STAGES={'classify':'원문 1차 분류','recheck':'태그 제안 재확인','spelling-pairs':'철자 후보 쌍 판정',
        'spelling-copy':'표기 복원안 생성','spelling-verify':'복원안 재확인','embedding':'관계 후보 발굴',
        'graph-forward':'관계 판정','graph-reverse':'순서 교환 판정','graph-direction':'상하위 방향 검토','done':'사전 생성 완료'}

def render(active):
    st=read(ROOT/'status.json')
    key=st['stage']
    done=key=='done'
    heading=STAGES.get(key,key)
    if not active and not done:heading+=' · 실행 중단'
    if done:
        summary=read(ROOT/'summary.json')
        counts=summary['requests']
        labels=summary['votes']
    else:
        import sqlite3
        with closing(sqlite3.connect(ROOT/'progress.sqlite')) as db:
            db.execute('pragma query_only=ON')
            counts=dict(db.execute('select stage,count(*) from cache group by stage'))
            labels=dict(db.execute("select j.value,count(*) from cache c,json_each(c.answer) j where c.stage='classify' group by j.value"))
    total=st.get('total') or 1
    n=total if done else st.get('completed',0)
    eta=st.get('eta')
    status='예상 시간 계산 중'
    if eta is not None:status=f'현재 단계 약 {(eta+59)//60:,}분 남음'
    if done:
        status=f'대표 태그 {summary["concepts"]:,}개　·　<a href="index.html">검색 사전 열기 →</a>'
    elif not active:status='마지막 저장 지점'
    filename=ROOT/'progress.html'
    refresh='<meta http-equiv="refresh" content="30">' if active and not done else ''
    cards=''.join(f'<section>{k}<strong>{labels.get(c,0):,}</strong></section>' for c,k in [('T','태그 제안'),('V','오타 의심'),('F','파편'),('U','보류')])
    table=''.join(f'<tr><td>{STAGES[k]}</td><td>{v:,}</td></tr>' for k,v in counts.items())
    tmp=filename.with_suffix('.tmp')
    tmp.write_text(f'''<!doctype html><html lang="ko"><meta charset="utf-8">{refresh}
    <meta name="viewport" content="width=device-width, initial-scale=1"><title>Violet · 상위 10만 표현</title>
    <style>body{{font:15px/1.6 system-ui;color:#23223b;max-width:770px;margin:7vh auto;background:#f6f6fb;padding:0 5vw}}
    article,section{{border-radius:16px;padding:18px;background:white;border:1px solid #e5e4ed}}
    section{{flex:auto;min-width:92px}}div{{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0}}
    strong{{font-size:24px;display:block}}progress{{width:100%;accent-color:#6347c9}}a,b{{color:#6747b1}}small,p{{color:#62657d}}
    h2{{font-size:18px;margin:0}}table{{width:100%}}td,th{{padding:6px 0;border-bottom:1px solid #eee;text-align:left}}td+td,th+th{{text-align:right}}</style>
    <b>Violet　/　로컬 35B</b><h1>OCR 사전 · 상위 10만 표현</h1>
    <article><h2>{escape(heading)}</h2><progress value="{n}" max="{total}"></progress>
    {n:,} / {total:,}　·　{status}</article>
    <h3>1차 분류　{sum(labels.values()):,} / 100,000개</h3><div>{cards}</div>
    <p>1차 태그 제안에는 기존 표기와 재검토 대상이 함께 들어 있어. 신규 수록 건수는 사전 생성 후에 확인할 수 있어.</p>
    <article><table><tr><th>단계</th><th>저장한 모델 응답</th></tr>{table}</table></article>
    <p>{time.strftime('%m월 %d일 %H:%M:%S')} 기준　·　실행 중 30초마다 새로고침</p></html>''')
    tmp.replace(filename)
    return done

if __name__=='__main__':
    with (ROOT/'runner.lock').open() as f:
        while True:
            active=True
            try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:pass
            else:active=False
            if render(active) or not active:break
            time.sleep(30)

"""Run the fixed dictionary stages on 100k ranked expressions. Restart-safe."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import closing
import csv, hashlib, json, random, signal, sqlite3, sys, time
from pathlib import Path
from lex_prepare import DATA, DEFAULT, SURVEY, compact, digest, read, phonetic
from lex_runtime import mapped_server, MODEL
from lex_judge import body, CLASSIFY
from lex_stage3 import single, refine
from tag_engine import readonly

ROOT=DEFAULT/'lex-100k'
BASE=DEFAULT/'lex-dictionary/lexicon.sqlite'
N=100000
SLOTS=6
SEED=100006

def save(name,data):
    dest=ROOT/name
    tmp=dest.with_suffix(dest.suffix+'.tmp')
    tmp.write_text(compact(data))
    tmp.replace(dest)

def prepare():
    with closing(readonly(BASE)) as db:
        forms=dict(db.execute('select word,tag from lookup'))
    idx={k for t in set(forms.values()) for k in phonetic(t)}
    nouns=set()
    with (SURVEY/'noun-ranks.tsv').open() as f:
        for line in f:
            i,t=line.split()
            if int(i)>N:break
            nouns.add(t)
    rows={}
    with (DATA/'ranked.tsv').open() as f:
        assert next(f).split()==['score','term','works','hits','repeated_works']
        for i,line in enumerate(f,1):
            if i>N:break
            _,t,w,h,r=line.split()
            rows[t]=[i,int(w),int(h),int(r),forms.get(t,''),t in nouns,any(k in idx for k in phonetic(t))]
    assert len(rows)==N
    meta=dict(n=N,seed=SEED,model=MODEL,source=digest(BASE),known=sum(bool(r[4]) for r in rows.values()),
              nouns=len(nouns),input=hashlib.sha256(compact(rows).encode()).hexdigest())
    if (ROOT/'input.json').exists() and meta!=read(ROOT/'input.json'):
        raise RuntimeError('Changed baseline, input or classifier')
    save('input.json',meta)
    save('ranked.json',rows)
    print(meta,flush=True)
    return rows

def signature(req):
    return hashlib.sha256(compact([MODEL,'general-b13729-cp4',req]).encode()).hexdigest()

def decode(ch,kind):
    raw=ch['message']['content']
    if isinstance(kind,tuple):
        codes,n=kind
        obj=json.loads(raw)
        if ch['finish_reason']!='stop' or set(obj)!=set(map(str,range(n))) or any(x not in list(codes) for x in obj.values()):
            raise ValueError('Broken batch')
        return [obj[str(i)] for i in range(n)]
    if kind in ('margin','bit') and raw not in ['0','1']:raise ValueError('Broken binary response')
    if kind=='margin':
        lp={v['token']:v['logprob'] for v in ch['logprobs']['content'][0]['top_logprobs']}
        return [raw,round(lp['1']-lp['0'],4)]
    return raw

def batches(items,prompt,codes):
    for i in range(0,len(items),24):
        batch=items[i:i+24]
        yield body(prompt,codes,batch),(codes,len(batch))

class Runner:
    def __init__(self,db,post):
        self.db=db
        self.post=post
        db.executescript('''pragma journal_mode=WAL;
          create table if not exists cache(sig text primary key, stage text, answer text, sec real, usage text);
          create table if not exists times(stage text, started real, sec real, completed int);''')

    def fetch(self,slot,req,kind):
        start=time.monotonic()
        for attempt in range(3):
            try:
                res=self.post('/v1/chat/completions',dict(req,id_slot=slot))
                return decode(res['choices'][0],kind),time.monotonic()-start,res.get('usage',{})
            except (ValueError,KeyError,OSError,IndexError) as e:
                print('Retry',slot,str(e)[:140],flush=True)
                if attempt==2:raise
                time.sleep(1+attempt)

    def run(self,stage,jobs,total):
        db=self.db
        start=last=time.time()
        count=hits=0
        iterator=enumerate(jobs)
        results=[None]*total
        def status():
            elapsed=time.time()-start
            rate=count/max(.001,elapsed)
            row=dict(stage=stage,completed=count+hits,total=total,cache=hits,
                     sec=round(elapsed,2),rate=round(rate,4),eta=round((total-count-hits)/rate) if rate else None)
            print(compact(row),flush=True)
            save('status.json',row)
        status()
        with ThreadPoolExecutor(max_workers=SLOTS) as pool:
            pending={}
            def feed(slot):
                nonlocal hits
                for i,(req,kind) in iterator:
                    sig=signature(req)
                    hit=db.execute('select answer from cache where sig=?',(sig,)).fetchone()
                    if hit:
                        results[i]=json.loads(hit[0])
                        hits+=1
                        continue
                    pending[pool.submit(self.fetch,slot,req,kind)]=(i,sig,slot)
                    break
            for slot in range(SLOTS):feed(slot)
            try:
                while pending:
                    done,_=wait(pending,return_when=FIRST_COMPLETED)
                    for future in done:
                        i,sig,slot=pending.pop(future)
                        ans,sec,usage=future.result()
                        results[i]=ans
                        db.execute('insert or ignore into cache values(?,?,?,?,?)',(sig,stage,compact(ans),sec,compact(usage)))
                        db.commit()
                        count+=1
                        if (ROOT/'STOP').exists():raise SystemExit('Stopped on request')
                        feed(slot)
                    if time.time()-last>=30 or count<=SLOTS:
                        status()
                        last=time.time()
            finally:
                if count:
                    db.execute('insert into times values(?,?,?,?)',(stage,start,time.time()-start,count))
                    db.commit()
        assert hits+count==total and None not in results
        status()
        return results

    def batch(self,stage,items,prompt,codes):
        chunks=self.run(stage,batches(items,prompt,codes),(len(items)+23)//24)
        data=[v for chunk in chunks for v in chunk]
        assert len(data)==len(items)
        return data

def classify(run,rows):
    words=list(rows)
    random.Random(SEED).shuffle(words)
    labels=run.batch('classify',words,CLASSIFY,'TVFU')
    data={t:dict(base=k) for t,k in zip(words,labels)}
    save('first.json',data)
    check=[t for t in words if data[t]['base']=='T']
    votes=run.run('recheck',((single(t,True),'margin') for t in check),len(check))
    for t,(bit,score) in zip(check,votes):data[t].update(check=bit,margin=score)
    for row in data.values():row.update(refine(row))
    save('stage3.json',data)
    return data

def main():
    import fcntl
    ROOT.mkdir(exist_ok=True)
    with (ROOT/'runner.lock').open('a') as lock, closing(sqlite3.connect(ROOT/'progress.sqlite')) as db:
        fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (ROOT/'STOP').exists():raise SystemExit('STOP file present')
        rows=prepare()
        from lex_scale_candidates import sample
        sample(rows)
        with mapped_server(ROOT,slots=SLOTS,checkpoints=4) as post:
            run=Runner(db,post)
            data=classify(run,rows)
            from lex_scale_review import generate
            generate()
            from lex_scale_finish import repair
            repair(run,rows,data)
        from lex_scale_finish import graph, export
        graph(db,rows,data)
        export()
        # Preserve a readable closed snapshot even with older system SQLite.
        db.execute('pragma wal_checkpoint(TRUNCATE)')
        db.execute('pragma journal_mode=DELETE')
        from lex_scale_progress import render
        render(False)

if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    main()

"""Align blinded and previous reviews, then evaluate bidirectional consistency."""
from review_inputs import REVIEW as REVIEW_DIR
from pathlib import Path
from collections import Counter
import csv, hashlib
from lex_graph import ROOT, VECTORS, OLD, S3, S4, PLAN, MODEL, PROMPT, CODES, digest, pair, reverse, read, save
from lex_graph_direction import implication,eligible

REVIEW=REVIEW_DIR.joinpath('lex_graph_review.tsv')
FRESH=('new','vector','suffix')


def labels(name,file):
    path=ROOT/file
    content=(REVIEW_DIR/name).read_text().splitlines()
    if digest(path) not in content[0]:raise ValueError('Changed blind labels')
    data=[s.split() for s in path.read_text().splitlines()]
    votes={}
    for line in content:
        if line.startswith('#') or not line.strip():continue
        label,*ids=line.split()
        assert label in list(CODES)
        for i in map(int,ids):
            if i in votes or not 0<=i<len(data):raise ValueError(i)
            votes[i]=label
    return {(a,b):votes.get(int(i),'U') for i,a,b in data}


def review():
    out={}
    for line in REVIEW.read_text().splitlines():
        if line.startswith('#') or not line:continue
        k,a,b=line.split('\t')
        if k not in ('syn','broader','related') or a==b or pair(a,b) in out:raise ValueError(line)
        out[pair(a,b)]=(k,a,b)
    return out


def authorize(a,b,ref,fwd,rev,permission):
    if not permission or not (ref==fwd==rev):return False
    k,source,target=permission
    if pair(a,b)!=pair(source,target):return False
    return ref=={'syn':'S','broader':'B' if a==source else 'A','related':'R'}[k]


def records(scored=True):
    meta=read(ROOT/'manifest.json')
    for p,k in [(OLD/'lexicon.sqlite','source'),(S3/'comparison.csv','stage3'),(S4/'reviewed.json','stage4'),
                (PLAN,'plan'),(ROOT/'pairs.json','pairs'),(ROOT/'blind.txt','blind')]:
        assert meta[k]==digest(p)
    refs=labels('lex_graph_labels.txt','blind.txt')
    refs.update(labels('lex_graph_extra_labels.txt','extra.txt'))
    for r in read(VECTORS/'results.json'):
        if not r['truth']:
            a,b=r['a'],r['b']
            assert (a,b) not in refs and (b,a) not in refs
            refs[a,b]=r['ref']
    data=read(ROOT/'pairs.json')+read(ROOT/'extra.json')
    assert len(data)==len({pair(p['a'],p['b']) for p in data})==len(refs)+74
    rights=review()
    if scored:
        sig=read(ROOT/'inference.json')
        assert sig['model']==MODEL and sig['prompt']==hashlib.sha256(PROMPT.encode()).hexdigest()
        assert sig['pairs']==meta['pairs'] and sig['extra']==digest(ROOT/'extra.json')
        assert sig['votes']==digest(ROOT/'votes.json')
        votes=read(ROOT/'votes.json')
        assert len(votes)==len(data)
        check=read(ROOT/'directions.json')
        assert all(check[k]==sig[k] for k in ['pairs','extra','votes'])
        second=check['answers']
    missing=set(rights)
    for i,p in enumerate(data):
        a,b=p['a'],p['b']
        if p['source']!='control':
            p['ref']=refs[a,b] if (a,b) in refs else reverse(refs[b,a])
        perm=rights.get(pair(a,b))
        if perm:
            missing.discard(pair(a,b))
            if p['source']=='control' or not authorize(a,b,p['ref'],p['ref'],p['ref'],perm):
                raise ValueError(('Review disagreement',a,b,p['ref'],perm))
        if scored:
            p.update(votes[i])
            p['both']=p['forward'] if p['forward']==p['reverse'] else '-'
            p['apply']=list(perm) if authorize(a,b,p['ref'],p['forward'],p['reverse'],perm) else []
            p['route']='양방향' if p['apply'] else ''
            assert eligible(p)==(str(i) in second)
            answers=second.get(str(i),{})
            p['direction']=implication(**answers) if answers else ''
            if (not p['apply'] and perm and perm[0]=='broader' and
                    authorize(a,b,p['ref'],p['direction'],p['direction'],perm)):
                p['apply']=list(perm)
                p['route']='포함 검사'
    if missing:raise ValueError(('Review outside sample',missing))
    return data


def score(items):
    out=dict(n=len(items),agree=sum(r['both']!='-' for r in items),applied=Counter(r['apply'][0] for r in items if r['apply']))
    out['direction']=dict(tested=sum(bool(r['direction']) for r in items),
                          proposed=sum(r['direction'] in ('A','B') for r in items),
                          matched=sum(r['direction']==r['ref'] and r['ref'] in 'AB' for r in items),
                          existing=sum(r['ref'] in 'AB' and bool(r['direction']) for r in items),
                          added=sum(r['route']=='포함 검사' for r in items))
    for k in ('forward','reverse','both'):
        metrics={}
        for code,classes in [('syn','S'),('hierarchy','AB'),('related','R'),('variant','V')]:
            hits=[r for r in items if r[k] in classes]
            metrics[code]=dict(proposed=len(hits),matched=sum(r['ref']==r[k] for r in hits),
                               reference=sum(r['ref'] in classes for r in items))
        metrics['separate_as_syn']=sum(r['ref']=='D' and r[k]=='S' for r in items)
        out[k]=metrics
    return out


def export():
    rows=records()
    stats={}
    for name,groups in [('control',['control']),('prior',['prior']),('fresh',FRESH),('extra',['extra']),('all',FRESH+('prior','extra'))]:
        stats[name]=score([p for p in rows if p['source'] in groups])
    stats['coverage']={k:dict(found=sum(p['found'] for p in rows if p['source']=='control' and p['ref'] in k),
                              n=sum(p['source']=='control' and p['ref'] in k for p in rows)) for k in ('S','AB','R','D')}
    stats['meta']=read(ROOT/'manifest.json')
    stats['inference']=read(ROOT/'inference.json')
    stats['inference']['direction_sec']=read(ROOT/'directions.json')['seconds']
    save('evaluated.json',rows)
    save('summary.json',stats)
    with (ROOT/'comparison.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        for r in rows:writer.writerow(dict(r,apply=' | '.join(r['apply'])))
    return stats

if __name__=='__main__':
    for name,s in export().items():
        if 'both' in s:print(name,s['n'],s['agree'],s['applied'],s['both'])

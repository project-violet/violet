"""Queue only unreviewed tag proposals. Keep the hidden audit separate."""
from review_inputs import REVIEW as REVIEW_DIR
import argparse
from lex_scale import ROOT, read, digest
from lex_scale_export import editorial
from pathlib import Path

LABELS=REVIEW_DIR.joinpath('lex_scale_tags.txt')
LIST=ROOT/'queue.txt'
PAGE=500

def generate():
    rows=read(ROOT/'ranked.json')
    votes=read(ROOT/'stage3.json')
    seen,_,_=editorial(rows)
    words=sorted((t for t,r in rows.items() if not r[4] and votes[t]['pred']=='T' and t not in seen),
                 key=lambda t:(len(t),t[::-1]))
    text=''.join(w+'\n' for w in words)
    if LIST.exists() and LIST.read_text()!=text:raise ValueError('Changed queue')
    LIST.write_text(text)
    if not LABELS.exists():LABELS.write_text('# '+digest(LIST)+'\n')
    print('terms',len(words),'pages',(len(words)+PAGE-1)//PAGE,'sha',digest(LIST))

def reviewed():
    if not LABELS.exists():return {}
    words=LIST.read_text().splitlines()
    lines=LABELS.read_text().splitlines()
    if digest(LIST) not in lines[0]:raise ValueError('Queue changed')
    out={}
    for line in lines:
        if not line.strip() or line.startswith('#'):continue
        page,*yes=line.split()
        i=int(page)*PAGE
        chunk=words[i:i+PAGE]
        if not chunk or set(chunk)&out.keys():raise ValueError(page)
        labels=set()
        for entry in yes:
            first,_,last=entry.partition('-')
            for j in range(int(first),int(last or first)+1):
                if j<0 or j>=len(chunk) or j in labels:raise ValueError((page,j))
                labels.add(j)
        out.update({w:'T' if j in labels else 'X' for j,w in enumerate(chunk)})
    return out

def show(page):
    words=LIST.read_text().splitlines()[page*PAGE:(page+1)*PAGE]
    for j in range(0,len(words),10):
        print(' '.join(f'{k} {w}' for k,w in enumerate(words[j:j+10],j)))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('page',type=int,nargs='?')
    args=parser.parse_args()
    if args.page is None:generate()
    else:show(args.page)
    r=reviewed()
    print('reviewed',len(r),'T',sum(k=='T' for k in r.values()))

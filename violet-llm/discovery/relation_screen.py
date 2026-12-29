"""Exploratory prioritization only. Preserve every rejected pair for review."""
def fragment(t,tags):
    pieces=('는','은','이','가','을','를','에','도','의','한','고','던','면','과','와','로','서','지','나','요','다','라','게','사','아','자','오','리','에서','으로','에게','처럼','해서','하는','있는','적으로')
    return any(t.startswith(s) and len(t)-len(s)>=2 and t[len(s):] in tags for s in pieces)

def screen(row,tags):
    if min(row['examples'])<2:return False
    if any(fragment(row[key],tags) and not row['counts'][i] for i,key in enumerate(('a','b'))):return False
    return True

def prioritize():
    from relation_prepare import OUT,ROOT,read,save,readonly
    db=readonly(ROOT/(read(ROOT/'summary.json')['version']+'.sqlite'))
    aliases={r[0] for r in db.execute('select word from form join concept on concept.id=form.concept where word!=name')}
    known={tuple(sorted(x)) for x in db.execute('select a.name,b.name from relation join concept a on src=a.id join concept b on dst=b.id')}
    tested={tuple(sorted((p['a'],p['b']))) for p in read(OUT/'pilot.json')}
    tags=dict(read(OUT/'tags.json'))
    freq=read(OUT/'freq.json')
    context=read(OUT/'context.json')
    def rank(t):
        if len(context[t])<2 or not freq.get(t) and fragment(t,tags):return 0
        return 2 if freq.get(t) else 1
    ranks={t:rank(t) for t in tags}
    stats=dict(tested=0,known=0,low=0,unseen=0,priority=0)
    queue=[]
    for a,b,signals in read(OUT/'pool.json'):
        if (a,b) in tested:group='tested'
        elif (a,b) in known or a in aliases or b in aliases:group='known'
        elif not min(ranks[a],ranks[b]):group='low'
        elif max(ranks[a],ranks[b])==1:group='unseen'
        else:
            group='priority'
            queue.append([a,b,signals])
        stats[group]+=1
    save('queue.json',sorted(queue,key=lambda r:(-len(r[2]),-r[2].get('vector',0))))
    save('queue-summary.json',stats)
    print(stats)
if __name__=='__main__':prioritize()

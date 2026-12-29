from tune_free import T,json
yes={4,12,14,15,21,26,32,33,37,38,44,46,48,49,52,53,55,64,67,69,74,76,78,80,81,83,84,85,88,89,92,94,98,99}
unknown={3,6,8,11,16,19,25,30,34,35,39,40,41,42,50,56,59,61,63,65,66,72,79,86,87,95,100}
assert not yes&unknown
if __name__=='__main__':
    rows=json.loads((T/'comparison.json').read_text())
    assert len(rows)==200 and not {r['work'] for r in rows[:100]}&{r['work'] for r in rows[100:]}
    for i,r in enumerate(rows[100:],1):
        r['verdict']='근거충분' if i in yes else '불명' if i in unknown else '기각'
    from collections import Counter
    for s in [rows[:100],rows[100:]]:
        for k in ['old','strict']:
            print(k,Counter(r['verdict'] for r in s if r[k]))
    for cp in [0,4]:
        a=json.loads((T/f'cache{cp}.json').read_text())[1:]
        print(cp,{k:round(sum(x[k] for x in a)/len(a),2) for k in ['ms','prefill','tokens','cached']})
    (T/'scored.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))

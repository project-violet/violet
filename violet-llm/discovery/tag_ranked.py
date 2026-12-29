"""Rank verified evidence without deleting long-tail proposals."""
from tag_pages_merge import assess
from functools import lru_cache
import re

@lru_cache(maxsize=1)
def registered():
    from tag_engine import DEFAULT,readonly
    from contextlib import closing
    with closing(readonly(DEFAULT/'engine.sqlite')) as db:
        return {t for t, in db.execute("select word from form where kind not in ('legacy','spelling')")}

def rank(r):
    if not assess(r):return 'review'
    if r['both'] and r['verified']:return 'priority'
    if r['both'] or r['source']=='D' and r['verified']:return 'standard'
    t=r['tag']
    if r['source']=='D' or r['verified']:
        if re.search('(?:해줘|할까|싶어|라면|시켜|[?？])',r['evidence']):return 'wide'
        if t in registered() or t[-2:] in registered() or t[-3:] in registered():
            return 'standard'
        return 'wide'
    return 'review'

def organize(records):
    out={'priority':[],'standard':[],'wide':[],'review':[]}
    for r in records:
        out[rank(r)].append(r)
    return out

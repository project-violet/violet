"""Post-build conservation checks and diagnostics for the top 100k."""
from lex_scale import *
from lex_scale_export import validate
from lex_scale_review import reviewed

def verify():
    root=ROOT
    stats=read(root/'summary.json')
    assert stats['source']==digest(BASE)
    with closing(readonly(root/'lexicon.sqlite')) as db,closing(readonly(BASE)) as old:
        validate(db)
        for table in ('lookup','link','occurrence'):
            assert set(old.execute('select * from '+table))<=set(db.execute('select * from '+table))
        before=dict(old.execute('select word,tag from lookup'))
        after=dict(db.execute('select word,tag from lookup'))
        assert sum(after[t]==t for t in after)==stats['concepts']
        assert len(after)-len(before)==stats['new_words']+stats['spellings']
        assert len(after.keys()-before.keys())==db.execute('select count(*) from additions').fetchone()[0]
        assert not db.execute("select 1 from candidates where review=''").fetchone()
        assert db.execute("select count(*) from candidates").fetchone()[0]==stats['new_candidates']
        assert not db.execute("select 1 from evidence where state='신규 표기' and json_array_length(spelling_candidates) != 1").fetchone()
        assert not db.execute('select 1 from lookup where tag not in (select tag from concept where active)').fetchone()
        assert not db.execute('select 1 from evidence e left join lookup l using(word) where e.resolved is not l.tag').fetchone()
        raw=list(db.execute('select word,rank,works,hits,repeated_works,prior from ranked order by rank'))
        with (DATA/'ranked.tsv').open() as f:
            next(f)
            for i,record in enumerate(raw,1):
                _,w,n,h,r=next(f).split()
                assert record==(w,i,int(n),int(h),int(r),before.get(w,''))
        assert len(raw)==N
        assert after['러브레터']=='연애편지' and after['헬기']=='헬리콥터'
        assert after['사내연애']=='사내연애' and after['악역영애']=='악역영애'
        assert after['의봇누나']=='의붓누나' and after['불꼬놀이']=='불꽃놀이'
        assert after['여친']!=after['전여친'] and after['감기']!=after['금기'] and after['군의사']!=after['군사']
        assert after['임신']=='임신' and db.execute("select works from occurrence where word='임신'").fetchone()==(24395,)
        assert len(reviewed())==db.execute("select count(*) from evidence where cohort='screen'").fetchone()[0]
        print('cohorts',db.execute( "select cohort,count(*),sum(candidates.review='T') from candidates join evidence using(word) group by cohort" ).fetchall())
        print('bands',db.execute("select (rank-1)/20000,count(*),sum(prior=''),sum(prior='' and stage3='T'),sum(state in ('신규 대표어','신규 동의어')),sum(state='신규 대표어') from ranked join evidence using(word) group by 1").fetchall())
        print('applied',db.execute("select route, json_extract(decision,'$[0]'),count(*) from proposal where state='확인' group by 1,2").fetchall())
        print('links',db.execute("select * from link where origin like '10만%' and (src in ('사내연애','가족여행','악역영애','게임회사','야구부원','담임교사','연애편지','여자농구부','수영선수','회복마법','남자배우') or dst in ('사내연애','악역영애','가족여행','연애편지'))").fetchall())
        print('Verified all inputs and prior lookups, links, occurrences and additions.')

if __name__=='__main__':verify()

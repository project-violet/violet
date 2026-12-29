from implicit_tags import *
# Require a specific relationship or action. Mere co-occurrence is insufficient.
CERTAIN={
 '교사':'담임|학생들이질문하러|선생과제자',
 '학교':'방과후.{0,6}(?:교실|학생회)|등교했|학생회.{0,16}교실|교실.{0,16}학생회',
 '가족':'엄마(?:랑|와|는|가|도|하고|의)?아빠|아빠(?:랑|와|는|가|도|하고|의)?엄마|아버지(?:랑|와|는|가|도|하고|의)?어머니|(?:엄마|어머니).{0,14}(?:아들|딸아이|자식)|(?:아들|내딸).{0,12}(?:엄마|어머니)|부모님.{0,12}엄마|(?:아버지|아빠).{1,20}(?:엄마|어머니)|(?:엄마|어머니).{1,20}(?:아버지|아빠)',
 '연인':'사귀(?:고있|게되|기시작|었다|어버렸)|(?:남친|여친|남자친구|여자친구)(?:과|와|랑|하고).{0,9}데이트',
 '남매':'(?:여동생.{0,16}오빠|오빠.{0,16}여동생|남동생.{0,16}누나|누나.{0,16}남동생)',
 '부부':'남편.{0,16}아내|아내.{0,16}남편|결혼.{0,14}남편|남편과결혼|유부녀.{0,16}남편|남편.{0,16}유부녀',
 '동급생':'같은반(?:의)?(?:학생|친구|여자|남자)|반친구(?:야|인|들|인데)',
 '출산':'(?:아기|아이|아들|딸)(?:을|를)?낳았|아이를낳고나서|아이가태어났',
 '촬영':'(?:사진|동영상|영상|카메라|비디오)(?:으로|로|을|를|도)?찍(?:었|어놨|어뒀|어왔|고있|었다)|찍은(?:사진|동영상|영상)|찍어온사진|녹화한영상|녹화중인',
 '협박':'약점을잡힌|사진.{0,22}(?:공개하|퍼뜨|퍼트|유포|시키는대로)',
 '직장인':'회사에서|업무.{0,7}출근|직장상사|야근.{0,25}(?:부장|상사)|신입사원',
 '병원':'입원한환자|병실에서|입원중|퇴원했',
 '목욕':'욕조에들어가|욕실에들어가.{0,12}(?:비누|바디워시)',
 '시험공부':'시험.{0,20}공부하|공부.{0,12}수능|고사공부를했',
 '야근':'늦게까지업무',
 '상사':'부하직원',
 '임신':'태아가.{0,8}커지',
}
BLOCK=re.compile('(?:번역|편집|역식|그려|전작|저번에는|줄거리|구매|본편|상상|농담|척하|이라면|라면|인척|꿈이|되고싶|고싶어|처럼|헤어졌|이혼|안사귀|아니야|아니라|기사용|게임속)')
def strict(r):
    q=r['quote'].replace(' / ',' ')
    return r['tag'] in CERTAIN and not BLOCK.search(q) and bool(re.search(CERTAIN[r['tag']],q))
def validation():
    from difflib import SequenceMatcher
    seen=set()
    def identify(r):
        q=r['quote'].split(' / ')
        return [re.sub('[^가-힣]','',s) for s in q if any(c in s for c in r['cues'])]
    def remember(r):
        forms=identify(r)
        old=any(s in seen for s in forms if len(s)>=5)
        seen.update(forms)
        return old
    for r in read_jsonl(DEST/'plans.jsonl'):remember(r)
    tests=[r for r in scan(True) if not remember(r)]
    pos=[r for r in tests if strict(r)]
    others=[r for r in tests if not strict(r)]
    rng=random.Random(209)
    rows=pos+rng.sample(others,min(len(others),45))
    rng.shuffle(rows)
    write_jsonl(DEST/'holdout.jsonl',rows)
    print('seen',len(tests),len(pos),len(rows),hashlib.sha256((DEST/'holdout.jsonl').read_bytes()).hexdigest())
if __name__=='__main__':validation()

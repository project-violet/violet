"""Re-check the shortlist in different batches, without exposing prior categories."""
import csv
import random
from concurrent.futures import ThreadPoolExecutor
import classify
from rank import OUT

STRICT = classify.PROMPT + """
이번에는 엄격하게 검수한다. 문맥이 없어도 이해되는 구체적인 작품 소재만 남긴다.
신체 부위 그 자체, 성별 그 자체, 인칭, 이름, 흔한 물건, 불완전한 복합어, 소유격이나 지시어가 붙은 표현, 어미, OCR 오류는 탈락시킨다.
개별 등장인물의 고유명사와 프랜차이즈 명칭은 탈락시킨다. 가급적 단수형을 채택한다. 사건과 장소, 관계와 직업을 구분한다."""
if __name__ == '__main__':
    with (OUT / 'selected.csv').open(encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    shuffled = rows.copy()
    random.Random(27).shuffle(shuffled)
    with ThreadPoolExecutor(4) as pool:
        batches = pool.map(lambda batch: classify.classify(batch, STRICT),
                           [shuffled[i:i+48] for i in range(0,len(rows),48)])
        second = {r['term']:r['category'] for batch in batches for r in batch}
    with (OUT / 'tags.csv').open('w',encoding='utf-8-sig') as f:
        w = csv.DictWriter(f,fieldnames=['category','term','works','hits','repeated_works','score','review','second_category'])
        w.writeheader()
        for row in rows:
            category = second.get(row['term'])
            review = '보류' if not category else '일치' if category == row['category'] else '분류 차이'
            w.writerow(dict(row,review=review,second_category=category or ''))
    print(len(second), 'selected twice from', len(rows))

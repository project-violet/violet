# 긴 표현 누락 탐색

[복합어 후보와 전체 작품 빈도](../outputs/discovery/engine/long-probe/compounds.csv) · [집계](../outputs/discovery/engine/long-probe/summary.json)

기존 works-1000/sample.tsv의 1,776편 595,188행에서 줄이나 비한글 경계를 넘지 않는 6~9음절 연속 문자열을 세었다. 표본은 시드 2712로 뽑고 짧은 작품과 OCR 내용이 중복되는 작품을 거른 것이다. 표본 수집의 기준은 sample_works.rs에 있다. 2편 이상에 보이는 문자열은 165,665종, 5편 이상은 12,985종, 30편 이상은 291종이다. 문장 조각과 번역자 문구가 섞여 있어 이 수치를 태그 개수로 쓸 수 없다.

최소 2편에서 발견된 표현 중 엔진의 기존 검색 표기에 없고 기존 대표어 둘의 연결로 정확히 분해되는 79개를 선별했다. 전체 원본 111,576편에서 이 79개만 다시 검색했다. 표본 외 편수는 전체 편수에서 처음 발굴한 표본 내 편수를 뺀 값이다. 작품 ID가 다르면 판본 차이를 그대로 센다. 사전의 표현을 조합한 결과에는 반복 표현이나 활용형도 포함된다. 독립적인 의미, 작품 내 소재 여부, 다른 짧은 검색어와의 의미 중복은 판정하지 않았다. 전체 긴 표현 중 적합한 태그의 비율은 추정할 수 없다.

기존 결과 재현 순서는 아래와 같다. 각 길이를 따로 세고 원본은 순차적으로 읽는다.

```sh
OUT=../outputs/discovery/engine/long-probe
mkdir -p "$OUT"
rustc --edition 2021 -O long_probe.rs -o "$OUT/probe"
"$OUT/probe" ../outputs/discovery/works-1000/sample.tsv > "$OUT/terms.tsv"
python3 -B long_probe.py
python3 -B long_probe_test.py
rustc --edition 2021 -O long_probe_check.rs -o "$OUT/check"
"$OUT/check" ~/Downloads/merged-0.fscm "$OUT/candidates.txt" > "$OUT/counts.tsv"
python3 -B long_probe.py
```

전체 검색은 73초가 걸렸다. 79개 중 47개가 30편 이상에서 발견됐다. 고등학교졸업 257편, 근육트레이닝 158편, 경기용수영복 119편, 야구부매니저 48편, 청순파아이돌 34편 등 기존 원천 표현의 길이 상한을 넘는 검색 후보가 있다. 거짓말거짓말도 653편에 나오므로 반복을 제거하고 복합어의 의미를 따로 검토해야 한다. 분해 예시는 사전상 가능한 첫 번째 분할이며 문법적으로 올바른 형태소 경계라는 보장은 없다.

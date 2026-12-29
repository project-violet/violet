# OCR 태그 표준화 실험

discovery 폴더에서 기존 engine.sqlite와 세 표본의 by-work.json을 읽는다. 원본은 변경하지 않는다.

```sh
python3 -B tag_normalize.py
python3 -B tag_normalize_report.py
python3 -B -m unittest discover
```

결과는 ../outputs/discovery/engine/normalized 아래에 있다. index.html에서 대표어, 별칭 또는 작품 번호를 검색한다. 하위 태그 포함은 선택 사항이다. 검토 후보의 두 표기는 병합 방향을 뜻하지 않는다.

- final은 기존 1,000편의 최종본, v3는 같은 1,000편의 이전 결과다. recent는 보류를 포함한 최근 36편으로 다른 표본과 일부 중복된다.
- summary.json의 version과 같은 이름의 SQLite에 original 원본과 순서, mapped 변환 과정, assignment 작품별 대표 태그를 둔다. 같은 작품에서 합쳐지면 가장 높은 등급을 표시하며 원래 등급과 근거는 original.payload 및 level에 남긴다. by-work.json의 id는 자바스크립트 정밀도 손실을 피하려고 문자열로 내보낸다. 대표 이름이 바뀌면 ID도 바뀔 수 있다.
- tag_aliases.tsv의 세 칸은 탭으로 구분한다. alias는 대표어와 공백으로 나눈 별칭, particle은 접미 표현과 해당 표현을 떼도 되는 단어 목록이다. broader는 상위어와 하위어, related는 연관어, distinct는 구분할 단어를 기록한다. 관계는 태그를 추가하지 않는다.
- 기존 사전의 legacy와 spelling은 검토 대상으로만 사용한다. 자모 한 개 차이도 후보로만 제시한다. 승인할 쌍을 규칙에 기록하고 다시 생성하면 모델 재추론 없이 반영된다. 검토 대상은 모든 동의어를 포괄하지 않는다.
- 이 HTML과 메모리 기반 생성기는 표본 검사용이다. 대규모 적용 시 SQLite에 작품별로 나눠 입력하고 검색 결과만 읽도록 변경해야 한다.

# OCR에서 태그 후보 찾기

[독립 태그 엔진과 검증 결과](engine.md) · [로컬 탐색기](../outputs/discovery/engine/index.html)

[실험 기반 운영 설계안과 1,000편 재현 결과](architecture.md)

[작품 1,000편 태깅과 검산 방법](work-tags.md) · [작품별 태그와 OCR 근거](../outputs/discovery/works-1000/index.html) · [10만 후보 검토](../outputs/discovery/100k-turbo/index.html)

기존 태그나 검색어 목록 없이 FSCM 한 파일을 읽는다. 원문 필드가 비어 있으면 Violet의 두벌식 복원기를 쓴다. 옛 인덱스에서는 띄어쓰기와 일부 받침이 손실된다. 같은 작품 ID의 여러 줄은 하나의 작품으로 세고, 다른 ID의 중복 판본은 별도로 센다.

[출력 형식과 MTP 비교](benchmark.md)에 따라 기존 8개 범주의 한글 키 JSON과 MTP 꺼짐을 기본으로 유지한다.

이 디렉터리에서 Rust와 Python 3.9 이상으로 실행한다. 결과는 violet-llm/outputs/discovery에 쓴다. 운영 DB에 쓰지 않는다.

```sh
mkdir -p ../outputs/discovery
rustc --edition 2021 -O scan.rs -o ../outputs/discovery/scan
../outputs/discovery/scan ~/Downloads/merged-0.fscm 30 > ../outputs/discovery/terms.tsv
python3 rank.py
```

- scan.rs는 줄과 비한글 문자 경계를 넘지 않는 2~5음절 연속 표현을 센다. 모든 OCR 신뢰도를 포함한다. 위의 30은 등장한 서로 다른 작품 수의 하한이다. hits는 겹치는 출현을 포함한다. repeated_works는 같은 표현이 두 번 이상 나온 작품 수다.
- rank.py는 앞뒤 한 음절이 특정 글자에 집중되지 않고, 조사와 자주 결합하고, 여러 작품 안에서 반복된 표현을 높게 평가한다. 호칭으로 끝나는 긴 표현은 감점한다. 점수는 정답 확률이 아니다.
- 분류에는 ranked.tsv의 상위 5,000개만 사용한다. 낮은 빈도나 긴 소재, 대사에 직접 나오지 않는 설정은 누락될 수 있다. 짧은 문자열에는 다른 단어의 일부가 섞일 수 있다.

로컬 llama-server에 Qwen4-35B-A3B 모델을 127.0.0.1 포트 18082로 실행해 둔다. 4개 슬롯에 각 8192 토큰을 사용했다. 분류 요청에는 후보 단어와 번호만 포함한다. 모델을 바꿀 때는 이전 cache 디렉터리를 따로 옮겨 둔다.

```sh
python3 classify.py
python3 refine.py
python3 browse.py
```

1차는 80개씩, 재검토는 순서를 섞어 48개씩 같은 모델에 묻는다. 두 번 모두 고른 후보를 index.html에서 먼저 보여 준다. 분류명이 엇갈린 경우에는 두 분류를 화살표로 이어 표시한다. 두 번의 선택은 독립 평가나 정확도 검증이 아니다. tags.csv에는 1차에서만 고른 후보도 보류로 남긴다. 동의어를 합치지 않으며 표현별 작품 수를 더하면 중복될 수 있다.

```sh
rustc --edition 2021 --test scan.rs -o ../outputs/discovery/tests
../outputs/discovery/tests
```

## 선택형 로컬 가속 실행

아래 명령은 상위 10만 표현을 대상으로 실행하며 캐시에 없는 요청이 있을 때 서버를 시작한다. 일반 모드와 같은 후보 묶음, 한글 범주 순서와 검수 단계를 사용한다. 메모리를 아끼려면 한 번에 한 모드만 실행한다. [처리량과 분류 일치도](ocr-throughput.md)를 참고한다.

```sh
cd violet-llm/discovery
python3 -B scale.py --turbo && python3 -B export_review.py --turbo
```

두 명령에서 같은 옵션을 사용한다. 세 모드 모두 `outputs/discovery/cache`의 기존 답변을 우선 읽고 새 답변과 결과는 별도 폴더에 쓴다. 중단 후 같은 명령을 실행하면 완료된 요청을 재사용한다. 원래 `100k` 폴더는 변경하지 않는다.

| 옵션 | 토큰 제안 방식 | 새 캐시 | CSV와 검토 페이지 |
|---|---|---|---|
| `--turbo` | MTP 최대 4단계와 범주 이름 힌트를 합쳐 최대 8토큰 | `cache-turbo` | `100k-turbo` |
| `--fast` | MTP 최대 4토큰 | `cache-fast` | `100k-fast` |
| `--reuse` | MTP 최대 2토큰 | `cache-reuse` | `100k-reuse` |

`--turbo`는 ffc980d에서 빌드한 `../.runtime/llama-violet-b13729-literals/llama-server`를 사용한다. `--fast`와 `--reuse`는 [기존 설치본](../metal/README.md)을 사용한다. 공통 입력을 재사용하고 같은 스키마로 결과를 검증해도 모델이 선택하는 후보는 달라질 수 있다.

로컬 모델은 캐시에 없는 첫 요청이 들어올 때만 불러온다. 루프백 임시 포트를 쓰고 작업이 끝나면 종료한다. 16.75GiB 이상의 여유 메모리와 50GiB 이상의 여유·파일 기반 페이지 합계가 3초 간격으로 두 번 확인되면 시작한다. 실행 중 여유 메모리 6GiB 미만, 합계 22GiB 미만 또는 스왑 쓰기 증가를 감지하면 서버를 종료한다. 시작 전 대기 한도는 약 78초다. 이 설치는 33GB 가중치와 추가 작업 공간을 사용한다.

## 상위 10만 표현까지 확대

같은 모델을 포트 18082에 띄운 상태에서 아래 순서로 실행한다. 이번 실행의 서버 설정은 `-np 16 -c 32768`이다.

```sh
python3 scale.py && python3 export_review.py
```

상위 5천 개의 결과와 별도로 outputs/discovery/100k에 저장한다. 5천 개 단위로 1차 선정과 2차 재검토를 진행한다. 재실행 시 같은 요청의 캐시를 재사용한다. tags.csv와 index.html은 두 단계를 마친 묶음만 포함한다. selected.csv는 1차만 완료한 묶음도 포함한다. 전체 실행이 성공한 뒤 export_review.py로 1차 미선택까지 포함한 all.csv와 두 단계 모두 선택된 shortlist.csv, 순위 구간별 summary.csv를 만든다. 1차 미선택은 모델의 추출 목록에 남지 않았다는 뜻이며 해당 소재가 없다는 판정은 아니다.

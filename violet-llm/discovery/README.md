# 작품별 OCR 태그

사전에 등록한 한글 표기를 한 줄 안에서 찾고 작품별로 대표어를 모은다. 표기와 동의어는 사전에서 확정한 연결만 사용한다. 한 작품에서 같은 대표어에 여러 번 일치해도 태그 수에는 한 번만 더한다. 긴 단어에 포함된 표현도 일치하며, 작품의 주제와 대사 문맥은 판정하지 않는다. Violet 앱과 운영 데이터베이스는 변경하지 않는다.

## 검색 화면 복원

이 디렉터리에서 Python 3.9 이상으로 실행한다. GitHub CLI에 비공개 데이터 저장소 읽기 권한이 있는 계정으로 로그인해 둔다.

```sh
python3 -B snapshot.py
```

[작품 검색](../outputs/discovery/snapshots/v0.1.0/lex-works-all/index.html) · [태그 사전](../outputs/discovery/snapshots/v0.1.0/lex-100k/index.html)

- 검색 화면만 필요하면 처음 실행할 때 `--catalog-only`를 추가한다. 브라우저에서 두 HTML 파일을 로컬로 열 수 있다.
- 별도 위치에 복원하려면 `--dest /path/to/new-directory`를 쓴다. 기존 폴더에는 쓰지 않는다.
- 이미 내려받은 ZIP과 manifest.json은 `--assets /path/to/assets`로 지정한다. 스크립트는 고정한 manifest의 SHA-256, 압축 파일과 내부 파일의 크기 및 SHA-256을 확인한 뒤 완성된 디렉터리를 옮긴다.
- 복원 결과는 Git에서 제외되는 `../outputs/discovery/snapshots/v0.1.0/` 아래에 둔다. 원본 OCR, 모델, 추론 캐시, 과거 실험의 중간 DB는 포함되지 않는다.

## 보관한 데이터

| 경로 | 내용 |
|---|---|
| `lex-100k/lexicon.sqlite` | 검색 표기와 대표어, 동의어, 상하위·연관 관계, 검토 결과 |
| `lex-dictionary/lexicon.sqlite` | 비교용 기존 사전 |
| `lex-works-all/works.sqlite` | 작품, 대표어, 표기, 작품별 일치 근거 |
| `lex-works-all/by-work.json` | 작품 번호를 키로 한 대표어 배열. 미일치 작품은 빈 배열 |
| `lex-works-all/tags.csv` | 대표어별 작품 수와 이전 사전 대비 증가량 |
| `lex-works-all/summary.json` | 전체 집계와 원본 및 사전 지문 |
| `review/` | 사전 실험용 검토표. 새 실험은 별도 복사본을 `VIOLET_REVIEW_DIR`로 지정 |

`matches` 뷰에서 `added`는 새 사전으로 처음 붙은 작품·태그 쌍을, `new_tag`는 사전에 추가된 대표어를 나타낸다. 기존 대표어에 새 표기가 연결돼도 작품에 태그가 추가될 수 있다. `first_page`는 1부터 세고 `example`은 그 페이지에 일치한 표기 하나다.

```sql
SELECT work, hits, pages, first_page, example, added
FROM matches WHERE tag = '학교'
ORDER BY hits DESC, work LIMIT 20;
```

## v0.1.0 재현

전체 스냅샷과 그 버전에 사용한 원본 FSCM 파일, Rust 2021 에디션 지원 컴파일러가 필요하다. Python 표준 라이브러리와 Rust로 실행하며 모델 서버를 시작하지 않는다.

```sh
python3 -B lex_works.py --source /path/to/merged-0.fscm
```

다른 위치에서 복원했다면 `--snapshot /path/to/snapshot`을 추가한다. 원본 해시와 사전, 표기별 통계, 작품 번호와 줄 수, 모든 작품별 태그 및 근거를 확인한다. 기존 실험의 샘플과 캐시가 없어도 실행된다. 검증이 끝나면 스냅샷 안의 `replayed-works/`에 결과를 저장한다. `--dest`로 다른 빈 경로를 지정할 때도 사전 링크를 쓰려면 `lex-100k`와 같은 상위 폴더를 사용한다.

| 항목 | 기존 사전 | v0.1.0 |
|---|---:|---:|
| 등록 대표어 | 9,866 | 12,260 |
| 표기 수 | 10,172 | 12,754 |
| 태그가 일치한 작품 | 110,625 | 110,882 |
| 작품별 태그 합계 | 4,916,423 | 6,474,279 |
| 작품당 평균 | 44.1 | 58.0 |

전체 111,576편, 46,965,809줄에서 대표어 12,232개가 실제로 일치했다. 694편은 일치한 표기가 없었다. 31.69%는 동일한 문자열 검색 방식에서의 배정 수 증가율이다. 문맥 정밀도는 별도 평가가 필요하다.

## 테스트와 과거 실험

```sh
# 비공개 데이터나 모델 없이 실행
python3 -B -m unittest discover

# 스냅샷 복원 후 Node.js로 검색, 필터, 사전 그래프 동작 확인
node test_lex_works.js
node test_lex_dictionary.js ../outputs/discovery/snapshots/v0.1.0/lex-100k/index.html
```

현재 배포본의 진입점은 [복원](snapshot.py), [스캐너](lex_work_scan.rs), [검증과 내보내기](lex_works.py), [검색 화면](lex_works.html)이다.

[후보 발굴 실험](EXPERIMENTS.md) · [사전 분류와 표기 복원](lex_scale_results.md) · [관계 검토](lex_graph_results.md) · [이전 문맥 판정 엔진](engine.md) · [Metal 실험](../metal/README.md)

과거 실험은 설계와 결과를 비교하기 위해 보존했다. 해당 문서의 예전 출력 경로, 모델 및 로컬 중간 파일은 실험별로 다르다. 일부 실험은 NumPy, Kiwi 또는 별도 llama.cpp 빌드를 사용한다. 실험 문서의 로컬 결과 링크는 해당 실험을 수행한 환경에서 열린다.

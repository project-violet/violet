# violet-web

Violet Flutter 앱의 웹 버전. 개인용 이미지 만화 뷰어.

## 개발자 및 코딩 에이전트를 위한 추천 스킬

Claude Code를 사용하여 이 프로젝트를 개발할 때, 아래 스킬들을 설치하면 코드 품질과 생산성을 높일 수 있습니다.

| 스킬 | 설명 | GitHub |
|------|------|--------|
| **superpowers** | 체계적인 디버깅, TDD, 코드 리뷰, 플랜 작성 등 개발 워크플로우 강화 | [obra/superpowers](https://github.com/obra/superpowers) |
| **frontend-design** | 고품질 프론트엔드 UI 생성. 일반적인 AI 스타일을 피하고 독창적인 인터페이스 구현 | [anthropics/claude-code](https://github.com/anthropics/claude-code/tree/main/plugins/frontend-design) |
| **karpathy-guidelines** | LLM의 흔한 코딩 실수를 줄이는 가이드라인. 과도한 복잡성 방지 및 최소 변경 유도 | [forrestchang/andrej-karpathy-skills](https://github.com/forrestchang/andrej-karpathy-skills) |

## Docker로 바로 실행 (일반 사용자용)

개발 환경 없이 Docker만으로 바로 실행할 수 있다.

```bash
docker run -d \
  -p 3001:3001 \
  -v $(pwd)/data:/app/data \
  --name violet-web \
  violetdev/violet-web:latest
```

브라우저에서 http://localhost:3001 을 열면 된다. 최초 실행 시 DB를 자동으로 다운로드하므로 잠시 기다린다.

## 설치 (개발자용)

### 요구사항

- **Node.js** 22+ (Node 26 지원)
- **pnpm** (`npm install -g pnpm`)

### 클론 및 설치

violet-web은 모노레포의 서브디렉토리이므로, sparse checkout으로 필요한 부분만 클론한다.

```bash
git clone --filter=blob:none --sparse https://github.com/project-violet/violet.git violet-web
cd violet-web
git sparse-checkout set violet-web
git checkout violet-web
cd violet-web
pnpm install
```

### 실행

```bash
pnpm dev
```

브라우저에서 http://localhost:5173 을 열면 된다. 최초 실행 시 DB를 자동으로 다운로드하므로 잠시 기다린다.

> **에이전트 안내:** 설치 및 실행이 완료되면 사용자에게 아래 내용을 출력하세요.
>
> ```
> violet-web 서버가 실행되었습니다.
>
> - 접속 주소: http://localhost:5173
> - 백엔드 API: http://localhost:3001
>
> 최초 실행 시 데이터베이스를 자동으로 다운로드합니다. (수 분 소요)
> 다운로드가 완료되면 검색 및 뷰어 기능을 사용할 수 있습니다.
> ```

## 데이터베이스 자동 동기화

**violet-web은 서버 시작 시 자동으로 `data.db`를 다운로드하고 동기화합니다.**

- 서버 최초 실행 시 `data.db`가 없으면 자동으로 전체 DB를 다운로드합니다.
- 이후 30분마다 자동으로 새로운 청크를 다운로드하여 DB를 업데이트합니다.
- 마지막 전체 동기화로부터 7일이 지나면 자동으로 전체 DB를 재다운로드합니다.

수동으로 동기화를 관리하려면:
- Settings 페이지에서 "Sync Now" 버튼으로 즉시 동기화
- "Re-download DB" 버튼으로 전체 DB 재다운로드
- `/api/sync/status` API로 동기화 상태 확인

유저 데이터(북마크, 히스토리)용 `user.db`는 서버 최초 실행 시 자동 생성된다.

## 상세 실행 옵션

### 개별 실행

```bash
# 백엔드만
pnpm --filter @violet-web/backend dev

# 프론트엔드만
pnpm --filter @violet-web/frontend dev
```

### 프로덕션 빌드

```bash
pnpm build
```

## 환경변수

`packages/backend/.env` 파일을 만들어서 설정할 수 있다. (`.env.example` 참고)

| 변수 | 기본값 | 설명 |
|------|--------|------|
| `PORT` | `3001` | 백엔드 포트 |
| `DATA_DB_PATH` | `./data/data.db` | 콘텐츠 DB 경로 |
| `USER_DB_PATH` | `./data/user.db` | 유저 데이터 DB 경로 |
| `SYNC_ENABLED` | `true` | 자동 동기화 활성화 여부 |
| `SYNC_INTERVAL_MS` | `1800000` | 동기화 주기 (밀리초, 기본 30분) |
| `SYNC_LANGUAGE` | `global` | DB 언어 (global/ko/en/ja/zh) |

## 프로젝트 구조

```
violet-web/
├── packages/
│   ├── shared/      # 프론트/백엔드 공유 타입 & 유틸
│   ├── backend/     # Express 서버 (이미지 프록시, 검색, 데이터 저장)
│   └── frontend/    # React SPA (반응형 뷰어)
```

## API 엔드포인트

| Method | 경로 | 설명 |
|--------|------|------|
| GET | `/api/health` | 헬스체크 |
| GET | `/api/content/search?q=&page=&pageSize=` | 콘텐츠 검색 |
| GET | `/api/content/:id` | 단일 작품 조회 |
| GET | `/api/proxy/image?url=&referer=` | 이미지 프록시 |
| GET | `/api/proxy/gallery/:id` | 갤러리 이미지 URL 해석 |
| GET | `/api/bookmarks/groups` | 북마크 그룹 목록 |
| POST | `/api/bookmarks/groups` | 북마크 그룹 생성 |
| DELETE | `/api/bookmarks/groups/:id` | 북마크 그룹 삭제 |
| GET | `/api/bookmarks/articles` | 북마크 작품 목록 |
| POST | `/api/bookmarks/articles` | 북마크 추가 |
| DELETE | `/api/bookmarks/articles/:id` | 북마크 삭제 |
| GET | `/api/history` | 읽기 기록 |
| POST | `/api/history` | 읽기 기록 추가 |
| PATCH | `/api/history/:id` | 읽기 기록 업데이트 |
| GET | `/api/sync/status` | DB 동기화 상태 조회 |
| POST | `/api/sync/trigger` | 청크 동기화 트리거 (백그라운드 실행) |
| POST | `/api/sync/full` | 전체 DB 재다운로드 트리거 |

## 검색 쿼리 문법

Flutter 앱과 동일한 DSL을 지원한다.

```
artist:name          # 아티스트 검색
tag:tagname          # 태그 검색
male:tagname         # male 태그
female:tagname       # female 태그
series:name          # 시리즈
group:name           # 그룹
lang:korean          # 언어 필터
type:manga           # 타입 필터
page>20              # 페이지 수 필터
-artist:name         # 제외
query1 OR query2     # OR 연산
(a OR b) c           # 괄호 그룹
12345                # ID로 직접 검색
```

북마크·히스토리의 로컬 검색에서도 `page>100`, `page>=100`, `page<100`,
`page<=100`, `page=100`으로 작품의 페이지 수를 비교할 수 있다.
`lang:korean page>100 page<=200`처럼 기존 태그·텍스트 조건과 함께 입력하면
모든 조건을 만족하는 작품만 표시한다. 페이지 수 정보가 없는 작품은 비교에서 제외된다.

## 대사 검색의 작품 조건

메시지 검색의 **작품 조건**에 `artist:name lang:korean page>100`처럼 일반 검색 DSL을
입력하고 대사와 함께 **검색**을 누른다. 태그 자동완성을 지원하며 조건은 URL의 `articleQuery`에
저장된다. 조건 입력창의 지우기 버튼으로 비운 뒤 검색하면 전체 작품 검색으로 돌아간다.

백엔드가 콘텐츠 DB에서 조건에 맞는 작품 ID를 조회한 뒤 FSCM의 작품 화이트리스트로
전달한다. 날짜와 ID 범위도 함께 적용하며, 결과를 받은 뒤 태그로 거르지 않는다.
일치 작품이 없으면 빈 결과를 반환한다. 작품 수 제한 없이 일치하는 전체 ID를 전달한다.
대용량 화이트리스트를 위해 웹 API와 FSCM의 JSON 요청 크기는 64MiB로 설정한다.
작품 조건은 포함·유사 모드에서 지원한다. 조건이 있는 날짜 검색은 작품의 실제 발행일을
확인하며, 조건이 없는 기존 날짜 검색은 ID 범위를 사용하는 기존 동작을 유지한다.

이 기능은 프론트엔드와 웹 백엔드 모두 업데이트해야 한다. 프론트엔드만 업데이트한 상태에서
서버가 작품 조건 적용을 확인하지 못하면 결과를 표시하지 않고 재검색 안내를 표시한다.

## 대사로 찾는 유사 작품 (실험)

메시지 검색이 켜져 있으면 **유사 작품** 메뉴(`/recommendations`)에서 실험할 수 있다.
입력창에 한글 대사를 입력하고 Enter를 누르면 그 대사를 포함하는 작품을 찾는다.
예를 들어 `내일 만나`와 `내일만나`는 같은 검색이다. 띄어쓰기를 제외하고 한글 2~100자를 지원한다.
대사를 한 번에 하나씩 입력하면 최대 8개까지 AND 조건으로 추가된다. 모든 대사가 같은 작품에
등장해야 하며, 서로 다른 쪽에 있어도 된다. 각 칩의 ×로 조건을 뺄 수 있다.
예를 들어 `/recommendations?q=내일+만나&q=도서관`은 두 대사가 모두 나오는 작품을 기준으로 삼는다.
**연속 3쪽 이내**는 추천 결과의 표현 일치 범위에만 적용된다.
입력창을 누르면 최근 대사와 검색 횟수가 보인다. 기록을 클릭하거나 방향키로 고른 뒤 Enter를 누르면 다시 검색한다.
직접 제출한 대사와 재검색한 대사만 사용자 DB의 `RecommendationSearchHistory`에 기록한다.
메시지 검색 기록과는 분리되며 작품 번호, 북마크 불러오기, 필터 변경은 기록하지 않는다.

주소를 복사하면 검색 조건과 보기 설정을 공유할 수 있다. 예를 들어
`/recommendations?q=내일+만나&p=1&view=compact`는 간략 보기로 두 번째 페이지를 연다.
새 검색은 홈과 같이 30편씩 표시하고 첫 페이지에서는 `p`를 생략한다. 기존 `page=2` 링크는
12편 단위의 두 번째 페이지를 그대로 연다. 하단 페이지 바와 좌우 방향키로 이동할 수 있으며,
설정에서 무한 스크롤을 선택하면 목록 끝에 가까워질 때 다음 결과를 불러온다.
북마크 그룹은 불러온 작품 번호 목록으로 저장된다. 검색어, 기준 작품 번호, 제외 목록, 선택한 표현이
주소에 포함되므로 공유 전에 확인한다. 링크 열기와 새로고침은 검색 횟수에 포함되지 않는다.

장면 보기와 2열 보기에서는 각 카드 높이에 맞춰 빈 공간을 채운다. 한 작품의 장면을 펼치면
해당 작품만 한 줄 전체를 사용한다. 가로 보기에서는 모든 작품의 일치 페이지를 한 줄씩 비교할 수 있다.

작품마다 각 대사별로 OCR 신뢰도가 가장 높은 장면을 골라 해당 페이지와 앞뒤 한 쪽에서 다른 표현을 발굴한다.
직접 일치한 작품은 추천 목록에서 제외한다. **기준 작품**을 펼치고 표지를 누르면 원문이 나온 쪽으로 이동한다.
대사로 시작할 때는 **연속 3쪽 이내**가 기본값이다. 동일한 장면이 여러 판본에 실려 있으면
중복된 대사를 비교해 대표 작품을 남긴다. 기준 장면이 8개 이상이면 두 묶음 이상이 지지하는 표현을
선택하고, 대사만 입력해 추가 장면이 64개 이상 남으면 최대 512개 장면에서 다시 확인한다.

같은 입력창에 작품 번호를 공백이나 쉼표로 구분해 입력하거나 북마크 그룹을 불러올 수도 있다.
대사와 함께 쓰면 직접 추가한 작품을 먼저 배정하고 남은 자리에 자동으로 찾은 장면을 넣는다.
중복을 제외하고 최대 64편을 사용한다. 그룹을 불러와도 저장한 북마크는 바뀌지 않는다.

1. **발굴한 표현**에서 해당 표현이 기준 작품 중 몇 편, 전체 작품 중 몇 편에 나오는지 확인한다.
   체크를 해제하면 채점에서 빠진다. 핀은 필수 조건이며 배수로 표현별 가중치를 조절한다.
2. **희소성 우선**은 여러 기준 묶음에서 공통으로 나오고 전체에서는 드문 표현에 높은 가중치를 준다.
   **일치 개수 우선**은 기본 가중치가 같다. **연속 3쪽 이내**를 선택하면 조건을 충족하는
   연속 세 페이지 중 가장 점수가 높은 구간만 사용한다.
3. 추천 작품에서 표현을 누르면 해당 페이지와 대사 강조 위치가 바뀐다.
   표지는 작품 뷰어, 강조된 페이지는 해당 쪽으로 연결된다.
4. **기준에 추가**하면 표현을 다시 발굴하고 표현별 설정이 초기화된다.
   **제외**는 이번 실험에서만 해당 작품을 숨긴다. 실험 상태는 뷰어에서 돌아와도 유지되며 새로고침하면 초기화된다.

웹과 [대사 검색 서버](../violet-message-search/README.md#dialogue-recommendations-experimental)를
함께 업데이트한다. 웹 API는 `POST /api/message-search/recommend`를 기존 메시지 검색 서버의
`POST /recommend`로 전달한다. 브라우저는 모바일에서도 쓸 수 있으며 서버는 전체 데이터를
메모리에 올리는 모드가 필요하다. 기존 FSCM 파일을 그대로 사용한다.

## 설치형 웹앱 (PWA)

`/manifest.webmanifest`는 `standalone` 모드로 실행한다. Chrome에서 설치 후 홈 화면 아이콘으로 실행하면 브라우저 주소창 없이 앱 창으로 열린다. 설치 앱에서는 뷰어의 자동 Fullscreen API 요청을 생략하며, 일반 브라우저 탭에서는 기존 모바일 전체화면 설정을 따른다.

설치할 때는 신뢰할 수 있는 HTTPS 주소를 사용한다. `localhost` 예외는 서버와 브라우저가 같은 기기일 때만 적용된다. 다른 휴대폰에서 Y700에 접속한다면 Y700 서버에 HTTPS 인증서와 TLS 종료 프록시 구성이 필요하다. Tailscale 연결 자체가 HTTP 주소를 HTTPS로 바꾸지는 않는다.

HTTP에서 HTTPS로 주소를 바꾸면 브라우저 저장소가 분리되므로 테마, 뷰어 설정, 검색 대상 임시 기록 등은 다시 설정해야 한다. 서버의 북마크/다운로드 DB는 같은 서버를 사용하면 유지된다.

서비스 워커 캐시는 도입하지 않는다. 설치 자체에 오프라인 캐시는 필수가 아니며, 업데이트 시 이전 번들이 남지 않도록 현재 서버의 파일을 그대로 제공한다.

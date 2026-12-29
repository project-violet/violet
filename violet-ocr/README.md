# violet-ocr

`fast-dl`로 Hitomi 작품 이미지를 내려받고, TurboOCR 서버로 OCR을 수행해 `raw/`에 JSON 결과를 저장하는 실행 도구입니다.

이 폴더는 TurboOCR 실행 경로만 포함합니다. 기존 PaddleOCR 워커 코드, `download-exp/`, 요약/검색/벡터 저장소 파이프라인, 생성된 `raw/`, `tmp/`, trace 산출물은 포함하지 않았습니다.

## 파일 구성

- `run-works-turbo.py`: 선택한 작품을 다운로드하고 TurboOCR로 페이지 OCR을 수행합니다.
- `start-turboocr.cmd`: 로컬 TurboOCR Docker 컨테이너를 시작하거나 생성한 뒤 준비 상태가 될 때까지 기다립니다.
- `stop-turboocr.cmd`: 실행 중인 `violet-turboocr` 컨테이너를 중지합니다. 컨테이너와 TensorRT 캐시는 삭제하지 않습니다.
- `work_plan.py`: 대상 ID 갱신/선택, 완료된 작업 스킵, 실패 다운로드 기록, 진행률 출력을 담당합니다.
- `fast_dl_runner.py`: 레포 루트의 `../fast-dl/fast-dl.exe` 다운로더를 실행합니다.
- `ocr_common.py`: 이미지 정렬, OCR 결과 저장, 텍스트 박스 그룹핑 헬퍼입니다.
- `rebuild_fscm.py`: 완료한 OCR 결과의 대사를 병합하고 기존 색인 검증, 백업, 교체를 수행합니다.
- `trace_writer.py`: Chrome trace JSONL 파일을 기록합니다.
- `fix_ocr_with_vllm.py`: `raw/` JSON의 `pages[*].dialogues[*].text`를 로컬 vLLM EXAONE 서버로 교정해 `raw-fixed/`에 저장합니다.
- `vllm-exaone/`: `fix_ocr_with_vllm.py`에서 사용할 EXAONE 3.5 AWQ vLLM 서버 실행/상태 확인 스크립트입니다.
- `coreml/`: Apple Silicon 맥에서 Core ML로 OCR을 실행하는 스크립트입니다. 사용법은 [coreml/README.md](coreml/README.md)에 있습니다.
- `works/target_ids.json`: 기본 대상 ID 목록입니다.

## 대상 ID 갱신

`works/target_ids.json`은 `violet-web/packages/backend/data/data.db`의 `HitomiColumnModel`에서 한국어 작품만 다시 뽑아 갱신할 수 있습니다.

```powershell
python .\work_plan.py refresh-target-ids
```

기본 조건은 `Language = 'korean'`, `ExistOnHitomi = 1`, `Files > 0`이며, `Id` 오름차순으로 저장합니다. 다른 DB를 쓰려면 `--db-path`를 지정합니다.

```powershell
python .\work_plan.py refresh-target-ids --db-path ..\violet-web\packages\backend\data\data.db
```

## 요구 사항

- TurboOCR 서버 실행을 위한 Docker
- Pillow를 사용할 수 있는 Python 환경
- 레포의 `fast-dl/`에서 빌드된 `../fast-dl/fast-dl.exe`
- OCR 교정 도구를 사용할 경우 `http://localhost:8001/v1`에서 응답하는 OpenAI 호환 vLLM 서버

기본 Go 다운로더 경로는 다음과 같습니다.

```powershell
..\fast-dl\fast-dl.exe
```

다른 경로를 쓰려면 `--go-downloader`로 지정하면 됩니다.

## TurboOCR 시작

TurboOCR 서버를 시작하고 `/health/ready`가 응답할 때까지 기다립니다.

```powershell
.\start-turboocr.cmd
```

같은 동작을 Python으로 직접 실행할 수도 있습니다.

```powershell
python .\run-works-turbo.py --ensure-server-only
```

기본값은 다음과 같습니다.

- Docker 이미지: `ghcr.io/aiptimizer/turboocr:v2.3.0`
- 컨테이너 이름: `violet-turboocr`
- 기본 URL: `http://localhost:8000`
- 대체 URL: `8000` 포트가 이미 사용 중이면 `http://localhost:18000`
- TensorRT 캐시 볼륨: `trt-cache`
- OCR 언어: `korean`
- 파이프라인 풀 크기: `4`
- 감지 최대 변 길이: `960`
- 레이아웃 분석은 기본 비활성화
- TensorRT 최적화 레벨: `3`
- 준비 대기 시간: `3600`초

## Docker 설정

`run-works-turbo.py`가 TurboOCR 서버를 자동으로 띄울 때 생성하는 Docker 명령은 다음 구조입니다.

```powershell
docker run -d `
  --gpus all `
  --name violet-turboocr `
  -p 8000:8000 `
  -p 50051:50051 `
  -v trt-cache:/home/ocr/.cache/turbo-ocr `
  -e OCR_LANG=korean `
  -e PIPELINE_POOL_SIZE=4 `
  -e DET_MAX_SIDE=960 `
  -e DISABLE_LAYOUT=1 `
  -e TRT_OPT_LEVEL=3 `
  ghcr.io/aiptimizer/turboocr:v2.3.0
```

각 설정은 `run-works-turbo.py` 옵션으로 바꿀 수 있습니다.

| 설정 | 기본값 | 옵션 |
| --- | --- | --- |
| Docker 이미지 | `ghcr.io/aiptimizer/turboocr:v2.3.0` | `--turboocr-image` |
| 컨테이너 이름 | `violet-turboocr` | `--turboocr-container` |
| HTTP 포트 | `8000:8000` | `--turboocr-url` |
| gRPC 포트 | `50051:50051` | `--turboocr-grpc-port` |
| TensorRT 캐시 볼륨 | `trt-cache:/home/ocr/.cache/turbo-ocr` | `--turboocr-cache-volume` |
| OCR 언어 | `OCR_LANG=korean` | `--turboocr-lang` |
| 파이프라인 풀 크기 | `PIPELINE_POOL_SIZE=4` | `--turboocr-pipeline-pool-size` |
| 감지 최대 변 길이 | `DET_MAX_SIDE=960` | `--turboocr-det-max-side` |
| 레이아웃 비활성화 | `DISABLE_LAYOUT=1` | `--turboocr-disable-layout` / `--no-turboocr-disable-layout` |
| 각도 분류 비활성화 | 기본 미설정 | `--turboocr-disable-angle-cls` |
| TensorRT 최적화 레벨 | `TRT_OPT_LEVEL=3` | `--turboocr-trt-opt-level` |

GPU는 항상 `--gpus all`로 연결합니다. 따라서 Docker Desktop, NVIDIA 드라이버, NVIDIA Container Toolkit 계열 GPU 연동이 동작해야 합니다.

`8000` 포트가 이미 사용 중이고 `--turboocr-url`을 직접 지정하지 않았다면, 실행 스크립트는 `18000`부터 사용 가능한 포트를 찾아 `violet-turboocr-{port}` 형식의 컨테이너 이름을 사용합니다. 이미 준비된 TurboOCR 서버가 `18000`번대에서 발견되면 새 컨테이너를 만들지 않고 그 서버를 사용합니다.

`--turboocr-docker never`를 지정하면 Docker 컨테이너를 만들거나 시작하지 않습니다. 이 경우 `--turboocr-url`의 서버가 이미 준비되어 있어야 합니다.

예시:

```powershell
python .\run-works-turbo.py --ensure-server-only `
  --turboocr-url http://localhost:18000 `
  --turboocr-container violet-turboocr-18000 `
  --turboocr-cache-volume trt-cache-18000 `
  --turboocr-pipeline-pool-size 4 `
  --turboocr-det-max-side 960
```

첫 실행은 Docker 이미지 다운로드와 TensorRT 엔진 빌드 때문에 오래 걸릴 수 있습니다.

준비 상태는 다음 명령으로 확인할 수 있습니다.

```powershell
curl http://localhost:8000/health/ready
curl http://localhost:18000/health/ready
docker ps --filter "name=violet-turboocr"
```

시작 스크립트에 TurboOCR 옵션을 그대로 넘길 수 있습니다.

```powershell
.\start-turboocr.cmd --turboocr-url http://localhost:18000 --turboocr-pipeline-pool-size 4
```

## OCR 실행

`works/target_ids.json`의 마지막 `N`개 ID를 처리합니다.

```powershell
python .\run-works-turbo.py 100
```

ID를 직접 지정할 수도 있습니다.

```powershell
python .\run-works-turbo.py --ids 1234567 2345678
```

기본 배치 실행 예시는 다음과 같습니다.

```powershell
python.exe .\run-works-turbo.py 5000 `
  --download-workers 8 `
  --file-workers 32 `
  --workers 64 `
  --ocr-active-works 1
```

출력 경로는 다음과 같습니다.

- `tmp/{work_id}/`: 다운로드된 페이지 이미지
- `raw/{work_id}.json`: OCR 결과
- `traces/run-works-turbo-*.jsonl`: Chrome trace 출력. `--no-trace`를 쓰면 생성하지 않습니다.
- `works/failed_ids.jsonl`: 다운로드/OCR 실패 기록

기본적으로 이미 `raw/{work_id}.json`이 있으면 스킵합니다. 다시 OCR하려면 `--force-ocr`를 사용합니다. 이미 완성된 다운로드도 기본적으로 스킵하며, 다시 다운로드하려면 `--force-download`를 사용합니다.

## vLLM OCR 교정

`fix_ocr_with_vllm.py`는 TurboOCR 결과 JSON을 읽어 텍스트만 교정한 뒤 `raw-fixed/`에 씁니다. 기본 모델명은 `exaone3.5:7.8b-awq`, 기본 API 주소는 `http://localhost:8001/v1`입니다.

먼저 EXAONE vLLM 서버를 시작합니다.

```powershell
powershell -ExecutionPolicy Bypass -File .\vllm-exaone\start.ps1
```

상태 확인과 간단한 채팅 테스트는 다음 명령을 사용합니다.

```powershell
powershell -ExecutionPolicy Bypass -File .\vllm-exaone\status.ps1
powershell -ExecutionPolicy Bypass -File .\vllm-exaone\test_chat.ps1
```

한 파일만 교정하려면 다음처럼 실행합니다.

```powershell
python .\fix_ocr_with_vllm.py --file .\raw\1234567.json --output .\raw-fixed
```

여러 파일을 처리할 때는 `--input`, `--limit`, `--workers`를 사용할 수 있습니다.

```powershell
python .\fix_ocr_with_vllm.py --input .\raw --output .\raw-fixed --limit 10 --workers 2
```

저신뢰도 대사만 교정하거나 특정 페이지만 처리할 수도 있습니다.

```powershell
python .\fix_ocr_with_vllm.py --file .\raw\1234567.json --low-confidence-only 0.85 --pages 1,2,5-10
```

## TurboOCR 중지

실행 중인 TurboOCR 컨테이너를 중지합니다.

```powershell
.\stop-turboocr.cmd
```

이 명령은 컨테이너나 TensorRT 캐시를 삭제하지 않습니다. 그래서 다음 시작은 보통 더 빠릅니다.

## 검증

가벼운 검증 명령은 다음과 같습니다.

```powershell
python -m unittest discover -s .\tests
python .\run-works-turbo.py --self-test
python -m compileall -q .
```

## 증분 OCR과 로컬 모니터

단일 실행 도구인 `run-works-turbo.py`에서도 `--resume-downloads`를 지정하면 최신 fast-dl로 미완료 작품을 이어받을 수 있다.

배치마다 전용 폴더를 만든다. 아래 명령은 `violet-ocr`에서 PowerShell로 실행한다.
폴더에 `counts.json`을 만들고 작품 ID와 페이지 수를 `{"123":42,"456":20}`처럼 저장한다.
`--sample`을 쓸 때만 `bench.json`에 시험할 ID 배열을 저장한다. 예를 들어 `[123]`이다.
macOS와 Linux에서는 같은 폴더에 다운로드 실행 파일을 `fast-dl`로 빌드한다.
서로 다른 배치의 파일은 섞지 않는다. 같은 배치에서 처리 프로세스는 한 번에 하나만 실행한다.

```powershell
$job = ".runtime/ocr-batch"
Push-Location ../fast-dl
go build -o "../violet-ocr/$job/fast-dl.exe" .
Pop-Location
python run-works-turbo.py --ensure-server-only --turboocr-url http://127.0.0.1:18000 --no-trace
python ocr_dashboard.py $job
```

[대시보드](http://127.0.0.1:18700/)는 이 PC의 루프백 인터페이스에서만 열리며 읽기 전용이다.
다른 터미널에서 시험 배치와 전체 배치를 순서대로 실행한다.

```powershell
# bench.json을 준비한 경우에만 시험 실행
python ocr_batch.py $job --sample
python ocr_batch.py $job --clean --workers 12 --download-workers 3 --file-workers 2 --file-retries 9 --stream --spacing-ms 310 --skip-unavailable --page-cache ko-v230-det960-pixels-v1
```

- 이 배치는 500페이지 상한을 적용하지 않는다. 위 설정은 작품 3개를 병렬로 받으며, 작품별 동시 파일 요청은 2개로 제한한다. 다운로드가 먼저 끝난 작품부터 OCR을 시작한다. 파일 요청의 HTTP 응답 코드와 누적 재시도 대기 시간은 events.jsonl의 network에 남긴다.
- 중단을 요청하려면 `New-Item -ItemType File "$job/STOP"`을 실행한다. 진행 중인 작품이 끝난 뒤 멈춘다.
  다시 시작하려면 해당 표시 파일을 지우고 전체 배치 명령을 재실행한다. 이미 저장한 raw JSON은 건너뛴다.
- `--clean`은 이 배치가 만든 전용 다운로드 폴더에서 결과 JSON 검증에 성공한 작품의 이미지만 정리한다.
  시험 작품과 기존 `tmp`는 보존한다. 남은 공간이 20GiB보다 적으면 새 작업을 중단한다.
- `events.jsonl`에 완료 및 실패 사유가 남는다. 실패한 작품은 다음 실행에서 미완료로 다시 선택한다. 단, 위 명령의 `--skip-unavailable`은 이전에 404가 발생하거나 응답 ID가 달랐던 작품을 건너뛴다. 이 옵션을 빼면 해당 작품도 다시 시도한다.
  `state.json`에 현재 작업과 PID가 기록된다. 실행 종료 시에도 실패 수를 확인한다.
- 배치 폴더의 선택 파일 `priority_ids.json`에 작품 번호 배열을 저장하면 다음 전체 실행에서 해당 작품을 먼저 처리한다.
  이미 저장한 결과와 위에서 제외한 작품은 다시 받지 않는다. 중복 번호와 배치 밖의 번호는 무시한다.
  우선 목록과 일반 목록 각각에서 다운로드가 끝난 작품을 먼저 쓰고 나머지는 번호 내림차순으로 받는다.
  OCR 대기열에서도 우선 작품부터 꺼내며 진행 중인 작업은 중단하지 않는다. 대시보드에 우선 작품의 완료 수가 표시된다.
  `--sample`은 우선 목록과 무관하게 기존 시험 순서를 유지한다.
- 번호가 바뀐 작품은 선택 파일 `priority_redirects.json`에 기존 번호별로 허용할 새 번호 배열을 지정할 수 있다.
  예를 들어 `{"123":[456]}`이면 서버가 123 요청에 456을 반환했을 때만 456으로 우선순위를 옮긴다.
  기존 배치 대기열에 있는 번호만 앞으로 이동하며 결과는 실제 번호로 저장한다.
  `--skip-unavailable`로 재시작하면 이전 번호 불일치 기록에도 같은 규칙을 적용한다.
- 대시보드의 다운로드 수는 기존 캐시와 완료 후 정리된 파일을 포함한 누적 확보 수다. OCR 저장 수는 결과 JSON 기준이다.
  대사 병합 및 FSCM 재생성은 별도 작업이다.
- 픽셀 전송 모드에서 긴 페이지는 NumPy로 나눠 원본 좌표로 합친다. 경계에서 일부 문장이 잘리거나 중복될 수 있다.
  OpenCV가 설치되어 있으면 AVIF의 색상 변환을 가속한다.

### 다운로드 대기와 처리량 측정

`python ocr_batch.py $job --clean --preset 8x32 --page-cache ko-v230-det960-pixels-v1 --skip-unavailable`
은 작품 8개 × 파일 워커 32개, 동시 OCR 1작품 × 워커 64개로 실행한다.
기본 요청 간격은 0ms이며 파일당 최대 100회 재시도한다. 명시한 워커 수, 요청 간격과 재시도 횟수는 프리셋보다 우선한다.
429를 제외한 일시적 HTTP 오류는 첫 재시도까지 100ms, 전송 오류는 1초 대기한다.
연속 실패한 파일은 재시도 대기를 늘리고 서버가 지정한 Retry-After를 우선한다.

작품별로 파일 워커 32개를 독립적으로 실행하며 전체에 적용되는 가변 동시 요청 제한은 없다.
`-report-activity`는 Go에서 Python으로 진행 중인 요청 수만 보낸다. 대시보드의
`activity.active`와 `activity.peak`는 각 다운로드 프로세스가 보고한 최신 요청 수의
합과 그 최댓값이다. 256은 모든 작품에서 동시에 받을 페이지가 충분할 때의 워커 수 상한이다.
이 프리셋은 `--stream`과 `--report-activity`를 포함한다. 다른 설정에서도 두 옵션을 함께 사용할 수 있다.

`--stream`은 다운로드 슬롯마다 Go 프로세스를 유지해 HTTP 연결과 목록 해석 캐시를 재사용한다.
`--spacing-ms`는 각 프로세스의 이미지 요청 시작 간격이며 재시도도 포함한다.
재시도 대기 중 다른 페이지를 처리할 수 있고, 응답 본문 수신까지 동시 요청 상한에 포함된다.
서버에서 Retry-After를 지정하면 해당 프로세스의 요청도 그 기간 동안 대기한다.

- `network.status`는 재시도에서 회복된 응답도 포함한다. 상태 0은 HTTP 응답을 받지 못한 경우다.
- `network.retry_after_count`는 Retry-After 헤더를 받은 응답 수다.
- `network.by_host`와 `network.header_ms_by_status`는 이미지 호스트별 상태 코드 건수와 코드별 응답 헤더 수신 시간 합계다. `headers_503`은 503 응답의 Server 분류와 Via, CF-Ray 헤더 유무를 기록한다. 이 헤더만으로 오류 발생 지점을 확정할 수는 없다.
- `network.retry_ms`는 파일별 재시도 대기의 합이다. 여러 요청이 겹치므로 배치 경과 시간과 다르다.
- `--download-workers`의 두 배까지 다운로드 중이거나 OCR을 기다리는 작품을 유지한다.
- 진행 중인 대용량 작품이 있으면 완료된 작품만으로 단기 속도를 계산하지 않는다. `state.json`의 `live`에 있는 페이지 증감도 함께 본다.
- 애니메이션 AVIF는 파일 하나를 한 페이지로 보고 첫 프레임만 인식한다.

### 중복 이미지의 OCR 재사용

위 전체 배치 명령의 `--page-cache ko-v230-det960-pixels-v1`은 배치 폴더의
`pages.sqlite`에 검증한 페이지 결과를 저장한다. 이 옵션은 `--stream`과 새로 빌드한
`fast-dl`을 사용한다. 모델, 언어, 감지 설정, 디코더나 대사 후처리를 바꿀 때는 새 프로필 이름을 지정한다.
캐시에는 페이지별 대사와 좌표가 들어가며 원본 이미지는 저장하지 않는다.

다운로더가 작품 ID를 검증한 뒤 페이지 수가 DB와 일치할 때만 이미지 해시와 포맷을 조회한다.
같은 키는 기존 결과를 사용하거나 한 작품에서 처음 나온 페이지만 처리한다. 원래 순서에 맞춰
페이지 번호를 다시 붙이고 결과 JSON을 검증한 후 새 페이지를 등록한다. 중복을 생략한
작품은 배치 소유 폴더의 `.page-keys.json`에 페이지별 해시와 포맷을 보관한다.
재개할 때 새 목록과 다르면 그 작품을 건너뛰고 실패를 기록한다. 목록 파일이 없는
부분 다운로드는 기존 방식으로 이어받고 캐시에 등록하지 않는다.
다운로드 이벤트의 `cached`는 다른 처리에서 재사용한 수, `duplicates`는 같은 작품 안에서
반복된 수다. 두 수를 합치면 생략한 페이지 수가 된다.

### 이미지 전송 프로토콜 비교

전체 배치의 `--stream` 명령에 `--image-http 1.1`, `--image-http 2` 또는
`--image-http 3`을 추가하면 이미지 요청에만 해당 프로토콜을 사용한다. 생략하면 기존 전송
설정을 유지한다. `network.protocols`에서 실제 협상한 버전별 응답 수를 확인할 수 있다.

같은 배치가 일시 정지 또는 종료된 상태에서, 이미지와 raw가 없는 미처리 작품 세 개를 골라
아래 비교를 실행할 수 있다. 정지 요청으로 만든 `STOP` 파일은 배치가 멈춘 뒤 비교를 시작하기 전에 지운다.
세 ID는 예시이며 이미 처리한 ID를 넣으면 실행하지 않는다.

```powershell
python bench_image_http.py $job 101 102 103 --page-cache ko-v230-det960-pixels-v1 --spacing-ms 310
```

작품별로 캐시에 없는 이미지가 9개 이상이고 작품 간에 새 이미지가 겹치지 않아야 한다.
이미지를 호스트별로 섞어 아홉 구간으로 나눈다. 각 프로토콜은 세 구간에 쓰이며
같은 이미지를 다른 프로토콜로 다시 받지 않는다. 구간 시간은 세 작품의 이미지 목록을 확인한 뒤
페이지 선택을 보낸 시점부터 마지막 파일 저장 응답까지다. 구간별 원본 기록은
`image-http.jsonl`에 남긴다. 세 작품은 정상 배치처럼 OCR을 검증한 후 이 도구가 받은
임시 이미지를 정리한다. 정상 완료 후 상태는 `paused`다.

## 대사 검색 DB 갱신

`violet-ocr`에서 아래와 같이 실행한다. 대상은 기본 형식의 단일 `merged-0.fscm`이다.
기존 작품을 보존하면서 새 작품을 추가할 때 사용한다. 기존 대사의 교정이나 삭제는 검증에서 거부한다.

```powershell
cargo build --manifest-path ../violet-message-search/Cargo.toml --release --bin raw-compress
python rebuild_fscm.py
```

기본 실행은 임시 폴더에 새 파일을 빌드해 검증하고 요약을 출력한 다음 임시 파일을 정리한다.
실제 파일을 바꿀 때는 다음 명령을 실행한다. 이때 입력 목록을 다시 읽고 검증도 다시 수행한다.

```powershell
python rebuild_fscm.py --publish
```

- `--raw-dir` 기본값은 `raw/`다. 이미 색인한 작품을 포함해 전체 결과가 있어야 한다. 시작할 때 JSON 목록을 고정하므로 이후 완료한 작품은 다음 실행에 들어간다.
- 기존 작품은 `raw-merged-v2/`에 있는 병합 결과를 재사용한다. 신규 작품과 병합 파일이 없는 작품에는 `adjust_raw_dialogues.py`의 병합 규칙을 적용한다. `--merged-dir`로 병합 폴더를 바꿀 수 있다. 원본 폴더와 병합 폴더에는 쓰지 않는다.
- `--compressor`로 실행 파일 경로를 바꿀 수 있다. 기본 빌드 옵션을 사용한다. 원문을 추가로 저장한 FSCM과 여러 파일로 나눈 색인은 지원하지 않는다.
- `--output`의 기본값은 `../violet-message-search/data/merged-0.fscm`이다. 출력 폴더에는 임시 입력과 새 DB, 백업을 위한 공간이 필요하다.
- 기존 대사의 텍스트, 페이지, 신뢰도와 좌표가 유지됐는지 비교하고 신규 작품의 대사 수를 확인한다. 검색할 대사가 없는 작품은 색인에 추가되지 않는다.
- 내용이 바뀌면 기존 파일을 `merged-0.before-<UTC 시각>.fscm`으로 복사하고 SHA-256을 대조한 뒤 새 파일로 교체한다. 같은 출력 경로에는 한 번에 하나만 실행한다. 실행 중인 검색 서버는 자동으로 재시작하지 않는다.

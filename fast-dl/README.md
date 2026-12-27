# fast-dl

Hitomi 작품 파일 목록을 해석하고 다운로드 성능을 측정하는 Go 기반 실험 도구입니다.

## 준비

Go가 설치되어 있어야 합니다.

```powershell
go test ./...
go build .
```

일부 제한된 Windows 환경에서는 Go 캐시를 사용자 폴더에 쓰지 못할 수 있습니다. 그럴 때는 프로젝트 안의 로컬 캐시를 사용합니다.

```powershell
$env:GOTELEMETRY='off'
$env:GOCACHE=(Resolve-Path '.').Path + '\.gocache'
$env:GOPATH=(Resolve-Path '.').Path + '\.gopath'
go test ./...
go build .
```

## 기본 사용법

기본 실행은 여러 작품을 선택해 설정별 다운로드 성능을 측정합니다.

```powershell
.\fast-dl.exe
```

기본값은 `../works/target_ids.json`에서 대상 ID를 읽고, 다운로드 임시 파일은 내부 기본 경로인 `../tmp2-go`에 저장합니다. 각 설정 실행 전 임시 폴더는 삭제됩니다.

## 네트워크 권장 설정

다운로드 속도는 네트워크 경로 영향을 많이 받습니다. 실제 사용 시 Cloudflare WARP를 켠 상태로 함께 사용하는 것을 권장합니다. WARP를 같이 사용하면 Hitomi 이미지 서버까지의 연결이 더 안정적이거나 빠르게 나오는 경우가 많습니다.

## 단일 작품 다운로드

작품 ID 하나만 내려받으려면 `-download-work`를 사용합니다.

```powershell
.\fast-dl.exe -download-work 1234567
```

동시 파일 다운로드 수를 바꾸려면 `-file-workers`를 지정합니다.

```powershell
.\fast-dl.exe -download-work 1234567 -file-workers 32
```

### 이어받기와 스트림

`-resume`을 추가하면 크기가 0보다 큰 일반 파일을 재사용합니다. 임시 파일은 건너뛰지 않습니다.
요청한 작품 번호와 서버가 반환한 번호가 다르면 저장하지 않고 오류를 반환합니다.

`-stream`은 표준 입력에서 한 줄에 작품 번호 하나를 받고, 표준 출력에 작품별 JSON 결과를 씁니다.
여러 작품이 HTTP 연결을 재사용하며 `Network`에 응답 상태와 재시도 대기 시간을 기록합니다.
`-spacing`은 프로세스별 요청 시작 간격입니다. 서버가 지정한 `Retry-After`도 적용합니다.

- `-page-plan`을 켜면 먼저 `ID`, `Keys`, `Hosts`를 알려 줍니다. 같은 `ID`와 오름차순 페이지 번호 배열 `Pages`를 JSON 한 줄로 응답합니다. 페이지는 1부터 시작합니다.
- `-report-activity`를 켜면 최종 결과가 나오기 전에도 `Active` 값을 JSON 한 줄씩 보냅니다. 응답은 필요하지 않습니다.

### 이미지 HTTP 버전 선택

`-image-http`의 기본값은 `default`이며 기존 전송 설정을 유지한다. `1.1`, `2`, `3`을
지정하면 해당 버전으로만 이미지를 요청한다. 메타데이터 조회에는 이 옵션을 적용하지 않는다.
HTTP/3은 quic-go를 사용하며 대상에 HTTP 프록시가 설정되어 있으면 직접 연결하지 않고 오류를 반환한다.
터널형 VPN은 OS의 라우팅을 따른다.

스트림 결과의 `Network.protocols`와 단일 작품 `-resume` 실행의 `METRICS`에 실제
HTTP 응답 버전별 건수를 기록한다. HTTP 응답을 받기 전의 연결 오류는 `status`에 0으로 집계된다.
세 프로토콜 비교 방법은 [OCR 실행 안내](../violet-ocr/README.md)에 있다.

## 벤치마크 옵션

명시한 ID만 대상으로 삼으려면 `-ids`를 사용합니다.

```powershell
.\fast-dl.exe -ids 1234567,2345678 -settings 2x32,4x16
```

자주 쓰는 옵션은 아래와 같습니다.

- `-count`: `target_ids.json`에서 선택할 작품 수입니다. 기본값은 `4`입니다.
- `-target-ids`: 대상 ID JSON 파일 경로입니다. 기본값은 `../works/target_ids.json`입니다.
- `-ids`: 쉼표로 구분한 작품 ID 목록입니다. 지정하면 `target_ids.json` 대신 이 목록을 사용합니다.
- `-settings`: `작품동시수x파일동시수` 형식의 벤치마크 설정 목록입니다. 기본값은 `2x64,2x32,4x16,4x32,1x32,1x64`입니다.
- `-max-pages`: 이 페이지 수를 넘는 작품은 건너뜁니다. 기본값은 `200`입니다.
- `-file-retries`: 이미지 파일별 재시도 횟수입니다. 기본값은 `100`입니다.
- `-keep-tmp`: 설정 사이에 임시 디렉터리를 삭제하지 않습니다.

## Git에 넣지 않는 파일

빌드 산출물과 로컬 캐시는 `.gitignore`로 제외합니다.

- `fast-dl.exe`
- `.gocache/`
- `.gopath/`
- `tmp/`, `tmp2-go/`, `downloads/`
- `*.part`, `*.log`, `*.prof`, `*.pprof`

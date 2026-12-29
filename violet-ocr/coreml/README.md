# Core ML OCR (Apple Silicon)

TurboOCR과 같은 계열인 한국어 PP-OCRv5 mobile 모델을 고정 크기 Core ML로 변환해 맥의 GPU와 Neural Engine(ANE)에서 실행합니다. macOS 15 이상의 Apple Silicon과 Python 3.11이 필요합니다.

## 준비

`violet-ocr`에서 실행합니다. 모델은 `.runtime/coreml/`에 저장되며 Git에 포함되지 않습니다.

```bash
python3.11 -m venv .runtime/coreml-venv
.runtime/coreml-venv/bin/pip install -r coreml/requirements.txt
.runtime/coreml-venv/bin/python coreml/convert.py
```

## 실행

`tmp/{work_id}/`에 이미 내려받은 이미지를 읽어 `raw-coreml/{work_id}.json`에 저장합니다. 다운로드는 하지 않습니다.

```bash
.runtime/coreml-venv/bin/python coreml/run.py 1234567 2345678
```

- 기존 TurboOCR 결과와 섞이지 않도록 `raw/`와 다른 폴더를 씁니다. `--output`으로 바꿀 수 있습니다. JSON 형식은 같고 `ocrBackend`는 `coreml`입니다.
- 결과가 있는 작품은 건너뜁니다. 다시 처리하려면 `--force`를 씁니다. 한 페이지라도 실패한 작품은 저장하지 않습니다.
- 기본 워커는 GPU 3개와 ANE 3개입니다. `--gpu-workers`, `--ane-workers`로 바꿉니다. ANE 워커도 감지는 GPU에서 합니다.

## 구조

- 감지는 960×672, 672×960, 960×960 중 여백이 가장 적은 크기를 쓰고 남는 부분을 채웁니다.
- 긴 변이 짧은 변의 2배를 넘으면 겹치게 나눠 처리합니다.
- 인식은 글자 줄 너비를 몇 단계로 묶습니다. GPU는 8줄씩, ANE는 1줄씩 처리합니다.

크기를 고정하지 않으면 ONNX Runtime의 Core ML 실행은 CPU보다 느렸습니다.

## 측정 (2026-12-29)

M4 Max 64GB에서 2030×2880 합성 한국어 페이지 19장을 반복해 측정했습니다. 이 폴더로 정리하기 전 시험 코드의 결과이며, 이미지 디코딩과 모델 로드는 제외했습니다. 다중 프로세스 결과는 8초씩 한 번 측정했습니다.

| 구성 | 페이지/초 | 일치한 줄 |
| --- | ---: | ---: |
| ONNX CPU, 한 장씩 | 7.7 | 439/456 |
| ONNX CPU, 12장 동시 | 15.6 | 439/456 |
| GPU 워커 1개 | 41.7 | 439/456 |
| GPU 4개 | 87.8 | 439/456 |
| GPU 3개 + ANE 3개 | 152.2 | 439/456 |

정리한 `run.py`로 같은 페이지의 AVIF 파일을 처리한 결과입니다. 디코딩, 결과 저장, 모델 로드를 포함하며 기본 워커(GPU 3개 + ANE 3개)로 한 번씩 측정했습니다.

| 페이지 수 | 시간 | 페이지/초 |
| ---: | ---: | ---: |
| 19 | 3.0초 | 6.3 |
| 361 | 9.5초 | 38.1 |
| 1,444 | 21.9초 | 65.9 |

361페이지와 1,444페이지의 차이로 계산한 지속 처리량은 초당 약 87페이지입니다. 일치한 줄은 439/456으로 같았습니다.

실제 만화 페이지의 인식률은 아직 확인하지 않았습니다. TurboOCR 기록과는 페이지와 측정 조건이 달라 직접 비교할 수 없습니다.

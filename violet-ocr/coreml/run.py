"""OCR downloaded works on Apple Silicon with fixed-size Core ML models."""
from __future__ import annotations

import argparse
import math
import multiprocessing
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ocr_common

DEFAULT_MODELS = ROOT / ".runtime" / "coreml"
REC_ONNX = "korean_PP-OCRv5_rec_mobile.onnx"
DET_SHAPES = [(2560, 1792), (1792, 2560), (2560, 2560)]
# Read doubtful lines again with a slightly different crop and keep the most
# confident text. Padding is (horizontal, vertical), relative to the line height.
RETRY_BELOW = 0.9
CROP_PADDING = [(0, 0), (0, -0.05), (0.05, 0.05)]
# The GPU gains from batching; the Neural Engine is faster one line at a time.
REC_WIDTHS = {
    "gpu": (8, [160, 320, 640, 1280]),
    "ane": (1, [160, 320, 480, 640, 960, 1280]),
}


def model_name(kind: str, batch: int, height: int, width: int) -> str:
    return f"{kind}_{batch}x{height}x{width}"


def choose_det_shape(height: int, width: int) -> tuple[int, int]:
    """Pick the shape that the scaled image fills with the least padding."""
    def rank(shape):
        scale = min(shape[0] / height, shape[1] / width)
        used = height * width * scale * scale / (shape[0] * shape[1])
        return used, scale

    return max(DET_SHAPES, key=rank)


def choose_width(width: int, widths: list[int]) -> int:
    return next((item for item in widths if item >= width), widths[-1])


def tile_spans(length: int, short: int) -> list[tuple[int, int, int, int]]:
    """Split a long side into (core start, core end, crop start, crop end)."""
    if length <= short * 2:
        return [(0, length, 0, length)]
    count = math.ceil(length / (short * 1.4))
    margin = round(short * 0.1)
    edges = [round(length * i / count) for i in range(count + 1)]
    return [(a, b, max(0, a - margin), min(length, b + margin)) for a, b in zip(edges, edges[1:])]


def decode_ctc(indices, confidences, characters: list[str]) -> tuple[str, float]:
    text, scores, previous = [], [], 0
    for index, confidence in zip(indices, confidences):
        index = int(index)
        if index and index != previous:
            text.append(characters[index])
            scores.append(float(confidence))
        previous = index
    return "".join(text).strip(), sum(scores) / len(scores) if scores else 0.0


class Engine:
    def __init__(self, device: str, models: Path):
        import coremltools as ct
        import cv2
        import onnxruntime as ort
        from rapidocr.ch_ppocr_det.utils import DBPostProcess

        cv2.setNumThreads(1)
        units = ct.ComputeUnit

        def load(name, unit):
            return ct.models.MLModel(str(models / f"{name}.mlpackage"), compute_units=unit)

        self.batch, self.widths = REC_WIDTHS[device]
        rec_unit = units.CPU_AND_GPU if device == "gpu" else units.CPU_AND_NE
        self.det = {s: load(model_name("det", 1, *s), units.CPU_AND_GPU) for s in DET_SHAPES}
        self.rec = {w: load(model_name("rec", self.batch, 48, w), rec_unit) for w in self.widths}
        session = ort.InferenceSession(str(models / REC_ONNX), providers=["CPUExecutionProvider"])
        metadata = session.get_modelmeta().custom_metadata_map
        self.characters = ["", *metadata["character"].splitlines(), " "]
        self.boxes = DBPostProcess(thresh=0.3, box_thresh=0.5, max_candidates=1000,
                                   unclip_ratio=1.3, use_dilation=True, score_mode="fast")

    def detect(self, image):
        import cv2
        import numpy as np

        height, width = image.shape[:2]
        shape = choose_det_shape(height, width)
        scale = min(shape[0] / height, shape[1] / width)
        h, w = max(1, round(height * scale)), max(1, round(width * scale))
        canvas = np.zeros((*shape, 3), np.uint8)
        canvas[:h, :w] = cv2.resize(image, (w, h))
        blob = cv2.dnn.blobFromImage(canvas, 1 / 127.5, mean=(127.5,) * 3)
        heat = self.det[shape].predict({"x": blob})["map"][:, :, :h, :w]
        boxes, _ = self.boxes(heat.astype(np.float32), (height, width))
        return boxes

    def recognize(self, image, boxes, threshold: float) -> list[dict]:
        texts = {}
        pending = range(len(boxes))
        for padding in CROP_PADDING:
            for number, text, confidence in self.read_lines(image, boxes, pending, padding):
                if number not in texts or confidence > texts[number][1]:
                    texts[number] = (text, confidence)
            pending = [number for number in pending if texts[number][1] < RETRY_BELOW]
        texts = {n: item for n, item in texts.items() if item[0] and item[1] >= threshold}
        results = []
        for number in sorted(texts):
            text, confidence = texts[number]
            poly = [[int(round(float(x))), int(round(float(y)))] for x, y in boxes[number]]
            xs, ys = zip(*poly)
            results.append({"text": text, "confidence": round(confidence, 4),
                            "bbox": [min(xs), min(ys), max(xs), max(ys)], "poly": poly})
        return results

    def read_lines(self, image, boxes, numbers, padding):
        import cv2
        import numpy as np

        groups = {w: [] for w in self.widths}
        for number in numbers:
            quad = np.asarray(boxes[number], np.float32)
            w = max(np.linalg.norm(quad[0] - quad[1]), np.linalg.norm(quad[2] - quad[3]))
            h = max(np.linalg.norm(quad[0] - quad[3]), np.linalg.norm(quad[1] - quad[2]))
            if h >= w * 1.5:
                quad, w, h = quad[[1, 2, 3, 0]], h, w
            dx, dy = padding[0] * h, padding[1] * h
            across = (quad[1] - quad[0]) / max(np.linalg.norm(quad[1] - quad[0]), 1) * dx
            down = (quad[3] - quad[0]) / max(np.linalg.norm(quad[3] - quad[0]), 1) * dy
            quad = np.float32([quad[0] - across - down, quad[1] + across - down,
                               quad[2] + across + down, quad[3] - across + down])
            w, h = max(1, int(w + 2 * dx)), max(1, int(h + 2 * dy))
            wanted = max(8, math.ceil(48 * w / h))
            bucket = choose_width(wanted, self.widths)
            wanted = min(wanted, bucket)
            corners = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
            crop = cv2.warpPerspective(image, cv2.getPerspectiveTransform(quad, corners), (w, h),
                                       flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
            line = cv2.resize(crop, (wanted, 48)).transpose(2, 0, 1) / 127.5 - 1
            groups[bucket].append((number, line))

        for bucket, lines in groups.items():
            for start in range(0, len(lines), self.batch):
                chunk = lines[start : start + self.batch]
                batch = np.zeros((self.batch, 3, 48, bucket), np.float32)
                for row, (_, line) in enumerate(chunk):
                    batch[row, :, :, : line.shape[2]] = line
                output = self.rec[bucket].predict({"x": batch})
                for row, (number, _) in enumerate(chunk):
                    yield number, *decode_ctc(
                        output["idx"][row], output["conf"][row], self.characters
                    )

    def read(self, image, threshold: float) -> list[dict]:
        import numpy as np

        height, width = image.shape[:2]
        vertical = height >= width
        texts = []
        for start, end, left, right in tile_spans(max(height, width), min(height, width)):
            tile = image[left:right] if vertical else image[:, left:right]
            tile = np.ascontiguousarray(tile)
            for item in self.recognize(tile, self.detect(tile), threshold):
                dx, dy = (0, left) if vertical else (left, 0)
                a, b, c, d = item["bbox"]
                item["bbox"] = [a + dx, b + dy, c + dx, d + dy]
                item["poly"] = [[x + dx, y + dy] for x, y in item["poly"]]
                center = (b + d) / 2 + dy if vertical else (a + c) / 2 + dx
                # Boxes in the overlap belong to the tile that owns their center.
                if start <= center < end:
                    texts.append(item)
        return texts


ENGINE: Engine | None = None


def start_worker(devices, models: Path) -> None:
    global ENGINE
    ENGINE = Engine(devices.get(), models)


def recognize_page(page: int, path: str, threshold: float) -> dict:
    import numpy as np
    from PIL import Image

    with Image.open(path) as source:
        image = np.ascontiguousarray(np.asarray(source.convert("RGB"))[:, :, ::-1])
    height, width = image.shape[:2]
    texts = ENGINE.read(image, threshold)
    return {"page": page, "width": width, "height": height,
            "dialogues": ocr_common.group_into_dialogues(texts, width, height)}


def work_images(folder: Path) -> list[tuple[int, str]]:
    """Require the one-based numbering used by fast-dl before scheduling OCR."""
    images = ocr_common.get_sorted_images(str(folder)) if folder.is_dir() else []
    if not images:
        raise ValueError(f"no images in {folder}")
    for expected, (page, _) in enumerate(images, start=1):
        if page != expected:
            raise ValueError(f"expected page {expected}, found {page} in {folder}")
    return images


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="+", help="Work IDs already downloaded to --images")
    parser.add_argument("--images", type=Path, default=ROOT / "tmp")
    parser.add_argument("--output", type=Path, default=ROOT / "raw-coreml")
    parser.add_argument("--models", type=Path, default=DEFAULT_MODELS)
    parser.add_argument("--gpu-workers", type=int, default=3)
    parser.add_argument("--ane-workers", type=int, default=3)
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--force", action="store_true", help="OCR works that already have a result")
    args = parser.parse_args()
    ocr_common.configure_text_output()

    devices = ["gpu"] * args.gpu_workers + ["ane"] * args.ane_workers
    if not devices:
        parser.error("at least one worker is required")
    names = {model_name("det", 1, *shape) for shape in DET_SHAPES}
    names |= {model_name("rec", REC_WIDTHS[d][0], 48, w) for d in devices for w in REC_WIDTHS[d][1]}
    if not (args.models / REC_ONNX).exists() or any(
        not (args.models / f"{name}.mlpackage").exists() for name in names
    ):
        parser.error("Core ML models are missing; run coreml/convert.py first")

    failed, works = 0, []
    for work_id in dict.fromkeys(args.ids):
        if not work_id.isdigit():
            parser.error(f"invalid work ID: {work_id}")
        if (args.output / f"{work_id}.json").exists() and not args.force:
            print(f"skip {work_id}")
            continue
        try:
            works.append((work_id, work_images(args.images / work_id)))
        except (OSError, ValueError) as error:
            print(f"FAILED {work_id}: {error}", file=sys.stderr)
            failed += 1
    if not works:
        return 1 if failed else 0

    context = multiprocessing.get_context("spawn")
    queue = context.Queue()
    for device in devices:
        queue.put(device)
    with ProcessPoolExecutor(len(devices), context, start_worker, (queue, args.models)) as pool:
        start = time.perf_counter()
        jobs = [(work_id, [pool.submit(recognize_page, n, path, args.threshold) for n, path in images])
                for work_id, images in works]
        pages_done = 0
        for work_id, futures in jobs:
            try:
                pages = [future.result() for future in futures]
            except Exception as error:
                print(f"FAILED {work_id}: {error}", file=sys.stderr)
                failed += 1
                continue
            ocr_common.save_ocr_result(
                {"articleId": work_id, "totalPages": len(pages), "threshold": args.threshold,
                 "ocrBackend": "coreml", "pages": pages}, str(args.output))
            pages_done += len(pages)
            print(f"ok {work_id}: {len(pages)} pages", flush=True)
        elapsed = time.perf_counter() - start
        print(f"{pages_done} pages in {elapsed:.1f}s including model load "
              f"({pages_done / elapsed:.1f} pages/s)")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

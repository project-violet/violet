"""Convert Korean PP-OCRv5 mobile models to fixed-size Core ML packages."""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from coreml.run import DEFAULT_MODELS, DET_SHAPES, REC_ONNX, REC_WIDTHS, model_name

BASE_URL = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5"
SOURCES = {
    "det": (
        "ch_PP-OCRv5_det_mobile.onnx",
        "det/ch_PP-OCRv5_det_mobile.onnx",
        "4d97c44a20d30a81aad087d6a396b08f786c4635742afc391f6621f5c6ae78ae",
    ),
    "rec": (
        REC_ONNX,
        f"rec/{REC_ONNX}",
        "cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b",
    ),
}


def fetch(kind: str, models: Path) -> None:
    name, url_path, expected = SOURCES[kind]
    path = models / name
    if not path.exists():
        print(f"Downloading {name}", flush=True)
        partial = path.with_suffix(".part")
        with urllib.request.urlopen(f"{BASE_URL}/{url_path}", timeout=60) as response:
            partial.write_bytes(response.read())
        os.replace(partial, path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise SystemExit(f"SHA-256 mismatch: {path}. Delete it and run again.")


def convert_one(kind: str, batch: int, height: int, width: int, models: Path) -> None:
    import coremltools as ct
    import numpy as np
    import onnx
    import onnxruntime as ort
    import torch
    from onnx2torch import convert
    from onnxruntime.tools.onnx_model_utils import make_input_shape_fixed

    shape = (batch, 3, height, width)
    target = models / f"{model_name(kind, batch, height, width)}.mlpackage"
    with tempfile.TemporaryDirectory(dir=models) as folder:
        fixed, folded = f"{folder}/fixed.onnx", f"{folder}/folded.onnx"
        model = onnx.load(models / SOURCES[kind][0])
        make_input_shape_fixed(model.graph, "x", list(shape))
        onnx.save(model, fixed)

        # ONNX Runtime folds the shape arithmetic that a fixed input makes constant.
        options = ort.SessionOptions()
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        options.optimized_model_filepath = folded
        session = ort.InferenceSession(fixed, options, providers=["CPUExecutionProvider"])
        network = convert(onnx.shape_inference.infer_shapes(onnx.load(folded))).eval()

        class Wrapper(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.network = network

            def forward(self, x):
                y = self.network(x)
                if kind == "det":
                    return y
                # Reduce on the device instead of copying 11,947 classes per step.
                confidence, index = y.max(-1)
                return confidence, index.int()

        sample = np.random.default_rng(0).uniform(-1, 1, shape).astype("float32")
        tensor = torch.from_numpy(sample)
        with torch.no_grad():
            difference = np.abs(network(tensor).numpy() - session.run(None, {"x": sample})[0]).max()
            if difference > 1e-3:
                raise RuntimeError(f"{target.name}: PyTorch differs from ONNX by {difference}")
            traced = torch.jit.trace(Wrapper().eval(), tensor, check_trace=False)

        names = ["map"] if kind == "det" else ["conf", "idx"]
        converted = ct.convert(
            traced,
            inputs=[ct.TensorType(name="x", shape=shape, dtype=np.float32)],
            outputs=[ct.TensorType(name=name) for name in names],
            minimum_deployment_target=ct.target.macOS15,
            compute_precision=ct.precision.FLOAT16,
            skip_model_load=True,
        )
        temporary = Path(folder) / target.name
        converted.save(str(temporary))
        if target.exists():
            shutil.rmtree(target)
        os.replace(temporary, target)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=DEFAULT_MODELS)
    parser.add_argument("--force", action="store_true", help="Convert existing packages again")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--one", nargs=4, metavar=("KIND", "BATCH", "HEIGHT", "WIDTH"),
                        help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.models.mkdir(parents=True, exist_ok=True)
    if args.one:
        convert_one(args.one[0], *map(int, args.one[1:]), args.models)
        return 0

    for kind in SOURCES:
        fetch(kind, args.models)
    specs = [("det", 1, h, w) for h, w in DET_SHAPES]
    specs += [("rec", batch, 48, w) for batch, widths in REC_WIDTHS.values() for w in widths]

    def run(spec) -> bool:
        name = model_name(*spec)
        if (args.models / f"{name}.mlpackage").exists() and not args.force:
            print(f"skip {name}", flush=True)
            return True
        command = [sys.executable, __file__, "--models", str(args.models), "--one", *map(str, spec)]
        result = subprocess.run(command, capture_output=True, text=True)
        print(f"{'ok' if result.returncode == 0 else 'FAILED'} {name}", flush=True)
        if result.returncode:
            print(result.stderr[-2000:], file=sys.stderr)
        return result.returncode == 0

    with ThreadPoolExecutor(max(1, args.jobs)) as pool:
        return 0 if all(list(pool.map(run, specs))) else 1


if __name__ == "__main__":
    raise SystemExit(main())

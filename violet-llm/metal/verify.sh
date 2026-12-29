#!/bin/bash
# Compare a private build with stock on the same GGUF slices, with no server.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
dest="$(cd "${1:?usage: verify.sh build-directory [model-dir] [stock-release]}" && pwd)"
model="${2:-$HOME/models/Qwen4-35B-A3B-GGUF}"
stock="${3:-$HOME/models/llama.cpp-b13729/llama-b13729}"
out="$dest/results"
mkdir -p "$out"
python3 "$here/weights.py" "$model" > "$dest/weights.tsv"
python3 "$here/layers.py" "$model" > "$dest/graph.tsv"
python3 "$here/dense.py" "$model" >> "$dest/graph.tsv"
test "$(wc -l < "$dest/weights.tsv")" -eq 7
test "$(wc -l < "$dest/graph.tsv")" -eq 11
"$dest/bench" "$dest/kernels.metal" "$dest/weights.tsv" 71 963 0 > "$out/kernels.csv"
python3 "$here/compare.py" "$dest/graph" "$dest/graph.tsv" "$stock" "$dest/runtime" "$out"

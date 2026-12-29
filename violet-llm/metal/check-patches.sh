#!/bin/bash
# Apply to a disposable source archive, leaving the input checkout unchanged.
set -euo pipefail
source_repo="${1:?usage: check-patches.sh /path/to/llama.cpp}"
here="$(cd "$(dirname "$0")" && pwd)"
base=a7309679fed956cbe27856a5e013835b8c658db5
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
git -C "$source_repo" archive "$base" | tar -xf - -C "$scratch"
cd "$scratch"
for name in m4-moe m4-moe-fusion; do
    git apply --check "$here/$name.patch"
done
for name in m4-hc mtp-incremental gdn-incremental profile-incremental draft-incremental general-incremental literals-incremental; do
    git apply "$here/$name.patch"
done
flags=(-std=c++17 -Icommon -Iinclude -Iggml/include)
c++ "${flags[@]}" -fsyntax-only "$here/test-literals.cpp"
if [[ -n "${VIOLET_LLAMA_DIR:-}" || -n "${VIOLET_GGUF:-}" ]]; then
    lib="${VIOLET_LLAMA_DIR:?set an absolute path to the built dylibs}"
    c++ "${flags[@]}" "$here/test-literals.cpp" -L"$lib" -Wl,-rpath,"$lib" -lllama-common -lllama -lggml-base -o ./test-literals
    ./test-literals "${VIOLET_GGUF:?set an absolute path to the first Qwen4 GGUF shard}"
fi

#!/bin/bash
# This temporary build reads the flag at each kernel selection, for A/B timing.
set -euo pipefail
dest="$(cd "${1:?directory produced by build.sh}" && pwd)"
src="$dest/paired-src"
if [[ ! -x "$dest/paired-build/bin/libggml-metal.1.dylib" ]]; then
    mkdir "$src"
    cp -R "$dest/src/." "$src/"
    sed -i '' 's/static const bool enabled = std::getenv("VIOLET_DISABLE_TUNING")/const bool enabled = std::getenv("VIOLET_DISABLE_TUNING")/' "$src/ggml/src/ggml-metal/ggml-metal-device.cpp"
    cmake -S "$src" -B "$dest/paired-build" -G Ninja -DGGML_METAL=ON -DGGML_METAL_EMBED_LIBRARY=ON \
     -DGGML_NATIVE=OFF -DCMAKE_BUILD_TYPE=Release -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_TOOLS=OFF \
     -DLLAMA_BUILD_SERVER=OFF -DLLAMA_BUILD_EXAMPLES=OFF
    cmake --build "$dest/paired-build" --target ggml-metal -j 6
fi
if [[ "${VI_BUILD_ONLY:-}" == 1 ]]; then exit 0; fi
mkdir -p "$dest/results"
for seed in 7 19 47 94; do
    VI_PAIRED=1 DYLD_LIBRARY_PATH="$dest/paired-build/bin" \
        "$dest/graph" "$dest/graph.tsv" /dev/null "$seed" \
        > "$dest/results/paired-$seed.csv" 2>"$dest/results/paired-$seed.log"
    grep -q "q5_K_f32_violet_single" "$dest/results/paired-$seed.log"
    grep -q "q8_0_f32_nsg=4" "$dest/results/paired-$seed.log"
done

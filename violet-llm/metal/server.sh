#!/bin/bash
# Optional local server for general decoding and OCR discovery.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
runtime="$here/../.runtime/llama-violet-b13729-hc"
if [[ ! -x "$runtime/llama-server" ]]; then
    runtime="$here/../.runtime/llama-violet-b13729-fused"
fi
if [[ ! -x "$runtime/llama-server" ]]; then
    runtime="$here/../.runtime/llama-violet-b13729"
fi
mtp_runtime="$here/../.runtime/llama-violet-b13729-guided"
if [[ ! -x "$mtp_runtime/llama-server" ]]; then
    mtp_runtime="$here/../.runtime/llama-violet-b13729-profile"
fi
if [[ ! -x "$mtp_runtime/llama-server" ]]; then
    mtp_runtime="$here/../.runtime/llama-violet-b13729-gdn"
fi
if [[ ! -x "$mtp_runtime/llama-server" ]]; then
    mtp_runtime="$here/../.runtime/llama-violet-b13729-mtp"
fi
if [[ "${VIOLET_SLOTS:-4}" == 1 && "${VIOLET_MTP:-0}" =~ ^[12]$ && -x "$mtp_runtime/llama-server" ]]; then
    runtime="$mtp_runtime"
fi
general_runtime="$here/../.runtime/llama-violet-b13729-general"
if [[ "${VIOLET_SLOTS:-4}" == 1 && "${VIOLET_MTP:-0}" =~ ^[02]$ && -x "$general_runtime/llama-server" ]]; then
    runtime="$general_runtime"
fi
bin="${VIOLET_LLAMA_DIR:-$runtime}/llama-server"
model="${VIOLET_GGUF:-$HOME/models/Qwen4-35B-A3B-GGUF/Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf}"
if [[ ! -x "$bin" || ! -f "$model" ]]; then
    printf '%s\n' "Check VIOLET_LLAMA_DIR and VIOLET_GGUF. See metal/README.md." >&2
    exit 1
fi
case "${VIOLET_MTP:-0}" in
    0) spec=(--spec-type none) ;;
    1|2) spec=(--spec-type draft-mtp --spec-draft-n-max "$VIOLET_MTP") ;;
    *) printf '%s\n' 'VIOLET_MTP must be 0, 1 or 2.' >&2; exit 2 ;;
esac
exec "$bin" -m "$model" --host 127.0.0.1 --port 18082 \
    -np "${VIOLET_SLOTS:-4}" -c "${VIOLET_CONTEXT:-8192}" "${spec[@]}"

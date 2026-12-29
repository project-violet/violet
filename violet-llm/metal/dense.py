from weights import records
from pathlib import Path
import sys

seen = set()
for path in sorted(Path(sys.argv[1]).glob('*.gguf')):
    with path.open('rb') as f:
        for kind, name, dims, offset in records(f):
            if kind==8 and dims in ((256,8192),(512,2048)) and dims not in seen and not name.startswith('blk.40.'):
                seen.add(dims)
                print(*dims, offset, path.resolve(), sep='\t')

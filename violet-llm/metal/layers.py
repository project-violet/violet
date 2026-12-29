"""Select representative real gate, up and down tensors, one block per format."""
from weights import records
from pathlib import Path
import sys

found = {}
for path in sorted(Path(sys.argv[1]).glob('*.gguf')):
    with path.open('rb') as f:
        for kind, name, dims, offset in records(f):
            found[name] = (kind,*dims,offset,path.resolve())
for layer in [0,10,32]:
    for proj in ['gate','up','down']:
        print(layer, *found[f'blk.{layer}.ffn_{proj}_exps.weight'], sep='\t')

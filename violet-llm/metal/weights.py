"""Locate one tensor per expert layout without mapping or copying model weights."""
import struct
import sys
from pathlib import Path


def records(f):
    def num(fmt):
        return struct.unpack('<'+fmt, f.read(struct.calcsize('<'+fmt)))[0]

    def string():
        return f.read(num('Q')).decode()

    def value(kind):
        if kind == 8:
            return string()
        if kind == 9:
            element = num('I')
            for _ in range(num('Q')):
                value(element)
            return
        return num('BbHhIif?xxQqd'[kind])

    assert f.read(4) == b'GGUF' and num('I') == 3
    tensors, fields = num('Q'), num('Q')
    alignment = 32
    for _ in range(fields):
        key = string()
        v = value(num('I'))
        if key == 'general.alignment':
            alignment = v
    rows = []
    for _ in range(tensors):
        name = string()
        dims = tuple(num('Q') for _ in range(num('I')))
        kind, offset = num('I'), num('Q')
        if '_exps.weight' in name or kind == 8:
            rows.append((kind, name, dims, offset))
    base = (f.tell()+alignment-1)//alignment*alignment
    for kind, name, dims, offset in rows:
        yield kind, name, dims, base+offset


if __name__ == '__main__':
    layouts = {12: ('q4_K',144), 13: ('q5_K',176), 14: ('q6_K',210), 23: ('iq4_xs',136)}
    seen = set()
    for path in sorted(Path(sys.argv[1]).glob('*.gguf')):
        with path.open('rb') as f:
            for kind, name, dims, offset in records(f):
                if kind==8 and dims in ((256,8192),(512,2048)) and (kind,dims) not in seen:
                    print('q8_0', 272, *dims, 1, offset, path.resolve(), sep='\t')
                    seen.add((kind,dims))
                if (kind,dims) in seen or kind not in layouts or name.startswith('blk.40.'):
                    continue
                if dims not in ((2048,512,256),(512,2048,256)):
                    continue
                seen.add((kind,dims))
                tag, size = layouts[kind]
                assert offset + size * (dims[0]//256) * dims[1]*dims[2] <= path.stat().st_size
                print(tag, size, *dims, offset, path.resolve(), sep='\t')
                print(name, tag, file=sys.stderr)

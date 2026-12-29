"""Alternate full runs between the original and tuned ggml libraries."""
import csv
import filecmp
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def compare(tmp, exe, manifest, stock, tuned, seed):
    lines = {}
    order = [('stock', stock), ('tuned', tuned)]
    if seed in (19, 94):
        order.reverse()
    for name, lib in order:
        env = dict(os.environ, DYLD_LIBRARY_PATH=str(lib))
        env.pop('VIOLET_DISABLE_TUNING', None)
        env.pop('VI_PAIRED', None)
        with (tmp / (name+'.log')).open('w') as log:
            proc = subprocess.run([str(exe), str(manifest), str(tmp / (name+'.bin')), str(seed)],
                                  env=env, stdout=subprocess.PIPE, stderr=log, text=True)
        if proc.returncode:
            raise RuntimeError((tmp / (name+'.log')).read_text())
        lines[name] = proc.stdout.splitlines()
    log = (tmp/'tuned.log').read_text()
    for marker in ['q8_0_f32_violet4', 'q8_0_f32_nsg=4', 'iq4_xs_f32_violet',
                   'q5_K_f32_violet_single', 'q4_K_f32_violet', 'q6_K_f32_violet']:
        assert marker in log, marker
    assert '_violet' not in (tmp/'stock.log').read_text()
    filecmp.clear_cache()
    assert filecmp.cmp(tmp/'stock.bin', tmp/'tuned.bin', shallow=False)
    print(seed, 'matched bytes:', (tmp/'stock.bin').stat().st_size, flush=True)
    for name, content in lines.items():
        times = list(csv.DictReader(content))
        assert len(times) == 20
        for row in times:
            yield dict(row, seed=seed, backend=name)


if __name__ == '__main__':
    exe, manifest, stock, tuned, out = map(Path, sys.argv[1:])
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for seed in (7, 19, 47, 94):
            rows.extend(compare(Path(tmp), exe, manifest, stock, tuned, seed))
    with (out/'graphs-blocks.csv').open('w') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

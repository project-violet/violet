"""Summarize the four interleaved ggml timing runs (latency, not tokens/s)."""
import csv
from pathlib import Path
from statistics import median
import sys

folder = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent/'results'
rows = []
for seed in (7,19,47,94):
    with (folder/f'paired-{seed}.csv').open() as f:
        runs = list(csv.DictReader(f))
    assert len(runs) == 40
    rows.extend(runs)
values = {}
for layer, batch in dict.fromkeys((r['layer'],r['batch']) for r in rows):
    group = [r for r in rows if r['layer']==layer and r['batch']==batch]
    stock, tuned = [median(float(r['median_us']) for r in group if r['backend']==b)
                    for b in ('stock','tuned')]
    values[layer, batch] = (stock, tuned)
    print(f'{layer:>6} {batch:>2} {stock:8.2f} {tuned:8.2f} {100*(1-tuned/stock):6.2f}%')
for batch in ('1','2','4','8','16','17'):
    a,b = [sum(v) for v in zip(*(values[layer,batch] for layer in ('0','10','32')))]
    print(f'3 MoE layers, batch {batch:>2}: {a:.2f} -> {b:.2f} us, {100*(1-b/a):.2f}% less')

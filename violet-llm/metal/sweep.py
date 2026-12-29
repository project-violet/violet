from pathlib import Path
import sys
print(Path(sys.argv[1]).read_text())
for tag,k in [('q4_K',2048),('q5_K',512),('q5_K',2048),('iq4_xs',2048),('q6_K',512)]:
    for r in [1,2,4,8]:
        if r == 4 or (r == 2 and tag in ("q4_K","q6_K")): continue
        rg = k == 512 and tag=='q5_K'
        f = f'kernel_mul_mv_{tag}_f32_rg_impl<{r}, 2>' if rg else f'kernel_mul_mv_{tag}_f32_impl<{r}>'
        print(f'template [[host_name("trial_{tag}_{k}_{r}")]] kernel kernel_mul_mv_id_t kernel_mul_mv_id<mmv_fn<{f}>>;')

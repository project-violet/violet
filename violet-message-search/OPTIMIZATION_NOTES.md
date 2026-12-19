# Message Search Optimization Notes

Date: 2026-07-05

This note records the optimization attempts around `contains` / `wcontains` in
`violet-message-search`. It is intentionally a working note, not a final design
document.

## Starting Point

The first suspicion was that `wcontains` and `wcontains-many` were slow because
they were doing extra work per selected work. Profiling showed the opposite for
the message-search service itself:

- `wcontains-many` over a few hundred works usually finished in a few
  milliseconds inside `violet-message-search`.
- The slow path was mostly the web/backend route around it, especially graph
  lookup and author work-id lookup before backend-side caches were added.
- For full `contains`, the real bottleneck was scanning tens of millions of
  messages and fuzzy-scoring millions of candidates.

Representative full `contains` profile after earlier top-k and candidate
improvements:

```text
contains: query A (take=500)
candidates=45904212 scored=14070567 exact=1 fuzzy=14070566 score_ms~=1.7-1.9s

contains: query B (take=500)
candidates=45904212 scored=19858232 exact=110 fuzzy=19858122 score_ms~=1.5s
```

So the remaining hot path is effectively:

```text
millions of fuzzy candidates * RapidFuzz CachedPartialRatio::similarity
```

## Profiling Added

Two profiling layers were added.

`FSCM_PROFILE=1` logs search-level phases from Rust:

- candidates
- scored
- exact / fuzzy counts
- candidate / score / sort / take timings

`FSCM_RF_PROFILE=1` adds C++ RapidFuzz counters:

- `similarity_calls`
- `impl_calls`
- `window_calls`, `window_iters`, `distance_calls`
- `prefix_ratio_calls`, `suffix_ratio_calls`
- prefix / suffix / window elapsed time

There is also an ignored unit profiling helper:

```powershell
cargo test rapid_fuzz_partial_ratio_profile_sample -- --ignored --nocapture
```

Useful knobs:

```powershell
$env:FSCM_RF_PROFILE_SAMPLE='2000000'
$env:FSCM_RF_PROFILE_CUTOFF='80'
$env:FSCM_RF_PROFILE_QUERY='example-query'
```

The unit profile is synthetic and should be used for A/B checks only. The server
profile is the source of truth for real workload impact.

## Optimizations Tried

### Avoid sorting all scored results

The full-sort path was replaced with top-k retention. This moved `sort_ms` from
hundreds or thousands of milliseconds to effectively zero for full `contains`.
This was a clear win and does not change result ordering because the same
score/correctness order is preserved for the retained top-k.

### Avoid candidate vector clone for full search

For full search, the code now searches `store.messages` directly instead of
cloning all `Arc<Message>` values into a candidate vector. This removed
`candidate_ms` from the hot full-search path.

### Avoid CString copy per message

The Rust binding now passes message pointer + length to C++ instead of creating
a `CString` for every candidate. This reduced `score_ms` noticeably in the full
scan case and also made NUL bytes safe in message text.

### Exact-first contains

For `contains`, exact substring matches are scored as `100` before fuzzy scoring.
If exact matches already fill `take`, fuzzy scoring can be skipped completely.

This is extremely effective for short/common exact queries, where exact matches
can fill the requested result count. It has little effect on rare long queries
with only a few exact matches.

### Global cutoff across Rayon workers

Each worker keeps a local top-k, and a shared atomic global cutoff publishes the
best known worst-score once a worker has enough results. This gives RapidFuzz a
higher `score_cutoff` earlier, allowing internal early exits. The improvement was
small but measurable and should be lossless because candidates below an already
filled top-k cutoff cannot enter the final top-k.

### Compact in-memory message store

The initial in-memory layout kept every message behind an `Arc<Message>` and
stored cloned `Arc`s in both the global message list and the per-article map.
That layout avoided string duplication, but it still created one heap allocation
per message plus atomic reference-count traffic whenever a result entered the
top-k heap.

The store was first changed to keep messages in one contiguous `Vec<Message>`
and to store per-article candidates as compact message indexes. The top-k heap
now keeps only the message index, score, and correctness value, then resolves
the index only when producing final API results.

That still left one heap allocation per `Message.message` string. The next
step packs message text into a single byte arena:

```text
Vec<MessageMeta>      // article id, page, text range, score metadata
Vec<u8> message_bytes // all normalized message text
```

The hot search loop now carries compact message indexes, builds a temporary
`StoredMessage` view from `MessageMeta + message_bytes`, and passes the borrowed
`&str` to RapidFuzz. API JSON field names and route shapes are unchanged.

The stored payload was also compacted for the default build:

- `MessageRaw` is present only with the `raw` feature.
- article id and page are stored as `u32`.
- OCR correctness and rectangle coordinates are stored as `f32`.

This targets both startup memory and full-scan search speed. Startup avoids
millions of per-message `Arc` allocations and steady-state message `String`
headers/allocations. Search avoids pointer chasing, atomic `Arc` clones in the
top-k heap, and some memory bandwidth from oversized metadata.

### Flat binary startup format

The arena store reduced steady-state memory, but JSON startup still had a high
temporary peak because each split was loaded as:

```text
JSON bytes -> Vec<Message> with per-message String allocations -> arena store
```

The `.fscm` format stores the runtime layout directly:

```text
magic/version/flags/counts
fixed-size MessageMeta records
contiguous normalized message bytes
```

`raw-compress` writes `merged-N.fscm` files, and the server loader accepts only
`.fscm` paths. Loading the flat file appends records directly to `MessageStore`
and reads the byte block directly into `message_bytes`, avoiding the
intermediate `Vec<Message>` and per-message `String` allocations.

The fscm compression path is intentionally optimized for throughput rather than
low memory use. Raw files are parsed and normalized in parallel, each worker
builds a local flat writer, and the results are merged by split before the final
files are written. This can use substantially more memory while generating the
dataset, but it moves the expensive JSON parse and Hangul normalization work off
the sequential path.

The format is intentionally simple and little-endian. It does not depend on Rust
struct layout or padding, but it keeps metadata and bytes in mmap-friendly
contiguous sections so a future loader can replace the read path with mmap
without changing the generated file shape.

### Prefix/suffix edge upper bound

RapidFuzz `partial_ratio` checks full-length windows and then shorter prefix /
suffix edge alignments. For those edge alignments, a length-only upper bound is:

```text
max_score = 200 * min(query_len, edge_len) / (query_len + edge_len)
```

If this bound cannot beat the current cutoff or current best score, the edge
candidate is skipped before calling `cached_ratio.similarity`.

This removed a large portion of prefix/suffix `ratio` calls. In the synthetic
profile, prefix+suffix ratio calls dropped by roughly two thirds. Real server
impact was visible but not proportional because the window/distance pass remains
significant.

### Leaf-window distance cutoff

A later attempt passed a cutoff into RapidFuzz `cached_indel.distance`.

Applying the cutoff to every window was a failure. `scores[]` is also used for
window pruning, and saturated distances made pruning more conservative. In the
unit profile, `window_iters` exploded and runtime got much worse.

The retained version applies distance cutoff only when `cell_diff == 1`, i.e. at
leaf windows that will not be split again. At that point a saturated distance is
used only to decide whether the candidate can improve `cutoff_dist`, so it should
not affect the final score/alignment.

Synthetic A/B with `FSCM_RF_PROFILE_SAMPLE=2000000`:

```text
without leaf cutoff: wall_ms~=2539
with leaf cutoff:    wall_ms~=1886
```

This did not always translate strongly to the observed server query timings, but
it is a small, localized, lossless-looking optimization.

## Attempts Rejected Or Deferred

### Full-window distance cutoff

Rejected because it increased window exploration dramatically by storing
saturated values in `scores[]`.

### Range creation delay in prefix/suffix loops

Tried to check `s1_char_set` before constructing `Range`. In the synthetic
profile it was neutral to slower, likely because the extra iterator arithmetic
and branch shape outweighed the tiny saved object creation. Reverted.

### AVX2 build experiment

Tried as a build-level experiment, but the observed search profile did not
improve enough to keep it.

### Thread-local scratch reuse for partial_ratio

Tried reusing the temporary `scores`, `windows`, and `new_windows` vectors used
by the RapidFuzz `partial_ratio_impl` window pass. The goal was to remove
per-candidate vector allocation from the C++ FFI hot path while keeping the
same scoring semantics.

Because `RapidFuzz-cpp` is a submodule, keeping the experiment local to this
repository required a binding-local helper that mirrored the RapidFuzz
`partial_ratio_impl` logic and swapped only the temporary storage for
thread-local scratch buffers. This avoided shared mutable state across Rayon
workers, but it duplicated too much RapidFuzz internals in `cxx/main.cpp`.

Representative server runs with the scratch path enabled:

```text
case A fuzzy=19858227 score_ms=1622.514
case B fuzzy=14070567 score_ms=1965.427
```

The result was not clearly better than the existing implementation. This
suggests that allocator churn is not a major part of the remaining hot path;
the dominant cost is still the actual Indel/LCS distance work in RapidFuzz.
The experiment was reverted because the complexity and duplicated internals did
not justify the unclear gain.

### Upper-bound dry run over candidates

A previous proven-bound dry run showed potential skips, but the bound-checking
cost made total runtime worse in that form. It should not be enabled without a
cheaper precomputed representation.

### Rust byte-overlap upper-bound pruning

Tried a Rust-side branch-and-bound check before calling RapidFuzz for
`CachedPartialRatio`. The bound was based on byte multiset overlap:

```text
overlap = sum(min(query_byte_count[b], message_byte_count[b]))
upper_bound ~= 200 * overlap / (min(query_len, message_len) + overlap)
```

This is intended to be lossless for the current byte-based C++ binding: any
partial-ratio window/edge comparison is still bounded by the maximum possible
LCS implied by query/message byte overlap. Candidates were skipped only when the
upper bound was strictly below the current top-k cutoff.

Representative server results:

```text
query A scored=8852873  bound_pruned=148402   score_ms=2681
query B scored=13108993 bound_pruned=961574   score_ms=1970
query C scored=12606815 bound_pruned=1463752  score_ms=1835
```

The skip rate was only about 1.6% to 10.4%, while the byte-overlap bound had to
scan every fuzzy candidate that reached this stage. The reduced RapidFuzz calls
did not pay for the extra Rust-side scan. This implementation was reverted.

The conclusion is that naive byte-overlap is a safe but too-loose bound for this
data. Frequent bytes in the Hangul-disassembled representation make overlap
easy to satisfy even when the candidate cannot realistically rank well. A useful
lossless pruning layer needs a tighter and cheaper representation, such as
q-gram or segment-aware filtering, preferably with precomputed per-message
metadata.

### Segment filter dry run

Tried a dry-run segment filter based on the PASS-JOIN-style pigeonhole idea:
derive a maximum allowed Indel distance from the final top-k cutoff, split the
query into `max_distance + 1` exact segments, and count how many fuzzy
candidates would contain at least one segment. Results were not used to filter;
the run only measured candidate selectivity and retained-result misses.

Representative server result:

```text
query C converted_len=18 take=500
cutoff=72.222 max_dist=10 segments=11 min_segment_len=1
fuzzy_checked=14070566 segment_candidates=13944253
retained_checked=499 retained_missed=0
segment_candidate_ratio=0.991023 segment_ms=3502.992
```

This was not useful. The final cutoff was only about `72`, so the lossless
distance bound allowed `10` edits for an 18-byte converted query. Splitting into
`11` segments forced `min_segment_len=1`, which makes the candidate condition
almost meaningless: about 99.1% of fuzzy candidates still passed. The dry-run
itself added about 3.5 seconds because it rescanned candidates without an index.

Raising the minimum segment length manually, for example to `3`, would likely
reduce candidates but would no longer be a proven lossless filter at this
cutoff. A lossless segment filter only looks promising when the top-k cutoff is
high enough that segments remain selective naturally, roughly when segment
lengths stay above the very common 1-2 byte range.

## Remaining Headroom

The current full-search bottleneck is mostly the number of fuzzy candidates. The
big future wins are probably structural rather than micro-optimizations.

Most promising options:

- `3-gram` or similar inverted index: high possible impact, high memory and
  implementation risk.
- length-sorted candidate storage: lower risk, may reduce full-scan overhead but
  probably not the main `score_ms` cost.
- more compact message storage: already yielded a lower-allocation layout by
  using contiguous messages and per-article indexes. Further reductions would
  require a larger packed-string arena or on-disk format change.
- byte/char multiset upper-bound prefilter: lossless in principle, but the
  naive on-the-fly byte-overlap version was too loose and too expensive. It
  should only be revisited with compact precomputed message metadata and better
  selectivity.
- thread-local scratch reuse: low semantic risk, but the measured impact was
  unclear and a local implementation duplicated RapidFuzz internals, so it is
  not worth keeping unless future allocator profiling shows a real allocation
  bottleneck.
- segment filter-and-verify: lossless in principle, but the measured low-cutoff
  case produced 1-byte segments and a 99% candidate ratio. It should not be
  pursued for broad `contains` unless future profiling shows much higher
  cutoffs and naturally selective segments.

If optimization work resumes later, start from explicit counters such as:

```text
prefilter_checked
prefilter_would_skip
prefilter_ms
rapidfuzz_calls
```

Do not enable a candidate prefilter permanently unless server logs show that its
skip rate is high enough to pay for its own memory and CPU cost. As of the
experiments above, the remaining safe wins are not obvious; further work likely
requires either deeper RapidFuzz internals work or a larger indexed search
design.

## Resident search on the Korean FSCM corpus at 8f93e91

Reproduce with a release build and a new process per run. Use `--dump`
after the file path only when local result inspection is needed. It prints
the matching dialogue when the raw feature is enabled.

```sh
FSCM_PROFILE=1 cargo run --release --features raw --example query_bench -- /path/to/merged-0.fscm
```

The table shows median engine time in milliseconds across three alternating
runs of each binary on Apple silicon, from baseline `5efbe0e`. Each query
requested 100 results with a cold result cache. Timings exclude loading,
JSON encoding and HTTP. The resident corpus had 46,307,303 records. The ID
range 1,500,000 through 3,500,000 selected 21,643,268 records.

| Scope | Query | Baseline ms | Optimized ms |
| --- | --- | ---: | ---: |
| Full | 보고 | 66.1 | 31.3 |
| Full | 친구 | 54.4 | 8.1 |
| Full | 다녀왔어 | 46.2 | 5.0 |
| Full, fuzzy fallback | 보고해줘 | 1000.7 | 136.8 |
| Full, fuzzy fallback | 돌아오면얘기 | 1316.9 | 565.9 |
| Full, fuzzy fallback | 제대로들려줘 | 1046.2 | 152.5 |
| Range | 친구 | 446.4 | 38.6 |
| Range | 보고 | 441.0 | 32.9 |

- Full substring searches of at least four converted bytes scan blocks of
  2,048 records. A match must fit inside a single normalized message.
  Out-of-order or overlapping offsets use the per-record scan.
- For partial ratios up to 64 query bytes, a bit-parallel longest common
  subsequence bound skips windows that cannot reach the current cutoff.
  Longer queries continue through RapidFuzz.
- Range selection sorts article lists by file position and copies them in
  order. Interleaved lists still require sorting individual indices.

Candidate counts, exact counts and all returned score and OCR confidence
pairs matched the baseline. Equal scores and confidence now use file position
as the final tie break. At a tied cutoff this can change which records appear.
All three optimized runs returned identical ordered results.

## Native Rust scoring at a65ac07

The production scorer uses keyboard bytes and the Indel normalization
`100 * (1 - distance / combined_length)`. It keeps the full and partial
ratio APIs. The short path uses one bit per query position in a 64-bit
word. Longer queries propagate shift and subtraction carries across words.
The two clipped edges reuse forward and reversed LCS rows. Equal lengths
also evaluate the opposite direction.

The resident loader builds a contiguous array of 64-bit bigram signatures
in file order. For partial queries of 5–64 bytes with a selective signature,
the engine first tries to fill the remaining results at a cutoff of 85.
The filter uses a bound on the number of missing pairs. Hash collisions
only add candidates. NEON and AVX2 select eight records per batch, with a
scalar fallback. The normal scorer verifies the survivors. If too few
qualify, the engine discards this pass and reruns the unrestricted ranking.
Such queries can pay for two scans. Mobile mode keeps its bounded scan
and uses the new scorer without building a signature array.

Large ID ranges covering over a quarter of the records can use the packed
text scan. Both exact and fuzzy stages enforce the requested IDs before
ranking. The range benchmark below avoids a temporary array of 21,643,268
indices (about 83 MiB).

### Local comparison against 8f93e91

Same 46,307,303-record file and query_bench workload as above. Three
alternating pairs of fresh processes, release builds with raw text,
100 results per query, macOS arm64. These are median engine milliseconds
from FSCM_PROFILE. The baseline used the previous nightly build and the
native version used Rust stable. Results include the toolchain change.
No HTTP, startup or JSON time is included.

| Scope | Query | C++ baseline ms | Rust ms |
| --- | --- | ---: | ---: |
| Full | 보고 | 31.59 | 11.03 |
| Full | 친구 | 8.09 | 7.38 |
| Full | 다녀왔어 | 4.94 | 5.21 |
| Full, fuzzy | 보고해줘 | 132.67 | 49.28 |
| Full, fuzzy | 돌아오면얘기 | 555.78 | 40.69 |
| Full, fuzzy | 제대로들려줘 | 156.83 | 44.03 |
| Range | 친구 | 37.06 | 7.93 |
| Range | 보고 | 33.07 | 11.72 |

All eight ordered lists matched across each pair, including raw text,
scores and coordinates. Individual fuzzy runs spanned 39.74–82.94 ms.
Median peak process RSS over this workload was 4,249 MiB before and
4,161 MiB after. Without the raw feature the extra signature array costs
about 353 MiB on this corpus. Loading builds the signatures once per file.

The optional C++ fixture compared 2.4 million score/cutoff combinations
without a mismatch. ARM64 NEON was tested locally. AVX2 was checked
against scalar results under x86-64 QEMU with AVX2 detection asserted.
No Intel hardware throughput was measured.

### Kernel experiments

A synthetic run of 7,864,320 equal-length 16-byte comparisons on Apple
silicon took about 43 ms each with u16, u32 and u64 scalar states.
Handwritten LLVM IR took 47 ms and inline AArch64 assembly took 57 ms.
The compiler already generated a shift, subtraction and AND for the row
update, followed by CNT and ADDV for the population count. Keeping a
single short scalar path avoids duplicating the kernel.

An experimental eight-lane NEON LCS loop took 18 ms on pre-transposed
equal-length input or 27 ms including transposition. That experiment
does not include grouping variable-length messages, window shifts or
cutoff pruning. At `a65ac07`, SIMD batched the fixed-width signatures
and preserved file order for the variable-length scorer.

## Resident bitmap index

Resident searches over 2–64 converted bytes use length buckets in shards
of 65,536 records. Each bitmap word covers 64 messages. Exact substring
search intersects the query bigram rows and verifies the message text. Once
enough verified hits have OCR confidence of at least 1, only candidates at
or above that confidence need verification. The profile's exact count now
tracks verified hits and can vary with worker scheduling.

The initial bitmap implementation visited messages with at least half of
the query bigrams first (60% for short queries). That pass supplies a
top-k score for searching the remaining messages. An underfilled heap
supplies zero. Both passes respect
the article filter, avoid double-counting, and prune only through bounds
on common bytes, common bigrams and message length. The split controls
visit order. File position still breaks score and confidence ties. The
scorer now checks clipped edges separately from interior windows on long
messages. The heap lowers its pruning threshold by one floating-point step
so rounding a percentage back to a fraction cannot discard a tie.

Contiguous articles use a range. Articles split across runs fall back to
individual indices. The resident loader allocates the original-text column
only when it encounters stored OCR. The bitmap index itself is larger than
the old eight-byte signature. Memory can increase on corpora with longer
messages, stored originals, or builds without `raw`. Mobile mode skips the
index. No FSCM conversion is required.

### Comparison with a65ac07

```sh
cargo build --release --features raw --example query_bench
FSCM_PROFILE=1 target/release/examples/query_bench /path/to/merged-0.fscm --extended
```

Both versions used the extended benchmark driver, stable Rust release
builds with `raw`, and the same 46,307,303 keyboard-only records on macOS
arm64. Each of three alternating pairs started fresh processes. Queries
requested 100 results with a cold result cache. Range queries included IDs
1,500,000 through 3,500,000. Median engine times exclude process startup,
HTTP, and JSON encoding. All 24 ordered JSON results matched in all three
pairs, including scores, OCR text and coordinates. Use `--dump` only when
the output can safely include dialogue.

| Operation | Query | a65ac07 ms | Bitmap ms |
| --- | --- | ---: | ---: |
| Contains | 보고 | 10.24 | 1.87 |
| Contains | 친구 | 6.89 | 1.17 |
| Contains | 다녀왔어 | 5.40 | 1.86 |
| Contains | 보고해줘 | 50.31 | 10.66 |
| Contains | 돌아오면얘기 | 42.13 | 21.06 |
| Contains | 제대로들려줘 | 50.93 | 7.89 |
| Contains, range | 친구 | 8.34 | 1.71 |
| Contains, range | 보고 | 11.50 | 1.67 |
| Contains | 아 | 89.04 | 2.66 |
| Contains | 뭐 | 66.83 | 0.92 |
| Contains | 보고싶었어 | 3.64 | 1.08 |
| Contains | 끝나면연락해줘 | 175.39 | 39.94 |
| Contains | 천천히얘기해줄래 | 168.86 | 50.50 |
| Contains | 내일아침까지기다려줘 | 206.30 | 67.46 |
| Contains | xqzvkjwxy | 234.27 | 112.59 |
| Contains | abcdefg12345 | 191.14 | 87.51 |
| Contains | aaaaaaaa | 146.52 | 17.61 |
| Contains | 오랜만이야 | 5.19 | 1.00 |
| Contains | 말해줄수있어 | 46.48 | 17.30 |
| Contains | 정확하게말해봐 | 180.45 | 32.98 |
| Similar | 보고 | 63.82 | 2.33 |
| Similar | 보고해줘 | 65.46 | 4.33 |
| Similar | 제대로들려줘 | 74.94 | 7.04 |
| Similar | 천천히얘기해줄래 | 81.03 | 12.35 |

Median summed engine time per process fell from 2,016.49 to 505.65 ms
(3.99×). Median peak process RSS fell from 4,162 to 4,027 MiB. Startup
through loading, estimated from time to the first profile line minus the
first query time, ranged from 1.09–1.16 s before and 0.85–1.19 s after.
The host file cache was not flushed. The slowest test remains a low-overlap
query, where weak bounds still admit millions of messages.

## Compact resident metadata

The resident loader now stores a search key in eight bytes per message.
It holds a 32-bit text offset, a 16-bit byte count and the OCR confidence
in units of 0.0001. A key uses a separate full-width entry if a field
overflows, hits the reserved marker or fails a bit-for-bit round trip.
Coordinates use four 16-bit integers with an independent fallback for
fractional, negative and out-of-range values. The fallback also preserves
signed zero. The FSCM input format and output JSON fields are unchanged.

Every 64 rows share a bitmap of article and page boundaries. A population
count through a row selects its location in the list of runs. Ranking can
skip this lookup for unscoped queries. Only the returned rows need their
rectangles and optional raw text. The mobile reader keeps its two bounded
buffers and reads display metadata when materializing results.

Savings depend on page grouping, stored raw text and how often full-width
values occur. In particular, an arena offset past 4 GiB uses a wide key.
The optional check below compares the loaded columns against each source
record and checks that the article index covers every message in order.
Run it on a machine with room for the resident index.

```sh
FSCM_VERIFY_PATH=/path/to/merged-0.fscm cargo test --release --features raw --lib verify_resident_metadata -- --ignored --nocapture
```

### Comparison with 64ce44a

The file contained 46,307,303 keyboard-only messages across 110,234
articles. All records passed the metadata check. The extended benchmark
above ran in fifteen pairs of fresh macOS arm64 release processes with
`raw`, varying which build ran first. All 24 top-100 JSON responses
matched byte for byte in every pair. These are medians. Engine times
exclude startup, HTTP and serialization.

| Measure | 64ce44a | Compact metadata |
| --- | ---: | ---: |
| Peak RSS (MiB) | 4,027.25 | 3,022.94 |
| 24 queries combined (ms) | 481.11 | 392.72 |
| Contains 끝나면연락해줘 (ms) | 37.92 | 35.57 |
| Contains 천천히얘기해줄래 (ms) | 50.07 | 39.54 |
| Contains 내일아침까지기다려줘 (ms) | 68.89 | 50.13 |
| Contains 보고 in range (ms) | 1.49 | 1.72 |
| Contains 다녀왔어 (ms) | 1.75 | 1.92 |
| Similar 천천히얘기해줄래 (ms) | 11.77 | 11.75 |

The median peak fell by 1,004 MiB (24.9%). The summed query time fell
18.4%. Individual medians varied, with some short and range queries
taking up to 0.23 ms longer. These measurements describe the benchmark
process. They do not measure a long-running service with cached responses.

## Position bounds for resident contains

For messages of 25 bytes or more, the resident loader records byte presence
in five overlapping spans measured from each end. It spends up to 416 MiB
on these bitmaps across all loaded files. A bucket that does not fit uses
the existing byte and bigram bounds. File layout and mobile search stay
unchanged.

For queries of 11–23 converted bytes, the seed pass now requires 60% of
the query pairs rounded up, capped at ten. It defers messages longer
than 48 bytes (64 for queries of 21–23 bytes). The second pass checks
full windows and clipped prefixes and suffixes separately when the score
cutoff is high enough. Bitmap counts combine eight rows at a time using
carry-save addition. See [the proof and reproducible tie checks](PREFILTER_PROOF.md)
for why changing the visit order and excluding candidates preserves ranking.

### Comparison with ac33f8a

The extended benchmark ran ten alternating pairs of fresh macOS arm64
release processes with `raw` on the same 46,307,303 keyboard-only records.
Each pair returned identical ordered JSON for all 24 searches with
`take=100` and cold result caches. Times below are medians. Query times
exclude startup, HTTP and serialization.

| Measure | ac33f8a | Position bounds |
| --- | ---: | ---: |
| Peak process RSS (MiB) | 3,022.98 | 3,456.31 |
| Estimated startup (s) | 0.855 | 1.009 |
| 24 queries combined (ms) | 394.38 | 305.46 |
| Contains 끝나면연락해줘 (ms) | 33.85 | 12.85 |
| Contains 돌아오면얘기 (ms) | 18.39 | 8.35 |
| Contains 천천히얘기해줄래 (ms) | 38.99 | 21.53 |
| Contains 내일아침까지기다려줘 (ms) | 52.22 | 36.96 |
| Contains 정확하게말해봐 (ms) | 31.01 | 16.57 |
| Contains 보고해줘 (ms) | 9.70 | 9.86 |
| Contains 친구 (ms) | 1.21 | 1.34 |

In one profile of `끝나면연락해줘`, six hits were exact in both builds.
The fuzzy count fell from 1,797,514 to 432,798. The median total time
fell 22.5%, while some short queries took up to 0.16 ms longer. The
largest observed peak RSS was 3,456.625 MiB (3.625 GB). A different
corpus, concurrent requests or a growing result cache can raise this
figure. The service has no hard 4 GB process limit.

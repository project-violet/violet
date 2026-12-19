# Fast Search for Comic Message

## How to run?

```sh
cargo run -r --bin raw-compress -- --raw-dir ../violet-ocr/raw --output-dir data
cargo run -r --bin fast-search-rs -- 127.0.0.1 12332 --data-paths data/merged-0.fscm
```

Use `--splits N` only when you want to generate multiple `.fscm` files.

## Dialogue recommendations (experimental)

Run the resident server above. For example, send two IDs from your local corpus.

```sh
curl -s http://127.0.0.1:12332/recommend -H 'Content-Type: application/json' \
  -d '{"ids":[101,102],"method":"distinctive","minMatches":2,"nearby":true,"limit":12}'
```

To start from a line of dialogue, send `{"dialogue":"내일 만나"}`.
For work-level AND, send `{"dialogue":["내일 만나","도서관"]}` with up to eight phrases.
Each phrase must match an exact substring of a single indexed OCR line in
the same work. The lines may be on different pages. Each phrase accepts
2–100 Korean syllables ignoring whitespace. The server picks the
highest-confidence matching page per phrase per work and mines other lines
within one page of any selected page. Each work counts once. The response
includes distinct additional zero-based pages in `otherPages` when present.
It skips lines containing any query phrase and excludes all
directly matched works from recommendations, including those beyond the sample
limit. The response reports the number of direct matches in works as
`dialogueCount` and the sampled sources as `scenes` with zero-based pages.
You can also supply up to 63 explicit `ids` with a query. These take priority
as whole-work examples, leaving the remaining slots for scene sampling.
Dialogue searches default to `nearby: true`. This controls recommendation
scoring only. It does not constrain the input phrases. Set it to false to score whole
works. When sampling, matches at the start or end of an OCR line have priority
because the index loses word boundaries. Windows sharing two long lines with
the sample are skipped. After ranking, identical long evidence passages (the
strongest match and adjacent lines) are collapsed before pagination.

* The server samples OCR lines with confidence ≥ 0.7 from 1–64 examples,
  extracting 3–7 contiguous Korean syllables from normalized keyboard text.
  Spaces and some legacy characters can be lost. This discovers recurring
  substrings, including partial words. It does not infer semantic synonyms.
* Examples sharing at least 20 distinct five-to-seven-syllable phrases in
  their scene windows or the first four pages of manual examples are grouped
  transitively. Grouping and sampling are heuristics.
* A first pass counts distinct works for up to 4,096 candidates. The server
  drops phrases with no matches beyond their sampled support or with document
  frequency above `clamp(floor(N/10), 10, 10000)`. It selects up to 32 phrases,
  favoring diverse support and suppressing overlaps. A second pass records
  matching pages for other works. Only the latest example set is cached.
* For manual examples or fewer than eight sampled scenes, the `distinctive`
  base weight is `max(0.25, groups - 1) × ln((N + 1) / df)²`.
  Here `groups` counts supporting example groups, `N` is the corpus size in works
  and `df` counts works containing that phrase.
* With eight or more sampled scenes, require two supporting groups, suppress
  overlapping fragments, and filter out background phrases. Weight by group
  support plus same-page support, multiplied by the square root of IDF capped
  at 5 before taking the root. For dialogue alone with at least 64 additional
  scenes, check up to 512 of them for recurrence within one page of the query.
  Multiply by `ln(1 + confirming works)`, dropping unconfirmed phrases.
* In `coverage` mode every base
  weight is 1. Each phrase contributes once. Scores are percentages of the total
  active weight matched in a work, or its best three-page window when `nearby`
  is true. They are not probabilities.
* Send `adjustments` such as `[{"text":"기다려줘","weight":2,"required":true}]`
  using phrases from the response. Multipliers range from 0 (disabled) to 3.
  Required phrases and `minMatches` must fit in the same scoring window.
  `excludeIds` hides works. Use `offset` and `limit` (1–60) for pagination.
* `results[].matches[].term` indexes `terms`. Both term and page indices start
  at zero. Each match includes a rectangle in image pixels, confidence and
  an OCR excerpt. `elapsedMs` measures server work including cache wait.
  HTTP 413 indicates that the 1.5 million hit budget was exceeded. The
  streaming `--mobile` server returns HTTP 501.

## Mobile / bounded-memory full-corpus search

```sh
fast-search-rs 127.0.0.1 12332 --mobile --memory-budget-mb 512 --search-threads 4 \
  --data-paths /data/merged-0.fscm
```

This scans **all records** in existing FSCM files, without loading the corpus or
the per-article message index into RAM. No conversion or reduced dataset is
required. Desktop startup and caching remain the default without `--mobile`.

`--memory-budget-mb` accepts 128–1024 MiB (default 512). It sizes bounded internal
allocations; it is **not an OS-enforced RSS/PSS or device-wide memory limit**.
On the measured Y700 full corpus, 512 MiB used about 168 MiB process RSS;
256 MiB used about 89 MiB, with sentence/random searches roughly 0.4–0.6 seconds
slower. See [MOBILE_BENCHMARK.md](MOBILE_BENCHMARK.md) for measurements and limits.
Each record buffer uses at most one eighth of the budget and 1,048,576 records;
each text buffer uses at most one eighth and 32 MiB. Two blocks are reused: one
is scored while a reader thread fills the other. A bounded handoff transfers
ownership without copying blocks or accumulating a queue. Only top-k indices are kept;
raw text is fetched for final results. Linux/Android receives advisory file-cache
release requests after each processed block. The OS can ignore these requests.
Allocator/runtime overhead and shared OS file cache must be measured separately.

Mobile mode disables the unbounded result cache and admits one data operation at
a time. Concurrent search, article, or list requests receive HTTP **503** instead
of accumulating work. `--search-threads` accepts 1–8 (default 4).

The existing contains/similar, article, multi-article and ID-range APIs work with
mobile storage. Score and correctness ordering is preserved; equal-score,
equal-correctness ties may select different messages, as with parallel desktop
search. `contains` checks exact matches and performs any required fuzzy scoring
within each block, so it reads the corpus only once. Once the global top-k is
filled with exact matches, subsequent blocks skip fuzzy scoring. Earlier fuzzy
results are evicted by later exact matches. All scopes currently scan file metadata; there is no disk search
index yet, and full searches can take substantially longer than resident search.

Progress and cancellation are available directly from FSCM:

```sh
curl http://127.0.0.1:12332/mobile/status
curl -X POST http://127.0.0.1:12332/mobile/cancel
```

Status reports active/cancelled, scanned/planned records, total corpus records,
and the configured allocation budget. Scanned records count completed scoring
blocks, not reader prefetch. Cancellation is checked at block boundaries and during metadata
decoding; the interrupted search returns HTTP **409**, never a partial success.
These controls have not yet been integrated into the Violet Web UI. A disconnected
HTTP client does not automatically cancel its search. Set `FSCM_TIMEOUT_MS` on the
web backend above the observed full-search latency (default there is 30 seconds).

Queries are capped at 4096 UTF-8 bytes. Mobile article responses are capped at
10,000 records, raw response bytes at one sixteenth of the budget, and article ID
list cardinality is bounded. Oversized records/responses or corrupt files fail
explicitly rather than growing buffers without limit. Keep FSCM files immutable
while the server is running.

To cross-compile a Debian ARM64/proot executable on an x86-64 Docker host:

```sh
docker build -f Dockerfile.mobile-build --output type=local,dest=./mobile-dist .
```

The resulting `mobile-dist/fast-search-rs-mobile` requires Debian-compatible
glibc. Run it inside proot on Android.

## Article ID range search

`/contains/:query` and `/similar/:query` accept inclusive `id_min` and
`id_max` query parameters. Either bound can be omitted. Invalid or reversed
bounds return HTTP 400; a range with no indexed works returns an empty array.
The range is applied before scoring and result limits, and is part of the cache key.

```text
http://localhost:22332/contains/hello?id_min=4031374&id_max=4170232&limit=100
```

`22332` is the host port in the local Docker Compose configuration; the service
still listens on `12332` inside the container. This feature does not require
rebuilding the `.fscm` data file.

Violet Web accepts `from`/`to` (inclusive `YYYY-MM-DD`) and `idMin`/`idMax`
on `/api/message-search`. It converts the publication dates in the content DB
to a minimum/maximum Hitomi ID and intersects this with any explicit ID bounds.
This is an ID envelope: publication dates do not always follow ID order, so it
is not a strict per-result publication-date filter. No dated works produces
empty results, not an unrestricted search.

### Restored dialogue text

Run the server with `cargo run --features raw --bin fast-search-rs -- 127.0.0.1 12332 --data-paths /path/to/merged-0.fscm`
to include `Raw` in article and search responses. Stored original text is preserved.
If original text is absent, both resident and mobile modes reconstruct Korean from
the stored two-set keyboard text. This is best effort: removed spaces, literal
English versus keyboard input, ambiguous syllable boundaries, and characters lost
by the legacy encoder (notably final ㅊ) cannot be recovered exactly. The FSCM file
and search keys are not modified.

## Native scoring and verification

Cargo uses stable Rust for both similarity scorers. Neither Cargo nor the
Docker image needs RapidFuzz, CMake, bindgen, or a C++ compiler. The HTTP API
and FSCM layout are unchanged. The resident server indexes byte and bigram
presence by message length for converted queries of 2–64 bytes. It can use
the same index for broad ID ranges. Mobile mode keeps its bounded scan.

The resident loader stores compact text ranges, confidence values and
rectangles, with full-width storage for values that cannot round-trip.
Messages on the same page share an article and page number. No data
migration is required.

For resident `contains`, the loader reserves up to 416 MiB across all
files for byte positions near the ends of long messages. Buckets that
do not fit still use the byte and bigram index. See the
[proof of the pruning bounds and tie handling](PREFILTER_PROOF.md).

With `raw` and 46.3 million keyboard-only messages, median peak process
RSS was 3.38 GiB in the [extended benchmark](OPTIMIZATION_NOTES.md#position-bounds-for-resident-contains).
Only the extra position bitmaps have a 416 MiB budget. Total RSS depends
on message lengths, page grouping, [full-width metadata](OPTIMIZATION_NOTES.md#compact-resident-metadata)
and the unbounded resident response cache. Files with original OCR text
also use a column of 12-byte ranges and the original bytes.

The optional reference test is the only consumer of the old C++ wrapper.
Run it from this directory with a C++17 compiler and the pinned submodule
available. It compares both scorers with the old implementation at several
cutoffs, including the exact score.

```sh
git submodule update --init cxx/RapidFuzz-cpp
mkdir -p target/reference
c++ -std=c++17 -O2 -Icxx/RapidFuzz-cpp -c cxx/main.cpp -o target/reference/main.o
ar rcs target/reference/libvio_reference.a target/reference/main.o
rustc --edition 2021 -O cxx/compare.rs -L target/reference -o target/reference/compare
target/reference/compare
```

Run `cargo test --release` and `cargo test --release --features raw` for the
standalone Rust tests. See [optimization notes](OPTIMIZATION_NOTES.md) for
the full-corpus benchmark and limitations.

# Why the resident bitmap filter preserves the top results

For a resident `contains` search, every eligible message that could enter
the top results must reach the scorer or be verified as an exact match.
This includes candidates tied on score that could win on OCR confidence
or file order. The argument below applies to the bounds in
[`prefilter.rs`](src/message/prefilter.rs) for 2–64 converted query bytes.
It assumes valid records with comparable confidence values and the window
semantics of [`CachedPartialRatio`](src/binding.rs). Candidate counts and
runtime depend on the data and the order in which workers find matches.

## Score and eligible windows

Let $n$ be the number of keyboard bytes in the query. The API excludes
messages shorter than $n$. Eligible comparisons include every length-$n$
window and every shorter nonempty prefix and suffix. With equal input
lengths they also include the reverse direction, clipping the query.
For each comparison the
two lengths are $n$ and $m$, with $1 \le m \le n$. Let $k$ be their longest
common subsequence (LCS) length. The score for that comparison is

$$
S = 100\left(1-\frac{n+m-2k}{n+m}\right) = \frac{200k}{n+m}.
$$

The message score is the maximum over those comparisons. To reject a
message at cutoff $c$, the filter must rule out **every** comparison with
$S \ge c$. One possible comparison is enough to keep the message.

## Required bytes and adjacent pairs

Since $m \ge k$, any qualifying comparison satisfies

$$
c \le \frac{200k}{n+m} \le \frac{200k}{n+k}
\quad\Longrightarrow\quad
k \ge K = \left\lceil\frac{nc}{200-c}\right\rceil.
$$

At least $K$ query positions must have a matching byte somewhere in the
message. The bitmap counts query positions, including repetitions. The
same message byte may satisfy several bitmap lookups. That can only
increase the count. The same reasoning applies to collisions between
bitmap keys and to repeated or hashed adjacent pairs.

Of the $n-1$ pairs in the query, deleting the $n-k$ unmatched bytes can
break at most two pairs each. Inserting the $m-k$ other bytes can break at
most one pair each. At most $D=2(n-k)+(m-k)$ original pairs can be lost.
In the reverse comparison, clipping one end of the query first loses
$n-m$ pairs. The remaining losses are at most $2(m-k)+(n-k)$, giving
the same $D$ in total.

For $c > 200/3$, the score inequality gives $m \le 200k/c-n$, so

$$
D \le n+(200/c-3)k \le n+(200/c-3)K.
$$

The second inequality uses the negative coefficient of $k$.
`min_pairs` subtracts the floor of this upper bound from $n-1$ and
clamps the result to zero. For lower cutoffs it requires zero pairs.
A byte or pair count below its required minimum rules out the message.

## Stronger bounds for long messages

The optional edge index covers messages of at least 25 bytes. The second
pass uses it for queries up to 23 bytes at $c > 200/3$. The message is
strictly longer than the query, so reverse comparisons cannot arise.
A candidate passes if **any** of the following three cases is possible.

1. **Full window.** With $m=n$, the LCS must have at least
   $F=\lceil nc/100\rceil$ bytes. At most $3(n-F)$ pairs can be lost.
   The bitmap must show at least $F$ bytes and $\max(0,3F-2n-1)$ pairs.
2. **Clipped prefix.** For a matched query position $i$ and prefix position
   $j$ (both zero-based), the offsets differ by the unmatched bytes before
   that match. Therefore $i-(n-k) \le j \le i+(m-k)$. We can bound both
   unknowns using $k \ge K$ and $k \ge \lceil(n+m)c/200\rceil$. As $m$
   increases by one, the latter ceiling increases by at most one, so
   $m-\lceil(n+m)c/200\rceil$ is nondecreasing. Its largest value for a
   clipped prefix is at $m=n-1$. Define
   $I=\max(0,n-1-\lceil(2n-1)c/200\rceil)$. Every possible $j$ lies in
   the half-open interval $[\max(0,i-(n-K)),\min(n-1,i+I+1))$.
3. **Clipped suffix.** Reversing both byte strings preserves the LCS
   length. Apply the same prefix condition from the right end, reading
   query positions in reverse order.

`Window::covering_span` selects a stored span that covers the **entire**
interval. If no span covers it, the filter credits that query position
as a possible match. With $u$ uncovered positions it needs only
$\max(0,K-u)$ positive lookups on the tested side. A qualifying alignment
must therefore pass its own side's test. Buckets without edge storage
skip all three extra tests and retain the byte and pair bounds.

## Ranking, parallel workers and ties

A score of 100 requires $m=n=k$, so an exact substring is necessary and
sufficient. The exact pass verifies text after checking all pairs. Once
the requested number of exact matches with confidence at least 1 exists,
a lower-confidence row cannot displace them. Higher confidence and ties
are still checked. Each exact hit fills one slot before fuzzy ranking.

The fuzzy seed pass visits rows at or above a chosen pair count. The
remaining pass visits its complement. A deferred bucket belongs entirely
to the remaining pass. Both passes use the same pair bitmap to partition
rows. Hash collisions can change which pass visits a row, but cannot
remove a row from both passes or put it in both heaps.

A worker publishes a positive cutoff only after filling its heap with
distinct hits for all remaining slots. A score strictly below that cutoff
already loses to enough messages, even if they all came from one worker.
The maximum published cutoff has the same property. A stale read can only
admit extra work. A partially filled seed heap supplies zero. The merge
orders hits by decreasing score, decreasing confidence and increasing
file position, as defined in [`message.rs`](src/message.rs).

The argument above uses real arithmetic. The implementation lowers the
heap score by one `f64` step with `next_down` before dividing by 100.
Before rounding a bound to an integer, it subtracts `1e-9` for required
counts and adds `1e-9` for allowed losses. These guards favor keeping
ties. The checks below exercise the actual floating-point boundaries.
They do not constitute formal verification of the Rust implementation.

## Example and regression checks

For `끝나면연락해줘`, $n=19$ and the final 100th score was approximately
$81.081081$. At that threshold $K=13$, $F=16$ and $I=3$. A full window
needs at least nine adjacent pairs. An aligned byte of a clipped prefix
can shift at most six positions left or three right. Earlier cutoffs can
be lower, so more candidates may reach the scorer during the search.

Run the [tests](src/message/prefilter/tests.rs) from `violet-message-search`.

```sh
cargo test --release --lib message::prefilter::tests -- --nocapture
FSCM_VERIFY_PATH=/path/to/merged-0.fscm cargo test --release --features raw --lib verify_resident_partial_ties -- --ignored --nocapture
```

For each $n$ from 2 through 64, the first command generates every possible
$(m,k)$ and checks all attainable cutoffs at or below its score. The run
covered 25,130,115 combinations, including 47,838 ties. For clipped
windows, a pair $(i,j)$ can belong to a length-$k$ alignment only if
$\min(i,j)+1+\min(n-1-i,m-1-j)\ge k$. The test uses this independent
condition to check the chosen span. Synthetic messages also exercise
rankings with full, partial and zero edge budgets.

The second command needs the 46,307,303-row benchmark file. It scores
each eligible message with cutoff zero and no index, sorts the results
at or above the indexed 100th score, and verifies that fewer than 100
hits beat it and at least 100 reach it. It compares ordered JSON both for the first 100 hits
and for the entire tie group together with all better hits.

| Query | Higher score | Tied at rank 100 | Compared including ties |
| --- | ---: | ---: | ---: |
| 끝나면연락해줘 | 98 | 5 | 103 |
| 천천히얘기해줄래 | 97 | 33 | 130 |
| 내일아침까지기다려줘 | 88 | 12 | 100 |
| 정확하게말해봐 | 43 | 59 | 102 |

The [benchmark](OPTIMIZATION_NOTES.md#position-bounds-for-resident-contains)
records the separate speed and memory measurements.

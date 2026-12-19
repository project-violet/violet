//! Transposed, resident-only index. One bitmap row marks all messages in
//! a length bucket that contain a given byte or byte pair. Hash collisions
//! and repeated query bytes only overestimate the number of matches.
//! See PREFILTER_PROOF.md for the bounds and the two-pass ranking argument.
use std::sync::atomic::AtomicUsize;

use super::*;

// Local IDs fit in u16. More pair rows keep the long buckets selective.
const SHARD: usize = 1 << 16;
const MAX_LEN: [usize; 11] = [1, 2, 4, 8, 12, 16, 24, 32, 48, 64, usize::MAX];
const PAIR_BITS: [u32; MAX_LEN.len()] = [1, 6, 6, 6, 7, 7, 8, 8, 9, 10, 10];
const LETTERS: usize = EDGE_KEYS + 10;
const HIGH_CONFIDENCE: usize = LETTERS;
const FIRST_PAIR: usize = HIGH_CONFIDENCE + 1;

// Hangul keyboard input distinguishes 26 lowercase and 7 shifted keys.
// Folding other bytes into occupied slots can only add candidates.
const EDGE_KEYS: usize = 33;

fn edge_key(b: u8) -> usize {
    match b {
        b'a'..=b'z' => (b - b'a') as usize,
        b'R' => 26,
        b'T' => 27,
        b'E' => 28,
        b'Q' => 29,
        b'W' => 30,
        b'O' => 31,
        b'P' => 32,
        _ => b as usize % EDGE_KEYS,
    }
}

fn letter(b: u8) -> usize {
    if b.is_ascii_digit() {
        EDGE_KEYS + (b - b'0') as usize
    } else {
        edge_key(b)
    }
}

// Half-open spans measured from each end of longer messages. One row
// answers whether a byte could match anywhere in a span, for 64 messages.
const WINDOWS: [(usize, usize); 5] = [(0, 6), (0, 10), (0, 14), (3, 18), (6, 22)];
const SIDE_ROWS: usize = WINDOWS.len() * EDGE_KEYS;
// A query of length n has clipped windows of up to n-1 bytes.
const MAX_EDGE_QUERY: usize = WINDOWS[WINDOWS.len() - 1].1 + 1;
const LONG: usize = 24;
pub(super) const EDGE_BUDGET: usize = 416 * 1024 * 1024;

#[derive(Default)]
struct Bucket {
    ids: Vec<u16>,
    bits: Vec<u64>,
    edges: Vec<u64>,
}

pub(super) struct Shard {
    base: usize,
    buckets: [Bucket; MAX_LEN.len()],
}

fn hash(pair: &[u8], level: usize) -> usize {
    let key = u16::from_le_bytes([pair[0], pair[1]]) as u32;
    FIRST_PAIR + (key.wrapping_mul(0x9e3779b1) >> (32 - PAIR_BITS[level])) as usize
}

impl Shard {
    pub(super) fn edge_bytes(&self) -> usize {
        self.buckets
            .iter()
            .map(|b| std::mem::size_of_val(&b.edges[..]))
            .sum()
    }
}

pub(super) fn build(
    messages: &metadata::Metadata,
    bytes: &[u8],
    base: usize,
    remaining_bytes: usize,
) -> io::Result<Vec<Shard>> {
    // Limit the optional index across input files. If a bucket does not
    // fit, search uses the same bigram bounds as an unindexed bucket.
    let remaining = AtomicUsize::new(remaining_bytes);
    (0..(messages.len() - base).div_ceil(SHARD))
        .into_par_iter()
        .map(|chunk| {
            let start = base + chunk * SHARD;
            let count = (messages.len() - start).min(SHARD);
            let mut buckets: [Bucket; MAX_LEN.len()] = Default::default();
            for id in 0..count {
                let len = messages.key(start + id).0.len as usize;
                let level = MAX_LEN.partition_point(|&max| max < len);
                buckets[level].ids.push(id as u16);
            }
            for (level, bucket) in buckets.iter_mut().enumerate() {
                let stride = bucket.ids.len().div_ceil(64);
                bucket
                    .bits
                    .resize(stride * (FIRST_PAIR + (1 << PAIR_BITS[level])), 0);
                if MAX_LEN[level] > LONG {
                    let words = stride * 2 * SIDE_ROWS;
                    let bytes = words * std::mem::size_of::<u64>();
                    if remaining
                        .fetch_update(AtomicOrdering::Relaxed, AtomicOrdering::Relaxed, |n| {
                            n.checked_sub(bytes)
                        })
                        .is_ok()
                    {
                        bucket.edges.resize(words, 0);
                    }
                }
                for (i, &id) in bucket.ids.iter().enumerate() {
                    let (range, correct) = messages.key(start + id as usize);
                    let text = range.bytes(bytes);
                    if !text.is_ascii() && std::str::from_utf8(text).is_err() {
                        return Err(invalid_data("invalid message UTF-8"));
                    }
                    if correct >= 1.0 {
                        bucket.bits[HIGH_CONFIDENCE * stride + i / 64] |= 1 << (i % 64);
                    }
                    for &b in text {
                        bucket.bits[letter(b) * stride + i / 64] |= 1 << (i % 64);
                    }
                    if !bucket.edges.is_empty() {
                        for (j, &(start, end)) in WINDOWS.iter().enumerate() {
                            let offset = j * EDGE_KEYS;
                            for k in start..end {
                                bucket.edges[(offset + edge_key(text[k])) * stride + i / 64] |=
                                    1 << (i % 64);
                                bucket.edges[(SIDE_ROWS
                                    + offset
                                    + edge_key(text[text.len() - 1 - k]))
                                    * stride
                                    + i / 64] |= 1 << (i % 64);
                            }
                        }
                    }
                    for pair in text.windows(2) {
                        bucket.bits[hash(pair, level) * stride + i / 64] |= 1 << (i % 64);
                    }
                }
            }
            Ok(Shard {
                base: start,
                buckets,
            })
        })
        .collect()
}

// A common subsequence of length k between the n-byte query and an
// m-byte window loses at most 2(n-k) query bigrams to deletions and
// m-k to insertions. Since m >= k and 200k/(n+m) >= cutoff, the
// bound 2n+m-3k <= n+(200/cutoff-3)k decreases with k above 2/3.
// For the reverse equal-length pass, clipping n-m bytes at one edge
// costs n-m bigrams, plus 2(m-k)+(n-k), giving the same bound.
fn min_pairs(n: usize, common: usize, cutoff: f64) -> usize {
    if cutoff <= 200.0 / 3.0 {
        return 0;
    }
    let loss = (n as f64 + (200.0 / cutoff - 3.0) * common as f64 + 1e-9).floor() as usize;
    (n - 1).saturating_sub(loss)
}

// Count up to 64 query bytes in 64 messages simultaneously. Each word
// holds one bit of each counter, least significant bit first.
// Carry-save addition handles eight rows with one carry propagation.
#[inline]
fn carry(a: u64, b: u64, c: u64) -> (u64, u64) {
    let t = a ^ b;
    (t ^ c, (a & b) | (t & c))
}

#[inline]
fn counts(rows: &[&[u64]], col: usize) -> [u64; 7] {
    let mut sums = [0u64; 7];
    let (groups, tail) = rows.as_chunks::<8>();
    for g in groups {
        let (x, a) = carry(sums[0], g[0][col], g[1][col]);
        let (x, b) = carry(x, g[2][col], g[3][col]);
        let (y, m) = carry(sums[1], a, b);
        let (x, c) = carry(x, g[4][col], g[5][col]);
        let (x, d) = carry(x, g[6][col], g[7][col]);
        let (y, n) = carry(y, c, d);
        let (z, mut bit) = carry(sums[2], m, n);
        sums[0] = x;
        sums[1] = y;
        sums[2] = z;
        for sum in &mut sums[3..] {
            let next = *sum & bit;
            *sum ^= bit;
            bit = next;
        }
    }
    for row in tail {
        let mut bit = row[col];
        for sum in &mut sums {
            let carry = *sum & bit;
            *sum ^= bit;
            bit = carry;
        }
    }
    sums
}

fn at_least(sums: &[u64; 7], threshold: usize) -> u64 {
    let mut keep = !0;
    for (j, sum) in sums.iter().enumerate() {
        if threshold & (1 << j) == 0 {
            keep |= *sum;
        } else {
            keep &= *sum;
        }
    }
    keep
}

#[derive(Clone, Copy, PartialEq)]
pub(super) enum Mode {
    Exact,
    Partial,
    Full,
}

#[derive(Clone, Copy)]
enum Pass {
    Exact,
    Seed(usize),
    Remaining(usize),
}

struct Bounds {
    pairs: usize,
    letters: usize,
    exclude: Option<usize>,
    window: Option<Window>,
}

struct Window {
    full_letters: usize,
    full_pairs: usize,
    insertions: usize,
}

impl Window {
    fn new(n: usize, cutoff: f64) -> Self {
        // k >= ceil(c * (n+m)/200). For a full length window with
        // m=n, losing a matched byte costs at most three query pairs.
        let need = |m: usize| (((n + m) as f64 * cutoff / 200.0 - 1e-9).ceil()) as usize;
        let full_letters = need(n);
        // For a clipped window, m-k is largest at m=n-1.
        let insertions = (n - 1).saturating_sub(need(n - 1));
        Self {
            full_letters,
            full_pairs: (3 * full_letters).saturating_sub(2 * n + 1),
            insertions,
        }
    }

    // A byte at i can shift left by n-k deletions and right by m-k
    // insertions. A clipped window has at most n-1 bytes.
    fn covering_span(&self, n: usize, common: usize, i: usize) -> Option<usize> {
        let first = i.saturating_sub(n - common);
        let end = (i + self.insertions + 1).min(n - 1);
        WINDOWS
            .iter()
            .position(|&(lo, hi)| lo <= first && hi >= end)
    }
}

impl Mode {
    fn bounds(self, n: usize, level: usize, cutoff: f64, pass: Pass) -> Option<Bounds> {
        let max = MAX_LEN[level];
        // The contains API filters out messages shorter than the query.
        if self != Self::Full && n > max {
            return None;
        }
        if self == Self::Exact {
            return Some(Bounds {
                pairs: n - 1,
                letters: 0,
                exclude: None,
                window: None,
            });
        }

        // m >= k implies k >= n*c/(200-c) for a score of at least c.
        let mut common = (n as f64 * cutoff / (200. - cutoff) - 1e-9).ceil() as usize;
        if self == Self::Full && cutoff > 0.0 {
            // Here m is the entire record length, so we can also rule out
            // buckets that are too short or too long even at maximum LCS.
            let min = if level == 0 {
                0
            } else {
                MAX_LEN[level - 1] + 1
            };
            let longest = (n as f64 * (200. - cutoff) / cutoff + 1e-9).floor() as usize;
            if max < common || min > longest {
                return None;
            }
            common = common.max(((n + min) as f64 * cutoff / 200. - 1e-9).ceil() as usize);
        }
        let mut pairs = min_pairs(n, common, cutoff);
        let mut exclude = None;
        // Very long messages produce many incidental pair hits. Defer
        // these entire buckets until we have a cutoff from shorter texts.
        let defer = self == Self::Partial
            && (11..=MAX_EDGE_QUERY).contains(&n)
            && max > if n <= 20 { 48 } else { 64 };
        match pass {
            Pass::Seed(_) if defer => return None,
            Pass::Remaining(_) if defer => (),
            Pass::Seed(limit) => pairs = pairs.max(limit),
            Pass::Remaining(limit) if pairs >= limit => return None,
            Pass::Remaining(limit) => exclude = Some(limit),
            Pass::Exact => unreachable!(),
        }
        if pairs > 0 && max < 2 {
            return None;
        }
        // Only strictly longer messages use the edge filter. Equal lengths
        // also allow the scorer to clip the query in the reverse direction.
        let window = (self == Self::Partial
            && cutoff > 200.0 / 3.0
            && n <= MAX_EDGE_QUERY
            && max > LONG
            && n <= MAX_LEN[level - 1]
            && matches!(pass, Pass::Remaining(_)))
        .then(|| Window::new(n, cutoff));
        Some(Bounds {
            window,
            pairs,
            letters: common,
            exclude,
        })
    }
}

impl Bucket {
    fn visit(
        &self,
        level: usize,
        q: &[u8],
        bounds: Bounds,
        only_high: bool,
        mut visit: impl FnMut(usize),
    ) {
        let stride = self.ids.len().div_ceil(64);
        let mut slots: [&[u64]; 63] = [&[]; 63];
        let rows = &mut slots[..q.len() - 1];
        for (slot, pair) in rows.iter_mut().zip(q.windows(2)) {
            *slot = &self.bits[hash(pair, level) * stride..];
        }
        let mut chars: [&[u64]; 64] = [&[]; 64];
        if bounds.letters > 0 {
            for (slot, &b) in chars.iter_mut().zip(q) {
                *slot = &self.bits[letter(b) * stride..];
            }
        }
        let mut left: [&[u64]; MAX_EDGE_QUERY] = [&[]; MAX_EDGE_QUERY];
        let mut right = left;
        let mut required = bounds.letters;
        let mut size = 0;
        let window = bounds.window.filter(|_| !self.edges.is_empty());
        if let Some(w) = &window {
            // Mirror the prefix test for suffixes. Count every position
            // without a covering span as a possible match on both sides.
            for i in 0..q.len() {
                let Some(row) = w.covering_span(q.len(), bounds.letters, i) else {
                    required = required.saturating_sub(1);
                    continue;
                };
                let a = row * EDGE_KEYS + edge_key(q[i]);
                let b = SIDE_ROWS + row * EDGE_KEYS + edge_key(q[q.len() - 1 - i]);
                left[size] = &self.edges[a * stride..];
                right[size] = &self.edges[b * stride..];
                size += 1;
            }
        }
        for col in 0..stride {
            let mut keep = if only_high {
                self.bits[HIGH_CONFIDENCE * stride + col]
            } else {
                !0
            };
            if keep == 0 {
                continue;
            }
            if bounds.pairs == rows.len() {
                for row in rows.iter() {
                    keep &= row[col];
                    if keep == 0 {
                        break;
                    }
                }
                if keep != 0 && bounds.letters != 0 {
                    keep &= at_least(&counts(&chars[..q.len()], col), bounds.letters);
                }
            } else {
                let sums = counts(rows, col);
                keep &= at_least(&sums, bounds.pairs);
                if let Some(limit) = bounds.exclude {
                    keep &= !at_least(&sums, limit);
                }
                if keep == 0 {
                    continue;
                }
                if bounds.letters > 0 {
                    let letters = counts(&chars[..q.len()], col);
                    keep &= at_least(&letters, bounds.letters);
                    if keep == 0 {
                        continue;
                    }
                    if let Some(w) = &window {
                        let full =
                            at_least(&sums, w.full_pairs) & at_least(&letters, w.full_letters);
                        if required > 0 && keep & !full != 0 {
                            keep &= full
                                | at_least(&counts(&left[..size], col), required)
                                | at_least(&counts(&right[..size], col), required);
                        }
                    }
                }
            }
            while keep != 0 {
                let i = col * 64 + keep.trailing_zeros() as usize;
                keep &= keep - 1;
                let Some(&id) = self.ids.get(i) else {
                    break;
                };
                visit(id as usize);
            }
        }
    }
}

pub(super) fn collect(
    store: &MessageStore,
    query: &str,
    scorer: &impl SimilarityMethod,
    filter: impl for<'m> Fn(&StoredMessage<'m>) -> bool + Sync,
    take: usize,
    mode: Mode,
) -> TopScoredMessages {
    let q = query.as_bytes();
    let run = |pass: Pass, cutoff: f64| {
        let high = AtomicUsize::new(0);
        let global = GlobalScoreCutoff::default();
        global.publish(cutoff);
        store
            .shards
            .par_iter()
            .fold(
                || TopScoredMessages::new(take),
                |mut top, shard| {
                    for (level, bucket) in shard.buckets.iter().enumerate() {
                        if bucket.ids.is_empty() {
                            continue;
                        }
                        let Some(bounds) = mode.bounds(q.len(), level, global.get(), pass) else {
                            continue;
                        };
                        // Once k verified exact matches have confidence >= 1,
                        // lower confidence cannot win. Still visit all ties.
                        let only_high =
                            mode == Mode::Exact && high.load(AtomicOrdering::Relaxed) >= take;
                        let mut perfect = 0;
                        bucket.visit(level, q, bounds, only_high, |id| {
                            let index = shard.base + id;
                            let message = store.message_at(index);
                            if !filter(&message) {
                                return;
                            }
                            if mode == Mode::Exact {
                                if let Some(score) = scorer.exact_similarity(message.message) {
                                    top.push_exact(index, message.correct, score);
                                    perfect += usize::from(message.correct >= 1.0);
                                }
                                return;
                            }
                            let score = scorer
                                .similarity(message.message, top.score_cutoff_with_global(&global));
                            if mode == Mode::Partial
                                && score == 100.0
                                && scorer.exact_similarity(message.message).is_some()
                            {
                                return;
                            }
                            top.push_fuzzy(index, message.correct, score);
                            top.publish_score_cutoff(&global);
                        });
                        if !only_high && perfect > 0 {
                            high.fetch_add(perfect, AtomicOrdering::Relaxed);
                        }
                    }
                    top
                },
            )
            .reduce(|| TopScoredMessages::new(take), TopScoredMessages::merge)
    };
    if mode == Mode::Exact {
        return run(Pass::Exact, 100.0);
    }

    // Visit likely matches first to establish a real top-k cutoff. This
    // split only controls visit order. The second pass covers the disjoint
    // complement, even if the seed underfills (cutoff zero). Any stricter
    // worker cutoff was backed by k hits and remains safe across both passes.
    let pairs = q.len() - 1;
    let split = if q.len() <= 10 || (mode == Mode::Partial && q.len() <= MAX_EDGE_QUERY) {
        (pairs * 3).div_ceil(5).min(10)
    } else {
        pairs.div_ceil(2)
    };
    let seed = run(Pass::Seed(split), 0.0);
    let cutoff = seed.score_cutoff();
    seed.merge(run(Pass::Remaining(split), cutoff))
}

#[cfg(test)]
mod tests;

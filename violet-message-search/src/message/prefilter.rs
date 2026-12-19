//! Transposed, resident-only index. One bitmap row marks all messages in
//! a length bucket that contain a given byte or byte pair. Hash collisions
//! and repeated query bytes only overestimate the number of matches.
use std::sync::atomic::AtomicUsize;

use super::*;

// Local IDs fit in u16. More pair rows keep the long buckets selective.
const SHARD: usize = 1 << 16;
const MAX_LEN: [usize; 11] = [1, 2, 4, 8, 12, 16, 24, 32, 48, 64, usize::MAX];
const PAIR_BITS: [u32; MAX_LEN.len()] = [1, 6, 6, 6, 7, 7, 8, 8, 9, 10, 10];
const LETTERS: usize = 42;
const HIGH_CONFIDENCE: usize = LETTERS;
const FIRST_PAIR: usize = HIGH_CONFIDENCE + 1;

fn letter(b: u8) -> usize {
    if b.is_ascii_digit() {
        32 + (b - b'0') as usize
    } else {
        b as usize % 32
    }
}

#[derive(Default)]
struct Bucket {
    ids: Vec<u16>,
    bits: Vec<u64>,
}
pub(super) struct Shard {
    base: usize,
    buckets: [Bucket; MAX_LEN.len()],
}

fn hash(pair: &[u8], level: usize) -> usize {
    let key = u16::from_le_bytes([pair[0], pair[1]]) as u32;
    FIRST_PAIR + (key.wrapping_mul(0x9e3779b1) >> (32 - PAIR_BITS[level])) as usize
}

pub(super) fn build(
    messages: &metadata::Metadata,
    bytes: &[u8],
    base: usize,
) -> io::Result<Vec<Shard>> {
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
fn counts(rows: &[&[u64]], col: usize) -> [u64; 7] {
    let mut sums = [0; 7];
    for row in rows {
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
        match pass {
            Pass::Seed(limit) => pairs = pairs.max(limit),
            Pass::Remaining(limit) if pairs >= limit => return None,
            Pass::Remaining(limit) => exclude = Some(limit),
            Pass::Exact => unreachable!(),
        }
        if pairs > 0 && max < 2 {
            return None;
        }
        Some(Bounds {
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
            } else {
                let sums = counts(rows, col);
                keep &= at_least(&sums, bounds.pairs);
                if let Some(limit) = bounds.exclude {
                    keep &= !at_least(&sums, limit);
                }
            }
            if keep != 0 && bounds.letters != 0 {
                keep &= at_least(&counts(&chars[..q.len()], col), bounds.letters);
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
    let split = if q.len() <= 10 {
        (pairs * 3).div_ceil(5)
    } else {
        pairs.div_ceil(2)
    };
    let seed = run(Pass::Seed(split), 0.0);
    let cutoff = seed.score_cutoff();
    seed.merge(run(Pass::Remaining(split), cutoff))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn missing_pairs_bound_covers_each_possible_alignment() {
        for n in 2..=64 {
            for m in 1..=128 {
                for k in 0..=m.min(n) {
                    let score = 200.0 * k as f64 / (n + m) as f64;
                    let loss = (2 * n + m - 3 * k).min(n - 1);
                    for mode in [Mode::Full, Mode::Partial] {
                        if mode == Mode::Partial && m > n {
                            continue;
                        }
                        let level = MAX_LEN
                            .partition_point(|&max| max < if mode == Mode::Full { m } else { n });
                        let bounds = mode.bounds(n, level, score, Pass::Remaining(64)).unwrap();
                        assert!(
                            bounds.pairs <= n - 1 - loss && bounds.letters <= k,
                            "{n} {m} {k}"
                        );
                    }
                }
            }
        }
    }

    #[test]
    fn bit_counts_match_scalar_including_repeated_rows() {
        let data: Vec<_> = (0..64).map(|i| [!0u64 << i]).collect();
        let rows: Vec<_> = data.iter().map(|row| row.as_slice()).collect();
        for threshold in 0..=64 {
            assert_eq!(
                at_least(&counts(&rows, 0), threshold),
                !0u64 << threshold.saturating_sub(1)
            );
        }
    }
}

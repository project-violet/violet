//! Resident-only bigram signatures. Collisions can retain extra candidates
//! but cannot discard an alignment that reaches the score cutoff.
use super::*;
mod lanes;
const TRIAL_CUTOFF: f64 = 85.0;

pub(super) fn worthwhile(query: &str) -> bool {
    signature(query.as_bytes()).count_ones() > allowed(query.len(), TRIAL_CUTOFF)
}

pub(super) fn signature(text: &[u8]) -> u64 {
    text.windows(2).fold(0, |mask, pair| {
        let key = u16::from_le_bytes([pair[0], pair[1]]) as u32;
        mask | (1 << (key.wrapping_mul(0x9e3779b1) >> 26))
    })
}

// A common subsequence of length k between the n-byte query and an
// m-byte window loses at most 2(n-k) query bigrams to deletions and
// m-k to insertions. Since m >= k and 200k/(n+m) >= cutoff, the
// bound 2n+m-3k <= n+(200/cutoff-3)k decreases with k above 2/3.
// For the reverse equal-length pass, clipping n-m bytes at one edge
// costs n-m bigrams, plus 2(m-k)+(n-k), giving the same bound.
fn allowed(n: usize, cutoff: f64) -> u32 {
    if cutoff <= 200.0 / 3.0 {
        return 64;
    }
    let shortest = (n as f64 * cutoff / (200.0 - cutoff) - 1e-9).ceil() as usize;
    (n as f64 + (200.0 / cutoff - 3.0) * shortest as f64 + 1e-9)
        .floor()
        .max(0.0) as u32
}

pub(super) fn collect(
    store: &MessageStore,
    query: &str,
    scorer: &impl SimilarityMethod,
    filter: impl for<'m> Fn(&StoredMessage<'m>) -> bool + Sync,
    take: usize,
) -> TopScoredMessages {
    const CHUNK: usize = 4096;
    let mask = signature(query.as_bytes());
    let global = GlobalScoreCutoff::default();
    global.publish(TRIAL_CUTOFF);
    store
        .signatures
        .par_chunks(CHUNK)
        .enumerate()
        .fold(
            || TopScoredMessages::new(take),
            |mut top, (block, signatures)| {
                let cutoff = top.score_cutoff_with_global(&global);
                let limit = allowed(query.len(), cutoff);
                let mut visit = |local| {
                    let index = CHUNK * block + local;
                    let message = store.message_at(index);
                    if !filter(&message) {
                        return;
                    }
                    let score =
                        scorer.similarity(message.message, top.score_cutoff_with_global(&global));
                    if score == 100.0 && scorer.exact_similarity(message.message).is_some() {
                        return;
                    }
                    // Keep profile counters for scored candidates, including
                    // those rejected by the speculative threshold.
                    if score < cutoff {
                        top.scored += 1;
                        top.fuzzy_scored += 1;
                        return;
                    }
                    top.push_fuzzy(index, message.correct, score);
                    top.publish_score_cutoff(&global);
                };
                let (groups, tail) = signatures.as_chunks::<8>();
                for (i, group) in groups.iter().enumerate() {
                    let mut keep = lanes::select(group, mask, limit);
                    while keep != 0 {
                        visit(i * 8 + keep.trailing_zeros() as usize);
                        keep &= keep - 1;
                    }
                }
                for i in signatures.len() - tail.len()..signatures.len() {
                    visit(i);
                }
                top
            },
        )
        .reduce(|| TopScoredMessages::new(take), TopScoredMessages::merge)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn missing_pairs_bound_covers_each_possible_alignment() {
        for n in 5..=64 {
            for m in 1..=n {
                for k in 0..=m {
                    let score = 200.0 * k as f64 / (n + m) as f64;
                    let loss = (2 * n + m - 3 * k).min(n - 1);
                    assert!(loss <= allowed(n, score) as usize, "{n} {m} {k}");
                }
            }
        }
    }
}

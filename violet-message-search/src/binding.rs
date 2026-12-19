pub trait SimilarityMethod: Sync {
    fn exact_similarity(&self, _message: &str) -> Option<f64> {
        None
    }

    fn full_query(&self) -> Option<&str> {
        None
    }

    fn substring(&self) -> Option<&str> {
        None
    }

    fn exact_matches_dominate_fuzzy(&self) -> bool {
        false
    }

    fn similarity(&self, message: &str, score_cutoff: f64) -> f64;
}

// The index stores keyboard bytes. A bit in the LCS row denotes a column
// whose score increased. Each query builds its match masks just once.
struct Pattern {
    len: usize,
    masks: [u64; 256],
    tail: Vec<[u64; 256]>,
}

impl Pattern {
    fn new(query: &[u8]) -> Self {
        Self::compile(query.iter().copied())
    }
    fn compile(bytes: impl ExactSizeIterator<Item = u8>) -> Self {
        let mut pattern = Self {
            len: bytes.len(),
            masks: [0; 256],
            tail: vec![[0; 256]; bytes.len().saturating_sub(1) / 64],
        };
        for (i, byte) in bytes.enumerate() {
            let word = if i < 64 {
                &mut pattern.masks
            } else {
                &mut pattern.tail[i / 64 - 1]
            };
            word[byte as usize] |= 1 << (i % 64);
        }
        pattern
    }

    fn lcs(&self, text: &[u8], scratch: &mut [u64]) -> usize {
        if self.len <= 64 {
            return lcs64(&self.masks, text);
        }
        scratch.fill(0);
        for &b in text {
            self.advance(b, scratch);
        }
        count(scratch)
    }

    fn advance(&self, b: u8, scratch: &mut [u64]) {
        let mut shift = 1;
        let mut borrow = false;
        let words = std::iter::once(&self.masks).chain(&self.tail);
        for (row, masks) in scratch.iter_mut().zip(words) {
            let x = *row | masks[b as usize];
            let y = (*row << 1) | shift;
            shift = *row >> 63;
            let (d, b1) = x.overflowing_sub(y);
            let (d, b2) = d.overflowing_sub(borrow as u64);
            borrow = b1 || b2;
            *row = x & !d;
        }
    }

    fn scratch(&self) -> Vec<u64> {
        if self.len <= 64 {
            Vec::new()
        } else {
            vec![0; self.len.div_ceil(64)]
        }
    }
}

fn count(words: &[u64]) -> usize {
    words.iter().map(|w| w.count_ones() as usize).sum()
}

#[inline]
fn step(row: u64, mask: u64) -> u64 {
    let x = row | mask;
    x & !x.wrapping_sub((row << 1) | 1)
}

#[inline]
fn lcs64(masks: &[u64; 256], text: &[u8]) -> usize {
    text.iter()
        .fold(0, |row, &b| step(row, masks[b as usize]))
        .count_ones() as usize
}

// Keep the normalization order used by the previous Indel scorer, including
// comparisons near floating-point cutoff boundaries.
#[inline]
fn ratio(sum: usize, common: usize, cutoff: f64) -> f64 {
    let score = if sum == 0 {
        1.0
    } else {
        1.0 - (sum - 2 * common) as f64 / sum as f64
    };
    if score >= cutoff / 100.0 {
        score * 100.0
    } else {
        0.0
    }
}

pub struct CachedRatio {
    pattern: Pattern,
    query: String,
}
impl CachedRatio {
    pub fn from(query: &str) -> Self {
        Self {
            pattern: Pattern::new(query.as_bytes()),
            query: query.to_owned(),
        }
    }
}
impl SimilarityMethod for CachedRatio {
    fn full_query(&self) -> Option<&str> {
        Some(&self.query)
    }

    fn similarity(&self, message: &str, cutoff: f64) -> f64 {
        let sum = self.pattern.len + message.len();
        if ratio(sum, self.pattern.len.min(message.len()), cutoff) == 0.0 {
            return 0.0;
        }
        ratio(
            sum,
            self.pattern
                .lcs(message.as_bytes(), &mut self.pattern.scratch()),
            cutoff,
        )
    }
}

pub struct CachedPartialRatio {
    query: String,
    pattern: Pattern,
    reverse: Pattern,
}

impl CachedPartialRatio {
    pub fn from(query: &str) -> Self {
        let reverse = Pattern::compile(query.bytes().rev());
        Self {
            query: query.to_owned(),
            pattern: Pattern::new(query.as_bytes()),
            reverse,
        }
    }

    fn possible(&self, text: &[u8], cutoff: f64) -> bool {
        let n = self.pattern.len;
        if n > 64 || cutoff <= 0.0 {
            return true;
        }
        // The clipped alignments only touch the first or last n bytes.
        // Interior windows must reach the full n-byte cutoff. Consecutive
        // blocks overlap by n-1 so every full window lies inside one block.
        let edge = |slice: &[u8]| {
            let k = lcs64(&self.pattern.masks, slice);
            200.0 * k as f64 >= (cutoff - 1e-10) * (n + k) as f64
        };
        if text.len() <= 2 * n {
            return edge(text);
        }
        if edge(&text[..n]) || edge(&text[text.len() - n..]) {
            return true;
        }
        let mut pos = 0;
        loop {
            let end = (pos + 3 * n - 1).min(text.len());
            let k = lcs64(&self.pattern.masks, &text[pos..end]);
            if 100.0 * k as f64 >= (cutoff - 1e-10) * n as f64 {
                return true;
            }
            if end == text.len() {
                return false;
            }
            pos += 2 * n;
        }
    }

    fn partial(&self, text: &[u8], cutoff: f64) -> f64 {
        let n = self.pattern.len;
        let m = text.len();
        let mut best = 0.0f64;
        let mut scratch = self.pattern.scratch();
        // One shift can increase the window LCS by at most one. Skip
        // positions which cannot improve the best score or reach cutoff.
        let mut pos = 0;
        let mut needed = ((cutoff * n as f64 / 100.0 - 1e-9).ceil() as usize).max(1);
        while pos < m - n {
            let k = self.pattern.lcs(&text[pos..pos + n], &mut scratch);
            if k >= needed {
                let score = (1.0 - (n - k) as f64 / n as f64) * 100.0;
                if score >= cutoff {
                    best = score;
                    if k == n {
                        return 100.0;
                    }
                }
                needed = k + 1;
            }
            pos += needed - k;
        }
        // Prefixes and suffixes may be shorter. The suffix pass includes
        // the last full window. Equal lengths also require the reverse match.
        if n <= 64 {
            let mut prefix = 0;
            let mut suffix = 0;
            for i in 0..n {
                if i + 1 < n {
                    prefix = step(prefix, self.pattern.masks[text[i] as usize]);
                    best = best.max(ratio(n + i + 1, prefix.count_ones() as usize, cutoff));
                }
                suffix = step(suffix, self.reverse.masks[text[m - 1 - i] as usize]);
                best = best.max(ratio(n + i + 1, suffix.count_ones() as usize, cutoff));
            }
        } else {
            scratch.fill(0);
            let mut suffix = self.reverse.scratch();
            for i in 0..n {
                if i + 1 < n {
                    self.pattern.advance(text[i], &mut scratch);
                    best = best.max(ratio(n + i + 1, count(&scratch), cutoff));
                }
                self.reverse.advance(text[m - 1 - i], &mut suffix);
                best = best.max(ratio(n + i + 1, count(&suffix), cutoff));
            }
        }
        best
    }
}

impl SimilarityMethod for CachedPartialRatio {
    fn substring(&self) -> Option<&str> {
        Some(&self.query)
    }
    fn exact_matches_dominate_fuzzy(&self) -> bool {
        true
    }
    fn exact_similarity(&self, message: &str) -> Option<f64> {
        (!self.query.is_empty() && message.contains(&self.query)).then_some(100.0)
    }
    fn similarity(&self, message: &str, cutoff: f64) -> f64 {
        let n = self.pattern.len;
        if cutoff > 100.0 {
            return 0.0;
        }
        if n == 0 || message.is_empty() {
            return if n == message.len() { 100.0 } else { 0.0 };
        }
        if n > message.len() {
            return Self::from(message).partial(self.query.as_bytes(), cutoff);
        }
        if !self.possible(message.as_bytes(), cutoff) {
            return 0.0;
        }
        let score = self.partial(message.as_bytes(), cutoff);
        if n == message.len() && score < 100.0 {
            score.max(Self::from(message).partial(self.query.as_bytes(), cutoff.max(score)))
        } else {
            score
        }
    }
}
#[cfg(test)]
mod tests {
    use super::{CachedPartialRatio, SimilarityMethod};
    use crate::binding::CachedRatio;

    fn test(src: &str, tar: &str) -> usize {
        CachedRatio::from(src).similarity(tar, 0.0) as usize
    }

    fn test_partial(src: &str, tar: &str) -> usize {
        CachedPartialRatio::from(src).similarity(tar, 0.0) as usize
    }

    // Independent scalar DP oracle for word carries and clipped edges.
    fn reference(a: &[u8], b: &[u8]) -> f64 {
        let mut row = vec![0; b.len() + 1];
        for x in a {
            let mut diagonal = 0;
            for (j, y) in b.iter().enumerate() {
                let prev = row[j + 1];
                row[j + 1] = if x == y {
                    diagonal + 1
                } else {
                    prev.max(row[j])
                };
                diagonal = prev;
            }
        }
        super::ratio(a.len() + b.len(), row[b.len()], 0.0)
    }

    #[test]
    fn bit_parallel_scores_match_dynamic_programming() {
        let mut seed = 7u32;
        let mut sample = |n| -> String {
            (0..n)
                .map(|_| {
                    seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
                    (b'a' + (seed >> 30) as u8) as char
                })
                .collect()
        };
        for n in [1, 2, 5, 16, 31, 32, 63, 64, 65, 80, 127, 128, 129] {
            let q = sample(n);
            for m in [n, n + 3, n * 2 + 1] {
                let text = sample(m);
                let (a, b) = (q.as_bytes(), text.as_bytes());
                let full = reference(a, b);
                let mut best = 0.0f64;
                for w in b.windows(n) {
                    best = best.max(reference(a, w));
                }
                for i in 1..n {
                    best = best
                        .max(reference(a, &b[..i]))
                        .max(reference(a, &b[m - i..]));
                    if n == m {
                        best = best
                            .max(reference(b, &a[..i]))
                            .max(reference(b, &a[n - i..]));
                    }
                }
                assert_eq!(CachedRatio::from(&q).similarity(&text, 0.0), full);
                for (left, right) in [(&q, &text), (&text, &q)] {
                    let scorer = CachedPartialRatio::from(left);
                    assert_eq!(scorer.similarity(right, 0.0), best);
                    assert_eq!(scorer.similarity(right, best - 0.01), best);
                    assert_eq!(scorer.similarity(right, best + 0.01), 0.0);
                }
            }
        }
    }

    #[test]
    fn empty_and_embedded_zero_bytes() {
        assert_eq!(test("", ""), 100);
        assert_eq!(test_partial("", ""), 100);
        assert_eq!(test_partial("x", ""), 0);
        assert_eq!(test_partial("a\0b", "xa\0by"), 100);
    }

    #[test]
    fn unittest_cached_ratio_simple() {
        assert_eq!(test("abcd", "abcd"), 100);
        assert_eq!(test("abcd", "abcde"), 88);
        assert_eq!(test("abcde", "abcd"), 88);
        assert_eq!(test("abcd", "acbd"), 75);
        assert_eq!(test("abcd", "efgh"), 0);
    }

    #[test]
    fn unittest_cached_ratio_handles_message_nul_byte() {
        assert_eq!(test("abcd", "abcd\0"), 88);
    }

    #[test]
    fn unittest_cached_ratio_respects_score_cutoff() {
        let scorer = CachedRatio::from("abcd");
        assert_eq!(scorer.similarity("abcde", 88.0) as usize, 88);
        assert_eq!(scorer.similarity("abcde", 89.0) as usize, 0);
    }

    #[test]
    fn unittest_cached_partial_ratio_simple() {
        assert_eq!(test_partial("abcd", "abcd"), 100);
        assert_eq!(test_partial("abcd", "abcde"), 100);
        assert_eq!(test_partial("abcde", "abcd"), 100);
        assert_eq!(test_partial("abcd", "acbd"), 75);
        assert_eq!(test_partial("abcdefg", "cbedgf"), 54);
        assert_eq!(test_partial("abcd", "efgh"), 0);
    }

    #[test]
    fn unittest_cached_partial_ratio_handles_message_nul_byte() {
        assert_eq!(test_partial("abcd", "xxabcd\0yy"), 100);
    }

    #[test]
    fn unittest_cached_partial_ratio_respects_score_cutoff() {
        let scorer = CachedPartialRatio::from("abcd");
        assert_eq!(scorer.similarity("acbd", 75.0) as usize, 75);
        assert_eq!(scorer.similarity("acbd", 76.0) as usize, 0);
    }

    #[test]
    fn unittest_cached_partial_ratio_reports_exact_substring_score() {
        let scorer = CachedPartialRatio::from("abcd");
        assert_eq!(scorer.exact_similarity("xxabcdyy"), Some(100.0));
        assert_eq!(scorer.exact_similarity("acbd"), None);
        assert_eq!(CachedRatio::from("abcd").exact_similarity("abcd"), None);
    }
}

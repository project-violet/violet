#![allow(warnings)]

use std::ffi::CString;
use std::os::raw::c_char;

include!(concat!(env!("OUT_DIR"), "/bindings.rs"));

#[link(name = "binding", kind = "static")]
extern "C" {}

pub trait SimilarityMethod: Sync {
    fn exact_similarity(&self, _message: &str) -> Option<f64> {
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

static EMPTY_MESSAGE: [u8; 1] = [0];

fn message_parts(message: &str) -> (*const c_char, usize) {
    let bytes = message.as_bytes();
    let ptr = if bytes.is_empty() {
        EMPTY_MESSAGE.as_ptr()
    } else {
        bytes.as_ptr()
    };
    (ptr.cast(), bytes.len())
}

pub struct CachedRatio {
    scorer: *mut binding_CachedRatioBinding,
}

unsafe impl Sync for CachedRatio {}

impl Drop for CachedRatio {
    fn drop(&mut self) {
        unsafe { binding_destroy(self.scorer) };
    }
}

impl CachedRatio {
    pub fn from(query: &str) -> Self {
        let c_query = CString::new(query).unwrap();
        let scorer = unsafe { binding_create(c_query.as_ptr()) };
        Self { scorer }
    }
}

impl SimilarityMethod for CachedRatio {
    fn similarity(&self, message: &str, score_cutoff: f64) -> f64 {
        let (message, message_len) = message_parts(message);
        unsafe { binding_similarity(self.scorer, message, message_len, score_cutoff) }
    }
}

pub struct CachedPartialRatio {
    scorer: *mut binding_CachedPartialRatioBinding,
    query: String,
    masks: [u64; 256],
}

unsafe impl Sync for CachedPartialRatio {}

impl Drop for CachedPartialRatio {
    fn drop(&mut self) {
        unsafe { binding_destroy_partial(self.scorer) };
    }
}

impl CachedPartialRatio {
    pub fn from(query: &str) -> Self {
        let c_query = CString::new(query).unwrap();
        let scorer = unsafe { binding_create_partial(c_query.as_ptr()) };
        let mut masks = [0; 256];
        for (i, byte) in query.bytes().take(64).enumerate() {
            masks[byte as usize] |= 1u64 << i;
        }
        Self {
            masks,
            scorer,
            query: query.to_string(),
        }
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
        if !self.query.is_empty() && message.contains(&self.query) {
            Some(100.0)
        } else {
            None
        }
    }

    fn similarity(&self, message: &str, score_cutoff: f64) -> f64 {
        // A partial ratio compares the shorter string to a substring of
        // the longer one. If the full strings share an LCS of length k,
        // every such alignment scores at most 200*k/(shorter_len+k).
        // Keep ties (and a margin for RapidFuzz rounding) for OCR ranking.
        let len = self.query.len();
        if score_cutoff > 0.0 && (1..=64).contains(&len) && len <= message.len() {
            // RapidFuzz only considers windows up to len bytes. Overlap
            // blocks by len-1 so every alignment lies in at least one block.
            let mut bytes = message.as_bytes();
            loop {
                let block = &bytes[..bytes.len().min(2 * len - 1)];
                // Bit-parallel LCS: set bits mark increases along the DP row.
                let mut row = 0u64;
                for &byte in block {
                    let x = row | self.masks[byte as usize];
                    row = x & !x.wrapping_sub((row << 1) | 1);
                }
                let k = row.count_ones() as usize;
                if 200.0 * (k as f64) >= (score_cutoff - 1e-10) * (len + k) as f64 {
                    break;
                }
                if block.len() == bytes.len() {
                    return 0.0;
                }
                bytes = &bytes[len..];
            }
        }
        let (message, message_len) = message_parts(message);
        unsafe { binding_similarity_partial(self.scorer, message, message_len, score_cutoff) }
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
    fn partial_cutoff_matches_unpruned_rapidfuzz() {
        let mut state = 42u32;
        let mut sample = |len| -> String {
            (0..len)
                .map(|_| {
                    state = state.wrapping_mul(1664525).wrapping_add(1013904223);
                    (b'a' + (state >> 30) as u8) as char
                })
                .collect()
        };
        for len in [1, 2, 5, 12, 31, 63, 64, 65] {
            let query = sample(len);
            let scorer = CachedPartialRatio::from(&query);
            for n in 0..=3 * len {
                let text = sample(n);
                let (ptr, size) = super::message_parts(&text);
                for cutoff in [50.0, 80.0, 99.0, scorer.similarity(&text, 0.0)] {
                    let reference = unsafe {
                        super::binding_similarity_partial(scorer.scorer, ptr, size, cutoff)
                    };
                    assert_eq!(
                        scorer.similarity(&text, cutoff),
                        reference,
                        "{len} {n} {cutoff}"
                    );
                }
            }
        }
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

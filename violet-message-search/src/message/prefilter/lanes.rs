//! Each return bit selects one of eight messages, in input order.
#[cfg(any(test, not(all(target_arch = "aarch64", target_feature = "neon"))))]
#[inline]
pub(super) fn scalar(bits: &[u64; 8], query: u64, limit: u32) -> u8 {
    bits.iter().enumerate().fold(0, |r, (i, b)| {
        r | ((((query & !b).count_ones() <= limit) as u8) << i)
    })
}

#[cfg(target_arch = "aarch64")]
#[target_feature(enable = "neon")]
pub(super) unsafe fn neon(bits: &[u64; 8], query: u64, limit: u32) -> u8 {
    use std::arch::aarch64::*;
    let q = vdupq_n_u64(query);
    // Four pairs of u64s. Reduce the eight byte popcounts of each
    // message in parallel, then pack the comparisons into a lane mask.
    unsafe {
        let data = vld1q_u64_x4(bits.as_ptr());
        let count = |x| vcntq_u8(vreinterpretq_u8_u64(vbicq_u64(q, x)));
        let a = vpaddq_u8(count(data.0), count(data.1));
        let b = vpaddq_u8(count(data.2), count(data.3));
        let c = vpaddq_u8(a, b);
        let totals = vpadd_u8(vget_low_u8(c), vget_high_u8(c));
        let weights = vcreate_u8(0x8040201008040201);
        vaddv_u8(vand_u8(vcle_u8(totals, vdup_n_u8(limit as u8)), weights))
    }
}

#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2")]
pub(super) unsafe fn avx2(bits: &[u64; 8], query: u64, limit: u32) -> u8 {
    use std::arch::x86_64::*;
    let q = _mm256_set1_epi64x(query as i64);
    let low = _mm256_set1_epi8(15);
    let lut = _mm256_broadcastsi128_si256(_mm_setr_epi8(
        0, 1, 1, 2, 1, 2, 2, 3, 1, 2, 2, 3, 2, 3, 3, 4,
    ));
    let bound = _mm256_set1_epi64x(limit as i64 + 1);
    // Each load covers four complete u64s, with no alignment requirement.
    unsafe {
        let four = |ptr| {
            let v = _mm256_andnot_si256(_mm256_loadu_si256(ptr), q);
            let a = _mm256_shuffle_epi8(lut, _mm256_and_si256(v, low));
            let b = _mm256_shuffle_epi8(lut, _mm256_and_si256(_mm256_srli_epi16(v, 4), low));
            let counts = _mm256_sad_epu8(_mm256_add_epi8(a, b), _mm256_setzero_si256());
            _mm256_movemask_pd(_mm256_castsi256_pd(_mm256_cmpgt_epi64(bound, counts))) as u8
        };
        four(bits.as_ptr().cast()) | (four(bits.as_ptr().add(4).cast()) << 4)
    }
}

#[inline]
pub(super) fn select(bits: &[u64; 8], query: u64, limit: u32) -> u8 {
    #[cfg(all(target_arch = "aarch64", target_feature = "neon"))]
    // SAFETY: NEON is enabled for this target.
    unsafe {
        neon(bits, query, limit)
    }
    #[cfg(not(all(target_arch = "aarch64", target_feature = "neon")))]
    {
        #[cfg(target_arch = "x86_64")]
        if std::is_x86_feature_detected!("avx2") {
            // SAFETY: checked at runtime.
            return unsafe { avx2(bits, query, limit) };
        }
        scalar(bits, query, limit)
    }
}
#[test]
fn lanes_agree_with_scalar() {
    let mut seed = 123u64;
    let mut random = || {
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
        seed
    };
    for _ in 0..1000 {
        let bits = std::array::from_fn(|_| random());
        let q = random();
        for limit in 0..=64 {
            assert_eq!(select(&bits, q, limit), scalar(&bits, q, limit));
        }
    }
}

// Standalone scan of a single FSCM shard. Reuse the viewer's legacy decoder.
#[allow(dead_code)]
#[path = "../../violet-message-search/src/displant.rs"]
mod displant;
use displant::HangulConverter;
use std::{
    collections::HashMap,
    io::{BufWriter, Write},
    thread,
};
fn u32at(b: &[u8], p: usize) -> u32 {
    u32::from_le_bytes(b[p..p + 4].try_into().unwrap())
}
fn u64at(b: &[u8], p: usize) -> usize {
    u64::from_le_bytes(b[p..p + 8].try_into().unwrap())
        .try_into()
        .unwrap()
}
const MASK: u128 = 16383;
const BUCKETS: usize = 1024;
fn letter(x: u128) -> char {
    char::from_u32(0xac00 - 1 + x as u32).unwrap()
}
// Six forward syllables, one left context, 30 bits of compact work id.
// Prefix sorting lets all lengths share one occurrence list.
fn collect(s: &str, id: u32, bins: &mut [Vec<u128>]) {
    for word in s.split(|c: char| !('가'..='힣').contains(&c)) {
        let mut seq = 0u128;
        for c in word.chars().rev().chain(std::iter::once('\0')) {
            let left = (c as u32).saturating_sub(0xac00 - 1) as u128;
            if seq >> (14 * 4) & MASK != 0 {
                let bin = ((seq >> 56) as usize).wrapping_mul(2654435761) >> 16;
                bins[bin % BUCKETS].push((seq << 44) | (left << 30) | id as u128);
            }
            seq = (seq >> 14) | (left << 70);
        }
    }
}
fn summarize(mut bin: Vec<u128>, works: usize, min: usize) -> String {
    use std::fmt::Write;
    bin.sort_unstable();
    let mut out = String::new();
    let mut seen = vec![0u32; works];
    let mut stamp = 0;
    let mut counts = [vec![0usize; 11173], vec![0usize; 11173]];
    for len in 2..=5 {
        let shift = 128 - 14 * len;
        let mut i = 0;
        while i < bin.len() {
            let key = bin[i] >> shift;
            let start = i;
            i += 1;
            while i < bin.len() && bin[i] >> shift == key {
                i += 1
            }
            if i - start < min || key & MASK == 0 {
                continue;
            }
            stamp += 1;
            let (mut df, mut repeated) = (0, 0);
            let mut peaks = [0; 2];
            let mut particle = 0;
            let mut ends = 0;
            for &x in &bin[start..i] {
                let idx = (x & ((1 << 30) - 1)) as usize;
                if seen[idx] >> 1 != stamp {
                    df += 1;
                    seen[idx] = stamp << 1
                } else if seen[idx] & 1 == 0 {
                    repeated += 1;
                    seen[idx] |= 1
                }
                let right = (x >> (shift - 14)) & MASK;
                if right == 0 {
                    ends += 1
                } else if "이가을를은는의와과에도로만랑인".contains(letter(right)) {
                    particle += 1
                }
                for (k, y) in [(x >> 30) & MASK, right].into_iter().enumerate() {
                    if y != 0 {
                        let a = &mut counts[k][y as usize];
                        *a += 1;
                        peaks[k] = peaks[k].max(*a)
                    }
                }
            }
            for &x in &bin[start..i] {
                counts[0][((x >> 30) & MASK) as usize] = 0;
                counts[1][((x >> (shift - 14)) & MASK) as usize] = 0
            }
            if df >= min {
                let word: String = (0..len)
                    .rev()
                    .map(|j| letter((key >> (14 * j)) & MASK))
                    .collect();
                writeln!(
                    out,
                    "{word}\t{df}\t{}\t{repeated}\t{}\t{}\t{particle}\t{ends}",
                    i - start,
                    peaks[0],
                    peaks[1]
                )
                .unwrap();
            }
        }
    }
    out
}
fn main() {
    let args: Vec<_> = std::env::args().collect();
    let min = args.get(2).map_or(30, |s| s.parse().unwrap());
    let b = std::fs::read(&args[1]).unwrap();
    assert_eq!(&b[..8], b"FSCMMSG1");
    assert_eq!(u32at(&b, 8), 1);
    let n = u64at(&b, 16);
    let base = 32 + 52 * n;
    assert_eq!(base + u64at(&b, 24), b.len());
    let mut ids = HashMap::new();
    let mut raw = 0;
    for r in b[32..base].chunks_exact(52) {
        let id = ids.len() as u32;
        ids.entry(u32at(r, 0)).or_insert(id);
        if u32at(r, 28) > 0 {
            raw += 1;
        }
    }
    assert!(ids.len() < 1 << 30);
    eprintln!("rows={n} works={} raw={raw}", ids.len());
    let mut bins = vec![Vec::new(); BUCKETS];
    thread::scope(|scope| {
        let mut tasks = vec![];
        for part in b[32..base].chunks(n.div_ceil(8) * 52) {
            let ids = &ids;
            let text = &b[base..];
            tasks.push(scope.spawn(move || {
                let mut local = vec![Vec::new(); BUCKETS];
                for r in part.chunks_exact(52) {
                    let raw = u32at(r, 28) > 0;
                    let p = if raw { 20 } else { 8 };
                    let off = u64at(r, p);
                    let s =
                        std::str::from_utf8(&text[off..off + u32at(r, p + 8) as usize]).unwrap();
                    let decoded;
                    let s = if raw {
                        s
                    } else {
                        decoded = HangulConverter::keyboard_to_hangul(s);
                        &decoded
                    };
                    collect(s, ids[&u32at(r, 0)], &mut local);
                }
                local
            }));
        }
        for task in tasks {
            for (dst, src) in bins.iter_mut().zip(task.join().unwrap()) {
                dst.extend(src)
            }
        }
    });
    drop(b);
    eprintln!("positions={}", bins.iter().map(Vec::len).sum::<usize>());
    let mut out = BufWriter::new(std::io::stdout());
    writeln!(
        out,
        "term\tworks\thits\trepeated_works\tleft_peak\tright_peak\tparticle\tend"
    )
    .unwrap();
    let works = ids.len();
    while !bins.is_empty() {
        let jobs: Vec<_> = (0..8)
            .filter_map(|_| bins.pop())
            .map(|bin| thread::spawn(move || summarize(bin, works, min)))
            .collect();
        for job in jobs {
            out.write_all(job.join().unwrap().as_bytes()).unwrap()
        }
    }
    out.flush().unwrap();
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn counts_across_lines_and_works() {
        let mut bins = vec![Vec::new(); BUCKETS];
        collect("작은우주선 우주선은", 1, &mut bins);
        collect("우주선을", 0, &mut bins);
        collect("우주선", 1, &mut bins);
        let out: String = bins
            .into_iter()
            .filter(|b| !b.is_empty())
            .map(|b| summarize(b, 2, 2))
            .collect();
        assert!(
            out.lines().any(|s| s == "우주선\t2\t4\t1\t1\t1\t2\t2"),
            "{out}"
        );
        assert!(!out.contains("작은"));
    }
    #[test]
    fn no_crossing_boundaries_or_wraparound() {
        let mut bins = vec![Vec::new(); BUCKETS];
        collect("가나다라마바사!아자", 0, &mut bins);
        let out: String = bins
            .into_iter()
            .filter(|b| !b.is_empty())
            .map(|b| summarize(b, 1, 1))
            .collect();
        assert_eq!(out.lines().count(), 6 + 5 + 4 + 3 + 1);
        assert!(out.contains("다라마바사\t"));
        assert!(!out.contains("사아"));
    }
}

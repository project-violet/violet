// Read fixed-length records in blocks, then fetch text only for the sampled IDs.
// rustc --edition 2021 -O sample_works.rs -o ../outputs/discovery/sample_works
#[allow(dead_code)]
#[path = "../../violet-message-search/src/displant.rs"]
mod displant;

use displant::HangulConverter;
use std::{
    collections::{HashMap, HashSet},
    env,
    fs::File,
    io::{self, BufWriter, Read, Seek, SeekFrom, Write},
};

const RECORD_SIZE: usize = 52;
fn u32at(b: &[u8], i: usize) -> u32 {
    u32::from_le_bytes(b[i..i + 4].try_into().unwrap())
}
fn u64at(b: &[u8], i: usize) -> u64 {
    u64::from_le_bytes(b[i..i + 8].try_into().unwrap())
}
fn scan(file: &mut File, n: u64, mut process: impl FnMut(&[u8])) -> io::Result<()> {
    file.seek(SeekFrom::Start(32))?;
    let mut block = vec![0; 16384 * RECORD_SIZE];
    let mut left = n;
    while left > 0 {
        let count = left.min(16384);
        let chunk = &mut block[..count as usize * RECORD_SIZE];
        file.read_exact(chunk)?;
        for r in chunk.chunks_exact(RECORD_SIZE) {
            process(r);
        }
        left -= count;
    }
    Ok(())
}

// SplitMix64 gives a stable sample order even if the input records are reordered.
fn priority(id: u32, seed: u64) -> u64 {
    let mut x = (seed ^ id as u64).wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

#[derive(Default)]
struct Counts {
    confident: usize,
    pages: [u32; 4],
    size: usize,
}
impl Counts {
    fn observe(&mut self, page: u32, confidence: f32) {
        if confidence >= 0.70 {
            self.confident += 1;
            if self.size < 4 && !self.pages[..self.size].contains(&page) {
                self.pages[self.size] = page;
                self.size += 1;
            }
        }
    }
    fn enough(&self) -> bool {
        self.confident >= 30 && self.size >= 4
    }
}
struct Line {
    page: u32,
    confidence: f32,
    offset: u64,
    size: usize,
    raw: bool,
}

fn main() -> io::Result<()> {
    let args: Vec<_> = env::args().collect();
    let limit: usize = args.get(2).map_or(1800, |x| x.parse().unwrap());
    let seed: u64 = args.get(3).map_or(2712, |x| x.parse().unwrap());
    let mut file = File::open(&args[1])?;
    let mut header = [0; 32];
    file.read_exact(&mut header)?;
    assert_eq!(&header[..8], b"FSCMMSG1");
    assert_eq!(u32at(&header, 8), 1);
    let n = u64at(&header, 16);
    let bytes = u64at(&header, 24);
    let base = 32 + n.checked_mul(RECORD_SIZE as u64).unwrap();
    assert_eq!(base.checked_add(bytes), Some(file.metadata()?.len()));
    let mut counts = HashMap::<u32, Counts>::new();
    scan(&mut file, n, |r| {
        counts
            .entry(u32at(r, 0))
            .or_default()
            .observe(u32at(r, 4), f32::from_bits(u32at(r, 32)));
    })?;
    let total = counts.len();
    let mut ids: Vec<_> = counts
        .into_iter()
        .filter_map(|(id, c)| (id != 0 && c.enough()).then_some(id))
        .collect();
    ids.sort_unstable_by_key(|id| priority(*id, seed));
    let eligible = ids.len();
    ids.truncate(limit);
    let mut picked: HashMap<_, Vec<Line>> = ids.iter().map(|&id| (id, Vec::new())).collect();
    scan(&mut file, n, |r| {
        if let Some(lines) = picked.get_mut(&u32at(r, 0)) {
            let raw = u32at(r, 28) != 0;
            let p = if raw { 20 } else { 8 };
            let offset = u64at(r, p);
            let size = u32at(r, p + 8) as usize;
            assert!(offset <= bytes && size as u64 <= bytes - offset);
            let confidence = f32::from_bits(u32at(r, 32));
            assert!(confidence.is_finite());
            lines.push(Line {
                page: u32at(r, 4),
                confidence,
                offset,
                size,
                raw,
            });
        }
    })?;
    let mut out = BufWriter::new(io::stdout().lock());
    writeln!(out, "work_id\tpage\tline\tconfidence\tsource\ttext")?;
    let mut seen = HashSet::new();
    let (mut duplicates, mut short, mut raw, mut decoded) = (0, 0, 0, 0);
    for id in &ids {
        let mut lines = picked.remove(id).unwrap();
        lines.sort_by_key(|line| line.page);
        let mut records = Vec::new();
        let mut content = Vec::new();
        let mut syllables = 0;
        for (idx, line) in lines.into_iter().enumerate() {
            file.seek(SeekFrom::Start(base + line.offset))?;
            let mut buf = vec![0; line.size];
            file.read_exact(&mut buf)?;
            let original = String::from_utf8(buf).expect("bad FSCM text");
            let text = if line.raw {
                original
            } else {
                HangulConverter::keyboard_to_hangul(&original)
            };
            let text = text.split_whitespace().collect::<Vec<_>>().join(" ");
            let korean: String = text.chars().filter(|c| ('가'..='힣').contains(c)).collect();
            if !korean.is_empty() {
                if line.confidence >= 0.70 {
                    syllables += korean.chars().count();
                }
                content.push(korean);
                records.push((idx + 1, line, text));
            }
        }
        content.sort();
        content.dedup();
        if syllables < 160 || content.len() < 20 {
            short += 1;
            continue;
        }
        if !seen.insert(content.join("\n")) {
            duplicates += 1;
            continue;
        }
        for (idx, line, text) in records {
            let source = if line.raw {
                raw += 1;
                "raw"
            } else {
                decoded += 1;
                "decoded"
            };
            writeln!(
                out,
                "{id}\t{}\t{idx}\t{}\t{source}\t{text}",
                line.page + 1,
                line.confidence
            )?;
        }
    }
    out.flush()?;
    eprintln!("rows={n} works={total} eligible={eligible} seed={seed} drawn={} short={short} duplicate={duplicates} unique={} raw={raw} decoded={decoded}", ids.len(),seen.len());
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn distinct_pages_and_confidence() {
        let mut c = Counts::default();
        for _ in 0..30 {
            c.observe(0, 0.89);
        }
        for p in 1..4 {
            c.observe(p, 0.60);
        }
        assert!(!c.enough());
        for p in 1..4 {
            c.observe(p, 0.70);
        }
        assert!(c.enough());
    }
}

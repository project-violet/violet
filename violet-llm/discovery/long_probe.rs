// Count arbitrary Hangul substrings within runs, using one length at a time.
// Same row boundaries and syllable alphabet as scan.rs.
use std::collections::HashSet;
use std::fs::File;
use std::io::{BufRead, BufReader, BufWriter, Write};

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = BufWriter::new(std::io::stdout().lock());
    writeln!(
        out,
        "term\tworks\thits\trepeated\tleft_edge\tright_edge\tparticle"
    )
    .unwrap();
    for len in 6..=9 {
        let mut words = Vec::new();
        let mut ids = HashSet::new();
        let mut rows = 0;
        let mut line = String::new();
        let mut file = BufReader::new(File::open(&args[1]).unwrap());
        file.read_line(&mut line).unwrap();
        loop {
            line.clear();
            if file.read_line(&mut line).unwrap() == 0 {
                break;
            }
            rows += 1;
            let mut record = line.splitn(6, '\t');
            let id = record.next().unwrap().parse::<u32>().unwrap();
            ids.insert(id);
            let text = record.nth(4).unwrap().trim_end();
            for run in text.split(|c: char| !('가'..='힣').contains(&c)) {
                if run.len() < len * 3 {
                    continue;
                }
                for i in (0..=run.len() - len * 3).step_by(3) {
                    let end = i + len * 3;
                    // Hangul syllables all occupy 3 UTF-8 bytes.
                    let mut key = 0u128;
                    for c in run[i..end].chars() {
                        key = (key << 14) | (c as u128 - 0xac00);
                    }
                    let right = run[end..].chars().next();
                    let flags = ((i == 0) as u8)
                        | ((right.is_none() as u8) << 1)
                        | ((right.is_some_and(|c| "이가을를은는의와과에도로만랑인".contains(c))
                            as u8)
                            << 2);
                    words.push((key, id, flags));
                }
            }
        }
        eprintln!(
            "{len}: {} works, {rows} lines, {} occurrences",
            ids.len(),
            words.len()
        );
        words.sort_unstable();
        let mut i = 0;
        while i < words.len() {
            let key = words[i].0;
            let mut j = i + 1;
            while j < words.len() && words[j].0 == key {
                j += 1;
            }
            let n = j - i;
            if n >= 2 && words[i].1 != words[j - 1].1 {
                let (mut works, mut repeated, mut left, mut right, mut particle) = (0, 0, 0, 0, 0);
                for k in i..j {
                    let (_, id, f) = words[k];
                    if k == i || words[k - 1].1 != id {
                        works += 1;
                        if k + 1 < j && words[k + 1].1 == id {
                            repeated += 1;
                        }
                    }
                    left += usize::from(f & 1);
                    right += usize::from((f >> 1) & 1);
                    particle += usize::from((f >> 2) & 1);
                }
                let term: String = (0..len)
                    .rev()
                    .map(|s| char::from_u32(0xac00 + ((key >> (14 * s)) & 16383) as u32).unwrap())
                    .collect();
                writeln!(
                    out,
                    "{term}\t{works}\t{n}\t{repeated}\t{left}\t{right}\t{particle}"
                )
                .unwrap();
            }
            i = j;
        }
    }
}

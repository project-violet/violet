// Stream per-work FSCM evidence to the offline engine. No dependency on the app DB.
#[allow(dead_code)]
#[path = "../../violet-message-search/src/displant.rs"]
mod displant;
#[allow(dead_code)]
#[path = "v4_match.rs"]
mod matcher;
use displant::HangulConverter;
use matcher::Lookup;
use std::{
    collections::{HashMap, HashSet},
    fs::{self, File},
    hash::{Hash, Hasher},
    io::{self, BufReader, BufWriter, Read, Seek, SeekFrom, Write},
};

const RECORD: usize = 52;
fn u32at(r: &[u8], p: usize) -> u32 {
    u32::from_le_bytes(r[p..p + 4].try_into().unwrap())
}
fn u64at(r: &[u8], p: usize) -> u64 {
    u64::from_le_bytes(r[p..p + 8].try_into().unwrap())
}
fn invalid(msg: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, msg)
}
type Hit = (usize, usize, usize, u32);
struct Line {
    page: u32,
    conf: f32,
    raw: bool,
    text: String,
    hits: Vec<Hit>,
}

// Read runs instead of retaining a vector of tens of millions of record offsets.
// A work may span disjoint runs. Sort pages stably just like sample_works.rs.
fn main() -> io::Result<()> {
    let args: Vec<_> = std::env::args().collect();
    let mut terms = vec![];
    let mut cues = vec![];
    for l in fs::read_to_string(&args[2])?.lines() {
        let (w, f) = l.split_once('\t').unwrap();
        if f == "c" {
            cues.push((w.to_string(), false))
        } else {
            terms.push((w.to_string(), f == "1"))
        }
    }
    let mut edits = HashMap::new();
    for l in fs::read_to_string(&args[3])?.lines().skip(1) {
        let v: Vec<u32> = l
            .split('\t')
            .enumerate()
            .filter(|(i, _)| matches!(i, 0 | 1 | 2 | 5 | 6))
            .map(|(_, s)| s.parse().unwrap())
            .collect();
        if v[3] >= 2 && v[4] >= 2 {
            edits.insert((v[0] as usize, v[1], v[2]), v[3]);
        }
    }
    let offset = terms.len();
    let single = offset + cues.len();
    let matcher = Lookup::new(terms, edits, false);
    let clues = Lookup::new(cues, HashMap::new(), false);
    let mut records = BufReader::with_capacity(512 * 1024, File::open(&args[1])?);
    let mut texts = BufReader::with_capacity(128 * 1024, File::open(&args[1])?);
    let mut head = [0; 32];
    records.read_exact(&mut head)?;
    if &head[..8] != b"FSCMMSG1" || u32at(&head, 8) != 1 {
        return Err(invalid("unsupported FSCM"));
    }
    let (n, bytes) = (u64at(&head, 16), u64at(&head, 24));
    let base = n
        .checked_mul(RECORD as u64)
        .and_then(|x| x.checked_add(32))
        .ok_or_else(|| invalid("record count"))?;
    if base.checked_add(bytes) != Some(records.get_ref().metadata()?.len()) {
        return Err(invalid("FSCM size"));
    }
    let ids: HashSet<u32> = fs::read_to_string(&args[4])?
        .lines()
        .map(|l| l.parse().unwrap())
        .collect();
    let include = args[5] == "include";
    let mut runs = HashMap::<u32, Vec<(u64, u64)>>::new();
    let mut order = vec![];
    let mut rec = [0u8; RECORD];
    let mut prev = None;
    for idx in 0..n {
        records.read_exact(&mut rec)?;
        let id = u32at(&rec, 0);
        if prev == Some(id) {
            continue;
        }
        prev = Some(id);
        if let Some(&(old, _)) = order.last() {
            if let Some(v) = runs.get_mut(&old) {
                v.last_mut().unwrap().1 = idx;
            }
        }
        order.push((id, idx));
        if ids.contains(&id) == include {
            runs.entry(id).or_default().push((idx, n));
        }
    }
    let mut out = BufWriter::new(io::stdout().lock());
    let mut pos = 0;
    let mut buf = Vec::new();
    if args[5] == "list" {
        for id in runs.keys() {writeln!(out, "{id}")?;}
        return out.flush();
    }
    let mut written = 0;
    for (id, _) in order {
        let Some(spans) = runs.remove(&id) else {
            continue;
        };
        let mut lines = vec![];
        for (start, end) in spans {
            records.seek(SeekFrom::Start(32 + start * RECORD as u64))?;
            for _ in start..end {
                records.read_exact(&mut rec)?;
                let raw = u32at(&rec, 28) != 0;
                let p = if raw { 20 } else { 8 };
                let (off, len) = (u64at(&rec, p), u32at(&rec, p + 8) as u64);
                let conf = f32::from_bits(u32at(&rec, 32));
                if off > bytes || len > bytes - off || !conf.is_finite() || u32at(&rec, 0) != id {
                    return Err(invalid("bad record"));
                }
                if pos != base + off {
                    texts.seek(SeekFrom::Start(base + off))?;
                }
                buf.resize(len as usize, 0);
                texts.read_exact(&mut buf)?;
                pos = base + off + len;
                let t = std::str::from_utf8(&buf).map_err(|_| invalid("non-UTF8"))?;
                let text = if raw {
                    t.to_owned()
                } else {
                    HangulConverter::keyboard_to_hangul(t)
                };
                // Preserve character offsets by replacing control separators one for one.
                let text = text.replace(['\r', '\n', '\t'], " ");
                let mut hits = vec![];
                matcher.scan(&text, |a, n, i, s| hits.push((a, n, i, s)));
                clues.scan(&text, |a, n, i, s| hits.push((a, n, i + offset, s)));
                for (a, ch) in text.chars().enumerate() {
                    if ch == '낳' || ch == '딸' {
                        hits.push((a, 1, single + usize::from(ch == '딸'), 0));
                    }
                }
                lines.push(Line {
                    page: u32at(&rec, 4) + 1,
                    conf,
                    raw,
                    text,
                    hits,
                });
            }
        }
        lines.sort_by_key(|l| l.page);
        let mut fingerprint = std::collections::hash_map::DefaultHasher::new();
        let mut content: Vec<_> = lines.iter().map(|l| l.text.as_str()).collect();
        content.sort_unstable();
        content.dedup();
        content.hash(&mut fingerprint);
        writeln!(
            out,
            "W\t{id}\t{}\t{:016x}",
            lines.len(),
            fingerprint.finish()
        )?;
        for (i, l) in lines.iter().enumerate() {
            if l.hits.is_empty()
                && !(i > 0 && !lines[i - 1].hits.is_empty() && lines[i - 1].page == l.page)
                && !(i + 1 < lines.len()
                    && !lines[i + 1].hits.is_empty()
                    && lines[i + 1].page == l.page)
            {
                continue;
            }
            write!(out, "{}\t{}\t{}\t{}\t", i + 1, l.page, l.conf, l.raw as u8)?;
            for (a, n, j, s) in &l.hits {
                write!(out, "{a},{n},{j},{s} ")?;
            }
            writeln!(out, "\t{}", l.text)?;
        }
        writeln!(out, "E")?;
        written += 1;
    }
    writeln!(out, "DONE\t{written}\t{n}")?;
    out.flush()
}

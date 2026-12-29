// Exact, overlapping OCR matches. Read one work at a time, even when its
// records are spread across several disjoint runs in the FSCM.
#[allow(dead_code)]
#[path = "../../violet-message-search/src/displant.rs"]
mod displant;
use displant::HangulConverter;
use std::{
    collections::{BTreeMap, HashMap},
    env,
    fs::{self, File},
    io::{self, BufReader, BufWriter, Read, Seek, SeekFrom, Write},
};

const RECORD: usize = 52;
fn u32at(r: &[u8], i: usize) -> u32 {
    u32::from_le_bytes(r[i..i + 4].try_into().unwrap())
}
fn u64at(r: &[u8], i: usize) -> u64 {
    u64::from_le_bytes(r[i..i + 8].try_into().unwrap())
}

#[derive(Default)]
struct Node {
    child: HashMap<char, usize>,
    word: Option<u16>,
}

#[derive(Default)]
struct Form {
    tag: u16,
    prior: bool,
    works: u32,
    hits: u64,
    repeated: u32,
    last_work: Option<u32>,
    count: u32,
}

fn main() -> io::Result<()> {
    let args: Vec<_> = env::args().collect();
    let mut trie = vec![Node::default()];
    let mut forms = vec![];
    for row in fs::read_to_string(&args[2])?.lines() {
        let mut fields = row.split('\t');
        let word = fields.next().unwrap();
        assert!(!word.is_empty() && word.chars().all(|c| ('가'..='힣').contains(&c)));
        let mut node = 0;
        for c in word.chars() {
            let next = trie.len();
            node = *trie[node].child.entry(c).or_insert(next);
            if node == next {
                trie.push(Node::default());
            }
        }
        assert!(trie[node]
            .word
            .replace(u16::try_from(forms.len()).unwrap())
            .is_none());
        forms.push(Form {
            tag: fields.next().unwrap().parse().unwrap(),
            prior: fields.next().unwrap() == "1",
            ..Form::default()
        });
    }
    let mut records = BufReader::with_capacity(512 * 1024, File::open(&args[1])?);
    let mut texts = BufReader::with_capacity(128 * 1024, File::open(&args[1])?);
    let mut header = [0; 32];
    records.read_exact(&mut header)?;
    assert_eq!(&header[..8], b"FSCMMSG1");
    assert_eq!(u32at(&header, 8), 1);
    let (n, bytes) = (u64at(&header, 16), u64at(&header, 24));
    let base = n
        .checked_mul(RECORD as u64)
        .unwrap()
        .checked_add(32)
        .unwrap();
    assert_eq!(
        base.checked_add(bytes),
        Some(records.get_ref().metadata()?.len())
    );

    let mut rec = [0; RECORD];
    let mut spans = HashMap::<u32, Vec<(u64, u64)>>::new();
    let mut order = Vec::new();
    let mut start = 0;
    let mut prev = None;
    for i in 0..n {
        records.read_exact(&mut rec)?;
        let id = u32at(&rec, 0);
        if prev != Some(id) {
            if let Some(old) = prev {
                spans.get_mut(&old).unwrap().push((start, i));
            }
            if !spans.contains_key(&id) {
                order.push(id);
                spans.insert(id, vec![]);
            }
            start = i;
            prev = Some(id);
        }
    }
    if let Some(old) = prev {
        spans.get_mut(&old).unwrap().push((start, n));
    }
    eprintln!("{} works, {n} records", order.len());
    let mut output = BufWriter::new(io::stdout().lock());
    let mut buf = vec![];
    let mut chars = vec![];
    let mut pos = 0;
    let mut total = 0;
    let mut pairs = 0;
    for (idx, id) in order.into_iter().enumerate() {
        let mut by_tag = BTreeMap::<u16, Vec<(u32, u16)>>::new();
        let mut lines = 0u32;
        for (start, end) in spans.remove(&id).unwrap() {
            records.seek(SeekFrom::Start(32 + start * RECORD as u64))?;
            for _ in start..end {
                records.read_exact(&mut rec)?;
                assert_eq!(u32at(&rec, 0), id);
                let page = u32at(&rec, 4).checked_add(1).unwrap();
                let raw = u32at(&rec, 28) != 0;
                let p = if raw { 20 } else { 8 };
                let (off, len) = (u64at(&rec, p), u32at(&rec, p + 8) as u64);
                assert!(off <= bytes && len <= bytes - off);
                if pos != base + off {
                    texts.seek(SeekFrom::Start(base + off))?;
                }
                buf.resize(len as usize, 0);
                texts.read_exact(&mut buf)?;
                pos = base + off + len;
                let t = std::str::from_utf8(&buf).unwrap();
                let decoded;
                let text = if raw {
                    t
                } else {
                    decoded = HangulConverter::keyboard_to_hangul(t);
                    &decoded
                };
                lines += 1;
                chars.clear();
                chars.extend(text.chars());
                // Every start position is independent, including nested words.
                for i in 0..chars.len() {
                    let mut node = 0;
                    for c in &chars[i..] {
                        let Some(&next) = trie[node].child.get(c) else {
                            break;
                        };
                        node = next;
                        if let Some(w) = trie[node].word {
                            let f = &mut forms[w as usize];
                            if f.last_work != Some(id) {
                                f.works += 1;
                                f.count = 0;
                                f.last_work = Some(id);
                            }
                            f.hits += 1;
                            f.count += 1;
                            f.repeated += u32::from(f.count == 2);
                            by_tag.entry(f.tag).or_default().push((page, w));
                        }
                    }
                }
            }
        }
        total += lines as u64;
        pairs += by_tag.len();
        // Lexicographic tag ids, one row per work/tag. See HEADER and PAIR in lex_works.py.
        for x in [id, lines, by_tag.len() as u32] {
            output.write_all(&x.to_le_bytes())?;
        }
        for (tag, mut evidence) in by_tag {
            evidence.sort_unstable();
            let prior = evidence.iter().any(|&(_, w)| forms[w as usize].prior);
            let (first, word) = evidence[0];
            let hits = u32::try_from(evidence.len()).unwrap();
            evidence.dedup_by_key(|x| x.0);
            output.write_all(&tag.to_le_bytes())?;
            output.write_all(&word.to_le_bytes())?;
            for x in [hits, evidence.len() as u32, first] {
                output.write_all(&x.to_le_bytes())?;
            }
            output.write_all(&[prior as u8])?;
        }
        if (idx + 1) % 20000 == 0 {
            eprintln!("{} works, {total} lines, {pairs} pairs", idx + 1);
        }
    }
    assert_eq!(total, n);
    output.flush()?;
    let mut counts = BufWriter::new(File::create(&args[3])?);
    for f in forms {
        writeln!(counts, "{}\t{}\t{}", f.works, f.hits, f.repeated)?;
    }
    eprintln!("Finished {total} lines, {pairs} pairs");
    counts.flush()
}

// Stream already selected forms against the source, keeping only distinct work IDs.
#[allow(dead_code)]
#[path = "../../violet-message-search/src/displant.rs"]
mod displant;
use displant::HangulConverter;
use std::{
    collections::{HashMap, HashSet},
    fs::File,
    io::{BufReader, Read, Seek, SeekFrom},
};
fn u32at(r: &[u8], i: usize) -> u32 {
    u32::from_le_bytes(r[i..i + 4].try_into().unwrap())
}
fn u64at(r: &[u8], i: usize) -> u64 {
    u64::from_le_bytes(r[i..i + 8].try_into().unwrap())
}
fn main() -> std::io::Result<()> {
    let a = std::env::args().collect::<Vec<_>>();
    let terms = std::fs::read_to_string(&a[2])?;
    let mut lookup: HashMap<&str, Vec<(&str, HashSet<u32>)>> = HashMap::new();
    for t in terms.lines() {
        lookup.entry(&t[..6]).or_default().push((t, HashSet::new()));
    }
    let mut index = BufReader::with_capacity(1024 * 1024, File::open(&a[1])?);
    let mut text = BufReader::with_capacity(1024 * 1024, File::open(&a[1])?);
    let mut head = [0; 32];
    index.read_exact(&mut head)?;
    assert_eq!(&head[..8], b"FSCMMSG1");
    let n = u64at(&head, 16);
    let base = 32 + n * 52;
    text.seek(SeekFrom::Start(base))?;
    let mut pos = 0;
    let mut buf = Vec::new();
    let mut rec = [0; 52];
    let mut ids = HashSet::new();
    for i in 0..n {
        if i % 10000000 == 0 {
            eprintln!("{i}/{n}");
        }
        index.read_exact(&mut rec)?;
        let id = u32at(&rec, 0);
        ids.insert(id);
        let raw = u32at(&rec, 28) > 0;
        let p = if raw { 20 } else { 8 };
        let off = u64at(&rec, p);
        let len = u32at(&rec, p + 8) as usize;
        if len < if raw { 18 } else { 12 } {
            continue;
        }
        if pos != off {
            text.seek_relative(off as i64 - pos as i64)?;
        }
        buf.resize(len, 0);
        text.read_exact(&mut buf)?;
        pos = off + len as u64;
        let s = std::str::from_utf8(&buf).unwrap();
        let decoded;
        let s = if raw {
            s
        } else {
            decoded = HangulConverter::keyboard_to_hangul(s);
            &decoded
        };
        for run in s.split(|c: char| !('가'..='힣').contains(&c)) {
            if run.len() < 18 {
                continue;
            }
            for i in (0..=run.len() - 18).step_by(3) {
                if let Some(items) = lookup.get_mut(&run[i..i + 6]) {
                    for (t, works) in items {
                        if run[i..].starts_with(*t) {
                            works.insert(id);
                        }
                    }
                }
            }
        }
    }
    eprintln!("{} lines and {} works", n, ids.len());
    println!("term\tall_works");
    for t in terms.lines() {
        let item = lookup[&t[..6]].iter().find(|v| v.0 == t).unwrap();
        println!("{}\t{}", t, item.1.len());
    }
    Ok(())
}

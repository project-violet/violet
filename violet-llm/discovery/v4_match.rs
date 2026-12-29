//! Streaming dictionary matcher. Compile observed jamo edits into the lookup
//! index once. No edit-distance search, token allocation or line joins on hits.
use std::{
    collections::HashMap,
    fs,
    io::{self, BufRead, BufReader, BufWriter, Write},
    time::Instant,
};
const BASE: u32 = 0xac00;
const SHIFT: usize = 14;
const MAX: usize = 7;
type Edit = (usize, u32, u32);
type Index = HashMap<u128, Vec<usize>>;
fn encode(chars: &[char]) -> u128 {
    chars
        .iter()
        .fold(0, |s, &c| (s << SHIFT) | (c as u32 - BASE + 1) as u128)
}
fn jamo(c: char) -> [u32; 3] {
    let n = c as u32 - BASE;
    [n / 588, n / 28 % 21, n % 28]
}
fn masked(code: u128, pos: usize) -> u128 {
    code & !(16383_u128 << (pos * SHIFT))
}
fn delta(a: &[char], b: &[char]) -> Option<Edit> {
    if a.len() != b.len() {
        return None;
    }
    let mut one = None;
    for (&x, &y) in a.iter().zip(b) {
        if x == y {
            continue;
        }
        for (i, (u, v)) in jamo(x).into_iter().zip(jamo(y)).enumerate() {
            if u != v {
                if one.is_some() {
                    return None;
                }
                one = Some((i, u, v))
            }
        }
    }
    one
}
pub(crate) struct Lookup {
    exact: Index,
    variant: Index,
    rules: HashMap<Edit, u32>,
    terms: Vec<Vec<char>>,
    reference: bool,
}
impl Lookup {
    pub(crate) fn new(terms: Vec<(String, bool)>, rules: HashMap<Edit, u32>, reference: bool) -> Self {
        let mut exact = Index::new();
        let mut variant = Index::new();
        let mut words = vec![];
        for (id, (t, similar)) in terms.iter().enumerate() {
            let w: Vec<_> = t.chars().collect();
            assert!((2..=MAX).contains(&w.len()) && w.iter().all(|c| ('가'..='힣').contains(c)));
            let code = encode(&w);
            exact.entry(code).or_default().push(id);
            if *similar {
                assert!(w.len() >= 3);
                for (i, &ch) in w.iter().rev().enumerate() {
                    let prefix = masked(code, i);
                    if reference {
                        // Include length and position: deleting a leading syllable loses length.
                        variant
                            .entry(prefix | ((i as u128 + 1) << 110))
                            .or_default()
                            .push(id);
                        continue;
                    }
                    let v = jamo(ch);
                    for &(axis, src, dst) in rules.keys() {
                        if v[axis] != dst {
                            continue;
                        }
                        let mut q = v;
                        q[axis] = src;
                        let x = 1 + (q[0] * 21 + q[1]) * 28 + q[2];
                        variant
                            .entry(prefix | ((x as u128) << (i * SHIFT)))
                            .or_default()
                            .push(id);
                    }
                }
            }
            words.push(w)
        }
        Self {
            exact,
            variant,
            rules,
            terms: words,
            reference,
        }
    }
    pub(crate) fn scan(&self, text: &str, mut emit: impl FnMut(usize, usize, usize, u32)) {
        let mut acc = 0u128;
        let mut len = 0;
        let mut ring = ['가'; MAX];
        for (pos, c) in text.chars().enumerate() {
            if !('가'..='힣').contains(&c) {
                acc = 0;
                len = 0;
                continue;
            }
            acc = (acc << SHIFT) | (c as u32 - BASE + 1) as u128;
            len = MAX.min(len + 1);
            if self.reference {
                ring[pos % MAX] = c;
            }
            for n in 2..=len {
                let start = pos + 1 - n;
                let code = acc & ((1u128 << (n * SHIFT)) - 1);
                if let Some(ids) = self.exact.get(&code) {
                    for &id in ids {
                        emit(start, n, id, 0)
                    }
                    continue;
                }
                if n == 2 || n > 5 {
                    continue;
                }
                if self.reference {
                    for j in 0..n {
                        if let Some(ids) = self
                            .variant
                            .get(&(masked(code, j) | ((j as u128 + 1) << 110)))
                        {
                            let mut w = ['가'; MAX];
                            for i in 0..n {
                                w[i] = ring[(start + i) % MAX]
                            }
                            for &id in ids {
                                if let Some(edit) = delta(&w[..n], &self.terms[id]) {
                                    if let Some(&support) = self.rules.get(&edit) {
                                        emit(start, n, id, support)
                                    }
                                }
                            }
                        }
                    }
                } else if let Some(ids) = self.variant.get(&code) {
                    let mut w = ['가'; MAX];
                    for (i, m) in w.iter_mut().take(n).enumerate() {
                        *m = char::from_u32(
                            BASE - 1 + ((code >> ((n - i - 1) * SHIFT)) & 16383) as u32,
                        )
                        .unwrap();
                    }
                    for &id in ids {
                        let edit = delta(&w[..n], &self.terms[id]).unwrap();
                        emit(start, n, id, self.rules[&edit])
                    }
                }
            }
        }
    }
}
fn main() -> io::Result<()> {
    let args: Vec<_> = std::env::args().collect();
    let start = Instant::now();
    let reference = args.iter().any(|x| x == "--reference");
    let terms = fs::read_to_string(&args[1])?
        .lines()
        .map(|line| {
            let (word, flag) = line.split_once('\t').unwrap();
            (word.to_owned(), flag == "1")
        })
        .collect();
    let mut rules = HashMap::new();
    for l in fs::read_to_string(&args[2])?.lines().skip(1) {
        let f: Vec<_> = l.split('\t').collect();
        let support: u32 = f[5].parse().unwrap();
        let frames: u32 = f[6].parse().unwrap();
        if support >= 2 && frames >= 2 {
            rules.insert(
                (
                    f[0].parse().unwrap(),
                    f[1].parse().unwrap(),
                    f[2].parse().unwrap(),
                ),
                support,
            );
        }
    }
    let index = Lookup::new(terms, rules, reference);
    let allowed: std::collections::HashSet<_> = fs::read_to_string(&args[3])?
        .lines()
        .map(str::to_string)
        .collect();
    let init = start.elapsed();
    let mut out = BufWriter::new(io::stdout().lock());
    let mut hits = vec![];
    let mut lines = 0;
    let mut total = 0;
    for l in BufReader::new(fs::File::open(&args[4])?).lines().skip(1) {
        let line = l?;
        let mut fields = line.splitn(6, '\t');
        let work = fields.next().unwrap();
        if !allowed.contains(work) {
            continue;
        }
        let row = fields.nth(1).unwrap();
        let text = fields.nth(2).unwrap();
        lines += 1;
        hits.clear();
        index.scan(text, |a, n, i, count| hits.push((a, n, i, count)));
        hits.sort_unstable();
        total += hits.len();
        for (a, n, i, count) in &hits {
            writeln!(out, "{work}\t{row}\t{a}\t{n}\t{i}\t{count}")?;
        }
    }
    out.flush()?;
    eprintln!("{{\"reference\":{},\"init_ms\":{},\"elapsed_ms\":{},\"lines\":{},\"hits\":{},\"directions\":{},\"keys\":{}}}",reference,init.as_millis(),start.elapsed().as_millis(),lines,total,index.rules.len(),index.variant.len());
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    fn both(text: &str) -> Vec<(usize, usize, usize, u32)> {
        let mut actual = vec![];
        for reference in [false, true] {
            let mut got = vec![];
            let idx = Lookup::new(
                vec![
                    ("학교".into(), false),
                    ("선생님".into(), true),
                    ("여선생님".into(), true),
                    ("선생남".into(), false),
                ],
                HashMap::from([((1, 0, 20), 3), ((2, 0, 21), 4), ((0, 12, 9), 6)]),
                reference,
            );
            idx.scan(text, |a, n, i, s| got.push((a, n, i, s)));
            got.sort();
            if reference {
                assert_eq!(actual, got)
            } else {
                actual = got
            }
        }
        actual
    }
    #[test]
    fn boundaries() {
        assert_eq!(both("x학 교!학고선생남"), vec![(7, 3, 3, 0)]);
        assert_eq!(
            both("장소여선생남!학교"),
            vec![(2, 4, 2, 3), (3, 3, 3, 0), (7, 2, 0, 0)]
        );
        assert!(both("선새남").is_empty());
        assert_eq!(both("선새님"), vec![(0, 3, 1, 4)]);
    }
    #[test]
    fn single_change() {
        assert_eq!(delta(&['소', '꼽'], &['소', '꿉']), Some((1, 8, 13)));
        assert_eq!(delta(&['학'], &['교']), None);
        assert_eq!(delta(&['빛'], &['비']), Some((2, 23, 0)));
    }
}

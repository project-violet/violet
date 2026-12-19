//! Discover shared expressions from the resident keyboard corpus. The per-store
//! cache holds only the latest analysis, never a copy of the dialogue.
use std::collections::{HashMap, HashSet};
use std::sync::Mutex;
use std::time::Instant;

use aho_corasick::{AhoCorasick, AhoCorasickKind};
use rayon::prelude::*;
use serde::{Deserialize, Serialize};

use super::{convert_query, ArticleRows, MessageSource, MessageStore, MESSAGES};
use crate::displant::HangulConverter;

const MAX_SEEDS: usize = 64; // one bit per work
const MAX_DIALOGUES: usize = 8;
const MAX_TERMS: usize = 32;
const MAX_PATTERNS: usize = 4096;
const MIN_CONFIDENCE: f32 = 0.7;
const MAX_HITS: usize = 1_500_000;

#[derive(Deserialize, Default, Clone, Copy)]
#[serde(rename_all = "camelCase")]
pub enum Method {
    #[default]
    Distinctive,
    Coverage,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct Adjustment {
    text: String,
    weight: f64,
    required: bool,
}

#[derive(Deserialize)]
#[serde(untagged)]
enum Dialogue {
    One(String),
    All(Vec<String>),
}

#[derive(Deserialize, Default)]
#[serde(rename_all = "camelCase", default, deny_unknown_fields)]
pub struct Request {
    ids: Vec<u32>,
    dialogue: Option<Dialogue>,
    exclude_ids: Vec<u32>,
    adjustments: Vec<Adjustment>,
    method: Method,
    nearby: Option<bool>,
    min_matches: Option<usize>,
    offset: usize,
    limit: Option<usize>,
}

#[derive(Debug, PartialEq)]
pub enum Error {
    Invalid,
    TooBroad,
    Internal,
}

#[derive(Serialize, Clone)]
#[serde(rename_all = "camelCase")]
struct Term {
    text: String,
    seed_count: u32,
    group_count: u32,
    work_count: u32,
    importance: f64,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Evidence {
    term: usize,
    page: u32,
    rect: [f32; 4],
    correctness: f32,
    text: String,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Recommendation {
    article_id: u32,
    score: f64,
    matches: Vec<Evidence>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Response {
    scenes: Vec<Scene>,
    dialogue_count: usize,
    corpus_size: usize,
    missing_ids: Vec<u32>,
    seed_groups: usize,
    terms: Vec<Term>,
    total: usize,
    results: Vec<Recommendation>,
    reused: bool,
    elapsed_ms: f64,
}

#[derive(Clone, Copy)]
struct Hit {
    page: u32,
    index: u32,
    term: u8,
}

struct Candidate {
    id: u32,
    hits: Vec<Hit>,
}

#[derive(Serialize, Clone)]
#[serde(rename_all = "camelCase")]
struct Scene {
    article_id: u32,
    page: u32,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    other_pages: Vec<u32>,
}

impl Scene {
    fn distance(&self, page: u32) -> u32 {
        self.other_pages
            .iter()
            .fold(self.page.abs_diff(page), |d, p| d.min(p.abs_diff(page)))
    }
}

pub(super) struct Profile {
    seeds: Vec<u32>,
    dialogue: Vec<String>,
    scenes: Vec<Scene>,
    dialogue_count: usize,
    records: usize,
    groups: usize,
    terms: Vec<Term>,
    candidates: Vec<Candidate>,
}

pub(super) type Cache = Mutex<Option<Profile>>;

pub fn search(request: Request) -> Result<Response, Error> {
    let store = MESSAGES.read().map_err(|_| Error::Internal)?;
    run(&store, request)
}

fn run(store: &MessageStore, mut request: Request) -> Result<Response, Error> {
    let start = Instant::now();
    let min_matches = request.min_matches.unwrap_or(1);
    let limit = request.limit.unwrap_or(24);
    let mut dialogue = match request.dialogue.take() {
        None => vec![],
        Some(Dialogue::One(q)) => vec![q],
        Some(Dialogue::All(q)) if (1..=MAX_DIALOGUES).contains(&q.len()) => q,
        _ => return Err(Error::Invalid),
    };
    for q in &mut dialogue {
        q.retain(|c| !c.is_whitespace());
    }
    // AND is commutative, including on cache hits.
    dialogue.sort_unstable();
    dialogue.dedup();
    if (request.ids.is_empty() && dialogue.is_empty())
        || dialogue.iter().any(|q| {
            !(2..=100).contains(&q.chars().count())
                || !q.chars().all(|c| ('가'..='힣').contains(&c))
                || request.ids.len() >= MAX_SEEDS
        })
        || request.ids.len() > MAX_SEEDS
        || request.ids.contains(&0)
        || request.exclude_ids.len() > 5000
        || request.adjustments.len() > MAX_TERMS
        || !(1..=MAX_TERMS).contains(&min_matches)
        || !(1..=60).contains(&limit)
        || request.adjustments.iter().any(|a| {
            a.text.is_empty()
                || a.text.len() > 64
                || !a.weight.is_finite()
                || !(0.0..=3.0).contains(&a.weight)
                || (a.required && a.weight == 0.0)
        })
    {
        return Err(Error::Invalid);
    }
    request.ids.sort_unstable();
    request.ids.dedup();
    let (seeds, missing_ids): (Vec<_>, Vec<_>) = request
        .ids
        .iter()
        .copied()
        .partition(|id| store.by_article.contains_key(id));
    // Serialize memory-intensive analyses. Loads only append records, so the
    // record count is a generation number within this MessageStore.
    let mut cache = store.recommendations.lock().map_err(|_| Error::Internal)?;
    let reused = cache.as_ref().is_some_and(|p| {
        p.seeds == seeds && p.dialogue == dialogue && p.records == store.messages.len()
    });
    if !reused {
        *cache = None;
        *cache = Some(analyze(store, seeds, dialogue)?);
    }
    let profile = cache.as_ref().ok_or(Error::Internal)?;
    let (total, results) = rank(store, profile, &request, min_matches, limit)?;
    Ok(Response {
        scenes: profile.scenes.clone(),
        dialogue_count: profile.dialogue_count,
        corpus_size: store.by_article.len(),
        missing_ids,
        seed_groups: profile.groups,
        terms: profile.terms.clone(),
        total,
        results,
        reused,
        elapsed_ms: start.elapsed().as_secs_f64() * 1000.0,
    })
}

#[derive(Default)]
struct Support {
    works: u64,
    context: u64,
    same_page: u64,
    count: u32,
}

// Compare the first four pages of manual examples or the actual scene
// window of dialogue examples, even when it occurs late in the work.
fn group_masks(phrases: &HashMap<String, Support>, n: usize) -> Vec<u64> {
    let mut common = vec![0u8; n * n];
    let mut groups: Vec<_> = (0..n).map(|i| 1u64 << i).collect();
    for (text, s) in phrases {
        if text.chars().count() < 5 || s.context.count_ones() < 2 {
            continue;
        }
        let mut bits = s.context;
        while bits != 0 {
            let i = bits.trailing_zeros() as usize;
            bits &= bits - 1;
            let mut rest = bits;
            while rest != 0 {
                let j = rest.trailing_zeros() as usize;
                rest &= rest - 1;
                if groups[i] == groups[j] {
                    continue;
                }
                common[i * n + j] += 1;
                if common[i * n + j] == 20 {
                    let from = groups[j];
                    let to = groups[i];
                    for group in &mut groups {
                        if *group == from {
                            *group = to;
                        }
                    }
                }
            }
        }
    }
    groups
}

struct Pattern {
    text: String,
    support: Support,
    groups: u64,
}

fn extract(
    store: &MessageStore,
    seeds: &[u32],
    scenes: &[Scene],
    dialogue: &[String],
) -> (Vec<Pattern>, usize) {
    let mut phrases = HashMap::<String, Support>::new();
    // Bound scratch space independently of page counts. Sample across a
    // long work instead of truncating all of its later chapters.
    let count = seeds.len() + scenes.len();
    let quota = 120_000 / count.max(1);
    let sources = seeds
        .iter()
        .map(|&id| (id, None))
        .chain(scenes.iter().map(|s| (s.article_id, Some(s))));
    for (i, (id, center)) in sources.enumerate() {
        let rows = &store.by_article[&id];
        let mut remaining = quota.min(12_000);
        let stride = if center.is_some() {
            1
        } else {
            rows.len().div_ceil((remaining / 8).max(1)).max(1)
        };
        for index in rows.iter().step_by(stride) {
            if remaining == 0 {
                break;
            }
            let index = index as usize;
            let page = store.messages.location(index).1;
            if center.is_some_and(|p| p.distance(page) > 1) {
                continue;
            }
            let msg = store.message_at(index);
            if msg.correct < MIN_CONFIDENCE {
                continue;
            }
            let text = HangulConverter::keyboard_to_hangul(
                &msg.message.chars().take(384).collect::<String>(),
            );
            if dialogue.iter().any(|q| text.contains(q)) {
                continue;
            }
            let chars: Vec<_> = text.chars().take(remaining).collect();
            remaining -= chars.len();
            for size in 3..=7 {
                for window in chars.windows(size) {
                    // The legacy writer drops final ㅊ. Don't emit a query
                    // that cannot be encoded back to the sampled syllables.
                    if !window
                        .iter()
                        .all(|&c| ('가'..='힣').contains(&c) && (c as u32 - 0xAC00) % 28 != 23)
                        || window.iter().all(|c| *c == window[0])
                    {
                        continue;
                    }
                    let phrase: String = window.iter().collect();
                    if dialogue.iter().any(|q| q.contains(&phrase)) {
                        continue;
                    }
                    let s = phrases.entry(phrase).or_default();
                    s.works |= 1 << i;
                    if center.is_some_and(|s| s.distance(page) == 0) {
                        s.same_page |= 1 << i;
                    }
                    if center.is_some() || page < 4 {
                        s.context |= 1 << i;
                    }
                    s.count += 1;
                }
            }
        }
    }
    let masks = group_masks(&phrases, count);
    let group_count = masks.iter().copied().collect::<HashSet<_>>().len();
    let mut patterns: Vec<_> = phrases
        .into_iter()
        .map(|(text, support)| {
            let mut groups = 0;
            let mut bits = support.works;
            while bits != 0 {
                groups |= masks[bits.trailing_zeros() as usize];
                bits &= bits - 1;
            }
            Pattern {
                text,
                support,
                groups,
            }
        })
        .collect();
    // Prefer repeated phrases across independent works. Single examples
    // can still use within-work repetition and distinctive one-offs.
    patterns.sort_unstable_by(|a, b| {
        let key = |p: &Pattern| {
            (
                p.groups.count_ones(),
                p.support.count.min(4),
                p.text.len().min(15),
            )
        };
        key(b).cmp(&key(a)).then_with(|| a.text.cmp(&b.text))
    });
    patterns.truncate(MAX_PATTERNS);
    (patterns, group_count)
}

struct Matcher {
    ac: AhoCorasick,
    endings: Vec<char>,
}

fn matcher<'a>(texts: impl Iterator<Item = &'a str>) -> Result<Matcher, Error> {
    let (patterns, endings): (Vec<_>, Vec<_>) = texts
        .map(|s| (convert_query(s), s.chars().next_back().unwrap()))
        .unzip();
    let ac = AhoCorasick::builder()
        .kind(Some(AhoCorasickKind::DFA))
        .build(patterns)
        .map_err(|_| Error::Internal)?;
    Ok(Matcher { ac, endings })
}

type Work<'a> = (u32, &'a ArticleRows);

fn scan(
    store: &MessageStore,
    rows: &ArticleRows,
    matcher: &Matcher,
    mut add: impl FnMut(usize, u32),
) {
    for ix in rows.iter() {
        let (range, confidence) = store.messages.key(ix as usize);
        if confidence < MIN_CONFIDENCE {
            continue;
        }
        let bytes = range.bytes(&store.message_bytes);
        for hit in matcher.ac.find_overlapping_iter(bytes) {
            let term = hit.pattern().as_usize();
            // A Korean initial + vowel always begins a syllable, but a
            // keyboard prefix can stop partway through the final syllable.
            if HangulConverter::ends_syllable(matcher.endings[term], &bytes[hit.end()..]) {
                add(term, ix);
            }
        }
    }
}

// Count distinct works, even when their messages span multiple files.
// No per-expression posting lists are retained during this pass.
fn frequencies(store: &MessageStore, works: &[Work], ac: &Matcher) -> Vec<u32> {
    let len = ac.ac.patterns_len();
    works
        .par_chunks(1024)
        .map(|chunk| {
            let mut counts = vec![0; len];
            let mut last = vec![None; len];
            for &(id, rows) in chunk {
                scan(store, rows, ac, |term, _| {
                    if last[term] != Some(id) {
                        counts[term] += 1;
                        last[term] = Some(id);
                    }
                });
            }
            counts
        })
        .reduce(
            || vec![0; len],
            |mut a, b| {
                for (x, y) in a.iter_mut().zip(b) {
                    *x += y;
                }
                a
            },
        )
}

// Test whether the expression recurs near the query in additional,
// independent scenes. These works never contribute new phrases.
fn corroborate(store: &MessageStore, scenes: &[Scene], ac: &Matcher) -> Vec<u32> {
    let mut counts = vec![0; ac.ac.patterns_len()];
    let mut last = vec![None; counts.len()];
    for scene in scenes {
        scan(
            store,
            &store.by_article[&scene.article_id],
            ac,
            |term, ix| {
                if last[term] != Some(scene.article_id)
                    && scene.distance(store.messages.location(ix as usize).1) <= 1
                {
                    last[term] = Some(scene.article_id);
                    counts[term] += 1;
                }
            },
        );
    }
    counts
}

fn select_terms(
    patterns: Vec<Pattern>,
    df: Vec<u32>,
    population: usize,
    scene_count: usize,
    validation: &[u32],
) -> Vec<Term> {
    let mut terms = Vec::new();
    for (index, (p, work_count)) in patterns.into_iter().zip(df).enumerate() {
        let group_count = p.groups.count_ones();
        let seed_count = p.support.works.count_ones();
        if work_count <= seed_count || work_count as usize > (population / 10).clamp(10, 10_000) {
            continue;
        }
        // A tiny local collection can have a phrase in every work. Keep
        // the weight positive so only an explicit zero disables a phrase.
        let idf = ((population + 1) as f64 / f64::from(work_count)).ln();
        let importance = if scene_count >= 8 {
            // Reward independent local support. A single copied line should
            // not win simply because it occurs in very few works.
            // Exclude background phrases as common in arbitrary works as
            // they are in the sampled windows.
            if group_count < 2
                || (population >= 1000
                    && group_count as usize * population <= work_count as usize * scene_count)
            {
                continue;
            }
            let on_page = p.support.same_page.count_ones().min(group_count);
            let support = f64::from(group_count - 1 + on_page);
            let confirmation = validation
                .get(index)
                .map_or(1.0, |&n| (1.0 + f64::from(n)).ln());
            if confirmation == 0.0 {
                continue;
            }
            support * idf.min(5.0).sqrt() * confirmation
        } else {
            (if group_count > 1 {
                f64::from(group_count - 1)
            } else {
                0.25
            }) * idf.powi(2)
        };
        terms.push((
            Term {
                text: p.text,
                seed_count,
                group_count,
                work_count,
                importance,
            },
            p.groups,
        ));
    }
    terms.sort_unstable_by(|(a, _), (b, _)| {
        b.importance
            .total_cmp(&a.importance)
            .then_with(|| b.text.len().cmp(&a.text.len()))
            .then_with(|| a.text.cmp(&b.text))
    });
    let mut selected = Vec::<Term>::new();
    let mut signatures = HashSet::new();
    // Diversify by the set of examples supporting a phrase. Relax this
    // preference when there are too few distinct sets (e.g. one example).
    for distinct in [true, false] {
        for (t, sig) in &terms {
            if distinct && signatures.contains(sig) {
                continue;
            }
            let s = &t.text;
            if selected.iter().any(|other| {
                let o = &other.text;
                // The extractor emits only three-byte Hangul syllables.
                s.contains(o)
                    || o.contains(s)
                    // Short sliding windows often differ by only a particle
                    // or one syllable. Retain one representative per stem.
                    || (scene_count >= 8 && s.len().min(o.len()) == 9
                        && s.char_indices().skip(1).any(|(end,_)| o.contains(&s[end-3..end+3])))
                    || (scene_count > 0
                        && (9..s.len().min(o.len()))
                            .step_by(3)
                            .any(|n| s.ends_with(&o[..n]) || o.ends_with(&s[..n])))
                    || (s.len().min(o.len()) >= 12
                        && (o[..9] == s[..9] || o[o.len() - 9..] == s[s.len() - 9..]))
            }) {
                continue;
            }
            signatures.insert(*sig);
            selected.push(t.clone());
            if selected.len() == MAX_TERMS {
                return selected;
            }
        }
    }
    selected
}

// Keep one high-confidence page per phrase and work. Exclude every direct hit from
// recommendations, including works beyond the context sampling budget.
fn find_scenes(
    store: &MessageStore,
    seeds: &[u32],
    queries: &[String],
) -> Result<(Vec<Scene>, HashSet<u32>), Error> {
    let ac = matcher(queries.iter().map(String::as_str))?;
    let keys: Vec<_> = queries.iter().map(|q| convert_query(q)).collect();
    let mut hits: Vec<_> = store
        .by_article
        .par_iter()
        .filter_map(|(&id, rows)| {
            // Scan all phrases together. Repeated hits for one cannot satisfy another.
            let mut best = [None; MAX_DIALOGUES];
            scan(store, rows, &ac, |term, index| {
                let (range, confidence) = store.messages.key(index as usize);
                let page = store.messages.location(index as usize).1;
                if best[term].is_none_or(|(score, p, _)| {
                    confidence > score || (confidence == score && page < p)
                }) {
                    let line = range.bytes(&store.message_bytes);
                    let key = keys[term].as_bytes();
                    let edge = line.starts_with(key) || line.ends_with(key);
                    best[term] = Some((confidence, page, edge));
                }
            });
            let (mut score, page, edge) = best[0]?;
            let mut boundaries = usize::from(edge);
            let mut other_pages = Vec::new();
            for &entry in &best[1..queries.len()] {
                let (confidence, other, at_edge) = entry?;
                score = score.min(confidence);
                boundaries += usize::from(at_edge);
                if other != page && !other_pages.contains(&other) {
                    other_pages.push(other);
                }
            }
            Some((
                (boundaries, score),
                Scene {
                    article_id: id,
                    page,
                    other_pages,
                },
            ))
        })
        .collect();
    hits.sort_unstable_by(|(a, x), (b, y)| {
        b.0.cmp(&a.0)
            .then_with(|| b.1.total_cmp(&a.1))
            .then_with(|| y.article_id.cmp(&x.article_id))
    });
    let direct = hits.iter().map(|(_, s)| s.article_id).collect();
    let mut seen_lines = HashSet::new();
    let mut scenes = Vec::new();
    for scene in hits
        .into_iter()
        .map(|(_, s)| s)
        .filter(|s| seeds.binary_search(&s.article_id).is_err())
    {
        let mut lines = HashSet::new();
        for ix in store.by_article[&scene.article_id].iter() {
            let ix = ix as usize;
            if scene.distance(store.messages.location(ix).1) > 1 {
                continue;
            }
            let (range, confidence) = store.messages.key(ix);
            let line = range.bytes(&store.message_bytes);
            if confidence >= MIN_CONFIDENCE && line.len() >= 18 {
                lines.insert(line);
            }
        }
        // Skip alternate editions before taking the sample so another
        // independent context can use the slot.
        if lines.intersection(&seen_lines).take(2).count() >= 2 {
            continue;
        }
        seen_lines.extend(lines);
        scenes.push(scene);
        if scenes.len() + seeds.len() == MAX_SEEDS + 512 {
            break;
        }
    }
    Ok((scenes, direct))
}

fn analyze(store: &MessageStore, seeds: Vec<u32>, dialogue: Vec<String>) -> Result<Profile, Error> {
    let (mut scenes, direct) = if dialogue.is_empty() {
        Default::default()
    } else {
        find_scenes(store, &seeds, &dialogue)?
    };
    let extra = scenes.split_off(scenes.len().min(MAX_SEEDS - seeds.len()));
    let (patterns, groups) = extract(store, &seeds, &scenes, &dialogue);
    let mut profile = Profile {
        seeds,
        dialogue,
        scenes,
        dialogue_count: direct.len(),
        records: store.messages.len(),
        groups,
        terms: vec![],
        candidates: vec![],
    };
    if patterns.is_empty() {
        return Ok(profile);
    }
    let mut works: Vec<_> = store.by_article.iter().map(|(&id, r)| (id, r)).collect();
    works.sort_unstable_by_key(|(_, r)| r.iter().next());
    let ac = matcher(patterns.iter().map(|p| p.text.as_str()))?;
    let counts = frequencies(store, &works, &ac);
    let validation = if extra.len() >= MAX_SEEDS && profile.seeds.is_empty() {
        corroborate(store, &extra, &ac)
    } else {
        Vec::new()
    };
    drop(ac);
    profile.terms = select_terms(
        patterns,
        counts,
        works.len(),
        profile.scenes.len(),
        &validation,
    );
    if profile.terms.is_empty() {
        return Ok(profile);
    }
    let ac = matcher(profile.terms.iter().map(|t| t.text.as_str()))?;
    let remaining = std::sync::atomic::AtomicUsize::new(MAX_HITS);
    profile.candidates = works
        .par_iter()
        .filter_map(|&(id, rows)| {
            if profile.seeds.binary_search(&id).is_ok() || direct.contains(&id) {
                return None;
            }
            let mut hits = Vec::<Hit>::new();
            let mut last = [None; MAX_TERMS];
            let mut overflow = false;
            scan(store, rows, &ac, |term, index| {
                if overflow {
                    return;
                }
                let page = store.messages.location(index as usize).1;
                if let Some(pos) = last[term] {
                    let previous: &mut Hit = &mut hits[pos];
                    if previous.page == page {
                        if store.messages.key(previous.index as usize).1
                            < store.messages.key(index as usize).1
                        {
                            previous.index = index;
                        }
                        return;
                    }
                }
                if remaining
                    .fetch_update(
                        std::sync::atomic::Ordering::Relaxed,
                        std::sync::atomic::Ordering::Relaxed,
                        |n| n.checked_sub(1),
                    )
                    .is_err()
                {
                    overflow = true;
                    return;
                }
                last[term] = Some(hits.len());
                hits.push(Hit {
                    page,
                    index,
                    term: term as u8,
                });
            });
            if overflow {
                return Some(Err(Error::TooBroad));
            }
            if hits.is_empty() {
                return None;
            }
            hits.sort_unstable_by_key(|h| (h.page, h.term, h.index));
            Some(Ok(Candidate { id, hits }))
        })
        .collect::<Result<_, _>>()?;
    Ok(profile)
}

struct Scoring {
    weights: [f64; MAX_TERMS],
    required: u32,
    min_matches: usize,
    nearby: bool,
}

struct RangeScore {
    score: f64,
    start: usize,
    end: usize,
}

impl Scoring {
    // Slide over actual hit pages, counting each phrase once in a window.
    // Using a mask avoids a bias towards longer works or repeated bubbles.
    fn best(&self, hits: &[Hit]) -> Option<RangeScore> {
        let mut best = None;
        let mut counts = [0usize; MAX_TERMS];
        let (mut start, mut end, mut mask) = (0, 0, 0u32);
        while start < hits.len() {
            let first = hits[start].page;
            while end < hits.len() && (!self.nearby || hits[end].page - first <= 2) {
                let t = hits[end].term as usize;
                counts[t] += 1;
                if self.weights[t] > 0.0 {
                    mask |= 1 << t;
                }
                end += 1;
            }
            if mask & self.required == self.required
                && mask.count_ones() as usize >= self.min_matches
            {
                let mut present = mask;
                let mut score = 0.0;
                while present != 0 {
                    score += self.weights[present.trailing_zeros() as usize];
                    present &= present - 1;
                }
                if best.as_ref().is_none_or(|r: &RangeScore| score > r.score) {
                    best = Some(RangeScore { score, start, end });
                }
            }
            if !self.nearby {
                break;
            }
            while start < end && hits[start].page == first {
                let t = hits[start].term as usize;
                counts[t] -= 1;
                if counts[t] == 0 {
                    mask &= !(1 << t);
                }
                start += 1;
            }
        }
        best
    }
}

fn rank(
    store: &MessageStore,
    profile: &Profile,
    request: &Request,
    min_matches: usize,
    limit: usize,
) -> Result<(usize, Vec<Recommendation>), Error> {
    let mut scoring = Scoring {
        weights: [0.0; MAX_TERMS],
        required: 0,
        min_matches,
        nearby: request.nearby.unwrap_or(!profile.dialogue.is_empty()),
    };
    let mut tweaks: HashMap<_, _> = request.adjustments.iter().map(|a| (&a.text, a)).collect();
    if tweaks.len() != request.adjustments.len() {
        return Err(Error::Invalid);
    }
    for (i, t) in profile.terms.iter().enumerate() {
        let a = tweaks.remove(&t.text);
        scoring.weights[i] = a.map_or(1.0, |a| a.weight)
            * match request.method {
                Method::Distinctive => t.importance,
                Method::Coverage => 1.0,
            };
        if a.is_some_and(|a| a.required) {
            scoring.required |= 1 << i;
        }
    }
    if !tweaks.is_empty() {
        return Err(Error::Invalid);
    }
    let possible: f64 = scoring.weights.iter().sum();
    let excluded: HashSet<_> = request.exclude_ids.iter().copied().collect();
    let mut hits: Vec<_> = profile
        .candidates
        .iter()
        .filter(|c| !excluded.contains(&c.id))
        .filter_map(|c| scoring.best(&c.hits).map(|r| (c, r)))
        .collect();
    hits.sort_unstable_by(|(a, x), (b, y)| {
        y.score.total_cmp(&x.score).then_with(|| b.id.cmp(&a.id))
    });
    if !profile.dialogue.is_empty() {
        // Group alternate editions by the strongest evidence and its
        // neighbors, before pagination. Page numbers can differ by edition.
        let mut seen = HashSet::new();
        hits.retain(|(work, range)| {
            let strongest = work.hits[range.start..range.end]
                .iter()
                .max_by(|a, b| {
                    scoring.weights[a.term as usize].total_cmp(&scoring.weights[b.term as usize])
                })
                .unwrap();
            let index = strongest.index as usize;
            let line = |i: usize| {
                if i >= store.messages.len() || store.messages.location(i).0 != work.id {
                    return &[][..];
                }
                store.messages.key(i).0.bytes(&store.message_bytes)
            };
            let key = (line(index.wrapping_sub(1)), line(index), line(index + 1));
            key.0.len() + key.1.len() + key.2.len() < 36 || seen.insert(key)
        });
    }
    let total = hits.len();
    let results = hits
        .into_iter()
        .skip(request.offset)
        .take(limit)
        .map(|(work, range)| {
            let mut seen = 0u32;
            let mut matches = Vec::new();
            for h in &work.hits[range.start..range.end] {
                let term = h.term as usize;
                if scoring.weights[term] == 0.0 || seen & (1 << term) != 0 {
                    continue;
                }
                seen |= 1 << term;
                let index = h.index as usize;
                let row = store.message_at(index);
                #[cfg(not(feature = "raw"))]
                let raw: Option<&str> = None;
                #[cfg(feature = "raw")]
                let raw = store.raw_at(index);
                let text = raw
                    .filter(|text| !text.is_empty())
                    .map(|s| s.chars().take(180).collect())
                    .unwrap_or_else(|| {
                        HangulConverter::keyboard_to_hangul(
                            &row.message.chars().take(384).collect::<String>(),
                        )
                    });
                matches.push(Evidence {
                    term,
                    page: h.page,
                    rect: store.messages.rects(index),
                    correctness: row.correct,
                    text,
                });
            }
            matches.sort_by(|a, b| {
                let key = |m: &Evidence| scoring.required & (1 << m.term) != 0;
                key(b)
                    .cmp(&key(a))
                    .then_with(|| scoring.weights[b.term].total_cmp(&scoring.weights[a.term]))
            });
            Recommendation {
                article_id: work.id,
                score: (range.score / possible * 100.0).min(100.0),
                matches,
            }
        })
        .collect();
    Ok((total, results))
}

#[cfg(test)]
mod tests;

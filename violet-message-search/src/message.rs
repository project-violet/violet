use std::cmp::Ordering;
use std::collections::{BinaryHeap, HashMap};
use std::env;
use std::fs::File;
use std::io::{self, BufReader, Read, Write};
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering as AtomicOrdering};
use std::sync::{LazyLock, RwLock};
use std::time::{Duration, Instant};

use itertools::Itertools;
use rayon::iter::{IntoParallelIterator, IntoParallelRefIterator, ParallelIterator};
use serde::Serialize;

use crate::binding::{CachedPartialRatio, CachedRatio, SimilarityMethod};
use crate::cache::{with_cache_status, CacheStatus};
use crate::displant::HangulConverter;

mod metadata;
pub mod mobile;
mod prefilter;
pub mod recommendations;

static MESSAGES: LazyLock<RwLock<MessageStore>> =
    LazyLock::new(|| RwLock::new(MessageStore::default()));

#[derive(Default)]
struct MessageStore {
    recommendations: recommendations::Cache,
    messages: metadata::Metadata,
    message_bytes: Vec<u8>,
    overlapping_offsets: bool,
    shards: Vec<prefilter::Shard>,
    #[cfg(feature = "raw")]
    raw_ranges: Vec<TextRange>,
    by_article: HashMap<u32, ArticleRows>,
}

#[derive(Default)]
struct SearchStats {
    candidates: usize,
    scored: usize,
    exact_scored: usize,
    fuzzy_scored: usize,
    score_elapsed: Duration,
    sort_elapsed: Duration,
    take_elapsed: Duration,
}

type MessageIndex = u32;

// Most articles occupy a single run. Only materialize individual indexes
// if an article appears again after a gap, including across input files.
enum ArticleRows {
    Run(std::ops::Range<usize>),
    Scattered(Vec<MessageIndex>),
}

impl ArticleRows {
    fn len(&self) -> usize {
        match self {
            Self::Run(run) => run.len(),
            Self::Scattered(ids) => ids.len(),
        }
    }

    fn iter(&self) -> impl Iterator<Item = MessageIndex> + '_ {
        match self {
            Self::Run(run) => itertools::Either::Left(run.clone().map(|i| i as MessageIndex)),
            Self::Scattered(ids) => itertools::Either::Right(ids.iter().copied()),
        }
    }

    fn append(&mut self, run: std::ops::Range<usize>) {
        if let Self::Run(previous) = self {
            if previous.end == run.start {
                previous.end = run.end;
                return;
            }
            *self = Self::Scattered(self.iter().collect());
        }
        if let Self::Scattered(ids) = self {
            ids.extend(run.map(|i| i as MessageIndex));
        }
    }
}

const FLAT_MAGIC: &[u8; 8] = b"FSCMMSG1";
const FLAT_VERSION: u32 = 1;
const FLAT_FLAG_RAW: u32 = 1;
const FLAT_RECORD_LEN: usize = 52;

// Keep a 64-bit arena offset without padding every resident range to 16 bytes.
#[derive(Clone, Copy, Default)]
#[repr(C, packed(4))]
struct TextRange {
    offset: u64,
    len: u32,
}

impl TextRange {
    fn bytes(self, arena: &[u8]) -> &[u8] {
        let start = self.offset as usize;
        &arena[start..start + self.len as usize]
    }
}

// Ranking needs only these fields. Resolve article membership on demand,
// and fetch page, coordinates and original OCR only for returned rows.
struct StoredMessage<'a> {
    index: usize,
    message: &'a str,
    correct: f32,
}

trait MessageSource: Sync {
    fn message_at(&self, index: usize) -> StoredMessage<'_>;
}

#[derive(Clone, Copy)]
struct FlatRecord {
    article_id: u32,
    page: u32,
    message_offset: u64,
    message_len: u32,
    raw_offset: u64,
    raw_len: u32,
    correct: f32,
    rects: [f32; 4],
}

#[allow(dead_code)]
#[derive(Default)]
pub struct FlatMessageWriter {
    messages: Vec<FlatRecord>,
    message_bytes: Vec<u8>,
}

impl FlatRecord {
    fn read_from<R: Read>(reader: &mut R) -> io::Result<Self> {
        let mut bytes = [0; FLAT_RECORD_LEN];
        reader.read_exact(&mut bytes)?;
        let mut cursor = 0;
        let article_id = read_u32_from(&bytes, &mut cursor);
        let page = read_u32_from(&bytes, &mut cursor);
        let message_offset = read_u64_from(&bytes, &mut cursor);
        let message_len = read_u32_from(&bytes, &mut cursor);
        let raw_offset = read_u64_from(&bytes, &mut cursor);
        let raw_len = read_u32_from(&bytes, &mut cursor);
        let correct = f32::from_bits(read_u32_from(&bytes, &mut cursor));
        let rects = [
            f32::from_bits(read_u32_from(&bytes, &mut cursor)),
            f32::from_bits(read_u32_from(&bytes, &mut cursor)),
            f32::from_bits(read_u32_from(&bytes, &mut cursor)),
            f32::from_bits(read_u32_from(&bytes, &mut cursor)),
        ];
        Ok(Self {
            article_id,
            page,
            message_offset,
            message_len,
            raw_offset,
            raw_len,
            correct,
            rects,
        })
    }

    #[allow(dead_code)]
    fn write_to<W: Write>(&self, writer: &mut W) -> io::Result<()> {
        write_u32(writer, self.article_id)?;
        write_u32(writer, self.page)?;
        write_u64(writer, self.message_offset)?;
        write_u32(writer, self.message_len)?;
        write_u64(writer, self.raw_offset)?;
        write_u32(writer, self.raw_len)?;
        write_u32(writer, self.correct.to_bits())?;
        for rect in self.rects {
            write_u32(writer, rect.to_bits())?;
        }
        Ok(())
    }

    fn validate(&self, bytes_len: u64) -> io::Result<()> {
        validate_range(self.message_offset, self.message_len, bytes_len)?;
        if self.raw_len > 0 {
            validate_range(self.raw_offset, self.raw_len, bytes_len)?;
        }
        Ok(())
    }
}

#[allow(dead_code)]
impl FlatMessageWriter {
    pub fn push(&mut self, message: &Message) {
        let message_range = self.push_text(&message.message);
        #[cfg(feature = "raw")]
        let raw_range = message.raw.as_deref().map(|raw| self.push_text(raw));
        #[cfg(feature = "raw")]
        let raw = raw_range.unwrap_or_default();
        #[cfg(not(feature = "raw"))]
        let raw = TextRange::default();
        self.messages.push(FlatRecord {
            article_id: message.article_id,
            page: message.page,
            message_offset: message_range.offset,
            message_len: message_range.len,
            raw_offset: raw.offset,
            raw_len: raw.len,
            correct: message.correct,
            rects: message.rects,
        });
    }

    pub fn write_to<W: Write>(&self, writer: &mut W) -> io::Result<()> {
        writer.write_all(FLAT_MAGIC)?;
        write_u32(writer, FLAT_VERSION)?;
        write_u32(writer, self.flags())?;
        write_u64(writer, self.messages.len() as u64)?;
        write_u64(writer, self.message_bytes.len() as u64)?;
        for meta in &self.messages {
            meta.write_to(writer)?;
        }
        writer.write_all(&self.message_bytes)?;
        Ok(())
    }

    pub fn append(&mut self, other: Self) {
        let byte_base = u64::try_from(self.message_bytes.len()).expect("message arena too large");
        self.message_bytes.extend_from_slice(&other.message_bytes);
        self.messages.reserve(other.messages.len());
        for mut message in other.messages {
            message.message_offset += byte_base;
            #[cfg(feature = "raw")]
            if message.raw_len != 0 {
                message.raw_offset += byte_base;
            }
            self.messages.push(message);
        }
    }

    fn flags(&self) -> u32 {
        #[cfg(feature = "raw")]
        {
            if self.messages.iter().any(|message| message.raw_len != 0) {
                return FLAT_FLAG_RAW;
            }
        }
        0
    }

    fn push_text(&mut self, text: &str) -> TextRange {
        let offset = u64::try_from(self.message_bytes.len()).expect("message arena too large");
        let len = u32::try_from(text.len()).expect("message text too large");
        self.message_bytes.extend_from_slice(text.as_bytes());
        TextRange { offset, len }
    }
}

fn read_u32<R: Read>(reader: &mut R) -> io::Result<u32> {
    let mut bytes = [0; 4];
    reader.read_exact(&mut bytes)?;
    Ok(u32::from_le_bytes(bytes))
}

fn read_u64<R: Read>(reader: &mut R) -> io::Result<u64> {
    let mut bytes = [0; 8];
    reader.read_exact(&mut bytes)?;
    Ok(u64::from_le_bytes(bytes))
}

fn read_u32_from(bytes: &[u8], cursor: &mut usize) -> u32 {
    let value = u32::from_le_bytes(bytes[*cursor..*cursor + 4].try_into().unwrap());
    *cursor += 4;
    value
}

fn read_u64_from(bytes: &[u8], cursor: &mut usize) -> u64 {
    let value = u64::from_le_bytes(bytes[*cursor..*cursor + 8].try_into().unwrap());
    *cursor += 8;
    value
}

#[allow(dead_code)]
fn write_u32<W: Write>(writer: &mut W, value: u32) -> io::Result<()> {
    writer.write_all(&value.to_le_bytes())
}

#[allow(dead_code)]
fn write_u64<W: Write>(writer: &mut W, value: u64) -> io::Result<()> {
    writer.write_all(&value.to_le_bytes())
}

fn validate_range(offset: u64, len: u32, bytes_len: u64) -> io::Result<()> {
    let end = offset
        .checked_add(u64::from(len))
        .ok_or_else(|| invalid_data("flat message text range overflow"))?;
    if end > bytes_len {
        return Err(invalid_data("flat message text range exceeds byte block"));
    }
    Ok(())
}

fn invalid_data(message: &'static str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message)
}

#[derive(Clone, Copy)]
struct ScoredMessage {
    index: usize,
    score: f64,
    correct: f32,
}

struct TopScoredMessage(ScoredMessage);

#[derive(Default)]
struct GlobalScoreCutoff {
    score_bits: AtomicU64,
}

impl GlobalScoreCutoff {
    fn get(&self) -> f64 {
        f64::from_bits(self.score_bits.load(AtomicOrdering::Relaxed))
    }

    fn publish(&self, score: f64) {
        if !score.is_finite() || score <= 0.0 {
            return;
        }

        let mut current = self.score_bits.load(AtomicOrdering::Relaxed);
        while score > f64::from_bits(current) {
            match self.score_bits.compare_exchange_weak(
                current,
                score.to_bits(),
                AtomicOrdering::Relaxed,
                AtomicOrdering::Relaxed,
            ) {
                Ok(_) => return,
                Err(next) => current = next,
            }
        }
    }
}

impl PartialEq for TopScoredMessage {
    fn eq(&self, other: &Self) -> bool {
        self.cmp(other) == Ordering::Equal
    }
}

impl Eq for TopScoredMessage {}

impl PartialOrd for TopScoredMessage {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for TopScoredMessage {
    fn cmp(&self, other: &Self) -> Ordering {
        scored_message_order(&self.0, &other.0)
    }
}

struct TopScoredMessages {
    heap: BinaryHeap<TopScoredMessage>,
    scored: usize,
    exact_scored: usize,
    fuzzy_scored: usize,
    take: usize,
}

impl TopScoredMessages {
    fn new(take: usize) -> Self {
        Self {
            heap: BinaryHeap::with_capacity(take),
            scored: 0,
            exact_scored: 0,
            fuzzy_scored: 0,
            take,
        }
    }

    fn push_exact(&mut self, index: usize, correct: f32, score: f64) {
        self.scored += 1;
        self.exact_scored += 1;
        self.push_top(index, correct, score);
    }

    fn push_fuzzy(&mut self, index: usize, correct: f32, score: f64) {
        self.scored += 1;
        self.fuzzy_scored += 1;
        self.push_top(index, correct, score);
    }

    fn push_top(&mut self, index: usize, correct: f32, score: f64) {
        if self.take == 0 {
            return;
        }

        let message = ScoredMessage {
            index,
            score,
            correct,
        };

        if self.heap.len() < self.take {
            self.heap.push(TopScoredMessage(message));
            return;
        }

        if let Some(worst) = self.heap.peek() {
            let order = scored_message_order(&message, &worst.0);
            if order == Ordering::Less {
                *self.heap.peek_mut().unwrap() = TopScoredMessage(message);
            }
        }
    }

    fn push_scored(&mut self, message: ScoredMessage) {
        if self.take == 0 {
            return;
        }

        if self.heap.len() < self.take {
            self.heap.push(TopScoredMessage(message));
            return;
        }

        if let Some(worst) = self.heap.peek() {
            if scored_message_order(&message, &worst.0) == Ordering::Less {
                *self.heap.peek_mut().unwrap() = TopScoredMessage(message);
            }
        }
    }

    fn score_cutoff(&self) -> f64 {
        if self.heap.len() < self.take {
            return 0.0;
        }
        // This cutoff is local to one Rayon worker. It is still safe: anything
        // below this worker's current worst result cannot enter that worker's
        // top-k, and therefore cannot enter the final merged top-k.
        self.heap
            .peek()
            // The ratio scorer compares normalized scores against cutoff / 100.
            // A round trip through percent can round up, losing candidates
            // tied on score that win by OCR confidence or file order.
            .map(|message| message.0.score.next_down().max(0.0))
            .unwrap_or(0.0)
    }

    fn score_cutoff_with_global(&self, global_cutoff: &GlobalScoreCutoff) -> f64 {
        self.score_cutoff().max(global_cutoff.get())
    }

    fn publish_score_cutoff(&self, global_cutoff: &GlobalScoreCutoff) {
        global_cutoff.publish(self.score_cutoff());
    }

    fn len(&self) -> usize {
        self.heap.len()
    }

    fn merge(mut self, other: Self) -> Self {
        self.scored += other.scored;
        self.exact_scored += other.exact_scored;
        self.fuzzy_scored += other.fuzzy_scored;
        for message in other.heap {
            self.push_scored(message.0);
        }
        self
    }

    fn into_sorted_vec(self) -> Vec<ScoredMessage> {
        let mut results: Vec<_> = self.heap.into_iter().map(|message| message.0).collect();
        results.sort_by(scored_message_order);
        results
    }
}

impl MessageStore {
    fn index_run(&mut self, article: u32, run: std::ops::Range<usize>) {
        self.by_article
            .entry(article)
            .and_modify(|list| list.append(run.clone()))
            .or_insert(ArticleRows::Run(run));
    }

    #[cfg(test)]
    fn from_messages(messages: Vec<Message>) -> Self {
        let mut store = Self::default();
        store.add_test_file(&messages);
        store
    }

    #[cfg(test)]
    fn add_test_file(&mut self, messages: &[Message]) {
        let mut writer = FlatMessageWriter::default();
        for message in messages {
            writer.push(message);
        }
        let mut bytes = Vec::new();
        writer.write_to(&mut bytes).unwrap();
        self.extend_from_flat_reader(bytes.as_slice()).unwrap();
    }

    fn extend_from_flat_reader<R: Read>(&mut self, reader: R) -> io::Result<()> {
        let base = self.messages.len();
        let bytes = self.message_bytes.len();
        let overlapping = self.overlapping_offsets;
        #[cfg(feature = "raw")]
        let raw = self.raw_ranges.len();
        // Never expose partially loaded rows to the unchecked UTF-8 path.
        // Shards are appended only after all ranges in this file validate.
        if let Err(error) = self.read_file(reader) {
            if self.messages.len() > base {
                self.messages.truncate(base);
                self.by_article.retain(|_, list| {
                    match list {
                        ArticleRows::Run(run) => run.end = run.end.min(base),
                        ArticleRows::Scattered(ids) => {
                            ids.truncate(ids.partition_point(|&id| (id as usize) < base))
                        }
                    }
                    list.len() != 0
                });
            }
            self.overlapping_offsets = overlapping;
            self.message_bytes.truncate(bytes);
            #[cfg(feature = "raw")]
            self.raw_ranges.truncate(raw);
            return Err(error);
        }
        Ok(())
    }

    fn read_file<R: Read>(&mut self, reader: R) -> io::Result<()> {
        let mut reader = BufReader::with_capacity(1024 * 1024, reader);
        let mut magic = [0; 8];
        reader.read_exact(&mut magic)?;
        if &magic != FLAT_MAGIC {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "invalid fast-search flat message magic",
            ));
        }

        let version = read_u32(&mut reader)?;
        if version != FLAT_VERSION {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                format!("unsupported fast-search flat message version {version}"),
            ));
        }

        let flags = read_u32(&mut reader)?;
        if flags & !FLAT_FLAG_RAW != 0 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                format!("unsupported fast-search flat message flags {flags}"),
            ));
        }

        let message_count = read_u64(&mut reader)?;
        let message_bytes_len = read_u64(&mut reader)?;
        let message_count =
            usize::try_from(message_count).map_err(|_| invalid_data("too many messages"))?;
        let message_bytes_len = usize::try_from(message_bytes_len)
            .map_err(|_| invalid_data("message bytes too large"))?;

        let byte_base = u64::try_from(self.message_bytes.len())
            .map_err(|_| invalid_data("message arena too large"))?;
        let base = self.messages.len();
        if message_count as u64 > u64::from(MessageIndex::MAX) + 1 - base as u64 {
            return Err(invalid_data("too many message indexes"));
        }
        self.message_bytes
            .len()
            .checked_add(message_bytes_len)
            .ok_or_else(|| invalid_data("message arena too large"))?;
        self.messages.reserve(message_count);
        self.message_bytes.reserve(message_bytes_len);

        let mut previous_end = 0;
        let mut run_start = base;
        let mut article = 0;
        for _ in 0..message_count {
            let record = FlatRecord::read_from(&mut reader)?;
            record.validate(message_bytes_len as u64)?;
            self.overlapping_offsets |= record.message_offset < previous_end;
            previous_end = record.message_offset + u64::from(record.message_len);
            // Old keyboard-only corpora do not need a raw column. Backfill
            // only when an incoming file actually has original OCR bytes.
            #[cfg(feature = "raw")]
            if record.raw_len != 0 {
                if self.raw_ranges.capacity() <= self.messages.len() {
                    self.raw_ranges
                        .reserve_exact(base + message_count - self.raw_ranges.len());
                }
                self.raw_ranges
                    .resize(self.messages.len(), TextRange::default());
                self.raw_ranges.push(TextRange {
                    offset: byte_base + record.raw_offset,
                    len: record.raw_len,
                });
            }
            // Capture file-order runs as we decode the records, before the
            // per-message article IDs are replaced with page boundaries.
            if record.article_id != article {
                let index = self.messages.len();
                if run_start < index {
                    self.index_run(article, run_start..index);
                }
                run_start = index;
                article = record.article_id;
            }
            self.messages.push(&record, byte_base);
        }
        if run_start < self.messages.len() {
            self.index_run(article, run_start..self.messages.len());
        }

        let start = self.message_bytes.len();
        self.message_bytes.resize(start + message_bytes_len, 0);
        reader.read_exact(&mut self.message_bytes[start..])?;
        #[cfg(feature = "raw")]
        if let Some(ranges) = self.raw_ranges.get(base..) {
            for &range in ranges {
                std::str::from_utf8(range.bytes(&self.message_bytes))
                    .map_err(|_| invalid_data("invalid raw UTF-8"))?;
            }
        }
        let used = self.shards.iter().map(prefilter::Shard::edge_bytes).sum();
        let budget = prefilter::EDGE_BUDGET.saturating_sub(used);
        self.shards.extend(prefilter::build(
            &self.messages,
            &self.message_bytes,
            base,
            budget,
        )?);
        Ok(())
    }

    #[cfg(feature = "raw")]
    fn raw_at(&self, index: usize) -> Option<&str> {
        let range = self.raw_ranges.get(index).filter(|r| r.len != 0)?;
        std::str::from_utf8(range.bytes(&self.message_bytes)).ok()
    }

    fn result_at(&self, index: usize, score: f64) -> MessageResult {
        let (id, page) = self.messages.location(index);
        let msg = self.message_at(index);
        MessageResult {
            id,
            page,
            correct: msg.correct,
            rects: self.messages.rects(index),
            #[cfg(feature = "raw")]
            raw: response_text(self.raw_at(index), msg.message),
            score,
        }
    }
}

impl MessageSource for MessageStore {
    #[inline]
    fn message_at(&self, index: usize) -> StoredMessage<'_> {
        let (range, correct) = self.messages.key(index);
        // SAFETY: building the resident index validates each decoded range
        // as UTF-8. Subsequent loads only append bytes to the arena.
        let message = unsafe { std::str::from_utf8_unchecked(range.bytes(&self.message_bytes)) };
        StoredMessage {
            index,
            message,
            correct,
        }
    }
}

#[derive(Serialize, Debug, Clone)]
pub struct Message {
    #[serde(rename = "ArticleId")]
    pub article_id: u32,

    #[serde(rename = "Page")]
    pub page: u32,

    #[serde(rename = "Message")]
    pub message: String,

    #[cfg(feature = "raw")]
    #[serde(
        rename = "MessageRaw",
        skip_serializing_if = "Option::is_none",
        default
    )]
    pub raw: Option<String>,

    #[serde(rename = "Score")]
    pub correct: f32,

    #[serde(rename = "Rectangle")]
    pub rects: [f32; 4],
}

#[derive(Serialize, Clone)]
#[cfg_attr(not(feature = "raw"), derive(Copy))]
pub struct MessageResult {
    #[serde(rename(serialize = "Id"))]
    id: u32,

    #[serde(rename(serialize = "Page"))]
    page: u32,

    #[serde(rename(serialize = "Correctness"))]
    correct: f32,

    #[serde(rename(serialize = "MatchScore"))]
    score: f64,

    #[serde(rename(serialize = "Rect"))]
    rects: [f32; 4],

    #[cfg(feature = "raw")]
    #[serde(rename(serialize = "Raw"))]
    raw: String,
}

/// Prefer the original OCR text; old FSCM files only contain keyboard text.
#[cfg(feature = "raw")]
fn response_text(raw: Option<&str>, keyboard: &str) -> String {
    raw.filter(|text| !text.is_empty())
        .map(str::to_owned)
        .unwrap_or_else(|| HangulConverter::keyboard_to_hangul(keyboard))
}

pub fn load_messages(path: PathBuf) {
    if !path
        .extension()
        .is_some_and(|extension| extension == "fscm")
    {
        panic!(
            "unsupported message data path {}; only .fscm files are supported",
            path.display()
        );
    }

    let file = File::open(&path).unwrap();
    MESSAGES
        .write()
        .unwrap()
        .extend_from_flat_reader(file)
        .unwrap();
}

pub fn search_similar(id: Option<u32>, query: &str, take: usize) -> Vec<MessageResult> {
    let converted_query = convert_query(query);
    match id {
        Some(id) => search_with_profile(
            "similar",
            search_cache_key("similar", &format!("{id:?}"), &converted_query, take),
            query,
            &converted_query,
            format!("id={id:?}"),
            move |store| candidate_indices(id, store),
            CachedRatio::from(&converted_query),
            |_| true,
            take,
        ),
        None => search_all_with_profile(
            "similar",
            search_cache_key("similar", &format!("{id:?}"), &converted_query, take),
            query,
            &converted_query,
            format!("id={id:?}"),
            CachedRatio::from(&converted_query),
            |_| true,
            take,
        ),
    }
}

pub fn search_similar_many(ids: &[u32], query: &str, take: usize) -> Vec<MessageResult> {
    let ids = normalize_article_ids(ids);
    if ids.is_empty() {
        return vec![];
    }
    let id_key = article_ids_cache_key(&ids);
    let converted_query = convert_query(query);
    let scope = format!("ids={}", ids.len());
    search_with_profile(
        "similar-many",
        search_cache_key("similar-many", &id_key, &converted_query, take),
        query,
        &converted_query,
        scope,
        move |store| candidate_indices_many(&ids, store),
        CachedRatio::from(&converted_query),
        |_| true,
        take,
    )
}

/// Inclusive article bounds. Restrict candidates before scoring and top-k selection.
pub fn search_similar_range(min: u32, max: u32, query: &str, take: usize) -> Vec<MessageResult> {
    search_range(min, max, query, take, "similar-range", CachedRatio::from)
}

pub fn search_partial_contains_range(
    min: u32,
    max: u32,
    query: &str,
    take: usize,
) -> Vec<MessageResult> {
    search_range(
        min,
        max,
        query,
        take,
        "contains-range",
        CachedPartialRatio::from,
    )
}

fn search_range<S: SimilarityMethod>(
    min: u32,
    max: u32,
    query: &str,
    take: usize,
    label: &'static str,
    compile: impl FnOnce(&str) -> S,
) -> Vec<MessageResult> {
    if min > max {
        return vec![];
    }
    let converted = convert_query(query);
    let converted = converted.as_str();
    let query_len = converted.len();
    let scope = format!("range={min}..={max}");
    search_with_profile_inner(
        label,
        search_cache_key(label, &scope, converted, take),
        query,
        converted,
        scope,
        take,
        || {
            let start = Instant::now();
            let store = MESSAGES.read().unwrap();
            let scorer = compile(converted);
            let min_len = scorer.substring().map_or(0, str::len);
            // For broad ranges it costs more to expand millions of indices
            // than to test the article ID only on surviving candidates.
            let count: usize = store
                .by_article
                .iter()
                .filter(|(id, _)| (min..=max).contains(*id))
                .map(|(_, list)| list.len())
                .sum();
            if ((2..=64).contains(&query_len) || (min_len > 64 && !store.overlapping_offsets))
                && count > store.messages.len() / 4
            {
                let elapsed = start.elapsed();
                let (rows, mut stats) = search_all(
                    &store,
                    scorer,
                    |m| {
                        (min..=max).contains(&store.messages.location(m.index).0)
                            && m.message.len() >= min_len
                    },
                    take,
                );
                stats.candidates = count;
                (rows, stats, elapsed)
            } else {
                let indices = candidate_indices_range(min, max, &store);
                let elapsed = start.elapsed();
                let (rows, stats) = search_indices(
                    &store,
                    &indices,
                    scorer,
                    |m| m.message.len() >= min_len,
                    take,
                );
                (rows, stats, elapsed)
            }
        },
    )
}

fn candidate_indices_range(min: u32, max: u32, store: &MessageStore) -> Vec<MessageIndex> {
    // Each article list is already in file order. Sort the lists rather
    // than millions of individual indices for the usual grouped FSCM layout.
    let mut lists: Vec<_> = store
        .by_article
        .iter()
        .filter(|(id, _)| min <= **id && **id <= max)
        .map(|(_, rows)| (rows.iter().next().unwrap(), rows))
        .collect();
    lists.sort_unstable_by_key(|(first, _)| *first);
    let mut indices = Vec::with_capacity(lists.iter().map(|(_, list)| list.len()).sum());
    let mut interleaved = false;
    for (first, list) in lists {
        interleaved |= indices.last().is_some_and(|last| *last > first);
        indices.extend(list.iter());
    }
    // Multiple input files can contain the same article.
    if interleaved {
        indices.sort_unstable();
    }
    indices
}

pub fn search_partial_contains(id: Option<u32>, query: &str, take: usize) -> Vec<MessageResult> {
    let converted_query = convert_query(query);
    let converted_query_len = converted_query.len();
    match id {
        Some(id) => search_with_profile(
            "contains",
            search_cache_key("contains", &format!("{id:?}"), &converted_query, take),
            query,
            &converted_query,
            format!("id={id:?}"),
            move |store| candidate_indices(id, store),
            CachedPartialRatio::from(&converted_query),
            move |message| converted_query_len <= message.message.len(),
            take,
        ),
        None => search_all_with_profile(
            "contains",
            search_cache_key("contains", &format!("{id:?}"), &converted_query, take),
            query,
            &converted_query,
            format!("id={id:?}"),
            CachedPartialRatio::from(&converted_query),
            move |message| converted_query_len <= message.message.len(),
            take,
        ),
    }
}

pub fn search_partial_contains_many(ids: &[u32], query: &str, take: usize) -> Vec<MessageResult> {
    let ids = normalize_article_ids(ids);
    if ids.is_empty() {
        return vec![];
    }
    let id_key = article_ids_cache_key(&ids);
    let converted_query = convert_query(query);
    let converted_query_len = converted_query.len();
    let scope = format!("ids={}", ids.len());
    search_with_profile(
        "contains-many",
        search_cache_key("contains-many", &id_key, &converted_query, take),
        query,
        &converted_query,
        scope,
        move |store| candidate_indices_many(&ids, store),
        CachedPartialRatio::from(&converted_query),
        move |message| converted_query_len <= message.message.len(),
        take,
    )
}

pub fn convert_query(query: &str) -> String {
    let mut query = HangulConverter::total_disassembly(query);
    query.retain(|c| !c.is_whitespace());
    query
}

fn normalize_article_ids(ids: &[u32]) -> Vec<u32> {
    ids.iter().copied().unique().sorted().collect()
}

fn article_ids_cache_key(ids: &[u32]) -> String {
    ids.iter().join(",")
}

fn search_cache_key(operation: &str, scope: &str, converted_query: &str, take: usize) -> String {
    format!("{operation}-{scope}-{converted_query}-take={take}")
}

fn candidate_indices(id: u32, store: &MessageStore) -> Vec<MessageIndex> {
    store
        .by_article
        .get(&id)
        .into_iter()
        .flat_map(ArticleRows::iter)
        .collect()
}

fn candidate_indices_many(ids: &[u32], store: &MessageStore) -> Vec<MessageIndex> {
    ids.iter()
        .filter_map(|id| store.by_article.get(id))
        .flat_map(ArticleRows::iter)
        .collect()
}

fn search_with_profile(
    label: &'static str,
    cache_key: String,
    raw_query: &str,
    converted_query: &str,
    scope: String,
    candidates: impl FnOnce(&MessageStore) -> Vec<MessageIndex>,
    scorer: impl SimilarityMethod,
    filter: impl for<'m> Fn(&StoredMessage<'m>) -> bool + Sync + Send,
    take: usize,
) -> Vec<MessageResult> {
    search_with_profile_inner(
        label,
        cache_key,
        raw_query,
        converted_query,
        scope,
        take,
        move || {
            let candidate_start = Instant::now();
            let store = MESSAGES.read().unwrap();
            let candidates = candidates(&store);
            let candidate_elapsed = candidate_start.elapsed();
            let (results, stats) = search_indices(&store, &candidates, scorer, filter, take);
            (results, stats, candidate_elapsed)
        },
    )
}

fn search_all_with_profile(
    label: &'static str,
    cache_key: String,
    raw_query: &str,
    converted_query: &str,
    scope: String,
    scorer: impl SimilarityMethod,
    filter: impl for<'m> Fn(&StoredMessage<'m>) -> bool + Sync + Send,
    take: usize,
) -> Vec<MessageResult> {
    search_with_profile_inner(
        label,
        cache_key,
        raw_query,
        converted_query,
        scope,
        take,
        move || {
            let candidate_start = Instant::now();
            let store = MESSAGES.read().unwrap();
            let candidate_elapsed = candidate_start.elapsed();
            let (results, stats) = search_all(&store, scorer, filter, take);
            (results, stats, candidate_elapsed)
        },
    )
}

fn search_with_profile_inner(
    label: &'static str,
    cache_key: String,
    raw_query: &str,
    converted_query: &str,
    scope: String,
    take: usize,
    search_miss: impl FnOnce() -> (Vec<MessageResult>, SearchStats, Duration),
) -> Vec<MessageResult> {
    let profile_enabled = search_profile_enabled();
    let raw_query = raw_query.to_string();
    let converted_query = converted_query.to_string();
    let total_start = Instant::now();
    let miss_scope = scope.clone();
    let miss_raw_query = raw_query.clone();
    let miss_converted_query = converted_query.clone();

    let (results, cache_status) = with_cache_status(cache_key, move || {
        let (results, stats, candidate_elapsed) = search_miss();
        if profile_enabled {
            log_search_profile(
                label,
                "miss",
                &miss_scope,
                &miss_raw_query,
                &miss_converted_query,
                take,
                candidate_elapsed,
                Some(&stats),
                total_start.elapsed(),
            );
        }
        results
    });

    if profile_enabled && cache_status == CacheStatus::Hit {
        log_search_profile(
            label,
            "hit",
            &scope,
            &raw_query,
            &converted_query,
            take,
            Duration::default(),
            None,
            total_start.elapsed(),
        );
    }

    results
}

fn search_all(
    store: &MessageStore,
    scorer: impl SimilarityMethod,
    filter: impl for<'m> Fn(&StoredMessage<'m>) -> bool + Sync + Send,
    take: usize,
) -> (Vec<MessageResult>, SearchStats) {
    search(None, store, scorer, filter, take)
}

fn search_indices(
    store: &MessageStore,
    candidates: &[MessageIndex],
    scorer: impl SimilarityMethod,
    filter: impl for<'m> Fn(&StoredMessage<'m>) -> bool + Sync + Send,
    take: usize,
) -> (Vec<MessageResult>, SearchStats) {
    search(Some(candidates), store, scorer, filter, take)
}

fn search(
    subset: Option<&[MessageIndex]>,
    store: &MessageStore,
    scorer: impl SimilarityMethod,
    filter: impl for<'m> Fn(&StoredMessage<'m>) -> bool + Sync + Send,
    take: usize,
) -> (Vec<MessageResult>, SearchStats) {
    let make_iter = || match subset {
        Some(indices) => rayon::iter::Either::Left(indices.par_iter().copied()),
        None => rayon::iter::Either::Right(
            (0..store.messages.len())
                .into_par_iter()
                .map(|i| i as MessageIndex),
        ),
    };
    let score_start = Instant::now();
    let indexed =
        |q: &&str| subset.is_none() && (2..=64).contains(&q.len()) && !store.shards.is_empty();
    let top_results = if take == 0 {
        TopScoredMessages::new(0)
    } else if scorer.exact_matches_dominate_fuzzy() {
        let substring = scorer.substring();
        let query = substring.filter(indexed);
        let exact_results = match substring {
            Some(q) if query.is_some() => {
                prefilter::collect(store, q, &scorer, &filter, take, prefilter::Mode::Exact)
            }
            Some(query) if subset.is_none() && !store.overlapping_offsets && query.len() >= 4 => {
                collect_arena_matches(store, query, &filter, take)
            }
            _ => collect_exact_results(store, make_iter(), &scorer, &filter, take),
        };
        if exact_results.len() >= take {
            exact_results
        } else {
            let remaining = take - exact_results.len();
            let fuzzy = match query {
                Some(q) => prefilter::collect(
                    store,
                    q,
                    &scorer,
                    &filter,
                    remaining,
                    prefilter::Mode::Partial,
                ),
                None => {
                    collect_fuzzy_results(store, make_iter(), &scorer, &filter, remaining, true)
                }
            };
            exact_results.merge(fuzzy)
        }
    } else if let Some(query) = scorer.full_query().filter(indexed) {
        prefilter::collect(store, query, &scorer, &filter, take, prefilter::Mode::Full)
    } else {
        collect_fuzzy_results(store, make_iter(), &scorer, &filter, take, false)
    };
    let score_elapsed = score_start.elapsed();
    let scored_len = top_results.scored;
    let exact_scored = top_results.exact_scored;
    let fuzzy_scored = top_results.fuzzy_scored;

    let sort_start = Instant::now();
    let results = top_results.into_sorted_vec();
    let sort_elapsed = sort_start.elapsed();

    let take_start = Instant::now();
    let results = results
        .into_iter()
        .take(take)
        .map(|scored| store.result_at(scored.index, scored.score))
        .collect();
    let take_elapsed = take_start.elapsed();

    (
        results,
        SearchStats {
            candidates: subset.map_or(store.messages.len(), <[_]>::len),
            scored: scored_len,
            exact_scored,
            fuzzy_scored,
            score_elapsed,
            sort_elapsed,
            take_elapsed,
        },
    )
}

// Search many messages per substring scan. Each block starts and ends on a
// message boundary. Raw OCR bytes and cross-message matches must not count.
fn collect_arena_matches(
    store: &MessageStore,
    query: &str,
    filter: impl for<'m> Fn(&StoredMessage<'m>) -> bool + Sync,
    take: usize,
) -> TopScoredMessages {
    const BLOCK: usize = 2048;
    let finder = memchr::memmem::Finder::new(query);
    (0..store.messages.len().div_ceil(BLOCK))
        .into_par_iter()
        .fold(
            || TopScoredMessages::new(take),
            |mut hits, block| {
                let first = block * BLOCK;
                let stop = (first + BLOCK).min(store.messages.len());
                let last = store.messages.key(stop - 1).0;
                let end = last.offset as usize + last.len as usize;
                let mut pos = store.messages.key(first).0.offset as usize;
                while let Some(delta) = finder.find(&store.message_bytes[pos..end]) {
                    let start = pos + delta;
                    let index = store.messages.record_at_offset(first..stop, start);
                    let (range, correct) = store.messages.key(index);
                    if start + query.len() <= range.offset as usize + range.len as usize
                        && filter(&store.message_at(index))
                    {
                        hits.push_exact(index, correct, 100.0);
                    }
                    // A rejected hit may overlap the start of the next record.
                    if index + 1 == stop {
                        break;
                    }
                    pos = store.messages.key(index + 1).0.offset as usize;
                }
                hits
            },
        )
        .reduce(|| TopScoredMessages::new(take), TopScoredMessages::merge)
}

fn collect_exact_results<S, F, I>(
    store: &impl MessageSource,
    candidates: I,
    scorer: &S,
    filter: &F,
    take: usize,
) -> TopScoredMessages
where
    S: SimilarityMethod,
    F: for<'m> Fn(&StoredMessage<'m>) -> bool + Sync + Send,
    I: ParallelIterator<Item = MessageIndex>,
{
    candidates
        .fold(
            || TopScoredMessages::new(take),
            |mut top_results, index| {
                let index = index as usize;
                let message = store.message_at(index);
                if filter(&message) {
                    if let Some(score) = scorer.exact_similarity(message.message) {
                        top_results.push_exact(index, message.correct, score);
                    }
                }
                top_results
            },
        )
        .reduce(
            || TopScoredMessages::new(take),
            |left, right| left.merge(right),
        )
}

fn collect_fuzzy_results<S, F, I>(
    store: &MessageStore,
    candidates: I,
    scorer: &S,
    filter: &F,
    take: usize,
    skip_exact: bool,
) -> TopScoredMessages
where
    S: SimilarityMethod,
    F: for<'m> Fn(&StoredMessage<'m>) -> bool + Sync + Send,
    I: ParallelIterator<Item = MessageIndex>,
{
    collect_fuzzy_results_with_cutoff(store, candidates, scorer, filter, take, skip_exact, 0.0)
}

fn collect_fuzzy_results_with_cutoff<S, F, I>(
    store: &impl MessageSource,
    candidates: I,
    scorer: &S,
    filter: &F,
    take: usize,
    skip_exact: bool,
    initial_cutoff: f64,
) -> TopScoredMessages
where
    S: SimilarityMethod,
    F: for<'m> Fn(&StoredMessage<'m>) -> bool + Sync + Send,
    I: ParallelIterator<Item = MessageIndex>,
{
    let global_cutoff = GlobalScoreCutoff::default();
    global_cutoff.publish(initial_cutoff);

    // Rayon splits the slice into worker-local chunks. Each fold builds a
    // local top-k heap, then reduce merges those local heaps into the final
    // top-k. Once any worker fills a local top-k, its worst score becomes a
    // safe global cutoff because at least `take` results already score that
    // high or higher.
    candidates
        .fold(
            || TopScoredMessages::new(take),
            |mut top_results, index| {
                let index = index as usize;
                let message = store.message_at(index);
                if filter(&message) {
                    let exact_score = scorer.exact_similarity(message.message);
                    if skip_exact && exact_score.is_some() {
                        return top_results;
                    }

                    if let Some(score) = exact_score {
                        top_results.push_exact(index, message.correct, score);
                        top_results.publish_score_cutoff(&global_cutoff);
                    } else {
                        let score = scorer.similarity(
                            message.message,
                            top_results.score_cutoff_with_global(&global_cutoff),
                        );
                        top_results.push_fuzzy(index, message.correct, score);
                        top_results.publish_score_cutoff(&global_cutoff);
                    }
                }
                top_results
            },
        )
        .reduce(
            || TopScoredMessages::new(take),
            |left, right| left.merge(right),
        )
}

#[cfg(test)]
fn retain_top_results(results: &mut Vec<ScoredMessage>, take: usize) {
    if take == 0 {
        results.clear();
        return;
    }
    if results.len() > take {
        results.select_nth_unstable_by(take, scored_message_order);
        results.truncate(take);
    }
    results.sort_by(scored_message_order);
}

fn scored_message_order(amsg: &ScoredMessage, bmsg: &ScoredMessage) -> Ordering {
    // Resolve ties independently of parallel partitioning and merge order.
    score_correct_order(amsg.score, amsg.correct, bmsg.score, bmsg.correct)
        .then_with(|| amsg.index.cmp(&bmsg.index))
}

fn score_correct_order(ascore: f64, acorrect: f32, bscore: f64, bcorrect: f32) -> Ordering {
    let ord = ascore.partial_cmp(&bscore).unwrap();
    match ord {
        Ordering::Greater | Ordering::Less => ord.reverse(),
        Ordering::Equal => acorrect.partial_cmp(&bcorrect).unwrap().reverse(),
    }
}

#[cfg(test)]
fn collect_top_results(results: Vec<ScoredMessage>, take: usize) -> Vec<ScoredMessage> {
    let mut top_results = TopScoredMessages::new(take);
    for result in results {
        top_results.push_scored(result);
    }
    top_results.into_sorted_vec()
}

fn search_profile_enabled() -> bool {
    env::var("FSCM_PROFILE")
        .map(|value| value != "0" && !value.eq_ignore_ascii_case("false"))
        .unwrap_or(false)
}

fn log_search_profile(
    label: &str,
    cache: &str,
    scope: &str,
    raw_query: &str,
    converted_query: &str,
    take: usize,
    candidate_elapsed: Duration,
    stats: Option<&SearchStats>,
    total_elapsed: Duration,
) {
    let converted_len = converted_query.len();
    match stats {
        Some(stats) => println!(
            "[fscm-profile] op={label} cache={cache} {scope} query={raw_query:?} converted_len={converted_len} take={take} candidates={} scored={} exact={} fuzzy={} candidate_ms={:.3} score_ms={:.3} sort_ms={:.3} take_ms={:.3} total_ms={:.3}",
            stats.candidates,
            stats.scored,
            stats.exact_scored,
            stats.fuzzy_scored,
            millis(candidate_elapsed),
            millis(stats.score_elapsed),
            millis(stats.sort_elapsed),
            millis(stats.take_elapsed),
            millis(total_elapsed),
        ),
        None => println!(
            "[fscm-profile] op={label} cache={cache} {scope} query={raw_query:?} converted_len={converted_len} take={take} total_ms={:.3}",
            millis(total_elapsed),
        ),
    }
}

fn millis(duration: Duration) -> f64 {
    duration.as_secs_f64() * 1000.0
}

pub fn search_article(id: u32) -> Vec<MessageResult> {
    let store = MESSAGES.read().unwrap();
    store
        .by_article
        .get(&id)
        .into_iter()
        .flat_map(ArticleRows::iter)
        .map(|index| store.result_at(index as usize, 0.0))
        .collect()
}

pub fn article_lists() -> Vec<u32> {
    MESSAGES
        .read()
        .unwrap()
        .by_article
        .keys()
        .copied()
        .sorted()
        .collect()
}

#[cfg(test)]
fn article_candidate_count(id: u32) -> usize {
    MESSAGES
        .read()
        .unwrap()
        .by_article
        .get(&id)
        .map_or(0, ArticleRows::len)
}

#[cfg(test)]
mod tests {
    use std::io::Cursor;
    use std::sync::Mutex;

    use super::*;

    static TEST_LOCK: LazyLock<Mutex<()>> = LazyLock::new(|| Mutex::new(()));

    #[test]
    #[cfg(feature = "raw")]
    fn raw_response_preserves_original_or_restores_keyboard_text() {
        assert_eq!(
            response_text(Some("안녕 하세요! English"), "ignored"),
            "안녕 하세요! English"
        );
        assert_eq!(response_text(None, "dkssudgktpdy!"), "안녕하세요!");
        assert_eq!(response_text(Some(""), "dkssud!"), "안녕!");
    }

    fn test_message(article_id: u32, message: &str) -> Message {
        Message {
            article_id,
            page: 1,
            message: message.to_string(),
            #[cfg(feature = "raw")]
            raw: None,
            correct: 1.0,
            rects: [0.0, 0.0, 1.0, 1.0],
        }
    }

    fn test_scored_message(index: usize, correct: f32, score: f64) -> ScoredMessage {
        ScoredMessage {
            index,
            correct,
            score,
        }
    }

    fn reset_messages(messages: Vec<Message>) {
        *MESSAGES.write().unwrap() = MessageStore::from_messages(messages);
    }

    // Uses the original records as the oracle, without a second resident copy.
    #[test]
    #[ignore = "set FSCM_VERIFY_PATH to a local FSCM file"]
    fn verify_resident_metadata() {
        let path = std::env::var_os("FSCM_VERIFY_PATH").unwrap();
        let mut store = MessageStore::default();
        store
            .extend_from_flat_reader(File::open(&path).unwrap())
            .unwrap();
        let mut input = BufReader::with_capacity(1024 * 1024, File::open(&path).unwrap());
        let mut header = [0; 32];
        input.read_exact(&mut header).unwrap();
        let count = u64::from_le_bytes(header[16..24].try_into().unwrap()) as usize;
        assert_eq!(store.messages.len(), count);
        for i in 0..count {
            let r = FlatRecord::read_from(&mut input).unwrap();
            let (range, correct) = store.messages.key(i);
            assert_eq!(
                store.messages.location(i),
                (r.article_id, r.page),
                "row {i}"
            );
            assert_eq!(
                ({ range.offset }, range.len),
                (r.message_offset, r.message_len),
                "row {i}"
            );
            assert_eq!(correct.to_bits(), r.correct.to_bits(), "row {i}");
            assert_eq!(
                store.messages.rects(i).map(f32::to_bits),
                r.rects.map(f32::to_bits),
                "row {i}"
            );
            #[cfg(feature = "raw")]
            {
                let range = store.raw_ranges.get(i).copied().unwrap_or_default();
                assert_eq!(range.len, r.raw_len, "row {i}");
                if r.raw_len != 0 {
                    assert_eq!({ range.offset }, r.raw_offset, "row {i}");
                }
            }
        }
        let mut indexed = 0;
        for (&id, rows) in &store.by_article {
            let mut previous = None;
            for i in rows.iter() {
                assert!(previous.is_none_or(|prev| prev < i));
                assert_eq!(store.messages.location(i as usize).0, id);
                previous = Some(i);
                indexed += 1;
            }
        }
        assert_eq!(indexed, count);
        println!(
            "Verified {count} messages across {} articles",
            store.by_article.len()
        );
    }

    #[test]
    fn article_results_keep_original_fields_across_runs() {
        let _guard = TEST_LOCK.lock().unwrap();
        let mut last = test_message(42, "last");
        last.page = 70_000;
        last.correct = 0.1234567;
        last.rects = [2.5, -1.0, 40.0, 68.0];
        #[cfg(feature = "raw")]
        {
            last.raw = Some("원문 그대로".into());
        }
        reset_messages(vec![
            test_message(42, "first"),
            test_message(21, "gap"),
            last.clone(),
        ]);
        let hits = search_article(42);
        assert_eq!(hits.len(), 2);
        assert_eq!((hits[0].page, hits[1].page), (1, last.page));
        assert_eq!(hits[1].id, 42);
        assert_eq!(hits[1].correct.to_bits(), last.correct.to_bits());
        assert_eq!(hits[1].rects, last.rects);
        assert_eq!(hits[1].score, 0.0);
        #[cfg(feature = "raw")]
        assert_eq!(hits[1].raw, "원문 그대로");
    }

    #[test]
    fn invalid_append_keeps_previous_pages_and_article_runs() {
        let mut store =
            MessageStore::from_messages(vec![test_message(1, "first"), test_message(1, "second")]);
        let mut writer = FlatMessageWriter::default();
        let mut other = test_message(2, "invalid");
        other.correct = 0.123456;
        other.rects[1] = 3.5;
        writer.push(&test_message(1, "extra"));
        writer.push(&other);
        writer.push(&test_message(1, "bad"));
        let mut bytes = Vec::new();
        writer.write_to(&mut bytes).unwrap();
        *bytes.last_mut().unwrap() = 0xff;
        for file in [&bytes[..bytes.len() - 1], &bytes[..]] {
            assert!(store.extend_from_flat_reader(file).is_err());
            assert_eq!(candidate_indices(1, &store), vec![0, 1]);
            assert!(!store.by_article.contains_key(&2));
            assert_eq!(store.message_bytes, b"firstsecond");
        }
        store.add_test_file(&[other]);
        let result = store.result_at(2, 33.0);
        assert_eq!(
            (result.id, result.page, result.correct, result.rects[1]),
            (2, 1, 0.123456, 3.5)
        );
        assert_eq!(store.message_at(2).message, "invalid");
    }

    #[test]
    fn wide_records_work_in_both_index_and_arena_search() {
        let long = "ab".repeat(32769);
        let mut first = test_message(10, &long);
        first.correct = 0.12345678;
        first.rects = [0.5, -1.0, 65536.0, 42.125];
        first.page = u32::MAX;
        let mut second = test_message(20, &long);
        second.correct = 0.12345677;
        let store = MessageStore::from_messages(vec![second, first.clone()]);
        for query in ["abab", &long[..66]] {
            let (got, _) = search_all(&store, CachedPartialRatio::from(query), |_| true, 1);
            let row = &got[0];
            assert_eq!(
                (row.id, row.page, row.correct, row.rects),
                (10, u32::MAX, first.correct, first.rects)
            );
        }
    }

    #[test]
    fn message_store_packs_messages_into_contiguous_bytes() {
        let store = MessageStore::from_messages(vec![
            test_message(10, "first"),
            test_message(20, "second"),
        ]);

        assert_eq!(store.message_bytes, b"firstsecond");
        assert_eq!(store.message_at(0).message, "first");
        assert_eq!(store.message_at(1).message, "second");
    }

    #[test]
    fn cutoff_keeps_confidence_ties_after_percent_round_trip() {
        let scorer = CachedRatio::from("abcdefghi");
        let score = scorer.similarity("abcdefgxx", 0.0);
        let mut top = TopScoredMessages::new(1);
        top.push_fuzzy(0, 0.8, score);
        top.push_fuzzy(1, 0.9, scorer.similarity("abcdefgyy", top.score_cutoff()));
        assert_eq!(top.into_sorted_vec()[0].index, 1);
    }

    #[test]
    fn indexed_search_matches_unpruned_scores_and_order() {
        let mut seed = 17u32;
        let mut word = |len: usize| -> String {
            (0..len)
                .map(|_| {
                    seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
                    b"aaAbbc12xz"[(seed >> 16) as usize % 10] as char
                })
                .collect()
        };
        let mut store = MessageStore::default();
        for file in 0..2 {
            let messages: Vec<_> = (0..1071)
                .map(|i| {
                    let mut m = test_message(i % 19, &word((i % 79) as usize));
                    m.page = file * 1071 + i;
                    m.correct = [0.2, 0.5, 1.0, 1.1][i as usize % 4];
                    m
                })
                .collect();
            store.add_test_file(&messages);
        }
        for n in [2, 3, 5, 9, 13, 16, 24, 31, 47, 63, 64, 65] {
            let q = word(n);
            for take in [0, 1, 27, 2500] {
                for partial in [true, false] {
                    let filter = |m: &StoredMessage<'_>| {
                        store.messages.location(m.index).0 % 3 != 1
                            && (!partial || m.message.len() >= n)
                    };
                    let ratio = CachedRatio::from(&q);
                    let contains = CachedPartialRatio::from(&q);
                    let scorer: &dyn SimilarityMethod = if partial { &contains } else { &ratio };
                    let mut expected = Vec::new();
                    for index in 0..store.messages.len() {
                        let m = store.message_at(index);
                        if filter(&m) {
                            expected.push(test_scored_message(
                                index,
                                m.correct,
                                scorer.similarity(m.message, 0.0),
                            ));
                        }
                    }
                    expected.sort_by(scored_message_order);
                    expected.truncate(take);
                    let (got, _) = if partial {
                        search_all(&store, contains, filter, take)
                    } else {
                        search_all(&store, ratio, filter, take)
                    };
                    assert_eq!(got.len(), expected.len(), "{n} {take} {partial}");
                    for (row, hit) in got.iter().zip(expected) {
                        assert_eq!(
                            (row.page, row.score),
                            (hit.index as u32, hit.score),
                            "{n} {take} {partial}"
                        );
                    }
                }
            }
        }
    }

    #[test]
    fn shard_tail_and_disjoint_article_runs_keep_file_order() {
        let mut messages = vec![test_message(1, "xx"); 65539];
        for i in [0, 63, 64, 65535, 65536, 65538] {
            messages[i] = test_message(2, "ab");
            messages[i].page = i as u32;
        }
        let mut store = MessageStore::from_messages(messages);
        store.add_test_file(&[
            test_message(2, "ab"),
            test_message(1, "xx"),
            test_message(2, "ab"),
        ]);
        assert_eq!(
            candidate_indices(2, &store),
            vec![0, 63, 64, 65535, 65536, 65538, 65539, 65541]
        );
        let (got, _) = search_all(
            &store,
            CachedPartialRatio::from("ab"),
            |m| store.messages.location(m.index).0 == 2,
            5,
        );
        assert_eq!(
            got.iter().map(|m| m.page).collect_vec(),
            vec![0, 63, 64, 65535, 65536]
        );
    }

    #[cfg(feature = "raw")]
    #[test]
    fn mixed_files_keep_optional_ocr_aligned() {
        let plain = test_message(1, "abc");
        let mut raw = plain.clone();
        raw.raw = Some("원문".into());
        let mut store = MessageStore::from_messages(vec![plain.clone()]);
        assert!(store.raw_ranges.is_empty());
        store.add_test_file(&[plain.clone(), raw.clone(), plain.clone()]);
        store.add_test_file(&[plain, raw]);
        for i in 0..6 {
            assert_eq!(store.raw_at(i), matches!(i, 2 | 5).then_some("원문"));
        }
    }

    #[test]
    fn indexed_search_matches_scoped_scan_including_underfilled_pass() {
        let query = "abcdefghijklm";

        let mut writer = FlatMessageWriter::default();
        for i in 0..4101 {
            let text = match i {
                0 => query,
                1 => "abcdefghijkxx",
                2 => "xycdefghijklm",
                4095 => "abcdfghijklmz",
                4096 => "xxabcdefghijkymzz",
                4100 => "xabcdefghijklm",
                _ => "vvvvvvvvvvvvvvvv",
            };
            writer.push(&test_message(i, text));
        }
        let mut file = Vec::new();
        writer.write_to(&mut file).unwrap();
        let mut store = MessageStore::default();
        store.extend_from_flat_reader(Cursor::new(file)).unwrap();
        let all: Vec<_> = (0..4101).collect();
        for take in [3, 6, 15] {
            let a = search_all(&store, CachedPartialRatio::from(query), |_| true, take);
            let b = search_indices(
                &store,
                &all,
                CachedPartialRatio::from(query),
                |_| true,
                take,
            );
            assert_eq!(a.0.len(), take);
            assert!(a
                .0
                .iter()
                .zip(&b.0)
                .all(|(x, y)| x.id == y.id && x.score == y.score));
            if take == 15 {
                assert_eq!(a.1.fuzzy_scored, b.1.fuzzy_scored);
            } else {
                assert!(a.1.fuzzy_scored < b.1.fuzzy_scored);
            }
        }
    }

    #[test]
    fn arena_search_matches_record_scan_across_boundaries_and_ties() {
        let mut messages = vec![test_message(1, ""); 2047];
        messages.extend([
            test_message(1, "aa"),
            test_message(1, "aa"),
            test_message(2, "aaaaaa"),
            test_message(1, "aa"),
            test_message(1, "aaaa"),
            test_message(1, "aaaa"),
            test_message(1, "aa"),
        ]);
        #[cfg(feature = "raw")]
        {
            messages[0].raw = Some("aaaa".into());
        }
        let store = MessageStore::from_messages(messages);
        let scorer = CachedPartialRatio::from("aaaa");
        let filter = |m: &StoredMessage<'_>| store.messages.location(m.index).0 == 1;
        for take in [1, 10] {
            let fast = collect_arena_matches(&store, "aaaa", filter, take);
            let reference = collect_exact_results(
                &store,
                (0..store.messages.len() as u32).into_par_iter(),
                &scorer,
                &filter,
                take,
            );
            assert_eq!(fast.exact_scored, 2);
            let indices = |hits: TopScoredMessages| {
                hits.into_sorted_vec()
                    .into_iter()
                    .map(|m| m.index)
                    .collect_vec()
            };
            assert_eq!(indices(fast), indices(reference));
        }
    }

    #[test]
    fn overlapping_records_use_the_individual_scan() {
        let mut writer = FlatMessageWriter::default();
        writer.push(&test_message(10, "abcd"));
        writer.push(&test_message(20, "efgh"));
        let mut bytes = Vec::new();
        writer.write_to(&mut bytes).unwrap();
        // Alias the second record's text to the first in an otherwise valid file.
        let offset = 32 + FLAT_RECORD_LEN + 8;
        bytes[offset..offset + 8].copy_from_slice(&0u64.to_le_bytes());
        let mut store = MessageStore::default();
        store.extend_from_flat_reader(Cursor::new(bytes)).unwrap();
        assert!(store.overlapping_offsets);
        let (rows, stats) = search_all(&store, CachedPartialRatio::from("abcd"), |_| true, 2);
        assert_eq!(stats.exact_scored, 2);
        assert_eq!((rows[0].id, rows[1].id), (10, 20));
    }

    #[test]
    fn range_keeps_file_order_for_grouped_and_interleaved_articles() {
        for ids in [[30, 30, 10, 20, 20], [30, 20, 10, 30, 20]] {
            let store = MessageStore::from_messages(
                ids.into_iter().map(|id| test_message(id, "a")).collect(),
            );
            assert_eq!(candidate_indices_range(20, 30, &store), vec![0, 1, 3, 4]);
        }
    }

    #[test]
    fn flat_message_file_roundtrips_into_message_store() {
        let messages = vec![
            test_message(10, "first"),
            test_message(10, "second"),
            test_message(20, "third"),
        ];
        let mut writer = FlatMessageWriter::default();
        for message in &messages {
            writer.push(message);
        }

        let mut bytes = Vec::new();
        writer.write_to(&mut bytes).unwrap();

        let mut store = MessageStore::default();
        store
            .extend_from_flat_reader(Cursor::new(bytes))
            .expect("flat message file should load");

        assert_eq!(store.message_at(0).message, "first");
        assert_eq!(store.message_at(1).message, "second");
        assert_eq!(store.message_at(2).message, "third");
        assert_eq!(candidate_indices(10, &store), vec![0, 1]);
        assert_eq!(candidate_indices(20, &store), vec![2]);
    }

    #[test]
    fn flat_message_writer_append_rebases_text_offsets() {
        let mut left = FlatMessageWriter::default();
        left.push(&test_message(10, "first"));
        let mut right = FlatMessageWriter::default();
        right.push(&test_message(20, "second"));

        left.append(right);

        let mut bytes = Vec::new();
        left.write_to(&mut bytes).unwrap();

        let mut store = MessageStore::default();
        store
            .extend_from_flat_reader(Cursor::new(bytes))
            .expect("merged flat writer should load");

        assert_eq!(store.message_at(0).message, "first");
        assert_eq!(store.message_at(1).message, "second");
        assert_eq!(candidate_indices(10, &store), vec![0]);
        assert_eq!(candidate_indices(20, &store), vec![1]);
    }

    #[test]
    fn article_candidate_count_uses_article_scope() {
        let _guard = TEST_LOCK.lock().unwrap();
        reset_messages(vec![
            test_message(10, "first"),
            test_message(10, "second"),
            test_message(20, "third"),
        ]);

        assert_eq!(article_candidate_count(10), 2);
        assert_eq!(article_candidate_count(20), 1);
        assert_eq!(article_candidate_count(30), 0);
    }

    #[test]
    fn partial_contains_many_filters_to_requested_articles() {
        let _guard = TEST_LOCK.lock().unwrap();
        reset_messages(vec![
            test_message(10, "multiarticleunique"),
            test_message(20, "multiarticleunique"),
            test_message(30, "multiarticleunique"),
        ]);

        let results = search_partial_contains_many(&[10, 20], "multiarticleunique", 10);
        let article_ids: Vec<_> = results.iter().map(|result| result.id).sorted().collect();

        assert_eq!(article_ids, vec![10, 20]);
    }

    #[test]
    fn many_scope_filters_before_top_k_and_keeps_empty_scope_empty() {
        let _guard = TEST_LOCK.lock().unwrap();
        reset_messages(vec![
            test_message(10, "scopeddialogunique"),
            test_message(20, "scopeddialogunique"),
            test_message(30, "scopeddialogunique"),
        ]);
        for search in [search_similar_many, search_partial_contains_many] {
            assert!(search(&[], "scopeddialogunique", 1).is_empty());
            assert!(search(&[999], "scopeddialogunique", 1).is_empty());
            let result = search(&[30, 30], "scopeddialogunique", 1);
            assert_eq!(result.len(), 1);
            assert_eq!(result[0].id, 30);
            assert_eq!(search(&[20], "scopeddialogunique", 1)[0].id, 20);
        }
    }

    #[test]
    fn range_filters_before_top_k_and_separates_cached_bounds() {
        let _guard = TEST_LOCK.lock().unwrap();
        reset_messages(vec![
            test_message(10, "rangefilterunique"),
            test_message(20, "rangefilterunique"),
            test_message(30, "rangefilterunique"),
        ]);
        for search in [search_similar_range, search_partial_contains_range] {
            assert_eq!(search(20, 20, "rangefilterunique", 1)[0].id, 20);
            assert_eq!(search(30, u32::MAX, "rangefilterunique", 1)[0].id, 30);
            assert_eq!(search(0, 10, "rangefilterunique", 1)[0].id, 10);
            assert_eq!(search(10, 30, "rangefilterunique", 3).len(), 3);
            assert_eq!(search(10, 30, "rangefilterunique", 1).len(), 1);
            assert!(search(21, 29, "rangefilterunique", 10).is_empty());
            assert!(search(30, 20, "rangefilterunique", 10).is_empty());
        }
    }

    #[test]
    fn search_cache_distinguishes_take_for_all_search_variants() {
        let _guard = TEST_LOCK.lock().unwrap();
        reset_messages(vec![
            test_message(10, "similarcachetakealpha"),
            test_message(20, "similarcachetakebeta"),
            test_message(10, "containscachetakealpha"),
            test_message(20, "containscachetakebeta"),
            test_message(10, "similarcachetakemanyalpha"),
            test_message(20, "similarcachetakemanybeta"),
            test_message(10, "containscachetakemanyalpha"),
            test_message(20, "containscachetakemanybeta"),
        ]);

        assert_eq!(search_similar(None, "similarcachetake", 1).len(), 1);
        assert_eq!(search_similar(None, "similarcachetake", 2).len(), 2);

        assert_eq!(
            search_partial_contains(None, "containscachetake", 1).len(),
            1
        );
        assert_eq!(
            search_partial_contains(None, "containscachetake", 2).len(),
            2
        );

        assert_eq!(
            search_similar_many(&[10, 20], "similarcachetakemany", 1).len(),
            1
        );
        assert_eq!(
            search_similar_many(&[10, 20], "similarcachetakemany", 2).len(),
            2
        );

        assert_eq!(
            search_partial_contains_many(&[10, 20], "containscachetakemany", 1).len(),
            1
        );
        assert_eq!(
            search_partial_contains_many(&[10, 20], "containscachetakemany", 2).len(),
            2
        );
    }

    #[test]
    fn skips_fuzzy_scoring_when_exact_matches_fill_take() {
        let store = MessageStore::from_messages(vec![
            test_message(1, "prefixneedle"),
            test_message(2, "suffixneedle"),
            test_message(3, "othercandidate"),
        ]);

        let (_results, stats) = search_all(&store, CachedPartialRatio::from("needle"), |_| true, 2);

        assert_eq!(stats.exact_scored, 2);
        assert_eq!(stats.fuzzy_scored, 0);
    }

    #[test]
    fn global_score_cutoff_keeps_highest_published_score() {
        let cutoff = GlobalScoreCutoff::default();

        assert_eq!(cutoff.get(), 0.0);

        cutoff.publish(75.0);
        cutoff.publish(50.0);
        assert_eq!(cutoff.get(), 75.0);

        cutoff.publish(88.5);
        assert_eq!(cutoff.get(), 88.5);
    }

    #[test]
    fn top_results_uses_higher_global_score_cutoff() {
        let cutoff = GlobalScoreCutoff::default();
        let top_results = TopScoredMessages::new(2);

        cutoff.publish(90.0);

        assert_eq!(top_results.score_cutoff_with_global(&cutoff), 90.0);
    }

    #[test]
    fn retain_top_results_limits_and_preserves_sort_order() {
        let mut results = vec![
            test_scored_message(1, 0.1, 10.0),
            test_scored_message(2, 0.2, 20.0),
            test_scored_message(3, 0.9, 20.0),
            test_scored_message(4, 0.9, 5.0),
        ];

        retain_top_results(&mut results, 2);

        let indices: Vec<_> = results.iter().map(|message| message.index).collect();
        assert_eq!(indices, vec![3, 2]);
    }

    #[test]
    fn collect_top_results_matches_full_top_k_order() {
        let results = vec![
            test_scored_message(1, 0.1, 10.0),
            test_scored_message(2, 0.2, 20.0),
            test_scored_message(3, 0.9, 20.0),
            test_scored_message(4, 0.9, 5.0),
            test_scored_message(5, 0.8, 30.0),
        ];
        let mut full_results = results.clone();
        retain_top_results(&mut full_results, 3);

        let top_results = collect_top_results(results, 3);

        let full_article_ids: Vec<_> = full_results.iter().map(|message| message.index).collect();
        let top_article_ids: Vec<_> = top_results.iter().map(|message| message.index).collect();

        assert_eq!(top_article_ids, full_article_ids);
    }

    #[test]
    fn merged_top_results_match_full_top_k_order() {
        let results = vec![
            test_scored_message(1, 0.1, 10.0),
            test_scored_message(2, 0.2, 20.0),
            test_scored_message(3, 0.9, 20.0),
            test_scored_message(4, 0.9, 5.0),
            test_scored_message(5, 0.8, 30.0),
            test_scored_message(6, 0.7, 25.0),
        ];
        let mut full_results = results.clone();
        retain_top_results(&mut full_results, 3);

        let mut left = TopScoredMessages::new(3);
        let mut right = TopScoredMessages::new(3);
        for message in results.iter().take(3) {
            left.push_scored(*message);
        }
        for message in results.iter().skip(3) {
            right.push_scored(*message);
        }
        let top_results = left.merge(right).into_sorted_vec();

        let full_article_ids: Vec<_> = full_results.iter().map(|message| message.index).collect();
        let top_article_ids: Vec<_> = top_results.iter().map(|message| message.index).collect();

        assert_eq!(top_article_ids, full_article_ids);
    }
}

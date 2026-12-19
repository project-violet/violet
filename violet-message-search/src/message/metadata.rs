//! Resident metadata. Only the search key is needed to score a candidate.
//! Page runs and rectangles stay out of the scoring loop.
use super::{FlatRecord, TextRange};

#[derive(Default)]
pub(super) struct Metadata {
    keys: Vec<Key>,
    wide_keys: Vec<(TextRange, f32)>,
    rects: Vec<[u16; 4]>,
    wide_rects: Vec<[f32; 4]>,
    blocks: Vec<PageBlock>,
    pages: Vec<(u32, u32)>,
}

// The normal path fits eight candidates in 64 bytes. If any field cannot
// round-trip, the offset is an index into wide_keys instead of a byte offset.
#[derive(Clone, Copy)]
struct Key {
    offset: u32,
    len: u16,
    confidence: u16,
}

const WIDE: u16 = u16::MAX;
const SCALE: f32 = 10_000.0;

struct PageBlock {
    first: usize,
    // Bit i marks a new (article, page) run. Bit zero always starts a run,
    // even if the previous block ended with the same page.
    starts: u64,
}

impl Metadata {
    pub(super) fn len(&self) -> usize {
        self.keys.len()
    }

    pub(super) fn reserve(&mut self, count: usize) {
        self.keys.reserve(count);
        self.rects.reserve(count);
        self.blocks.reserve(count.div_ceil(64));
    }

    // Called only when a new input file cannot be validated. A page run
    // may span files, so retain the low bits of the shared final block.
    pub(super) fn truncate(&mut self, len: usize) {
        let page_count = if len == 0 {
            0
        } else {
            self.page_index(len - 1) + 1
        };
        self.pages.truncate(page_count);
        self.blocks.truncate(len.div_ceil(64));
        if !len.is_multiple_of(64) {
            self.blocks.last_mut().unwrap().starts &= (1 << (len % 64)) - 1;
        }
        for key in self.keys.drain(len..) {
            if key.confidence == WIDE {
                self.wide_keys.pop();
            }
        }
        for rect in self.rects.drain(len..) {
            if rect[0] == WIDE {
                self.wide_rects.pop();
            }
        }
    }

    pub(super) fn push(&mut self, record: &FlatRecord, byte_base: u64) {
        let location = (record.article_id, record.page);
        let bit = self.len() % 64;
        if bit == 0 {
            self.blocks.push(PageBlock {
                first: self.pages.len(),
                starts: 1,
            });
            self.pages.push(location);
        } else if self.pages.last() != Some(&location) {
            self.blocks.last_mut().unwrap().starts |= 1 << bit;
            self.pages.push(location);
        }

        let offset = byte_base + record.message_offset;
        let len = record.message_len;
        let confidence = (record.correct * SCALE).round() as u16;
        let key = if offset <= u32::MAX as u64
            && len <= u16::MAX as u32
            && confidence != WIDE
            && (f32::from(confidence) / SCALE).to_bits() == record.correct.to_bits()
        {
            Key {
                offset: offset as u32,
                len: len as u16,
                confidence,
            }
        } else {
            // The loader bounds the total record count to u32::MAX + 1.
            let index = self.wide_keys.len() as u32;
            self.wide_keys
                .push((TextRange { offset, len }, record.correct));
            Key {
                offset: index,
                len: 0,
                confidence: WIDE,
            }
        };
        self.keys.push(key);

        // Keep the rectangle fallback independent. Fractional coordinates
        // should never force a second memory lookup while scoring.
        let rect = record.rects.map(|v| v as u16);
        if rect[0] != WIDE && rect.map(|v| f32::from(v).to_bits()) == record.rects.map(f32::to_bits)
        {
            self.rects.push(rect);
        } else {
            let index = self.wide_rects.len() as u32;
            self.wide_rects.push(record.rects);
            self.rects
                .push([WIDE, index as u16, (index >> 16) as u16, 0]);
        }
    }

    #[inline]
    pub(super) fn key(&self, index: usize) -> (TextRange, f32) {
        self.unpack(self.keys[index])
    }

    // For the long-query arena scan only. Ranges on this path are sorted
    // and non-overlapping, including keys that use the wide representation.
    pub(super) fn record_at_offset(&self, rows: std::ops::Range<usize>, offset: usize) -> usize {
        let first = rows.start;
        first + self.keys[rows].partition_point(|&key| self.unpack(key).0.offset as usize <= offset)
            - 1
    }

    #[inline]
    fn unpack(&self, key: Key) -> (TextRange, f32) {
        if key.confidence == WIDE {
            return self.wide_keys[key.offset as usize];
        }
        let range = TextRange {
            offset: key.offset.into(),
            len: key.len.into(),
        };
        (range, f32::from(key.confidence) / SCALE)
    }

    fn page_index(&self, index: usize) -> usize {
        let block = &self.blocks[index / 64];
        let through = u64::MAX >> (63 - index % 64);
        let rank = (block.starts & through).count_ones() as usize;
        block.first + (rank - 1)
    }

    pub(super) fn location(&self, index: usize) -> (u32, u32) {
        self.pages[self.page_index(index)]
    }

    pub(super) fn rects(&self, index: usize) -> [f32; 4] {
        let rect = self.rects[index];
        if rect[0] == WIDE {
            self.wide_rects[rect[1] as usize | ((rect[2] as usize) << 16)]
        } else {
            rect.map(f32::from)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample() -> FlatRecord {
        FlatRecord {
            article_id: 42,
            page: 7,
            message_offset: 128,
            message_len: 20,
            raw_offset: 0,
            raw_len: 0,
            correct: 0.9123,
            rects: [1.0, 2.0, 3.0, 65535.0],
        }
    }

    #[test]
    fn narrow_fields_and_exceptions_round_trip_exactly() {
        assert_eq!(std::mem::size_of::<Key>(), 8);
        let mut rows = Metadata::default();
        let inputs = [
            (0, sample()),
            (
                0,
                FlatRecord {
                    message_offset: u32::MAX.into(),
                    message_len: u16::MAX.into(),
                    ..sample()
                },
            ),
            (u32::MAX as u64, sample()),
            (
                1,
                FlatRecord {
                    message_len: 65536,
                    ..sample()
                },
            ),
            (
                2,
                FlatRecord {
                    correct: 0.912345,
                    ..sample()
                },
            ),
            (
                3,
                FlatRecord {
                    correct: -0.0,
                    rects: [65535.0, 0.0, 0.0, 0.0],
                    ..sample()
                },
            ),
            (
                4,
                FlatRecord {
                    correct: 6.5535,
                    rects: [0.0, 1.5, -0.0, 9.0],
                    ..sample()
                },
            ),
            (
                5,
                FlatRecord {
                    rects: [1.0, -1.0, 65536.0, 3.0],
                    ..sample()
                },
            ),
            (6, sample()),
        ];
        for (base, record) in &inputs {
            rows.push(record, *base);
        }
        assert_eq!(rows.wide_keys.len(), 5);
        assert_eq!(rows.wide_rects.len(), 3);
        for (i, (base, record)) in inputs.iter().enumerate() {
            let (range, correct) = rows.key(i);
            assert_eq!({ range.offset }, base + record.message_offset);
            assert_eq!(range.len, record.message_len);
            assert_eq!(correct.to_bits(), record.correct.to_bits());
            assert_eq!(
                rows.rects(i).map(f32::to_bits),
                record.rects.map(f32::to_bits)
            );
        }
    }

    #[test]
    fn wide_coordinate_indices_cross_the_16_bit_boundary() {
        let mut rows = Metadata::default();
        for i in 0..=65536 {
            let mut record = sample();
            record.rects[0] = i as f32 + 0.25;
            rows.push(&record, 0);
        }
        for i in [0, 65535, 65536] {
            assert_eq!(rows.rects(i)[0], i as f32 + 0.25);
        }
    }

    #[test]
    fn page_runs_cross_blocks_and_survive_truncation() {
        let mut rows = Metadata::default();
        for i in 0..201 {
            let record = FlatRecord {
                article_id: if i < 63 { 0 } else { u32::MAX },
                page: if i < 65 {
                    10
                } else if i < 149 {
                    11
                } else {
                    i
                },
                ..sample()
            };
            rows.push(&record, 0);
        }
        for i in 0..201 {
            let id = if i < 63 { 0 } else { u32::MAX };
            let page = if i < 65 {
                10
            } else if i < 149 {
                11
            } else {
                i
            };
            assert_eq!(rows.location(i as usize), (id, page));
        }
        for len in [192, 128, 65, 63, 0] {
            rows.truncate(len);
            rows.push(&sample(), 0);
            assert_eq!(rows.location(len), (42, 7));
        }
    }
}

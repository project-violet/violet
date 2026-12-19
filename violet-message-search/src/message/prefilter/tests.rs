use super::*;

#[test]
fn missing_pairs_bound_covers_each_possible_alignment() {
    for n in 2..=64 {
        for m in 1..=128 {
            for k in 0..=m.min(n) {
                let score = 200.0 * k as f64 / (n + m) as f64;
                let loss = (2 * n + m - 3 * k).min(n - 1);
                for mode in [Mode::Full, Mode::Partial] {
                    if mode == Mode::Partial && m > n {
                        continue;
                    }
                    let level = MAX_LEN
                        .partition_point(|&max| max < if mode == Mode::Full { m } else { n });
                    let bounds = mode.bounds(n, level, score, Pass::Remaining(64)).unwrap();
                    assert!(
                        bounds.pairs <= n - 1 - loss && bounds.letters <= k,
                        "{n} {m} {k}"
                    );
                }
            }
        }
    }
}

#[test]
fn partial_bounds_cover_every_attainable_cutoff() {
    let mut cases = 0;
    let mut ties = 0;
    let mut edges = 0;
    for n in 2..=64 {
        // a^n vs a^k b^(m-k) realizes every possible (n,m,k). Use the
        // production normalization to include percentage rounding at ties.
        let scorer = CachedRatio::from(&"a".repeat(n));
        let mut alignments = Vec::new();
        for m in 1..=n {
            for k in 0..=m {
                let text = "a".repeat(k) + &"b".repeat(m - k);
                let score = scorer.similarity(&text, 0.0);
                assert_eq!(scorer.similarity(&text, score.next_down().max(0.0)), score);
                alignments.push((score, m, k));
            }
        }
        alignments.sort_unstable_by(|a, b| a.0.total_cmp(&b.0));
        for (pos, &(threshold, _, _)) in alignments.iter().enumerate() {
            if pos > 0 && alignments[pos - 1].0 == threshold {
                continue;
            }
            let cutoff = threshold.next_down().max(0.0);
            // A long-message bucket deferred to the second pass. A limit
            // of 64 also admits every pair count for non-deferred queries.
            let b = Mode::Partial
                .bounds(n, MAX_LEN.len() - 1, cutoff, Pass::Remaining(64))
                .unwrap();
            for &(score, m, k) in &alignments[pos..] {
                cases += 1;
                ties += usize::from(score == threshold);
                assert!(b.letters <= k);
                assert!(b.pairs <= (n - 1).saturating_sub(2 * (n - k) + (m - k)));
                let Some(w) = &b.window else { continue };
                edges += 1;
                if m == n {
                    assert!(w.full_letters <= k);
                    assert!(w.full_pairs <= (n - 1).saturating_sub(3 * (n - k)));
                    continue;
                }
                for i in 0..n {
                    let Some(row) = w.covering_span(n, b.letters, i) else {
                        continue;
                    };
                    let (lo, hi) = WINDOWS[row];
                    for j in 0..m {
                        // Independently count how many aligned positions can
                        // fit strictly before and after the pair (i,j).
                        if i.min(j) + 1 + (n - i - 1).min(m - j - 1) >= k {
                            assert!((lo..hi).contains(&j), "{n} {m} {k} {i} {j} {threshold}");
                        }
                    }
                }
            }
        }
    }
    assert!(edges > 0);
    println!("Checked {cases} combinations, including {ties} ties and {edges} edge cases");
}

#[test]
fn bit_counts_match_scalar_including_repeated_rows() {
    let data: Vec<_> = (0..64).map(|i| [!0u64 << i]).collect();
    let rows: Vec<_> = data.iter().map(|row| row.as_slice()).collect();
    for threshold in 0..=64 {
        assert_eq!(
            at_least(&counts(&rows, 0), threshold),
            !0u64 << threshold.saturating_sub(1)
        );
    }
}

#[test]
fn edge_bound_never_loses_winning_alignments_or_ties() {
    let mut rng = 97_u32;
    for len in 2..=25 {
        let mut next = || {
            rng = rng.wrapping_mul(1664525).wrapping_add(1013904223);
            (rng >> 8) as usize
        };
        let query: String = (0..len)
            .map(|_| b"abcdRkE8yxaJ"[next() % 12] as char)
            .collect();
        let scorer = CachedPartialRatio::from(&query);
        let mut messages = Vec::new();
        // Mutate clipped prefixes, suffixes and whole interior windows.
        for i in 0..420 {
            let size = [24, 25, 32, 33, 48, 49, 64, 65, 100, 173][i % 10].max(len);
            let mut part = query.clone();
            for _ in 0..(1 + next() % (len / 3 + 1)) {
                let pos = next() % part.len();
                if i % 3 != 2 || next() % 2 == 0 {
                    part.remove(pos);
                } else {
                    part.replace_range(pos..pos + 1, "z");
                }
                if part.is_empty() {
                    break;
                }
            }
            let pad = size - part.len();
            let at = match i % 3 {
                0 => 0,
                1 => pad,
                _ => next() % (pad + 1),
            };
            let text = format!("{}{}{}", "z".repeat(at), part, "z".repeat(pad - at));
            messages.push(Message {
                article_id: i as u32,
                page: 1,
                message: text,
                correct: (i % 5) as f32 / 4.0,
                rects: [0.0; 4],
                #[cfg(feature = "raw")]
                raw: None,
            });
        }
        let mut store = MessageStore::from_messages(messages);
        let mut expected = Vec::new();
        for index in 0..store.messages.len() {
            let msg = store.message_at(index);
            if msg.message.len() < len {
                continue;
            }
            let score = scorer.similarity(msg.message, 0.0);
            expected.push(ScoredMessage {
                index,
                score,
                correct: msg.correct,
            });
            let level = MAX_LEN.partition_point(|&max| max < msg.message.len());
            let bounds = Mode::Partial
                .bounds(len, level, score, Pass::Remaining(64))
                .unwrap();
            let mut admitted = false;
            store.shards[0].buckets[level].visit(level, query.as_bytes(), bounds, false, |id| {
                admitted |= id == index
            });
            assert!(admitted, "query length {len}, index {index}, score {score}");
        }
        expected.sort_by(scored_message_order);
        let one_bucket = 2 * SIDE_ROWS * std::mem::size_of::<u64>() * 2;
        for budget in [EDGE_BUDGET, one_bucket, 0] {
            if budget != EDGE_BUDGET {
                store.shards = build(&store.messages, &store.message_bytes, 0, budget).unwrap();
            }
            let used: usize = store.shards.iter().map(Shard::edge_bytes).sum();
            assert!(used <= budget);
            assert_eq!(used > 0, budget > 0);
            for take in [7, 100, 500] {
                let (hits, _) = search_all(
                    &store,
                    CachedPartialRatio::from(&query),
                    |m| m.message.len() >= len,
                    take,
                );
                assert_eq!(hits.len(), take.min(expected.len()));
                for (actual, want) in hits.iter().zip(&expected) {
                    assert_eq!(
                        (actual.id as usize, actual.score),
                        (want.index, want.score),
                        "len={len} budget={budget}"
                    );
                }
            }
        }
    }
}

// Run on the benchmark corpus without caching responses or printing dialogue.
#[test]
#[ignore = "set FSCM_VERIFY_PATH to the full benchmark FSCM file"]
fn verify_resident_partial_ties() {
    let path = std::env::var_os("FSCM_VERIFY_PATH").unwrap();
    let mut store = MessageStore::default();
    store
        .extend_from_flat_reader(File::open(path).unwrap())
        .unwrap();
    for query in [
        "끝나면연락해줘",
        "천천히얘기해줄래",
        "내일아침까지기다려줘",
        "정확하게말해봐",
    ] {
        let q = convert_query(query);
        let eligible = |row: &StoredMessage<'_>| row.message.len() >= q.len();
        let scorer = CachedPartialRatio::from(&q);
        let search = |take| search_all(&store, CachedPartialRatio::from(&q), eligible, take).0;
        let top = search(100);
        assert_eq!(top.len(), 100);
        let threshold = top[99].score;
        assert!(
            threshold > 0.0,
            "expected a positive cutoff on the benchmark corpus"
        );

        // Scan every eligible record with no bitmap or dynamic cutoff.
        // Retain all ties so a different secondary ordering is visible.
        let mut expected: Vec<_> = (0..store.messages.len())
            .into_par_iter()
            .filter_map(|index| {
                let row = store.message_at(index);
                if !eligible(&row) {
                    return None;
                }
                let score = scorer.similarity(row.message, 0.0);
                (score >= threshold).then_some(ScoredMessage {
                    index,
                    score,
                    correct: row.correct,
                })
            })
            .collect();
        expected.sort_by(scored_message_order);
        let above = expected.partition_point(|hit| hit.score > threshold);
        assert!(above < 100 && expected.len() >= 100);
        println!(
            "{query} cutoff={threshold} above={above} ties={}",
            expected.len() - above
        );
        let with_ties = search(expected.len());
        assert_eq!(with_ties.len(), expected.len());
        for hits in [top, with_ties] {
            for (actual, hit) in hits.iter().zip(&expected) {
                let reference = store.result_at(hit.index, hit.score);
                let json = rocket::serde::json::to_string;
                assert!(
                    json(actual).unwrap() == json(&reference).unwrap(),
                    "{query} row {}",
                    hit.index
                );
            }
        }
    }
}

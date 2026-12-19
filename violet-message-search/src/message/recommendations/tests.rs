use super::*;
use crate::message::Message;

fn row(article_id: u32, page: u32, text: &str) -> Message {
    Message {
        article_id,
        page,
        message: convert_query(text),
        #[cfg(feature = "raw")]
        raw: Some(text.to_owned()),
        correct: 0.93,
        rects: [10., 20., 80., 90.],
    }
}

fn examples() -> Request {
    Request {
        ids: vec![1, 2],
        ..Request::default()
    }
}

fn corpus() -> MessageStore {
    let mut blurred = row(7, 0, "도서관");
    blurred.correct = 0.65;
    let mut store = MessageStore::from_messages(vec![
        row(1, 0, "도서관"),
        row(1, 1, "비행기"),
        row(2, 1, "도서관"),
        row(2, 1, "비행기"),
        row(3, 4, "도서관도서관"),
        row(3, 6, "비행기"),
        row(4, 3, "도서관"),
        row(4, 6, "비행기"),
        row(5, 8, "비행기"),
        row(6, 0, "비행길"),
        blurred,
    ]);
    store.add_test_file(&[row(3, 4, "도서관"), row(3, 9, "도서관")]);
    store
}

#[test]
fn work_counts_ignore_repetitions_low_confidence_and_partial_syllables() {
    let mut store = corpus();
    let res = run(
        &store,
        Request {
            ids: vec![99, 2, 2, 1],
            ..examples()
        },
    )
    .unwrap();
    assert_eq!(res.missing_ids, [99]);
    assert!(!res.reused);
    assert_eq!(res.total, 3);
    assert_eq!(res.seed_groups, 2);
    assert_eq!(res.terms.len(), 2);
    assert_eq!(res.terms[0].text, "도서관");
    assert_eq!(res.terms[0].work_count, 4);
    assert_eq!(res.terms[1].work_count, 5);
    assert_eq!(res.results[0].article_id, 4);
    assert_eq!(res.results[0].score, 100.);
    assert!(res.results[2].score < 50.);
    let res = run(
        &store,
        Request {
            method: Method::Coverage,
            offset: 2,
            limit: Some(1),
            ..examples()
        },
    )
    .unwrap();
    assert!(res.reused);
    assert_eq!(res.results.len(), 1);
    assert_eq!(res.results[0].article_id, 5);
    assert_eq!(res.results[0].score, 50.);
    store.add_test_file(&[row(8, 0, "비행기")]);
    let next = run(&store, examples()).unwrap();
    assert!(!next.reused);
    assert_eq!(next.total, 4);
    let missing = run(
        &store,
        Request {
            ids: vec![90],
            ..examples()
        },
    )
    .unwrap();
    assert!(missing.terms.is_empty());
    assert_eq!(missing.missing_ids, [90]);
}

#[test]
fn evidence_is_inside_best_window_and_obeys_filters() {
    let store = corpus();
    let res = run(
        &store,
        Request {
            nearby: true,
            min_matches: Some(2),
            ..examples()
        },
    )
    .unwrap();
    assert_eq!(res.total, 1);
    let best = &res.results[0];
    assert_eq!(best.article_id, 3);
    assert_eq!(best.matches.len(), 2);
    assert_eq!(best.matches[0].page, 4);
    assert_eq!(best.matches[0].rect, [10., 20., 80., 90.]);
    assert!(best.matches[0].text.contains("도서관"));
    assert_eq!(best.matches[1].page, 6);

    let tweak = |text: &str, weight, required| Adjustment {
        text: text.to_owned(),
        weight,
        required,
    };
    let res = run(
        &store,
        Request {
            exclude_ids: vec![4],
            adjustments: vec![tweak("도서관", 2., true), tweak("비행기", 0., false)],
            ..examples()
        },
    )
    .unwrap();
    assert!(res.reused);
    assert_eq!(res.total, 1);
    assert_eq!(res.results[0].matches.len(), 1);
    assert_eq!(res.results[0].score, 100.);
    let empty = run(
        &store,
        Request {
            adjustments: vec![tweak("도서관", 0., false), tweak("비행기", 0., false)],
            ..examples()
        },
    )
    .unwrap();
    assert_eq!(empty.total, 0);
    for request in [
        Request::default(),
        Request {
            ids: vec![1; 65],
            ..examples()
        },
        Request {
            adjustments: vec![tweak("도서관", 0., true)],
            ..examples()
        },
        Request {
            adjustments: vec![tweak("모르는표현", 2., true)],
            ..examples()
        },
        Request {
            adjustments: vec![tweak("도서관", 1., true), tweak("도서관", 2., true)],
            ..examples()
        },
    ] {
        assert!(matches!(run(&store, request), Err(Error::Invalid)));
    }
}

#[test]
fn only_repeated_openings_merge_and_a_single_example_still_works() {
    let opening = "아침부터일어나서기차역으로천천히걸어갔어요";
    let store = MessageStore::from_messages(vec![
        row(1, 0, opening),
        row(2, 3, opening),
        row(3, 4, opening),
        row(4, 1, "기차역"),
    ]);
    let (_, groups) = extract(&store, &[1, 2, 3]);
    assert_eq!(groups, 2);
    let res = run(
        &store,
        Request {
            ids: vec![4],
            ..examples()
        },
    )
    .unwrap();
    assert_eq!(res.total, 3);
    assert_eq!(res.terms[0].text, "기차역");
}

#[test]
fn window_scores_match_exhaustive_search_including_bit_31() {
    for seed in 0..80u32 {
        let mut hits = vec![];
        for page in 0..30 {
            for term in [0, 1, 2, 3, 6, 31u8] {
                if ((page + 1) * (seed + 7) + u32::from(term) * 13) % 11 < 3 {
                    hits.push(Hit {
                        term,
                        page,
                        index: 0,
                    });
                }
            }
        }
        let scoring = Scoring {
            weights: std::array::from_fn(|i| (i % 5) as f64),
            required: if seed % 2 == 0 { 1 << 31 } else { 0 },
            min_matches: 1 + (seed % 4) as usize,
            nearby: true,
        };
        let expected = (0..30)
            .filter_map(|start| {
                let mut mask = 0u32;
                for h in &hits {
                    if (start..=start + 2).contains(&h.page)
                        && scoring.weights[h.term as usize] > 0.
                    {
                        mask |= 1 << h.term;
                    }
                }
                if mask & scoring.required != scoring.required
                    || (mask.count_ones() as usize) < scoring.min_matches
                {
                    return None;
                }
                Some(
                    (0..32)
                        .filter(|i| mask & (1 << i) != 0)
                        .map(|i| scoring.weights[i])
                        .sum::<f64>(),
                )
            })
            .max_by(f64::total_cmp);
        assert_eq!(scoring.best(&hits).map(|v| v.score), expected);
    }
}

#[test]
fn boundary_agrees_with_decoder_for_every_medial_and_final() {
    for code in 0xac00..0xac00 + 21 * 28 {
        if (code - 0xac00) % 28 == 23 {
            continue;
        }
        let last = char::from_u32(code).unwrap();
        let keys = convert_query(&last.to_string());
        for key in "rRseEfaqQtwWczxvgkoiOjpPuhynbmlT!".chars() {
            for next in ["", "r", "k"] {
                let tail = format!("{key}{next}");
                let decoded = HangulConverter::keyboard_to_hangul(&format!("{keys}{tail}"));
                assert_eq!(
                    HangulConverter::ends_syllable(last, tail.as_bytes()),
                    decoded.starts_with(last),
                    "{keys} + {tail}"
                );
            }
        }
    }
}

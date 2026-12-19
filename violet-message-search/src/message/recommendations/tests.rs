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
            nearby: Some(true),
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
    let (_, groups) = extract(&store, &[1, 2, 3], &[], &[]);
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

#[test]
fn dialogue_mines_only_nearby_lines_and_excludes_direct_hits() {
    let store = MessageStore::from_messages(vec![
        row(1, 2, "기다려줘"),
        row(1, 1, "도서관"),
        row(1, 3, "비행기"),
        row(1, 4, "자전거"),
        row(2, 0, "기다려줘"),
        row(2, 1, "도서관"),
        row(2, 5, "기다려줘"),
        row(3, 1, "도서관"),
        row(3, 2, "비행기"),
        row(4, 1, "자전거"),
        row(5, 1, "기다려"),
        row(6, 1, "기다려준"),
    ]);
    let request = |q: &str| Request {
        dialogue: Some(Dialogue::One(q.into())),
        ..Default::default()
    };
    let a = run(&store, request("기다려 줘")).unwrap();
    assert_eq!(a.dialogue_count, 2);
    assert_eq!(a.scenes.len(), 2);
    assert_eq!(a.scenes[0].page, 0);
    assert_eq!(a.total, 1);
    assert_eq!(a.results[0].article_id, 3);
    assert_eq!(a.results[0].matches.len(), 2);
    assert!(a
        .terms
        .iter()
        .all(|t| matches!(t.text.as_str(), "도서관" | "비행기")));
    assert!(run(&store, request("기다려줘")).unwrap().reused);
    let b = run(&store, request("내일만나")).unwrap();
    assert!(!b.reused);
    assert_eq!(b.dialogue_count, 0);
    assert!(b.results.is_empty());
    assert!(matches!(run(&store, request(" ")), Err(Error::Invalid)));
}

#[test]
fn direct_matches_beyond_the_scene_limit_are_also_excluded() {
    let mut rows = vec![row(99, 0, "도서관")];
    for id in 1..=65 {
        rows.push(row(id, 0, "기다려줘"));
        if id == 1 || id == 64 || id == 65 {
            rows.push(row(id, 1, "도서관"));
        }
    }
    let store = MessageStore::from_messages(rows);
    let a = run(
        &store,
        Request {
            dialogue: Some(Dialogue::One("기다려줘".into())),
            ..Default::default()
        },
    )
    .unwrap();
    assert_eq!(a.dialogue_count, 65);
    assert_eq!(a.scenes.len(), 64);
    assert_eq!(a.total, 1);
    assert_eq!(a.results[0].article_id, 99);
}

#[test]
fn repeated_scenes_at_different_offsets_take_one_slot_and_one_result() {
    let mut rows = Vec::new();
    for (id, page) in [(1, 27), (2, 100), (3, 5), (4, 47)] {
        rows.push(row(id, page, "아침부터일어나서"));
        rows.push(row(id, page, "기차역으로천천히"));
        rows.push(row(id, page, "소풍을가고싶어요"));
        if id <= 2 {
            rows.push(row(id, page, "기다려줘"));
        }
    }
    let store = MessageStore::from_messages(rows);
    let res = run(
        &store,
        Request {
            dialogue: Some(Dialogue::One("기다려줘".into())),
            ..Default::default()
        },
    )
    .unwrap();
    assert_eq!(res.dialogue_count, 2);
    assert_eq!(res.scenes.len(), 1);
    assert_eq!(res.total, 1);
    assert_eq!(res.results[0].article_id, 4);
}

#[test]
fn only_dialogue_defaults_to_a_local_window() {
    let store = MessageStore::from_messages(vec![
        row(1, 9, "기다려줘"),
        row(1, 8, "비행기"),
        row(1, 10, "도서관"),
        row(2, 0, "비행기"),
        row(2, 22, "도서관"),
        row(3, 9, "비행기"),
        row(3, 11, "도서관"),
    ]);
    let query = |nearby| Request {
        dialogue: Some(Dialogue::One("기다려줘".into())),
        nearby,
        min_matches: Some(2),
        ..Default::default()
    };
    let res = run(&store, query(None)).unwrap();
    assert_eq!(res.total, 1);
    assert_eq!(res.results[0].article_id, 3);
    assert_eq!(run(&store, query(Some(false))).unwrap().total, 2);
}

#[test]
fn extra_scenes_confirm_local_matches_once_per_work() {
    let store = MessageStore::from_messages(vec![
        row(1, 27, "도서관"),
        row(1, 28, "도서관"),
        row(1, 4, "비행기"),
        row(2, 20, "도서관"),
        row(2, 3, "비행기"),
    ]);
    let scenes = [
        Scene {
            article_id: 1,
            page: 27,
            other_pages: vec![],
        },
        Scene {
            article_id: 2,
            page: 20,
            other_pages: vec![],
        },
    ];
    let ac = matcher(["도서관", "비행기"].into_iter()).unwrap();
    assert_eq!(corroborate(&store, &scenes, &ac), [2, 0]);
}

#[test]
fn and_dialogue_requires_every_phrase_and_samples_both_windows() {
    let store = MessageStore::from_messages(vec![
        row(1, 2, "기다려줘"),
        row(1, 1, "도서관"),
        row(1, 20, "내일만나"),
        row(1, 21, "비행기"),
        row(1, 9, "자전거"),
        row(2, 2, "기다려줘"),
        row(2, 6, "기다려줘"),
        row(3, 1, "내일만나"),
        row(4, 1, "도서관"),
        row(4, 2, "비행기"),
        row(5, 1, "자전거"),
        row(6, 2, "기다려줘내일만나"),
    ]);
    let request = |queries: &[&str]| Request {
        dialogue: Some(Dialogue::All(
            queries.iter().map(|q| q.to_string()).collect(),
        )),
        ..Default::default()
    };
    let a = run(&store, request(&["기다려줘", "내일 만나"])).unwrap();
    assert_eq!(a.dialogue_count, 2);
    assert_eq!(a.scenes.len(), 2);
    let scene = a.scenes.iter().find(|s| s.article_id == 1).unwrap();
    assert_eq!(scene.distance(2), 0);
    assert_eq!(scene.distance(20), 0);
    assert_eq!(a.total, 1);
    assert_eq!(a.results[0].article_id, 4);
    assert_eq!(a.results[0].matches.len(), 2);
    let b = run(&store, request(&["내일만나", "기다려 줘", "기다려줘"])).unwrap();
    assert!(b.reused);
    let c = run(&store, request(&["내일만나", "기다려줘", "도서관"])).unwrap();
    assert_eq!(c.dialogue_count, 1);
    assert!(!c.reused);
    let d = run(&store, request(&["내일만나", "산책하자"])).unwrap();
    assert_eq!(d.dialogue_count, 0);
    assert!(d.results.is_empty());
    for bad in [&[][..], &["가나", " "], &["가나"; MAX_DIALOGUES + 1]] {
        assert!(matches!(run(&store, request(bad)), Err(Error::Invalid)));
    }
}

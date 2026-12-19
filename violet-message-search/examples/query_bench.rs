//! Run in a fresh process per sample to avoid the query cache.
//! Set FSCM_PROFILE=1 for stage timings. Only emit dialogue with --dump.
use fast_search_rs::message::{
    load_messages, search_partial_contains, search_partial_contains_range, search_similar,
    MessageResult,
};

fn report(rows: Vec<MessageResult>, dump: bool) {
    if dump {
        println!("{}", rocket::serde::json::to_string(&rows).unwrap());
    } else {
        println!("{} matches", rows.len());
    }
}

fn main() {
    let mut args = std::env::args_os().skip(1);
    let file = args
        .next()
        .expect("usage: query_bench FILE.fscm [--dump] [--extended]");
    let options: Vec<_> = args.collect();
    let dump = options.iter().any(|arg| arg == "--dump");
    load_messages(file.into());
    for query in [
        "보고",
        "친구",
        "다녀왔어",
        "보고해줘",
        "돌아오면얘기",
        "제대로들려줘",
    ] {
        report(search_partial_contains(None, query, 100), dump);
    }
    for query in ["친구", "보고"] {
        report(
            search_partial_contains_range(1_500_000, 3_500_000, query, 100),
            dump,
        );
    }
    if options.iter().any(|arg| arg == "--extended") {
        for query in [
            "아",
            "뭐",
            "보고싶었어",
            "끝나면연락해줘",
            "천천히얘기해줄래",
            "내일아침까지기다려줘",
            "xqzvkjwxy",
            "abcdefg12345",
            "aaaaaaaa",
            "오랜만이야",
            "말해줄수있어",
            "정확하게말해봐",
        ] {
            report(search_partial_contains(None, query, 100), dump);
        }
        for query in ["보고", "보고해줘", "제대로들려줘", "천천히얘기해줄래"] {
            report(search_similar(None, query, 100), dump);
        }
    }
}

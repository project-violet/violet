//! Run in a fresh process per sample to avoid the query cache.
//! Set FSCM_PROFILE=1 for stage timings. Only emit dialogue with --dump.
use fast_search_rs::message::{
    load_messages, search_partial_contains, search_partial_contains_range, MessageResult,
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
    let file = args.next().expect("usage: query_bench FILE.fscm [--dump]");
    let dump = args.any(|arg| arg == "--dump");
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
}

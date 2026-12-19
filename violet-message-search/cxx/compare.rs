//! Standalone differential test. Only this fixture links the old C++ scorer.
#[allow(dead_code)]
#[path = "../src/binding.rs"]
mod binding;
use std::ffi::{c_char, c_void, CString};

use binding::*;
#[link(name = "vio_reference", kind = "static")]
#[cfg_attr(target_os = "macos", link(name = "c++"))]
#[cfg_attr(not(target_os = "macos"), link(name = "stdc++"))]
extern "C" {
    fn create(q: *const c_char) -> *mut c_void;
    fn create_partial(q: *const c_char) -> *mut c_void;
    fn destroy(p: *mut c_void);
    fn destroy_partial(p: *mut c_void);
    fn similarity(p: *mut c_void, s: *const u8, l: usize, c: f64) -> f64;
    fn similarity_partial(p: *mut c_void, s: *const u8, l: usize, c: f64) -> f64;
}
fn main() {
    let mut seed = 417u64;
    let mut rand = || {
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
        (seed >> 32) as usize
    };
    let mut total = 0;
    let mut err = [0, 0];
    for i in 0..3000 {
        let n = if i < 2900 {
            rand() % 23
        } else {
            [31, 32, 33, 63, 64, 65, 79, 127, 128, 129][i % 10]
        };
        let k = [2, 4, 7, 24][i % 4];
        let q: String = (0..n).map(|_| (97 + (rand() % k) as u8) as char).collect();
        let a = CachedRatio::from(&q);
        let b = CachedPartialRatio::from(&q);
        let p = CString::new(q.as_str()).unwrap();
        unsafe {
            // SAFETY: both C++ objects are owned by this loop and destroyed once.
            // The query is NUL-terminated and message byte slices live through each call.
            let r = create(p.as_ptr());
            let t = create_partial(p.as_ptr());
            for j in 0..100 {
                let m = if j % 8 == 0 { n } else { rand() % (n * 3 + 5) };
                let mut s: String = (0..m).map(|_| (97 + (rand() % k) as u8) as char).collect();
                if j % 12 == 1 {
                    s.push_str(&q)
                }
                for f in 0..2 {
                    let rf = |c| {
                        if f == 0 {
                            similarity(r, s.as_ptr(), s.len(), c)
                        } else {
                            similarity_partial(t, s.as_ptr(), s.len(), c)
                        }
                    };
                    let v = rf(0.0);
                    for c in [0.0, v, (rand() % 101) as f64, 85.0] {
                        let actual = if f == 0 {
                            a.similarity(&s, c)
                        } else {
                            b.similarity(&s, c)
                        };
                        let expected = rf(c);
                        total += 1;
                        if actual != expected {
                            if err[f] < 4 {
                                println!("{f} {q:?} {s:?} {c} {actual} {expected}");
                            }
                            err[f] += 1;
                        }
                    }
                }
            }
            destroy(r);
            destroy_partial(t);
        }
    }
    println!("{total} comparisons, differences for ratio and partial ratio {err:?}");
    assert_eq!(err, [0, 0]);
}

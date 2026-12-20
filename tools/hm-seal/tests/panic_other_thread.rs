//! hm-seal keeps to itself only the panics it catches on the thread that
//! caught them. A second thread panicking during a load, while hm-seal is
//! refusing a save OpenMLS cannot read, still reaches the hook set before, with
//! its message. Its own test binary, because a panic hook is global to the
//! process.

use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering::SeqCst};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use hm_seal::*;
use sha2::{Digest, Sha256};

/// At least this many panics on the second thread, spread over at least this
/// many loads, so they land at every point of a load, inside hm-seal's catch.
const PANICS: usize = 200;
const LOADS: usize = 20;

#[test]
fn a_second_thread_panicking_during_a_load_still_reaches_the_hook_set_before() {
    let seen: Arc<Mutex<Vec<String>>> = Arc::default();
    let record = seen.clone();
    std::panic::set_hook(Box::new(move |info| {
        let payload = info.payload();
        let text = payload
            .downcast_ref::<String>()
            .cloned()
            .or_else(|| payload.downcast_ref::<&str>().map(|s| s.to_string()))
            .unwrap_or_default();
        record.lock().unwrap().push(text);
    }));

    let mut phone = Member::new(b"phone").unwrap();
    let mut room = Member::new(b"room").unwrap();
    phone.create_group(b"account-1").unwrap();
    let added = phone.add(&room.key_package().unwrap(), &room.signature_key()).unwrap();
    room.join(&added.welcome, &phone.signature_key()).unwrap();

    // A save OpenMLS cannot read, under a matching digest: its storage panics inside load().
    let saved = room.save().unwrap();
    let mut body = saved[..saved.len() - 32].to_vec();
    let at = body.windows(11).position(|w| w == b"\"mac_value\"").expect("no mac_value in the save");
    body[at + 1] ^= 0x20;
    let digest = Sha256::digest(&body);
    body.extend_from_slice(&digest);

    let before = caught_panics_for_test();
    let (stop, loads, refused) = (AtomicBool::new(false), AtomicUsize::new(0), AtomicUsize::new(0));
    let (mut panicked, mut loads_meanwhile) = (0, 0);
    std::thread::scope(|s| {
        s.spawn(|| {
            while !stop.load(SeqCst) {
                if matches!(Member::load(&body), Err(SealError::BadSave)) {
                    refused.fetch_add(1, SeqCst);
                }
                loads.fetch_add(1, SeqCst);
            }
        });
        while loads.load(SeqCst) == 0 {
            std::thread::yield_now();
        }
        let first = loads.load(SeqCst);
        while panicked < PANICS || loads.load(SeqCst) - first < LOADS {
            let _ = std::panic::catch_unwind(|| panic!("second thread {panicked}"));
            panicked += 1;
            std::thread::sleep(Duration::from_micros(100));
        }
        loads_meanwhile = loads.load(SeqCst) - first;
        stop.store(true, SeqCst);
    });
    let (loads, refused) = (loads.into_inner(), refused.into_inner());
    let caught = caught_panics_for_test() - before;
    let seen = seen.lock().unwrap().clone();

    // Back to the default hook, so a failing assertion below is printed.
    let _ = std::panic::take_hook();
    assert_eq!(refused, loads, "{} of {loads} loads of the unreadable save did not give BadSave", loads - refused);
    assert_eq!(caught, loads, "not every load panicked inside OpenMLS once: hm-seal's catch was not what ran");
    let expected: Vec<String> = (0..panicked).map(|i| format!("second thread {i}")).collect();
    let missing: Vec<&String> = expected.iter().filter(|e| !seen.contains(e)).collect();
    assert!(
        missing.is_empty(),
        "{} of {panicked} panics on a second thread did not reach the hook set before while {loads_meanwhile} loads ran, first: {:?}",
        missing.len(),
        &missing[..missing.len().min(5)]
    );
    assert_eq!(seen, expected, "the hook set before saw something else: a caught panic's message, or a panic twice");
}

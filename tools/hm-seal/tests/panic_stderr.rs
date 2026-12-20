//! A panic hm-seal catches is printed to stderr as one line, where it happened.
//! Writing that line must never panic: a panic inside a panic hook aborts the
//! process, the crash a damaged save is promised never to cause. And the line
//! must not quote the panic message, which can quote stored bytes. Both are
//! checked in a child process, whose stderr the test chooses: its own test
//! binary, because a panic hook is global to the process.

use std::process::{Command, Output, Stdio};

use hm_seal::*;
use sha2::{Digest, Sha256};

const LOADED: &str = "child: the unreadable save gave BadSave";

/// Run by the tests below in a child process, not on its own.
#[test]
#[ignore = "run by the other tests in this file, in a child process"]
fn child_loads_a_save_openmls_cannot_read() {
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
    let loaded = Member::load(&body).map(|_| ());
    assert_eq!(caught_panics_for_test() - before, 1, "load() did not panic inside OpenMLS once: nothing was checked");
    assert!(matches!(loaded, Err(SealError::BadSave)), "the damaged save gave {loaded:?}");
    println!("{LOADED}");
}

fn child(stderr: Stdio) -> Output {
    Command::new(std::env::current_exe().unwrap())
        .args(["--exact", "child_loads_a_save_openmls_cannot_read", "--ignored", "--nocapture", "--test-threads=1"])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(stderr)
        .output()
        .unwrap()
}

#[test]
fn a_caught_panic_is_printed_as_where_it_happened_without_its_message() {
    let out = child(Stdio::piped());
    let (stdout, stderr) = (String::from_utf8_lossy(&out.stdout), String::from_utf8_lossy(&out.stderr));
    assert!(out.status.success() && stdout.contains(LOADED), "the child ended {:?}:\n{stdout}\n{stderr}", out.status);
    assert!(stderr.contains("hm-seal: refused a state OpenMLS could not read (it panicked at "), "no hm-seal line on stderr: {stderr}");
    for quoted in ["mac_value", "missing field", "unwrap()"] {
        assert!(!stderr.contains(quoted), "stderr quotes the panic message ({quoted}): {stderr}");
    }
}

/// /dev/full fails every write with ENOSPC, as a full disk does; a pipe nobody
/// reads fails with EPIPE the same way.
#[cfg(target_os = "linux")]
#[test]
fn a_caught_panic_is_still_refused_when_stderr_cannot_be_written() {
    let full = std::fs::OpenOptions::new().write(true).open("/dev/full").unwrap();
    let out = child(Stdio::from(full));
    let stdout = String::from_utf8_lossy(&out.stdout);
    assert!(
        out.status.success() && stdout.contains(LOADED),
        "with stderr unwritable the child ended {:?} (an abort is signal 6):\n{stdout}",
        out.status
    );
}

# hm-seal

End-to-end encryption among one person's own devices (phones, browsers, a room camera), built only from published standards and their existing implementations:

| piece | standard | implementation |
|---|---|---|
| the owner's device group | MLS, RFC 9420 | [OpenMLS](https://github.com/openmls/openmls) 0.9.2 (SRLabs audited commit a3402f2 of 2025-10-22, before 0.8.0, without the crypto and storage providers; 0.9.2 itself is not audited and fixes every advisory published since, including GHSA-94v4) |
| live video frames | SFrame, RFC 9605 (keys from MLS as in §5.2) | [sframe-rs](https://github.com/TobTheRock/sframe-rs) 2.1.0 |
| stored data and its recovery wrap | XChaCha20-Poly1305, HKDF-SHA256 (RFC 5869) | RustCrypto |

`cargo test` runs the promises as tests: every device reads the others and knows who sent; a removed device reads nothing sent after its removal, opens no frame of the next epoch, and can no longer inject frames under the epoch it knew; a frame in flight across an add still opens; an opener refuses its own device's frames; adding refuses a key package from any device but the confirmed one, and joining refuses a Welcome from any device but the expected one; a received message names its sender's signature key, also when a leaf index is reused; a commit read as an application message is refused before it is decrypted and still applies from the log; tampered messages and frames, frames under other metadata, replayed frames and messages from outside the group are refused; frames match RFC 9605 Appendix C, their KID has the RFC's layout, and their key is the MLS exporter called with the label copied from the RFC text, an empty context and Nk; stored data opens only with its key and purpose; a device added later reads stored history through the data key, not old messages; a received message prints its length, not its bytes. The raw-key and raw-exporter entry points those tests use exist only with the `test-support` feature.

Frames authenticate the group, not the member: SFrame "does not provide per-sender authentication of media data" (RFC 9605 §7.2), so any device in the group can seal a frame under another device's KID. A removed device still knows the previous epoch's key, so as soon as a device leaves, the opener drops the previous epoch (devices are compared by signature key, because MLS gives a removed device's leaf index to the next device added); after an add it keeps the previous epoch for frames in flight. Call `update_opener` after every commit: until then an opener accepts frames of the epochs it knows. Commands and anything else that must come from a particular device travel as MLS application messages, which carry their sender. A received message names its sender twice: the leaf index, which MLS gives to the next device added after a removal, and the sender's signature key (`sender_key`), which is what a caller that acts on commands has to check. This crate has no command path; the room device's code enforces it.

Pairing checks both sides against what the owner confirmed (a key scanned from a screen, say): `add(key_package, signature_key)` refuses a key package signed by any other key, so a relay cannot slip in a device of its own, and `join(welcome, adder_signature_key)` refuses a Welcome from any device but the expected one, so a relay cannot hand the new device a group of its own. Both refusals are `WrongDevice`. OpenMLS uses up a key package as soon as it reads a Welcome for it, even one that is then refused, so after a refusal the new device makes a new key package and pairing starts again. How the two keys reach the two devices is the pairing protocol's job, not this crate's.

## Admin devices

Only an admin device adds or removes devices or changes who the admins are. The device that starts the group is its first admin: the phone when there is one, the browser for an account that has only a browser. An admin can make another device an admin (`make_admin`), which is how a new phone takes over before it removes the old one. The list is an MLS group-context extension (a private-use type, required of every member), so every device signs the same list and a new device gets it in its Welcome.

- `add` and `remove` on a device that is not an admin fail with `NotAdmin`, before anything is made.
- A commit from a device that is not an admin, that adds or removes a device or changes the list (a compromised room camera adding a listener, say), is not applied by any other device: `handle` returns `Incoming::Refused` naming who did it and what it added and removed, and the group stays where it was. The device that made it has left the others' group by doing so; the app shows it and offers to remove it, which an admin's commit does. Because the relay cannot see who sent a commit (handshake messages are encrypted), it must not keep only the first commit it gets for an epoch: the admin's commit that removes the offender comes second.
- Commits are applied in the order of the group's log. A message that arrives any other way (a command sent straight to one device, say) is read with `handle_application`, which refuses anything but an application message before decrypting it, since an MLS message carries its content type in the clear (RFC 9420 section 6). Read with `handle`, a commit sent that way would move the device ahead of the log, or split it from the others if another commit for that epoch comes first in the log. Decrypted and then dropped, it would no longer open when the log brings it (`SecretReuseError`).
- Every applied commit (`Incoming::Commit`) names the device that made it and the devices it added and removed, so every device can show who added which device.
- A device leaves by being removed by an admin. A device cannot remove itself: an MLS commit never removes its own sender.
- A removed admin's key stays in the list but no longer counts, and the next add drops it from the list in the same commit. So a device paired again with the keys it had (a copy of its save, say) is an ordinary device until an admin makes it one again.
- With every admin device lost, nothing can be added to the group again: the owner starts a new group on a new device, restores stored data with the recovery secret, and pairs the other devices again. Start it promptly when a lost device was the only admin: nothing can remove it, so it keeps reading every message the others send until they move to the new group.

## Saving a device

A `Member` lives in memory; `save()` writes everything it needs after a restart, private keys included, and `load()` reads it back. `tests/persist.rs` holds these promises.

- **Damage is refused, never a crash.** A save ends with the SHA-256 of everything before it, and `load()` checks it before reading anything, so a partial write or a bad sector gives `BadSave`. A save that matches its digest but holds values OpenMLS cannot read (written wrong, or forged) is refused too: OpenMLS's storage unwraps what it reads and panics, and `load()` turns that into `BadSave`. Some such saves load and only panic later, when OpenMLS reads more of its storage; every call that reaches that storage turns the panic into `Damaged`, and the device then refuses every call that reads or changes the group or its keys, `save()` included, so a half-changed state is never written over a good save; only `signature_key()`, which is public, still answers. A panic caught this way is printed as where it happened only, not with its message, which can quote stored bytes, and a failed write of that line is ignored, as the default hook does, so a closed pipe or a full disk behind stderr cannot turn the refusal into an abort; panics anywhere else still reach whatever hook was set before. hm-seal puts its hook in on its first call, so an app that sets its own hook should do so before then: a hook set later replaces hm-seal's, and caught panics then reach it with their message. A seeded test damages 4,000 saves and checks for both. (On WebAssembly a panic cannot be caught: the digest still refuses accidental damage, but a forged save that matches its digest makes `load()` throw `RuntimeError: unreachable`, not a `SealError`. A web caller treats any error from `load()` as a refused save; whether the module goes on working after such a trap is not something wasm-bindgen promises.)
- **The save is the device.** Keep it where only the device's user can read it (a file of mode 600, the Keychain), or seal it under a platform key store where there is one. Anyone holding a copy, together with the ciphertexts the relay forwards, can process later commits exactly as the device does after a restart, and keeps reading until the device is removed from the group: hm-seal has no self-update of a device's own keys yet.
- **An old save is a key.** A save taken before a message still decrypts that message after it has been handled. So replace the save atomically (write a temporary file, fsync, rename over the old one) and keep no backups or older copies.
- **Save after every call that changes the group or its keys** (`key_package`, `create_group`, `join`, `add`, `remove`, `seal`, `handle`, `handle_application`). A device restarted from an older save reuses a generation the others already consumed, and they refuse its next message (`SecretReuseError`).
- A `FrameOpener` is not saved: after a restart it starts with an empty replay window for the current epoch.
- The format depends on how `openmls_memory_storage` lays out its keys. Upgrading OpenMLS needs a test that loads a save written by the previous version.

## Python

`python/` is the binding (PyO3, abi3, Python 3.10 and later): `Member`, `FrameSealer`, `FrameOpener`, `DataKey`, and the exceptions `SealError` (a `ValueError`), `Removed` and `WrongDevice`. `handle()` returns `("application", sender, bytes, sender_key)`, `("commit", epoch, by, added, removed)` or `("refused", epoch, by, added, removed)` (signature keys; the last two lists); `handle_application()` returns the same for an application message and raises `SealError` for anything else. The exceptions include `NotAdmin`. Bytes go in and come out as `bytes`; each object can be used from any thread. A leaf index is reused after a removal, so the room device decides commands by `sender_key`.

```
python -m venv .venv && .venv/bin/pip install maturin pytest
VIRTUAL_ENV=$PWD/.venv PATH=$PWD/.venv/bin:$PATH maturin develop -m python/Cargo.toml --locked
.venv/bin/python -m pytest python/tests
```

One test needs commits that break the admin rule, which the binding cannot make. The `refused_fixture` example writes them, freshly each time (OpenMLS refuses an added device's key package once its lifetime is over), and `HM_SEAL_REFUSED_FIXTURE` names its directory; without it that test fails rather than skips:

```
cargo run --example refused_fixture --features test-support --locked -- /tmp/hm-seal-refused
HM_SEAL_REFUSED_FIXTURE=/tmp/hm-seal-refused .venv/bin/python -m pytest python/tests
```

## WebAssembly

`wasm/` is the binding for the browser (wasm-bindgen 0.2.130): the same four classes, with `Uint8Array` in and out, `handle()` returning `{kind: "application", sender, senderKey, bytes}` or `{kind: "commit" | "refused", epoch, by, added, removed}` (`handleApplication()` returns the first and throws a `SealError` for anything else), and refusals thrown as an `Error` named `SealError`, `Removed`, `WrongDevice` or `NotAdmin`. Bytes are taken only from a `Uint8Array` (a Node `Buffer` is one); a string, an array or anything else is refused with `SealError`. Left to wasm-bindgen's own glue, a string would be copied character by character, most of them to 0, so a frame sealed with the metadata "camera-a" would have opened with "camera-b". Randomness comes from `crypto.getRandomValues`, and OpenMLS reads the clock through `web-time`. The `wasm` profile builds it for size: 1.76 MB, 517 KB gzipped (measured on the wasm-bindgen output).

```
cargo build -p hm-seal-wasm --target wasm32-unknown-unknown --profile wasm --locked
wasm-bindgen --target web --out-dir wasm/pkg-web target/wasm32-unknown-unknown/wasm/hm_seal.wasm    # for the page
wasm-bindgen --target nodejs --out-dir wasm/pkg-node target/wasm32-unknown-unknown/wasm/hm_seal.wasm  # for the tests
HM_SEAL_PYTHON=.venv/bin/python HM_SEAL_REFUSED_FIXTURE=/tmp/hm-seal-refused node --test wasm/tests/binding.test.mjs
```

The tests include a Python device and a browser exchanging a message and a frame in both directions, so they need the Python binding installed in `HM_SEAL_PYTHON`, and the refused commits in `HM_SEAL_REFUSED_FIXTURE` as for Python; without either, its test fails rather than skips. A page can only be as trustworthy as the server that sends its code: nothing in a browser today checks that the script and this `.wasm` are the published ones.

The Swift and Kotlin bindings come next.

## Dependencies

`cargo deny check` (in CI) checks advisories, licenses, sources and wildcard versions of the shipped tree (every crate of the workspace, bindings included); `deny.toml` records the three ignored advisories and why. Licenses are MIT, Apache-2.0, BSD, ISC and Unicode, plus MPL-2.0 for hpke-rs, hpke-rs-crypto and hpke-rs-rust-crypto (pulled in by openmls_rust_crypto): file-level copyleft, compatible with Apache-2.0 and with closed apps. An app that ships this has to say where those crates' source is (https://github.com/celabshq/libcrux).

# Notice

The `ua.emergencysky.alerts.osnma` package is a Kotlin port of
[galileo-osnma](https://github.com/daniestevez/galileo-osnma) by Daniel Estévez,
used under the Apache License, Version 2.0 (upstream is dual-licensed
MIT OR Apache-2.0; this port takes the Apache-2.0 option). The license text is
in `LICENSE-APACHE` next to this file.

- Upstream repository: https://github.com/daniestevez/galileo-osnma
- Ported from commit `b6c337b3d559b22edd7fa45fb5c4ee93c962c533`
  (crate `galileo-osnma` 0.11.6, crate directory `galileo-osnma/src`)

## Modifications

The upstream Rust source was modified: it was ported to Kotlin for Android
(minSdk 26) by the Emergency Sky team. Main changes against upstream:

- Rust crates (`p256`, `p521`, `sha2`, `sha3`, `hmac`, `cmac`, `aes`, `bitvec`)
  are replaced by `java.security` / `javax.crypto` plus a Kotlin SHA3-256
  (Keccak-f[1600]) and a CMAC-AES-128 built on `AES/ECB/NoPadding`.
- The generic `StaticStorage` sizes are fixed to upstream's `FullStorage`
  (36 satellites, 13 subframes of navigation data, 12 subframes of MACKs).
- `log` calls are replaced by counters and a ring buffer of recent events
  exposed as `Osnma.stats` and `Osnma.events`.
- Inputs that make upstream panic (DSM-KROOT or DSM-PKR whose size does not fit
  the declared key or signature, CMAC with a non-128-bit key, a KROOT TOWH
  beyond the week) are reported as verification failures instead.
- `PubkeyStore::revoke` upstream clears `current` when the `next` key is
  revoked; the port clears `next` and keeps the "next implies current"
  invariant that upstream asserts.
- An adapter for Android `GnssNavigationMessage` Galileo I/NAV pages
  (`splitAndroidGalileoInav`) and the operational OSNMA material
  (`OsnmaKeys`) were added.

## Cryptographic material and test vectors

The Merkle tree root and public key in `OsnmaKeys.kt` are public OSNMA
material published by the European GNSS Service Centre, taken from the
`custom_run/OSNMA_MerkleTree.xml` and `custom_run/OSNMA_PublicKey_2.xml` files
of [OSNMAlib](https://github.com/Algafix/OSNMA). The end-to-end tests read the
GSC OSNMA test vectors as redistributed by OSNMAlib; they are downloaded at test
time and not stored in this repository, except for a four-subframe excerpt of
`configuration_1` used as a test fixture.

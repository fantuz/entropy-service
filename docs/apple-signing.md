# Apple signing and notarization

How Entropy Service signs and notarizes its Mac downloads, which credentials
that takes and how to replace them. It also records a review of the release
path on 27 December 2026 against the checklist in
[issue #223](https://github.com/fantuz/entropy-service/issues/223).

For checking a download, see [Verify a macOS release](macos.md#verify-a-macos-release).
For the jobs around signing, see [CI and releases](ci.md#parallel-validation-and-archive-provenance).

## The certificate is a team identity

A **Developer ID Application** certificate identifies the developer team,
not one app. Entropy Service uses one identity for everything it signs: the
two app bundles, the two command-line tools inside and beside them, and the
disk image. Each has its own code identifier. A separate certificate and key
pair per project is allowed and gives independent revocation, but Apple does
not require one and it is not an app registration.

Signing and notarization use different credentials:

| Purpose | Credential | Used by |
| --- | --- | --- |
| Signing | The Developer ID Application certificate with its private key, as a password-protected `.p12` | `codesign`, through a temporary keychain |
| Notarization | An App Store Connect API key: issuer ID, key ID and the `.p8` private key | `notarytool` |

Neither private key belongs in the repository, a cache, an artifact, a
receipt or a log. [`check_credential_files.py`](../scripts/check_credential_files.py)
rejects tracked identities and keys.

## Secrets and their encoding

The seven secrets live in the `apple-signing` environment of the repository.
The names are public; the values are not.

| Secret | Content | Stored as |
| --- | --- | --- |
| `APPLE_CERTIFICATE_P12` | Certificate and private key | **Base64 of the binary `.p12` file** |
| `APPLE_CERTIFICATE_PASSWORD` | Password of that file | Plain text |
| `APPLE_SIGN_ID` | SHA-1 fingerprint of the certificate, 40 hexadecimal digits | Plain text |
| `APPLE_TEAM_ID` | Team identifier, 10 characters | Plain text |
| `APPLE_API_ISSUER` | App Store Connect issuer ID | Plain text |
| `APPLE_API_KEY_ID` | App Store Connect key ID | Plain text |
| `APPLE_API_KEY_P8` | API private key | **Base64 of the `.p8` file, or the PEM text itself** |

[`apple_signing_lib.sh`](../scripts/apple_signing_lib.sh) enforces the two
encodings before a keychain exists or any host is contacted:

- The `.p12` value must decode from Base64 to a file that starts as a
  PKCS#12 file does.
- A `.p8` value that starts with `-----BEGIN PRIVATE KEY-----` is used as it
  is. Any other value must decode from Base64 to such a PEM key. A raw PEM
  key is never passed through a Base64 decoder.
- A refusal names the secret and the expected form, never a value.

To produce the Base64 forms on a Mac:

```sh
base64 -i DeveloperID.p12 | pbcopy
base64 -i AuthKey_KEYID.p8 | pbcopy
```

## Where the secrets can be used

- The environment requires a reviewer and allows only listed tags. Each
  release tag is added to the list separately before its run is approved.
- The environment has one reviewer, the project owner, who also creates
  release tags. The approval is a deliberate checkpoint before credentials
  are released; it is not review by a second person.
- Only one step of one job names the secrets: `Require Developer ID, Apple
  acceptance and two verified app tickets` in
  [`release.yml`](../.github/workflows/release.yml). Checkout, Python setup,
  the artifact download and the upload run without them. A
  [workflow test](../scripts/test_ci_workflows.py) fails if another step
  receives one.
- Inside that step, [`apple_keychain.sh`](../scripts/apple_keychain.sh)
  refuses anything but the verified release tag of this repository, then
  removes the `.p12`, its password and the `.p8` from the environment before
  it runs a tool that does not need them. The signing program inherits only
  the certificate fingerprint, the team identifier and the keychain path.

## Order of a release

1. Each architecture is built and tested without credentials.
2. After approval, the signing job creates a temporary keychain with a random
   password, imports Apple's Developer ID G2 intermediate (checked against a
   pinned SHA-256) and the `.p12`, and limits the key to Apple's signing tools.
   The keychain is added in front of the user's keychain search list, and the
   list is put back when the step ends.
3. [`notarize_macos.py`](../scripts/notarize_macos.py) signs from the inside
   out: each command-line tool first, then the app that contains a copy of it,
   with the hardened runtime and a secure timestamp. It never signs with
   `--deep`; `--deep` appears only in verification.
4. The signed apps and tools are submitted together with `notarytool --wait`.
   After `Accepted`, each app is stapled and validated. The ZIP is created
   only after stapling, because a ZIP cannot carry a ticket. The disk image is
   built from the stapled apps, signed, submitted separately, stapled and
   validated.
5. The same job extracts the finished ZIP and TAR.GZ again and repeats the
   signature, requirement and ticket checks on those bytes. It runs no
   packaged program.
6. The keychain is deleted and the temporary folder removed when the step
   ends, whether it succeeded or failed.
7. Jobs without credentials then check the same files natively on Intel and
   Apple Silicon: strict `codesign`, `stapler validate`, Gatekeeper
   (`spctl`), architecture, bundle contents, version, and a launch through
   Launch Services. The Apple Silicon package is also opened on macOS 26.
   Publication follows only if all of them pass.

Apple's acceptance of one release proves nothing about the next. Each release
needs its own accepted submissions, tickets and Gatekeeper checks.

## Evidence that is kept

Each `_gui.json` receipt records the source revision, the SHA-256 of the
build input and of every final file, the code directory hash and SHA-256 of
each executable, both Apple submission IDs and their `Accepted` status. It
holds no key, password, secret value or keychain.

The receipt does not record who signed. For v2.17.0 and v2.18.0 the published
files themselves show, on both architectures:

| | |
| --- | --- |
| Team identifier | `Z5RR42UDV5` |
| Certificate | Developer ID Application, issued by Developer ID Certification Authority G2 |
| Certificate SHA-256 | `1D391F89BA195CDBA4C49E2FD32F697EF97C773840F5F7A0C9F39D51C0A33138` |
| Valid | 24 December 2026 to 23 January 2028 |

On a Mac, `codesign --display --verbose=4` on a downloaded tool or app prints
`TeamIdentifier=Z5RR42UDV5`. A different team identifier means the file was
not signed by this project.

## Expiry, revocation and rotation

- **Expiry.** The current certificate cannot sign after **23 January 2028**.
  Releases signed before then keep working: Apple states that software
  signed while the certificate was valid can still be downloaded and run
  after it expires ([Developer ID](https://developer.apple.com/support/developer-id/)).
  Every signature here carries a secure timestamp, which is what shows when
  it was made.
- **Revocation.** Revoking the certificate is different: software signed with
  a revoked certificate can no longer be installed or launched
  ([Create Developer ID certificates](https://developer.apple.com/help/account/create-certificates/create-developer-id-certificates)).
  Revoke only if the private key may have been exposed. Do not revoke the old
  certificate as part of a routine renewal.
- **API key.** The App Store Connect key is revoked and replaced in App Store
  Connect. It has no effect on files already notarized.

To replace a credential:

1. Create the new certificate, or the new API key, in the developer account.
   Reusing the team identity is fine; a new key pair is a choice, not a need.
2. Export it and update the secrets in the `apple-signing` environment in the
   encodings above. A new certificate changes `APPLE_CERTIFICATE_P12`,
   `APPLE_CERTIFICATE_PASSWORD` and `APPLE_SIGN_ID`. A new API key changes
   `APPLE_API_KEY_ID`, `APPLE_API_KEY_P8` and possibly `APPLE_API_ISSUER`.
3. Update the certificate table above with the new SHA-256 and dates.
4. The next release is the test. A wrong encoding stops in the first seconds
   of the signing step with a message naming the secret. A wrong password,
   a fingerprint that does not match the `.p12` or a refused API key stops
   before anything is signed.

## Review of 27 December 2026

The checklist came from related work on another project. This is what the
scripts, the environment and the published v2.17.0 files showed.

| Checklist item | Finding |
| --- | --- |
| The certificate is a team identity | **Met.** Nothing assumed a certificate per app. It was not written down; it is now. |
| Signing and notarization credentials are separate | **Met.** |
| The secret encoding is defined and tested | **Was a gap, fixed here.** Both values were passed through a Base64 decoder unchecked and the expected form was documented nowhere. A raw PEM key would have failed later with an unrelated error. The contract is now documented, enforced first and tested. |
| Protected environment, reviewed tags, secrets only in the signing step | **Met**, with the single-reviewer limit described above. |
| Temporary keychain, removed on success or failure | **Met.** |
| Do not replace the user's keychain search list | **Was a gap, fixed here.** The step replaced the list and never restored it. It now adds its keychain in front and restores the list on exit. |
| Sign from the inside out, hardened runtime, timestamp, never `--deep` | **Met.** |
| Notarize the final candidate with `notarytool --wait`; staple the app or disk image; create the ZIP after stapling | **Met.** |
| Reopen a fresh archive and verify identities, tickets, Gatekeeper, architecture, files, version and launch | **Met before publication**, on the run's own files. **Partly met afterwards:** the pull request that points Homebrew at a release installs the published Intel TAR.GZ and disk image on a Mac and checks their checksums, signatures and tickets ([#227](https://github.com/fantuz/entropy-service/pull/227) for v2.17.0). **Open:** the published Apple Silicon files, Gatekeeper and a launch are not repeated after publication. |
| Keep public evidence, never private values | **Partly met.** **Open:** the receipt has no certificate fingerprint or team identifier. They are recorded above for v2.17.0. |
| Negative tests | **Met**, see below. Encoding and cleanup tests were missing and are added here. |
| Expiry, revocation and rotation are documented | **Was a gap, fixed here.** |

The published v2.17.0 files were also inspected without Apple's tools: the
checksums match, every executable in both TAR.GZ files and both Finder ZIPs
carries a Developer ID signature for the team above with the hardened runtime
and a timestamp, each app holds a stapled ticket, and each executable matches
its receipt. That inspection cannot evaluate Gatekeeper; the release jobs did.

### Negative tests that guard the path

| Failure | Test |
| --- | --- |
| Wrong revision, version or CPU | `test_notarize_macos.py`: `test_reject_wrong_cpu_commit_or_version_before_signing` |
| Altered input or wrong hash | `test_notarize_macos.py`: `test_reject_altered_inputs_before_signing`; `test_native_release.py`: `test_payload_corruption_rejected` |
| Malformed or mismatched secret encoding | `test_apple_keychain.py`: `test_wrong_encodings_are_refused_before_a_keychain_or_any_host` |
| Missing or wrong nested signature | `test_native_release.py`: `test_macos_rejects_incomplete_or_malformed_signed_identities`, `test_macos_rejects_a_swapped_signed_binary_after_zip_hash_is_updated` |
| Unexpected files or links | `test_build_macos_apps.py`: `test_reject_missing_duplicate_or_linked_inputs`; `test_native_release.py`: `test_extra_payload_and_alias_mismatch_rejected`, `test_signed_portable_rejects_changed_missing_or_unsafe_cli_with_updated_digest` |
| Apple does not accept, or a ticket is missing | `test_notarize_macos.py`: `test_rejection_and_lost_ticket_leave_no_release_files` |
| Damaged disk image or archive | `test_macos_disk_image.py`: `test_disk_must_contain_the_same_apps`, `test_mount_is_read_only_and_detaches_even_on_rejection` |
| Cleanup after any failure | `test_apple_keychain.py`: `test_every_later_failure_still_removes_the_keychain_and_restores_the_list` |
| Secrets reaching another step or the signing program | `test_ci_workflows.py`; `test_apple_keychain.py`: `test_accepted_encodings_reach_the_signer_without_private_values` |

`test_apple_keychain.py` runs the real step against stand-in tools, so it
needs no identity and contacts nobody. On the hosted Macs it also runs the
encoding and search-list helpers against the real macOS tools.

### First release with the changed step: v2.18.0

v2.18.0, published on 28 December 2026, was the first release signed with the
encoding checks and the restored search list. Both signing jobs passed them
with the stored secrets unchanged, and Apple accepted all four submissions.
The published files show the same team and certificate as v2.17.0.

Two things about approvals showed up. Re-running a job that never reached a
runner costs no Apple submission, but when that job is a signing job the
`apple-signing` environment asks for approval again. And a release page made
by hand as a pre-release before the files exist is filled in and published by
the release job, but GitHub does not move **Latest** to it; set that on the
release page afterwards.

### Still open

- After publication, the same check of the downloaded Apple Silicon files,
  with a Gatekeeper assessment and a launch. Only the Intel downloads are
  installed and checked today, by the Homebrew pull request.
- The signer's team identifier and certificate fingerprint in the receipt.
- One universal download signed once, as proposed in issue #223. Today each
  release needs four accepted submissions.

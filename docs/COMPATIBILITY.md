# Protocol compatibility and release records

| Interface | Observed server | Evidence |
| --- | --- | --- |
| [Account session](ACCOUNT.md) | Grappa 1.7.0 · protocol 68 | Channel and private receipt confirmed. One restart failed. |
| [Selected window](SESSION.md) | Grappa 1.6.4 · protocol 63 | [Earlier smoke tests](LIVE_TESTS.md) covered controls, reconnect and history on a different build. |

These observations apply only to the tested workflows. No Grappa revision
has completed release qualification. See the [release checklist](../ROADMAP.md).

## Account workflow observation

On 2026-12-26 an owner-authorized deployment reported Grappa 1.7.0,
protocol 68, minimum 1. The owner identified the official release. The
[upstream v1.7.0 tag](https://github.com/vjt/grappa-irc/releases/tag/v1.7.0)
resolves to `494ebc930a306fe9aaa49c83abcc84eb7a888d32`. This is an
operator attestation, not a binary measurement. The documentation baseline
and Gin protocol declaration below remain unchanged.

The deployment sent a cached joined state on a channel subscription.
After the dispatcher change, the locally staged production CLI authenticated
with a hidden terminal prompt and loaded the account's existing channels.
The initial network attachment and channel joins were performed separately
through the service API. The CLI sent one channel message, opened a query
through the network FIFO and sent one private message. Both appeared in the
local logs and the operator confirmed receiving both. No payload, account
identifier, host, channel name or credential is included in this record.

The first restart returned failure with both messages still on disk.
A separate read-only diagnostic build completed initial history and a
same-root restart with both messages present, then exited cleanly.
The original failure remains unexplained. This evidence does not establish
reliable restarts, live reconnect after link loss, encrypted messaging or
general delivery guarantees. See [local checks and remaining gates](ACCOUNT.md).

## Current status

- Active documentation baseline: Grappa `87daa4cca9b41fbd6c5f93cb40d6848193f425f9`.
- Captured upstream protocol: 63; captured upstream server minimum: 1. These
  describe the pinned upstream revision, not the gin declaration.
- Connected gin and credential-import declaration: `C=36`; required server
  floor: `R=36` for the [receive subset](PROTOCOL.md), including `dm_with`.
  This is not a promise of every feature through 36; native APIs retain explicit
  caller policy.
- Earlier selected-window deployment: Grappa 1.6.4/protocol 63/minimum 1.
  The owner identified upstream release `v1.6.4`, resolved to commit
  `874d804dde0a95e7f1be3ddc7c954989c35311da`. Deployment linkage is owner-attested.
- Isolated REST/TLS and account authentication APIs: local HTTP/HTTPS fixtures
  only, including bounded JSON, private credentials and [HTTP discovery with
  gated authentication](DISCOVERY.md) and [owned topology snapshots](TOPOLOGY.md);
  REST query inventory remains unknown without a user-topic snapshot, and no
  general live-version guarantee is claimed; composed CLI evidence is recorded
  separately in [LIVE_TESTS.md](LIVE_TESTS.md). Isolated WebSocket acquisition is in
  [CONNECT.md](CONNECT.md). See [authentication scope](AUTH.md).
- The [connected startup owner](SESSION.md) composes verified HTTPS discovery,
  stored-origin and account-identity checks, `/boot`, and root-first WSS
  subscriptions and selected-window plaintext projection. It also handles
  FIFO sending and controls, liveness and bounded recovery.
- Isolated [Phoenix v2 TEXT codec](PHOENIX.md): source-derived golden frames,
  explicit-message fragment collection and reply/reference fixtures only;
  stricter local reference/object-payload policies are documented there.
  The codec itself performs no RFC6455 handshake, subscriptions or liveness;
  the separate native connection API owns those transport operations.
- Published beta/stable releases: **none**.

The implemented connected floor `R=36` in [PROTOCOL.md](PROTOCOL.md) is a policy
choice, not a live compatibility guarantee. Preserved documentation and passing
local fixtures do not establish live Grappa interoperability or chat delivery.

The full client document and upstream license are kept in the
[versioned snapshots](upstream/grappa/README.md), with provenance and checksums.
The active pointer describes the reference being developed against; it does not
claim support for every field or version in that document.

## Policy

- Pin documentation by full upstream commit, not a branch name or moving tag.
- Keep copied upstream files byte-for-byte unchanged and retain their license.
- Follow upstream deliberately through PRs that review wire changes, update
  fixtures and feature floors, and pass the required CI gate.
- Add a new snapshot rather than overwriting a retained one. Git history and
  release tags preserve earlier states; retained directories also allow offline
  comparison within a current checkout.
- Prefer compatible feature/version comparisons, not exact version equality.
  Test the declared minimum and newer revisions before making support claims.
- Do not raise a feature floor merely because a documentation baseline advanced,
  or claim old-server support solely because a socket accepted a declaration.
- Do not publish a beta until roadmap acceptance criteria have actual evidence.
  No fake release tag or runtime qualification is introduced by this snapshot.

## Required record for each future release

Add a release-specific entry in this file in the release PR, before tagging:

- Gin release tag and code revision being released.
- Active documentation snapshot revision and manifest path.
- Gin's implemented client declaration and minimum required server protocol.
- Feature-specific floors, implemented subset and intentional exclusions.
- Exact tested Grappa commit(s), corresponding protocol/minimum values, and
  relevant configuration, with secrets removed.
- Test commands, fixture revisions, platform results and CI run identifiers.
- Opt-in live REST/Phoenix interoperability evidence: authentication, user-topic
  joins, incoming/outgoing messages, reconnection/history and unsupported E2EE
  handling. Mark untested cases explicitly; mocks are not live-server evidence.
- Known limitations, upgrade implications and any compatibility regression.

Release source archives must include the snapshot, original upstream license,
manifest, current pointer and this compatibility record. The existing source
archive workflow uses tracked Git content; it does not fetch upstream during a
build. Checksums identify bytes, not a cryptographic endorsement of upstream.

## Release entries

No releases yet. Do not replace this statement with an inferred support matrix;
add entries only when a release has real qualification evidence.

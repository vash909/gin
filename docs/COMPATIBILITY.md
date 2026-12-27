# Protocol compatibility and release records

| Interface | Observed server | Evidence |
| --- | --- | --- |
| [Account session](ACCOUNT.md) | Grappa 1.7.0 · protocol 68 | Channel and private receipt, gap recovery and same-root restarts observed. Earlier startup failures remain unexplained. |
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
The original failure remains unexplained.

## Account recovery follow-up

On 2026-12-27 the same authorized deployment reported version 1.7.0,
protocol 68 and minimum 1. Testing used separate private roots, verified TLS
and the account CLI. Only one new channel message was authorized and sent.

| Step | Observation |
| --- | --- |
| Interrupt the idle client socket | The earlier build exited on transport I/O failure. A clean WebSocket close exercised a different path in the local fixtures. |
| Retry with bounded history recovery | An initial launch exited before the send. On the next run the operator suspended the client, shut down only its socket and submitted one marker through the service API. HTTP returned 201. |
| Resume the same process | A new socket appeared and the marker reached the log once. All earlier log prefixes and inodes survived. A restart appended a second local copy without a second send. |
| Retest with checkpoint advancement | A fresh root loaded the existing marker once. After a second socket interruption, the marker count stayed at one and all three conversation logs were unchanged. |
| Restart on that root | The installed CLI exited cleanly and four successive launches left all three logs unchanged. Each prompted again. |

The intermediate installed binary that recovered the marker had SHA-256
`f752d26d644711cee75811a5059687cd47bca25ce90fe7481b33d261bc740c1e`.
The checkpoint retest used
`6ab2fc7fc2d9f47785bfac38badb2a4d1b581342cf88a80197425976b289b830`.
These identify local test builds before final review. The later change to
the error result on a failed progress lookup was outside those runs.

The transport and checkpoint regressions were reproduced independently.
Neither explains the earlier intermittent startup exits. Gin now reports
the failing phase without exposing response bodies or credentials. A
successful restart cannot establish exactly-once delivery. Live testing
did not cover encrypted traffic, arbitrary topology changes or repeated
connection losses within one session.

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

# Dynamic account FIFO routing and lifecycle (18.4.4)

The account invocation (`gin SERVER USER`) now reads a new query's actual FIFO
after subscription, resources, focused history and its guarded LIVE handoff
succeed. Existing parser slots and partial records remain in place. The
[18.4.3 admission contract](DYNAMIC_ADMISSION.md) still defines proposal ownership,
deadlines, bounds and overlap fences; an open FIFO alone is not readiness.

## Routing and input authority

Each parser slot has one stable registry destination. Network FIFOs accept
explicit `/join CHANNEL`, `/part CHANNEL` and `/query NICK`. Window FIFOs accept
plaintext SEND, `//` literal slash escaping and those same closed commands.
Controls use that FIFO's registry network, while SEND uses its original wire
target/role. Filenames, incoming DM source topics and command arguments never
replace the selected network or impersonate a new destination. Network FIFO
text has no implicit message destination. The exact grammar and bounds remain
in [CONTROL.md](CONTROL.md) and [INPUT.md](INPUT.md).

One bounded parser step per descriptor uses a rotating cursor. Before every
read, the owner services/drains WSS and requires current READY, an actual
receive-drained observation, no owned queued frame, no pending proposal or
admission, and current dispatch authority. A partial TEXT message or exhausted
transport quantum defers all parser reads. A new-query parser also requires its
current history-handoff guard. This is a local observation, not an atomic
server cut or proof against events arriving later.

Synchronous SEND/JOIN/PART remains outside callbacks, servicing bounded WSS,
heartbeats and old output during HTTP waits. QUERY retains its original bounded
command/operation allowance and actual Native receipt. No following record,
including a prefetched record in the same parser, can pass a pending operation.
Inventory encountered during HTTP first unwinds that operation; the owner
retains its real result and resolves the exact proposal before further input.
A queued but unsubmitted QUERY from a newly suspended window is refused locally
and retains its unsubmitted ID without inventing a Native terminal result.

## Supported lifecycle

Grappa can send a [channel snapshot](PROTOCOL.md) immediately after a
subscription. Gin treats one matching `joined` snapshot per channel and
receive epoch as metadata only. The current join reference, network, channel,
four-field shape and existing joined window must agree. It cannot append to
the log, resume suspended input or create a new destination. A duplicate,
missing reference or conflicting state fails closed.

Authenticated, current user-topic lifecycle for an existing joined channel has
separate effects on output and input. `window_pending`, `window_invited`,
`join_failed` and `kicked` suspend that channel's parser. A valid `joined`
restores eligibility; invite dismissal alone does not grant authority. The
checked lifecycle record is appended without a history ID or anchor promotion.
Other windows remain serviced, and existing paths, descriptors, bytes and
parser buffers are retained. The controlled cold/focused history compositions
apply these same changes while fetching history.

Grappa can replay failed, kicked and invited states on the user topic for
channels absent from the joined inventory. Gin accepts those validated events
for a known network without creating a local window or granting input authority.

PART conservatively suspends a known target channel before its preflight and
again after its actual terminal result, including failure/uncertainty. A
`joined` processed during PART cannot authorize later input using pre-PART
membership evidence. Only a subsequent qualified lifecycle transition resumes
that window. Neither PART 202 nor JOIN 202 means membership; no filesystem
deletion, reconstruction or permission repair occurs. There is no invented
`parted` event. A SEND interrupted by its window's suspension retains its
actual uncertain/not-attempted result and is never resubmitted. Other windows
can continue. Untouched queued records become eligible only after authority
returns; an already admitted mutation never re-enters the queue.

Query additions still require full authoritative inventory and focused history.
Query removal/rebinding, new channel projection, channel-set replacement,
network attachment/detachment and own-nick rebinding remain unsupported and
stop explicitly. JOIN/PART for an unknown channel can obtain a real control
receipt, but acceptance creates no local window. Encrypted/invalid/stale data
continues to fail closed. Unknown harmless event kinds retain their ordinary
ignore policy; recognized unsupported topology changes are not ignored.

Malformed or unsupported FIFO records now end the account with failure before
any outgoing operation for that record. After releasing the root, the actual
CLI prints a fixed payload-free error. This replaces silent record rejection
in the earlier account candidate. Empty records remain harmless. Typed owner
results retain actual operation outcomes and rejection state; a private fixture
observer exposes receipts for qualification. The installed account CLI does
not publish per-operation success receipts or recipient-delivery claims.

## Recovery after a lost connection

An idle owner permits one retry for a peer close or transient transport I/O
failure. TLS, protocol, expiry, local failures and outstanding operations do
not gain a retry. The owner revalidates subscriptions and inventory, rebinds
the output descriptors and discards query handoffs tied to the old socket.
It repeats bounded history recovery for the startup plan, then rebuilds
focused history for dynamically added queries before reading their pipes.
Buffered live rows for those queries still count against admission limits.

The owner preserves the checkpoint of each destination independently.
Only a successfully appended row matching the final confirmed REST ID in
a drained batch advances it. Interrupted publication can leave ambiguous
output. No outgoing operation is replayed.

## Evidence

`tests/test_account_dynamic_fifo.py` uses the real production account CLI and
verified synthetic loopback HTTPS/WSS. An exact bounded request ledger checks
method, original target, body and bearer placement. Private observer cases run
the same CLI/owner/transport and publish only numeric actual receipts. Evidence
includes:

- New FIFO bytes remain unread during held history, then SEND reaches the new
  target while old LIVE and old FIFO SEND continue under the same held root.
  An old partial SEND survives addition and reaches the server with its exact
  combined body, proving its parser was not rebuilt.
- Buffered literal slash SEND, JOIN/PART and new-window QUERY use one monotonic
  operation sequence. A pending QUERY plus a second inventory/history episode
  blocks the following prefetched SEND until the new scope becomes ready.
- A separate nonblocking private gate returns BUSY before Native admission.
  Real authenticated KICK then cancels the queued source-window command with
  UNAVAILABLE and its original unsubmitted ID. Actual unrelated/resumed SENDs
  proceed with later IDs and the server observes zero QUERY frames/replay.
  This seam qualifies local owner cancellation, not native scheduler behavior.
- KICK revokes one channel while unrelated service continues; a valid later
  JOINED resumes it without changing log inode. The same transition works
  during cold bootstrap and held focused history. Partial WSS revocation leaves
  network, cold-query and channel FIFO bytes untouched until authority resolves.
- JOINED during held PART and both terminal 202 receipts cannot authorize queued
  channel bytes. Only the later user-topic JOINED permits the next SEND.
- KICK during held SEND yields the actual uncertain result, services another
  window and later admits only the distinct queued next record, without resend.
  Rejected inventory during held SEND preserves a following descriptor's FIFO
  bytes and committed output while failing the unsupported replacement.
- Unsupported topology, wrong-source lifecycle and malformed/unsupported FIFO
  input fail explicitly without outgoing mutation or path reconstruction.

Mutation-cancellation fixtures accept EOF/TCP reset/SSL EOF/broken pipe only
while reading the exact already-cancelled mutation connection, after the parent
has independently observed its actual typed result or reaped failure. These
exceptions are not accepted on unrelated routes, unconfirmed cancellation or
timeouts; pure policy tests check those negative boundaries.

The unfiltered admission and FIFO fixtures run in the ordinary native,
component/account CLI and focused dynamic targets. Make graph tests enforce
exact registration and rebuild closure. `make check-account-dynamic-valgrind`
runs both fixtures locally with strict errors/leaks and the explicitly private
instrumented setup profile. No GitHub Valgrind job is added. Current-head
required compiler/platform/sanitizer CI and the native suite qualify the PR;
the actual commands/results belong in its description. See [account tests](ACCOUNT.md) for
the additional local reconnect, pressure, restart and installed CLI coverage.
Live compatibility and release approval remain open.

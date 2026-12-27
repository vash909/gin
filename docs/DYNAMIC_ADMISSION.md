# Serialized dynamic query admission (18.4.3)

The account executable (`gin https://… USER`) now composes the incremental
components in one synchronous owner. A current additive query inventory can
arrive spontaneously or after the network FIFO's explicit `/query NICK`.
The operation receipt and inventory are separate: an ACK alone creates no
window. The selected-window `gin connect` owner remains a separate path.

## Admission and ownership

The dispatcher emits an owned inventory proposal. Outside transport callbacks,
the owner explicitly resolves it against the current registry generation.
Only additive QUERY changes are supported. Existing indices, source mappings,
resources and parser state remain intact. Query removal, changed identity and
unsupported topology/encryption fail explicitly. Supported channel lifecycle
and current parser wiring are described in [18.4.4](DYNAMIC_FIFO.md).

New resources are prepared under the existing held root. Preparation can
precede the subscription ACK; open FIFO descriptors do not confer readiness.
The owner serially subscribes the new sources, validates the exact JOINED
mapping, admits dispatch, and fetches each new query's focused history. It
never fetches old history to accommodate an addition. Cold bootstrap retains
its immutable plan/topology even if an additive inventory arrives during HTTP.
Initial bounded LIVE can be queued while remaining cold JOIN replies arrive;
this exception closes when ordinary hot service starts and cannot extend
membership or cross epochs.

Typed new-query LIVE arriving on an already joined own-nick source before the
query ACK is captured under its validated destination. Other new-query rows
are also held while a selected scope recovers. No lifecycle record bypasses
history. Old traffic continues to append to its original destinations.

Metadata during focused HTTP returns the exact proposal and unwinds that
request before resolution. Owner-owned selected LIVE survives this unwind.
Only unfinished scopes resume; already recovered windows retain their immutable
overlap fences. A later additive generation explicitly revalidates the same
resource pointers, scope, epoch and admitted mapping before advancing each
fence's generation. Failed fences cannot be revived by restoring metadata.

One conserved 60-second allowance covers an additive admission batch, including
further proposals during the batch. One bounded `/query` command can wait for
heartbeat BUSY without admitting an operation; its original five-second
allowance covers submission and the Native reply. Already admitted mutations
are never retried. The owner takes actual terminal receipts before admission
and shutdown. Heartbeats use a 30-second interval and 10-second reply timeout;
the account owner permits [one guarded peer-close retry](ACCOUNT.md#recovery).

A completely appended recovery transfers its immutable baseline to a handoff.
The current-binding guard additionally requires Native READY, an actual
receive-drained observation and an empty owned queue before reporting the
new window ready. Baseline overlap is suppressed, changed content under a
baseline ID fails closed, and processing anchors remain independent of LIVE IDs.
The fixed fence does not retain all subsequent LIVE IDs or promise global
exactly-once delivery.

## Bounds and failure state

The existing registry/source limits bound total membership; owner bookkeeping
uses 64 fixed destination contexts. The Native owned queue retains at most
64 records / 2 MiB. Captured pre-recovery LIVE is capped at 512 scoped rows /
8 MiB across all unfinished windows; retained completed baselines share a
4096-row / 8 MiB cap. One focused recovery has its separate existing 8 MiB
reservation, including incoming/replacement pages and old traffic. HTTP wire
buffers, JSON decoding, render records and fixed Native/owner storage retain
their existing independent bounds. Pressure fails without eviction.

The returned owner result records admission phase, inventory generation,
new/ready/pending window counts, focused-history status and unresolved-proposal
ownership, in addition to existing receive/dispatch/output/cleanup results.
Cancellation or a failed stage tears down through one owner path: handoffs and
captured pages first, output, dispatcher, unresolved proposal, sinks, receiver,
then registry. The caller retains its root through return. Cleanup/quarantine
flags remain explicit; quarantine retains the receiver allocation. Existing
prefixes are preserved, and partial append/publication is not rolled back or
claimed transactionally recovered.

## Acceptance evidence and remaining boundary

During the recorded output fixture teardown phase, a reproduction attempt was described starting with `make .build/account_output_driver`, followed by `GIN_ACCOUNT_OUTPUT_DRIVER=.build/account_output_driver python3 tests/test_account_output.py`; this attempt is not guaranteed to reproduce the issue, and later passes of that command cannot establish its cause.

ROADMAP.md section 18.4.6 records an original output fixture teardown timeout, which is the available evidence for this issue; no original trace, log output, fixture code, timing information, stack trace, or resource-specific detail was supplied, so the specific resource involved, whether any run or fix occurred, and any root cause cannot be determined from the provided information.

`tests/test_account_dynamic.py` runs the actual account executable against
synthetic verified loopback HTTPS/WSS. Its exact HTTP/join ledgers demonstrate
focused new-scope requests without old refetch or reconnect. Cases cover cold
JOIN interleaving, inventory during cold bootstrap, pre-ACK own-nick LIVE,
explicit QUERY before/after ACK, batch/later-generation additions, metadata
during held HTTP, delayed overlap and continuing old-window writes. Two private
observer runs use the same owner/transport with a 50ms heartbeat policy to
prove heartbeat service during held QUERY, subscription and HTTP, plus actual
guarded handoff/result state.

A private cancellation seam raises the real CLI stop signal immediately after
reading one complete QUERY command, before its first submission. The returned
owner state retains that unsubmitted command's ID without a Native receipt.

Fault cases cover unsafe paths/output, unsupported removal/lifecycle/encryption,
subscription rejection, HTTP failure, REST/LIVE conflicts and cancellation
before ACK or during HTTP. They check preserved old inode/bytes, no premature
new append/checkpoint, retained root lease, orderly release, restored terminal
and absence of credentials from logs. Focused units additionally qualify
borrowed LIVE seeding, conflict/scope/count refusal and explicit generation
reconciliation with sticky failure. Existing 18.4.1/18.4.2 units retain their
resource, deadline/clock, pressure and partial-output evidence.

A server heartbeat reply may race orderly client shutdown. The fixture accepts
TCP reset only on the current WSS connection after the parent requested stop,
reaped a successful client and independently validated the completed output and
receipt assertions. Startup/authentication resets, SSL EOF, timeouts and
unverified stops remain errors; a pure policy test checks those boundaries.

The unfiltered fixture is registered in ordinary/component/account CLI checks.
Make graph tests verify its build closure and registration; local strict
Valgrind uses `make check-account-dynamic-valgrind`. GitHub CI does not execute
Valgrind. Required current-revision CI remains necessary before acceptance.

The strict local Valgrind target selects an explicit private
`instrumented-positive` setup profile: the observer includes the actual CLI
with longer per-request/join caps because Memcheck can exceed its ordinary
1500ms connect timeout before the first HTTP request. TLS/hostname/identity
verification, real I/O, owner deadlines and all fixture cases remain active.
Ordinary positive cases use the production executable and its original caps;
instrumented setup is not production timeout qualification. The profile and
wrapper are test-only, with no executable environment override.

The original 18.4.3 boundary reported logical readiness and LIVE output without
reading new-window input. [18.4.4](DYNAMIC_FIFO.md) now attaches the real stable
parser slot and rechecks authority before reads. The fixture still proves bytes
remain unread before subscription/history, then qualifies actual new input.
Filesystem presence alone is not usable input. The [account workflow](ACCOUNT.md) describes the
local reconnect and restart checks. Live qualification remains open.

# Focused new-query history and LIVE handoff (18.4.2)

This private component finishes one newly admitted QUERY's bounded history and
its guarded transition to ordinary LIVE projection. It builds on 18.4.1's
resources. It does not itself create an input parser, authorize live Grappa
traffic or declare the beta complete. The [18.4.3 serialized account owner](DYNAMIC_ADMISSION.md)
now composes it; [18.4.4](DYNAMIC_FIFO.md) connects actual new-window FIFO input.

## Recovery episode

The caller supplies the exact registry delta, generation, stable window index,
adopted topology, current joined receiver, dispatcher and output under one held
root. The component validates their binding before consuming queued work. It
fetches only that selected QUERY through fresh verified config, bound identity
and its focused AFTER route. Existing window history is not restarted. Every
HTTP wait services bounded WSS work outside curl callbacks and admits current
old QUERY/STATUS traffic to its original output.

The selected snapshot merges REST and LIVE using scoped persisted identity.
Equal consumed fields under the same ID become one row; conflicts fail the
episode. Identical IDs on different destinations remain independent. Old
records observed during the episode also retain bounded owned pages, so equal
repeats do not append twice and conflicting old content stops recovery. This is
an episode-local policy, not deduplication against all previously written logs.
Old page storage participates in the shared row/byte reservation and is freed
on every unwind. Reservations include incoming and replacement pages without
assuming deduplication will save space; there is no silent eviction.

Only a REST-visible drained batch is appended for the new QUERY. A short page
is not a server cut or native receive-drained proof. REST pagination, LIVE IDs,
processing anchors and user read cursors remain separate: a buffered LIVE ID999
cannot skip REST ID20. The standalone component preserves its supplied
baseline. Under the account owner, the append of the row matching the
final REST ID advances the selected checkpoint. Higher buffered live IDs
retain that value. The unknown-before flag survives. Append and checkpoint
publication remain separate operations.

Pending metadata always unwinds HTTP and returns the exact caller-owned
proposal, including same-generation replacements. It is never resolved or
silently adopted here. Keep it alive until dispatcher resolution or destruction
makes freeing it safe. Stop, deadline, backwards/failed clocks, pressure,
unsupported or invalid typed rows and output failures leave no successful
handoff. Typed dispatcher rejection retains the raw queue head; a conflict
between already validated rows may instead follow their consumption.

## Owned handoff and input admission guard

A successful result owns `retained` and records its actual episode generation,
last monotonic observation and borrowed resource identities. The caller either
frees that recovery or transfers it exactly once with
`gin_account_history_handoff_take`. Wrong-generation, incomplete, stopped,
cleanup-tainted, quarantined and pending results cannot transfer; allocation
failure leaves both owners unchanged. The handoff owns an immutable recovery
baseline and retains the same borrowed resources through its teardown.

The later serialized owner uses this sequence:

1. Check current authority with `gin_account_history_handoff_check(..., 0)`.
   It verifies the exact resource pointers, destination, generation, current
   scope/epoch, receiver identity, joined source mapping, dispatcher/output
   admission, pending metadata, stop and conserved monotonic clock. These are
   current owner metadata checks, not new HTTP, filesystem or authentication
   probes. The recovery deadline has ended; no hidden retry or fetch occurs.
2. Obtain a typed CURRENT JOINED LIVE row from the dispatcher. Classify it
   against the handoff: IGNORE suppresses an equal baseline row, CONFLICT
   rejects changed content under a baseline ID, and OK permits a new row only
   under the checked current binding. Keep the independent processing anchor
   when appending. Retain the fence for delayed overlap still in WSS buffers.
3. Before enabling/reading FIFO input, call the guard with `input_ready=1`.
   Besides current authority it requires an actual receive-drained observation
   and an empty owned queue. IGNORE means service/process pending work first,
   never permission to admit input. Binding, metadata, clock/stop failures and
   classified conflicts latch failure; merely restoring inputs cannot revive
   that handoff.

The resource FIFOs and dispatcher routing flags already exist before history;
they are not logical input readiness. These components never create or enable
an input parser. Only an OK guarded successful handoff supplies the prerequisite
for the owner to do so. The 18.4.4 owner now applies that guard to real parser
reads; readiness is not inferred from an open FIFO descriptor.

The fence has fixed bounded baseline storage and does not remember every later
unique LIVE row. It does not provide global, cross-restart or exactly-once
deduplication. It never feeds post-drain rows back into the closed recovery.
An epoch/scope change invalidates the binding. A global registry-generation
change is rejected pending explicit owner reconciliation: this API does not
silently adopt metadata, rebind an old fence, or mandate/refetch old history.
The 18.4.3 owner now supplies explicit checked reconciliation while preserving
unchanged old windows and their overlap baselines.

## Acceptance evidence

| Requirement | Evidence |
| --- | --- |
| Quiet first history and old LIVE during held HTTP | Original quiet `after=0`, held response, old output/checkpoint/FD/lease barrier, unsupported pre-drop and harmless metadata cases remain in the unfiltered native fixture. |
| REST/LIVE overlap, scoped IDs and cursor separation | Native `overlap` sends repeated selected ID10, selected/old ID103 and LIVE ID999 while HTTP is held; only four sorted selected rows append, REST cursor remains20 and processing anchor remains0/UNKNOWN. |
| Post-return LIVE handoff | Native `handoff` transfers the real result, requires the input guard, defers input while rows are queued, suppresses baseline ID10, appends new ID1001 once, rejects changed ID10 and proves that no subsequent input-ready guard succeeds. |
| Missing/invalid IDs | Five held-HTTP native cases use absent, null, zero, negative and string IDs; actual typed dispatch rejects before queue drop, selected output/checkpoint stay unpublished, old committed bytes/lease survive. |
| Old QUERY/STATUS traffic | Native `status` commits old query and STATUS notices during the selected HTTP request with independent scoped IDs, without old-history GETs. Duplicate old traffic and REST/LIVE conflicts have independent cases. |
| Pending metadata and ownership | Native same/changed proposals before fetch and during held HTTP return exact owned inventory without changing registry generation/adopted topology, issuing extra requests or subscribing another source. Dispatcher is destroyed before the unresolved proposal is freed. |
| Stop, clocks and bounded pressure | Deterministic `test_account_history_one` uses real topology/registry/resources/output/checkpoints/recovery, with private transport/clock seams. It covers stop before fetch, during controlled HTTP, between appends and before success; expired/advancing/backwards/failed clocks; page exhaustion; actual retained-old-page accounting; row/byte/identity pressure without eviction. |
| Output faults and ambiguity | The same unit exercises real unsafe old/selected output guards, a typed partial-prefix write seam and a typed post-publication failure backed by existing checkpoint pre/post-fsync faults. It preserves old bytes, descriptor/inode/flags/offset and child-probed root lease, refuses all failed handoffs and records actual prefix/publication outcomes without rollback/replay. |
| Transfer and stale authority | `test_history_handoff` checks immutable owned-view lifetime, allocation failure, unsuccessful/pending transfer refusal, generation relabelling refusal, scoped duplicates/conflicts and stale epoch/generation. The composed unit checks current binding, deferred queued input and sticky generation/metadata/stop/clock/destination rejection. |
| Portability and strict instrumentation | Both new C units are registered in ordinary/component and NDEBUG paths and a strict child-tracing Valgrind target. The complete native WSS fixture runs in ordinary and strict focused-history paths. Dependency-graph tests check exact unfiltered registration and transitive rebuilds. Required PR CI supplies current-revision GCC/Clang, genuine musl, native FreeBSD and ASan/UBSan evidence. Strict Valgrind evidence is obtained separately through the local script described in [development setup](DEVELOPMENT.md). |

The deterministic seams do not authenticate a receiver or qualify native TLS;
the loopback HTTPS/WSS fixtures cover that separate boundary. Neither covers
live Grappa deployment compatibility or recipient delivery. Required CI on the
final PR revision remains necessary before accepting this roadmap step.

The fixture retains worker phase/path diagnostics for cancellation failures.
A focused HTTP response write may report SSL EOF or TCP reset after the native
client has rejected the episode. Only that exact route, marked cancelled and
released after the parent has independently observed the typed rejection and
preserved output/checkpoint state, accepts those two close variants. The receipt
records the actual exception type and phase. Startup/authentication/WSS failures,
timeouts, unrelated paths and unconfirmed resets remain errors; pure policy
regressions enforce those negative boundaries.

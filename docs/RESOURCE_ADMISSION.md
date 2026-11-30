# Incremental resource admission (18.4.1)

This evidence concerns existing resource components, not the dynamic account
owner, subscription/history readiness, live Grappa qualification or a beta.
A serialized owner borrows one held root throughout admission and closes
checkpoint/output borrowers before sinks, registry and root. Existing paths
are never repaired or truncated to make admission succeed.

| Acceptance boundary | Offline evidence |
| --- | --- |
| Capacity | `test_account_output_hot --capacity` admits 60 real queries and checkpoints on one network up to 64 registry topics; the next proposal is rejected without changing old output/checkpoint progress or the lease. Unreachable private array limits are not represented as public capacity. |
| Unsafe identity and paths | Existing root hot-fault tests check identity changes, initial-stat failure and lock aliases; FS hot-fault sweeps cover ownership, modes, symlinks/hardlinks and replacement. Output `--fault=2` rejects changed root identity without publishing a new entry. |
| Partial preparation | Existing FS syscall sweeps retain safe partial paths and preserve old bytes, inode identities and descriptors. Sinks `missing`, `mismatch`, `symlink`, `postpair` and `taint` cases reject admission and forbid retry. |
| Failed output publication | Output `--fault=1` rejects malformed checkpoint bytes; `--fault=3` fails the post-checkpoint output stat; `--fault=4` also injects checkpoint-close failure. `--fault=5` independently propagates a typed checked-open cleanup failure (facade), backed by the actual checkpoint fault unit. Old output bytes, descriptor/inode/offset, checkpoint object and processing anchor remain unchanged, the new entry stays unpublished and admission becomes sticky-failed. |
| Nested checkpoint cleanup | `test_checkpoint_admission` uses the actual checkpoint implementation, FS and root. It covers a healthy malformed-data rejection, opened lock alias, unprovable initial stat, malformed-data plus failed close, valid-data plus failed close, read plus directory-close failure, and temporary-close failure before checkpoint publication. Checked results preserve the primary code and independent cleanup taint. |
| Nested directory cleanup | `test_window_open_cleanup` covers a missing window plus failed parent close, a successful open followed by failed parent/window closes, and unsafe window metadata plus failed closes. Output remains unchanged and no directory descriptor is published. |
| Append/publication ambiguity | Existing checkpoint pre/post-fsync tests retain the distinction between unpublished failure and rename followed by directory-fsync failure. These are not rollback or durability guarantees. |

All ordinary native profiles and NDEBUG units register the new regressions.
The shared resource Valgrind target registers both new units and all output
fault/capacity modes, retaining child tracing and strict leak/error exits.
Each loop propagates the first failing invocation. Required PR CI supplies
current-source GCC/Clang, musl, FreeBSD and sanitizer evidence. Strict Valgrind
evidence comes from the local script described in [development setup](DEVELOPMENT.md);
a local component pass alone does not close platform qualification.

## Ownership and cleanup limits

`gin_checkpoint_open_named_checked` is the incremental output admission path.
Its checked existing-directory traversal accounts for intermediate close errors,
including when the primary open/validation already failed. The legacy enum-only
checkpoint APIs retain their signatures; they cannot report independent cleanup
taint. Cold/network-only legacy traversal still has that accounting limitation.
This step does not claim to replace all legacy filesystem consumers.

After opening checkpoint metadata, the first descriptor stat must prove it is
distinct from the held lock inode before any close is authorized. If that proof
fails, or the descriptor is a lock alias, the checked API reports cleanup taint
and intentionally retains the descriptor. Closing an alias would release the
process-associated POSIX root lock. No reclamation handle is exported: the owner
must stop admission, tear down its borrowers and exit, without retrying the
operation or guessing which descriptor is safe to close. Tests alone reclaim
known retained descriptors after deliberately releasing the root lease.

A failed close is attempted once and reported; its descriptor state is
platform-dependent. A successful close followed by an injected error is a test
schedule, not evidence that every real failed close reclaimed its descriptor.
O_DIRECTORY provides the kernel type proof that traversal descriptors cannot
be aliases of the regular lock file. Trusted ancestors and cooperating same-UID
peers remain requirements; fault schedules do not establish race-proof operation
against hostile same-UID namespace mutation.

No admission failure rolls back partial filesystem preparation. Previously
published log/checkpoint state remains subject to the existing append-versus-
checkpoint crash ambiguity. No maximum LIVE ID becomes a processing anchor,
no outgoing operation is replayed, and resource availability never means that
history or FIFO readiness has completed. Those remain subsequent roadmap units.

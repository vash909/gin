#ifndef GIN_ACCOUNT_HISTORY_HANDOFF_H
#define GIN_ACCOUNT_HISTORY_HANDOFF_H
#include "account_history_one.h"
/* Immutable selected-scope overlap fence, not transport/FIFO readiness.
 * A serialized owner transfers only a completely appended successful recovery.
 * generation must match the successful result captured by the component; a
 * caller cannot relabel an older recovery. The owner must use check() before
 * enabling input or appending. Checks inspect current borrowed owner metadata
 * and clocks, not new HTTP/FD probes. No failed/incomplete attempt yields a fence.
 * The fence owns the recovered baseline until free. Borrowed owners may not be
 * replaced beneath the later owner; scope/epoch changes invalidate the binding.
 * Global generation changes need explicit owner reconciliation, never silent
 * adoption or an automatic old-history refetch. */
struct gin_account_history_handoff;
enum gin_history_code gin_account_history_handoff_take(
 struct gin_account_history_one_result *, uint64_t generation,
 struct gin_account_history_handoff **);
/* Input must be a typed CURRENT JOINED LIVE page from the actual dispatcher.
 * IGNORE: equal consumed fields under a baseline ID. CONFLICT: reused baseline
 * identity with changed fields. OK: absent from this recovery baseline; caller
 * may append only after its own live guards. STALE: scope/epoch/generation
 * differs. Never merge a post-drain row back into the closed recovery episode.
 * The fence neither remembers later unique LIVE IDs nor offers global/exactly-
 * once dedup. Its fixed baseline has the original bounded recovery storage;
 * no eviction, extra HTTP, clock, checkpoint/anchor promotion or FIFO opening.
 * Keep it for the entire bound scope/generation, including remaining buffered
 * WSS frames after REST-visible drain. No server cut or quiescence is implied. */
enum gin_history_code gin_account_history_handoff_classify(
 struct gin_account_history_handoff *, uint64_t generation,
 const struct gin_history_page *);
/* Revalidate the exact successful episode's resource pointers and current
 * scope/epoch/generation, metadata, stop, clocks and admitted output/routing.
 * input_ready=1 additionally requires actual receive-drained observation and
 * an empty owned queue: IGNORE means process/service pending work first.
 * No FIFO/parser is opened or enabled. The later owner may enable input only
 * on OK and must repeat this check before use. Binding/clock/stop failures are
 * sticky, as is a classified identity conflict; no failed fence becomes ready
 * by restoring inputs. Unknown/mixed metadata is never implicitly resolved.
 * Global generation changes require explicit owner reconciliation in 18.4.3;
 * this API never silently rebinds or requests old history. */
enum gin_history_code gin_account_history_handoff_check(
 struct gin_account_history_handoff *, const struct gin_account_history_one_input *,
 int input_ready);
/* Explicit owner reconciliation after one successful append-only inventory
 * generation and resource preparation. Keep the immutable overlap baseline;
 * revalidate the same pointers, scope/epoch, joined selected/old sources and
 * current admission metadata before changing the generation. Newly registered
 * unadmitted QUERY sources may still be awaiting subscription. No refetch,
 * allocation, baseline relabelling on take, FIFO action or failed-fence revival. */
enum gin_history_code gin_account_history_handoff_reconcile(
 struct gin_account_history_handoff *, const struct gin_account_history_one_input *,
 uint64_t previous_generation);
void gin_account_history_handoff_free(struct gin_account_history_handoff *);
#endif

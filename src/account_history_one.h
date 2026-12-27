#ifndef GIN_ACCOUNT_HISTORY_ONE_H
#define GIN_ACCOUNT_HISTORY_ONE_H
#include "account_output_hot.h"
#include "account_dispatch_hot.h"
#include "http_control.h"
/* Private synchronous one-new-QUERY component, not account READY or FIFO wiring.
 * All inputs are borrowed live and serialized through return; no restart or
 * inventory resolution may invalidate the adopted topology during this call.
 * The owner asserts new_window_first/count from the exact preceding registry
 * apply delta and previous window count. These are not authentication proofs.
 * No all-account bootstrap, retry, old history fetch or live-ID promotion.
 * stop tick may only check owner stop/reduce wait, not reenter this composition.
 */
struct gin_account_history_one_input {
 const struct gin_root *root;
 const struct gin_account_sinks *sinks;
 const struct gin_account_plan *plan;
 struct gin_account_receive *receiver;
 struct gin_account_dispatch *dispatcher;
 struct gin_account_output *output;
 const struct gin_account_registry *registry;
 const struct gin_account_registry_scope *scope;
 uint64_t generation, deadline_ms; /* absolute CLOCK_MONOTONIC, <=60s ahead */
 size_t new_window_first, new_window_count, window_index;
 const struct gin_auth_settings *http;
 const struct gin_protocol_policy *policy;
 const struct gin_credential *credential;
 enum gin_render_encryption encryption;
 struct gin_http_control *stop;
};
/* Exact borrowed resource identity of one successful episode. These pointers
 * remain live until handoff teardown; metadata alone is not authentication. */
struct gin_account_history_one_binding {
 const struct gin_root *root;
 const struct gin_account_sinks *sinks;
 const struct gin_account_plan *plan;
 struct gin_account_receive *receiver;
 struct gin_account_dispatch *dispatcher;
 struct gin_account_output *output;
 const struct gin_account_registry *registry;
 size_t window_index;
};
struct gin_account_history_one_result {
 uint64_t generation; /* Exact successful episode; zero on incomplete/failure. */
 uint64_t checked_ms;
 struct gin_account_history_one_binding binding;
 enum gin_history_code code;
 size_t pages, appended, old_appended;
 int drained, incomplete, stopped, cleanup_failed, quarantined;
 int output_attempted;
 struct gin_account_output_result output; /* last attempted output, including ambiguity */
 struct gin_account_inventory *pending; /* emitted proposal: caller owns after unwind */
 struct gin_history_recovery *retained; /* success only: caller owns immutable attempt view */
};
/* Success requires code OK, drained, !incomplete and !stopped. retained must
 * remain alive until freed or transferred with account_history_handoff.h.
 * Its immutable overlap fence does not itself enable live/FIFO routing; the
 * owner must recheck current binding/pending/stop state before input admission.
 * On failure recovery allocations are freed, borrowed owners stay open and any
 * emitted pending proposal is returned without resolution/free. Caller keeps
 * it alive until dispatcher resolution or destruction makes release safe.
 * Standalone calls preserve all entry anchors. With the live owner, only
 * an appended selected row matching the final REST ID advances its anchor.
 * Appended prefixes/published checkpoint ambiguity are never rolled back/replayed.
 */
struct gin_account_history_one_result gin_account_history_one(
 const struct gin_account_history_one_input *);
/* Serialized dynamic-owner composition. Seed pages remain borrowed until
 * return and must be typed one-row LIVE pages for the selected scope. The
 * observer runs outside transport callbacks before any LIVE append/merge;
 * IGNORE defers/suppresses an old destination, OK allows ordinary processing.
 * The selected scope must return OK. Owner-owned copies retain selected LIVE
 * across a pending-metadata unwind; failed recovery never supplies a handoff.
 * Lifecycle opt-in permits validated old-channel records without an ID/page;
 * the callback updates owner input authority, then checked output appends at
 * the independent old anchor. It never grants new-query history readiness.
 * No observer may service/reenter this component or mutate borrowed components. */
struct gin_account_history_one_live {
 const struct gin_history_page *const *seed;
 size_t count;
 enum gin_history_code (*observe)(void *, const struct gin_account_destination *,
                                 const struct gin_history_page *, int selected);
 void *opaque;
 enum gin_history_code (*lifecycle)(void *,const struct gin_account_destination *,
                                  const struct gin_account_window_change *);
};
struct gin_account_history_one_result gin_account_history_one_controlled(
 const struct gin_account_history_one_input *, const struct gin_account_history_one_live *);
/* Outside-callback current-binding check used by the LIVE handoff. Does not
 * repeat HTTP/history or apply metadata. Recovery deadline no longer applies;
 * supplied last_ms conserves monotonic observations across guard calls. Owned
 * scope view strings remain borrowed from current registry/receiver. */
enum gin_history_code gin_account_history_one_current(
 const struct gin_account_history_one_input *, uint64_t *last_ms,
 struct gin_history_scope *);
#endif

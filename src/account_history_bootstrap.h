#ifndef GIN_ACCOUNT_HISTORY_BOOTSTRAP_H
#define GIN_ACCOUNT_HISTORY_BOOTSTRAP_H
#include "account_output.h"
#include "http_control.h"
#include "account_registry.h"
/* Private synchronous initial-history tracer. All handles, snapshots, strings,
 * credentials and HTTP global state are BORROWED for the entire call. Caller
 * guarantees matching receiver/dispatcher/output/plan/topology relationship.
 * No constructor, close, restart, login, discovery, mutation or borrowed free.
 * Exact receiver identity/current epoch are checked, not newly authenticated.
 * Standalone calls preserve the baseline. With an owner, only an appended
 * row matching the last accepted REST ID advances the checkpoint. The
 * unknown-before flag is preserved, including across restart.
 * One monotonic 60s episode, or the owner's existing cold-start deadline.
 * Up to 128 destinations and 16 pages per destination, round robin.
 * An owner with more than 64 topics takes one LATEST page of up to 100 rows
 * per destination and admits only REST IDs newer than the existing checkpoint.
 * Conservative preallocation admission includes old + incoming + replacement;
 * LIMIT is incomplete, never eviction. The aggregate budget is 4096 rows/8MiB,
 * or 32768 rows/32MiB for an owner with more than 64 topics. Both admit at most
 * 512 live identities. Raw HTTP <=1MiB, DOM, account 576-row/2MiB queue, bounded render,
 * fixed coordinator/recovery bookkeeping and recovery stack refs are separate.
 * Initial ID-less/lifecycle records fail closed as UNSUPPORTED; prior output
 * stays committed. Retained destination-scoped pages dedup later live overlap.
 * Output is per drained batch ascending ID, not a complete/atomic server cut.
 * Result drained counts destinations that finished their requested REST recovery.
 * Owner stop is checked before each append and success;
 * a stopped incomplete call retains its already committed output prefix.
 * Caller closes output before receiver, retains quarantined handles and HTTP
 * global state per receiver flags. No CLI/live/FIFO or durability claim.
 */
struct gin_account_history_bootstrap_input {
 struct gin_account_receive *receiver;
 struct gin_account_dispatch *dispatcher;
 struct gin_account_output *output;
 const struct gin_account_plan *plan;
 const struct gin_topology *topology;
 const struct gin_auth_settings *http;
 const struct gin_protocol_policy *policy;
 const struct gin_credential *credential;
 const char *chantypes;
 enum gin_render_encryption encryption;
 struct gin_http_control *stop; /* optional outside-callback owner tick */
};
struct gin_account_history_bootstrap_result {
 enum gin_history_code code;
 size_t destinations, drained, appended, pages;
 int incomplete, stopped, cleanup_failed, quarantined;
};
struct gin_account_history_bootstrap_result gin_account_history_bootstrap(
 const struct gin_account_history_bootstrap_input *);
/* Dynamic owner adapter. The immutable cold topology/plan remain borrowed;
 * only append-only registry/resources and dispatcher metadata may be reconciled
 * by inventory(). It takes ownership of each proposal even on failure. Observe
 * runs outside transport callbacks and may retain new-window LIVE copies with
 * IGNORE; ordinary cold rows continue through this bootstrap's recovery.
 * Lifecycle updates only owner input authority for a retained cold channel;
 * its bounded checked record appends outside callbacks without advancing IDs.
 * No nested transport service, HTTP or cold-destination replay is permitted. */
struct gin_account_window_change;
struct gin_account_history_bootstrap_owner {
 const struct gin_account_registry_scope *scope;
 enum gin_history_code (*inventory)(void *, struct gin_account_inventory *);
 enum gin_history_code (*observe)(void *,const struct gin_account_destination *,
                                 const struct gin_history_page *);
 void *opaque;
 enum gin_history_code (*lifecycle)(void *,const struct gin_account_destination *,
                                  const struct gin_account_window_change *);
 uint64_t deadline_ms; /* Absolute cold-start deadline, or zero for the default. */
};
struct gin_account_history_bootstrap_result gin_account_history_bootstrap_controlled(
 const struct gin_account_history_bootstrap_input *,
 const struct gin_account_history_bootstrap_owner *);
#endif

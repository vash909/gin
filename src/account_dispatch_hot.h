#ifndef GIN_ACCOUNT_DISPATCH_HOT_H
#define GIN_ACCOUNT_DISPATCH_HOT_H
#include "account_dispatch.h"
#include "account_registry.h"
/* Opt-in routing capture only. Receiver must have been constructed new_hot.
 * Borrow receiver, registry, cold plan/topology until free; no restart beneath
 * borrowers. Cold generation must be zero. No storage/history/input readiness.
 */
enum gin_session_code gin_account_dispatch_new_hot(struct gin_account_receive *,
 const struct gin_account_plan *,const struct gin_topology *,struct gin_account_registry *,
 const char *,enum gin_render_encryption,struct gin_account_dispatch **);
/* Only this handle's outstanding proposal is accepted. Caller keeps pending
 * proposal alive; success transfers ownership and clears *proposal. Failure
 * preserves proposal, registry, accepted topology and delta. Unsupported full
 * replacements require owner stop, not ignoring the proposal. */
enum gin_session_code gin_account_dispatch_resolve_inventory(struct gin_account_dispatch *,
 struct gin_account_inventory **,uint64_t,struct gin_account_registry_delta *);
enum gin_session_code gin_account_dispatch_admit_window(struct gin_account_dispatch *,
 const struct gin_account_registry_scope *,uint64_t,size_t);
struct gin_account_dispatch_hot_result {
 enum gin_session_code code;
 uint64_t generation;
 int proposal_pending;
 int window_admitted;
};
/* Pure errno-preserving getter. SIZE_MAX checks binding only. A valid binding
 * may have a pending proposal or an unadmitted window. */
struct gin_account_dispatch_hot_result gin_account_dispatch_hot_status(
 const struct gin_account_dispatch *,const struct gin_account_receive *,
 const struct gin_account_registry *,const struct gin_account_registry_scope *,uint64_t,size_t);
/* Borrow cold/adopted topology until next successful resolve or free. Pending
 * does not change this view. NULL for invalid/stale/failed or legacy binding. */
const struct gin_topology *gin_account_dispatch_hot_topology(const struct gin_account_dispatch *);
/* Hot-only typed history admission. Every consumed event message must yield
 * both a supported render record and a validated typed history page. Failure
 * retains the queue head and latches dispatcher failure; non-row metadata keeps
 * its legacy handling. Borrowing/proposal ownership is unchanged. */
enum gin_session_code gin_account_dispatch_next_inventory_typed(struct gin_account_dispatch *,
 struct gin_account_destination *,struct gin_render_record **,struct gin_history_page **,
 struct gin_account_inventory **);
/* Owner-only bounded staging, never output or input admission. Also return a
 * typed new QUERY row on a CURRENT JOINED source (including the own-nick source)
 * while that window's separate subscription is pending. The owner must retain
 * it without output until subscription/history/guard completion. Cold windows,
 * source identity, epochs, payload/encryption checks and pre-drop typed failure
 * retain the ordinary rules; no unadmitted channel or arbitrary source passes. */
enum gin_session_code gin_account_dispatch_next_inventory_staged(struct gin_account_dispatch *,
 struct gin_account_destination *,struct gin_render_record **,struct gin_history_page **,
 struct gin_account_inventory **);
enum gin_account_window_state {
 GIN_ACCOUNT_WINDOW_UNCHANGED, GIN_ACCOUNT_WINDOW_JOINED, GIN_ACCOUNT_WINDOW_SUSPENDED
};
struct gin_account_window_change {
 size_t window_index;
 enum gin_account_window_state state;
};
/* Serialized account-owner opt-in. Validated root lifecycle for a retained
 * joined channel returns a checked record and explicit input-authority change,
 * without terminating unrelated destinations. No new channel projection,
 * topology mutation or input permission on HTTP acceptance. Unsupported known
 * topology changes fail before drop; older entrypoints keep terminal semantics.
 * Publish change only on complete success; no lifecycle has index SIZE_MAX.
 * A validated invite dismissal has a real index and UNCHANGED authority. */
enum gin_session_code gin_account_dispatch_next_inventory_lifecycle(struct gin_account_dispatch *,
 struct gin_account_destination *,struct gin_render_record **,struct gin_history_page **,
 struct gin_account_inventory **,struct gin_account_window_change *);
int gin_account_dispatch_rebind(struct gin_account_dispatch *d);
#endif

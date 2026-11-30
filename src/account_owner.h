#ifndef GIN_ACCOUNT_OWNER_H
#define GIN_ACCOUNT_OWNER_H
#include "account_history_bootstrap.h"
#include "gin_send.h"
#include "gin_control.h"
#include "gin_liveness.h"
enum gin_account_admission_phase {
 GIN_ACCOUNT_ADMISSION_NONE, GIN_ACCOUNT_ADMISSION_INVENTORY,
 GIN_ACCOUNT_ADMISSION_RESOURCES, GIN_ACCOUNT_ADMISSION_SUBSCRIPTION,
 GIN_ACCOUNT_ADMISSION_HISTORY, GIN_ACCOUNT_ADMISSION_LIVE
};
/* Private single synchronous account owner; caller supplies discovery/login.
 * All input handles/strings are borrowed until return, including a held root.
 * Caller initializes HTTP and MUST retain global state if quarantined is set.
 * This owner retains a quarantined receiver/Native allocation until restart.
 * stop and phase run outside curl callbacks; no reentry or borrowed mutation.
 * phase 1 is actual Native READY/drained; phase 2 is completed initial history;
 * phase 3 marks one new QUERY's guarded history/LIVE handoff. These callbacks
 * do not enable a new FIFO parser. Startup has one aggregate 60s episode.
 * Steady service is bounded per call and runs until stop/terminal/error.
 * Additive inventory has one conserved 60s admission episode, exact subscription
 * ACKs, resource preparation and focused REST/LIVE recovery. Each completed new
 * QUERY retains its immutable overlap fence; later unique LIVE IDs are not a
 * global dedup set. Anchors never infer live IDs. No automatic reconnect.
 */
enum gin_account_owner_code {
 GIN_ACCOUNT_OWNER_OK, GIN_ACCOUNT_OWNER_INVALID, GIN_ACCOUNT_OWNER_CLOCK,
 GIN_ACCOUNT_OWNER_DEADLINE, GIN_ACCOUNT_OWNER_RECEIVE,
 GIN_ACCOUNT_OWNER_DISPATCH, GIN_ACCOUNT_OWNER_SINKS,
 GIN_ACCOUNT_OWNER_OUTPUT, GIN_ACCOUNT_OWNER_HISTORY, GIN_ACCOUNT_OWNER_CLEANUP
};
struct gin_account_owner_input {
 const struct gin_root *root;
 const struct gin_account_plan *plan;
 const struct gin_topology *topology;
 const struct gin_connect_settings *settings;
 const struct gin_credential *credential;
 const char *chantypes;
 enum gin_render_encryption encryption;
 struct gin_http_control *stop;
 void (*phase)(void *, unsigned);
 void *phase_context;
 const struct gin_liveness_settings *liveness; /* NULL: 30s/10s heartbeats, no retry. */
};
struct gin_account_owner_result {
 enum gin_account_owner_code code;
 enum gin_connect_code receive;
 enum gin_session_code dispatch;
 struct gin_account_sinks_result sinks;
 struct gin_account_output_result output;
 struct gin_account_history_bootstrap_result history;
 size_t appended;
 int stopped, terminal, cleanup_failed, quarantined;
 enum gin_account_admission_phase admission_phase;
 enum gin_history_code focused;
 uint64_t inventory_generation;
 size_t new_windows, ready_windows, pending_windows, focused_appended;
 int inventory_pending;
};
struct gin_account_owner_result gin_account_owner_run(const struct gin_account_owner_input *);
/* Explicit PLAIN FIFO opt-in for frozen-plan channels/already-open queries,
 * and closed /join or /part commands on the exact frozen-plan network FIFO only.
 * Legacy run remains receive-only. Separate last-kind SEND/control receipts
 * are retained before stop handling, sharing nonzero monotonic operation IDs.
 * JOIN/PART borrow a plain root copy only for synchronous descriptor validation;
 * it never closes the copy or transfers ownership. Caller retains the original
 * held root through return. Acceptance is not membership or a local window.
 * PART acceptance does not stop the account or remove local windows/logs/FIFOs.
 * QUERY retains one owned command/ID for heartbeat BUSY (no operation admitted),
 * conserving its 5000ms allowance across submission and reply. Pending QUERY
 * and dynamic admission block FIFO parsing while WSS/heartbeats run.
 * Observed additive inventory projects new QUERY resources and guarded output.
 * ACK alone creates no window. New-window input parsers remain 18.4.4.
 * No admitted operation retry/replay or local outgoing echo. */
struct gin_account_fifo_result {
 struct gin_account_owner_result owner;
 struct gin_send_result terminal;
 uint64_t operations;
 int has_terminal;
 struct gin_control_result control_terminal;
 int has_control_terminal;
 enum gin_query_code query_submission_code;
 uint64_t query_submission_id;
 int has_query_submission;
 uint64_t query_unsubmitted_id; /* consumed command, no Native admission; see owner stop/error */
 struct gin_query_result query_terminal;
 int has_query_terminal;
};
struct gin_account_fifo_result gin_account_owner_run_fifo(const struct gin_account_owner_input *);
#endif

#ifndef GIN_ACCOUNT_OWNER_H
#define GIN_ACCOUNT_OWNER_H
#include "account_history_bootstrap.h"
#include "gin_send.h"
#include "gin_control.h"
#include "gin_liveness.h"
#include "gin_command.h"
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
 * make its stable parser slot eligible; every read rechecks current authority.
 * Startup has one aggregate 60s episode (300s above 64 topics).
 * Steady service is bounded per call and runs until stop/terminal/error.
 * Additive inventory has one conserved 60s admission episode, exact subscription
 * ACKs, resource preparation and focused REST/LIVE recovery. Each completed new
 * QUERY retains its immutable overlap fence; later unique LIVE IDs are not a
 * global dedup set. Anchors never infer live IDs. One guarded peer-close retry is possible.
 */
enum gin_account_owner_code {
 GIN_ACCOUNT_OWNER_OK, GIN_ACCOUNT_OWNER_INVALID, GIN_ACCOUNT_OWNER_CLOCK,
 GIN_ACCOUNT_OWNER_DEADLINE, GIN_ACCOUNT_OWNER_RECEIVE,
 GIN_ACCOUNT_OWNER_DISPATCH, GIN_ACCOUNT_OWNER_SINKS,
 GIN_ACCOUNT_OWNER_OUTPUT, GIN_ACCOUNT_OWNER_HISTORY, GIN_ACCOUNT_OWNER_CLEANUP,
 GIN_ACCOUNT_OWNER_INPUT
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
 size_t lifecycle_changes;
};
struct gin_account_owner_result gin_account_owner_run(const struct gin_account_owner_input *);
/* Explicit PLAIN account FIFO opt-in. Network FIFOs accept closed controls;
 * admitted window FIFOs accept SEND, escaped slash text and the same controls,
 * always using their immutable registry network/target identity. New slots
 * attach only after guarded focused history; old parser bytes never move.
 * Legacy run remains receive-only. Separate last-kind SEND/control receipts
 * are retained before stop handling, sharing nonzero monotonic operation IDs.
 * JOIN/PART borrow a plain root copy only for synchronous descriptor validation;
 * it never closes the copy or transfers ownership. Caller retains the original
 * held root through return. Acceptance is not membership or a local window.
 * PART conservatively suspends known channel input through its terminal result,
 * requiring a later authenticated JOINED; HTTP acceptance is not membership.
 * Checked channel lifecycle suspends/resumes input without killing unrelated
 * destinations, including during cold/focused history. Keep logs/descriptors.
 * QUERY retains one owned command/ID for heartbeat BUSY (no operation admitted),
 * conserving its 5000ms allowance across submission and reply. Pending QUERY
 * and dynamic admission block FIFO parsing while WSS/heartbeats run.
 * Observed additive inventory projects new QUERY resources and guarded output.
 * ACK alone creates no window. An unsupported/malformed record terminates the
 * account with INPUT after retaining rejection state; CLI diagnoses after root
 * release. Empty records remain harmless. No admitted operation retry/replay
 * or local outgoing echo. Ordinary CLI does not publish per-operation receipts. */
struct gin_account_fifo_result {
 struct gin_account_owner_result owner;
 struct gin_send_result terminal;
 size_t rejected;
 enum gin_command_code command; /* last rejected record, never routed */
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

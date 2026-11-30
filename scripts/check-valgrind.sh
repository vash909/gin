#!/bin/sh
# Local instrumentation; synthetic loopback fixtures only.
set -eu
cd "$(dirname "$0")/.."
host_curl_config=${CURL_CONFIG:-curl-config}
make CC=gcc CURL_CONFIG="$host_curl_config" check-build
GIN_RUNTIME_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_runtime.py
GIN_HTTP_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_http.py HTTPTests.test_tls_trust_and_hostname
GIN_AUTH_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_auth.py AuthTests.test_stateful_revocation_and_explicit_persistence
GIN_CONNECT_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_connect.py
GIN_LIVENESS_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_liveness.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_liveness.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_history_initial.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_history_new_window.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_history_epoch.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_history_retry.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_checkpoint_catchup.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_checkpoint.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_cleanup_control.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_reconnect.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_start_recovery.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_start_deadline.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_http_control.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_recovery_http_control.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_live_http.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_live_control_http.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_live_http_recovery.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_live_preflight_stop.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_backoff_control.py
GIN_RENDER_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_render.py
GIN_SEND_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_send.py
GIN_CONTROL_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_control.py
GIN_QUERY_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_query.py
GIN_HISTORY_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_history_http.py
GIN_HISTORY_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_history_http_control.py
GIN_HISTORY_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_history.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_failures.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_backlog.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_reception.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_outbound.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_operations.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_controls.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_query.py
GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_query_recovery.py
GIN_SESSION_BINARY=.build/gin_receive_observer GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_admission.py
GIN_SESSION_BINARY=.build/gin_owner_fault GIN_SESSION_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_session_owner_faults.py
valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all .build/test_live_json_fidelity render
for mode in pre post; do
  valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all .build/test_checkpoint_fault "$mode"
done
for unit in test_checkpoint test_session_operation test_session_topology_fidelity test_session_live_queue test_session_live_queue_owned test_session_clock test_live_json_fidelity test_connect_drain test_session_config test_session_owner test_session_owner_whitebox test_history_page test_history_owned test_history_live test_history_recovery test_history_path test_history_evidence test_render_plain test_liveness_backoff test_connect_liveness test_command test_control test_connect_query test_send test_send_payload test_send_reply test_render test_render_escape test_render_time test_render_output test_connect test_connect_protocols test_connect_topic test_phoenix test_phoenix_stream test_phoenix_collect test_phoenix_refs; do
  valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all ".build/$unit"
done
for unit in test_authority_json_config test_authority_json_identity test_authority_json_store; do
    for mode in mutation sweep; do
        valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all ".build/$unit" "$mode"
    done
done
for mode in ack-mutation ack-sweep ack-null severance-mutation severance-code-mutation severance-null severance-sweep; do
    valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all .build/test_authority_json_connect "$mode"
done
valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all .build/test_topology
valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all .build/test_topology_lookup
GIN_TOPOLOGY_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_topology.py
valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all .build/test_protocol_parse
GIN_PROTOCOL_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 tests/test_protocol.py ProtocolTests.test_gated_login_order ProtocolTests.test_resume_and_fresh_preflight_each_call ProtocolTests.test_auth_failures_preserve_phase_and_clear_output
valgrind --quiet --error-exitcode=1 --leak-check=full --errors-for-leak-kinds=all .build/gin init -d "$PWD/.build/valgrind-root" -n azzurra -c '#grappa'

make CURL_CONFIG="$host_curl_config" check-account-resources-valgrind
make CURL_CONFIG="$host_curl_config" check-account-dispatch-hot-valgrind
make CURL_CONFIG="$host_curl_config" check-account-history-one-valgrind
make CURL_CONFIG="$host_curl_config" check-history-one-units-valgrind
GIN_ACCOUNT_HOT_DRIVER=.build/account_receive_hot_wss_driver GIN_ACCOUNT_HOT_PREFIX='valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all' python3 -m unittest discover -s tests -p test_account_receive_hot_wss.py -v
valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=all .build/test_account_receive_hot
make CURL_CONFIG="$host_curl_config" check-account-dynamic-valgrind
printf '%s\n' 'All Valgrind checks passed.'

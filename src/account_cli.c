#include "account_cli.h"
#include "account_discovery.h"
#include "account_owner.h"
#include "interactive_login.h"
#include "gin_session.h"
#include "connect_values.h"
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>

#define ACCOUNT_CONNECT_MS 5000L
#define ACCOUNT_REQUEST_MS 15000L
#define ACCOUNT_JOIN_MS 10000L
#define ACCOUNT_DISCOVERY_STARTUP_MS 60000u

static volatile sig_atomic_t account_stop;
static void account_signal(int number) { (void)number; account_stop = 1; }
static int account_tick(void *context, unsigned *wait_ms)
{
    int *eof_mode = context;
    if (*eof_mode > 0 && !account_stop) {
        unsigned char byte;
        ssize_t n = read(STDIN_FILENO, &byte, 1);
        if (n == 0) account_stop = 1;
        else if (n > 0 || (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR)) {
            *eof_mode = -1;
            account_stop = 1;
        }
    }
    if (*wait_ms > 50u) *wait_ms = 50u;
    return account_stop != 0;
}

static void account_phase(void *context, unsigned phase)
{
    const char **name = context;
    if (phase == 1) *name = "initial history";
    else if (phase == 2) *name = "active session";
}

static const char *discovery_phase(enum gin_account_discovery_phase phase)
{
    switch (phase) {
    case GIN_DISCOVERY_SETUP: return "setup";
    case GIN_DISCOVERY_HTTPS: return "HTTPS topology";
    case GIN_DISCOVERY_SOCKET: return "WebSocket setup";
    case GIN_DISCOVERY_USER_TOPIC: return "WebSocket user topic";
    case GIN_DISCOVERY_QUERIES: return "WebSocket query inventory";
    }
    return "unknown phase";
}

static const char *discovery_error(struct gin_account_discovery_result result)
{
    switch (result.code) {
    case GIN_DISCOVERY_TOPOLOGY: return gin_topology_error(result.topology);
    case GIN_DISCOVERY_CONNECT: return gin_connect_error(result.connect);
    case GIN_DISCOVERY_INVALID: return "invalid settings";
    case GIN_DISCOVERY_STOP: return "interrupted";
    case GIN_DISCOVERY_TIMEOUT: return "startup deadline exceeded";
    case GIN_DISCOVERY_LIMIT: return "query inventory limit exceeded";
    case GIN_DISCOVERY_NOMEM: return "out of memory";
    case GIN_DISCOVERY_CLOCK: return "clock failure";
    case GIN_DISCOVERY_CLEANUP: return "cleanup failed";
    case GIN_DISCOVERY_OK: break;
    }
    return "unknown error";
}

static const char *checkpoint_error(enum gin_checkpoint_code code)
{
    switch (code) {
    case GIN_CHECKPOINT_INVALID: return "invalid storage state";
    case GIN_CHECKPOINT_UNSAFE: return "unsafe storage path";
    case GIN_CHECKPOINT_MALFORMED: return "malformed checkpoint";
    case GIN_CHECKPOINT_SCOPE: return "checkpoint scope mismatch";
    case GIN_CHECKPOINT_AMBIGUOUS: return "checkpoint output identity or size mismatch";
    case GIN_CHECKPOINT_NOMEM: return "out of memory";
    case GIN_CHECKPOINT_IO: return "storage I/O failure";
    case GIN_CHECKPOINT_OK: case GIN_CHECKPOINT_UNKNOWN: return NULL;
    }
    return NULL;
}

int gin_account_cli(int argc, char **argv)
{
    const int signals[] = {SIGINT,SIGTERM,SIGHUP,SIGQUIT,SIGTSTP,SIGTTIN,SIGTTOU,SIGPIPE};
    struct sigaction saved[8], action;
    sigset_t original, blocked, running;
    size_t installed = 0, i, length;
    const char *root_path = "./irc", *ca = NULL;
    int root_seen = 0, ca_seen = 0, result = 1, initialized = 0, quarantined = 0;
    int diagnostic_failed = 0;
    const char *failure = "gin: account initialization failed\n";
    const char *login_phase = NULL, *login_error = NULL;
    const char *connection_phase = "WebSocket startup", *connection_error = NULL;
    const char *history_error = NULL;
    const char *output_error = NULL;
    char origin[GIN_SESSION_ORIGIN_MAX + 1u];
    struct gin_credential credential = {0};
    struct gin_connect_settings settings = {0};
    struct gin_topology *topology = NULL;
    struct gin_account_plan *plan = NULL;
    struct gin_root root = GIN_ROOT_INITIALIZER;
    int eof_mode = 0;
    struct gin_http_control stop = {account_tick, &eof_mode, 0};
    struct gin_interactive_result login;
    struct gin_account_discovery_result discovery = {0};
    enum gin_account_plan_code planning;
    struct gin_account_owner_input input = {0};
    struct gin_account_owner_result owner;
    if (argc < 3) goto invalid;
    if (argc >= 4 && argc % 2 == 0 && !strcmp(argv[argc - 1], "-E")) {
        struct stat st;
        int flags = fcntl(STDIN_FILENO, F_GETFL);
        if (flags < 0 || !(flags & O_NONBLOCK) || (flags & O_ACCMODE) != O_RDONLY ||
            fstat(STDIN_FILENO, &st) != 0 || !S_ISFIFO(st.st_mode)) goto invalid;
        eof_mode = 1;
        argc--;
    }
    length = strlen(argv[1]);
    if (!length || argv[1][0] == '-' || length > GIN_SESSION_ORIGIN_MAX) goto invalid;
    if (strncmp(argv[1], "https://", 8) == 0) memcpy(origin, argv[1], length + 1);
    else {
        if (strstr(argv[1], "://") || length > sizeof(origin) - 9u) goto invalid;
        memcpy(origin, "https://", 8); memcpy(origin + 8, argv[1], length + 1);
    }
    if (!gin_http_origin_valid(origin)) goto invalid;
    length = strlen(argv[2]);
    if (!length || length > GIN_AUTH_IDENTIFIER_MAX || argv[2][0] == '-') goto invalid;
    for (i = 0; i < length; i++) {
        unsigned char c = (unsigned char)argv[2][i];
        if (c <= 32u || c == 127u) goto invalid;
    }
    for (i = 3; i < (size_t)argc; i += 2) {
        if (i + 1 >= (size_t)argc || !argv[i + 1][0]) goto invalid;
        if (!strcmp(argv[i], "-d") && !root_seen) { root_path = argv[i + 1]; root_seen = 1; }
        else if (!strcmp(argv[i], "-a") && !ca_seen) { ca = argv[i + 1]; ca_seen = 1; }
        else goto invalid;
    }
    if (gin_validate(root_path, "gin", "account", "#&+!") != 0 ||
        (ca && strlen(ca) > GIN_SESSION_PATH_MAX)) goto invalid;
    account_stop = 0;
    if (sigprocmask(SIG_SETMASK, NULL, &original) != 0) goto no_policy;
    blocked = original;
    for (i = 0; i < 8; i++) if (sigaddset(&blocked, signals[i]) != 0) goto no_policy;
    if (sigprocmask(SIG_SETMASK, &blocked, NULL) != 0) goto no_policy;
    memset(&action, 0, sizeof(action)); sigemptyset(&action.sa_mask);
    for (i = 0; i < 8; i++) {
        action.sa_handler = i == 7 ? SIG_IGN : account_signal;
        if (sigaction(signals[i], &action, &saved[i]) != 0) goto cleanup;
        installed++;
    }
    running = original;
    for (i = 0; i < 8; i++) sigdelset(&running, signals[i]);
    if (sigprocmask(SIG_SETMASK, &running, NULL) != 0) goto cleanup;
    settings.http.origin = origin; settings.http.ca_file = ca;
    settings.http.connect_ms = ACCOUNT_CONNECT_MS;
    settings.http.total_ms = ACCOUNT_REQUEST_MS;
    settings.policy.client_protocol = GIN_SESSION_CLIENT_PROTOCOL;
    settings.policy.required_server_protocol = GIN_SESSION_SERVER_MIN;
    settings.join_ms = ACCOUNT_JOIN_MS;
    if (gin_http_global_init() != GIN_HTTP_OK) goto cleanup;
    initialized = 1;
    failure = "gin: account login failed\n";
    login = gin_interactive_login(&settings.http, &settings.policy, argv[2], &stop, &credential);
    if (login.reason != GIN_INTERACTIVE_OK) {
        if (login.tty != TP_RESTORE &&
            (account_stop || (login.tty == TP_INTERRUPTED && login.interrupted))) result = 0;
        if (login.tty == TP_RESTORE) {
            login_phase = "terminal"; login_error = "restore failed";
        } else if (login.reason == GIN_INTERACTIVE_PROTOCOL) {
            login_phase = "preflight"; login_error = gin_protocol_error(login.protocol);
        } else if (login.reason == GIN_INTERACTIVE_AUTH) {
            login_phase = "authentication"; login_error = gin_auth_error(login.auth);
        } else if (login.reason == GIN_INTERACTIVE_TTY) {
            login_phase = "terminal"; login_error = "password input failed";
        }
        goto cleanup;
    }
    if (account_stop) { result = 0; goto cleanup; }
    discovery = gin_account_discover(&settings, &credential, "#&+!", &stop,
                                    ACCOUNT_DISCOVERY_STARTUP_MS, &topology);
    quarantined = discovery.quarantined;
    if (discovery.code != GIN_DISCOVERY_OK) {
        failure = NULL;
        if (account_stop && !discovery.cleanup_failed && !quarantined) result = 0;
        goto cleanup;
    }
    if (account_stop) { result = 0; goto cleanup; }
    failure = "gin: account window planning failed\n";
    planning = gin_account_plan_new(topology, "#&+!", credential.subject_name, &plan);
    if (planning == GIN_ACCOUNT_PLAN_LIMIT ||
        (planning == GIN_ACCOUNT_PLAN_OK &&
         gin_account_plan_topic_count(plan) > GIN_WS_DEFAULT_SERVER_TOPICS)) {
        /* Network-level connection-state events are unused by account mode. */
        gin_account_plan_free(plan); plan = NULL;
        planning = gin_account_plan_new_with_network_topics(topology, "#&+!",
                                                           credential.subject_name, 0, &plan);
    }
    if (planning != GIN_ACCOUNT_PLAN_OK) {
        if (planning == GIN_ACCOUNT_PLAN_LIMIT)
            failure = "gin: account window planning failed (subscription limit)\n";
        goto cleanup;
    }
    /* Stdio can block: finish the notice before acquiring the sole root lease.
     * Never emit diagnostics from an owner phase callback under that lease. */
    if (fputs("gin: plaintext receive tracer; channel and known-open query FIFO sending enabled; encrypted content unsupported\n", stderr) == EOF) {
        diagnostic_failed = 1;
        goto cleanup;
    }
    if (account_stop) { result = 0; goto cleanup; }
    failure = "gin: account root acquisition failed\n";
    if (gin_root_acquire(root_path, &root) != 0) goto cleanup;
    /* Explicit frontend plaintext policy, never inferred from inventory/nick.
     * Existing decoders reject encrypted content. No encryption implementation. */

    input.root = &root; input.plan = plan; input.topology = topology;
    input.settings = &settings; input.credential = &credential;
    input.chantypes = "#&+!"; input.encryption = GIN_RENDER_MODE_PLAIN;
    input.stop = &stop;
    input.phase = account_phase; input.phase_context = &connection_phase;
    owner = gin_account_owner_run_fifo(&input).owner;
    quarantined = owner.quarantined;
    switch (owner.code) {
    case GIN_ACCOUNT_OWNER_INPUT: failure = "gin: unsupported or invalid account FIFO record\n"; break;
    case GIN_ACCOUNT_OWNER_HISTORY:
        failure = "gin: account history recovery failed\n";
        if (owner.focused != GIN_HISTORY_OK) history_error = gin_history_error(owner.focused);
        else if (owner.history.code != GIN_HISTORY_OK) history_error = gin_history_error(owner.history.code);
        break;
    case GIN_ACCOUNT_OWNER_OUTPUT:
        failure = "gin: account output or checkpoint failed\n";
        output_error = checkpoint_error(owner.output.code);
        break;
    case GIN_ACCOUNT_OWNER_DISPATCH: failure = "gin: account event routing failed\n"; break;
    case GIN_ACCOUNT_OWNER_RECEIVE:
        connection_error = owner.receive == GIN_CONNECT_OK ? "invalid connection state" :
            gin_connect_error(owner.receive);
        break;
    case GIN_ACCOUNT_OWNER_DEADLINE: failure = "gin: account deadline exceeded\n"; break;
    case GIN_ACCOUNT_OWNER_SINKS: failure = "gin: account window setup failed\n"; break;
    case GIN_ACCOUNT_OWNER_OK:
    case GIN_ACCOUNT_OWNER_CLEANUP: failure = "gin: account shutdown failed\n"; break;
    default: failure = "gin: account session failed\n"; break;
    }
    result = owner.code == GIN_ACCOUNT_OWNER_OK ? 0 : 1;
cleanup:
    if (eof_mode < 0) result = 1;
    if (root.rootfd >= 0 && gin_root_release(&root) != 0) result = 1;
    gin_account_plan_free(plan); gin_topology_free(topology);
    gin_credential_clear(&credential);
    if (initialized && !quarantined) gin_http_global_cleanup();
    if (sigprocmask(SIG_SETMASK, &blocked, NULL) != 0) result = 1;
    while (installed) {
        installed--;
        if (sigaction(signals[installed], &saved[installed], NULL) != 0) result = 1;
    }
    if (sigprocmask(SIG_SETMASK, &original, NULL) != 0) result = 1;
no_policy:
    if (result && !diagnostic_failed) {
        if (login_error) fprintf(stderr, "gin: account login failed (%s: %s)\n",
                                 login_phase, login_error);
        else if (connection_error) fprintf(stderr, "gin: account connection failed (%s: %s)\n",
                                      connection_phase, connection_error);
        else if (history_error) fprintf(stderr, "gin: account history recovery failed (%s)\n",
                                        history_error);
        else if (output_error) fprintf(stderr, "gin: account output or checkpoint failed (%s)\n",
                                        output_error);
        else if (failure) fputs(failure, stderr);
        else fprintf(stderr, "gin: account discovery failed (%s: %s)\n",
                     discovery_phase(discovery.phase), discovery_error(discovery));
    }
    return result;
invalid:
    fputs("gin: invalid account arguments; use --help\n", stderr);
    return 2;
}

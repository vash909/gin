# Account shell guide

[Quick start](../README.md#quick-start) · [Routing rules](DYNAMIC_FIFO.md) · [Recovery](#recovery) · [Live results](COMPATIBILITY.md)

## Install for your user

From the repository root with the [build dependencies](DEVELOPMENT.md) available,
choose a prefix where you can install the executable and manual.

```sh
make install PREFIX="$HOME/.local"
export PATH="$HOME/.local/bin:$PATH"
gin --version
```

To remove the executable and manual later, run
`make uninstall PREFIX="$HOME/.local"` from the same source tree.
Your account directory and logs stay in place.

## Account session

Use a Grappa account with a network already configured. Keep a separate root
for each account under a private parent. Leave existing selected-window
credentials and logs in their original root. Gin has no automatic migration.

```sh
umask 077
gin https://grappa.example.invalid alice -d "$HOME/gin-account"
```

Replace both placeholders. Enter your password only at the hidden terminal
prompt. The bearer stays in memory. Keep this terminal open for diagnostics.
Stop with Ctrl-C or SIGTERM.

| Option | Use |
| --- | --- |
| `-d ROOT` | Choose the private account directory. The default is `./irc`. |
| `-a CA_FILE` | Supply a private CA certificate for verified TLS. |
| `-E` | For supervisors only. Supply a nonblocking, read-only FIFO on stdin. EOF requests shutdown. Put this option last. |

## Work from another shell

One process owns the whole root. Each network has an `in` pipe for commands.
Each conversation has its own `in` pipe and an append-only `out` log.
List the actual paths before choosing a destination.

```sh
root="$HOME/gin-account"
find "$root" -type p -name in -print
find "$root" -type f -name out -print
```

For the examples below, substitute your network for `one` and your joined
channel for `#lobby`. See [path encoding](NAMING.md) for case and special characters.
Gin includes autojoin channels once Grappa reports that they are joined.
Use only approved plaintext destinations. Each write below has a real effect.
Check that Gin is running and the pipe exists before writing. Shell redirection
can create an ordinary file if the pipe is missing. The `test -p` guard
checks the path only at that instant. Keep the tree private and stable.
It cannot tell you whether Gin is reading. Check the foreground terminal
for errors and avoid concurrent changes to the directory.

```sh
net="$root/one"
room="$net/#lobby"
tail -n 20 "$room/out"
test -p "$room/in" && printf '%s\n' 'Hello from gin!' > "$room/in"
```

### Start a private conversation

```sh
test -p "$net/in" && printf '%s\n' '/query Bob' > "$net/in"
```

Gin waits for the server to list the query, subscribes and loads history
before processing new input. A path can appear before that finishes.
For a simple nick like `Bob`, Gin folds ASCII case and adds `@`.
There is no separate shell readiness signal. Verify the destination in
Grappa and check the owner terminal before sending. Input can wait while
history loads. If the write stalls, see [troubleshooting](#troubleshooting).

```sh
peer="$net/@bob"
test -p "$peer/in" && printf '%s\n' 'Hello Bob!' > "$peer/in"
tail -f "$peer/out"
```

### Control a channel

Write `/join #lobby` or `/part #lobby` to the network pipe, using the same
`printf` pattern as for `/query`. Window pipes accept these commands too.
Use PART to leave a known channel and JOIN to request re-entry. PART
suspends input for that channel. Wait for a confirmed joined state
before sending again. Other windows can continue. To add a completely
new channel, stop Gin, join through Grappa, confirm membership there,
then sign in again so Gin can discover it at startup.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| A writer hangs | Interrupt the writer. Check the owner terminal, the selected pipe and window state. A pipe may have no reader or be full. |
| A sent line is absent from `out` | Gin writes no local echo. Check the remote outcome before sending again. |
| Gin stops after a command | Check diagnostics and [allowed commands](CONTROL.md). Malformed input can stop the session. Use `//` for text beginning with a slash. |
| Root is locked | Look for another owner. Leave `.gin.lock` in place even after shutdown. |
| Login fails | The error names the preflight, authentication or terminal stage. For TLS or preflight errors, check the Grappa HTTPS origin, CA file and [protocol requirements](COMPATIBILITY.md). |

## Recovery

After a peer close or transient transport I/O failure, Gin can reconnect
once while idle. It validates the new subscriptions and query inventory,
then fetches bounded history for existing windows and rechecks queries
opened during the session. Previously logged rows may appear again.
Pending work, expiry, unsupported topology changes and repeated loss can
terminate the session.
Do not automatically resubmit a message with an uncertain result. On restart
use the same origin and root and authenticate again. Keep the persistent
`.gin.lock` file. Stop all owners before copying the private tree for diagnosis.

Gin saves the last confirmed REST ID only after appending the matching row
from a drained history batch. A higher live ID cannot advance that checkpoint.
Account plans above 64 WebSocket topics fetch one page of up to 100 recent
rows per window at startup and reconnect. Gin skips older remote history and
appends only rows newer than each window's existing checkpoint.
If you upgrade from a build that left the checkpoint at zero, the first
catch-up can repeat older messages. Gin preserves the originals.

A rejected checkpoint can leave a longer log and older processing evidence.
If identity or size differs, preserve the original files and investigate.
Do not truncate logs, edit checkpoints or loosen permissions. A checkpoint
cannot prove delivery or rule out a duplicate tail.

Gin allows up to 5 seconds to connect and 15 seconds per HTTPS request,
including login. Each WebSocket topic has 10 seconds to acknowledge a subscription.
Discovery has a 60-second deadline. The subsequent startup, including initial
history, has a 60-second deadline through 64 topics and 300 seconds above that.
The 128-subscription local limit includes account, network, status, own-nick
and conversation topics. If the full plan would exceed Phoenix's default of
100 topics, Gin omits unused network-level event topics. Status and conversation
subscriptions remain in the plan.
If startup fails, record the phase printed by Gin. For a history error, check
server availability and plaintext compatibility. Output errors report the
storage or checkpoint category when available. Stop all owners and inspect
the private tree before retrying. See the [live restart record](COMPATIBILITY.md). Keep logs,
credentials and private identifiers out of public reports.

## Try the installed workflow offline

From a clean source tree with the [build dependencies](DEVELOPMENT.md) available,
put the matching curl-config on PATH and run

```sh
make
python3 tests/test_install.py make
```

This stages the executable and manual under a temporary prefix containing
spaces, compares their bytes and modes, runs the installed CLI against synthetic
loopback HTTPS/WSS servers, then tests uninstall with an unrelated file present.
The multi-network case checks seven destinations across two networks. The FIFO
case opens a query, receives history and live rows, and uses shell redirection
for SEND, JOIN and PART. The server verifies the request order and bodies.
Separate cases exercise restart, a peer close and EOF shutdown. No external
account or Python runtime dependency is needed to run the installed binary.

## Check a development archive

Run `sh scripts/check-snapshot.sh` from a Git checkout. It uses committed
HEAD, creates two archives without gzip timestamps, compares them, checks
each file against the Git tree and builds a clean extraction. The staged
account test must pass before it writes the archive and SHA256SUMS under
`.build/gin-<commit>/`. This checks source reproducibility with the current
toolchain. Binary reproducibility and other platforms require separate checks.

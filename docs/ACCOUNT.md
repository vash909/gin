# Account CLI and local qualification

Gin runs in the foreground. One process owns the private root for an account.
Read chat from the window logs. The controlling terminal is for the hidden
password prompt and diagnostics. Only use plaintext destinations. TLS verifies
the server, but Gin cannot send or read encrypted queries.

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

## Account session

Only use an approved server and account. The following names are placeholders.
Give each account a fresh root in a trusted private parent. Never point the
account owner at an existing selected-window store to convert it. There is no
automatic migration. The account login keeps its bearer in memory.

```sh
umask 077
gin https://approved.example.invalid SyntheticUser -d "$HOME/gin-account"
```

Use `-a /path/to/ca.pem` for a private trust anchor. The default root is
`./irc`. Enter the password only at the terminal prompt. The trailing `-E`
option is for supervisors providing a nonblocking read-only FIFO on stdin.
EOF requests shutdown. An ordinary interactive session should omit it.

From another terminal, substitute an existing network and admitted window.
These commands have real effects. Use only separately authorized operations.

```sh
root="$HOME/gin-account"
tail -f "$root/one/@peer/out"
# In another shell, after admission
printf '%s\n' 'hello' > "$HOME/gin-account/one/@peer/in"
printf '%s\n' '/query Aaron' > "$HOME/gin-account/one/in"
```

A shell writer can block while there is no reader. A FIFO can exist before
the destination becomes eligible. Network FIFOs take explicit controls.
Window FIFOs also take messages and `//` to send a literal leading slash.
See [routing and lifecycle](DYNAMIC_FIFO.md) for the precise command grammar.
Do not infer membership, remote receipt or delivery from a successful write.
Gin does not echo outgoing messages into the log. Malformed commands can
stop the owner. Stop normally with Ctrl-C or SIGTERM.

## Recovery

A clean peer close can trigger one guarded reconnect. Pending work, expiry,
unsupported topology changes and repeated loss can terminate the session.
Do not automatically resubmit a message with an uncertain result. On restart
use the same origin and root and authenticate again. Keep the persistent
`.gin.lock` file. Stop all owners before copying the private tree for diagnosis.

The output append precedes checkpoint publication. A rejected output can leave
both files unchanged. A rejected checkpoint can leave a longer log and older
processing evidence. If identity or size differs, preserve the original files
and investigate. Do not truncate logs, edit checkpoints or loosen permissions.
An incoming tail can be duplicated. A checkpoint cannot prove delivery.

## Evidence still needed for a beta

Local fixtures cover the production CLI and synthetic protocol peers. They
cannot certify a deployed Grappa revision. The earlier selected-window
[smoke record](LIVE_TESTS.md) does not qualify this account workflow.
The [roadmap](../ROADMAP.md) still requires current platform and instrumentation
results, independent review, authorized live account tests, artifact checks
and explicit release approval. A development archive carries no release tag.

## Check a development archive

Run `sh scripts/check-snapshot.sh` from a Git checkout. It uses committed
HEAD, creates two archives without gzip timestamps, compares them, checks
each file against the Git tree and builds a clean extraction. The staged
account test must pass before it writes the archive and SHA256SUMS under
`.build/gin-<commit>/`. This checks source reproducibility with the current
toolchain. Binary reproducibility and other platforms require separate checks.

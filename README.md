```text
   :####:   ######   ###   ##
   ######   ######   ###   ##
 :##:  .#     ##     ###:  ##
 ##:          ##     ####  ##
 ##.          ##     ##:#: ##
 ##           ##     ## ## ##
 ##  ####     ##     ## ## ##
 ##. ####     ##     ## :#:##
 ##:   ##     ##     ##  ####
 :##:  ##     ##     ##  :###
  #######   ######   ##   ###
   :####.   ######   ##   ###

 —. .. -.
```

# gin

**Chat on [Grappa](https://github.com/vjt/grappa-irc) from your shell.**
Read a conversation with `tail`. Send a line with `printf`. One foreground
process handles your account across networks, with a directory per conversation.

[Quick start](#quick-start) · [Shell guide](docs/ACCOUNT.md) · [CLI reference](docs/CLI.md) · [Beta status](ROADMAP.md) · [Development](docs/DEVELOPMENT.md)

> **Pre-beta** · Linux (glibc and musl) and FreeBSD · C99 / POSIX.1-2008
>
> Use plaintext conversations only. Gin verifies HTTPS and WSS certificates
> and hostnames. End-to-end encryption is unsupported. Anyone with access to
> your logs can read them.

## Quick start

You'll need a Grappa account with a connected network and a joined plaintext
channel. Use the **Grappa HTTPS origin** for login. Grappa handles the IRC connection.

### 1. Build from the repository root

Use a C99 compiler, POSIX make, Jansson ≥ 2.14 and libcurl ≥ 8.23.0 with
TLS, asynchronous DNS and WS/WSS. Put the matching `curl-config` on your
`PATH`. See [build instructions](docs/DEVELOPMENT.md) for dependency setup.

```sh
make
.build/gin --version
```

### 2. Sign in from terminal A

Replace the example origin and username. Pick a fresh root under a private
directory you own. Enter your password at the hidden prompt and leave Gin running.

```sh
umask 077
.build/gin https://grappa.example.invalid alice -d "$HOME/gin-account"
```

### 3. Find a conversation in terminal B

```sh
root="$HOME/gin-account"
find "$root" -type f -name out -print
```

For simple names, Gin folds ASCII letters to lowercase in window names,
keeps the channel's leading `#` and prefixes queries with `@`. Here `#lobby`
and `Bob` belong to network `one`. Use the actual paths from your listing.

```text
gin-account/
└── one/
    ├── in          network commands
    ├── #lobby/     channel
    │   ├── in      write messages here
    │   └── out     read the conversation here
    └── @bob/       private conversation
        ├── in
        └── out
```

### 4. Read and send

Choose a joined, active window. The following example sends a **real message**.
A write can block without a reader. Check that Gin is still running first.

```sh
room="$root/one/#lobby"
tail -n 10 "$room/out"
test -p "$room/in" && printf '%s\n' 'Hello from gin!' > "$room/in"
tail -f "$room/out"
```

Press **Ctrl-C in B** to stop following the log. **Ctrl-C in A** stops Gin.
A successful write only puts data into the pipe. Gin never retries outgoing
messages automatically. Check an uncertain result before sending again.

## Shell reference

| Task | Where | What to write or run |
| --- | --- | --- |
| Follow a conversation | Shell | `tail -f "$room/out"` |
| Send text | Window `in` | `Hello!` followed by a newline |
| Send a literal leading slash | Window `in` | `//help` sends `/help` |
| Open a private conversation | Network `in` | `/query Bob` |
| Request a join or part | Network `in` | `/join #lobby` or `/part #lobby` |

Use `/join` to rejoin a known channel. Configure new channels in Grappa
before starting Gin. A pipe can exist while a query is still loading.
See the [shell guide](docs/ACCOUNT.md) for examples and troubleshooting.

## Before the first beta

[Live tests on Grappa 1.7.0](docs/COMPATIBILITY.md) confirmed channel and
private receipt, recovery of a message sent during a connection loss and
repeated restarts. Earlier startup failures remain unexplained. If Gin exits,
record the diagnostic and [preserve your logs](docs/ACCOUNT.md#recovery).
See the [roadmap](ROADMAP.md) for the remaining checks before `0.1.0-beta.1`.

## Explore

| Goal | Start here |
| --- | --- |
| Install locally or try an offline session | [Account guide](docs/ACCOUNT.md) · [Manual](man/gin.1) |
| Work with one selected window and a stored credential | [Session guide](docs/SESSION.md) · [Credentials](docs/CREDENTIALS.md) |
| Inspect local files without connecting | [Local commands](docs/CLI.md) · [Path names](docs/NAMING.md) · [Locking](docs/LOCKING.md) |
| Understand the implementation | [Architecture](docs/ARCHITECTURE.md) · [Protocol](docs/PROTOCOL.md) · [Upstream snapshots](docs/upstream/grappa/README.md) |
| Contribute | [Build and test](docs/DEVELOPMENT.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) |

Gin is an independent frontend inspired by [ii](https://tools.suckless.org/ii/).
[MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

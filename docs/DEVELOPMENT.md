# Development

The [verified-WSS native connection API](CONNECT.md) provides root-first
subscriptions through libcurl >=8.23.0. The [production session owner](SESSION.md)
composes verified startup and live selected-window plaintext reception in the
CLI. The 18.4 development candidate composes FIFO send/control, native
liveness and bounded history/restart recovery; qualification remains pending.
No live Grappa interoperability is claimed.

The [isolated discovery and gated-auth APIs](DISCOVERY.md) are exercised by
`make check` in every existing compiler/platform lane. Decoder unit tests and
real native HTTPS fixtures use synthetic policies, not a qualified gin wire
declaration. No CLI/network-runtime integration is introduced.

## Requirements

The executable needs a C99 compiler, POSIX.1-2008 headers/libc and POSIX make.
The whole application requires libcurl >=8.23.0 with TLS, asynchronous DNS
and WS/WSS enabled. Older stock packages are insufficient; use the pinned
[native curl recipe](CONNECT.md) when necessary. Account authentication requires Jansson >=2.14. Tests use Python 3 and OpenSSL, never at runtime. See
[HTTP.md](HTTP.md) for API limits, curl-config/pkg-config overrides and the
pinned user-prefix musl TLS recipe.
No SDK, Grappa checkout, BEAM, Node, containers or cloud credentials are needed.

On Debian/Ubuntu, inspect tools without changing the system:

```sh
sh scripts/bootstrap.sh
```

Explicitly install the development toolchain and planned adapter headers:

```sh
sh scripts/bootstrap.sh --install
```

This installs system packages through apt and sudo; it does not modify shell
startup files, download arbitrary installers or start services. It includes GCC,
Clang/static tools, make/BSD make, musl, GDB, Valgrind, cppcheck, ShellCheck,
Python 3, pkg-config and libcurl/Jansson/OpenSSL development packages.
libcurl and Jansson are linked; libwebsockets is not required. Package
installation alone does not establish the required curl version or WS support.

Set environment `CURL_CONFIG` to select the host `curl-config` checked by
`scripts/bootstrap.sh` and used by the host builds in `scripts/check.sh`;
it defaults to `curl-config`. Ordinary `make` still takes an explicit
command-line `CURL_CONFIG=`. Use `CURL_CONFIG_MUSL` only for the genuine-musl
gate in `scripts/check.sh`. The pinned musl recipe in
[HTTP.md](HTTP.md) is a Linux developer toolchain recipe, not a FreeBSD
requirement.

On FreeBSD use
the base C compiler/make and packaged Python 3, curl, Jansson, pkgconf and OpenSSL. The full Linux development gate uses
Linux-specific developer packages, but the application itself does not.
Install optional analysis tools through the host package manager.

## Build and verify

```sh
make
make check
sh scripts/check.sh
# Optional complete Linux matrix:
CURL_CONFIG_MUSL="$GIN_MUSL_PREFIX/bin/curl-config" sh scripts/check.sh --full
```

The default local gate runs documentation/integrity checks, CI policy regressions,
one native `make check` and the staged-install fixture. It does not require the
optional Clang, musl or analysis toolchains. Clean first when changing compiler
or flags: Make does not track command-line compiler options in existing outputs.

`--full` adds ShellCheck/cppcheck, complete GCC/Clang, genuine musl and sanitizer
suites, BSD make build/graph/install checks, NDEBUG C units and local Valgrind
coverage. `scripts/check-valgrind.sh` is the complete local inventory; it builds
drivers through `make check-build` without rerunning ordinary integration tests.
The explicit privileged fixture script is CI-only and is never invoked by the
default local gate. All checks use synthetic loopback services, never Grappa.
Build outputs live in `.build/`; `make clean` removes that whole directory, so
keep dependency SDKs and long-lived logs under a separate configured TMPDIR.

Run the standalone local memory checks with a non-sanitized build:

```sh
make clean
sh scripts/check-valgrind.sh
```

Install Valgrind through the host package manager (for example,
`sudo pacman -S --needed valgrind` on Arch Linux). Verify an actual program
under Memcheck, not only `valgrind --version`. Some distributions require
matching loader/libc debug symbols; retain build-ID matching and the strict
error/leak exits. A user-owned installation may live in ignored `.tooling/`,
which survives `make clean`. Select its launcher through `PATH` and its
development headers through `C_INCLUDE_PATH` when using the strict fixture
targets. Keep package provenance and host-specific setup in that local prefix,
outside tracked sources. Neither Valgrind nor these environment overrides are
runtime requirements of gin.

Make targets have distinct roles:

- `make check`: the complete ordinary C/Python behavior suite.
- `make check-build`: compile the complete suite's binaries without running tests.
- `make check-unit`: run the ordinary in-process C unit/fault cases, including
  argument modes; used for the NDEBUG lane without TLS/PTY integration fixtures.

Individual portable checks:

```sh
make clean
make CC=clang check
make clean
bmake CC=cc check-build
python3 tests/test_make_dependencies.py bmake
python3 tests/test_install.py bmake
make clean
make CC=musl-gcc CURL_CONFIG="$GIN_MUSL_PREFIX/bin/curl-config" \
  JANSSON_CFLAGS="-I$GIN_MUSL_PREFIX/include" \
  JANSSON_LIBS="-L$GIN_MUSL_PREFIX/lib -ljansson" LDFLAGS=-static check
```

Use strict warning flags supplied by the Makefile even when overriding CFLAGS.
Sanitizers and Valgrind are development-only, not runtime requirements.
ASan uses a non-PIE executable in the Linux gate to avoid address-space mapping
collisions on hosts with restrictive/randomized mappings; this is not a
production build setting. CI tests the non-sanitized executable as well.

## Pure Phoenix TEXT testing

The [Phoenix API](PHOENIX.md) adds no dependency or runtime command. Every
`make check` lane runs `.build/test_phoenix` (real codec/owned cleanup),
`.build/test_phoenix_stream` (real collector + real codec, split and fault cases),
`.build/test_phoenix_collect` (standalone decode facade, collector contract only)
and `.build/test_phoenix_refs` (independent local counter). The facade must not
link the actual codec; otherwise it defines decode twice. The real core unit
includes `src/phoenix.c` for test-only allocation failure/wipe checks; the real
stream unit includes `src/phoenix_stream.c` and separately links the core.
Makefile prerequisites include the implementation files, without compiling an
included source twice. Isolated Jansson allocator injection is test-only and
restores the allocator after freeing every DOM. Some internal library allocation
failures may be classified as malformed JSON; no perfect OOM classification is
claimed. All four units also run under the local Valgrind script and
the optional `--full` profile; complete platform/musl/sanitizer suites and NDEBUG
units include them.
Fixtures need no server and do not qualify a real WebSocket connection.

## Native history testing

[History and bounded gap recovery](HISTORY.md) use separate page/live, request-path,
recovery, presentation and native-fetch boundaries. `make check` includes real
owned constructors and allocator faults (`test_history_page`, `test_history_owned`),
actual borrowed-frame validation (`test_history_live`), real-constructor recovery
with private boundary/failure state (`test_history_recovery`), isolated request
encoding (`test_history_path`), a deterministic JSON-key work bound
(`test_history_evidence`) and presentation-only goldens (`test_render_plain`).
Path validator facades are not route or JSON qualification; the real native HTTPS
suite exercises those together. The evidence unit and owned/whitebox units include
implementation files privately: list them as prerequisites, never link twice.

`test_history_http.py` uses `GIN_HISTORY_DRIVER` to select the private HTTP driver;
`test_history.py` uses `GIN_HISTORY_WSS_DRIVER` for the composed WSS/HTTPS owner.
Both use `GIN_HISTORY_PREFIX` for instrumentation. Their normal defaults point to
separate `.build` binaries. All native compiler/platform lanes execute them; the
local Valgrind suite retains strict leak/error policy. No live Grappa,
recipient delivery, encrypted inbox, persistent checkpoints or connected CLI is
qualified by these fixtures. IDs and timestamps are not interchangeable, and
unrelated event counters are not state-readiness barriers. The composed fixture
also starts a second native process against the same server and output root,
using a caller-retained successful processing anchor. It checks preserved output
bytes/inode, reacquired root locking and fresh subscriptions; it does not persist
that anchor or simulate a crash between append and checkpoint. During synchronous
HTTPS, live bytes wait in the WSS socket; callbacks run afterward, before REST
page admission. This is not concurrent callback execution or a server replay
barrier. Intentional process teardown waits for the old socket handler to close
before beginning the next session.

## Native liveness testing

The [native liveness policy](LIVENESS.md) adds a pure capped-backoff unit,
private translation-unit clock/I/O tests and verified local HTTPS/WSS fixtures.
All `make check` lanes include them. `GIN_LIVENESS_DRIVER` selects a private
native driver and `GIN_LIVENESS_PREFIX` supplies an instrumentation wrapper;
Valgrind runs in the optional full local profile. Shims are test-only and do not
qualify real libcurl/TLS behavior; native fixtures cover that separate boundary.
Production `connect` composes startup and selected-window plaintext reception.
It does not yet use the native heartbeat/reconnect policy; live Grappa
compatibility remains unqualified.

## Owned topology testing

The [topology API](TOPOLOGY.md) adds no dependencies. `make check` includes the
real pure snapshot/ownership unit, a separate read-accessor-facade lookup contract
unit, and synthetic verified-HTTPS fetch fixtures. The pure unit includes the
actual core translation unit to inject deterministic owned-allocation failures;
never link that unit with a second `src/topology.c`. The lookup facade unit links
only lookup plus naming, not real parser accessors. Production has no allocation
fault flags or replacement global Jansson allocator.

`scripts/check.sh --full` runs these through GCC, Clang, genuine static musl
and sanitizer suites, adds NDEBUG units and BSD make build/graph/install checks,
and runs pure/lookup/fetch tests through the local Valgrind script.
`GIN_TOPOLOGY_DRIVER` selects a private fetch driver; `GIN_TOPOLOGY_PREFIX` instruments fixture requests. None of this
qualifies a live Grappa deployment. Linux, FreeBSD CI remain required.

## Install without root for inspection

```sh
make DESTDIR="$PWD/.build/stage" PREFIX=/usr install
.build/stage/usr/bin/gin --version
make DESTDIR="$PWD/.build/stage" PREFIX=/usr uninstall
```

Normal installation can use `PREFIX="$HOME/.local"` without sudo. The manual
is installed under `share/man/man1`. No service or shell startup integration is
installed. Running gin or activating future network access is always explicit.

## CLI/configuration scope

The [CLI contract](CLI.md) covers implemented `init`, read-only `check` and
explicit bounded `-f` parsing. `tests/test_cli.py` exercises these through the
same `make check` path used by compiler, sanitizer and platform CI gates.
`tests/test_naming.c` is compiled and run by **every** `make check` compiler,
sanitizer and platform suite. BSD make builds the same binaries and verifies
the dependency graph and installation without repeating runtime integration.
The codec tests cover canonical round trips,
malformed/alias decoding, ASCII/Unicode distinctions, output capacities and
raw/expanded boundaries. UTF-8 boundary cases measure bytes and expansion.
Black-box tests cover CHANTYPES/config precedence, case-disjoint network paths,
strict UTF-8, encoded-path symlink/hardlink/mode rejection and log/inode reuse.
See [NAMING.md](NAMING.md) for API and pre-beta migration policy.
Configuration loading and naming link only libc. Tests use private synthetic files;
foreign-owner tests require root and are skipped in ordinary developer runs.
`tests/lock_holder.c` and `tests/test_locking.py` also run in every `make check`
path. The pipe-controlled C child keeps assertions enabled under `-DNDEBUG`;
explicit readiness/release handshakes and confirmed child exit replace sleeps.
They cover held-root API use, cross-target/relative-alias contention,
independent roots, ordinary and SIGKILL release, persistent inode/data reuse,
partial-layout recovery, unsafe locks and read-only checks during ownership.
Children have bounded watchdogs and are always reaped. See
[LOCKING.md](LOCKING.md) for the process-associated lock ownership contract.
`tests/test_input.c`, `tests/fifo_consumer.c` and `tests/test_input.py` run in
every `make check` path, including sanitizers. They exercise real pipes/FIFOs,
fixed buffer bounds, invalid-record discard/resync, coalescing, EAGAIN, observed
EOF and invisible writer handoff, cooperating atomic writers, safe access and
root-lock retention. See [INPUT.md](INPUT.md) for the byte policy and limitations.
Assertions remain enabled under `-DNDEBUG`. New foreign-owner cases run in the
existing isolated privileged CI lane; non-root local runs skip them.
No test needs credentials or a live server. Foreground `run` now implements
local-only input, not sending. `tests/test_runtime.py` and its test-only C
consumer run in every make check path. See [RUNTIME.md](RUNTIME.md) for the
callback API, CPU/resource tests, EOF policy and signal ownership contract.

## Connected FIFO integration checks

The real CLI fixtures `test_session_outbound.py`, `test_session_controls.py` and
`test_session_query.py` exercise same-process SEND/JOIN/PART/QUERY with verified
local HTTPS/WSS and continued selected-window reception. Operation receipts,
partial-TEXT admission and actual-owner clock/stop seams have separate fixtures.
Native make check and strict Valgrind run these checks; setup and connected
invocations honor the binary/instrumentation overrides. Tests use synthetic
accounts, not live services, membership or recipient-delivery evidence.

## GitHub workflow

Work on a branch and open a PR. Main requires a PR and the successful `gate`
check, with up-to-date status checks and admin enforcement. No minimum review
approval is required for a single-maintainer repository. Never bypass checks.

CI runs:

- Linux GCC/Clang builds/tests and staged install/uninstall.
- FreeBSD base compiler/make tests in a pinned VM action.
- Complete musl tests, BSD make build/graph/install checks and NDEBUG C units.
- ShellCheck, cppcheck, documentation checks and ASan/UBSan on Linux.
- Privileged filesystem rejection checks in the ordinary GCC job.
- A fail-closed aggregate `gate`. Runtime changes require every platform and
  analysis job to succeed; failures, cancellation and unexpected skips fail it.

PRs changing only the explicit documentation allowlist (root project guides,
`docs/` Markdown and upstream manifests/licenses/checksums, `man/gin.1` and
`LICENSE`) run document links, snapshot checksums and CI selection/gate tests.
Unknown paths, mixed changes, scripts, tests, Makefile and workflow/action changes
always select the runtime matrix. Empty diffs conservatively select it too.
The gate requires successful classification and documentation checks and accepts
runtime skips only for that explicitly classified documentation profile. Pushes
to main and manual dispatches always run the runtime matrix.

Native Linux curl SDKs and the separate musl SDK are cached by pinned build
recipe, OS/architecture and installed compiler/development-package versions.
There are no fallback cache keys or caches of application test results. Cache
misses run the existing checksum-verified recipes; FreeBSD keeps its native SDK
build. GCC and Clang both retain their complete ordinary suites, as do musl,
FreeBSD and ASan/UBSan. Valgrind is not installed or executed by GitHub Actions
and is not a merge prerequisite. Its complete fixture coverage and strict failure
policy remain available locally through `sh scripts/check-valgrind.sh` and
`sh scripts/check.sh --full`. Record the tested commit and result when running
it for memory/ownership/cleanup changes or release qualification. A green CI
result does not imply that Valgrind ran. Privileged filesystem checks stay in
GitHub Actions, in the ordinary GCC job.

Workflow permissions default to read-only; third-party actions are pinned to
full commit SHAs. Fork PR code has no deployment credentials. Passing main
builds upload a source archive and SHA-256 checksums with short retention.
These are source snapshots, not a working-client release or signed binaries.
There is no automatic production deployment or release publication. The beta
release procedure is roadmap item 20 and must wait for real interoperability.

CI does not exercise a live Grappa server. Protocol fixture checks and opt-in
live qualification are separate future work; never describe a filesystem test
as a successful chat exchange.

## Refresh upstream references

Read the [offline snapshot and update policy](upstream/grappa/README.md), then
review upstream changes at an explicit commit against that reference. Verify
the copied files without a network connection:

```sh
(cd docs/upstream/grappa/87daa4cca9b41fbd6c5f93cb40d6848193f425f9 && sha256sum -c SHA256SUMS)
```

Checksums verify file bytes, not upstream authenticity or runtime compatibility.
Documentation-only changes need provenance, license, checksum and link review,
not a local application test run. Existing required PR CI still runs normally.

Keep old snapshots unchanged, add a new revision directory and update the active
pointer and gin's guides together through a PR. Review the source linked in
[PROTOCOL.md](PROTOCOL.md) before raising a feature floor; add implementation
fixtures when behavior changes. Do not import Grappa's runtime source tree or
auto-regenerate a claimed contract from upstream main. Each future release must
record the qualification evidence specified in [COMPATIBILITY.md](COMPATIBILITY.md).

The [incoming-event renderer and append API](RENDER.md) produces owned,
bounded records. The connected owner now uses it for selected-window plaintext
reception and checked append through its held root, outside transport callbacks.
Native loopback HTTPS/WSS fixtures are not live Grappa qualification.

Plain-send native tests are part of `make check`: `tests/test_send.py` composes
a real FIFO, HTTPS and WSS receive path outside callbacks. `GIN_SEND_PREFIX`
selects an instrumentation wrapper and `GIN_SEND_DRIVER` a private driver.
See [SEND.md](SEND.md) for limits and scope; fixtures are not live qualification.

Minimal-control tests also run in `make check`: the command parser unit, REST
control unit/FIFO fixtures, deterministic query short-write unit and real
FIFO/WSS query matrix. `GIN_CONTROL_PREFIX` and `GIN_QUERY_PREFIX` select
instrumentation wrappers; their corresponding `_DRIVER` variables select private
driver executables. Query fixtures widen only instrumented setup/normal-reply
budgets, retaining the separate short silent-deadline case and exact wire/order
assertions. The local `--full` profile includes these under Valgrind; CI
runs the local root-rejection case in its existing isolated privileged lane.
See [CONTROL.md](CONTROL.md). `gin run` still cannot execute these commands.

## Connected live-reception fixtures

`test_session_reception.py` exercises the real CLI against synthetic local
HTTPS/WSS, including selected channel/DM output, source qualification and
metadata ordering. Like the other session fixtures, it honors
`GIN_SESSION_BINARY` for the installed executable and `GIN_SESSION_PREFIX` for
instrumentation; neither is a public runtime mode. Nonselected traffic must not
produce other output windows. These fixtures do not contact a live Grappa host.

`make check` also runs the copy-owned live queue tests, private clock/argument
checks, raw/decoded JSON fidelity tests and `test_session_topology_fidelity`.
The latter requires valid normal controls, then tests 256 isolated Jansson
allocation-failure positions in each of BOOT, direct query replacement and the
projection's hidden constructor reparse. Every successful decode must preserve
original authoritative values; rejection must not publish output. The shared
evidence checker is allocation-free, bounds depth and checks structure, strings,
integers, booleans and null; unused real metadata is type-checked only, not a
claim of exact floating-point value preservation or arbitrary dependency memory
safety. The local `--full` and standalone strict Valgrind inventory includes
these tests. No receipt from an earlier decoder build qualifies a changed
linked decoder or current-head CI.

The [18.4.1 resource-admission evidence](RESOURCE_ADMISSION.md) maps incremental
filesystem/checkpoint/output fault cases and the real capacity boundary to their
registered tests, including explicit quarantine and legacy cleanup limits.

The [18.4.2 focused-history evidence](FOCUSED_HISTORY.md) maps the retained and
expanded HTTPS/WSS scenarios, deterministic clock/stop/pressure/output seams,
and guarded handoff units. Run `make check-account-history-one` for the native
fixture, or `make .build/test_account_history_one .build/test_history_handoff`
then run those units directly. Local Valgrind checks execute the complete native
fixture and `check-history-one-units-valgrind`; no live server is contacted.

The [18.4.3 dynamic owner evidence](DYNAMIC_ADMISSION.md) maps actual account
HTTPS/WSS admission, interleaving and failure fixtures. Run
`make check-account-dynamic` or local `make check-account-dynamic-valgrind`;
both execute the complete fixture, with no live credentials or external writes.

The [18.4.4 FIFO/lifecycle evidence](DYNAMIC_FIFO.md) adds the unfiltered actual
account input fixture to both dynamic targets. It covers new SEND/control,
buffered input under pending/revoked authority, channel suspension/resumption
and actual terminal receipts. The private observer adds no network mock or
production environment override. GitHub CI still executes no Valgrind.

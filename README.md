# codex-custom

This repository pins the upstream [OpenAI Codex](https://github.com/openai/codex)
repository as a submodule at commit `bbbd405283202f44a80ebe5efae8f9d0ba8881c6`
from upstream `main`. The custom version is `0.178.0-k.24231465`. It carries a
small, ordered patch series:

1. [`patches/codex-customizations.patch`](patches/codex-customizations.patch)
   contains the UI, Reserve opt-out, release version, capacity-retry code, and
   outgoing request metadata compatibility fix.
2. [`patches/codex-customizations-tests.patch`](patches/codex-customizations-tests.patch)
   contains their corresponding test assertions and snapshots, including the
   custom version snapshots.
3. [`patches/exit-on-quota-exceeded.patch`](patches/exit-on-quota-exceeded.patch)
   implements supervised exit, durable queued-input/draft handoff, and race-free
   `codex resume SESSION_ID --start-immediately` continuation together.
4. [`patches/auth-file.patch`](patches/auth-file.patch) adds the custom-build
   hidden credential-slot arguments. They select one auth file and join the
   generic broker lock protocol, including serialized refresh and persistence,
   without moving the rest of Codex state.
5. [`patches/cybersecurity-abort-bell.patch`](patches/cybersecurity-abort-bell.patch)
   rings the terminal bell when a turn is aborted by the cybersecurity policy.
6. [`patches/writable-file-sandbox.patch`](patches/writable-file-sandbox.patch)
   keeps exact regular-file write grants usable on Linux without attempting to mount
   repository metadata beneath a file. Directory metadata protections remain unchanged.

The original code patch sets the custom release version, retries typed
model capacity errors, and suppresses three selection boxes:

- `Retry with a faster model` / `Dismiss and keep waiting` / `Learn more`
- `Dismiss and keep waiting` / `Learn more`
- `Approaching rate limits` / switch to a lower-cost model

Upstream status: safety-buffering auto-dismiss remains open
([#32139](https://github.com/openai/codex/issues/32139),
[#32815](https://github.com/openai/codex/issues/32815)); the rate-limit nudge has
a persistent opt-out ([#6433](https://github.com/openai/codex/pull/6433)).

For the safety-buffering prompts, it acts at the TUI boundary immediately after
Codex creates the selection view, dismissing that view exactly as the no-op
`Dismiss and keep waiting` choice would. It deliberately does **not** disable or
bypass server-side safety buffering, change models, cancel the turn, or hide the
ordinary working status. Codex continues waiting for the original response.

For the rate-limit model-switch prompt, it immediately performs the existing
`Keep current model (never show again)` action: the current model is preserved,
the view is dismissed, and `notice.hide_rate_limit_model_nudge = true` is
persisted to `config.toml`. This does not change rate-limit accounting,
informational threshold warnings, or hard-stop behavior.

Reserve is disabled at the TUI account-usage boundary, independently of that
older prompt opt-out and without a configuration switch. Reads do not advertise
Reserve support. Unsolicited `luna_reserve` banners and `gpt-reserve` fallback
candidates are filtered before task settings or queued input can be affected,
including responses from older app servers. Usage information, errors, and
supervised credential rotation remain intact. Explicitly selecting a model or
resuming a session already saved with that model is not rewritten by this policy;
an existing Reserve session must be switched back manually. Other backend banner
types and non-Reserve fallback candidates are unchanged.

Typed `ServerOverloaded` model-capacity errors use the same bounded stream
retry budget, server retry advice, exponential backoff, and transport fallback as
`RateLimitExceeded` for sampling and streaming remote compaction. The retry budget
is shared with other retryable stream errors, not reset by switching error types.
Retries remain interruptible. With
`--exit-on-quota-exceeded`, only a terminal capacity error after retries are
exhausted on the primary thread requests a supervised restart; retry notifications
from either the main thread or a subagent do not stop the instance. The final error retains its
model-capacity classification, separate from quota and usage-limit errors.

API `QuotaExceeded` errors keep retrying the same request and credential until success or
cancellation. Sampling, streaming remote compaction and local compaction use waits of 5, 10, 20,
40, then 60 seconds, honoring server retry advice when present. These failures have their own
retry count and do not exhaust the normal stream retry budget, abort the turn, or trigger Kai
credential rotation. ChatGPT account `UsageLimitReached` errors retain supervised rotation.

The companion test patch has no runtime effect. It keeps the original
customizations' tests separate from their implementation and records the
expected auto-dismissed UI and `0.178.0-k.24231465` snapshot output.

The quota patch adds `--exit-on-quota-exceeded` to interactive Codex. With the
flag present, a terminal typed `UsageLimitExceeded` error from the primary
thread follows the normal notification path and then
requests the same shutdown-first exit used by an ordinary interactive quit.
Subagent errors follow normal notification routing without requesting a restart,
even when the subagent is displayed. This restriction also applies to capacity,
invalid-credential, and disconnected-stream recovery.
After the app server, threads, terminal, and telemetry have been cleaned up,
the CLI emits one final unstyled line, flushes it, and returns process status
`75` (`EX_TEMPFAIL`) through normal unwinding. The status is the authoritative
quota signal; the line points at a durable companion file:

```text
codex+k (CODEX_UUID_WHICH_YOU_CAN_USE_TO_RESUME): supervised exit {"version":3,"outcome":"quota-exhausted","unavailable_until":1789000000,"handoff_path":"/…/rollout.jsonl.codex+k-…-handoff.json"}
```

Managed credential refresh failures also use this marker, with
`"outcome":"credential-invalid"` and `"unavailable_until":null`. Only terminal
expired, reused, revoked, or invalid-grant responses qualify. Quota reset times
come from the authority's exhausted usage windows; unavailable times are null.

Typed model-capacity errors use `"outcome":"model-capacity"` and
`"unavailable_until":null`. The supervisor passes this reason to its credential
provider so the credential can be returned and account selection can prefer
accounts that have not recently refused capacity.

Terminal stream disconnects use `"outcome":"stream-disconnected"` with no
credential failure or unavailable time. This includes the processing failure
`stream disconnected before completion: An error occurred while processing your request.`
after retries finish.

Outgoing standard and Responses Lite requests omit `content_item_metadata`,
which the deployed API rejects, including when resuming saved history. Other
metadata and the persisted conversation remain intact.

An external supervisor should interpret the marker only after status `75` and
search backward through its captured PTY tail so terminal cleanup output after
the marker cannot hide the recovery request. A missing or malformed marker at
that status is a hard error. Marker-looking output accompanying any other status
is ordinary output.

The sidecar is written atomically with mode `0600` beside the rollout (or in the
persistent sessions directory if that path cannot be resolved). It contains the
exact model/config recovery arguments, each rejected steer, pending steer, and
queued follow-up as a separate message, including its delivery status, plus unsent
composer text and shell mode, attachments, mention bindings, and pending paste contents. A
supervisor validates the sidecar, performs any out-of-process recovery required
by its own policy, and passes the path to the hidden
`codex resume ... --start-immediately --restore-input-handoff PATH` option. Codex
restores each saved message into the normal queue independently, submits
`You were interrupted, continue work` through the initial-message path ahead of
them, and puts the unfinished draft back in the composer. Saved messages follow in
their original order, one per turn. The sidecar is retained after restore for at-least-once delivery if the
restarted process exits again before all queued input is delivered. Other retryable
errors and runs without the flag retain their existing behavior. The flag can be
supplied to a fresh interactive run or to `codex resume` and `codex fork`.

Supervised interactive runs and runs using managed credential slots use the
embedded server, not upstream's shared daemon. This keeps credential selection,
lock ownership, and shutdown within the supervised process. Input awaiting image
preparation is returned to the queue before the handoff is saved. Pasted image files referenced
by the saved queue or draft survive TUI exit cleanup.

The start-immediately continuation preserves manually paused goals and leaves active goals active.
It reactivates goals stopped by quota exhaustion or a recoverable error (`usage_limited` or
`blocked`), then submits `You were interrupted, continue work` as soon as startup quota recovery
permits. A paused goal's interrupted conversation can continue without enabling automatic goal
turns. Budget-limited and completed goals remain unchanged. This uses the existing initial-message
path, which starts a turn when idle
or steers a running turn. Goal activation can start an automatic turn while the
quota read is pending; treating the continuation as an ordinary queued follow-up
would leave it waiting for that turn to finish. No recovery interrupt is sent, so an
already-running continuation is not cancelled. Restored follow-ups
remain queued in order, and the unsent draft remains in the composer.

Recovery arguments use the live primary widget's model, provider, tier, and reasoning
settings while that thread is displayed. The cached primary session is used when
viewing a different thread. Previously the cache always won, so an exit between
`/fast` changing the widget and its asynchronous cache update could write the old
tier into the handoff and carry it into subsequent restarts. Both enabling and
disabling Fast mode are preserved, without taking a displayed subagent's settings.

Versions use `<major>.<next-stable-minor>.<patch>-k.<commit-first8>`. For a new
upstream pin, take the latest stable upstream release, increment its minor version,
and reset the patch version to zero. Increment the patch version for downstream
fixes at the same upstream pin. Append `-k.` and the first eight characters of the
pinned upstream commit.
For example, stable `0.162.1` and commit `c22a06c1807…` produce
`0.163.0-k.c22a06c1`. Builds use that exact commit; installation never fetches
a moving upstream branch.

The auth-file patch exposes one complete, generic managed-credential protocol:
`--auth-file PATH`, `--credential-protocol-version 2`,
`--credential-use-lock PATH`, `--credential-use-lock-mode shared|exclusive`,
`--credential-mutation-lock PATH`,
`--credential-startup-socket PATH`, and `--credential-startup-nonce HEX`.
These hidden global arguments are process-local and cannot leak into commands
launched by Codex. Supplying any one requires the complete set, and unsupported
protocol versions are rejected. Managed credentials always use file storage,
including when configuration selects keyring storage. The auth file is used for
reads, writes, refreshes, and deletes; relative auth paths are
resolved under `CODEX_HOME`. Sessions, SQLite, configuration, plugins, and
skills continue to use the ordinary `CODEX_HOME`.

The two lock files are created and managed by the credential provider, not
Codex. Codex opens them without `create` and requires private, single-link,
caller-owned regular files. It connects to the private startup socket, sends
`READY <nonce>`, and receives `GO <nonce>` with the caller's already locked use
descriptor via `SCM_RIGHTS`. Shared and exclusive modes both transfer without
an unlock/relock gap. No credential is accessed before the descriptor arrives.
Codex retains its descriptor until process exit, including app-server runs;
normal exit, forced termination, and crashes therefore unlock through ordinary
OS cleanup. Every credential write or delete acquires the mutation file
exclusively. A provider can safely replace or reclaim a slot by acquiring the
use file exclusively and then the mutation file exclusively. All participants
use that lock order. Managed auth writes atomically replace and durably flush
the shared file, so concurrent consumers never read a partial token update.

The auth-file patch keeps the mutation lock across the complete
reload, authority request, and persistence transaction. A second process then
reloads the newly issued refresh token instead of replaying a stale one. Codex
does not create adjacent `.refresh.lock` or `.json.lock` files or a home `auth.lock` for managed
credentials; the explicit broker mutation lock serializes refresh and persistence,
including workspace-switch writes. Each broker slot holds a single login, so adding a second
saved account is disabled for managed credentials. Invocations without any downstream
credential arguments retain the ordinary Codex auth path and behavior.
OAuth refresh failures retain response bodies only long enough to classify them internally; logs
and returned transient errors expose only the HTTP status and a closed, nonsecret failure class.
No backend body, error code, or free-form message is emitted.

Broker-managed credentials share local conversation history across accounts and workspaces.
The auth-file patch disables the app server's current-account discovery filter and optional CLI
resume account check only after the process joins the managed credential protocol. Kai's resume
picker, searches, and exact-session recovery can therefore use existing account-scoped transcripts
after credential rotation. Creator IDs and transcript headers remain intact; no migration is needed.
Ordinary logins retain upstream account filtering and resume checks.

Run the broker and history regression against a built or installed custom CLI:

```sh
python3 tests/managed-history.py --codex "$HOME/.local/bin/codex"
```

The cybersecurity-abort-bell patch emits an unconditional terminal BEL when a
typed `CyberPolicy` rejection reaches the dedicated abort notice. It does not
depend on desktop-notification settings or whether the terminal is focused.

## Install

Native macOS builds require the Xcode Command Line Tools. Install them once if
they are not already present:

```sh
xcode-select --install
```

On Ubuntu or Debian, install the native build prerequisites once:

```sh
sudo apt install libssl-dev libcap-dev pkg-config
```

Then build and activate the custom Codex:

```sh
./install.sh
```

The installer supports native arm64 and x86_64 builds on macOS and Linux. It:

1. requires the pinned submodule to be clean;
2. creates a disposable Git worktree and applies the patches in order there,
   keeping the pinned submodule clean even when Cargo refreshes a release
   lockfile;
3. verifies the published V8 sandbox archive and Rust bindings against the
   pinned checkout's checksums, then supplies them to Codex's canonical package
   builder so local builds can include `codex-code-mode-host` without Bazel.
   The package also includes `codex-exec-server`, `rg`, and, on Linux, `bwrap`;
4. builds with release debug information disabled to reduce peak disk use during linking,
   then strips the three packaged Codex binaries;
5. restores the submodule to its clean pinned state, including after failures;
6. installs a timestamped package under
   `~/.local/lib/codex-custom/releases/`; and
7. atomically points `~/.local/bin/codex` at the new package.

Rerunning the installer skips the build when the active package already matches
both the pinned Codex commit and the ordered patch-series digest and its launcher
and bundled executables are intact.

It uses the existing `~/.codex` directory, so authentication, configuration,
sessions, skills, and plugins remain in place. The official standalone package
is not modified.

The custom version is stamped into the patched Cargo workspace and package.
The exact source commit and patch digest are also recorded in the installed
release directory name. Running `codex update` from this custom package does not
replace it: Codex cannot detect a supported update method and asks for a manual update.
Update this installation by bumping the pin as described below and running
`./install.sh` again.

Set `CODEX_CUSTOM_INSTALL_ROOT` to override the package location. The default is
`~/.local/lib/codex-custom`.

## Manual build

Initialize a checkout and apply the customization:

```sh
git submodule update --init --recursive
patch_bundle=$(mktemp "${TMPDIR:-/tmp}/codex-custom-patch-series.XXXXXX")
cat \
    patches/codex-customizations.patch \
    patches/codex-customizations-tests.patch \
    patches/exit-on-quota-exceeded.patch \
    patches/auth-file.patch \
    patches/cybersecurity-abort-bell.patch \
    patches/writable-file-sandbox.patch >"$patch_bundle"
git -C codex apply --check "$patch_bundle"
git -C codex apply "$patch_bundle"
rm -f -- "$patch_bundle"
```

Build a native package with the same verified V8 inputs as the installer.
The wrapper takes the target triple first and passes the remaining arguments to
the upstream package builder.

```sh
CODEX_REPO_ROOT="$PWD/codex" \
CARGO_PROFILE_RELEASE_DEBUG=0 \
python3 build-package.py "$(rustc -vV | sed -n 's/^host: //p')" \
    --variant codex \
    --cargo-profile release \
    --package-dir "$PWD/codex-package"
```

To return the submodule to its pinned clean state:

```sh
git -C codex apply --reverse ../patches/writable-file-sandbox.patch
git -C codex apply --reverse ../patches/cybersecurity-abort-bell.patch
git -C codex apply --reverse ../patches/auth-file.patch
git -C codex apply --reverse ../patches/exit-on-quota-exceeded.patch
git -C codex apply --reverse ../patches/codex-customizations-tests.patch
git -C codex apply --reverse ../patches/codex-customizations.patch
# Restore Cargo-generated local-package version metadata.
git -C codex restore -- codex-rs/Cargo.lock
```

## Bumping Codex

Keep the committed submodule checkout clean; apply the patches only for building
and testing.

1. Reverse the patches in reverse order if they are applied, then verify
   `git -C codex status --short` is empty.
2. Fetch upstream `main` with `git -C codex fetch origin main --no-tags`, then pin
   it with `git -C codex checkout --detach FETCH_HEAD`. Record the full commit in
   this README.
3. Determine the latest stable upstream release and derive the custom version
   using the convention above. Update the workspace version in
   `codex-customizations.patch` and the existing version snapshots in
   `codex-customizations-tests.patch`. Cargo updates local-package lockfile
   versions in the disposable build worktree.
4. Run the ordered `git apply --check` command above. Refresh affected patches
   while preserving their order and boundaries. Remove patches whose fixes are
   now implemented upstream, together with their installer and documentation
   references.
5. Apply the remaining patches and run `just fmt` from `codex/codex-rs`. Run every
   focused test plus the `codex-tui` and `codex-cli` crate suites, including CLI
   binary and integration tests (`cargo test -p codex-cli`, without `--lib`).
   Run the CLI suite first to build the `codex` executable used by the TUI integration
   tests. Build their shared fixture with `cargo build -p codex-rmcp-client --bin test_stdio_server`.
   Set `CARGO_BIN_EXE_codex` to the absolute path of the built debug CLI and run
   `cargo nextest run -p codex-tui` so shared inline snapshot helpers run in separate
   test processes. On Linux, unset `DISPLAY`, `WAYLAND_DISPLAY`, and `XDG_SESSION_TYPE`
   for the TUI suite so clipboard tests run headlessly.
   Build all three installer binaries with the canonical package command above so
   the code-mode host receives the pinned V8 sandbox artifacts. Library-only
   checks do not cover CLI subcommand exit paths. Auth-file
   selection is process-local, so upstream auth tests cannot inherit it from a
   supervising Codex process. Unset `CODEX_SQLITE_HOME` and `NO_COLOR` for test
   commands so database paths stay within the test homes and color assertions
   use their expected terminal output. Set `RUST_MIN_STACK=16777216` for the
   upstream async test fixtures and `BROWSER=/bin/true` to prevent local
   OAuth fixtures from opening the desktop browser. Run tests with `umask 077` so temporary
   IDE socket directories satisfy the permission checks.
6. Reverse the patches in reverse order and verify the submodule is clean.
   Commit the migrated patches and updated submodule pin, then record the final
   version bump in a separate commit. Push both and update the parent repository's
   submodule pointer.

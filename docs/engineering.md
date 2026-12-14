# Warmpass Engineering Notes

Project facts that the general `python-engineering` and `python-testing` skills do not know. Where this file and a skill disagree about Warmpass, this file wins. Keep it current when the code changes what it describes.

## Shape

Warmpass has two real variation points: **coding agents** (Claude Code, Codex, Antigravity) and **OS schedulers** (launchd on macOS, Task Scheduler on Windows; Linux is planned). Interfaces are justified there and nowhere else by default.

| Decision | Owner |
|---|---|
| Which agent and which scheduler to build | `warmpass.wiring` (the only place naming concrete integrations; the only place reading `sys.platform` to pick a scheduler) |
| Running any subprocess | `warmpass.process.run_subprocess` (closed stdin, timeout, `errors="replace"`) and `open_subprocess` (UTF-8 piped stdio for JSON-RPC) |
| Where Warmpass keeps records and logs | `warmpass.paths`, via `platformdirs`, resolved when called |
| Application error base | `warmpass.errors.WarmpassError`; features define subclasses next to their code (`WarmupError`, `SchedulingError`, `HandoffError`) |
| Schedule record → OS triggers | `warmpass.scheduling.service.expand_triggers`, pure: no clock, file, or platform access |
| The `warmpass warmup …` arguments a job runs | `warmpass.scheduling.service.build_warmup_arguments` |
| Locating the `warmpass` executable for jobs | `warmpass.scheduling.executable` |
| Agent and scheduler interfaces | `warmpass.warmup.base.WarmupAgent`, `warmpass.scheduling.base.OSJobScheduler`, `warmpass.handoff.base.SessionStore`, `ConversationReader`, `TargetSessionWriter`, defined next to the features that call them |
| Agent version checks | `warmpass.handoff.versions.check_agent_version` (runs `<agent> --version` via `warmpass.process.run_subprocess`) |

Dependency direction: `cli` → features (`warmup`, `scheduling`, `handoff`) → integrations (`agents`, `scheduling.macos`, `scheduling.windows`). Features never import `cli` or Typer.

Extension check: adding a fourth agent or the Linux scheduler should touch one new integration module plus one entry in `wiring`.

## Platforms

Warmpass supports macOS and Windows. Linux is planned. CI runs the full suite on Linux, macOS, and Windows, so every module must import and every platform-neutral test must pass on all three.

| Feature | macOS | Windows | Linux |
|---|---|---|---|
| `warmup` | Supported | Supported | Expected to work; not a release target yet |
| `schedule` | launchd LaunchAgent | Task Scheduler | Fails before any effect (`SchedulingError`) |
| `handoff` | As stated in [the specification](handoff/specification.md) | As stated in the specification | As stated in the specification |

- `warmpass.wiring.create_os_job_scheduler` is the only place that reads `sys.platform` to choose a scheduler. Platform modules (`scheduling.macos`, `scheduling.windows`) are imported lazily from there.
- Both scheduler definitions are generated and tested on every OS; only the code that calls `launchctl` or `schtasks` is platform-bound.
- Windows agents installed through npm are `.cmd` shims. Prompts and other content must never travel as shim arguments beyond the short, fixed warmup prompt.
- Text files Warmpass writes are UTF-8, except the Task Scheduler XML, which `scheduling.windows.task_xml` serializes as UTF-16 because `schtasks.exe` expects it.
- Behavior that differs by platform (missed runs, job environment, account context) is listed under [schedule](#schedule). Add any new difference there.

## warmup

- Sends a minimal prompt to an agent to start its 5-hour usage window. It spends agent quota; never run it against a real agent without asking.
- Run by a person and, unattended, by OS jobs. It never prompts and never depends on a terminal.
- All agent calls go through `warmpass.agents.warmup_process`, which raises `WarmupError` for a missing executable, a timeout, a nonzero exit, and other launch failures.
- A timeout is an unknown outcome: the request may have reached the agent and started the window. Report it that way, never as a definite failure.
- Success must not depend on exact reply text; models vary wording.
- No retry. The next scheduled run is the retry.
- On macOS, the job's stdout and stderr go to per-schedule files in `paths.get_log_directory()`. Never log prompt or session content.
- Intended, not built yet: distinct failures for "not logged in" and "quota exhausted", and treating exit 0 with an empty reply as not started.

## schedule

- The record (stored by `WarmupScheduleStore`) is authoritative for what the user asked for. The OS is authoritative for what will actually run. The `scheduling` feature owns both and the comparison between them.
- One OS job per schedule, holding all of its triggers, labelled `dev.warmpass.schedule.<schedule id>`. Warmpass only ever lists, changes, or removes jobs with that prefix.
- `SchedulerService.add` expands triggers and builds arguments first, then writes the record, then registers the job. A registration failure therefore leaves a record without a job; `remove` unregisters the job, then deletes the record. Any change to these orders must say what each failure leaves behind.
- Changes the user's OS. Never register or remove a real job without asking.

### The scheduled contract

Every option `build_warmup_arguments` forwards, its spelling, its accepted values, and the console-script entry point are a contract with jobs already installed on users' machines. A rename breaks them silently, only when they fire. `schedule` accepts forwarded options under the same names as `warmup`. When a change touches any of this, update the docs and state what happens to existing records and installed jobs and how to re-register them.

### Unattended runs

- launchd gives jobs only the system directories on `PATH`. Agents started through `env node` need their runtime on the job's `PATH`, not only an absolute path to the agent. The plist therefore sets `HOME` and `PATH` explicitly.
- The executable path is resolved at registration. The log path and anything time-dependent are resolved when `warmup` runs.
- Jobs run as the user inside their login session (a LaunchAgent; a Task Scheduler task that runs only when the user is logged on), because each agent reads its login from the user's profile.
- Missed runs: Windows skips a run missed while asleep or off (`StartWhenAvailable` stays `false`). launchd runs a missed job at wake and merges several missed slots into one. This macOS difference is accepted and documented; do not add a lateness guard unless asked.

## handoff

Handoff moves a local conversation into a new, idle session of another agent. Its contract, supported directions, and platforms are in [docs/handoff/specification.md](handoff/specification.md), which wins over anything here. Rules that hold regardless of design:

- Reading and writing local session files is the most fragile coupling in the project, because the formats are undocumented and change between versions. It stays inside each agent's package (`agents.claude.sessions`, `agents.claude.reader`, `agents.claude.writer`, `agents.codex.sessions`, `agents.codex.reader`, `agents.codex.writer`, sharing JSONL parsing in `agents.session_files`), honors `CLAUDE_CONFIG_DIR` / `CODEX_HOME`, tolerates unknown fields, and fails naming the agent and its version when the format is not understood.
- Session listing (`handoff list`) reads local session files directly without invoking agent binaries, matches the current directory by exact resolved path (`os.path.normcase(path.resolve())`), orders by newest recorded timestamp, and counts unreadable files as skipped rather than failing the listing.
- `handoff run` verifies installed agent versions (`--version` only, never a model call), converts completed turns via normalized `SourceConversation` items (leaving an in-progress last turn out), opens target history with a provenance note, writes target session files with `0o600` on POSIX, names each target session `Handoff from <agent> : <title or session ID>` (via `codex app-server` `thread/name/set` for Codex; `custom-title` JSONL record for Claude Code), forwards `--model` into `claude --resume <id> --model <name>` for Claude Code targets, and removes partial files on write failure (or reports leftover paths if cleanup fails).
- Desktop app visibility (S4): Codex desktop app discovers new sessions directly from the rollout plus `thread/name/set` indexing; Claude Desktop discovers new Claude Code project JSONL sessions via its built-in "Import Claude Code CLI session" action, so Warmpass never writes to Claude Desktop's private multi-account `claude-code-sessions/` directory.
- Session content never goes on a command line and is never logged. Validation error messages omit raw input values. Files holding session content are user-only (`0o600`).
- Any step that would spend model quota requires the user's explicit consent.

## Typer specifics

- Entry point: `warmpass.cli.main:app`.
- Do not enable ruff's `TC` rules or move annotation imports under `TYPE_CHECKING` in CLI code.

## Testing guarantees

Beyond the general rules in `python-testing`, these Warmpass behaviors must stay covered:

- **Schedule-to-warmup contract.** Build the arguments `schedule` would register and run them through the real Typer app with the agent faked. They must parse and run (no exit 2). This catches a renamed `warmup` option that would break installed jobs.
- **Trigger expansion.** The most valuable pure function in the project: test windows and intervals that divide evenly, that don't, single-trigger windows, a window whose end lands on a trigger, and invalid input, with expected triggers written by hand.
- **Generated job definitions.** Parse the plist (`plistlib`) and the Task Scheduler XML, and assert the label, absolute executable, arguments, and all triggers in one job. The Windows definition must not enable missed-start catch-up.
- **Ownership.** Listing and removal touch only Warmpass-prefixed labels.
- **Warmup outcome mapping.** Each failure `warmup_process` distinguishes (not installed, timeout, nonzero exit) reaches the user with a nonzero exit status, and success exits 0.
- **Unsupported platform** fails before any subprocess call.
- **Isolation.** Tests never run real agents, never register real jobs, and never touch the real home directory or real Warmpass record and log locations. CI runs Linux, macOS, and Windows.

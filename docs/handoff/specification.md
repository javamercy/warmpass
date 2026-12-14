# Handoff: continue a coding-agent conversation in another agent without re-explaining it

## Status

| Slice | State | Notes |
|---|---|---|
| S1 List source sessions | verified | All automated criteria pass on macOS; Windows and Linux CI pending |
| S2 Run Claude Code → Codex | built | AC4–AC16 pass on macOS; AC17 confirmed on macOS, Windows and Linux CI pending |
| S3 Run Codex → Claude Code | built | AC4–AC16 pass on macOS; AC17 confirmed on macOS, Windows and Linux CI pending |
| S4 Desktop app visibility | built | AC18 confirmed on macOS for both directions (Codex app lists directly; Claude Desktop offers 'Import Claude Code CLI session'); Windows check pending |

States: not started, in progress, built (tests pass), verified (acceptance criteria checked, including manual checks). Sections left out on purpose: none.

## Problem and goal

A developer working with one coding agent (the source) often has to stop, most often because the source agent's usage quota has run out, while the task is unfinished. Today they open another agent (the target) and explain the work again from memory, losing decisions, file context, and the history of what was tried. Handoff moves the conversation itself: Warmpass reads the source agent's local session and creates a new, native session of the target agent that holds the converted history and is idle, so the user continues by opening it and typing. A person can run it, and so can an agent acting on the user's request in chat (for example "transfer this session to Codex"), which is why the command never prompts.

## Non-goals

- Summary mode: a model-written handoff brief. It is planned for a later revision; decisions already made about it are recorded under Decisions.
- Agents other than Claude Code and Codex, as source or target (Antigravity, OpenCode).
- Same-agent handoff (Claude Code → Claude Code, Codex → Codex).
- Sending anything to a model, or starting a turn in the target session.
- Modifying, closing, or deleting the source session.
- Moving sessions between machines or user accounts.
- Keeping source and target in sync after the handoff.
- Tracking past handoffs or preventing repeats.
- Making a new session appear in a desktop app that is already running without a refresh or restart.
- The Warmpass agent skill that teaches agents to call handoff.

## User-visible contract

### Invocation

Agent names are the existing `AgentType` spellings: `claude`, `codex`.

```
warmpass handoff list --from <agent> [--all-dirs] [--json]
warmpass handoff run --from <agent> --to <agent> [--session <id>] [--model <name>] [--json]
```

| Option | Command | Meaning |
|---|---|---|
| `--from` | list, run | Source agent. Required. |
| `--to` | run | Target agent. Required. Must differ from `--from`. |
| `--session` | run | Source session ID. Default: the source agent's most recently active session for the current directory. |
| `--all-dirs` | list | List sessions from every directory instead of the current one. |
| `--model` | run | Model for the target session, passed to the target agent unchanged. Default: the target agent's default model. |
| `--json` | list, run | Print one JSON object on stdout instead of text. |

### Output

- `list` prints one entry per session, newest first: session ID, directory, last activity time, and title (the agent's own title, or else the first user message cut to one line). Unreadable session files are skipped, counted on stderr, and reported as `skipped` in `--json` output.
- `run` prints the source session it used (and says when it was picked by default), the new target session ID, the exact command that resumes it in the target CLI, counts of items rendered as text and items dropped, whether an in-progress turn was left out, and a note that a desktop app may need a refresh or restart to show the session.
- Errors and progress go to stderr. With `--json`, stdout carries exactly one JSON object for success or failure; a failure object holds a stable `code` and a message.
- When a choice is missing or a session cannot be found, the error lists the candidate sessions and the exact `run` command to retry with, so an agent can ask its user and recover.

### Exit status

| Outcome | Exit |
|---|---|
| Success, including `list` with no sessions | 0 |
| Any handoff failure | 1 |
| Invalid usage (unknown option, bad agent name) | 2 |

### Error codes (`--json`)

| Code | When |
|---|---|
| `same_agent` | `--from` equals `--to` |
| `agent_not_installed` | The source or target agent cannot be found |
| `unsupported_version` | An installed agent version is outside its supported range |
| `no_session` | No source session for the current directory, or the `--session` ID does not exist |
| `unreadable_session` | The source session's content is not understood |
| `directory_missing` | The source session's directory no longer exists |
| `write_failed` | Creating the target session failed |

### Prompts and consent

Handoff never prompts, with or without a terminal. It spends no model quota, so it asks for no consent.

### Persisted data

- Handoff creates one new session in the target agent's own session storage and nothing else. Warmpass keeps no record or copy of the conversation.
- Existing sessions of both agents, including the source, are never modified.

## Requirements

### Listing

- **R1.** `handoff list` must print the source agent's sessions for the current directory, newest first, each with ID, directory, last activity time, and title.
- **R2.** `handoff list --all-dirs` must include sessions from every directory.
- **R3.** `handoff list` with no sessions must say so and exit 0.
- **R31.** `handoff list` must match the current directory by exact resolved path (case-insensitive on Windows; no subdirectories or other worktrees), order by the newest timestamp recorded in the session file, and skip unreadable session files while reporting the skipped count on stderr and in `--json` output (exiting 0).

### Selecting the source

- **R4.** `handoff run` without `--session` must use the source agent's most recently active session for the current directory and print which session it chose.
- **R5.** `handoff run` with a `--session` that does not exist must fail with `no_session` and list candidate sessions.
- **R6.** `handoff run` with no source session for the current directory must fail with `no_session` and print the `list --all-dirs` command.
- **R7.** `handoff run` must refuse equal `--from` and `--to` with `same_agent` before reading anything.

### Converting

- **R8.** The target session must contain the source session's completed turns in their original order.
- **R9.** A turn still in progress in the source must be left out, and the output must say so.
- **R10.** Source content with a matching structure in the target (user messages, assistant messages, tool calls and their results) must be converted to that structure.
- **R11.** Source content with no matching structure must be rendered as clearly labeled text in its place.
- **R12.** Content that cannot be represented even as text (binary data such as images) must be dropped and replaced by a labeled placeholder, and the output must count it.
- **R13.** The target history must open with a provenance note naming the source agent, source session ID, handoff time, and counts of items rendered as text and dropped.
- **R14.** The whole history must be transferred regardless of size; Warmpass must not truncate it.
- **R15.** The source session must not be modified.

### The target session

- **R16.** The target session must be a native session of the target agent, bound to the source session's directory.
- **R17.** The target session must be idle: Warmpass must not send a prompt to any model or start a turn.
- **R18.** `claude --resume <id>` (with `--model <name>` when `--model` was supplied) for Claude Code, or `codex resume <id>` for Codex, must open the target session with the converted history visible and usable by the model.
- **R19.** The target session must appear in the target agent's desktop app (Claude Desktop, Codex app) once that app's session list is refreshed or the app restarted.
- **R20.** With `--model`, the target session must use that model, passed unchanged; without it, the target agent's default.
- **R21.** Each run must create a new, independent target session, even for a source handed off before.
- **R22.** On success, `run` must print the target session ID and the exact resume command.
- **R32.** Handoff must name the target session `Handoff from <source-agent> : <session-name>` when the source session has an explicit name, or `Handoff from <source-agent> : <source-session-id>` when it does not.

### Safety and failure

- **R23.** An installed source or target agent version outside its supported range must fail with `unsupported_version`, naming the agent and version, before any target data is written.
- **R24.** Source content that cannot be understood must fail with `unreadable_session`, naming the agent and version, before any target data is written. Unknown extra fields must be tolerated.
- **R25.** If creating the target session fails partway, Warmpass must remove the data this run wrote and report the failure; if removal fails, it must print the paths left behind.
- **R26.** Session content must never appear on a command line or in a log.
- **R27.** Any file Warmpass writes that holds session content must be readable only by the user.
- **R28.** Handoff must never prompt; missing or ambiguous input must fail with the candidates and a retry command.
- **R29.** With `--json`, stdout must contain exactly one JSON object, for success or failure, and failures must carry an error code from the contract table.
- **R30.** A missing source session directory must fail with `directory_missing` before any target data is written.

## Failure outcomes

| Step | Failure | Outcome | What the user is told | State left behind |
|---|---|---|---|---|
| Validate arguments | Same agent | not attempted | `same_agent` | None |
| Locate agents | Source or target not installed | not attempted | `agent_not_installed`, which agent | None |
| Check versions | Outside supported range | rejected | `unsupported_version`, agent and version | None |
| Find source session | None in directory, or ID unknown | rejected | `no_session`, candidates, retry command | None |
| Read source | Format not understood | rejected | `unreadable_session`, agent and version | None |
| Read source | Turn in progress | succeeded (partial by design) | In-progress turn left out | None |
| Check directory | Source directory gone | rejected | `directory_missing`, the path | None |
| Write target | Disk error or interrupt partway | partial | `write_failed`; cleanup result | Nothing, or the printed leftover paths if cleanup failed |
| Write target | Succeeded, desktop app open | succeeded | Refresh or restart the app to see it | New target session |

## Platforms

| Behavior | macOS | Windows | Linux |
|---|---|---|---|
| `handoff list`, `handoff run` | Supported | Supported | Expected to work; not a release target |
| CLI resume of target (R18) | Verified | Verified | Not verified |
| Desktop app visibility (R19) | Verified | Verified | Not applicable |

### Supported agent versions

| Agent | Supported range |
|---|---|
| Claude Code | `>=2.0.0, <3.0.0` (verified on `2.1.332`) |
| Codex | `>=0.174.0, <1.0.0` (verified on `0.177.3`) |

## Acceptance criteria

- **AC1** (R1): Given fake Claude Code and Codex stores with sessions in two directories, when `list --from <agent>` runs in one of them, then only that directory's sessions print, newest first, with ID, directory, time, and title.
- **AC2** (R2): Given the same stores, when `list --all-dirs` runs, then sessions from both directories print.
- **AC3** (R3): Given an empty store, when `list` runs, then it says there are none and exits 0.
- **AC4** (R4): Given two sessions in the current directory, when `run` is given no `--session`, then the newer one is used and named in the output.
- **AC5** (R5, R6, R28): Given an unknown `--session`, or no session in the directory, when `run` runs, then it exits 1 with `no_session`, lists candidates or the `list --all-dirs` command, and writes nothing.
- **AC6** (R7): Given `--from claude --to claude`, when `run` runs, then it exits 1 with `same_agent` before any source is read.
- **AC7** (R8, R10, R11, R12, R13): Given a fixture source session with user and assistant messages, a tool call and result, a thinking block, an agent-specific event, and an image, when `run` converts it, then the target holds the provenance note first, then each item in order: mapped items as native structure, unmapped items as labeled text, the image as a labeled placeholder, with counts matching the output.
- **AC8** (R9): Given a fixture whose last turn has a tool call without a result, when `run` runs, then that turn is absent and the output says an in-progress turn was left out.
- **AC9** (R14): Given a fixture larger than any model context window, when `run` runs, then every completed turn is in the target.
- **AC10** (R15): Given a source fixture, when `run` succeeds or fails, then the source files are byte-for-byte unchanged.
- **AC11** (R16, R20, R21, R22): Given a source session, when `run` runs twice, once with `--model`, then two distinct target sessions exist, both bound to the source directory, one using the given model, and each run printed its ID and resume command.
- **AC12** (R17): Given faked agent processes, when `run` runs, then no model request or turn-starting command is issued.
- **AC13** (R23, R24, R30): Given an unsupported agent version, an unreadable source, or a missing source directory, when `run` runs, then it exits 1 with the matching code and the target store is unchanged.
- **AC14** (R25): Given a target write that fails partway, when `run` runs, then the target store holds nothing from the run and the output reports `write_failed`; given cleanup that also fails, then the leftover paths are printed.
- **AC15** (R26, R27): Given a run with logging captured, then no session content appears in logs or subprocess arguments, and on macOS any written file holding session content has mode `0o600`.
- **AC16** (R29): Given each outcome above with `--json`, then stdout parses as exactly one JSON object and failures carry the documented code.
- **AC17** (R18) — manual, per direction, macOS and Windows, on each supported agent version: hand off a real session, run the printed resume command, confirm the history is visible, and ask the agent a question only the history answers. Confirm no turn ran before the question.
- **AC18** (R19) — manual, per direction, macOS and Windows: after a handoff, refresh or restart Claude Desktop (Claude → Codex: Codex app) and confirm the session is listed and opens with its history.

## Slices

| Slice | Delivers | Requirements | Criteria | Depends on |
|---|---|---|---|---|
| S1 | `handoff list` for Claude Code and Codex, text and JSON | R1–R3, R26, R28, R29 (list), R31 | AC1–AC3, AC16 (list) | — |
| S2 | `handoff run --from claude --to codex`, visible in Codex CLI | R4–R18, R20–R30, R32 | AC4–AC17 (Claude → Codex) | S1 |
| S3 | `handoff run --from codex --to claude`, visible in Claude Code CLI | R4–R18, R20–R30, R32 | AC4–AC17 (Codex → Claude) | S1 |
| S4 | Desktop app visibility, both directions | R19 | AC18 | S2, S3 |

S2 and S3 are independent of each other.

## Decisions

| Date | Decision | Reason |
|---|---|---|
| 2026-12-12 | v1 supports Claude Code ↔ Codex only. | Smallest useful pair; other agents later. |
| 2026-12-12 | v1 ships direct mode (native session in the target); summary mode later. | Direct mode keeps the most context and spends no quota. |
| 2026-12-12 | Research notes do not limit requirements; the spec is revised if research shows a requirement cannot be met. | Research follows the specification. |
| 2026-12-12 | Handoff never prompts; choices are arguments, and failures print candidates and a retry command. | Agents run it without a terminal and ask their user in chat; one code path for people and agents. |
| 2026-12-12 | Separate `list` and `run` subcommands. | Clear split between finding and acting. |
| 2026-12-12 | Default source is the newest session in the current directory, printed. | Covers an agent handing off its own session and a person who just left agent A. |
| 2026-12-12 | Text output with `--json`; exit 1 for all failures plus a JSON error code. | Matches `warmup` and `schedule`; agents still get a precise reason. |
| 2026-12-12 | Map content where the target has a match, else labeled text; drop only unrepresentable content, with a placeholder. | Preserve information without faking structure. |
| 2026-12-12 | Leave an in-progress source turn out. | Never block, never transfer half-finished tool calls. |
| 2026-12-12 | Transfer the whole history; the target's own compaction handles size. | No loss on disk; Warmpass need not know model limits. |
| 2026-12-12 | Target uses the source directory; `--model` optional and passed unchanged. | File references in history stay valid; consistent with `warmup`. |
| 2026-12-12 | A provenance note opens the target history. | The model and user know the history was converted. |
| 2026-12-12 | Each run creates a new target session; nothing tracked. | Stateless and simple. |
| 2026-12-12 | Must be visible in CLI resume and in desktop apps after refresh or restart. | Users work in both; reaching into a running app is out of scope. |
| 2026-12-12 | Remove partial target data on failure. | No broken session appears in the target agent. |
| 2026-12-12 | Fail before writing on uncertified agent versions. | Storage formats change between versions; a silently broken session is worse than a refusal. |
| 2026-12-12 | macOS and Windows supported; Linux expected to work; same-agent handoff refused. | Matches `warmup`; agents already fork their own sessions. |
| 2026-12-12 | Summary mode (later): summarizer chosen by `--summarizer source\|target`, default target; writes a handoff file, then starts an idle target session that points to it. | The source agent is often out of quota; a reviewable file plus a ready session without a second model call. |
| 2026-12-12 | `handoff list` reads Codex rollout files (`.jsonl` and `.jsonl.zst`) under `CODEX_HOME/sessions` directly instead of running `codex app-server`. | No subprocess needed for listing; format coupling stays inside the Codex integration and tolerates unknown fields. |
| 2026-12-12 | Current-directory matching is an exact comparison of resolved `cwd` paths (symlinks resolved; case-insensitive on Windows), excluding subdirectories and other worktrees. | Avoids silently crossing project or worktree boundaries. |
| 2026-12-12 | Last activity time is the newest timestamp recorded inside the session file. | Stable across file copies and metadata touches, unlike filesystem mtime. |
| 2026-12-12 | `handoff list` skips unreadable session files, reports the count on stderr, includes `skipped` in `--json` output, and exits 0. | One corrupt or future-format file does not block listing the rest, while still surfacing the gap. |
| 2026-12-14 | Supported version ranges accept current major/minor lines: Claude Code `>=2.0.0, <3.0.0` and Codex `>=0.174.0, <1.0.0`. Bumping to a new major line requires certifying AC17/AC18 on that release and updating the table. | Avoids blocking routine patch/minor updates while still rejecting major format breaks before writing. |
| 2026-12-14 | S2 creates Codex target sessions by writing a native rollout JSONL under `CODEX_HOME/sessions/YYYY/MM/DD/` (`session_meta`, optional `turn_context` for `--model`, `event_msg/item_completed`, and `response_item`). | Verified offline against Codex CLI 0.177.3: `thread/inject_items` yields neither listed threads nor visible turns, whereas native rollouts are listed, idle, resumable, preserve `--model`, and require zero model calls. |
| 2026-12-14 | Name every target session `Handoff from <source-agent> : <session-name>` when the source has an explicit name, or `Handoff from <source-agent> : <source-session-id>` otherwise (for Codex via `codex app-server` `thread/name/set` over stdio JSON-RPC). | Makes handed-off sessions immediately recognizable in target lists while preserving user-given names when available. |
| 2026-12-14 | S3 creates Claude Code target sessions by writing a native JSONL file under `<CLAUDE_CONFIG_DIR>/projects/<encoded-cwd>/<uuid>.jsonl` (`parentUuid` chain, native `user`/`assistant`/`tool_use`/`tool_result`, and `custom-title`). | Claude Code has no public API to import foreign history without calling a model; native JSONL is idle, resumable, named, and matches S2's approach for Codex. |
| 2026-12-14 | When `--to claude --model <name>` is given, record the model in the JSONL assistant rows and include `--model <name>` in the printed resume command (`claude --resume <id> --model <name>`). | Claude Code's `claude --resume <id>` starts with the user's default model unless `--model` is passed on the CLI. |
| 2026-12-14 | For S4 desktop visibility, Warmpass writes only each agent's native session store (Codex rollout + `codex app-server` `thread/name/set`; Claude Code project JSONL + `custom-title`) and does not touch Claude Desktop's private multi-account `claude-code-sessions/` sidecar files. | Verified on macOS: Codex desktop app lists and opens the new session directly after refresh/restart, and Claude Desktop surfaces the CLI session via 'Import Claude Code CLI session' without coupling Warmpass to private Electron account directories. |

## Open questions

- **Q2.** Summary mode: where the handoff file is written and how quota consent is given without a prompt (for example a required flag). Decided by the user when summary mode is specified. Blocks: nothing in v1.
- **Q3.** If research shows a requirement here cannot be met for a direction (for example native, idle, desktop-visible history), the spec is revised with the user. Blocks: the affected slice.

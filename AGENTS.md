# AGENTS.md

Warmpass is a Python 3.14 command-line tool that starts a coding agent's usage window on demand or on a schedule. It supports macOS and Windows, with Linux planned.

| Command | Purpose |
|---|---|
| `warmup` | Sends a minimal prompt to Claude Code, Codex, or Antigravity to start its 5-hour usage window. Optional `--model` is passed to the agent unchanged. |
| `schedule` | Stores a schedule record and registers one OS job per schedule (launchd on macOS, Task Scheduler on Windows). The job runs `warmpass warmup`. |
| `handoff` | In development. Moves a local conversation into a new, idle session of another agent. The contract is [docs/handoff/specification.md](docs/handoff/specification.md). |

## Layout

| Path | Contents |
|---|---|
| `src/warmpass/cli/` | Typer commands. Entry point: `warmpass.cli.main:app` |
| `src/warmpass/warmup/`, `src/warmpass/scheduling/`, `src/warmpass/handoff/` | Features and their interfaces |
| `src/warmpass/agents/` | Agent integrations |
| `src/warmpass/scheduling/macos/`, `src/warmpass/scheduling/windows/` | OS scheduler integrations |
| `src/warmpass/wiring.py` | The only place that picks concrete agents and schedulers |
| `tests/` | Mirrors `src/`, run on Linux, macOS, and Windows in CI |

## Commands

| Task | Command |
|---|---|
| Set up | `uv sync --locked --dev` |
| Lint, type-check, format | `uv run --locked python scripts/check.py` (may reformat files; review the diff) |
| Test | `uv run --locked python -m pytest [path]` |
| Command help | `uv run --locked warmpass --help` |

## Required reading

Read these before the work they cover, and follow them:

- [feature-spec](.agents/skills/feature-spec/SKILL.md): specifying or revising a feature with the user. Writes no code.
- [feature-build](.agents/skills/feature-build/SKILL.md): building a slice, the core, or all of a specified feature.
- [python-engineering](.agents/skills/python-engineering/SKILL.md): any change to Python code, and any code review.
- [python-testing](.agents/skills/python-testing/SKILL.md): writing, changing, or fixing tests.
- [docs/engineering.md](docs/engineering.md): Warmpass's owners, invariants, platform behavior, and the guarantees tests must keep. It wins over the skills on Warmpass facts.
- [docs/handoff/specification.md](docs/handoff/specification.md): any `handoff` work. It wins over every other document on handoff.

## Hard rules

- **Ask before real effects.** Never run a real agent (it spends quota) or register or remove a real OS job without the user's approval.
- **Isolated tests.** Tests never touch real agents, OS jobs, the home directory, Warmpass state and log locations, or the network.
- **Every supported OS.** Code must work on macOS and Windows and import on Linux.
- **Public contracts.** Preserve command syntax, exit codes, schedule records, and the `warmup` options that installed jobs run, unless the task changes them. When it does, update the docs and state what happens to existing records and installed jobs.
- **Unreleased.** Requested breaking changes need no migrations or compatibility shims.
- **Scope.** Change only what the task needs. Report failures in code you did not touch; do not fix them.

## Done means

The check script passes and the tests affected by your change pass. Report what changed, what you verified, and what you could not run, such as other platforms or real agents.

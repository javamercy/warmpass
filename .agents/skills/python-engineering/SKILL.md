---
name: python-engineering
description: Senior-level rules for writing, changing, refactoring, or reviewing Python code. Covers the working order, design and abstraction, functions, types and Pydantic models, error handling, external effects (subprocesses, files, OS facilities), cross-platform code for macOS, Windows, and Linux, command-line interfaces, docstrings, and the mistakes coding agents commonly make. Use before writing or changing any Python production code, and when asked to review Python code. For writing, fixing, or reviewing tests, use python-testing.
---

# Python Engineering

Write the code an experienced Python engineer would write: the smallest correct change, easy to read at the call site, and predictable when it fails.

This file holds the rules for every change. Read a reference when the change touches its topic:

| Reference | Read when the change |
|---|---|
| [design.md](references/design.md) | adds a module, class, interface, or layer, moves code, or decides where code belongs |
| [errors.md](references/errors.md) | raises, catches, or translates exceptions |
| [external-effects.md](references/external-effects.md) | runs a subprocess, writes files, registers OS jobs, or depends on anything outside the process |
| [cross-platform.md](references/cross-platform.md) | touches paths, files, text encoding, subprocesses, environment variables, time, or any OS facility |
| [cli.md](references/cli.md) | changes a command, option, help text, message, exit code, or prompt |
| [review.md](references/review.md) | is a review of code rather than a change to it |

Project facts, such as architecture, invariants, and platform behavior, live in the project docs that AGENTS.md links. Where they state a project fact, they win over this skill.

## Working order

1. **Read before writing.** Read the code you will change, its callers, and what it calls. Note the local conventions: naming, error types, model style, test layout.
2. **Plan a change that spans modules.** If it touches more than one module, state in two or three lines where the code lands, what can fail, and which tests prove it. A local change needs no plan.
3. **Test first** for new behavior and bug fixes, as `python-testing` describes.
4. **Make the smallest change that does the job.** Do not refactor, rename, or reformat code the task does not need.
5. **Review your own diff** against the agent traps below, and remove what fails.
6. **Verify what you changed.** Run the project's check script (lint, types, format) and the tests affected by your change. A failure in code you did not touch gets reported with its output and left alone. A failure caused by your change gets investigated, as `python-testing` describes under "Failing tests".

Finish by saying what changed, what you verified, and what you could not run.

## Existing code

In code you touch, match the local conventions even where this skill would choose differently, so the module stays consistent. Apply this skill fully to new modules and new functions. If an existing convention causes a real problem, say so in your report instead of refactoring it.

## Design

- Function before class, module before package. Use a class when it owns state or a resource.
- No interface (`Protocol`, ABC), base class, factory, registry, or service layer without a second current implementation or a real external boundary such as a subprocess, an OS facility, or a network service. "It makes testing easier" is not a second implementation; test at the boundary instead.
- No layer, wrapper, or class that only forwards calls. Every unit makes a decision.
- Tolerate duplication twice. Extract on the third occurrence, once the shared shape is visible, unless a bug fix must reach every copy.
- Build for today's callers. No parameters, options, hooks, or configuration for hypothetical ones.
- Imports point one way: entry point → features → integrations. Features do not import the CLI framework.

[design.md](references/design.md) covers ownership, boundaries, and splitting.

## Functions

- One responsibility, named in the caller's vocabulary. Keep the main path visible with guard clauses.
- Make hidden inputs explicit where their timing matters: the clock, the environment, the working directory, the home directory, the platform. Pure decisions take them as arguments.
- Use keyword-only parameters (`*`) for booleans, numbers, and same-typed values that a caller could swap.
- Pass the values a function needs, not a broad object it reads one field from.
- An operation that either succeeds or fails returns its result and raises on failure. Return a result type only when callers branch on several non-failure outcomes.
- **Size triggers.** A function over about 50 lines or a module over about 500 lines is a signal to stop and look for separate responsibilities. Split only if you find them. Length alone is not a reason.

## Types and values

- Annotate every signature. Use `X | None`, built-in generics, and `type` aliases. `Any`, `cast`, and type-checker suppressions need a comment giving the reason.
- Data that crosses a function boundary is a Pydantic `BaseModel`, not a dict or tuple with named meaning. Default to `model_config = ConfigDict(frozen=True, extra="forbid")`. Use `extra="ignore"` only for external data you do not control, and say why in a comment.
- Closed sets are `StrEnum` when the string is public (CLI choices, persisted values). Otherwise use `Enum` or `Literal`.
- Paths are `pathlib.Path`. Durations are `timedelta`, or carry the unit in the name (`timeout_seconds`). Keep absent, empty, and false distinct.
- Never compare naive and aware datetimes.
- Write for the project's `requires-python`. On 3.14 and later, do not add `from __future__ import annotations`.
- Synchronous by default. Use async only for real concurrency.
- Prefer the standard library and existing dependencies. Do not add a runtime or dev dependency without asking.

## Cross-platform

Code runs on every OS the project supports. [cross-platform.md](references/cross-platform.md) has the details.

- Read the platform in one place per decision and pass the result in. Platform-only imports stay inside that platform's module.
- `pathlib` for every path, `platformdirs` for user directories, and `encoding="utf-8"` on every text read and write.
- Do not assume POSIX: Windows has `.cmd` shims, a 32K command-line limit, files locked while open, case-insensitive names, and no real permission bits.
- Never assume two OS facilities behave alike. Verify each platform's behavior before relying on it.

## Errors

Fail loudly. [errors.md](references/errors.md) has the full rules.

- One application base exception. Add a subclass only when a caller acts differently, and name it for what happened.
- Translate a low-level error where it is first seen: `raise ToolNotInstalledError(name) from exc`.
- Catch only to recover, translate, or add context. The `try` covers only the statements that raise.
- No silent fallbacks: never return a default, an empty result, or `None` in place of a failure.
- `ValueError` and `TypeError` signal programmer errors, not expected failures.
- Only the entry point prints and chooses exit codes. Other code raises, or logs, never both for one error.

## Docstrings and comments

- Public modules, classes, and functions that you add or materially change get a one-line summary in the imperative mood. Add detail only for what the signature cannot say: units, raised exceptions, and side effects such as spending quota, writing files, or registering jobs. No `Args` or `Returns` sections that repeat the annotations.
- Private code gets a docstring only for a non-obvious invariant.
- Comments explain why, never what. If a comment decodes an expression, rename instead.
- Leave docstrings and comments in code you did not change, unless your change made them wrong.

## Logging

- Use stdlib `logging`, configured by the entry point, never at import time. Modules call `logging.getLogger(__name__)`.
- Never log secrets, tokens, or user content. Bound and redact snippets of external output.

## Agent traps

These are the most common ways agent-written code goes wrong. Check your diff against each one before you finish.

- **Defensive `try`/`except`** around code that cannot raise the caught error, or `except Exception` "to be safe".
- **Silent fallbacks** that turn a failure into a plausible value: `return []`, `or {}`, `.get(key, "")` on required data.
- **Re-validation** of data a model or the caller already validated.
- **Speculative generality:** parameters, options, configuration, or abstract classes that no current caller needs.
- **Forwarding wrappers** and "manager", "service", or "helper" classes that only delegate.
- **Unrequested compatibility:** aliases, deprecated paths, `try: import … except ImportError`, migration code.
- **Narrating comments** such as `# Loop over the items`, and docstrings that restate the name.
- **Append-only growth:** a module that grew past the size trigger because new code was added at the end.
- **Scope creep:** reformatting, renaming, or "improving" code outside the task.
- **Leftovers:** debug prints, commented-out code, unused imports and functions, TODOs you could have resolved.
- **Stringly typed data:** dicts with fixed keys, magic strings in place of an enum.
- **Hidden I/O** in a function that looks pure.
- **POSIX-only assumptions:** `"/"` path joins, `open()` without an encoding, `HOME`, shebangs, permission bits, or a platform check copied into a second place.
- **Gaming verification:** loosening an assertion, adding a skip, or bending code or a test only to turn it green.
- **Unverified claims:** saying "done" or "tests pass" without running them.

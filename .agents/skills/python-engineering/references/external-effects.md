# External Effects

Subprocesses, files, OS facilities, and other programs fail in ways the happy path never shows. Decide what each operation guarantees when a step fails, and add no more machinery than that guarantee needs.

## Failure model

Every external step ends in one of these outcomes. Keep them distinct, because the right reaction differs.

| Outcome | Meaning | Reaction |
|---|---|---|
| Not attempted | Failed before any effect (tool missing, unsupported platform, invalid input) | Nothing to clean up. Say what to fix |
| Rejected | The other side answered and refused (not logged in, quota exhausted, definition rejected) | Nothing happened. Repeating won't help until something changes |
| Succeeded but unvalidated | Exit status 0, but the output does not meet the contract | Treat as failure. Exit status is necessary, not sufficient |
| Unknown | Timeout, interrupt, lost process | The effect may have happened. Report it as unknown, neither success nor failure |
| Partial | Some steps of a multi-step operation completed | Say what completed, what did not, and how to inspect or recover |

## Subprocesses

- Pass an argument list, never a shell string.
- Every call has a timeout.
- Non-interactive calls get `stdin=subprocess.DEVNULL`, so a tool waiting for input fails at the timeout instead of hanging forever.
- Capture only what you need. Decode with `errors="replace"`.
- Never put sensitive or large content in argv. Command lines are visible in process lists and length-limited (about 32K characters on Windows). Use stdin or a user-only file.
- All calls go through one execution helper, so timeouts, encoding, and stdin handling are fixed in one place.
- Use `subprocess.run`. Switch to `Popen` and process groups only after observing leftover child processes after a timeout.
- Resolve the executable deliberately: `shutil.which` at run time, or an absolute path stored earlier. On Windows, npm-installed tools are usually `.cmd` shims; check that the real invocation works there.
- Pass through the environment the child needs. Do not start from an empty environment.

## Interpreting another program's output

- Prefer exit codes and machine-readable output over parsing prose.
- Where only prose exists, keep the matching in one place per tool and treat anything unrecognized as unexpected, not as success.
- For each tool, find out how each case actually looks: success, not installed, not logged in, rejected. Check the installed tool's `--help` instead of remembering flags. If two cases cannot be told apart, say so.
- Undocumented file formats written by other programs change between versions. Tolerate unknown fields, tolerate files still being written, and when the format is not understood, fail with a message naming the tool and its version.

## Multi-step operations

- Order steps so that a failure leaves the least harmful state. Usually: validate and compute everything first, perform the external effect, then record it locally. A local record then always describes something that happened at least once.
- For each step, write down what state remains if it fails, and make sure the user is told which state they are in.
- Give everything you create a deterministic identity with a project prefix, so repeating the operation replaces rather than duplicates, and so you only ever modify or delete what you created.
- Replacing is often remove-then-add. A failure between them leaves nothing. Detect and report that state.
- An unavailable service or a permission error is not the same as "confirmed absent".

## Local files

- Write whole files through a temp file in the same directory, then `os.replace`, so readers never see half a file.
- Missing, unreadable, and corrupt are three different cases. Never overwrite or delete a file you could not parse. Report it.
- Files holding user content are user-only (`0o600` on POSIX).
- Paths come from one file-locations module, resolved when needed, not at import time.
- A changed persisted format either reads existing files or states what happens to them.

## Unattended runs

Code run by a scheduler, cron, or CI has no terminal and nobody watching.

- **Environment.** Expect a minimal `PATH`, no terminal, and a different working directory. A tool started through `env node` needs its runtime on `PATH`, not only an absolute path to the tool.
- **Timing.** Decide whether a value is resolved when the job is registered or when it runs, and say which. Executable paths can be resolved at registration. Log paths and anything time-dependent are resolved at run time.
- **Never prompt.** Anything that might ask for input fails instead.
- **Visibility.** Write the outcome of each run to a log file the user can find. Ask how the user would learn that last night's run failed. If the answer is "they wouldn't", fix that.
- A failure to open the log must not stop the run itself.

## Cleanup

- Use a context manager or `finally`.
- A cleanup failure must not hide the primary failure.
- Delete only what you created and can identify.

## Proportionality

Add none of these until a named, observed problem needs it:

- retry frameworks, backoff, or jitter (a single retry is acceptable for a named transient failure where repeating is safe and spends nothing),
- file locking or other concurrency control,
- `fsync` or durability work beyond temp-file-plus-replace,
- process-tree management,
- async or streaming subprocess code,
- a logging framework, structured-log pipeline, or run database beyond stdlib `logging` with a rotating file.

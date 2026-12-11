# Command-Line Interfaces

A CLI is a contract with people, scripts, and anything that invokes it unattended. Option names, accepted values, output streams, and exit codes are public.

## Contract

- The same concept gets the same option name, values, and wording in every command.
- Closed sets are choices from an enum. Help and validation come from the same source.
- If one command generates invocations of another (a scheduler entry, a script), every forwarded option is a contract with already-installed invocations. Renaming one breaks them silently, and only when they run. Change it only on request, and state what happens to existing installations and how to re-create them.
- No aliases or deprecation shims unless asked.

## Output

- Results go to stdout. Diagnostics, warnings, and progress go to stderr.
- Report each outcome once. Confirm a change by naming what changed and where to find it.
- Report no-op, cancellation, partial, and unknown outcomes accurately, distinct from success.
- An expected failure prints one concise stderr line or short block: what failed, which input, and the next step when known. No traceback.
- An unexpected failure keeps its traceback behind the project's debug path.
- Never print secrets or user content you did not need to show.

## Exit status

- 0 for success, nonzero for failure.
- 2 belongs to the framework for usage errors. Do not reuse it for application failures. Raise the framework's parameter error instead when the problem really is bad usage.
- Add a distinct code only when a caller can act on the difference.

## Prompts

- Prompt only when stdin is interactive. Otherwise fail with how to supply the value.
- Confirm only consequential actions (replace, delete), and say what will change.
- Anything that can run unattended never prompts.

## Surface

- Every option needs a reason a caller would change it from the default.
- No structured-output mode, config file, environment-variable layer, or custom completion until a named caller needs it.
- Use the framework's types, choices, and usage errors before custom parsing or callbacks.
- Rely on the framework's terminal detection and `NO_COLOR` handling.

## Typer

- Give each command an explicit name (`@app.command("warmup")`) so renaming the function does not rename the command.
- Use `Annotated[..., typer.Option(...)]` for help, choices, and parsing. Check relationships between options before any work starts.
- Raise `typer.BadParameter` with `param_hint` for invalid values found in the handler.
- Typer reads handler annotations at runtime. Never move their imports under `if TYPE_CHECKING:`, and do not enable ruff's `TC` rules.
- An `Enum` parameter type gives choices and keeps help and validation in sync. Its values are public spellings.
- Use `--flag/--no-flag` where a caller must be able to override a default explicitly.
- A command function's docstring is its `--help` text. Write it for users and keep implementation notes in comments. Run `--help` after editing it.
- Keep callbacks light and return early when `ctx.resilient_parsing` is true, since completion invokes them.
- Use `typer.echo(..., err=True)` for stderr and `raise typer.Exit(code=...)` for explicit exits. `typer.Abort` prints its own message.
- Escape user and external text with `rich.markup.escape` before passing it to anything that renders Rich markup.
- Set `pretty_exceptions_show_locals=False` so tracebacks don't leak paths or content.

## Verify

- Run the real entry point: `<tool> --help` and `<tool> <command> --help`.
- For a changed command, check stdout, stderr, and the exit code separately, for valid input, invalid input, an expected failure, and stdin redirected.
- For any generated invocation, check that the exact command line parses with stdin closed.

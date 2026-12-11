# Test Techniques

Check `pyproject.toml` for the pytest settings, import mode, and dev dependencies before adding support code.

## Setup

| Need | Use |
|---|---|
| A few inputs in one scenario | Build them in the test |
| Valid data with a few changed fields | A small plain builder function that returns fresh objects, or `model.model_copy(update=...)` |
| Setup or teardown used by several tests | A fixture with the narrowest scope. Function scope for anything mutable |
| A file or directory | `tmp_path`. Never a path under the real home directory or the repository |
| Environment, home, working directory | `monkeypatch.setenv`, `monkeypatch.chdir`. Redirect both `HOME` and `USERPROFILE` when code resolves the home directory |
| Platform | Patch the one place that reads the platform, not `sys.platform` globally |
| A process boundary | One fake for the subprocess-execution function that records calls and returns or raises what the test sets. Raise `subprocess.TimeoutExpired` to simulate a timeout |
| An interaction that is the guarantee | A spy with `autospec=True`, so calls the real interface doesn't accept fail |

Patch the name where the code looks it up, not where it is defined. Use `autouse` only for a suite-wide safety rule, such as redirecting the home directory and application state locations.

## Stand-in executable

To exercise an integration's real process handling (arguments, stdin, exit codes, decoding, timeouts), generate a small script in `tmp_path` that exits with a chosen status and prints chosen output. It can also read stdin or sleep.

- On POSIX, write a shebang for `sys.executable` and mark the file executable.
- On Windows, shebangs are ignored and npm-style tools are `.cmd` shims. Invoke `sys.executable` plus the script path if the integration allows it. Otherwise skip with a capability reason.
- Keep the script a few lines long and generate it from a fixture, not a checked-in tree of fake tools.

## CLI tests with Typer

- Use `typer.testing.CliRunner` with the real app object. Assert the exit code, stdout, and stderr separately.
- Whether `result.stdout` and `result.stderr` are separate depends on the installed Click version. Check it before relying on either.
- Typer forces terminal output at import time when `GITHUB_ACTIONS`, `FORCE_COLOR`, or `PY_COLORS` is set, which inserts ANSI codes into captured output. Patch `typer.rich_utils.FORCE_TERMINAL` to `False` in a fixture; setting the environment variable is too late.
- Usage errors exit with 2. Expected failures exit with the code the CLI contract defines.
- The runner is in-process. It does not test the installed entry point or real pipes; check those by hand.

## Generated artifacts

Parse what the code generates and assert on its meaning, never on whole strings or whitespace:

- plist: `plistlib.loads(...)`, then assert on keys,
- XML: parse it and assert on elements,
- command lines: assert on the argument list.

## Platform-specific tests

- Generators for every platform's artifacts run on every platform, through their output.
- Tests that need a real OS facility run only on that OS with `pytest.mark.skipif` and a capability reason, and still never change real system state.
- Tests themselves must be portable: build expected paths with `Path` or `tmp_path`, never as strings with `"/"`; compare `Path` objects; read files with `encoding="utf-8"`; do not assert on line endings or permission bits unless that is the behavior under test, and then only on the platform that has it.
- Patch the platform at the one place the code reads it, so every platform's branch is tested on every runner.
- `skipif` does not stop pytest from importing the module. If a module calls OS-specific APIs at import time, guard it with `pytest.skip(..., allow_module_level=True)` before those calls.

## Recorded samples

Keep recorded output and file samples from external tools in one place per tool, with the tool version in a comment, so stale samples are easy to find. A recorded sample is as far as an offline test can go; it cannot prove the real tool still behaves that way.

## Import mode

pytest's default `prepend` mode makes test files with the same basename in different directories collide. Use `--import-mode=importlib` in the pytest settings rather than adding `__init__.py` files.

## Growing the suite

Add structure only against a named pain: a directory split when navigation is hard, markers when CI must select a group, a shared support module on the third reuse. No coverage targets; use coverage only to find an untested decision.

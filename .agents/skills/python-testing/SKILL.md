---
name: python-testing
description: Senior-level rules for writing, changing, fixing, or reviewing Python tests with pytest. Covers which behavior deserves a test, test-first work, choosing cases the way experienced engineers do, where to observe behavior, fakes versus mocks, isolation from real systems, failure-state tests, and how to handle a failing test without gaming it. Use whenever you write or change tests, add regression coverage, investigate a failing or flaky test, or review a test suite.
---

# Python Testing

A test exists to catch a failure that would hurt someone: a user, a caller, an installed job, or the next engineer. If you cannot name that failure, do not write the test.

Read [techniques.md](references/techniques.md) when you need fixtures, doubles, stand-in executables, CLI runner tests, or platform-specific tests.

## What deserves a test

Write a test for:

- **A behavior with a named failure.** A rule, a decision, or a boundary where a plausible bug would produce a wrong result, lost data, or a broken contract.
- **A bug.** Reproduce it with the smallest case before fixing it.
- **Obvious core behavior.** The main success path of each public operation, and the main failure a user will actually hit, such as a missing tool or invalid input. These are expected even when no bug has been seen.

Do not write a test for:

- A model's fields, types, defaults, or schema. Pydantic already validates them.
- Input → output pairs copied from what the code currently returns.
- Framework or library behavior, such as Typer parsing or Pydantic validation.
- Enum member lists, constants without a rule, getters, and functions that only forward.
- Help text wording, beyond the help command succeeding.
- That a mock was called with the arguments you just passed it, unless that interaction is the guarantee.

## Test first

For new behavior and bug fixes:

1. Write the test from the requirement or the bug report, not from the implementation.
2. Run it and watch it fail, for the reason you expect. A test that passes before the change proves nothing.
3. Write the code until it passes.
4. For a regression test added after a fix, temporarily revert the fix and confirm the test fails.

Expected values come from the requirement and are written out by hand. Never compute the expected value with the code under test or a copy of its logic.

## Choosing cases like an experienced engineer

- Start from one meaningful success case, with realistic inputs.
- Add a case only when it differs in rule, boundary, or consequence: an edge where behavior changes (empty, one, exactly at a limit, just past it), a different branch of a rule, or a different failure. Another value from the middle of a range adds nothing.
- Ask what would realistically go wrong in production: a time range that crosses midnight, a file that exists but is empty, a tool that exits 0 with an error message, a path with spaces, a second run of the same command.
- For anything with side effects (files, processes, OS registrations, sessions), test the **state left after each realistic failure**, not only that an exception was raised: nothing written, partial state reported, an unknown outcome reported as unknown, the old file intact after a failed replace.
- For an unattended path, test that it completes with stdin closed and never prompts.

## Where to observe behavior

Test through the narrowest stable public entry point that shows the behavior:

- a pure function for a decision or a computation,
- an integration against a stand-in executable or files under `tmp_path`, for process and file handling,
- a few end-to-end tests through the CLI runner, for exit codes, streams, and wiring.

Never test private helpers directly. If a private helper seems to need its own test, it is probably a public decision that deserves its own function.

## Real, fake, mock

Prefer in this order:

1. **Real:** pure logic, real models, real files under `tmp_path`.
2. **Fake:** a small hand-written substitute at a real boundary, such as the one subprocess-execution function, that returns or raises what the test sets.
3. **Mock or spy** (`unittest.mock`, with `autospec=True`): only when the interaction itself is the guarantee, such as the exact generated command line, a timeout being set, stdin being closed, or sensitive content being kept out of argv.

Substitute at one boundary. If a test needs many patches to run, find the boundary that replaces them. A test with a double proves only the caller's side; the integration needs its own test against a stand-in.

Use only pytest and the dev dependencies the project already has. Do not add `pytest-mock`, Hypothesis, snapshot plugins, or other test dependencies without asking.

## Isolation

The suite never:

- runs a real external tool, agent, or service, or needs one on `PATH`,
- registers, changes, or removes a real OS job,
- reads or writes the real home directory, real config, or real application state and log locations,
- needs the network or credentials.

Redirect with `tmp_path` and `monkeypatch`. Point the project's file-locations module at `tmp_path` in one fixture instead of patching each path. Control the clock by passing time in or patching its one accessor. Never `sleep` to synchronize.

## Style

- Name tests by condition and outcome: `test_<condition>_<outcome>`, such as `test_range_ending_on_interval_includes_end_time`.
- Arrange, act, assert, in that order. Keep scenario values visible in the test body.
- Use `pytest.mark.parametrize` when cases share one assertion, with readable `ids` when the values alone are unclear. No branching inside a test.
- One test module per source module. Keep single-use fixtures in the test module and shared ones in the nearest `conftest.py`. Extract shared setup on its third use.
- Assert results and state, not calls, except where the call is the guarantee.
- Every assertion must be able to fail. Check that it would fail if the behavior broke.

## Failing tests

Never make a test pass by bending either side. A failing test is information.

1. Read the test and find what it was meant to protect: its name, its assertions, the requirement or bug behind it, and the history if needed.
2. Decide which side is wrong against the intended behavior:
   - The code broke the behavior → fix the code.
   - The requested change deliberately changed the behavior → update the test to the new requirement, and say so in your report.
   - The test was wrong about the requirement → fix the test, and explain why.
   - You cannot tell → stop and ask, showing the failure and what you found.
3. Never loosen an assertion, add a skip or `xfail`, widen a tolerance, or copy the current output into the expected value just to make the run green.

A failure in code your change did not touch: report it with its output and leave it alone.

A flaky test is a bug. Rerun it alone, then with its file, then the suite. Look for shared state, the clock, the working directory, the environment, and reused temp paths. Do not skip it without a named reason.

## Verify

- Run the project's check script, then the tests affected by your change.
- After moving or renaming tests, compare `pytest --collect-only -q` counts before and after.
- The suite must pass on every supported OS, and CI usually runs them all. Before finishing, think through path separators, case sensitivity, encodings, line endings, `.cmd` shims, file locking, and platform skips ([techniques.md](references/techniques.md#platform-specific-tests)), and say which platforms you could not run.

## Reviewing tests

Judge a test by what it would catch. For each weak test, say which guarantee it claims to protect and what bug would pass it anyway. Report tests that cannot fail, that only restate the implementation, or that are redundant, as readily as missing coverage.

# Errors

Expected failures are part of the interface. Unexpected ones must surface as defects. Never hide either.

## Exception types

- One application base exception lives in a small shared module that imports nothing else from the project. The entry point catches it in one place. Everything else surfaces as a defect with a traceback.
- Each feature defines its subclasses next to its code.
- Add a subclass only when a caller acts differently. Name it for what happened: `ToolNotInstalledError`, `NotLoggedInError`, `QuotaExhaustedError`, `OperationTimeoutError`. Not `ProcessingError` or `FeatureError`.
- Put what callers branch on in the type or in fields, never only in the message text.
- `ValueError`, `TypeError`, and `AssertionError` signal programmer errors. Do not use them for expected failures.

## Where to catch

| Situation | Do |
|---|---|
| A low-level error (`FileNotFoundError`, `OSError`, `subprocess.TimeoutExpired`, a JSON decode error) means something specific to the operation | Translate it right there, chained: `raise X(...) from exc` |
| A caller can already act on the existing exception | Let it propagate unchanged |
| You can recover fully | Catch it and recover. Recovery means the operation still meets its contract |
| You can add context the caller needs | Catch, raise a more specific error `from exc` |
| None of these | Do not catch |

Keep the `try` block to the statements that raise what you handle:

```python
try:
    completed = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )
except FileNotFoundError as exc:
    raise ToolNotInstalledError(tool) from exc
except subprocess.TimeoutExpired as exc:
    raise OperationTimeoutError(tool, timeout_seconds) from exc

if completed.returncode != 0:
    ...  # outside the try: parsing errors here are not launch errors
```

## Forbidden

- Bare `except:`, and `except Exception:` anywhere except the top-level entry point's crash handler.
- `except ...: pass`, and logging an error then continuing as if it succeeded.
- Returning `None`, `[]`, `{}`, `False`, or a default in place of a failure. A function that cannot do its job raises.
- Catching `KeyboardInterrupt` or `BaseException` except to clean up and re-raise.
- `return`, `break`, or `continue` inside `finally`. It swallows exceptions, and Python 3.14 warns about it.
- Logging and re-raising the same error at every layer. One place reports it.

## Timeouts and uncertain outcomes

A timeout is an exception named for the event. The caller decides what it means: some operations may have taken effect, others certainly did not. Do not convert a timeout into success or into a definite failure inside the integration.

## Cleanup

- Use `with` or `finally` for anything with a lifetime.
- A cleanup failure must not replace the primary error. If cleanup can fail, catch that failure narrowly inside the cleanup, keep the original exception propagating, and report the cleanup problem only if it affects recovery.

## Messages

- Say what failed and the relevant value: the tool, the path, the option.
- No tokens, secrets, or user content, and no raw external output beyond a short, bounded snippet.
- Write for the person who will read it. The entry point decides how it is shown.

## Results instead of exceptions

Use a return value, not an exception, for outcomes that are not failures and that callers branch on, such as "already up to date", "created", "replaced". Use an enum or a small frozen model, not a tuple of flags.

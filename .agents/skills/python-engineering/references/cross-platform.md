# Cross-Platform Code

Code must run on every operating system the project supports; the project docs list them. Most portability bugs come from a POSIX habit that silently fails on Windows, or from assuming two OS facilities behave alike. Keep platform differences in as few places as possible and make the rest of the code platform-neutral.

## Where platform decisions live

- Read the platform in one place per decision, usually the wiring or factory that picks an implementation. Pass the result into the code that needs it. Do not scatter `sys.platform` or `os.name` checks.
- Compare `sys.platform` against `"darwin"`, `"win32"`, and `"linux"`. Type checkers narrow on it; they do not narrow on `platform.system()`.
- Put each platform's implementation in its own module. Import platform-only standard modules (`winreg`, `fcntl`, `pwd`, `grp`, `termios`) only inside that module, and import the module itself lazily from the factory, so importing the package never fails on another OS.
- An unsupported platform fails before any effect, with a message naming the platform and what is supported.
- Never assume two OS facilities behave the same because they serve the same purpose. Schedulers, service managers, and credential stores differ in missed-run behavior, environment, account context, and logging. Write down each platform's behavior in the project docs, and verify it on that platform before stating it as fact.

## Paths

- Use `pathlib.Path` for every filesystem path. Never join or split paths with `"/"` string operations.
- Get user directories from `platformdirs` and the home directory from `Path.home()`. Do not read `HOME` directly; Windows uses `USERPROFILE`.
- macOS (by default) and Windows have case-insensitive filesystems. Do not rely on names that differ only in case, and compare paths after `resolve()`.
- `resolve()` follows symlinks, and macOS has system-level ones: `/tmp` and `/var` resolve under `/private`. Compare resolved paths with resolved paths.
- Names built from user or external data must be valid on Windows: no `<>:"/\|?*`, no trailing dots or spaces, no reserved names such as `CON` or `NUL`. Prefer generated identifiers to sanitizing free text.
- Windows paths may be limited to 260 characters. Keep generated directory trees shallow and names short.
- Use `Path.as_posix()` only for identifiers and display, never to build a path you will open.

## Files and text

- Pass `encoding="utf-8"` to every `open`, `read_text`, and `write_text`. On Windows the default encoding is the locale code page, not UTF-8.
- Text mode translates line endings. When writing a file another program consumes, choose its `newline=` and encoding deliberately; some Windows tools expect UTF-16 or CRLF.
- Windows cannot delete or replace a file that another process holds open, and `os.replace` then raises `PermissionError`. Close your own handles first (use `with`), and treat the error as a real failure rather than retrying blindly.
- POSIX permission bits are mostly ignored on Windows: `chmod(0o600)` only toggles the read-only flag. Files under the user's profile are private through default ACLs. Do not claim a protection the platform does not give, and skip permission assertions on Windows.
- Creating symlinks on Windows needs a privilege or Developer Mode. Do not depend on creating them.
- File timestamps have different resolution across filesystems. Never use them to order events written within the same second.

## Processes

- Resolve executables with `shutil.which`, which honours `PATHEXT` on Windows. A tool installed through npm resolves to a `.cmd` shim there.
- Arguments to a `.cmd` or `.bat` file pass through `cmd.exe` parsing. Never send untrusted, multi-line, or large content as arguments to a shim; use stdin or a file.
- Windows limits a command line to about 32K characters, far below POSIX limits.
- There are no shebangs or `env` on Windows. Invoke interpreters explicitly when you control the call.
- Use `os.pathsep` to build `PATH`-style variables. Environment variable names are case-insensitive on Windows.
- Signals differ. On Windows, `terminate()` and `kill()` both call `TerminateProcess`, POSIX process groups do not exist, and Ctrl-C reaches every process in the console. Design shutdown per platform and verify it there.
- A child process may write in the console's code page rather than UTF-8. Decode with `errors="replace"`, and check the real output on Windows before parsing it.

## Time

- Wall-clock times repeat or vanish at daylight-saving transitions, and each OS scheduler handles that differently. Decide the behavior and document it per platform.
- `zoneinfo` on Windows needs the `tzdata` package. Prefer local naive times where the OS interprets them, and convert to aware datetimes only where an absolute instant is needed.

## Verifying

- Code is portable only once it has run on each platform. CI usually covers the platforms you cannot run locally; tests for platform-specific code are described in `python-testing`.
- When you change platform-specific code you could not run, say which platforms are unverified.

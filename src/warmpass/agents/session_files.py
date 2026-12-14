"""Parse the JSON Lines files coding agents keep their sessions in."""

import json
from pathlib import Path

from warmpass.handoff.base import UnreadableSessionError


def read_session_file(path: Path) -> bytes:
    """Return a session file's bytes, or raise UnreadableSessionError if it cannot be opened."""
    try:
        return path.read_bytes()
    except OSError as exc:
        raise UnreadableSessionError(f"Cannot read {path}: {exc.strerror}") from exc


def parse_json_lines(data: bytes, *, path: Path) -> list[object]:
    """Parse one JSON value per line, or raise UnreadableSessionError.

    A final line without its newline is ignored when it is not valid JSON yet,
    because the agent may be writing it right now. Error messages name the
    line, never its content.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UnreadableSessionError(f"{path} is not UTF-8 text") from exc

    lines = text.split("\n")
    records: list[object] = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            if number == len(lines) and records:
                break
            raise UnreadableSessionError(
                f"{path} line {number} is not valid JSON"
            ) from exc
    return records


def first_line(text: str) -> str | None:
    """Return the first non-blank line of a message, stripped, or None if it has none."""
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return None

"""Choose and order the source sessions handoff offers."""

import os
from pathlib import Path

from warmpass.handoff.base import SessionStore
from warmpass.handoff.models import SessionScan


def list_sessions(store: SessionStore, *, directory: Path | None) -> SessionScan:
    """Return the store's sessions, newest first, limited to `directory` unless it is None.

    Reads the agent's session files, and resolves directories through the file system.
    """
    scan = store.scan()
    sessions = scan.sessions
    if directory is not None:
        sessions = [s for s in sessions if is_same_directory(s.directory, directory)]
    return SessionScan(
        sessions=sorted(
            sessions, key=lambda session: session.last_activity, reverse=True
        ),
        skipped=scan.skipped,
    )


def is_same_directory(first: Path, second: Path) -> bool:
    """Tell whether two paths name the same directory once symlinks and case rules apply."""
    return os.path.normcase(first.resolve()) == os.path.normcase(second.resolve())

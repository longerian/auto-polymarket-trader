"""Shared inter-process lock for config lifecycle mutations.

Both promotion (issue #42) and shadow materialization (#39) must hold
this lock while reading/writing config.toml.  Using a single shared
``flock`` path guarantees mutual exclusion — two different lock files
do not serialize each other.
"""

from __future__ import annotations

import fcntl
import os
from pathlib import Path

LIFECYCLE_LOCK_PATH = Path("data/evolution/lifecycle.lock")


def acquire_lifecycle_lock(lock_dir: Path | None = None) -> int:
    """Acquire an exclusive inter-process lifecycle lock.

    Returns a raw file descriptor that must be released via
    :func:`release_lifecycle_lock`.
    """
    path = (lock_dir or LIFECYCLE_LOCK_PATH.parent) / "lifecycle.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def release_lifecycle_lock(fd: int) -> None:
    """Release the lifecycle lock previously acquired."""
    fcntl.flock(fd, fcntl.LOCK_UN)
    os.close(fd)

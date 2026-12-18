import errno
import os
from contextlib import contextmanager


@contextmanager
def event_lock(path):
    """Prevent two launcher processes from serving or restoring the same database."""
    with path.with_name(path.name + ".lock").open("a+b") as lockfile:
        try:
            if os.name == "nt":
                import msvcrt

                lockfile.seek(0)
                msvcrt.locking(lockfile.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            busy = exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK)
            # Some Windows CRT environments return no errno for a sharing conflict.
            if not busy and not (os.name == "nt" and exc.errno == 0):
                raise
            raise SystemExit(
                "The app is already running for this database. Stop it before restoring or resetting the PIN."
            ) from exc
        # Closing the file releases the OS lock, including after a process exit.
        yield

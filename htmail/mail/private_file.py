"""Replace a file only its owner can read, in one step that survives a crash."""
import os
import tempfile
from pathlib import Path


def write_private(path: Path, payload: bytes) -> None:
    """Written 0600 from the first byte, and put in place with one rename.

    write_text then chmod leaves a window where the file exists under the
    process umask. Opening the real file O_TRUNC destroys the previous
    contents before writing a byte, so one failed write on a full disk left
    the file empty. os.write can also return short without raising, which
    would rename a truncated file over a good one, so the count is checked.

    The data is flushed to disk before the rename and the directory after
    it. Without that a power cut could leave the rename on disk and the
    bytes it points at not, which is an empty or partial file. Windows
    cannot sync a directory, so there a power cut just after a save may
    bring back the previous whole file; never an empty or partial one.
    """
    fd, temporary_name = tempfile.mkstemp(dir=path.parent,
                                          prefix=f"{path.name}.", suffix=".tmp")
    temporary = Path(temporary_name)
    try:
        try:
            written = os.write(fd, payload)
            if written == len(payload):
                os.fsync(fd)
        finally:
            os.close(fd)
        if written != len(payload):
            raise OSError(
                f"wrote {written:,} of {len(payload):,} bytes to "
                f"{temporary}; the disk is probably full")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except BaseException:
        # Not renamed into place, whatever stopped it: an interrupt left
        # the temporary file behind when only OSError cleaned up.
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    _sync_directory(path.parent)


def _sync_directory(directory: Path) -> None:
    """Make the rename itself durable. Windows cannot open a directory, and
    some filesystems refuse to sync one; the file is in place either way."""
    if os.name == "nt":
        return
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass    # the rename is done: an error now is not a failed save

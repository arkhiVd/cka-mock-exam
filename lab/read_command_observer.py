"""Read bounded spool files on a disposable workstation over operator SSH."""

import os
import pwd
import stat
import sys
from pathlib import Path

LIMIT = 262144
PRESENT = b"\n!observer\n"


def records(account):
    directory = Path(account.pw_dir) / ".local/state/practice-observer"
    if directory.resolve() != directory:
        return
    try:
        folder = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return
    try:
        for name in sorted(os.listdir(folder))[-32:]:
            if not name.startswith("bash."):
                continue
            try:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            except OSError:
                continue
            with os.fdopen(fd, "rb") as handle:
                info = os.fstat(handle.fileno())
                if (
                    stat.S_ISREG(info.st_mode)
                    and info.st_uid == account.pw_uid
                    and info.st_nlink == 1
                    and not info.st_mode & 0o077
                    and info.st_size <= LIMIT
                ):
                    yield handle.read(LIMIT)
    finally:
        os.close(folder)


def sanitized(chunk, row_pattern, category_pattern):
    valid = []
    for line in chunk.decode("ascii", errors="replace").splitlines():
        match = row_pattern.fullmatch(line)
        if match and category_pattern.fullmatch(match[4]):
            valid.append(line.encode("ascii") + b"\n")
    return PRESENT + b"".join(valid)


if __name__ == "__main__":
    # The coordinator supplies the same patterns it uses to validate received rows.
    row_pattern, category_pattern = globals()["ROW"], globals()["CATEGORY"]
    remaining = LIMIT
    for username in sys.argv[1:]:
        for chunk in records(pwd.getpwnam(username)):
            data = sanitized(chunk, row_pattern, category_pattern)[:remaining]
            sys.stdout.buffer.write(data)
            remaining -= len(data)
            if remaining <= 0:
                break
        if remaining <= 0:
            break

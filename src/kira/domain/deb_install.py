"""Pass a verified download to the administrative DEB installer on stdin."""

import os
import shlex
import stat
from pathlib import Path
from typing import BinaryIO

HELPER = "/usr/libexec/kira/install-deb"


def command(package: Path, digest: str, mode: str, *, elevate: str = "") -> list[str]:
    return [*([elevate] if elevate else []), HELPER, mode, package.name, digest]


def displayed(argv: list[str], package: Path) -> str:
    return f"{shlex.join(argv)} < {shlex.quote(str(package))}"


def package_input(package: Path) -> BinaryIO:
    """Open the download as the calling user before requesting elevation."""
    fd = os.open(package, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_NOCTTY)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("The downloaded package is not a regular file")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise

"""The ``kira`` command of Kira Terminal alone, as the first command of a new installation.

usage: first_command.py [arguments of kira…]

As in without_window.py, the window's libraries cannot be imported. With
KIRA_TEST_RELEASE_KEY (the PEM of a test public key) this Kira is also a package installed
on Ubuntu 24.04 whose releases are signed with that key: ``kira update`` then checks,
downloads and verifies a release served on 127.0.0.1 (KIRA_UPDATE_RELEASE_URL). Without a
terminal it stops before installing and shows the commands, as it does from a script.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import without_window  # noqa: E402


def main() -> int:
    sys.meta_path.insert(0, without_window.NotInstalled())  # before Kira looks for the window's libraries
    key = os.environ.get("KIRA_TEST_RELEASE_KEY")
    if key:
        from kira.ui import releases

        releases.RELEASE_PUBLIC_KEY = key
        releases.install_kind = lambda module_file=None: ("package", Path(sys.prefix))
        releases.ubuntu_version = lambda *args, **kwargs: "24.04"
    sys.argv = [sys.argv[0], "kira", *sys.argv[1:]]
    return without_window.main()


if __name__ == "__main__":
    raise SystemExit(main())

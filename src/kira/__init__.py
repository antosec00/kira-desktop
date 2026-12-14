"""Kira Desktop."""

import os as _os
import sys as _sys

# `python -m kira…` puts the current folder first on sys.path, and Kira is often started
# inside a project. While the module is being located sys.argv[0] is "-m": drop that entry
# before anything else is imported, so a project's sqlite3.py or rich.py never runs in Kira.
if (_sys.argv[:1] == ["-m"] and not _sys.flags.safe_path and _sys.path
        and _os.path.normcase(_os.path.abspath(_sys.path[0] or _os.curdir))
        == _os.path.normcase(_os.getcwd())):
    del _sys.path[0]

from kira.domain.compat import install_windows_compat  # noqa: E402

install_windows_compat()

__version__ = "0.45.2"

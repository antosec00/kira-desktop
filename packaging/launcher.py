"""Installed launcher: isolated system Python, immutable bundled dependencies."""

import sys
from pathlib import Path

# The package ships no bytecode and its folder belongs to the system: a Kira started as root
# (sudo, a container) must not leave __pycache__ there, which an update with the same file
# times and sizes would then run instead of the new code. Before any import of Kira.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))

from kira.cli import main  # noqa: E402

raise SystemExit(main())

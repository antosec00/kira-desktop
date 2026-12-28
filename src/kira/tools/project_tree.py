"""Bounded project listings for the editor and composer."""

import itertools
import os
from pathlib import Path
import stat
from collections.abc import Iterator, Set

from kira.domain.contracts import KiraError
from kira.domain.project_paths import windows_name_problem
from kira.tools.filesystem import FileTools, WINDOWS, link_like


def project_entries(files: FileTools, *, ignored_dirs: Set[str], budget: int,
                    start: Path = Path("."), recursive: bool = True) -> Iterator[tuple[Path, bool]]:
    """Yield visible regular files and directories. All examined names count towards the budget."""
    pending = [start]
    while pending and budget > 0:
        current = pending.pop()
        children: list[Path] = []
        visible: list[tuple[Path, bool]] = []
        try:
            with files.open_directory(str(current)) as folder, os.scandir(folder) as listing:
                for entry in itertools.islice(listing, budget):
                    budget -= 1
                    name = entry.name
                    if name.startswith(".") and name not in {".env.example", ".gitignore"}:
                        continue
                    if WINDOWS and windows_name_problem(name):
                        continue
                    try:
                        name.encode("utf-8")
                        info = entry.stat(follow_symlinks=False)
                    except (UnicodeError, OSError):
                        continue
                    if link_like(info):
                        continue
                    path = current / name
                    directory = stat.S_ISDIR(info.st_mode)
                    if directory:
                        if name in ignored_dirs or name.startswith("."):
                            continue
                        if recursive:
                            children.append(path)
                    elif not stat.S_ISREG(info.st_mode):
                        continue
                    visible.append((path, directory))
        except (OSError, KiraError):
            if current == start:
                raise
            continue
        yield from sorted(visible, key=lambda row: (not row[1], row[0].name.casefold(), row[0].name))
        pending.extend(sorted(children, reverse=True))

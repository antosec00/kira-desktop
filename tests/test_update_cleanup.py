"""Downloaded packages and automatic backups do not pile up (A5, controllo del 17/12/2026).

- Once a version has really started, the packages of that version and of the earlier
  ones go from data/updates; a newer one (an update not installed yet) stays.
- The backup made before an update has a name of its own and only the last three stay.
- A backup made by hand is never touched.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import time
from pathlib import Path

import pytest

from kira import __version__
from kira.domain import updating
from kira.domain.paths import Paths
from kira.service.server import Service
from kira.service.storage import Store

UUID = "0123456789abcdef0123456789abcdef"


def profile(root: Path) -> Paths:
    paths = Paths(*(root / part for part in ("config", "data", "state", "runtime")))
    paths.ensure()
    return paths


def packages(folder: Path, names: list[str]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_bytes(b"x")


def test_the_packages_of_this_version_and_the_earlier_ones_go(tmp_path):
    paths = profile(tmp_path)
    folder = paths.data / "updates"
    old = ["kira-desktop_0.47.0_ubuntu24.04_amd64.deb", "kira-terminal_0.48.0_ubuntu26.04_amd64.deb",
           "kira-desktop_0.48.0_windows_amd64_setup.exe", f".kira-desktop_0.46.0_ubuntu24.04_amd64.deb.{UUID}.part",
           "kira-desktop_0.9.9_ubuntu24.04_amd64.deb"]
    kept = ["kira-desktop_0.49.0_ubuntu24.04_amd64.deb", f".kira-terminal_1.0.0_windows_amd64_setup.exe.{UUID}.part",
            "notes.txt", "kira-desktop_latest.deb"]
    packages(folder, old + kept)
    removed = updating.prune_packages(paths, "0.48.0")
    assert sorted(removed) == sorted(old)
    assert sorted(path.name for path in folder.iterdir()) == sorted(kept)


def test_a_name_with_a_line_break_is_not_a_package(tmp_path):
    """The name must be a package name and nothing else ($ also accepted a final line break)."""
    paths = profile(tmp_path)
    folder = paths.data / "updates"
    odd = ["kira-desktop_0.47.0_ubuntu24.04_amd64.deb\n", "kira-desktop_0.47.0_ubuntu24.04_amd64.deb\r"]
    # Windows refuses these names even before the updater sees the directory.
    assert all(updating._PACKAGE.match(name) is None for name in odd)
    if os.name == "nt":
        return
    packages(folder, odd)
    assert updating.prune_packages(paths, "0.48.0") == []
    assert sorted(path.name for path in folder.iterdir()) == sorted(odd)


def test_nothing_goes_while_an_update_is_running(tmp_path):
    paths = profile(tmp_path)
    folder = paths.data / "updates"
    packages(folder, ["kira-desktop_0.47.0_ubuntu24.04_amd64.deb"])
    updating.begin(paths)
    try:
        assert updating.prune_packages(paths, "0.48.0") == []
    finally:
        updating.end(paths)
    assert (folder / "kira-desktop_0.47.0_ubuntu24.04_amd64.deb").exists()


def test_a_link_is_never_followed(tmp_path):
    paths = profile(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    packages(elsewhere, ["kira-desktop_0.47.0_ubuntu24.04_amd64.deb"])
    paths.data.mkdir(parents=True, exist_ok=True)
    (paths.data / "updates").symlink_to(elsewhere)
    assert updating.prune_packages(paths, "0.48.0") == []
    assert (elsewhere / "kira-desktop_0.47.0_ubuntu24.04_amd64.deb").exists()
    os.unlink(paths.data / "updates")
    packages(paths.data / "updates", [])
    (paths.data / "updates" / "kira-desktop_0.47.0_ubuntu24.04_amd64.deb").symlink_to(
        elsewhere / "kira-desktop_0.47.0_ubuntu24.04_amd64.deb")
    assert updating.prune_packages(paths, "0.48.0") == []


def backup_of_an_earlier_version(database: Path, index: int) -> Path:
    """The copy made before an update that really happened: a service that then restarted."""
    store = Store(database)
    try:
        path = store.backup(kind="update")
    finally:
        store.close()
    stamp = time.time() - 100 + index  # distinct modification times, oldest first
    os.utime(path, (stamp, stamp))
    return path


def test_automatic_backups_keep_the_last_three_and_never_touch_the_manual_ones(tmp_path):
    store = Store(tmp_path / "kira.sqlite3")
    try:
        manual = [store.backup() for _ in range(2)]
    finally:
        store.close()
    automatic = [backup_of_an_earlier_version(tmp_path / "kira.sqlite3", index) for index in range(5)]
    assert all(path.name.startswith("kira-backup-update-") for path in automatic)
    assert all(not path.name.startswith("kira-backup-update-") for path in manual)
    store = Store(tmp_path / "kira.sqlite3")
    try:
        store.backup(kind="update")
    finally:
        store.close()
    left = sorted(path.name for path in tmp_path.glob("kira-backup-update-*.sqlite3"))
    assert len(left) == 3
    assert all(path.exists() for path in manual)
    assert not automatic[0].exists() and not automatic[1].exists() and not automatic[2].exists()
    assert automatic[3].exists() and automatic[4].exists()


def test_retrying_an_update_replaces_its_own_backup_and_keeps_the_older_ones(tmp_path):
    """Seconda revisione, minore 5: «Aggiorna ora» pressed again while the service is busy.

    The same service makes a new copy at each try: it replaces the copy of the previous
    try, so the copies of the earlier updates stay.
    """
    database = tmp_path / "kira.sqlite3"
    earlier = [backup_of_an_earlier_version(database, index) for index in range(2)]
    store = Store(database)
    try:
        manual = store.backup()
        tries = [store.backup(kind="update") for _ in range(4)]
    finally:
        store.close()
    assert all(path.exists() for path in earlier)
    assert manual.exists()
    assert [path.exists() for path in tries] == [False, False, False, True]
    assert len(list(tmp_path.glob("kira-backup-update-*.sqlite3"))) == 3


def test_a_manual_backup_is_never_counted(tmp_path):
    store = Store(tmp_path / "kira.sqlite3")
    try:
        manual = [store.backup() for _ in range(6)]
        assert all(path.exists() for path in manual)
        with pytest.raises(ValueError):
            store.backup(kind="other")
    finally:
        store.close()


def test_the_words_follow_the_order_and_say_when_kira_update_makes_the_copy():
    """Seconda revisione, minore 6: the download comes first; «kira update» needs the service."""
    import json

    root = Path(__file__).resolve().parents[1]
    dialog = (root / "src" / "kira" / "ui" / "qml" / "UpdateDialog.qml").read_text(encoding="utf-8")
    english = json.loads((root / "src" / "kira" / "ui" / "translations" / "en" / "updates.json")
                         .read_text(encoding="utf-8"))
    assert "Kira fa prima un backup" not in dialog
    sentence = ("Prima di aggiornare, Kira fa un backup coerente del database e aggiorna solo quando il servizio "
                "non ha lavoro in corso. Progetti, chat e impostazioni restano dove sono.")
    assert sentence in dialog
    assert english[sentence].startswith("Before updating, Kira makes a consistent database backup")
    italian = " ".join((root / "docs" / "it" / "INSTALLAZIONE.md").read_text(encoding="utf-8").split())
    guide = " ".join((root / "docs" / "en" / "INSTALLATION.md").read_text(encoding="utf-8").split())
    assert "(dalla finestra o con `kira update`)" not in italian
    assert "(from the window or with `kira update`)" not in guide
    # Terza revisione, minore 4: the copy needs a service of the same version too (update.py, «same»).
    assert ("Anche `kira update` fa questa copia, ma solo se il servizio di Kira è acceso e della stessa "
            "versione del comando `kira`") in italian
    assert ("`kira update` makes this copy too, but only when Kira's service is running and of the same "
            "version as the `kira` command") in guide
    assert "(o controllato i sorgenti)" in italian and "(or the sources checked)" in guide


@pytest.fixture
def folder():
    # Short paths: the service socket has a length limit.
    with tempfile.TemporaryDirectory(prefix="kuc-") as directory:
        yield Path(directory)


def test_the_service_cleans_up_once_it_has_started_and_backs_up_by_kind(folder):
    paths = profile(folder)
    current = tuple(int(part) for part in __version__.split("."))
    older = ".".join(map(str, (current[0], current[1], max(0, current[2] - 1)))) if current[2] else "0.0.1"
    newer = ".".join(map(str, (current[0], current[1] + 1, 0)))
    packages(paths.data / "updates", [f"kira-desktop_{older}_ubuntu24.04_amd64.deb",
                                      f"kira-desktop_{__version__}_ubuntu24.04_amd64.deb",
                                      f"kira-desktop_{newer}_ubuntu24.04_amd64.deb"])

    async def scenario():
        service = Service(paths)
        await service.start()
        try:
            left = sorted(path.name for path in (paths.data / "updates").iterdir())
            assert left == [f"kira-desktop_{newer}_ubuntu24.04_amd64.deb"]
            manual = await service._dispatch("database.backup", {})
            automatic = await service._dispatch("database.backup", {"kind": "update"})
            assert Path(automatic["path"]).name.startswith("kira-backup-update-")
            assert not Path(manual["path"]).name.startswith("kira-backup-update-")
            # A kind that is not a word is a wrong argument, not an internal error (revisione).
            from kira.domain.contracts import KiraError

            for wrong in (["update"], {"x": 1}, 3, None, "weekly"):
                with pytest.raises(KiraError) as raised:
                    await service._dispatch("database.backup", {"kind": wrong})
                assert raised.value.code == "INVALID_ARGUMENT", wrong
        finally:
            await service.close()

    asyncio.run(scenario())


def test_the_contract_says_a_second_update_copy_replaces_the_first():
    """Terza revisione, minore 5: the contract of database.backup tells clients about the replacement."""
    root = Path(__file__).resolve().parents[1] / "docs"
    italian = (root / "it" / "CONTRATTI.md").read_text(encoding="utf-8")
    english = (root / "en" / "CONTRACTS.md").read_text(encoding="utf-8")
    row_it = next(line for line in italian.splitlines() if line.startswith("| `database.backup`"))
    row_en = next(line for line in english.splitlines() if line.startswith("| `database.backup`"))
    assert "Una seconda copia `update` chiesta allo stesso servizio prende il posto della prima" in row_it
    assert "A second `update` copy asked of the same service takes the place of the first" in row_en

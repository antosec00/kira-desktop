"""Shared Desktop and Terminal update history, without a Qt dependency."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from kira import __version__
from kira.domain import update_history
from kira.domain.edition import edition
from kira.domain.paths import Paths
from kira.ui import releases
from kira.ui.preferences import read_preferences
from kira.ui.text import tr


def record(paths: Paths, release: dict[str, Any], digest: str) -> None:
    if read_preferences(paths.config).get("update_history") is True:
        product = edition()
        name = releases.release_asset(release, releases.ubuntu_version(), product)
        update_history.handed_off(paths, __version__, product, release, name, digest)


def history_text(paths: Paths) -> str:
    lines = []
    for row in update_history.read(paths):
        date = datetime.fromtimestamp(row["started"]).strftime("%Y-%m-%d %H:%M")
        method = tr("Differenziale") if row["kind"] == "delta" else tr("Completo")
        status = (tr("Avvio confermato il {date}", date=datetime.fromtimestamp(row["observed"]).strftime("%Y-%m-%d %H:%M"))
                  if row["observed"] else tr("Avvio non confermato"))
        size = tr("{size} MB", size=f"{row['size'] / 1e6:.2f}") if row["size"] else tr("Dimensione sconosciuta")
        if row["kind"] == "delta" and 0 < row["size"] < row["full"]:
            size += tr(" · {saved} MB in meno", saved=f"{(row['full'] - row['size']) / 1e6:.2f}")
        lines.append(f"{date} · Kira {row['edition'].title()} · {row['previous']} → {row['target']}\n"
                     f"{method} · {size} · {status}")
    return "\n\n".join(lines) or tr("Nessuna installazione registrata.")

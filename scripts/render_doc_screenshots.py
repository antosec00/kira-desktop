#!/usr/bin/env python3
"""Render the documentation screenshots in docs/images from synthetic data.

The real QML interface runs offscreen with Qt's software renderer. Its Workspace
is never connected to the Kira service or to a provider: a stand-in for the IPC
client replays one recorded chat from the fixture below and leaves every other
request unanswered. Profiles, preferences and caches live in a temporary
directory that is removed afterwards. On the same machine (same Qt, same fonts)
every run writes identical files.

The Italian files keep the names below; another language adds its code before
the extension (settings.png becomes settings-en.png). The English chat, Models
and model window screenshots come from scripts/render_showcase_media.py, so the
English guide takes only the shots that one does not draw from here:

    python3 scripts/render_doc_screenshots.py --language en \
        --shot model-filters.png --shot settings.png
"""

import argparse
import hashlib
import os
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QPointF
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

from kira.domain.paths import Paths
from kira.domain.providers import PROVIDER_SWITCHES
from kira.ui.app import create_engine
from kira.ui.controller import Workspace
from kira.ui.presentation import tr

ROOT = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT = 1380, 900
# The recorded request is two days old whenever the images are rendered: the sidebar
# shows its age ("2 g", "2 d"), so a fixed date would change the images with the calendar.
TIMESTAMP = (datetime.now(UTC) - timedelta(days=2)).replace(microsecond=0).isoformat()
GIB = 1024 ** 3

# Neutral fixture data: fictional projects and files, a local Ollama provider. The visible
# texts exist in each interface language, so a screenshot never mixes two languages.
TEXTS: dict[str, dict[str, Any]] = {
    "it": {
        "projects": (("Guida di viaggio", "~/Documenti/Guida di viaggio"),
                     ("Ricettario", "~/Documenti/Ricettario")),
        "chats": ("Capitolo sulle Dolomiti", "Revisione delle fonti", "Itinerario di tre giorni"),
        "prompt": "Rileggi il capitolo sulle Dolomiti e segnala i passaggi da verificare "
                  "con le fonti.",
        "tools": (("read_file", {"path": "capitoli/dolomiti.md"}),
                  ("search_files", {"path": "fonti", "query": "rifugio"}),
                  ("read_file", {"path": "fonti/rifugi-e-sentieri.md"})),
        "answer": """\
Ho letto il capitolo e confrontato i riferimenti con le schede delle fonti. \
Ecco i passaggi verificati:

| Passaggio | Nel capitolo | Fonte registrata | Azione proposta |
| :--- | :--- | :--- | :--- |
| **Altitudine del rifugio** | `2.120 m` | `2.045 m` (*rifugi-e-sentieri.md*) | Correggere la quota |
| **Orari della funivia** | Assenti | `08:30–17:15` (*Trasporti*) | Aggiungere nota oraria |
| **Nome del sentiero** | Due grafie | `Alta Via n. 2` | Uniformare il testo |

Vuoi che applichi direttamente queste tre correzioni nel capitolo?""",
        "auto": "Il modello consigliato da Kira per la maggior parte dei lavori.",
        "eco": "Veloce ed economico, per attività leggere.",
        "models": {"reasoning": "Ragiona", "image": "Immagine", "sketch": "Schizzo"},
    },
    "en": {
        "projects": (("Travel Guide", "~/Documents/Travel Guide"),
                     ("Recipe Book", "~/Documents/Recipe Book")),
        "chats": ("Dolomites chapter", "Source review", "Three-day itinerary"),
        "prompt": "Reread the Dolomites chapter and flag the passages to check against "
                  "the sources.",
        "tools": (("read_file", {"path": "chapters/dolomites.md"}),
                  ("search_files", {"path": "sources", "query": "hut"}),
                  ("read_file", {"path": "sources/huts-and-trails.md"})),
        "answer": """\
I read the chapter and compared its references with the source notes. \
Here are the passages I checked:

| Passage | In the chapter | Recorded source | Proposed action |
| :--- | :--- | :--- | :--- |
| **Hut altitude** | `2,120 m` | `2,045 m` (*huts-and-trails.md*) | Correct the altitude |
| **Cable car hours** | Missing | `08:30–17:15` (*Transport*) | Add a timetable note |
| **Trail name** | Two spellings | `Alta Via n. 2` | Use one spelling |

Shall I apply these three corrections to the chapter directly?""",
        "auto": "Kira's recommended model for most work.",
        "eco": "Fast and inexpensive, for light tasks.",
        "models": {"reasoning": "Reasoning", "image": "Image", "sketch": "Sketch"},
    },
}
LANGUAGES = tuple(TEXTS)
OLLAMA = {"available": True, "models": [
    {"id": "qwen3:8b", "name": "qwen3:8b", "size_bytes": round(4.87 * GIB),
     "tools_metadata": True, "tools_verified": True},
    {"id": "gemma3:12b", "name": "gemma3:12b", "size_bytes": round(7.59 * GIB)},
    {"id": "llama3.2:3b", "name": "llama3.2:3b", "size_bytes": round(1.88 * GIB),
     "tools_metadata": True},
]}


def _cloud_model(name: str, maker: str, read: float = 0.0, written: float = 0.0, *,
                 per_image: float = 0.0, references: bool = True, quick: str = "") -> dict:
    image = per_image > 0
    return {"id": name.lower().replace(" ", "-"), "name": name, "family": maker, "maker": "",
            "description": quick, "recommended": bool(quick), "scores": {},
            "tools_metadata": not image, "tools_verified": not image,
            "context_window": 65_536 if image else 400_000,
            "max_reference_images": (4 if references else 0) if image else None,
            "supported_reasoning_efforts": [] if image else ["low", "medium", "high"],
            "capabilities": {"tools": not image, "images": references, "reasoning": not image,
                             "image_generation": image},
            "pricing": {"currency": "EUR", "input_per_1m": read, "output_per_1m": written,
                        "per_image": per_image}}


# A hosted provider with a long catalog, so the aids for long lists (search, kinds, orders,
# makers) are shown. The account, the makers, the models and every price are invented: the
# screenshots document the interface, not an offer.
CLOUD_ACCOUNT = {
    "connected": True, "session_expired": False, "service_available": True,
    "email": "giulia@example.com", "name": "Giulia", "plan_tier": "kira_start",
    "plan_label": "Kira Start", "plan_active": True, "currency": "EUR",
    "monthly_limit": 20.0, "monthly_used": 5.8, "monthly_remaining": 14.2,
    "monthly_period_ends_at": "2026-11-14T09:00:00Z",
    "credits_limit": 0.0, "credits_used": 0.0, "credits_remaining": 0.0, "total_remaining": 14.2,
    "max_concurrent": 3, "max_rpm": 40, "max_output_tokens": 16000,
}


def cloud_catalog(texts: dict) -> dict:
    words = texts["models"]
    return {"available": True, "account": CLOUD_ACCOUNT, "models": [
        _cloud_model("Kira Auto", "Atlante", 1.0, 5.0, quick=texts["auto"]),
        _cloud_model("Kira Eco", "Borea", 0.1, 0.4, quick=texts["eco"]),
        _cloud_model("Atlante Pro", "Atlante", 3.0, 15.0),
        _cloud_model("Atlante", "Atlante", 1.0, 5.0),
        _cloud_model("Atlante Mini", "Atlante", 0.25, 1.25),
        _cloud_model("Borea Max", "Borea", 5.0, 25.0),
        _cloud_model("Borea", "Borea", 1.5, 7.5),
        _cloud_model("Borea Flash", "Borea", 0.1, 0.4),
        _cloud_model(f"Cassiopea {words['reasoning']}", "Cassiopea", 2.0, 8.0),
        _cloud_model("Cassiopea Lite", "Cassiopea", 0.2, 0.8),
        _cloud_model(f"Cassiopea {words['image']} Pro", "Cassiopea", per_image=0.12),
        _cloud_model(f"Cassiopea {words['image']}", "Cassiopea", per_image=0.04),
        _cloud_model("Delfino Studio", "Delfino", per_image=0.08),
        _cloud_model(f"Delfino {words['sketch']}", "Delfino", per_image=0.02, references=False),
    ]}


def fixture(language: str) -> dict:
    """Projects, chats, the one recorded request and the hosted catalog in one language."""
    texts = TEXTS[language]
    projects = [{"id": identity, "name": name, "root": root, "permission": permission,
                 "memory": {}}
                for identity, permission, (name, root) in zip(
                    ("guida", "ricettario"), ("project_write", "read_only"), texts["projects"])]
    chats = [{"id": f"chat-{index}", "project_id": "guida", "title": title, "backend": "ollama",
              "model": "qwen3:8b", "settings": {"tools": True}}
             for index, title in enumerate(texts["chats"], 1)]
    run = {"id": "run-1", "project_id": "guida", "session_id": chats[0]["id"],
           "state": "completed", "prompt": texts["prompt"],
           "created_at": TIMESTAMP, "updated_at": TIMESTAMP}
    return {"language": language, "projects": projects, "chats": chats,
            "cloud_chats": [{**chat, "backend": "kira_cloud", "model": "kira-auto",
                             "settings": {}} for chat in chats],
            "cloud": cloud_catalog(texts), "run": run, "tools": texts["tools"],
            "answer": texts["answer"]}


# One file per composition: theme, page (0 chat, 1 Models, 3 Settings) and extras.
SHOTS: dict[str, dict[str, Any]] = {
    "chat-dark.png": {"mode": "dark"},
    "chat-light.png": {"mode": "light"},
    "model-popover.png": {"sidebar": "rail", "popover": True},
    "models.png": {"page": 1},
    "model-filters.png": {"page": 1, "cloud": True, "scroll_to": "pageModelFilters"},
    "settings.png": {"page": 3},
}


def shot_filename(name: str, language: str) -> str:
    """The file of composition `name`: Italian keeps the name, other languages add their code."""
    return name if language == "it" else f"{Path(name).stem}-{language}{Path(name).suffix}"


def run_events(data: dict) -> list[dict]:
    """The durable events of the one completed request, in recorded order."""
    run = data["run"]
    payloads = [("message.user", {"content": run["prompt"]})]
    for index, (name, arguments) in enumerate(data["tools"], 1):
        tool = {"tool_id": f"tool-{index}", "name": name}
        payloads += [("tool.started", {**tool, "arguments": arguments}),
                     ("tool.completed", {**tool, "result": {"ok": True, **arguments}})]
    payloads += [("message.completed", {"item_id": "answer", "content": data["answer"]}),
                 ("run.state", {"state": "completed"})]
    return [{"run_id": run["id"], "seq": seq, "type": kind, "timestamp": TIMESTAMP,
             "payload": payload} for seq, (kind, payload) in enumerate(payloads, 1)]


def synthetic_client(chat: dict, data: dict):
    """Stand-in for LocalClient.request: the fixture chat replays, nothing else is answered."""
    run = data["run"]

    def request(method, params, callback=None, failed=None, **_options) -> bool:
        if method == "session.snapshot" and params.get("session_id") == chat["id"]:
            callback({"session": chat, "runs": [run], "artifacts": []})
        elif method == "run.subscribe" and params.get("run_id") == run["id"]:
            callback({"events": run_events(data), "has_more": False})
        return True
    return request


def refuse_connection() -> None:
    raise RuntimeError("Documentation screenshots never connect to the Kira service")


def wait_until(condition, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise RuntimeError("The interface did not reach the expected state")
        QTest.qWait(20)


def render(profile: Path, data: dict, *, mode: str = "dark", page: int = 0,
           sidebar: str = "full", popover: bool = False, cloud: bool = False,
           scroll_to: str = "") -> QImage:
    """One screenshot of the fixture `data`; `scroll_to` names the item brought to the top."""
    paths = Paths(*(profile / part for part in ("config", "data", "state", "runtime")))
    chats = data["cloud_chats"] if cloud else data["chats"]
    workspace = Workspace(paths)
    workspace.client.request = synthetic_client(chats[0], data)
    workspace.client.connect_service = refuse_connection
    workspace._connected_value = True
    workspace._status = tr("Servizio connesso")
    workspace._projects, workspace._project = data["projects"], data["projects"][0]
    workspace._sessions = list(chats)
    workspace._catalogs = {"ollama": OLLAMA}
    if cloud:
        workspace._catalogs["kira_cloud"] = data["cloud"]
        workspace.kiraCloudAccount._status = dict(data["cloud"]["account"])
    # Mirror the service snapshot using only the catalogs supplied by this fixture.
    workspace._settings.update({flag: name in workspace._catalogs
                                for name, flag in PROVIDER_SWITCHES.items()})
    workspace._preferences.update(language=data["language"], onboarding_complete=True,
                                  resume_hint_visible=False, sidebar_mode=sidebar)
    workspace._preferences["appearance"]["mode"] = mode
    engine = create_engine(workspace)
    if not engine.rootObjects():
        raise RuntimeError("The QML interface failed to load")
    window = engine.rootObjects()[0]
    window.resize(WIDTH, HEIGHT)
    QTest.qWait(200)

    # Open the chat in the laid-out window, as a click in the sidebar would, and
    # unfold its recorded tool operations, as a click on their group would.
    workspace.selectSession(chats[0]["id"])
    group = next(index for index, row in enumerate(workspace.transcript.rows)
                 if row["toolGroupStart"])
    workspace.transcript.setToolGroupExpanded(group, True)
    conversation = window.findChild(QObject, "conversation")
    wait_until(lambda: conversation.property("historyReady")
               and conversation.property("count") == len(workspace.transcript.rows))
    window.setProperty("page", page)
    if scroll_to:
        # Bring the named item to the top of the page, as scrolling down to it would.
        QTest.qWait(200)
        aids = window.findChild(QObject, scroll_to)
        flickable = aids.parentItem()
        while flickable.metaObject().indexOfProperty("contentY") < 0:
            flickable = flickable.parentItem()
        offset = aids.mapToItem(flickable.property("contentItem"), QPointF(0, 0)).y() - 24
        flickable.setProperty("contentY", max(0.0, offset))
    if popover:
        popup = window.findChild(QObject, "modelPopover")
        QMetaObject.invokeMethod(popup, "open")
        wait_until(lambda: popup.property("opened"))
    QTest.qWait(800)
    image = window.grabWindow().convertToFormat(QImage.Format.Format_RGB32)

    window.setProperty("closeConfirmed", True)
    window.close()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    workspace.close()
    workspace.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return image


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "images",
                        help="directory for the PNG files (default: docs/images)")
    parser.add_argument("--language", choices=LANGUAGES, default="it",
                        help="interface and fixture language (default: it)")
    parser.add_argument("--shot", action="append", choices=tuple(SHOTS),
                        help="render only this composition (repeatable; default: all)")
    args = parser.parse_args()
    if (args.language != "it" and not args.shot
            and args.output.resolve() == (ROOT / "docs" / "images").resolve()):
        parser.error("name the --shot files for a language other than it: docs/images also "
                     "holds the screenshots of scripts/render_showcase_media.py")
    data = fixture(args.language)
    with tempfile.TemporaryDirectory(prefix="kira-screenshots-") as temporary:
        scratch = Path(temporary)
        # Offscreen software rendering at scale 1 in UTC, without the desktop
        # session bus; any profile or cache Kira and Qt open is temporary.
        for name in ("QT_SCALE_FACTOR", "QT_SCREEN_SCALE_FACTORS", "QT_FONT_DPI",
                     "QT_QPA_PLATFORMTHEME", "QML_DISK_CACHE_PATH"):
            os.environ.pop(name, None)
        os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", TZ="UTC",
                          DBUS_SESSION_BUS_ADDRESS=f"unix:path={scratch / 'no-bus'}",
                          KIRA_HOME=str(scratch / "kira"), XDG_CACHE_HOME=str(scratch / "cache"))
        time.tzset()
        QQuickStyle.setStyle("Basic")
        app = QGuiApplication([sys.argv[0]])
        args.output.mkdir(parents=True, exist_ok=True)
        for name in args.shot or SHOTS:
            image = render(scratch / "profiles" / Path(name).stem, data, **SHOTS[name])
            if (image.width(), image.height()) != (WIDTH, HEIGHT):
                raise RuntimeError(f"{name}: rendered {image.width()}x{image.height()}")
            target = args.output / shot_filename(name, args.language)
            if not image.save(str(target)):
                raise RuntimeError(f"{name}: could not write {target}")
            print(hashlib.sha256(target.read_bytes()).hexdigest(), target)
        del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""«Kira Local (anteprima)» in names, menus and titles (A10, controllo del 17/12/2026).

Choice of the owner: the preview is named where Kira Local is a name, a menu item,
a title or the place in Settings that a message points to; inside the sentences of
the messages it need not be repeated every time.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from kira.ui import text

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "kira"
CATALOG = SRC / "ui" / "translations" / "en"


@pytest.fixture(autouse=True)
def italian():
    text.use_language("it")
    yield
    text.use_language("it")


def english() -> dict[str, str]:
    merged: dict[str, str] = {}
    for path in CATALOG.glob("*.json"):
        merged.update(json.loads(path.read_text(encoding="utf-8")))
    return merged


def test_the_settings_place_named_in_messages_is_the_settings_title():
    settings = (SRC / "ui" / "qml" / "SettingsPane.qml").read_text(encoding="utf-8")
    assert 'qsTr("Kira Local (anteprima)")' in settings
    sources = "".join(path.read_text(encoding="utf-8") for path in (SRC / "ui").glob("*.py"))
    assert not re.search(r"Connessioni → Kira Local(?! \(anteprima\))", sources)
    catalog = english()
    assert not [value for value in catalog.values() if re.search(r"Connections → Kira Local(?! \(preview\))", value)]


def test_the_composer_chip_names_the_preview():
    source = (SRC / "ui" / "controller.py").read_text(encoding="utf-8")
    chip = source[source.index("def backendShortLabel"):source.index("def _switch_on")]
    assert '"kira_local": tr("Kira Local (anteprima)")' in chip


def test_the_english_catalog_says_preview_in_menus():
    catalog = english()
    assert catalog["Spegni Kira Local (anteprima)"] == "Turn off Kira Local (preview)"
    assert "Spegni Kira Local" not in catalog


@pytest.mark.parametrize(("path", "pattern"), [
    ("docs/it/GUIDA_UTENTE.md", r"\*\*Spegni Kira Local\*\*"),
    ("docs/en/USER_GUIDE.md", r"\*\*Turn off Kira Local\*\*"),
    ("docs/it/PROVIDER.md", r"Connessioni\s+→\s+Kira\s+Local\*\*"),
    ("docs/en/PROVIDERS.md", r"Connections\s+→\s+Kira\s+Local\*\*"),
])
def test_the_guides_use_the_same_names(path, pattern):
    assert not re.search(pattern, (ROOT / path).read_text(encoding="utf-8"))


def test_the_chat_row_title_names_the_preview():
    """The title of Kira Local's row in the chat (revisione indipendente, A10)."""
    source = (SRC / "ui" / "controller.py").read_text(encoding="utf-8")
    assert 'title=tr("KIRA LOCAL (ANTEPRIMA)")' in source and 'tr("KIRA LOCAL")' not in source
    catalog = english()
    assert catalog["KIRA LOCAL (ANTEPRIMA)"] == "KIRA LOCAL (PREVIEW)" and "KIRA LOCAL" not in catalog
    errors = (SRC / "ui" / "service_errors.py").read_text(encoding="utf-8")
    assert "riga KIRA LOCAL (ANTEPRIMA) della chat" in errors
    assert not [value for value in catalog.values() if re.search(r"KIRA LOCAL(?! \(PREVIEW\))", value)]
    for path, title in (("docs/it/PROVIDER.md", "**KIRA LOCAL (ANTEPRIMA)**"),
                        ("docs/en/PROVIDERS.md", "**KIRA LOCAL (PREVIEW)**")):
        guide = " ".join((ROOT / path).read_text(encoding="utf-8").split())
        assert title in guide and not re.search(r"\*\*KIRA LOCAL\*\*", guide)

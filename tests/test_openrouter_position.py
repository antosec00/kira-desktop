"""OpenRouter is never listed next to Kira Cloud as if one were behind the other (A3).

Rule of the owner: OpenRouter is named only as «OpenRouter con chiave propria», the
provider people connect with their own key, and it comes last in every list of
providers, as on the Models page.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from kira.domain.providers import PROVIDERS
from kira.terminal.texts import backend_label
from kira.ui.text import use_language

QML = Path(__file__).resolve().parents[1] / "src" / "kira" / "ui" / "qml"
LABEL_IT = "OpenRouter con chiave propria"
LABEL_EN = "OpenRouter with your own key"


@pytest.fixture
def italian(monkeypatch):
    # Kira Terminal never loads the window's Qt translations; other tests in this process may.
    monkeypatch.delitem(sys.modules, "kira.ui.i18n", raising=False)
    use_language("it")
    yield
    use_language("it")


def test_openrouter_is_the_last_provider():
    assert PROVIDERS[-1] == "openrouter"
    assert PROVIDERS.index("kira_cloud") < PROVIDERS.index("openrouter") - 1


def test_the_terminal_names_openrouter_with_its_own_key(italian):
    assert backend_label("openrouter") == LABEL_IT
    assert backend_label("kira_cloud") == "Kira Cloud"
    use_language("en")
    assert backend_label("openrouter") == LABEL_EN


def test_the_terminal_model_sections_put_openrouter_after_the_others():
    from kira.terminal.workspace import Workspace as TerminalWorkspace

    class Connection:
        settings: dict = {}

        def enabled(self):
            return {"openrouter", "kira_cloud", "claude_api"}

    workspace = TerminalWorkspace.__new__(TerminalWorkspace)
    workspace.connection = Connection()
    assert workspace.enabled == ["kira_cloud", "claude_api", "openrouter"]


def qml_list(name: str, pattern: str) -> list[str]:
    text = (QML / name).read_text(encoding="utf-8")
    found = re.search(pattern, text)
    assert found, (name, pattern)
    return re.findall(r'"([a-z_]+)"', found.group(1))


def test_the_usage_choice_puts_kira_cloud_first_and_openrouter_last():
    providers = qml_list("AccountUsageCard.qml", r"readonly property var providers: \[([^\]]*)\]")
    assert providers[0] == "kira_cloud" and providers[-1] == "openrouter"
    text = (QML / "AccountUsageCard.qml").read_text(encoding="utf-8")
    labels = re.search(r'objectName: "usageProviderChoice".*?model: \[(.*?)\]\n', text, re.S).group(1)
    assert labels.startswith('qsTr("Kira Cloud")') and labels.endswith(f'qsTr("{LABEL_IT}")')


def test_the_composer_choice_puts_openrouter_last():
    providers = qml_list("Main.qml", r"const all = \[([^\]]*)\]")
    assert providers[0] == "kira_cloud" and providers[-1] == "openrouter"
    assert set(providers) == set(PROVIDERS)


def test_the_window_names_openrouter_with_its_own_key():
    text = (QML / "KFormat.qml").read_text(encoding="utf-8")
    assert f'case "openrouter": return qsTr("{LABEL_IT}")' in text
    source = (QML.parent / "controller.py").read_text(encoding="utf-8")
    assert f'"openrouter": tr("{LABEL_IT}")' in source


def test_the_first_start_choices_put_openrouter_last():
    for path, marker in ((QML.parent / "provider_choice.py", "order = ("),
                         (QML.parents[1] / "terminal" / "commands.py", "order = (\"kira_cloud\"")):
        text = path.read_text(encoding="utf-8")
        start = text.index(marker)
        order = re.findall(r'"([a-z_]+)"', text[start:text.index(")", start)])
        assert order[-1] == "openrouter", path.name
        assert set(order) == set(PROVIDERS)


DOCS = Path(__file__).resolve().parents[1] / "docs"


@pytest.mark.parametrize(("name", "old", "label"), [
    ("it/CONTESTO_E_MEMORIA.md", "cronologia; con OpenRouter sul prompt", LABEL_IT),
    ("en/CONTEXT_AND_MEMORY.md", "history; with OpenRouter on the system prompt", LABEL_EN),
    ("it/GUIDA_UTENTE.md", "Per **Google Cloud** e **OpenRouter**:", f"**{LABEL_IT}**"),
    ("en/USER_GUIDE.md", "For **Google Cloud** and **OpenRouter**:", f"**{LABEL_EN}**"),
])
def test_the_guides_name_openrouter_with_its_own_key_next_to_kira_cloud(name, old, label):
    """Two passages left after the first round (revisione indipendente, A3)."""
    text = " ".join((DOCS / name).read_text(encoding="utf-8").split())
    assert old not in text
    assert label in text

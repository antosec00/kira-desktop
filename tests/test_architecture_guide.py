"""The architecture guide covers every client and provider of today (A8, controllo del 17/12/2026).

Kira Terminal, Kira Local (preview), Claude API and the OpenAI-compatible endpoint are in the
diagram and in the text, IT and EN; OpenRouter appears only «with your own key», after
Kira Cloud, never as a «multi-provider gateway».
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUIDES = {
    "it": (ROOT / "docs/it/ARCHITETTURA.md",
           ("Kira Terminal", "Kira Local (anteprima)", "Claude API", "endpoint compatibile OpenAI",
            "kira/local_engine/", "kira/terminal/", "OpenRouter con chiave propria")),
    "en": (ROOT / "docs/en/ARCHITECTURE.md",
           ("Kira Terminal", "Kira Local (preview)", "Claude API", "OpenAI-compatible endpoint",
            "kira/local_engine/", "kira/terminal/", "OpenRouter with your own key")),
}


def diagram(text: str) -> str:
    return text.split("```mermaid\n", 1)[1].split("```", 1)[0]


@pytest.mark.parametrize("language", sorted(GUIDES))
def test_the_guide_names_every_client_and_provider(language):
    path, phrases = GUIDES[language]
    text = path.read_text(encoding="utf-8")
    for phrase in phrases:
        assert phrase in text, (language, phrase)


@pytest.mark.parametrize("language", sorted(GUIDES))
def test_the_diagram_has_the_new_pieces_and_openrouter_last(language):
    path, _ = GUIDES[language]
    graph = diagram(path.read_text(encoding="utf-8"))
    for node in ("Terminal[", "KiraLocal[", "ClaudeApi[", "Endpoint["):
        assert node in graph, (language, node)
    assert "gateway" not in graph.lower() and "multi-provider" not in graph
    services = [line for line in graph.splitlines() if line.strip().startswith("Service -->")]
    providers = [line for line in services if "Codex" not in line and "Browser" not in line
                 and "DB" not in line and "Artifacts" not in line]
    assert "KiraCloud[" in providers[0]
    assert "OpenRouter[" in providers[-1] and re.search(r"OpenRouter\[OpenRouter (con chiave propria|with your own key)\]",
                                                       providers[-1])
    tools = next(line for line in graph.splitlines() if "-->|" in line and "Tools[" in line)
    names = tools.split("-->|", 1)[0].split("&")
    assert names[0].strip() == "KiraCloud" and names[-1].strip() == "OpenRouter"

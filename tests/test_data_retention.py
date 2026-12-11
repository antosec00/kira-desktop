"""Data retention of Kira Cloud models: the catalog field, the zero-retention filter and the labels.

Synthetic catalogs and a recording client: nothing is sent anywhere.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx
import pytest

from kira.backends import kira_cloud
from kira.ui import model_catalog as catalog
from test_kira_cloud import MODELS, connected_backend


def zero() -> dict[str, Any]:
    return {"mode": "zero", "days": None, "label": "Conservazione zero",
            "labels": {"it": "Conservazione zero", "en": "Zero data retention"}}


def kept(days: int | None = None) -> dict[str, Any]:
    it = "Senza conservazione zero" + (f" (fino a {days} giorni)" if days else "")
    en = "No zero data retention" + (f" (up to {days} days)" if days else "")
    return {"mode": "retained", "days": days, "label": it, "labels": {"it": it, "en": en}}


def undeclared() -> dict[str, Any]:
    return {"mode": "undeclared", "days": None, "label": "Non dichiarato",
            "labels": {"it": "Non dichiarato", "en": "Not declared"}}


# ----------------------------------------------------------------------------- reading the field
def test_valid_fields_keep_the_gateways_words_on_one_line() -> None:
    read = kira_cloud._data_retention
    assert read(zero()) == zero()
    assert read(kept(30)) == kept(30) and read(kept()) == kept() and read(undeclared()) == undeclared()
    assert read({**kept(55), "label": "  Senza   conservazione zero\n(fino a 55 giorni) "})["label"] == \
        "Senza conservazione zero (fino a 55 giorni)"
    # Days are the bounds of the contract; absent days mean a period not declared.
    assert read({**kept(), "days": 1})["days"] == 1 and read({**kept(), "days": 3650})["days"] == 3650
    assert read({"mode": "retained", "label": "Senza conservazione zero"}) == {
        "mode": "retained", "days": None, "label": "Senza conservazione zero", "labels": {}}
    # One language is enough; languages Kira does not offer are left out, whatever they hold.
    assert read({"mode": "zero", "labels": {"en": "Zero data retention", "fr": "Zéro", "de": 3}}) == {
        "mode": "zero", "days": None, "label": "", "labels": {"en": "Zero data retention"}}
    # Exactly 80 characters is still a label.
    assert read({"mode": "zero", "label": "x" * 80})["label"] == "x" * 80


@pytest.mark.parametrize("value", [
    None, "zero", [], {}, {"mode": "forever", "label": "Per sempre"}, {"mode": "ZERO", "label": "Zero"},
    # Days only with a declared retention, and only a whole number of days from 1 to 3650.
    {**zero(), "days": 7}, {**undeclared(), "days": 30}, {**kept(), "days": 0}, {**kept(), "days": 3651},
    {**kept(), "days": -3}, {**kept(), "days": 30.0}, {**kept(), "days": "30"}, {**kept(), "days": True},
    # Words: strings of at most 80 characters, and at least one of them; Kira never makes up its own.
    {"mode": "zero"}, {"mode": "zero", "label": "", "labels": {}}, {"mode": "zero", "label": "   "},
    {**zero(), "label": 7}, {**zero(), "label": "x" * 81}, {**zero(), "labels": "Conservazione zero"},
    {**zero(), "labels": {"it": "Conservazione zero", "en": None}},
    {**zero(), "labels": {"it": "x" * 81, "en": "Zero data retention"}},
])
def test_a_field_that_breaks_the_contract_counts_as_missing(value: Any) -> None:
    assert kira_cloud._data_retention(value) is None


async def test_every_catalog_row_carries_its_retention_or_nothing(tmp_path: Path,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [{**MODELS["data"][0], "data_retention": zero()},
            {**MODELS["data"][1], "data_retention": kept(30)},
            {**MODELS["data"][1], "id": "open-model", "data_retention": undeclared()},
            {**MODELS["data"][1], "id": "broken-model", "data_retention": {**zero(), "days": 30}},
            {**MODELS["data"][1], "id": "older-model"}]
    backend = await connected_backend(tmp_path, lambda request: httpx.Response(404), monkeypatch,
                                      {"object": "list", "data": rows})
    try:
        found = {row["id"]: row for row in (await backend.discover())["models"]}
        assert found["kira-auto"]["data_retention"] == zero()
        assert found["small-model"]["data_retention"] == kept(30)
        assert found["open-model"]["data_retention"] == undeclared()
        assert "data_retention" not in found["broken-model"] and "data_retention" not in found["older-model"]
    finally:
        await backend.close()
        await backend.account.close()


# ----------------------------------------------------------------------------- the filter
def text(identity: str, family: str, retention: dict[str, Any] | None, *, price: float = 1.0) -> dict[str, Any]:
    row: dict[str, Any] = {"id": identity, "name": identity.title(), "family": family,
                           "capabilities": {"image_generation": False},
                           "pricing": {"input_per_1m": price, "output_per_1m": price * 4, "per_image": 0.0}}
    if retention is not None:
        row["data_retention"] = retention
    return row


def image(identity: str, family: str, retention: dict[str, Any] | None) -> dict[str, Any]:
    return {"id": identity, "name": identity.title(), "family": family, "data_retention": retention,
            "capabilities": {"image_generation": True}, "pricing": {"per_image": 0.04}}


ROWS = [
    text("auto", "Alfa", zero(), price=2.0),
    text("alfa-pro", "Alfa", zero(), price=4.0),
    text("alfa-old", "Alfa", kept(30), price=9.0),
    text("beta-sol", "Beta", kept(), price=1.5),
    text("beta-max", "Beta", zero(), price=3.0),
    text("gamma-pro", "Gamma", kept(55), price=2.5),
    text("delta-open", "Delta", undeclared(), price=0.4),
    image("alfa-picture", "Alfa", kept(30)),
    image("beta-picture", "Beta", zero()),
]


def ids(rows: list[dict[str, Any]]) -> list[str]:
    return [row["id"] for row in rows]


def test_zero_retention_is_counted_within_the_chosen_kind_and_filters_the_list() -> None:
    state = catalog.view(ROWS)
    assert (state["zero_count"], state["zero_only"]) == (4, False)
    assert catalog.view(ROWS, kind_filter="text")["zero_count"] == 3
    assert ids(catalog.organize(ROWS, zero_only=True)) == ["auto", "alfa-pro", "beta-max", "beta-picture"]
    on = catalog.view(ROWS, zero_only=True)
    assert on["zero_only"] is True and on["zero_count"] == 4
    # Makers are counted among the rows the filter leaves; a maker with none of them is not offered.
    assert on["groups"] == [{"id": "Alfa", "count": 2}, {"id": "Beta", "count": 2}]
    assert catalog.zero_retention(ROWS[0]) and not catalog.zero_retention(ROWS[6]) and not catalog.zero_retention({})
    assert catalog.retention(ROWS[2]) == kept(30) and catalog.retention({"data_retention": {"mode": "?"}}) == {}


def test_zero_retention_combines_with_kind_maker_words_and_order() -> None:
    assert ids(catalog.organize(ROWS, zero_only=True, kind_filter="text")) == ["auto", "alfa-pro", "beta-max"]
    assert ids(catalog.organize(ROWS, zero_only=True, kind_filter="image")) == ["beta-picture"]
    assert ids(catalog.organize(ROWS, zero_only=True, group_filter="Beta")) == ["beta-max", "beta-picture"]
    assert ids(catalog.organize(ROWS, zero_only=True, query="pro")) == ["alfa-pro"]
    assert ids(catalog.organize(ROWS, zero_only=True, kind_filter="text", sort="price_high")) == [
        "alfa-pro", "beta-max", "auto"]
    sections = catalog.sections(ROWS, zero_only=True, kind_filter="text")
    assert [(section["id"], ids(section["models"])) for section in sections] == [
        ("Alfa", ["auto", "alfa-pro"]), ("Beta", ["beta-max"])]


def test_the_model_in_use_stays_listed_when_zero_retention_hides_it() -> None:
    shown = catalog.organize(ROWS, zero_only=True, keep="gamma-pro")
    assert ids(shown) == ["gamma-pro", "auto", "alfa-pro", "beta-max", "beta-picture"]
    assert shown[0]["outside_filter"] is True and shown[0]["data_retention"] == kept(55)


def test_zero_retention_is_offered_only_when_the_list_has_both_kinds_of_model() -> None:
    all_zero = [text(f"z{index}", "Alfa", zero()) for index in range(10)]
    assert catalog.view(all_zero)["zero_count"] == 0
    assert catalog.view(all_zero, zero_only=True)["zero_only"] is False
    none_zero = [text(f"k{index}", "Alfa", kept(30)) for index in range(10)]
    assert catalog.view(none_zero, zero_only=True)["zero_count"] == 0
    # Another provider states no retention: the filter falls away instead of emptying the list.
    plain = [text(f"p{index}", "Alfa", None) for index in range(10)]
    state = catalog.view(plain, zero_only=True)
    assert (state["zero_only"], state["zero_count"]) == (False, 0)
    assert len(catalog.organize(plain, zero_only=True)) == 10
    # Pictures only, all of them zero: nothing to choose within that kind.
    rows = ROWS[:7] + [image("beta-picture", "Beta", zero())]
    assert catalog.view(rows, kind_filter="image", zero_only=True)["zero_only"] is False
    assert ids(catalog.organize(rows, kind_filter="image", zero_only=True)) == ["beta-picture"]


# ----------------------------------------------------------------------------- the controller
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kira.domain.paths import Paths  # noqa: E402
from kira.ui.controller import Workspace  # noqa: E402

CATALOGS = {"kira_cloud": {"available": True, "account": {"connected": True, "plan_active": True},
                           "models": [dict(row) for row in ROWS]},
            "ollama": {"available": True, "models": [{"id": f"local-{index}", "name": f"Local {index}",
                                                      "family": "Local" if index % 2 else "Other"}
                                                     for index in range(10)]}}


@pytest.fixture
def workspace(qapp, tmp_path, monkeypatch):
    view = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    view._catalogs = {key: {**value, "models": [dict(row) for row in value["models"]]}
                      for key, value in CATALOGS.items()}
    view._backend, view._model = "kira_cloud", "auto"
    monkeypatch.setattr(view.client, "request", lambda *args, **kwargs: True)
    yield view
    view.close()
    view.deleteLater()


def test_controller_turns_zero_retention_on_and_off_and_show_all_clears_it(workspace) -> None:
    signals: list[str] = []
    workspace.modelViewChanged.connect(lambda: signals.append("view"))
    assert workspace.modelView["zero_count"] == 4 and workspace.modelView["zero_only"] is False
    workspace.setModelZeroRetention(True)
    assert workspace.modelView["zero_only"] is True and signals == ["view"]
    assert ids(workspace.organizedModels) == ["auto", "alfa-pro", "beta-max", "beta-picture"]
    workspace.setModelZeroRetention(True)
    assert signals == ["view"]  # nothing changed, nothing announced
    # It combines with the kind, which keeps it on.
    workspace.setModelKind("text")
    assert workspace.modelView["zero_only"] is True and ids(workspace.organizedModels) == ["auto", "alfa-pro", "beta-max"]
    workspace.resetModelView()
    assert (workspace.modelView["zero_only"], workspace.modelView["kind"]) == (False, "all")
    assert len(workspace.organizedModels) == len(ROWS)
    # «Mostra tutti» with only this filter on also clears it.
    workspace.setModelZeroRetention(True)
    workspace.resetModelView()
    assert workspace.modelView["zero_only"] is False
    # The page of another provider's models reads through the same state.
    workspace.setModelZeroRetention(True)
    assert workspace.modelViewFor(CATALOGS["kira_cloud"]["models"])["zero_only"] is True
    assert ids(workspace.modelSections(CATALOGS["kira_cloud"]["models"])[0]["models"]) == ["auto", "alfa-pro"]


def test_another_provider_without_the_field_drops_the_filter_and_shows_no_label(workspace) -> None:
    workspace.setModelZeroRetention(True)
    assert workspace.selectedModelRetention == zero()
    workspace._backend, workspace._model = "ollama", "local-3"
    workspace.changed.emit()
    state = workspace.modelView
    assert (state["zero_only"], state["zero_count"]) == (False, 0) and len(workspace.organizedModels) == 10
    assert workspace.selectedModelRetention == {}
    # Back on Kira Cloud the filter is still the one chosen, as the kind and maker filters are.
    workspace._backend, workspace._model = "kira_cloud", "gamma-pro"
    workspace.changed.emit()
    assert workspace.modelView["zero_only"] is True and workspace.organizedModels[0]["id"] == "gamma-pro"
    assert workspace.selectedModelRetention == kept(55)
    workspace._model = "unknown"
    assert workspace.selectedModelRetention == {}

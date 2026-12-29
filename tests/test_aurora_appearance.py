"""Appearance updates on private profiles, with no live provider calls."""

import json
from copy import deepcopy

from PySide6.QtQml import QQmlEngine

import test_ui_settings_pane as settings_tests
from kira.ui.appearance import palette
from kira.ui.preferences import APPEARANCE_DEFAULTS, read_preferences, valid_appearance

settings_ui = settings_tests.settings_ui


def legacy_theme():
    settings = deepcopy(APPEARANCE_DEFAULTS)
    del settings["ambient_light"], settings["live_avatar"]
    settings["motion"] = "on"
    for section in ("shared", "dark", "light"):
        settings[section]["theme"] = "kira"
    return settings


def test_saved_kira_theme_retains_its_colors_and_options(tmp_path):
    profile = legacy_theme()
    (tmp_path / "ui.json").write_text(json.dumps({"appearance": profile, "density": "compact"}))
    prefs = read_preferences(tmp_path)
    assert prefs["density"] == "compact"
    settings = prefs["appearance"]
    assert valid_appearance(settings) and settings["motion"] == "on"
    assert settings["live_avatar"] and settings["ambient_light"]
    style = settings["shared"]
    dark = palette(style, True, 45)
    assert (dark["background"], dark["text"], dark["accent"]) == ("#15181b", "#e9ecef", "#e0a06a")
    assert palette(style, False, 45)["background"] == "#f6f5f2"
    assert not valid_appearance({**settings, "ambient_light": "false"})


def test_aurora_previews_density_and_effects_persist(settings_ui, qtbot):
    workspace, window, requests = settings_ui
    window.resize(880, 620)
    qtbot.wait(30)
    view = QQmlEngine.contextForObject(window).contextProperty("appearance")
    assert view.style["theme"] == "aurora"
    assert view.colors["sidebar"] == "#0d101a"
    settings_tests.click(window, "appearanceLightCard")
    assert view.colors == view.modePreviews["light"] and not view.dark
    settings_tests.choose(window, "appearanceDensityChoice", 1)
    settings_tests.click(window, "liveAvatarChoice")
    settings_tests.click(window, "ambientLightChoice")
    settings_tests.choose(window, "reduceMotionChoice", 1)
    saved = read_preferences(workspace.paths.config)
    assert saved["density"] == "compact" and view.reduceMotion
    assert saved["appearance"]["mode"] == "light"
    assert not saved["appearance"]["ambient_light"] and not saved["appearance"]["live_avatar"]
    assert view.importTheme(json.dumps({
        "format": "kira-desktop-appearance", "version": 1, "appearance": legacy_theme(),
    }))
    assert view.style["theme"] == "kira" and view.reduceMotion
    assert not requests

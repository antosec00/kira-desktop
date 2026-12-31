"""Small private GUI preferences; project data are always owned by the service."""

import json
import os
import re
import stat
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any

from kira.domain.providers import PROVIDERS
from kira.ui.language_catalog import supported_language

STYLE_DEFAULTS: dict[str, str] = {
    "theme": "aurora", "accent": "", "background": "", "foreground": "",
    "ui_family": "system" if sys.platform == "darwin" else "Noto Sans",
    "content_family": "interface", "code_family": "monospace",
    "ui_style": "normal", "content_style": "normal", "code_style": "normal",
}
APPEARANCE_DEFAULTS: dict[str, Any] = {
    "mode": "dark", "separate": False,
    "ui_size": 13, "content_size": 14, "code_size": 12,
    "live_avatar": True, "ambient_light": True,
    "motion": "legacy", "sidebar_translucent": False, "contrast": 45,
    "smart_punctuation": False, "full_width": False,
    "diff_indicators": "color", "pointer_cursors": True,
    "shared": deepcopy(STYLE_DEFAULTS), "light": deepcopy(STYLE_DEFAULTS),
    "dark": deepcopy(STYLE_DEFAULTS),
}


def valid_font_family(value: object) -> bool:
    """Keep font names safe for both QFont and quoted generated CSS."""
    return (isinstance(value, str) and 1 <= len(value) <= 128 and value == value.strip()
            and all(char.isalnum() or char in " _-." for char in value))


def valid_style_value(key: str, value: object) -> bool:
    if not isinstance(value, str):
        return False
    if key == "theme":
        return value in {"kira", "neutral", "warm", "aurora"}
    if key in {"accent", "background", "foreground"}:
        return value == "" or re.fullmatch(r"#[0-9a-fA-F]{6}", value) is not None
    if key in {"ui_family", "content_family", "code_family"}:
        return valid_font_family(value)
    if key in {"ui_style", "content_style", "code_style"}:
        return value in {"normal", "medium", "semibold", "bold", "italic"}
    return False


def valid_appearance_option(key: str, value: object) -> bool:
    if key in {"live_avatar", "ambient_light", "separate", "sidebar_translucent", "smart_punctuation", "full_width", "pointer_cursors"}:
        return type(value) is bool
    ranges = {"ui_size": (12, 18), "content_size": (12, 20), "code_size": (10, 20), "contrast": (0, 100)}
    if key in ranges:
        low, high = ranges[key]
        return type(value) is int and low <= value <= high
    enums = {"mode": {"light", "dark", "system"}, "motion": {"legacy", "system", "on", "off"},
             "diff_indicators": {"color", "signs"}}
    return isinstance(value, str) and value in enums.get(key, set())


def upgrade_appearance(value: Any) -> Any:
    """Upgrade only the complete pre-Aurora shape, retaining every saved style."""
    additions = {"live_avatar", "ambient_light"}
    if isinstance(value, dict) and value.keys() == APPEARANCE_DEFAULTS.keys() - additions:
        return {**value, **{key: APPEARANCE_DEFAULTS[key] for key in additions}}
    return value


def valid_appearance(value: object) -> bool:
    if not isinstance(value, dict) or value.keys() != APPEARANCE_DEFAULTS.keys():
        return False
    for key, setting in value.items():
        if key in {"shared", "light", "dark"}:
            if (not isinstance(setting, dict) or setting.keys() != STYLE_DEFAULTS.keys()
                    or not all(valid_style_value(name, field) for name, field in setting.items())):
                return False
        elif not valid_appearance_option(key, setting):
            return False
    return True

#: Every provider, in the interface's order. Which ones are on is a service setting
#: (``<provider>_enabled``), never an interface preference.
KNOWN_BACKENDS: tuple[str, ...] = PROVIDERS

DEFAULTS = {
    "language": "it",
    "onboarding_complete": False,
    "chatgpt_plan_welcome_seen": False,
    "density": "comfortable",
    "model_controls_visible": False,
    "resume_hint_visible": True,
    "sidebar_mode": "full",
    "tool_labels": False,
    "show_reasoning_summaries": True,
    "details_visible": False,
    "chat_font_size": 14,
    "reduce_motion": False,
    # What the X does where there is an icon next to the clock: hide the window
    # ("tray") or quit Kira ("quit"). Asked once, the first time the window closes.
    "close_action": "tray",
    "close_question_seen": False,
    # Notices while the window is closed: an answer is ready, Kira waits for you.
    "tray_notifications": True,
    "file_opener": "system",
    "model_sort": "recommended",
    "default_permission": "read_only",
    "check_updates": True,
    "update_channel": "stable",
    "prefetch_updates": False,
    "install_on_exit": False,
    "delta_updates": False,
    "update_history": False,
    "last_exit_install": "",
    "anonymous_telemetry": True,
    "openai_api_eur_per_usd": 0.0,
    "skipped_update_version": "",
    "skipped_beta_version": "",
    # Kira Cloud's quota: the month whose 80% notice was closed (its renewal time), and until
    # when the user chose to wait for Kira Eco to start again.
    "quota_warning_dismissed": "",
    "quota_eco_wait": "",
    "selected_sessions": {},
    # Kira 0.41 and earlier kept the Hub's off providers here. The service reads it once,
    # when it upgrades a profile; the interface keeps the value but no longer uses it.
    "disabled_backends": [],
    "appearance": deepcopy(APPEARANCE_DEFAULTS),
    # Set once the bounded reading column became the default (see read_preferences).
    "reading_column": True,
}


def valid_preference(key: str, value: object) -> bool:
    """Accept typed presentation values; bool is never a numeric font size."""
    if key in {"onboarding_complete", "chatgpt_plan_welcome_seen", "model_controls_visible", "resume_hint_visible", "details_visible", "reduce_motion", "show_reasoning_summaries", "tool_labels", "check_updates", "prefetch_updates", "install_on_exit", "delta_updates", "update_history", "anonymous_telemetry", "reading_column", "close_question_seen", "tray_notifications"}:
        return type(value) is bool
    if key in {"skipped_update_version", "skipped_beta_version", "last_exit_install"}:
        return isinstance(value, str) and (value == "" or re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", value) is not None)
    if key in {"quota_warning_dismissed", "quota_eco_wait"}:
        return isinstance(value, str) and len(value) <= 40
    if key == "openai_api_eur_per_usd":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 100
    if key == "language":
        return supported_language(value)
    if key == "appearance":
        return valid_appearance(value)
    if key == "selected_sessions":
        return (isinstance(value, dict) and len(value) <= 32
                and all(isinstance(k, str) and isinstance(v, str)
                        and 1 <= len(k) <= 64 and 1 <= len(v) <= 64
                        for k, v in value.items()))
    if key == "disabled_backends":
        return (
            isinstance(value, list)
            and len(value) <= len(KNOWN_BACKENDS)
            and len(set(value)) == len(value)
            and all(isinstance(item, str) and item in KNOWN_BACKENDS for item in value)
        )
    if key == "chat_font_size":
        return type(value) is int and 12 <= value <= 20
    enums = {
        "update_channel": {"stable", "beta"},
        "density": {"comfortable", "compact"},
        "sidebar_mode": {"full", "rail", "hidden"},
        "close_action": {"tray", "quit"},
        "file_opener": {"system", "vscode", "kira"},
        "model_sort": {"recommended", "price_low", "price_high", "capability"},
        "default_permission": {"read_only", "project_write", "trusted_host", "full_access"},
    }
    return isinstance(value, str) and value in enums.get(key, set())


def read_preferences(directory: Path) -> dict[str, object]:
    path = directory / "ui.json"
    try:
        if path.is_symlink() or path.stat().st_size > 16384:
            return deepcopy(DEFAULTS)
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            return deepcopy(DEFAULTS)
        if "appearance" in value:
            value["appearance"] = upgrade_appearance(value["appearance"])
        preferences = {key: value[key] if key in value and valid_preference(key, value[key]) else deepcopy(default)
                       for key, default in DEFAULTS.items()}
        if value.get("reading_column") is not True:
            # Full width used to be the default, so a saved value was almost always
            # inherited: move once to the reading column. The option stays available
            # and the next save records the marker with the user's later choice.
            appearance = preferences["appearance"]
            if isinstance(appearance, dict):
                appearance["full_width"] = False
            preferences["reading_column"] = True
        return preferences
    except (OSError, ValueError, AttributeError):
        return deepcopy(DEFAULTS)


def write_preferences(directory: Path, value: dict[str, object]) -> None:
    """Atomic private write; diagnostics are English keys the interface explains."""
    if directory.is_symlink():
        raise ValueError("Preferences directory must not be a symlink")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if directory.stat().st_uid != os.getuid():
        raise PermissionError("Preferences directory must belong to this user")
    directory.chmod(0o700)
    descriptor, temporary = tempfile.mkstemp(prefix=".ui-", dir=directory)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(value, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, stat.S_IRUSR | stat.S_IWUSR)
        os.replace(temporary, directory / "ui.json")
    finally:
        Path(temporary).unlink(missing_ok=True)

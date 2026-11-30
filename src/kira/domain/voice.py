"""Kira Cloud voice models: what the catalog declares, what a message costs, what is sent.

A voice model reads the text of a message aloud. The app does not know voice models by
name: each catalog row declares the controls it offers (voice, language, speed, style
instructions, expression tags, a two-voice dialogue) and how it is priced. This module
reads that declaration defensively, estimates the cost of a text before it is sent and
builds the request body. It has no I/O and is shared by the service and the interface.
"""

from __future__ import annotations

import math
import re
from typing import Any

Json = dict[str, Any]

#: Bounds that keep a hostile or broken catalog from growing the interface without limit.
MAX_VOICES = 600
MAX_LANGUAGES = 200
MAX_TAGS = 150
MAX_TAG_TEXT = 120
DEFAULT_MAX_INPUT_CHARS = 4000
HARD_MAX_INPUT_CHARS = 100_000
DEFAULT_INSTRUCTIONS_CHARS = 500
DEFAULT_CHARS_PER_SECOND = 15.0
#: Above this estimate (EUR or USD, the account's currency) the interface asks before sending.
CONFIRM_ABOVE = 0.10
PRICING_BASES = frozenset({"characters", "bytes", "characters_han2", "audio_duration", "seconds"})
TAG_CATEGORIES = ("emotion", "delivery", "sound", "pause", "other")
GENDERS = frozenset({"female", "male", "neutral"})
OPTION_KEYS = frozenset({"model", "voice", "voice_b", "language", "speed", "instructions", "dialogue"})
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:@+-]{0,99}")
_LANGUAGE = re.compile(r"(?:auto|multi|[a-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,2})")
_HAN = re.compile(r"[㐀-䶿一-鿿豈-﫿\U00020000-\U0002ebef]")
#: "A: text", "B (calm): text" — one turn of a two-voice dialogue.
_TURN = re.compile(r"^\s*([ABab])\s*(?:\(([^()\n]{0,300})\))?\s*:\s?(.*)$")


def _text(value: Any, limit: int) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _positive_int(value: Any, default: int, maximum: int) -> int:
    return value if type(value) is int and 0 < value <= maximum else default


def _labels(value: Any, limit: int = 60) -> dict[str, str]:
    if isinstance(value, str):
        text = _text(value, limit)
        return {"it": text, "en": text} if text else {}
    if not isinstance(value, dict):
        return {}
    return {key: _text(text, limit) for key, text in value.items()
            if key in {"it", "en"} and _text(text, limit)}


def _voices(audio: Json) -> list[Json]:
    voices: list[Json] = []
    seen: set[str] = set()
    raw = audio.get("voices")
    for item in raw[:MAX_VOICES] if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        identity = item.get("id")
        if not isinstance(identity, str) or not _IDENTIFIER.fullmatch(identity) or identity in seen:
            continue
        seen.add(identity)
        lang = item.get("lang")
        gender = item.get("gender")
        voices.append({
            "id": identity,
            "name": _text(item.get("name"), 60) or identity,
            "lang": lang if isinstance(lang, str) and _LANGUAGE.fullmatch(lang) else "multi",
            "gender": gender if gender in GENDERS else "",
            # A short character the maker publishes ("Firm", "Warm"), in their words.
            "traits": _labels(item.get("traits"), 40),
        })
    return voices


def _range(value: Any) -> Json | None:
    if not isinstance(value, dict):
        return None
    low, high = _number(value.get("min")), _number(value.get("max"))
    if low is None or high is None or not 0.1 <= low < high <= 5:
        return None
    return {"min": round(low, 3), "max": round(high, 3)}


def _tags(value: Any) -> Json | None:
    if not isinstance(value, dict):
        return None
    items: list[Json] = []
    raw = value.get("items")
    for item in raw[:MAX_TAGS] if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        insert = item.get("insert")
        opening, closing = item.get("open"), item.get("close")
        entry: Json
        if isinstance(insert, str) and 0 < len(insert) <= MAX_TAG_TEXT and "\n" not in insert:
            entry = {"insert": insert}
        elif (isinstance(opening, str) and isinstance(closing, str) and 0 < len(opening) <= MAX_TAG_TEXT
              and 0 < len(closing) <= MAX_TAG_TEXT and "\n" not in opening + closing):
            entry = {"open": opening, "close": closing}
        else:
            continue
        category = item.get("group", item.get("category"))
        labels = _labels(item.get("label") or item.get("labels"))
        entry["category"] = category if category in TAG_CATEGORIES else "other"
        entry["labels"] = labels or {"it": entry.get("insert") or entry["open"],
                                     "en": entry.get("insert") or entry["open"]}
        items.append(entry)
    # Free directions the model also accepts, written between these marks (for example "[" and "]").
    free_text = value.get("free_text")
    free: Json | None = None
    if (isinstance(free_text, dict) and isinstance(free_text.get("open"), str) and isinstance(free_text.get("close"), str)
            and 0 < len(free_text["open"]) <= 8 and 0 < len(free_text["close"]) <= 8):
        free = {"open": free_text["open"], "close": free_text["close"]}
    elif value.get("free") is True or free_text is True:
        free = {"open": "[", "close": "]"}
    if not items and free is None:
        return None
    return {"items": items, "free": free, "note": _labels(value.get("note"), 200)}


def audio_spec(row: Any) -> Json | None:
    """The voice controls and pricing basis of one catalog row, or None if it is not a voice model."""
    if not isinstance(row, dict):
        return None
    capabilities = row.get("capabilities")
    audio = row.get("audio")
    declared = (row.get("kind") == "audio"
                or (isinstance(capabilities, dict) and capabilities.get("audio_output") is True))
    if not declared or not isinstance(audio, dict):
        return None
    controls: Json = audio["controls"] if isinstance(audio.get("controls"), dict) else {}
    voices = _voices(audio)
    identities = {voice["id"] for voice in voices}
    defaults_raw = audio.get("default_voice")
    defaults = {key: value for key, value in defaults_raw.items()
                if isinstance(key, str) and len(key) <= 12 and value in identities} \
        if isinstance(defaults_raw, dict) else {}
    show_voice = bool(voices) and controls.get("voice", True) is not False
    raw_languages = controls.get("language", controls.get("languages"))
    if isinstance(raw_languages, dict):
        raw_languages = raw_languages.get("options")
    languages = []
    for code in raw_languages[:MAX_LANGUAGES] if isinstance(raw_languages, list) else []:
        if isinstance(code, str) and _LANGUAGE.fullmatch(code) and code not in languages:
            languages.append(code)
    speed = _range(controls["speed"]) if "speed" in controls else _range(audio.get("speed"))
    raw_instructions = controls.get("instructions", audio.get("instructions"))
    if isinstance(raw_instructions, dict):
        instructions = _positive_int(raw_instructions.get("max_chars"), DEFAULT_INSTRUCTIONS_CHARS, 2000)
    else:
        instructions = DEFAULT_INSTRUCTIONS_CHARS if raw_instructions is True else 0
    raw_dialogue = controls.get("dialogue")
    dialogue: Json | None = None
    if isinstance(raw_dialogue, dict) and len(voices) >= 2:
        dialogue = {"max_voices": _positive_int(raw_dialogue.get("max_voices"), 2, 4),
                    "max_turns": _positive_int(raw_dialogue.get("max_turns"), 50, 500),
                    "max_turn_instructions": _positive_int(raw_dialogue.get("max_turn_instructions"), 200, 2000)}
    basis = audio.get("pricing_basis")
    formats = [name for name in ("wav", "mp3") if name in (audio.get("formats") or ["wav"])]
    max_seconds = audio.get("max_seconds")
    chars_per_second = _number(audio.get("chars_per_second"))
    return {
        "voices": voices,
        "default_voice": defaults,
        "show_voice": show_voice,
        "languages": languages,
        "speed": speed,
        "instructions": instructions,
        "dialogue": dialogue,
        "tags": _tags(controls.get("tags")),
        "formats": formats or ["wav"],
        "max_input_chars": _positive_int(audio.get("max_input_chars"), DEFAULT_MAX_INPUT_CHARS, HARD_MAX_INPUT_CHARS),
        "max_seconds": max_seconds if type(max_seconds) is int and 0 < max_seconds <= 3600 else 0,
        "pricing_basis": basis if basis in PRICING_BASES else "characters",
        "chars_per_second": chars_per_second if chars_per_second and 1 <= chars_per_second <= 100
        else DEFAULT_CHARS_PER_SECOND,
        "free_lane": audio.get("free_lane") is True or isinstance(row.get("free_variant"), str),
        # The text describes the sound to make instead of being read (reserved for future models).
        "prompt_mode": controls.get("prompt_mode") is True,
    }


def audio_prices(row: Any, currency: str) -> Json:
    """Per-1,000-character, per-minute and per-second prices of a voice row, in one currency."""
    pricing = row.get("pricing") if isinstance(row, dict) else None
    prices = pricing.get(currency) if isinstance(pricing, dict) else None
    prices = prices if isinstance(prices, dict) else {}
    result: Json = {}
    for key in ("per_kchar", "per_minute_est", "per_second", "max_per_request"):
        value = _number(prices.get(key))
        result[key] = value if value is not None and 0 <= value < 1e6 else 0.0
    return result


def billed_units(basis: str, text: str) -> int:
    """What the service counts for `text`: characters, UTF-8 bytes, or characters with Han counted twice."""
    if basis == "bytes":
        return len(text.encode("utf-8"))
    if basis == "characters_han2":
        return len(text) + len(_HAN.findall(text))
    return len(text)


def dialogue_turns(text: str, max_turns: int = 50) -> list[Json]:
    """Split a dialogue written as lines "A: …" and "B (tone): …" into turns.

    Lines without a speaker continue the previous turn; text before the first speaker
    belongs to A. Empty turns are dropped.
    """
    turns: list[Json] = []
    for line in text.splitlines():
        match = _TURN.match(line)
        if match:
            turns.append({"speaker": match.group(1).upper(), "instructions": (match.group(2) or "").strip(),
                          "text": match.group(3).strip()})
        elif line.strip():
            if not turns:
                turns.append({"speaker": "A", "instructions": "", "text": line.strip()})
            else:
                turns[-1]["text"] = (turns[-1]["text"] + "\n" + line.strip()).strip()
    return [turn for turn in turns if turn["text"]][: max(1, max_turns) + 1]


def options_for(model: str, saved: Any) -> Json:
    """The chat's saved voice choices, if they were made for this model; otherwise none."""
    if not isinstance(saved, dict) or saved.get("model") != model:
        return {}
    return {key: value for key, value in saved.items() if key in OPTION_KEYS and key != "model"}


def _voice_for(spec: Json, chosen: Any, lang: str) -> str:
    identities = [voice["id"] for voice in spec["voices"]]
    if isinstance(chosen, str) and chosen in identities:
        return chosen
    default = spec["default_voice"].get(lang) or spec["default_voice"].get("it") or spec["default_voice"].get("en")
    return default or (identities[0] if identities else "")


def plan(spec: Json, text: str, options: Json | None = None, *, lang: str = "it",
         prices: Json | None = None) -> Json:
    """What sending `text` would do: the request body, the counts, the estimate and any problem.

    `problem` is a stable code (`empty`, `too_long`, `dialogue_turns`, `dialogue_voices`,
    `instructions_too_long`) with the numbers needed to explain it; the body is None then.
    """
    options = options or {}
    prices = prices or {}
    text = text.replace("\x00", "")
    lang = lang if lang in {"it", "en"} else "it"
    limit = spec["max_input_chars"]
    result: Json = {"body": None, "problem": "", "chars": 0, "limit": limit, "units": 0,
                    "estimate": 0.0, "approximate": spec["pricing_basis"] == "audio_duration",
                    "upper_bound": spec["pricing_basis"] == "seconds", "seconds": 0.0,
                    "confirm": False, "dialogue": False, "turns": 0}
    body: Json = {"response_format": "wav", "lang": lang}
    instructions_limit = spec["instructions"]
    instructions = options.get("instructions") if instructions_limit else ""
    instructions = instructions.strip() if isinstance(instructions, str) else ""
    paid_text = ""
    dialogue = spec["dialogue"] if options.get("dialogue") is True else None
    if dialogue:
        result["dialogue"] = True
        turns = dialogue_turns(text, dialogue["max_turns"])
        voice_a = _voice_for(spec, options.get("voice"), lang)
        voice_b = options.get("voice_b")
        voice_b = voice_b if isinstance(voice_b, str) and voice_b in {v["id"] for v in spec["voices"]} \
            and voice_b != voice_a else next((v["id"] for v in spec["voices"] if v["id"] != voice_a), "")
        result["turns"] = len(turns)
        spoken = "".join(turn["text"] for turn in turns)
        result["chars"] = len(spoken)
        if not turns:
            result["problem"] = "empty"
            return result
        if len(turns) > dialogue["max_turns"]:
            result.update(problem="dialogue_turns", limit=dialogue["max_turns"])
            return result
        if not voice_a or not voice_b:
            result["problem"] = "dialogue_voices"
            return result
        items: list[Json] = []
        for turn in turns:
            entry: Json = {"text": turn["text"], "voice": voice_a if turn["speaker"] == "A" else voice_b}
            note = turn["instructions"][:dialogue["max_turn_instructions"]] if instructions_limit else ""
            if note:
                entry["instructions"] = note
                paid_text += note
            items.append(entry)
            paid_text += turn["text"]
        body["input"] = items
    else:
        result["chars"] = len(text)
        if not text.strip():
            result["problem"] = "empty"
            return result
        body["input"] = text
        paid_text = text
        if spec["show_voice"]:
            body["voice"] = _voice_for(spec, options.get("voice"), lang)
    if result["chars"] > limit:
        result["problem"] = "too_long"
        return result
    if instructions:
        if len(instructions) > instructions_limit:
            result.update(problem="instructions_too_long", limit=instructions_limit)
            return result
        body["instructions"] = instructions
        paid_text += instructions
    speed = _number(options.get("speed"))
    if spec["speed"] and speed is not None and abs(speed - 1.0) > 1e-6:
        body["speed"] = round(min(spec["speed"]["max"], max(spec["speed"]["min"], speed)), 2)
    language = options.get("language")
    if spec["languages"] and isinstance(language, str) and language in spec["languages"] and language != "auto":
        body["options"] = {"language": language}
    units = billed_units(spec["pricing_basis"], paid_text)
    speed_factor = float(body.get("speed", 1.0))
    seconds = result["chars"] / spec["chars_per_second"] / max(0.25, speed_factor)
    if spec["pricing_basis"] == "seconds":
        bound = spec["max_seconds"] or 120
        estimate = float(prices.get("max_per_request") or 0.0) or bound * float(prices.get("per_second") or 0.0)
        seconds = min(seconds, float(bound))
    else:
        estimate = units / 1000 * float(prices.get("per_kchar") or 0.0)
    result.update(body=body, units=units, estimate=round(estimate, 6), seconds=round(seconds, 1),
                  confirm=estimate > CONFIRM_ABOVE)
    return result


def validate_options(value: Any) -> Json:
    """The voice choices a chat may store; raises ValueError for anything else."""
    if not isinstance(value, dict) or not set(value) <= OPTION_KEYS:
        raise ValueError("voice settings must be an object with known keys")
    cleaned: Json = {}
    for key in ("model", "voice", "voice_b", "language"):
        if key in value:
            item = value[key]
            if not isinstance(item, str) or len(item) > 200 or "\n" in item:
                raise ValueError(f"voice.{key} must be a short string")
            cleaned[key] = item
    if "instructions" in value:
        item = value["instructions"]
        if not isinstance(item, str) or len(item) > 2000:
            raise ValueError("voice.instructions must be at most 2000 characters")
        cleaned["instructions"] = item
    if "speed" in value:
        speed = _number(value["speed"])
        if speed is None or not 0.1 <= speed <= 5:
            raise ValueError("voice.speed must be between 0.1 and 5")
        cleaned["speed"] = speed
    if "dialogue" in value:
        if not isinstance(value["dialogue"], bool):
            raise ValueError("voice.dialogue must be a boolean")
        cleaned["dialogue"] = value["dialogue"]
    return cleaned


def spoken_note(audio: Json) -> str:
    """A short history record of an answer that was audio, for models that read the chat later."""
    seconds = audio.get("seconds")
    length = f"{float(seconds):.1f} s of " if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) else ""
    who = str(audio.get("model_name") or audio.get("model") or "a voice model")[:120]
    voice = f", voice {str(audio['voice'])[:80]}" if audio.get("voice") else ""
    return (f"[Kira read the user's text aloud with the voice model {who}{voice}: {length}synthetic speech, "
            f"saved as {str(audio.get('name') or 'an audio file')[:120]}. No written answer was produced.]")

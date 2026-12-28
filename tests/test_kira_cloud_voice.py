"""Kira Cloud voice models: catalog, cost estimate, speech request, saved audio and its playback.

The service is a stand-in that follows the published contract (`POST /v1/audio/speech`,
binary answer with `X-Kira-*` headers, JSON errors with a stable `code`).
"""

from __future__ import annotations

import io
import json
import math
import struct
import tempfile
import wave
from pathlib import Path
from typing import Any

import httpx
import pytest

from kira.backends import kira_cloud
from kira.backends.kira_cloud import KiraCloudAccount, KiraCloudBackend
from kira.domain import voice
from kira.domain.audio_files import audio_type, wav_seconds, wav_tail
from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.service.generated_audio import FOLDER
from kira.service.server import Service
from kira.ui import model_catalog

TOKEN = "kira_usr_" + "cd34" * 9
GATEWAY = "https://cloud.kiradesktop.com/v1"
CONFIG = {"ok": True, "gateway": {"base_url": GATEWAY}, "user": {"email": "mario@example.com"},
          "plan": {"tier": "kira_start", "label": "Kira Start", "active": True}, "limits": {},
          "balance": {"currency": "EUR", "total_remaining": 8.5}}


def pricing(per_kchar: float, per_minute: float, per_second: float = 0.0) -> dict:
    eur = {"per_kchar": per_kchar, "per_minute_est": per_minute}
    if per_second:
        eur["per_second"] = per_second
    return {"eur": eur, "usd": {key: round(value * 1.08, 6) for key, value in eur.items()}}


VOICE_MODELS: list[dict[str, Any]] = [
    {"id": "gemini-3.8-flash-tts", "name": "Gemini 3.8 Flash TTS", "kind": "audio", "family": "Google",
     "description": "Voce naturale.", "descriptions": {"it": "Voce naturale.", "en": "Natural voice."},
     "capabilities": {"tools": False, "audio_output": True},
     "audio": {"pricing_notice": "Dal 1° gennaio 2027 il prezzo raddoppia.",
               "pricing_notices": {"it": "Dal 1° gennaio 2027 il prezzo raddoppia.",
                                   "en": "From 1 January 2027 the price doubles."},
               "voices": [{"id": "kore", "name": "Kore", "lang": "multi", "gender": "female"},
                          {"id": "puck", "name": "Puck", "lang": "multi", "gender": "male"}],
               "default_voice": {"it": "kore", "en": "puck"}, "formats": ["wav"], "max_input_chars": 3000,
               "pricing_basis": "audio_duration", "chars_per_second": 15,
               "controls": {"voice": True, "instructions": {"max_chars": 500},
                            "dialogue": {"max_voices": 2, "max_turns": 50, "max_turn_instructions": 200},
                            "tags": {"items": [{"group": "sound", "insert": "<laugh>",
                                                "label": {"it": "Risata", "en": "Laugh"}},
                                               {"category": "pause", "insert": "<short pause>",
                                                "labels": {"it": "Pausa breve", "en": "Short pause"}}]}}},
     "pricing": pricing(0.018, 0.016)},
    {"id": "grok-voice-tts-1.0", "name": "Grok Voice TTS 1.0", "kind": "audio", "family": "xAI",
     "capabilities": {"audio_output": True},
     "audio": {"voices": [{"id": "eve", "name": "Eve", "lang": "multi"}, {"id": "ara", "name": "Ara", "lang": "multi"}],
               "default_voice": {"it": "eve", "en": "eve"}, "formats": ["wav", "mp3"], "max_input_chars": 4000,
               "pricing_basis": "characters",
               "controls": {"language": {"options": ["auto", "it", "en"]}, "speed": {"min": 0.7, "max": 1.5},
                            "tags": {"items": [{"category": "delivery", "open": "<whisper>", "close": "</whisper>",
                                                "labels": {"it": "Sussurro", "en": "Whisper"}},
                                               {"category": "sound", "insert": "[laugh]"}]}}},
     "pricing": pricing(0.018, 0.016)},
    {"id": "fish-audio-s2.1-pro", "name": "Fish Audio S2.1 Pro", "kind": "audio",
     "capabilities": {"audio_output": True}, "premium": False,
     "audio": {"voices": [], "formats": ["wav"], "max_input_chars": 4000, "pricing_basis": "bytes",
               "free_lane": True, "controls": {"voice": False, "instructions": True, "speed": {"min": 0.5, "max": 2},
                                               "tags": {"items": [], "free_text": {"open": "[", "close": "]"}}}},
     "pricing": pricing(0.018, 0.017)},
    {"id": "seed-audio-1.0", "name": "Seed Audio 1.0", "kind": "audio", "premium": True,
     "capabilities": {"audio_output": True},
     "audio": {"voices": [], "max_input_chars": 3000, "max_seconds": 120, "pricing_basis": "seconds",
               "controls": {"voice": False}},
     "pricing": pricing(0.0, 0.18, 0.003)},
]
TEXT_MODEL = {"id": "kira-auto", "name": "Kira Auto", "context_length": 200_000,
              "capabilities": {"tools": True}, "pricing": {"usd": {"input_per_mtok": 1, "output_per_mtok": 5}}}


def wav_bytes(seconds: float = 0.5, rate: int = 24_000, marked: bool = True) -> bytes:
    frames = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * n / rate)))
                      for n in range(int(seconds * rate)))
    output = io.BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(frames)
    data = output.getvalue()
    if not marked:
        return data
    # The service adds a LIST/INFO chunk with the "AI-generated" marking.
    comment = b"Voce sintetica generata con intelligenza artificiale (Kira Desktop).\x00"
    info = b"INFO" + b"ICMT" + struct.pack("<I", len(comment)) + comment
    chunk = b"LIST" + struct.pack("<I", len(info)) + info
    return data[:4] + struct.pack("<I", len(data) - 8 + len(chunk)) + data[8:] + chunk


class StandIn:
    """The Kira portal and gateway, as the published contract describes them."""

    def __init__(self) -> None:
        self.speech: list[dict] = []
        self.headers: list[httpx.Headers] = []
        self.catalog_headers: list[httpx.Headers] = []
        self.replies: list[httpx.Response] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "kiradesktop.com":
            return httpx.Response(200, json=CONFIG)
        if request.url.path == "/v1/models":
            self.catalog_headers.append(request.headers)
            features = request.headers.get("X-Kira-Features", "")
            rows = [TEXT_MODEL, *(VOICE_MODELS if "audio-output" in features else [])]
            return httpx.Response(200, json={"object": "list", "data": rows})
        assert request.url.path == "/v1/audio/speech"
        self.headers.append(request.headers)
        body = json.loads(request.content)
        self.speech.append(body)
        if self.replies:
            return self.replies.pop(0)
        text = body["input"] if isinstance(body["input"], str) else "".join(t["text"] for t in body["input"])
        return httpx.Response(200, content=wav_bytes(0.4), headers={
            "content-type": "audio/wav", "X-Request-Id": "kira-1", "X-Kira-Model": body["model"],
            "X-Kira-Voice": body.get("voice", "kore"), "X-Kira-Input-Chars": str(len(text)),
            "X-Kira-Audio-Seconds": "0.400", "X-Kira-Cost-EUR": "0.0012", "X-Kira-Cost-USD": "0.0013",
            "X-Kira-AI-Generated": "1"})


def error(status: int, code: str, message: str = "Messaggio del servizio.") -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": message, "request_id": "kira-9"}})


# ---------------------------------------------------------------------------------- catalog and estimate

def spec(model_id: str) -> dict:
    row = next(row for row in VOICE_MODELS if row["id"] == model_id)
    parsed = voice.audio_spec(row)
    assert parsed is not None
    return parsed


def test_catalog_declares_the_controls_and_the_app_shows_only_those() -> None:
    gemini, grok, fish = spec("gemini-3.8-flash-tts"), spec("grok-voice-tts-1.0"), spec("fish-audio-s2.1-pro")
    assert gemini["show_voice"] and gemini["dialogue"] and gemini["instructions"] == 500 and not gemini["speed"]
    assert [item["insert"] for item in gemini["tags"]["items"]] == ["<laugh>", "<short pause>"]
    assert grok["languages"] == ["auto", "it", "en"] and grok["speed"] == {"min": 0.7, "max": 1.5}
    assert grok["tags"]["items"][0] == {"open": "<whisper>", "close": "</whisper>", "category": "delivery",
                                        "labels": {"it": "Sussurro", "en": "Whisper"}}
    assert not grok["instructions"] and not grok["dialogue"]
    # No list of voices: the model's own default voice, never a free voice identifier.
    assert not fish["show_voice"] and fish["tags"]["free"] == {"open": "[", "close": "]"} and fish["free_lane"] and fish["pricing_basis"] == "bytes"
    assert voice.audio_spec(TEXT_MODEL) is None
    # A broken catalog cannot grow the interface or inject odd identifiers.
    hostile = {"kind": "audio", "audio": {"voices": [{"id": "x" * 500}, {"id": "ok"}, {"id": "ok"}, "nope"],
                                          "max_input_chars": 10**9, "controls": {"speed": {"min": 0, "max": 99}}}}
    parsed = voice.audio_spec(hostile)
    assert parsed and [item["id"] for item in parsed["voices"]] == ["ok"]
    assert parsed["max_input_chars"] == voice.DEFAULT_MAX_INPUT_CHARS and parsed["speed"] is None


def test_estimate_counts_what_the_service_counts_and_asks_above_ten_cents() -> None:
    grok = spec("grok-voice-tts-1.0")
    planned = voice.plan(grok, "Ciao <whisper>a tutti</whisper>", {"speed": 1.2, "language": "it"},
                         prices={"per_kchar": 0.018})
    assert planned["problem"] == "" and planned["chars"] == 31 and planned["units"] == 31
    assert planned["estimate"] == pytest.approx(31 / 1000 * 0.018)
    assert planned["body"] == {"response_format": "wav", "lang": "it", "input": "Ciao <whisper>a tutti</whisper>",
                               "voice": "eve", "speed": 1.2, "options": {"language": "it"}}
    # Fish counts UTF-8 bytes; Seed Audio is charged by seconds, shown as an upper bound.
    assert voice.plan(spec("fish-audio-s2.1-pro"), "perché", prices={"per_kchar": 1})["units"] == 7
    assert voice.billed_units("characters_han2", "ab汉字") == 6
    seed = voice.plan(spec("seed-audio-1.0"), "pioggia su un tetto", prices={"per_second": 0.003})
    assert seed["upper_bound"] and seed["estimate"] == pytest.approx(0.36) and seed["confirm"]
    long = voice.plan(grok, "a" * 4001, prices={"per_kchar": 0.018})
    assert long["problem"] == "too_long" and long["body"] is None and long["limit"] == 4000
    assert voice.plan(grok, "   ")["problem"] == "empty"
    # Gemini is billed by audio length: the estimate is approximate.
    assert voice.plan(spec("gemini-3.8-flash-tts"), "Ciao")["approximate"]


def test_dialogue_turns_use_two_catalog_voices_and_per_line_directions() -> None:
    gemini = spec("gemini-3.8-flash-tts")
    text = "Benvenuti.\nA: Ciao Marco!\nB (sorpreso): Sei tu?\ncontinua qui\nA: Sì."
    planned = voice.plan(gemini, text, {"dialogue": True, "voice": "puck", "instructions": "tono allegro"})
    assert planned["dialogue"] and planned["turns"] == 4
    assert planned["body"]["input"] == [
        {"text": "Benvenuti.", "voice": "puck"}, {"text": "Ciao Marco!", "voice": "puck"},
        {"text": "Sei tu?\ncontinua qui", "voice": "kore", "instructions": "sorpreso"}, {"text": "Sì.", "voice": "puck"}]
    assert planned["body"]["instructions"] == "tono allegro" and "voice" not in planned["body"]
    many = "\n".join(f"A: riga {n}" for n in range(60))
    assert voice.plan(gemini, many, {"dialogue": True})["problem"] == "dialogue_turns"
    # Choices saved for another model are not applied.
    assert voice.options_for("grok-voice-tts-1.0", {"model": "gemini-3.8-flash-tts", "voice": "kore"}) == {}
    with pytest.raises(ValueError):
        voice.validate_options({"voice": "kore", "provider": "x"})
    with pytest.raises(ValueError):
        voice.validate_options({"speed": 9})


def test_audio_files_are_recognised_by_their_bytes_and_can_resume_midway(tmp_path: Path) -> None:
    data = wav_bytes(1.0)
    assert audio_type(data) == ("wav", "audio/wav") and audio_type(b"ID3\x04rest") == ("mp3", "audio/mpeg")
    assert audio_type(b"<html>") is None
    assert wav_seconds(data) == pytest.approx(1.0)
    source = tmp_path / "clip.wav"
    source.write_bytes(data)
    rest = wav_tail(source, 0.25, tmp_path / "rest.wav")
    assert rest == pytest.approx(0.75) and wav_seconds(tmp_path / "rest.wav") == pytest.approx(0.75)
    assert (tmp_path / "rest.wav").stat().st_mode & 0o077 == 0


def test_model_list_gets_an_audio_kind_beside_text_and_images() -> None:
    rows = [{"id": "t", "capabilities": {}}, {"id": "v", "capabilities": {"audio_generation": True},
                                               "pricing": {"per_kchar": 0.02}},
            {"id": "v2", "capabilities": {"audio_generation": True}, "pricing": {"per_kchar": 0.001}}]
    assert model_catalog.kind(rows[1]) == "audio"
    state = model_catalog.view(rows)
    assert [item["id"] for item in state["kinds"]] == ["all", "text", "audio"]
    assert [row["id"] for row in model_catalog.organize(rows, kind_filter="audio", sort="price_low")] == ["v2", "v"]


# ---------------------------------------------------------------------------------- backend and service

async def backend_for(tmp_path: Path, stand_in: StandIn, monkeypatch: pytest.MonkeyPatch) -> KiraCloudBackend:
    monkeypatch.delenv(kira_cloud.PORTAL_ENV, raising=False)
    monkeypatch.delenv(kira_cloud.GATEWAY_ENV, raising=False)
    account = KiraCloudAccount(tmp_path / "account", client=httpx.AsyncClient(transport=httpx.MockTransport(stand_in)))
    await account.connect_with_token(TOKEN)
    return KiraCloudBackend(account, client=httpx.AsyncClient(transport=httpx.MockTransport(stand_in)),
                            backoff_delays=(0.0, 0.0), first_token_timeout=5.0)


async def test_voice_models_are_listed_without_tools_and_with_their_controls(tmp_path, monkeypatch) -> None:
    stand_in = StandIn()
    backend = await backend_for(tmp_path, stand_in, monkeypatch)
    backend.account.language = "en"
    try:
        rows = {row["id"]: row for row in (await backend.discover())["models"]}
        headers = stand_in.catalog_headers[-1]
        assert headers["X-Kira-Features"] == "image-output, audio-output, quota" and headers["X-Kira-Lang"] == "en"
        gemini = rows["gemini-3.8-flash-tts"]
        assert gemini["capabilities"]["audio_generation"] is True and gemini["capabilities"]["tools"] is False
        assert gemini["tools_verified"] is False and gemini["capabilities"]["images"] is False
        assert gemini["audio"]["dialogue"] and gemini["descriptions"] == {"it": "Voce naturale.", "en": "Natural voice."}
        assert gemini["pricing"]["per_kchar"] == 0.018 and gemini["pricing"]["per_minute"] == 0.016
        assert gemini["pricing_notice"]["en"].startswith("From 1 January")
        assert rows["seed-audio-1.0"]["premium"] is True and rows["seed-audio-1.0"]["pricing"]["per_second"] == 0.003
        assert "audio" not in rows["kira-auto"] and rows["kira-auto"]["capabilities"]["audio_generation"] is False
    finally:
        await backend.close()


async def run(service, session, text: str, request_id: str, mode: str = "execute") -> dict:
    import asyncio

    started = (await service.dispatch("run.start", {"session_id": session["id"], "prompt": text,
                                                    "request_id": request_id, "mode": mode}))["run"]
    for _ in range(400):
        current = service.store.one("runs", started["id"])
        if current["state"] in {"completed", "failed", "cancelled", "interrupted"}:
            return current
        await asyncio.sleep(0.02)
    raise AssertionError("run did not finish")


def events(service, run_id: str, kind: str) -> list[dict]:
    return [row["payload"] for row in service.store.all(
        "SELECT * FROM events WHERE run_id=? AND type=? ORDER BY seq", (run_id, kind))]


@pytest.fixture
async def voice_service(tmp_path, monkeypatch):
    stand_in = StandIn()
    with tempfile.TemporaryDirectory(prefix="kira-voice-") as directory:
        monkeypatch.setenv("KIRA_HOME", directory)
        monkeypatch.delenv(kira_cloud.PORTAL_ENV, raising=False)
        monkeypatch.delenv(kira_cloud.GATEWAY_ENV, raising=False)
        account = KiraCloudAccount(tmp_path / "account",
                                   client=httpx.AsyncClient(transport=httpx.MockTransport(stand_in)))
        await account.connect_with_token(TOKEN)
        account.language = "it"
        service = Service(Paths.from_env(), backend_factory=lambda *args: KiraCloudBackend(
            account, client=httpx.AsyncClient(transport=httpx.MockTransport(stand_in)),
            backoff_delays=(0.0, 0.0), first_token_timeout=5.0))
        await service.start()
        root = tmp_path / "project"
        root.mkdir()
        project = (await service.dispatch("project.create", {"name": "Voci", "root": str(root)}))["project"]
        try:
            yield service, stand_in, project, root
        finally:
            await service.close()
            await account.close()


async def chat(service, project, model: str = "grok-voice-tts-1.0", voice_settings: dict | None = None) -> dict:
    settings = {"voice": voice_settings} if voice_settings else {}
    return (await service.dispatch("session.create", {"project_id": project["id"], "backend": "kira_cloud",
                                                      "model": model, "settings": settings}))["session"]


async def test_message_is_read_aloud_saved_in_the_project_and_played_from_the_chat(voice_service) -> None:
    service, stand_in, project, root = voice_service
    await service.dispatch("project.update", {"project_id": project["id"], "permission": "project_write"})
    session = await chat(service, project, voice_settings={"model": "grok-voice-tts-1.0", "voice": "ara",
                                                           "speed": 1.2, "language": "en", "instructions": "x"})
    done = await run(service, session, "  Buongiorno a tutti. <whisper>Grazie</whisper>  ", "read")
    assert done["state"] == "completed", done.get("error")
    # Only the text of the message goes out: no history, no agent instructions, no tools.
    (body,) = stand_in.speech
    assert body == {"model": "grok-voice-tts-1.0", "input": "Buongiorno a tutti. <whisper>Grazie</whisper>",
                    "voice": "ara", "speed": 1.2, "options": {"language": "en"}, "response_format": "wav",
                    "lang": "it"}
    headers = stand_in.headers[0]
    assert headers["X-Kira-Features"] == "image-output, audio-output, quota" and headers["X-Kira-Lang"] == "it"
    (saved,) = list((root / FOLDER).iterdir())
    assert saved.suffix == ".wav" and saved.read_bytes().startswith(b"RIFF")
    started, completed = events(service, done["id"], "tool.started")[0], events(service, done["id"], "tool.completed")[0]
    assert started["name"] == completed["name"] == "kira_cloud.audio_generation"
    assert started["arguments"]["voice"] == "Ara" and started["arguments"]["language"] == "en"
    result = completed["result"]
    assert result["ok"] and result["path"] == str(saved) and result["in_project"] and result["cost_eur"] == 0.0012
    assert result["ai_generated"] is True and result["seconds"] == 0.4
    artifact = events(service, done["id"], "artifact.created")[0]
    assert artifact["path"] == str(saved) and artifact["tool_id"] == started["tool_id"]
    (answer,) = events(service, done["id"], "message.completed")
    assert answer["content"] == "" and answer["audio"]["path"] == str(saved) and answer["audio"]["voice"] == "Ara"
    assert events(service, done["id"], "usage")[0]["charged_usd"] == 0.0013
    assert "free_lane" not in answer["audio"]
    # Reopening the chat shows the clip again.
    snapshot = await service.dispatch("project.snapshot", {"project_id": project["id"]})
    assert any(message.get("audio", {}).get("path") == str(saved) for message in snapshot.get("messages", []))


async def test_read_only_project_keeps_the_audio_private_and_errors_are_reported(voice_service) -> None:
    service, stand_in, project, root = voice_service
    session = await chat(service, project, model="gemini-3.8-flash-tts")
    done = await run(service, session, "Testo da leggere.", "private")
    assert done["state"] == "completed"
    assert not (root / FOLDER).exists()
    (answer,) = events(service, done["id"], "message.completed")
    private = Path(answer["audio"]["path"])
    assert answer["audio"]["in_project"] is False and private.is_relative_to(service.paths.artifacts)
    assert private.stat().st_mode & 0o077 == 0
    # Default voice of the interface language; no speed or options for a model without them.
    assert stand_in.speech[-1] == {"model": "gemini-3.8-flash-tts", "input": "Testo da leggere.", "voice": "kore",
                                   "response_format": "wav", "lang": "it"}

    # A refusal is shown with the service's message and nothing is saved.
    stand_in.replies = [error(402, "insufficient_credit", "Credito insufficiente.")]
    failed = await run(service, session, "Altro testo.", "no-credit")
    assert failed["state"] == "failed" and "Credito insufficiente" in failed["error"]
    result = events(service, failed["id"], "tool.completed")[0]["result"]
    assert result == {"ok": False, "error": {"code": "insufficient_credit", "message": "Credito insufficiente."}}

    # Busy service: retried; an audio that failed after being accepted is not.
    stand_in.replies = [error(503, "overloaded")]
    assert (await run(service, session, "Riprova da sola.", "busy"))["state"] == "completed"
    count = len(stand_in.speech)
    stand_in.replies = [error(502, "audio_failed", "Audio non riuscito.")]
    assert (await run(service, session, "Non ritentare.", "broken"))["state"] == "failed"
    assert len(stand_in.speech) == count + 1

    # Too long for the model: refused before anything is sent or charged.
    count = len(stand_in.speech)
    too_long = await run(service, session, "a" * 3001, "long")
    assert too_long["state"] in {"failed", "interrupted"} and "al massimo 3000" in too_long["error"]
    assert len(stand_in.speech) == count


async def test_voice_choices_are_saved_with_the_chat_and_validated(voice_service) -> None:
    service, _stand_in, project, _root = voice_service
    session = await chat(service, project)
    owned = {"project_id": project["id"], "session_id": session["id"], "model": session["model"]}
    saved = (await service.dispatch("session.configure", {**owned, "voice": {
        "model": session["model"], "voice": "eve", "speed": 0.8}}))["session"]
    assert saved["settings"]["voice"] == {"model": session["model"], "voice": "eve", "speed": 0.8}

    with pytest.raises(KiraError):
        await service.dispatch("session.configure", {**owned, "voice": {"speed": "fast"}})
    with pytest.raises(KiraError):
        await service.dispatch("session.configure", {**owned, "model": "other", "voice": {}})


async def test_switching_from_a_voice_model_to_a_text_model_in_the_same_chat(voice_service) -> None:
    service, stand_in, project, _root = voice_service
    session = await chat(service, project)
    first = await run(service, session, "Leggi questo.", "spoken")
    assert first["state"] == "completed"
    # A later model of the chat reads in the history that the text was read aloud, not an empty answer.
    (answer,) = events(service, first["id"], "message.completed")
    assert answer["provider_messages"][0]["content"].startswith("[Kira read the user's text aloud")
    owned = {"project_id": project["id"], "session_id": session["id"]}
    session = (await service.dispatch("session.configure", {**owned, "model": "gemini-3.8-flash-tts",
                                                            "reasoning_effort": ""}))["session"]
    assert (await run(service, session, "E adesso questo.", "spoken-2"))["state"] == "completed"
    assert [body["model"] for body in stand_in.speech] == ["grok-voice-tts-1.0", "gemini-3.8-flash-tts"]
    assert stand_in.speech[1]["input"] == "E adesso questo."


async def test_service_estimate_is_asked_without_holding_or_charging(voice_service) -> None:
    service, stand_in, project, _root = voice_service
    stand_in.replies = [httpx.Response(200, json={
        "object": "audio.estimate", "model": "fish-audio-s2.1-pro", "voice": "predefinita", "chars": 4,
        "utf8_bytes": 4, "billable_units": 4, "pricing_basis": "bytes", "seconds_est": 0.3,
        "cost_eur_est": 0.00007, "cost_usd_est": 0.00008, "max_cost_eur": 0.00009, "max_cost_usd": 0.0001,
        "free_lane": True, "over_request_cap": False})]
    result = await service.dispatch("backend.account", {
        "backend": "kira_cloud", "action": "voice_estimate", "model": "fish-audio-s2.1-pro", "text": "Ciao",
        "voice": {"model": "fish-audio-s2.1-pro", "speed": 1.5}})
    assert result["cost_eur_est"] == 0.00007 and result["free_lane"] is True and result["seconds_est"] == 0.3
    body = stand_in.speech[-1]
    assert body["estimate_only"] is True and body["input"] == "Ciao" and body["speed"] == 1.5 and "voice" not in body
    # A text the model cannot take is not sent at all.
    count = len(stand_in.speech)
    assert await service.dispatch("backend.account", {"backend": "kira_cloud", "action": "voice_estimate",
                                                      "model": "fish-audio-s2.1-pro", "text": "a" * 4001}) == {}
    assert len(stand_in.speech) == count


async def test_free_lane_answer_is_shown_as_free(voice_service) -> None:
    service, stand_in, project, _root = voice_service
    stand_in.replies = [httpx.Response(200, content=wav_bytes(0.2), headers={
        "content-type": "audio/wav", "X-Kira-Voice": "predefinita", "X-Kira-Input-Chars": "4",
        "X-Kira-Audio-Seconds": "0.2", "X-Kira-Cost-EUR": "0", "X-Kira-Cost-USD": "0", "X-Kira-Free-Lane": "1",
        "X-Kira-AI-Generated": "1"})]
    session = await chat(service, project, model="fish-audio-s2.1-pro")
    done = await run(service, session, "Ciao", "free")
    (answer,) = events(service, done["id"], "message.completed")
    assert answer["audio"]["free_lane"] is True and answer["audio"]["cost_eur"] == 0


async def test_quota_account_gets_the_real_share_from_the_answer_headers(voice_service) -> None:
    service, stand_in, project, _root = voice_service
    stand_in.replies = [httpx.Response(200, content=wav_bytes(0.2), headers={
        "content-type": "audio/wav", "X-Kira-Voice": "predefinita", "X-Kira-Input-Chars": "4",
        "X-Kira-Audio-Seconds": "0.2", "X-Kira-Cost-EUR": "0.001", "X-Kira-Cost-USD": "0.0011",
        "X-Kira-Quota-Month-Pct": "0.125", "X-Kira-Quota-Eco-Pct": "0.000",
        "X-Kira-Quota-Month-Used-Pct": "40.1", "X-Kira-Quota-Eco-Used-Pct": "12.0", "X-Kira-AI-Generated": "1"})]
    session = await chat(service, project, model="fish-audio-s2.1-pro")
    done = await run(service, session, "Ciao", "quota")
    # After the request the receipt carries the service's real share, not the estimate made before.
    (answer,) = events(service, done["id"], "message.completed")
    assert answer["audio"]["quota_month_pct"] == 0.125
    usage = events(service, done["id"], "usage")[-1]
    assert usage["quota_month_pct"] == 0.125 and usage["quota_month_used_pct"] == 40.1


async def test_missing_model_refused_before_run_and_idempotent_replay_works(voice_service, monkeypatch):
    service, stand_in, project, _root = voice_service
    session = await chat(service, project)
    first = await run(service, session, "Prima richiesta", "previous")
    assert first["state"] == "completed" and len(stand_in.catalog_headers) == 1
    # The next successful refresh no longer includes the saved voice.
    monkeypatch.setitem(globals(), "VOICE_MODELS", [row for row in VOICE_MODELS if row["id"] != session["model"]])
    await service.dispatch("backend.discover", {"backend": "kira_cloud", "force": True})
    args = {"session_id": session["id"], "prompt": "Prima richiesta", "request_id": "previous"}
    assert (await service.dispatch("run.start", args))["run"]["id"] == first["id"]
    pending = {**args, "request_id": "next", "prompt": "Bozza da conservare"}
    with pytest.raises(KiraError) as missing:
        await service.dispatch("run.start", pending)
    assert missing.value.code == "MODEL_UNAVAILABLE"
    assert not service.store.all("SELECT id FROM runs WHERE request_id=?", ("next",))
    assert len(stand_in.speech) == 1 and len(stand_in.catalog_headers) == 2
    assert service.store.one("sessions", session["id"])["model"] == session["model"]
    chosen = await service.dispatch("session.configure", {
        "project_id": project["id"], "session_id": session["id"],
        "model": "gemini-3.8-flash-tts", "reasoning_effort": ""})
    assert chosen["session"]["id"] == session["id"]
    assert (await run(service, session, pending["prompt"], "next"))["state"] == "completed"
    assert len(stand_in.speech) == 2 and stand_in.speech[-1]["input"] == pending["prompt"]


@pytest.mark.parametrize("same_input", [True, False])
async def test_catalog_refusal_during_concurrent_replay_respects_accepted_turn(
        voice_service, monkeypatch, same_input):
    import asyncio

    service, stand_in, project, _root = voice_service
    session = await chat(service, project)
    waiting = asyncio.Event()
    release = asyncio.Event()
    original = KiraCloudBackend.prepare_model

    async def delayed(self, model):
        if not waiting.is_set():
            waiting.set()
            await release.wait()
            raise KiraError("MODEL_UNAVAILABLE", "Model no longer available")
        return await original(self, model)

    monkeypatch.setattr(KiraCloudBackend, "prepare_model", delayed)
    args = {"session_id": session["id"], "prompt": "Prima richiesta", "request_id": "concurrent"}
    first = asyncio.create_task(service.dispatch("run.start", args))
    try:
        await asyncio.wait_for(waiting.wait(), 5)
        accepted = await service.dispatch("run.start", {
            **args, "prompt": args["prompt"] if same_input else "Altra richiesta"})
    finally:
        release.set()
    if same_input:
        assert (await first)["run"]["id"] == accepted["run"]["id"]
    else:
        with pytest.raises(KiraError) as conflict:
            await first
        assert conflict.value.code == "CONFLICT"
    assert len(service.store.all("SELECT id FROM runs WHERE request_id=?", ("concurrent",))) == 1
    assert len(stand_in.speech) <= 1

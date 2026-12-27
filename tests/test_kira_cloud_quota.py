"""Kira Cloud's monthly quota: configuration, headers, refusals, Kira Eco's consent and texts.

An account the service counts by quota has a ``quota`` object in its configuration and gets
percentages, never amounts. Without the object the app stays exactly as it was, in credit.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

from kira.backends import kira_cloud
from kira.backends.kira_cloud import BACKEND, KiraCloudAccount, KiraCloudBackend
from kira.domain.contracts import KiraError

from test_kira_cloud import CONFIG, MODELS, TOKEN, chunk, context, error, sse

FUTURE = (datetime.now(timezone.utc) + timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
PAST = (datetime.now(timezone.utc) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")


def quota(**changes: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "version": 1,
        "month": {"used_pct": 37.2, "renews_at": "2027-01-20T09:14:00Z", "exhausted": False, "warn": False},
        "eco": {"model": "kira-eco", "used_pct": 12.0, "resets_at": FUTURE, "exhausted": False,
                "daily_new_chat": 100, "daily_ongoing_chat": 280},
        "protection": {"enabled": True, "daily_max_pct": 20, "today_pct": 3.3, "triggered": False},
        "warn_at_pct": 80,
    }
    for key, part in changes.items():
        if isinstance(part, dict) and isinstance(value.get(key), dict):
            value[key] = {**value[key], **part}
        else:
            value[key] = part
    return value


QUOTA_CONFIG = {**CONFIG, "quota": quota()}
ESTIMATE = {"version": 1, "level": "medio", "dots": 2, "month_new_chat": 300, "month_ongoing_chat": 1100,
            "month_images": None, "month_audio_hours": None, "eco_daily_new_chat": None, "eco_daily_ongoing_chat": None}
QUOTA_MODELS = {"object": "list", "data": [
    {**MODELS["data"][0], "usage_estimate": ESTIMATE},
    {"id": "kira-eco", "name": "Kira Eco", "context_length": 128_000, "resolves_to": "eco-model",
     "capabilities": {"tools": True}, "pricing": {"usd": {"input_per_mtok": 0.1, "output_per_mtok": 0.3}},
     "usage_estimate": {**ESTIMATE, "level": "leggero", "dots": 1, "month_new_chat": 12000, "month_ongoing_chat": 32000,
                        "eco_daily_new_chat": 100, "eco_daily_ongoing_chat": 280}},
    MODELS["data"][1],
]}


async def quota_backend(tmp_path: Path, handler: Any, monkeypatch: pytest.MonkeyPatch,
                        config: dict[str, Any] = QUOTA_CONFIG) -> KiraCloudBackend:
    monkeypatch.delenv(kira_cloud.PORTAL_ENV, raising=False)
    monkeypatch.delenv(kira_cloud.GATEWAY_ENV, raising=False)

    def routed(request: httpx.Request) -> httpx.Response:
        if request.url.host == "kiradesktop.com":
            return httpx.Response(200, json=config)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json=QUOTA_MODELS)
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(routed))
    account = KiraCloudAccount(tmp_path / "kira_cloud", client=client)
    await account.connect_with_token(TOKEN)
    return KiraCloudBackend(account, client=client, backoff_delays=(0.0, 0.0), first_token_timeout=5.0)


# ---------------------------------------------------------------------------- configuration
async def test_without_the_quota_object_the_account_stays_in_credit(tmp_path: Path,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    backend = await quota_backend(tmp_path, lambda request: httpx.Response(404), monkeypatch, config=CONFIG)
    try:
        status = backend.account.status()
        assert status["quota"] is None and status["eco_overflow_until"] == ""
        assert status["total_remaining"] == 8.5 and status["monthly_limit"] == 10.0
        # The catalog's estimates travel anyway: the interface shows them only to quota accounts.
        rows = {row["id"]: row for row in (await backend.discover())["models"]}
        assert rows["kira-auto"]["usage_estimate"]["dots"] == 2 and "usage_estimate" not in rows["small-model"]
    finally:
        await backend.close()
        await backend.account.close()


async def test_quota_configuration_is_kept_as_percentages_only(tmp_path: Path,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    config = {**CONFIG, "quota": {**quota(), "budget_usd": 9.2, "month": {**quota()["month"], "budget_usd": 9.2}}}
    backend = await quota_backend(tmp_path, lambda request: httpx.Response(404), monkeypatch, config=config)
    try:
        status = backend.account.status()
        assert status["quota"] == {
            "month": {"used_pct": 37.2, "renews_at": "2027-01-20T09:14:00Z", "exhausted": False, "warn": False},
            "eco": {"model": "kira-eco", "used_pct": 12.0, "resets_at": FUTURE, "exhausted": False,
                    "daily_new_chat": 100, "daily_ongoing_chat": 280},
            "protection": {"enabled": True, "daily_max_pct": 20.0, "today_pct": 3.3, "triggered": False},
            "warn_at_pct": 80.0,
        }
        # The plan's real limits come from the configuration, beside the quota.
        assert (status["max_concurrent"], status["max_rpm"]) == (3, 40)
        assert "9.2" not in json.dumps(status)
        stored = json.loads((tmp_path / "kira_cloud" / "account.json").read_text())
        assert stored["config"]["quota"]["month"]["used_pct"] == 37.2
    finally:
        await backend.close()
        await backend.account.close()


@pytest.mark.parametrize("active", [False, True])
async def test_payment_hold_hides_frozen_quota_until_refresh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                             active: bool) -> None:
    config = {**QUOTA_CONFIG, "balance": {**CONFIG["balance"], "currency": "USD"}}
    backend = await quota_backend(tmp_path, lambda request: httpx.Response(404), monkeypatch, config=config)
    try:
        assert backend.account.allow_eco_overflow()["eco_overflow_until"] == FUTURE
        # A cached quota, balance or active flag must not override a payment hold.
        config["plan"] = {**CONFIG["plan"], "active": active, "payment_required": True}
        status = await backend.account.refresh()
        assert status["payment_required"] and not status["plan_active"] and status["connected"]
        assert status["quota"] is None and not status["monthly_period_ends_at"]
        assert status["currency"] == "USD" and status["total_remaining"] == 0
        assert not status["eco_overflow_until"] and not backend.account.eco_overflow_active()
        with pytest.raises(KiraError):
            backend.account.allow_eco_overflow()
        config["plan"] = CONFIG["plan"]
        status = await backend.account.refresh()
        assert status["plan_active"] and not status["payment_required"]
        assert status["quota"]["month"]["used_pct"] == 37.2
        assert not status["eco_overflow_until"]
    finally:
        await backend.close()
        await backend.account.close()


@pytest.mark.parametrize("broken", [
    None, [], {"version": 2, "month": {"used_pct": 1}}, {"version": "1", "month": {"used_pct": 1}},
    {"version": 1}, {"version": 1, "month": {"used_pct": "37"}}, {"version": 1, "month": {"used_pct": True}},
])
def test_a_quota_object_that_breaks_its_shape_counts_as_missing(broken: Any) -> None:
    assert kira_cloud._quota(broken) is None


def test_quota_values_are_bounded_and_dates_checked() -> None:
    read = kira_cloud._quota(quota(month={"used_pct": 140, "renews_at": "domani"}, eco={"used_pct": -3},
                                   warn_at_pct=None))
    assert read is not None
    assert read["month"]["used_pct"] == 100.0 and read["month"]["renews_at"] == ""
    assert read["eco"]["used_pct"] == 0.0 and read["warn_at_pct"] == 80.0


@pytest.mark.parametrize(("raw", "expected"), [
    (ESTIMATE, {"level": "medio", "dots": 2, "month_new_chat": 300, "month_ongoing_chat": 1100, "month_images": None,
                "month_audio_hours": None, "eco_daily_new_chat": None, "eco_daily_ongoing_chat": None}),
    ({"version": 1, "level": None, "dots": None, "month_images": 220}, {"level": None, "dots": None, "month_images": 220}),
    ({"version": 1, "month_audio_hours": 140}, {"month_audio_hours": 140}),
    ({"version": 1, "month_audio_hours": 1.5}, {"month_audio_hours": 1.5}),
    ({"version": 1, "level": "enorme", "dots": 9, "month_new_chat": 10}, {"level": None, "dots": None}),
    ({"version": 1, "level": "alto", "dots": None, "month_new_chat": 10}, {"level": None, "dots": None}),
])
def test_usage_estimate_is_read_as_the_service_sends_it(raw: dict[str, Any], expected: dict[str, Any]) -> None:
    read = kira_cloud._usage_estimate(raw)
    assert read is not None
    for key, value in expected.items():
        assert read[key] == value


@pytest.mark.parametrize("broken", [None, {}, {"version": 2, "month_new_chat": 3}, {"version": 1},
                                    {"version": 1, "month_new_chat": "300"}, {"version": 1, "month_images": True}])
def test_an_estimate_without_numbers_is_not_shown(broken: Any) -> None:
    assert kira_cloud._usage_estimate(broken) is None


# ---------------------------------------------------------------------------- headers
async def test_each_answer_reports_its_share_of_the_quota(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        response = sse(chunk({"role": "assistant", "content": "Fatto."}, "stop"),
                       {"id": "kira-1", "choices": [], "usage": {
                           "prompt_tokens": 40, "completion_tokens": 8, "total_tokens": 48,
                           "cost_eur": 0.002, "cost_usd": 0.0022,
                           "quota": {"version": 1, "month_pct": 0.412, "eco_pct": 0.0, "month_used_pct": 37.6,
                                     "eco_used_pct": 12.0}}})
        # The service sends no quota headers while streaming; if some arrive, the final record wins.
        response.headers.update({"X-Kira-Quota-Month-Pct": "0.100", "X-Kira-Quota-Eco-Pct": "0.000",
                                 "X-Kira-Quota-Month-Used-Pct": "37.300", "X-Kira-Quota-Eco-Used-Pct": "12.000"})
        return response

    backend = await quota_backend(tmp_path, handler, monkeypatch)
    try:
        events: list[tuple[str, dict[str, Any]]] = []
        outcome = await backend.run(context(tmp_path, events))
        assert outcome["state"] == "completed", outcome
        usage = [payload for kind, payload in events if kind == "usage"][-1]
        assert (usage["quota_month_pct"], usage["quota_eco_pct"]) == (0.412, 0.0)
        assert (usage["quota_month_used_pct"], usage["quota_eco_used_pct"]) == (37.6, 12.0)
    finally:
        await backend.close()
        await backend.account.close()


async def test_headers_alone_are_enough_and_a_credit_account_reports_none(tmp_path: Path,
                                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    quota_headers = True

    def handler(request: httpx.Request) -> httpx.Response:
        response = sse(chunk({"role": "assistant", "content": "Fatto."}, "stop"),
                       {"id": "kira-1", "choices": [], "usage": {"prompt_tokens": 4, "completion_tokens": 2,
                                                                 "cost_eur": 0.001}})
        if quota_headers:
            response.headers.update({"X-Kira-Quota-Month-Pct": "0.250", "X-Kira-Quota-Eco-Pct": "0.000",
                                     "X-Kira-Quota-Month-Used-Pct": "40.000", "X-Kira-Quota-Eco-Used-Pct": "no"})
        return response

    backend = await quota_backend(tmp_path, handler, monkeypatch)
    try:
        events: list[tuple[str, dict[str, Any]]] = []
        await backend.run(context(tmp_path, events))
        usage = [payload for kind, payload in events if kind == "usage"][-1]
        assert usage["quota_month_pct"] == 0.25 and usage["quota_month_used_pct"] == 40.0
        assert "quota_eco_used_pct" not in usage
        quota_headers = False
        events.clear()
        await backend.run(context(tmp_path, events))
        usage = [payload for kind, payload in events if kind == "usage"][-1]
        assert not [key for key in usage if key.startswith("quota_")] and usage["charged_eur"] == 0.001
    finally:
        await backend.close()
        await backend.account.close()


def test_quota_fields_read_headers_or_usage_quota() -> None:
    headers = httpx.Headers({"x-kira-quota-month-pct": "0.125", "X-Kira-Quota-Eco-Pct": "1.5"})
    assert kira_cloud._quota_fields(headers, headers=True) == {"quota_month_pct": 0.125, "quota_eco_pct": 1.5}
    nested = {"quota": {"version": 1, "month_pct": 0.3, "eco_used_pct": 55.0}}
    assert kira_cloud._quota_fields(nested, headers=False) == {"quota_month_pct": 0.3, "quota_eco_used_pct": 55.0}
    assert kira_cloud._quota_fields({"quota": {"version": 2, "month_pct": 0.3}}, headers=False) == {}
    assert kira_cloud._quota_fields({"quota": {"month_pct": float("nan"), "eco_pct": "x"}}, headers=False) == {}
    # Only the names of the contract: loose fields beside the usage record are not read.
    assert kira_cloud._quota_fields({"quota_month_pct": 0.3}, headers=False) == {}


# ---------------------------------------------------------------------------- refusals
@pytest.mark.parametrize(("status", "body", "outcome"), [
    (402, {"code": "quota_exhausted", "renews_at": "2027-01-20T09:14:00Z"},
     {"error_code": "quota_exhausted", "provider": BACKEND, "renews_at": "2027-01-20T09:14:00Z"}),
    (402, {"code": "eco_daily_exhausted", "resets_at": "2026-12-14T23:00:00Z", "month_available": True},
     {"error_code": "eco_daily_exhausted", "provider": BACKEND, "resets_at": "2026-12-14T23:00:00Z",
      "month_available": True}),
    (429, {"code": "quota_daily_protection", "resets_at": "2026-12-14T23:00:00Z", "renews_at": "ieri"},
     {"error_code": "quota_daily_protection", "provider": BACKEND, "resets_at": "2026-12-14T23:00:00Z"}),
])
async def test_quota_refusals_carry_their_code_and_are_not_retried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                   status: int, body: dict[str, Any],
                                                                   outcome: dict[str, Any]) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status, json={"error": {**body, "message": "Messaggio pronto del servizio."}})

    backend = await quota_backend(tmp_path, handler, monkeypatch)
    try:
        result = await backend.run(context(tmp_path, []))
        assert calls == 1
        assert result["state"] == "failed"
        assert result["error"] == f"Kira Cloud HTTP {status} — Messaggio pronto del servizio."
        assert result["outcome"] == outcome
    finally:
        await backend.close()
        await backend.account.close()


async def test_other_refusals_also_carry_their_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    backend = await quota_backend(tmp_path, lambda request: error(402, "insufficient_credit"), monkeypatch,
                                  config=CONFIG)
    try:
        result = await backend.run(context(tmp_path, []))
        assert result["outcome"] == {"error_code": "insufficient_credit", "provider": BACKEND}
    finally:
        await backend.close()
        await backend.account.close()


# ---------------------------------------------------------------------------- Kira Eco's consent
async def test_kira_eco_goes_on_with_the_month_only_after_the_user_agrees(tmp_path: Path,
                                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((json.loads(request.content)["model"], request.headers.get("X-Kira-Eco-Overflow")))
        return sse(chunk({"role": "assistant", "content": "Ok."}, "stop"))

    backend = await quota_backend(tmp_path, handler, monkeypatch)
    try:
        await backend.run(context(tmp_path, [], model="kira-eco"))
        assert seen == [("kira-eco", None)]
        status = await backend.account.refresh()
        assert status["eco_overflow_until"] == ""
        status = backend.account.allow_eco_overflow()
        assert status["eco_overflow_until"] == FUTURE
        await backend.run(context(tmp_path, [], model="kira-eco"))
        await backend.run(context(tmp_path, [], model="kira-auto"))
        assert seen[1:] == [("kira-eco", "1"), ("kira-auto", None)]
        # The choice survives a restart, and only until Kira Eco starts again.
        reloaded = KiraCloudAccount(tmp_path / "kira_cloud", client=backend.account.client)
        assert reloaded.eco_overflow_active() and reloaded.status()["eco_overflow_until"] == FUTURE
        reloaded.eco_overflow_until = PAST
        assert not reloaded.eco_overflow_active() and reloaded.status()["eco_overflow_until"] == ""
        # Signing out forgets it.
        backend.account.logout()
        assert backend.account.eco_overflow_until == ""
    finally:
        await backend.close()
        await backend.account.close()


async def test_consent_needs_a_time_when_kira_eco_starts_again(tmp_path: Path,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    for config in (CONFIG, {**CONFIG, "quota": quota(eco={"resets_at": PAST})}):
        backend = await quota_backend(tmp_path, lambda request: httpx.Response(404), monkeypatch, config=config)
        try:
            with pytest.raises(KiraError):
                backend.account.allow_eco_overflow()
            assert backend.account.eco_overflow_until == ""
        finally:
            await backend.close()
            await backend.account.close()


async def test_the_service_manager_offers_the_consent_action(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from kira.backends.kira_cloud import KiraCloudAccounts

    backend = await quota_backend(tmp_path, lambda request: httpx.Response(404), monkeypatch)
    manager = KiraCloudAccounts.__new__(KiraCloudAccounts)
    manager._auth, manager.changing, manager.service = backend.account, False, None
    try:
        result = await manager.dispatch("eco_overflow")
        assert result["eco_overflow_until"] == FUTURE and manager.changing is False
    finally:
        await backend.close()
        await backend.account.close()


async def test_the_app_declares_the_quota_to_the_registry_and_the_gateway(tmp_path: Path,
                                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    features: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        features.append((request.url.path, request.headers.get("X-Kira-Features", "")))
        return sse(chunk({"role": "assistant", "content": "Ok."}, "stop"))

    backend = await quota_backend(tmp_path, handler, monkeypatch)
    try:
        # Without `quota` the registry treats the app as a 0.43.x and sends no quota object.
        assert backend.account.headers()["X-Kira-Features"] == "image-output, audio-output, quota"
        await backend.run(context(tmp_path, []))
        assert features == [("/v1/chat/completions", "image-output, audio-output, quota")]
    finally:
        await backend.close()
        await backend.account.close()


def test_refusal_details_tolerate_an_unknown_renewal_and_daily_estimates_still_missing() -> None:
    assert kira_cloud._quota_error_details({"code": "quota_exhausted", "renews_at": None}) == {}
    read = kira_cloud._quota(quota(eco={"daily_new_chat": None, "daily_ongoing_chat": None}))
    assert read is not None
    # Not known yet: 0, and the interface shows no numbers.
    assert read["eco"]["daily_new_chat"] == 0 and read["eco"]["daily_ongoing_chat"] == 0

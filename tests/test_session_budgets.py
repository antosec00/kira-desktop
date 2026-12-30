"""Follow limits through real chat settings, recorded usage, and trigger admission."""

from datetime import UTC, datetime, timedelta

import pytest

from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.domain.pricing import usage_amounts
from kira.domain.providers import PROVIDERS
from kira.service.server import Service
from kira.service.triggers import TriggerService
from kira.ui.controller import Workspace


class SyntheticMeter:
    async def discover(self):
        return {"available": True, "models": [{"id": "test"}], "capabilities": {}}

    async def run(self, ctx):
        await ctx.emit("usage", {"input_tokens": 12000, "output_tokens": 3000, "charged_usd": 0.6})
        await ctx.emit("message.completed", {"content": "Done"})
        return {"state": "completed"}

    async def close(self):
        pass


def test_all_provider_settings_keep_chat_limits():
    limits = {"token_budget": 500, "cost_budget_usd": 0.75}
    for backend in PROVIDERS:
        assert Service._provider_settings(backend, limits) == limits


@pytest.mark.parametrize("limit", [{"cost_budget_usd": 0.5}, {"token_budget": 15000}])
async def test_budget_survives_restart_and_stops_next_daily_launch(tmp_path, monkeypatch, limit):
    monkeypatch.setattr(TriggerService, "start", lambda self: None)
    paths = Paths(*(tmp_path / p for p in ("config", "data", "state", "runtime")))
    root = tmp_path / "work"
    root.mkdir()
    when = datetime(2026, 12, 10, 9, tzinfo=UTC)
    for day in (0, 1):
        service = Service(paths, backend_factory=lambda *_: SyntheticMeter())
        await service.start()
        try:
            if not day:
                await service.dispatch("settings.update", {"kira_cloud_enabled": True})
                project = (await service.dispatch("project.create", {
                    "name": "Test", "root": str(root), "permission": "read_only"}))["project"]
                session = (await service.dispatch("session.create", {
                    "project_id": project["id"], "backend": "kira_cloud", "model": "test", "settings": limit,
                }))["session"]
                ids = {"project_id": project["id"], "session_id": session["id"]}
                assert session["settings"] == limit
                await service.dispatch("trigger.create", {**ids, "kind": "cron", "schedule": "@daily", "prompt": "Run"})
            launched = await service.triggers.evaluate_tick(now_dt=when + timedelta(days=day))
            if not day:
                assert len(launched) == 1
                await service.tasks[launched[0]]
                continue
            assert not launched
            record = service.store.one("sessions", ids["session_id"])
            budget = service.triggers.session_budget_status(record)
            assert budget["tokens_used"] == 15000 and budget["cost_used_usd"] == 0.6
            assert (await service.dispatch("trigger.list", ids))["triggers"][0]["status"] == "budget_paused"
            with pytest.raises(KiraError):
                await service.dispatch("session.configure", {**ids, "cost_budget_usd": -1})
            changed = await service.dispatch("session.configure", {**ids, "token_budget": 25000})
            assert changed["session"]["settings"] == {**limit, "token_budget": 25000}
            reset = await service.dispatch("session.configure", {**ids, "token_budget": 0, "cost_budget_usd": 0})
            assert not service.triggers.session_budget_status(reset["session"])["active"]
        finally:
            await service.close()


def test_explicit_free_and_missing_prices():
    usage = {"input_tokens": 12000, "output_tokens": 3000}
    assert usage_amounts({**usage, "charged_usd": 0}, "kira_cloud", "kira-eco") == (15000, 0)
    assert usage_amounts({"usage": usage}, "kira_cloud", "kira-eco")[1] > 0


def test_chat_thresholds_are_not_shared_between_chats(qapp, tmp_path, monkeypatch):
    w = Workspace(Paths(*(tmp_path / p for p in ("config", "data", "state", "runtime"))))
    calls = []
    monkeypatch.setattr(w.client, "request", lambda *args: calls.append(args) or True)
    monkeypatch.setattr(w, "refreshSessions", lambda: None)
    try:
        w._project = {"id": "p"}
        w.setTokenBudget(1000)
        assert w.new_chat_request()[0]["settings"]["token_budget"] == 1000
        w._session = {"id": "a", "project_id": "p", "settings": {"token_budget": 1000}}
        w._sessions = [w._session]
        w.setCostBudgetUsd(0.5)
        method, params, saved, _ = calls[-1]
        assert method == "session.configure" and params == {"project_id": "p", "session_id": "a",
                                                             "cost_budget_usd": 0.5}
        w._session = {"id": "b", "project_id": "p", "settings": {}}
        saved({"session": {"id": "a", "project_id": "p", "settings": {"cost_budget_usd": 0.5}}})
        assert w.tokenBudget == 0 and w.costBudgetUsd == 0
        w._session = w._sessions[0]
        assert w.costBudgetUsd == 0.5 and w.tokenBudget == 1000
    finally:
        w.close()

"""Cron admission survives a service restart and is atomic with run creation."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.service.server import Service
from kira.service.triggers import TriggerService


class LocalBackend:
    async def discover(self):
        return {"available": True, "models": [{"id": "local"}], "capabilities": {}}

    async def run(self, ctx):
        await ctx.emit("message.completed", {"content": "Synthetic completion"})
        return {"state": "completed"}

    async def close(self):
        pass


DUE = datetime(2026, 12, 30, 9, 0, 1, tzinfo=UTC)


@pytest.fixture
async def scheduler(tmp_path, monkeypatch):
    # Only the clock is driven by the test. The service and store use real transactions.
    monkeypatch.setattr(TriggerService, "start", lambda self: None)
    paths = Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime")))
    service = None

    async def restart():
        nonlocal service
        if service:
            await service.close()
        service = Service(paths, backend_factory=lambda *_: LocalBackend())
        await service.start()
        return service

    current = await restart()
    try:
        root = tmp_path / "workspace"
        root.mkdir()
        await current.dispatch("settings.update", {"ollama_enabled": True})
        project = (await current.dispatch("project.create", {
            "name": "Cron", "root": str(root), "permission": "read_only",
        }))["project"]
        session = (await current.dispatch("session.create", {
            "project_id": project["id"], "backend": "ollama", "model": "local",
        }))["session"]
        trigger = (await current.dispatch("trigger.create", {
            "project_id": project["id"], "session_id": session["id"], "kind": "cron",
            "schedule": "@daily", "prompt": "Synthetic task", "max_fires": 2,
        }))["trigger"]
        yield current, trigger["id"], restart
    finally:
        await service.close()


async def tick(service, when):
    runs = await service.triggers.evaluate_tick(now_dt=when)
    for run_id in runs:
        await service.tasks[run_id]
    return runs


async def test_restart_skips_committed_minute_but_not_next_day(scheduler):
    service, tid, restart = scheduler
    first, = await tick(service, DUE)
    assert not await tick(service, DUE + timedelta(seconds=2))
    service = await restart()
    same_minute = (DUE + timedelta(seconds=20)).astimezone(timezone(timedelta(hours=1)))
    assert not await tick(service, same_minute)
    assert service.triggers._one(tid)["last_run_id"] == first
    second, = await tick(service, DUE + timedelta(days=1))
    row = service.triggers._one(tid)
    assert second != first and row["last_run_id"] == second
    assert row["fire_count"] == 2 and row["status"] == "completed" and not row["enabled"]
    assert service.store.db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 2


async def test_busy_retries_original_minute_without_consuming_a_fire(scheduler, monkeypatch):
    service, tid, restart = scheduler

    def busy(*args, **kwargs):
        raise KiraError("BUSY", "Temporary reservation")

    with monkeypatch.context() as patch:
        patch.setattr(service.store, "create_run", busy)
        assert not await tick(service, DUE)
    assert service.triggers._one(tid)["fire_count"] == 0
    assert len(await tick(service, DUE + timedelta(minutes=1))) == 1
    service = await restart()
    assert not await tick(service, DUE)
    assert service.triggers._one(tid)["fire_count"] == 1


async def test_rollback_does_not_consume_cron_slot(scheduler, monkeypatch):
    service, tid, restart = scheduler
    record = service.triggers._record_fire

    def interrupt(*args):
        record(*args)
        raise RuntimeError("Simulated interruption before commit")

    monkeypatch.setattr(service.triggers, "_record_fire", interrupt)
    with pytest.raises(RuntimeError, match="before commit"):
        await tick(service, DUE)
    assert service.triggers._one(tid)["fire_count"] == 0
    assert not service.store.db.execute("SELECT 1 FROM runs").fetchone()
    service = await restart()
    assert len(await tick(service, DUE + timedelta(seconds=4))) == 1


async def test_upgrade_within_the_minute_honors_existing_receipt(scheduler):
    service, tid, restart = scheduler
    first, = await tick(service, DUE)
    # Simulate the former request format without changing the table schema.
    legacy = f"trigger:{tid}:1:{int(DUE.timestamp() * 1000)}"
    service.store.db.execute("UPDATE runs SET request_id=? WHERE id=?", (legacy, first))
    service.store.db.execute("UPDATE automation_triggers SET last_fired_at=? WHERE id=?",
                             (DUE.isoformat(), tid))
    service = await restart()
    assert not await tick(service, DUE + timedelta(seconds=30))
    assert service.store.one("runs", first)["request_id"] == legacy
    assert len(await tick(service, DUE + timedelta(days=1))) == 1

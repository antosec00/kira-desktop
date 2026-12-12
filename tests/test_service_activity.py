"""service.activity: what the icon next to the clock says, read from a synthetic service."""

import asyncio
import tempfile

import pytest

from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.service.server import Service


class Waiting:
    def __init__(self):
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def discover(self):
        return {"available": True, "models": [{"id": "fixture-only"}], "capabilities": {}}

    async def run(self, ctx):
        self.started.set()
        stop = asyncio.create_task(ctx.cancel.wait())
        done = asyncio.create_task(self.release.wait())
        try:
            await asyncio.wait({stop, done}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            stop.cancel()
            done.cancel()
        if ctx.cancel.is_set():
            return {"state": "cancelled", "outcome": {}}
        await ctx.emit("message.completed", {"content": "done"})
        return {"state": "completed", "outcome": {}}

    async def close(self):
        pass


@pytest.fixture
async def busy_service(monkeypatch, tmp_path):
    with tempfile.TemporaryDirectory(prefix="kira-activity-") as directory:
        monkeypatch.setenv("KIRA_HOME", directory)
        backend = Waiting()
        service = Service(Paths.from_env(), backend_factory=lambda name, settings: backend)
        await service.start()
        try:
            project = (await service.dispatch("project.create", {"root": str(tmp_path), "name": "Lavoro"}))["project"]
            session = (await service.dispatch("session.create", {"project_id": project["id"], "backend": "ollama",
                                                                 "model": "fixture-only"}))["session"]
            yield service, backend, project, session
        finally:
            backend.release.set()
            await service.close()


async def test_activity_when_idle(busy_service):
    service, _, _, _ = busy_service
    assert await service.dispatch("service.activity", {}) == {
        "working": [], "finished": [], "queued": 0, "queued_chats": [], "teams": 0, "goals": 0,
        "kira_local": {"running": False}, "closing_when_done": False}
    with pytest.raises(KiraError):
        await service.dispatch("service.activity", {"verbose": True})


async def test_activity_names_the_chats_at_work_and_the_queue(busy_service):
    service, backend, project, session = busy_service
    await service.dispatch("session.rename", {"project_id": project["id"], "session_id": session["id"],
                                              "title": "Relazione trimestrale"})
    run = (await service.dispatch("run.start", {"session_id": session["id"], "prompt": "Scrivi la relazione",
                                                "request_id": "activity-run"}))["run"]
    await asyncio.wait_for(backend.started.wait(), 10)
    await service.dispatch("queue.pause", {"project_id": project["id"]})
    for index in range(3):
        await service.dispatch("queue.add", {"session_id": session["id"], "request_id": f"queued-{index}",
                                             "prompt": f"Poi il punto {index}"})
    activity = await service.dispatch("service.activity", {})
    assert activity["working"] == [{"run_id": run["id"], "session_id": session["id"], "project_id": project["id"],
                                    "project_name": "Lavoro", "title": "Relazione trimestrale", "waiting": False}]
    assert activity["queued"] == 3
    assert activity["queued_chats"] == [{"session_id": session["id"], "project_id": project["id"],
                                         "project_name": "Lavoro", "title": "Relazione trimestrale", "count": 3}]
    service.store.db.execute("UPDATE runs SET state='awaiting_input' WHERE id=?", (run["id"],))
    waiting = (await service.dispatch("service.activity", {}))["working"][0]
    assert waiting["waiting"] is True and waiting["waiting_for"] == "answer"
    service.store.db.execute("UPDATE runs SET state='running' WHERE id=?", (run["id"],))
    backend.release.set()
    task = service.tasks.get(run["id"])
    if task:
        await asyncio.wait_for(asyncio.shield(task), 10)
    activity = await service.dispatch("service.activity", {})
    assert not activity["working"]
    assert activity["finished"][0] == {"run_id": run["id"], "session_id": session["id"], "project_id": project["id"],
                                       "project_name": "Lavoro", "title": "Relazione trimestrale",
                                       "state": "completed"}

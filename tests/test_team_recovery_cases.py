"""Portable service-level Team recovery probes with a synthetic provider."""

import asyncio
import json

import pytest

from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.service.server import Service
from test_service_teams import assignment, finished, member


class Planner:
    def __init__(self):
        self.fail = False
        self.roster_requests = []
        self.workers = []

    async def run(self, ctx):
        if not ctx.output_schema:
            self.workers.append(ctx.run_id)
            await ctx.emit("message.completed", {"content": "Synthetic review complete"})
            return {"state": "completed"}
        context = json.loads(ctx.supplied_context.split("Service-managed team context:\n", 1)[1]
                             .split("\nMessages recorded", 1)[0])
        compose = context["automatic_roster_required"]
        self.roster_requests.append(compose)
        if self.fail:
            return {"state": "failed", "error": "Synthetic interruption before the first plan"}
        plan = {"summary": "Review", "decision": "continue" if compose else "completed",
                "members": [member("coordinator"), member("reviewer")] if compose else [],
                "tasks": [assignment("review", "reviewer")] if compose else []}
        output = json.dumps(plan)
        await ctx.emit("message.completed", {"content": output})
        return {"state": "completed", "outcome": {"final_text": output}}

    async def close(self):
        pass


@pytest.fixture
async def project(tmp_path):
    planner = Planner()
    paths = Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime")))
    service = Service(paths, backend_factory=lambda *_: planner)
    await service.start()
    try:
        root = tmp_path / "work"
        root.mkdir()
        await service.dispatch("settings.update", {"kira_cloud_enabled": True, "ollama_enabled": True})
        project = (await service.dispatch("project.create", {
            "name": "Review", "root": str(root), "permission": "read_only"}))["project"]
        yield service, planner, {"project_id": project["id"], "backend": "ollama", "model": "fixture",
                                 "request_id": "original", "goal": "Review the project", "mode": "automatic",
                                 "max_agents": 2, "concurrency": 2}
    finally:
        await service.close()


async def test_resume_before_first_plan_can_still_form_a_team(project):
    service, planner, params = project
    planner.fail = True
    parent = (await service.dispatch("team.start", params))["team"]
    assert (await finished(service, parent["id"]))["state"] == "failed"
    planner.fail = False
    retry = {"team_id": parent["id"], "request_id": "retry"}
    child = (await service.dispatch("team.resume", retry))["team"]
    assert (await finished(service, child["id"]))["state"] == "completed"
    assert planner.roster_requests == [True, True, False]
    assert len(planner.workers) == 1
    assert (await service.dispatch("team.resume", retry))["team"]["id"] == child["id"]
    # After an accepted plan the same member list is reused, without replaying the assignment.
    follow = (await service.dispatch("team.resume", {
        "team_id": child["id"], "request_id": "follow"}))["team"]
    assert (await finished(service, follow["id"]))["state"] == "completed"
    assert planner.roster_requests[-1] is False and len(planner.workers) == 1
    assert [row["id"] for row in service.teams.data.members(follow["id"])] == ["coordinator", "reviewer"]


async def test_cloud_resume_checks_account_before_consuming_continuation(project, monkeypatch):
    service, planner, params = project
    params["backend"] = "kira_cloud"
    parent = (await service.dispatch("team.start", params))["team"]
    assert (await finished(service, parent["id"]))["state"] == "completed"
    request = {"team_id": parent["id"], "request_id": "resume"}

    async def reject():
        raise KiraError("ACCOUNT_REQUIRED", "Synthetic account unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(service.kira_cloud_accounts, "prepare", reject)
        with pytest.raises(KiraError, match="Synthetic account unavailable"):
            await service.dispatch("team.resume", request)
    assert not service.store.db.execute("SELECT id FROM team_runs WHERE parent_team_id=?", (parent["id"],)).fetchone()
    assert not service.store.db.execute("SELECT 1 FROM project_reservations").fetchone()
    child = (await service.dispatch("team.resume", request))["team"]
    assert (await finished(service, child["id"]))["state"] == "completed"
    assert len(planner.workers) == 1


async def test_switching_off_during_provider_preparation_prevents_start(project, monkeypatch):
    service, planner, params = project
    params["backend"] = "kira_cloud"

    async def disable():
        await asyncio.sleep(0)
        await service.dispatch("settings.update", {"kira_cloud_enabled": False})

    monkeypatch.setattr(service.kira_cloud_accounts, "prepare", disable)
    with pytest.raises(KiraError) as error:
        await service.dispatch("team.start", params)
    assert error.value.code == "PROVIDER_DISABLED"
    assert not planner.roster_requests
    assert not service.store.db.execute("SELECT id FROM team_runs").fetchone()

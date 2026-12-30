"""One chat, two providers, and a second project sharing only the chosen profile."""

import asyncio
from contextlib import asynccontextmanager

import pytest

from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.service.server import Service
from kira.service.storage import new_id

CORE = "Give a short evidence summary."
LESSON = "Check the harbour manifest before reporting missing parcels."
PIN = "Use the blue revision only."
MEMO = "Parcel ledger is provisional."
PROMPT = "Review the harbour manifest for missing parcels."


class SyntheticReviewer:
    def __init__(self):
        self.contexts = []

    async def discover(self):
        return {"available": True, "models": [{"id": "reviewer"}], "capabilities": {}}

    async def run(self, ctx):
        self.contexts.append(ctx)
        if ctx.prompt == "Remember this review procedure.":
            source = await self.service.dispatch("run.events", {"run_id": ctx.run_id})
            message = next(e for e in source["events"] if e["type"] == "message.user")
            self.suggestion = await ctx.client_tool_call("suggest", "kira.soul_propose", {
                "kind": "lesson", "scope": "project", "statement": LESSON,
                "applicability": "Reviewing missing parcels", "source_run_id": ctx.run_id,
                "source_seq": message["seq"],
            })
        await ctx.emit("message.completed", {"content": "Synthetic review complete."})
        return {"state": "completed"}

    async def close(self):
        pass


@asynccontextmanager
async def opened(paths):
    reviewer = SyntheticReviewer()
    service = Service(paths, backend_factory=lambda *_: reviewer)
    reviewer.service = service
    await service.start()
    try:
        yield service, reviewer
    finally:
        await service.close()


async def turn(service, session_id, prompt):
    run = (await service.dispatch("run.start", {
        "session_id": session_id, "request_id": new_id(), "prompt": prompt,
    }))["run"]
    await asyncio.wait_for(service.tasks[run["id"]], 10)
    events = (await service.dispatch("run.events", {"run_id": run["id"]}))["events"]
    answer = next(e for e in events if e["type"] == "message.completed")
    return {"kind": "event", "run_id": run["id"], "seq": answer["seq"]}


async def test_project_knowledge_survives_provider_switch_and_restart(tmp_path):
    paths = Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime")))
    async with opened(paths) as (service, reviewer):
        await service.dispatch("settings.update", {"ollama_enabled": True, "codex_enabled": True})
        soul = (await service.dispatch("soul.create", {
            "request_id": new_id(), "name": "Reviewer", "core": CORE, "mode": "suggest",
        }))["soul"]
        chats = []
        for name in ("Harbour", "Station"):
            root = tmp_path / name
            root.mkdir()
            project = (await service.dispatch("project.create", {
                "name": name, "root": str(root), "permission": "read_only",
            }))["project"]
            chat = (await service.dispatch("session.create", {
                "project_id": project["id"], "backend": "ollama", "model": "reviewer",
                "soul_id": soul["id"], "settings": {"tools": True, "token_budget": 15000},
            }))["session"]
            chats.append({"project_id": project["id"], "session_id": chat["id"]})
        first, other = chats
        await service.dispatch("project.update", {"project_id": first["project_id"], "memory": {"note": MEMO}})
        await service.dispatch("session.context.pin", {**first, "request_id": new_id(), "content": PIN})
        source = await turn(service, first["session_id"], "Remember this review procedure.")
        assert reviewer.suggestion["ok"] and not reviewer.suggestion["applied"]
        assert not (await service.dispatch("soul.snapshot", first))["snapshot"]["memory_ids"]
        await service.dispatch("soul.decide", {
            "soul_id": soul["id"], "request_id": new_id(), "decision": "accept",
            "expected_revision": soul["revision"], "proposal_id": reviewer.suggestion["proposal"]["id"],
        })
        record = (await service.dispatch("research.save", {
            "project_id": first["project_id"], "request_id": new_id(),
            "record": {"kind": "hypothesis", "title": "Parcel counts", "body": "Review pending.",
                       "scope": "Harbour", "criteria": "Count parcels", "procedure": "Read the manifest",
                       "limitations": "Single manifest", "status": "open", "assessment": "untested",
                       "accepted": True, "sources": [source], "dependencies": [], "links": []},
        }))["record"]
        switched = await service.dispatch("session.switch", {
            **first, "request_id": new_id(), "backend": "codex", "model": "second-reviewer", "reasoning_effort": "medium",
        })
        assert switched["session"]["id"] == first["session_id"]
        await turn(service, first["session_id"], PROMPT)
        assert LESSON in reviewer.contexts[-1].supplied_context
        assert PIN in reviewer.contexts[-1].supplied_context
        assert reviewer.contexts[-1].project["memory"]["note"] == MEMO

    async with opened(paths) as (service, reviewer):
        current = await service.dispatch("soul.snapshot", first)
        assert current["session"]["backend"] == "codex"
        assert current["session"]["model"] == "second-reviewer"
        assert current["session"]["settings"]["token_budget"] == 15000
        assert current["snapshot"]["soul"]["id"] == soul["id"]
        assert len(current["snapshot"]["memory_ids"]) == 1
        retained = await service.dispatch("research.get", {
            "project_id": first["project_id"], "record_id": record["id"]})
        assert retained["record"] == record
        original = await service.dispatch("research.source.read", {
            "project_id": first["project_id"], "source": source})
        assert original["provenance"]["provider"]["model"] == "reviewer"

        await turn(service, other["session_id"], PROMPT)
        assert CORE in reviewer.contexts[-1].supplied_context
        assert LESSON not in reviewer.contexts[-1].supplied_context
        assert PIN not in reviewer.contexts[-1].supplied_context
        assert "note" not in reviewer.contexts[-1].project["memory"]
        assert not (await service.dispatch("soul.snapshot", other))["snapshot"]["memory_ids"]
        with pytest.raises(KiraError) as error:
            await service.dispatch("research.get", {"project_id": other["project_id"], "record_id": record["id"]})
        assert error.value.code == "NOT_FOUND"

        # A new chat in the same project inherits the project lesson but not the chat pin.
        sibling = (await service.dispatch("session.create", {
            "project_id": first["project_id"], "backend": "ollama", "model": "reviewer",
            "soul_id": soul["id"], "settings": {"tools": True},
        }))["session"]
        await turn(service, sibling["id"], PROMPT)
        assert LESSON in reviewer.contexts[-1].supplied_context
        assert PIN not in reviewer.contexts[-1].supplied_context
        assert reviewer.contexts[-1].project["memory"]["note"] == MEMO

        await turn(service, first["session_id"], PROMPT)
        assert LESSON in reviewer.contexts[-1].supplied_context
        assert PIN in reviewer.contexts[-1].supplied_context
        assert reviewer.contexts[-1].project["memory"]["note"] == MEMO

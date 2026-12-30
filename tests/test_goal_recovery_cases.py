"""Goal admission follows live limits without confusing presentation metadata with permissions."""

import asyncio

import pytest

from test_autonomous_goals import checkpoint, goal_env as goal_env, scope, start_goal, terminal


async def answer(ctx, number):
    await ctx.emit("usage", {"input_tokens": 80, "output_tokens": 20, "total_tokens": 100, "charged_usd": 0.6})
    if number == 1:
        assert (await checkpoint(ctx, summary="First step", next_step="Second step"))["ok"]
    else:
        assert (await checkpoint(ctx, "completed", next_step="", deliverable="Second step finished."))["ok"]
    return {"state": "completed"}


@pytest.mark.parametrize("limit", [{"cost_budget_usd": 0.5}, {"token_budget": 100}])
async def test_resume_rechecks_limit_and_preserves_checkpoint(goal_env, limit):
    service, factory, _, _ = goal_env
    factory.handler = answer
    await service.dispatch("session.configure", scope(goal_env, **limit))
    await start_goal(goal_env)
    state = await terminal(goal_env)
    assert state["status"] == "paused" and state["pause_reason"] == "budget_exceeded"
    assert state["summary"] == "First step" and state["cycle_count"] == 1
    await service.dispatch("goal.resume", scope(goal_env, request_id="still-exhausted"))
    paused = await terminal(goal_env)
    assert paused["status"] == "paused" and paused["last_run_id"] == state["last_run_id"]
    assert len(factory.contexts) == 1
    await service.dispatch("session.configure", scope(goal_env, token_budget=200, cost_budget_usd=1.2))
    await service.dispatch("goal.resume", scope(goal_env, request_id="raised-limit"))
    done = await terminal(goal_env)
    assert done["status"] == "completed" and done["cycle_count"] == 2
    assert "First step" in factory.contexts[1].supplied_context


@pytest.mark.parametrize("change", ["flags", "limit"])
async def test_changes_while_running_are_applied_at_next_admission(goal_env, change):
    service, factory, _, _ = goal_env
    ready, finish = asyncio.Event(), asyncio.Event()

    async def hold(ctx, number):
        ready.set()
        await finish.wait()
        return await answer(ctx, number)

    factory.handler = hold
    await start_goal(goal_env)
    try:
        await asyncio.wait_for(ready.wait(), 5)
        if change == "flags":
            await service.dispatch("session.pin", scope(goal_env, pinned=True))
            await service.dispatch("session.unread", scope(goal_env, unread=True))
        else:
            await service.dispatch("session.configure", scope(goal_env, token_budget=100))
    finally:
        finish.set()
    state = await terminal(goal_env)
    if change == "flags":
        assert state["status"] == "completed" and state["cycle_count"] == 2
    else:
        assert state["status"] == "paused" and state["cycle_count"] == 1
        assert state["pause_reason"] == "budget_exceeded"


async def test_existing_usage_pauses_before_first_run_and_during_account_check(goal_env, monkeypatch):
    service, factory, project, _ = goal_env
    session = (await service.dispatch("session.create", {
        "project_id": project["id"], "backend": "openai_chatgpt", "model": "synthetic-direct-model",
    }))["session"]
    direct = service, factory, project, session
    run, _ = service.store.create_run(session["id"], "prior-turn", "Prior usage")
    service.store.event(run["id"], "usage", {"input_tokens": 70, "output_tokens": 30})
    service.store.event(run["id"], "run.state", {"state": "completed"})
    await service.dispatch("session.configure", scope(direct, token_budget=100))
    paused = (await start_goal(direct))["autonomous"]
    assert paused["status"] == "paused" and paused["pause_reason"] == "budget_exceeded"
    assert paused["cycle_count"] == 0 and paused["run"] is None

    await service.dispatch("session.configure", scope(direct, token_budget=200))
    checking, release = asyncio.Event(), asyncio.Event()

    async def delayed(settings, **kwargs):
        checking.set()
        await release.wait()
        return dict(settings)

    monkeypatch.setattr(service.direct_accounts, "prepare", delayed)
    await service.dispatch("goal.resume", scope(direct, request_id="check-account"))
    try:
        await asyncio.wait_for(checking.wait(), 5)
        await service.dispatch("session.configure", scope(direct, token_budget=100))
    finally:
        release.set()
    again = await terminal(direct)
    assert again["status"] == "paused" and again["pause_reason"] == "budget_exceeded"
    assert again["cycle_count"] == 0 and not factory.contexts


async def test_service_goal_policy_across_all_provider_routes(goal_env):
    from kira.domain.contracts import KiraError
    from kira.domain.providers import PROVIDERS

    service, factory, project, original = goal_env
    managed = {"kira_cloud", "google_cloud", "openrouter", "deepseek_account", "claude_api"}
    for backend in PROVIDERS:
        for enabled in (False, True):
            session = {**original, "backend": backend, "settings": {"tools": enabled}}
            if backend == "deepseek_web" or (not enabled and backend not in managed):
                with pytest.raises(KiraError) as failure:
                    service.goals._binding(project, session)
                assert failure.value.code == "UNSUPPORTED"
            else:
                assert service.goals._binding(project, session)["backend"] == backend
    assert not factory.contexts

"""API project credentials never use the subscription or require network in tests."""
import json
import os

import httpx
import pytest

from kira.backends.openai_api import ASTRA, OpenAIApiAccount, OpenAIApiBackend, catalog
from kira.domain.contracts import KiraError
from test_backends_openai_chatgpt import context, call, terminal, wire, message


@pytest.fixture
def auth(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return OpenAIApiAccount(tmp_path / "private")


def test_credentials_saved_first_then_environment_without_copying_it(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-environment")
    protected = []
    account = OpenAIApiAccount(tmp_path / "private", protected.append)
    assert account.status()["source"] == "environment" and not account.path.exists()
    before = account.identity()
    account.configure("  synthetic-saved  ")
    assert account.identity() != before
    assert "synthetic-environment" not in account.path.read_text()
    assert account.status()["source"] == "saved" and "synthetic" not in json.dumps(account.status())
    assert set(protected[-1]) == {"synthetic-saved", "synthetic-environment"}
    assert OpenAIApiAccount(account.path.parent).effective_api_key() == "synthetic-saved"
    account.configure("")
    assert not account.path.exists() and account.identity() == before


def test_key_rotation_is_atomic_and_refuses_header_injection(auth, monkeypatch):
    auth.configure("original")
    with pytest.raises(KiraError):
        auth.configure("key\r\nUnexpected: injected")
    monkeypatch.setattr(os, "replace", lambda *args: (_ for _ in ()).throw(PermissionError()))
    with pytest.raises(KiraError):
        auth.configure("other")
    assert auth.effective_api_key() == "original"
    assert list(auth.path.parent.iterdir()) == [auth.path]


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink and mode checks")
def test_rejects_linked_or_public_credential_store(auth, tmp_path):
    target = tmp_path / "elsewhere"
    target.write_text("{}")
    auth.path.symlink_to(target)
    with pytest.raises(KiraError):
        OpenAIApiAccount(auth.path.parent)
    auth.path.unlink()
    auth.configure("original")
    auth.path.chmod(0o644)
    with pytest.raises(KiraError):
        OpenAIApiAccount(auth.path.parent)


def test_models_are_not_invented_and_are_filtered_by_surface():
    items = ["gpt-image-2", "text-embedding-3-small", "gpt-realtime-2", "gpt-audio-mini", "gpt-5-search-api",
             "gpt-4o-mini-transcribe", "gpt-4o-mini-tts", "gpt-4.1", "gpt-5.4-nano", "gpt-6.1-sol",
             "ft:gpt-4.1:tenant:custom:a", "gpt-6.3-astra", "gpt-6.3-astra", "gpt-6.3-astra\n"]
    models = catalog({"data": [{"id": name} for name in items]})
    assert [row["id"] for row in models] == [ASTRA, *items[7:11], "gpt-image-2", "gpt-4o-mini-tts"]
    assert models[0]["supported_reasoning_efforts"] == ["low", "medium", "high", "xhigh", "max"]
    assert models[0]["pricing"]["input_per_1m"] == 8 and models[0]["max_input_tokens"] == 922000
    assert models[1]["supported_reasoning_efforts"] == []
    assert models[2]["default_reasoning_effort"] == "none"
    assert "none" not in models[3]["supported_reasoning_efforts"]
    assert catalog({"data": []}) == []


async def test_key_check_contacts_only_the_catalog_and_never_follows_redirects(auth):
    calls = []
    def handler(request):
        calls.append(str(request.url))
        assert request.headers["authorization"] == "Bearer fixture"
        return httpx.Response(307, headers={"location": "https://example.invalid/"})
    backend = OpenAIApiBackend(auth, transport=httpx.MockTransport(handler))
    try:
        assert not (await backend.discover())["available"] and not calls
        auth.configure("fixture")
        assert not (await backend.discover())["available"]
        assert calls == ["https://api.openai.com/v1/models"]
    finally:
        await backend.close()


@pytest.mark.parametrize("model,effort", [(ASTRA, "max"), ("gpt-4.1-mini", None)])
async def test_responses_round_trip_exact_model_store_off_usage_and_tools(auth, tmp_path, model, effort):
    ctx, events, calls = context(tmp_path)
    ctx.session.update(backend="openai_api", model=model, settings={"tools": True})
    if effort:
        ctx.session["settings"]["reasoning_effort"] = effort
    auth.configure("fixture")
    requests = []
    def handler(request):
        assert str(request.url) == "https://api.openai.com/v1/responses"
        body = json.loads(request.content)
        assert body["model"] == model and body["store"] is False
        assert "max_tokens" not in body and "temperature" not in body
        assert not any(t["type"] == "web_search" for t in body["tools"])
        if effort:
            assert body["reasoning"]["effort"] == effort
        else:
            assert "reasoning" not in body and "include" not in body
        requests.append(body)
        output = [call()] if len(requests) == 1 else [message()]
        return wire([terminal(output, {"input_tokens": 40, "output_tokens": 5, "total_tokens": 45,
            "input_tokens_details": {"cached_tokens": 4, "cache_write_tokens": 8,
                                     "cache_write_tokens_details": {"ttl_12h_tokens": 3}}})])
    backend = OpenAIApiBackend(auth, transport=httpx.MockTransport(handler))
    try:
        result = await backend.run(ctx)
        assert result["state"] == "completed" and len(calls) == 1 and len(requests) == 2
        assert "account_id" not in result["outcome"]
        usage = [v for k, v in events if k == "usage"]
        assert len(usage) == 2 and all(u["source"] == "openai_api" and u["model"] == model for u in usage)
        assert usage[0]["cache_creation_input_tokens"] == 8 and usage[0]["cache_creation_12h_input_tokens"] == 3
        assert usage[0]["cached_input_tokens"] == 4
    finally:
        await backend.close()


async def test_no_subscription_fallback_or_key_change_between_calls(auth, tmp_path):
    ctx, _, _ = context(tmp_path)
    ctx.session["model"] = ASTRA
    ctx.session["settings"]["openai_account_id"] = "plan"
    auth.configure("fixture")
    seen = []
    def handler(request):
        seen.append(str(request.url))
        auth.configure("other")
        return wire([terminal([call()])])
    backend = OpenAIApiBackend(auth, transport=httpx.MockTransport(handler))
    try:
        assert (await backend.run(ctx))["state"] == "failed" and not seen
        del ctx.session["settings"]["openai_account_id"]
        assert (await backend.run(ctx))["state"] == "failed" and len(seen) == 1
    finally:
        await backend.close()

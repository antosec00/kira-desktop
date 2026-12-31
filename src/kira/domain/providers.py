"""Provider capability sets shared by the service and the GUI.

Key provider-specific behaviour on these sets instead of repeating literal
provider lists: a provider missing from one copy silently loses a feature.
"""

#: Providers whose turns run inside the service process over HTTP. They own no
#: provider process, so their work ends when the service stops (Kira Local's
#: llama-server belongs to the service itself and stops with it).
IN_PROCESS_BACKENDS = frozenset({"ollama", "openai_chatgpt", "openai_api", "deepseek_account", "deepseek_web",
                                 "google_cloud", "openrouter", "kira_cloud", "openai_compatible",
                                 "kira_local", "claude_api"})

#: Providers that receive Kira's isolated browser and Computer tools.
WEB_BACKENDS = frozenset({"codex", "openai_chatgpt", "openai_api", "ollama", "deepseek_account", "deepseek_web",
                          "claude_code", "google_cloud", "openrouter", "kira_cloud", "openai_compatible",
                          "kira_local", "claude_api"})

#: Providers that can run Team members, and therefore be offered Team delegation.
TEAM_BACKENDS = frozenset({"codex", "openai_chatgpt", "openai_api", "ollama", "deepseek_account",
                           "google_cloud", "openrouter", "kira_cloud"})

#: Provider routes admitted for autonomous goals. A model must also support
#: the Kira tools used to record progress.
GOAL_BACKENDS = frozenset({"codex", "openai_chatgpt", "openai_api", "ollama", "deepseek_account", "claude_code",
                           "google_cloud", "openrouter", "kira_cloud", "openai_compatible",
                           "claude_api", "kira_local"})

#: These adapters normalize the legacy per-chat tools switch at run time.
#: Model capabilities and project permissions are still evaluated separately.
MANAGED_TOOL_BACKENDS = frozenset({"deepseek_account", "deepseek_web", "google_cloud",
                                   "openrouter", "kira_cloud", "claude_api"})


def effective_tools(backend: str, enabled: bool) -> bool:
    return backend in MANAGED_TOOL_BACKENDS or enabled


#: Local model servers whose chat context Kira keeps and compacts before the window fills up
#: (backends/local_context), with the threshold of Settings → Connections.
LOCAL_MODEL_BACKENDS = frozenset({"ollama", "openai_compatible", "kira_local"})

#: Every provider, in the order the interface lists them. OpenRouter (with the
#: person's own key) is always last, never next to Kira Cloud.
PROVIDERS: tuple[str, ...] = ("ollama", "codex", "openai_chatgpt", "openai_api", "deepseek_account", "deepseek_web",
                              "claude_code", "google_cloud", "kira_cloud", "openai_compatible",
                              "kira_local", "claude_api", "openrouter")

#: The service setting that says whether each provider is on. It is the only source of
#: truth: a provider that is off is never contacted, started or admitted by the service.
PROVIDER_SWITCHES: dict[str, str] = {name: f"{name}_enabled" for name in PROVIDERS}

#: Providers that already started off before every provider did (0.41 and earlier):
#: on an upgrade their own setting is kept as it is.
OPT_IN_PROVIDERS: dict[str, str] = {"openai_api": "openai_api_enabled",
                                    "openai_compatible": "openai_compatible_enabled",
                                    "claude_api": "claude_api_enabled",
                                    "kira_local": "kira_local_enabled"}

#: Account actions that only read or change Kira's own files in the profile: allowed
#: while the provider is off, so its address or key can be prepared before turning it on.
LOCAL_WHILE_OFF: dict[str, frozenset[str]] = {
    "openai_api": frozenset({"status", "configure", "logout"}),
    "openai_compatible": frozenset({"status", "configure", "logout"}),
    "claude_api": frozenset({"status", "configure", "logout"}),
}

#: The service methods that reach a provider; a provider that is off answers none of them.
PROVIDER_METHODS = frozenset({"backend.discover", "backend.login", "backend.account", "backend.usage"})


def provider_request_allowed(method: str, params: object, enabled: frozenset[str] | set[str]) -> bool:
    """Whether a request may go to the service, given the providers that are on."""
    if method not in PROVIDER_METHODS or not isinstance(params, dict):
        return True
    backend = params.get("backend")
    if not isinstance(backend, str) or backend not in PROVIDER_SWITCHES or backend in enabled:
        return True
    return method == "backend.account" and params.get("action") in LOCAL_WHILE_OFF.get(backend, ())

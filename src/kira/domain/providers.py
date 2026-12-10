"""Provider capability sets shared by the service and the GUI.

Key provider-specific behaviour on these sets instead of repeating literal
provider lists: a provider missing from one copy silently loses a feature.
"""

#: Providers whose turns run inside the service process over HTTP. They own no
#: provider process, so their work ends when the service stops (Kira Local's
#: llama-server belongs to the service itself and stops with it).
IN_PROCESS_BACKENDS = frozenset({"ollama", "openai_chatgpt", "deepseek_account", "deepseek_web",
                                 "google_cloud", "openrouter", "kira_cloud", "openai_compatible",
                                 "kira_local", "claude_api"})

#: Providers that receive Kira's isolated browser and Computer tools.
WEB_BACKENDS = frozenset({"codex", "openai_chatgpt", "ollama", "deepseek_account", "deepseek_web",
                          "claude_code", "google_cloud", "openrouter", "kira_cloud", "openai_compatible",
                          "kira_local", "claude_api"})

#: Providers that can run Team members, and therefore be offered Team delegation.
TEAM_BACKENDS = frozenset({"codex", "openai_chatgpt", "ollama", "deepseek_account",
                           "google_cloud", "openrouter", "kira_cloud"})

#: Local model servers whose chat context Kira keeps and compacts before the window fills up
#: (backends/local_context), with the threshold of Settings → Connections.
LOCAL_MODEL_BACKENDS = frozenset({"ollama", "openai_compatible", "kira_local"})

#: Optional providers that stay off until the user turns them on, with the service
#: setting that holds the choice (Settings → Connections, or the Hub's button).
OPT_IN_PROVIDERS: dict[str, str] = {"openai_compatible": "openai_compatible_enabled",
                                    "claude_api": "claude_api_enabled"}

"""The on/off switch of every provider, kept by the service.

The service is the only source of truth: a provider that is off is not contacted, not
started and not admitted, whichever client asks (interface, command line, MCP, Team,
Activities, scheduled work). The interface only shows and changes these settings.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from kira.domain.contracts import KiraError
from kira.domain.provider_choice import (SETUP_CHOSEN, SETUP_KEY, SETUP_NEW, SETUP_UPGRADE, SETUP_VALUES,
                                         legacy_disabled_backends)
from kira.domain.providers import LOCAL_WHILE_OFF, OPT_IN_PROVIDERS, PROVIDER_SWITCHES, PROVIDERS

__all__ = ["LOCAL_WHILE_OFF", "OFF_MESSAGE", "OFF_MESSAGES", "ProviderSwitches"]

if TYPE_CHECKING:
    from kira.service.server import Service

#: Sent when a client asks for a provider that is off. Clients translate the code.
OFF_MESSAGE = "This provider is off: turn it on in Kira before using it"

#: The reason given for each provider that is off; the interface translates the code.
OFF_MESSAGES: dict[str, str] = {
    "openai_compatible": "The OpenAI-compatible endpoint is off: turn it on in Settings → Connections.",
    "claude_api": "Claude API is off: turn it on in Settings → Connections.",
    "kira_local": "Kira Local (preview) is off: turn it on in Settings → Connections",
}

_TERMINAL = "('completed','failed','cancelled','interrupted')"


class ProviderSwitches:
    def __init__(self, service: Service) -> None:
        self.service = service

    def enabled(self, backend: str) -> bool:
        flag = PROVIDER_SWITCHES.get(backend)
        return flag is not None and self.service.settings().get(flag) is True

    def require(self, backend: str) -> None:
        """Refuse any use of a provider that is off, before anything is contacted or started."""
        if backend in PROVIDER_SWITCHES and not self.enabled(backend):
            raise KiraError("PROVIDER_DISABLED", OFF_MESSAGES.get(backend, OFF_MESSAGE))

    def initialize(self, fresh: bool) -> str:
        """Record once which providers are on: all off on a new profile, as before on an upgrade.

        Runs at every start before the service accepts requests. A recorded decision is
        kept. Without one, a ``fresh`` profile (no trace of an earlier Kira, checked before
        the database existed) starts with everything off; any other profile keeps the
        providers that Kira 0.41 showed as on. Only missing switches are written, so a
        choice made in this version is never overwritten.
        """
        db = self.service.store.db
        stored = {row[0]: row[1] for row in db.execute("SELECT key, value FROM settings")}
        marker = _decode(stored.get(SETUP_KEY))
        if isinstance(marker, str) and marker in SETUP_VALUES:
            return marker
        if fresh and not stored:
            state = SETUP_NEW
            values = {flag: False for flag in PROVIDER_SWITCHES.values()}
        else:
            state = SETUP_UPGRADE
            disabled = set(legacy_disabled_backends(self.service.paths.config))
            values = {}
            for name in PROVIDERS:
                flag = PROVIDER_SWITCHES[name]
                if flag in stored:
                    # Already set by this version (or an optional provider's own setting):
                    # a provider hidden in the Hub stays off, as the Hub showed it.
                    if name in disabled and _decode(stored[flag]) is True:
                        values[flag] = False
                    continue
                values[flag] = name not in OPT_IN_PROVIDERS and name not in disabled
        db.execute("BEGIN IMMEDIATE")
        try:
            for key, value in {**values, SETUP_KEY: state}.items():
                db.execute("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                           (key, json.dumps(value)))
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        return state

    def setup_after(self, params: dict[str, object]) -> str | None:
        """The decision to record with a settings change: a first provider turned on ends the first start."""
        turned_on = any(params.get(flag) is True for flag in PROVIDER_SWITCHES.values())
        if turned_on and self.service.settings().get(SETUP_KEY) == SETUP_NEW:
            return SETUP_CHOSEN
        return None

    def busy_with(self, backend: str) -> bool:
        """True while work of this provider runs: it cannot be turned off until it ends."""
        db = self.service.store.db
        if db.execute("SELECT 1 FROM runs r JOIN sessions s ON s.id=r.session_id "
                      f"WHERE s.backend=? AND r.state NOT IN {_TERMINAL} LIMIT 1", (backend,)).fetchone():
            return True
        # Maintenance (compaction, branches, context reservations) names no provider: wait for it all.
        return bool(self.service.contexts.tasks or self.service.turn_controls.tasks
                    or db.execute("SELECT 1 FROM direct_context_reservations LIMIT 1").fetchone()
                    or db.execute("SELECT 1 FROM session_forks WHERE status='pending' LIMIT 1").fetchone()
                    or db.execute("SELECT 1 FROM control_processes WHERE state='active' LIMIT 1").fetchone())


def _decode(value: object) -> object:
    if not isinstance(value, str):
        return None
    try:
        return json.loads(value)
    except ValueError:
        return None

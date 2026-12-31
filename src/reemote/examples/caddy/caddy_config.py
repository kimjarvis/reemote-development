# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Install the default Caddyfile with ``caddy.config`` and restore it.

This local wave writes ``:8083`` content to the default
``/etc/caddy/Caddyfile`` path (``path`` omitted) with family-aware ``reload``
and escalation (``sudo`` on Ubuntu and RedHat, ``doas`` on Alpine, where
``reload`` is disabled because it renders ``systemctl``). Custom-path installs,
explicit metadata changes, ``validate=False`` and ``present=False`` are covered
by live scenarios under ``tests/fixtures/live/caddy/config/``.

The wave assumes Caddy is already installed on stock hosts and that non-target
families are skipped (Ubuntu, RedHat and Alpine only; ``caddy.service`` and its
facts stay on the systemd families). It is self-restoring: ``fact`` barriers
record the prior Caddyfile content/metadata and (on systemd hosts) service
state before the install, and restore requests at the end of the deploy put
back the prior file (or remove the file if none existed) and service state.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/caddy/caddy_config.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import (
    is_ubuntu_or_redhat,
    is_ubuntu_or_redhat_or_alpine,
    privilege_kwargs,
)

from reemote import (
    CaddyConfig,
    CaddyServiceEnabled,
    CaddyServiceState,
    File,
    caddy,
    op,
)

DEFAULT_PATH = "/etc/caddy/Caddyfile"
CADDYFILE = ':8083 {\n\trespond "Caddy is running"\n}\n'


def factory() -> Deploy:
    """Build the default Caddyfile install/restore deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat_or_alpine(host):
            return
        content = yield fact(
            CaddyConfig, DEFAULT_PATH, name="Read current default Caddyfile"
        )
        meta = yield fact(File, DEFAULT_PATH, name="Read Caddyfile metadata")
        systemd = is_ubuntu_or_redhat(host)
        state = None
        enabled = None
        if systemd:
            state = yield fact(
                CaddyServiceState, name="Read Caddy service state"
            )
            enabled = yield fact(
                CaddyServiceEnabled, name="Read Caddy service enabled"
            )

        original: tuple[str, str, str, str] | None = None
        if content is not None:
            if isinstance(meta, dict):
                original = (
                    content,
                    str(meta["mode"]),
                    str(meta["user"]),
                    str(meta["group"]),
                )
            else:
                original = (content, "644", "root", "caddy")
        running = state == "active"
        service_enabled = bool(enabled)

        yield op(
            caddy.config,
            name="Install validated default Caddyfile",
            content=CADDYFILE,
            reload=host.family != "Alpine",
            **privilege_kwargs(host.family),
            when=is_ubuntu_or_redhat_or_alpine,
        )

        if original is None:
            yield op(
                caddy.config,
                name="Remove the example default Caddyfile",
                path=DEFAULT_PATH,
                present=False,
                **privilege_kwargs(host.family),
                when=is_ubuntu_or_redhat_or_alpine,
            )
        else:
            orig_content, mode, user, group = original
            yield op(
                caddy.config,
                name="Restore the pre-existing Caddyfile",
                path=DEFAULT_PATH,
                content=orig_content,
                mode=mode,
                user=user,
                group=group,
                validate=True,
                reload=running and systemd,
                **privilege_kwargs(host.family),
                when=is_ubuntu_or_redhat_or_alpine,
            )
        if systemd:
            yield op(
                caddy.service,
                name="Restore caddy.service state",
                service="caddy.service",
                running=running,
                enabled=service_enabled,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )

    return deploy


__all__ = ["factory"]

# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Remove and reinstall the Caddy package with ``caddy.packages``.

This local wave exercises the package-removal lifecycle on Ubuntu and RedHat
hosts: removal with ``present=False``, a second removal that converges as a
no-op, re-installing the snapshotted default Caddyfile so package post-install
hooks never start Caddy on the packaged ``:80`` site, and a reinstall with
``update=True`` so Caddy is present again. Install no-op, ``update=True``
index refresh and ``latest=True`` forms are covered by live scenarios under
``tests/fixtures/live/caddy/packages/``; package removal is excluded from live
fixtures on shared hosts. ``caddy.packages`` picks apt or dnf from the host's
family and raises ``ValueError`` on Alpine, which is skipped.

The wave assumes Caddy and its package manager are already present on stock
hosts, and skips non-Ubuntu/RedHat families before its first fact barrier. It
is self-restoring: ``fact`` barriers record the prior default Caddyfile
content/metadata and systemd service state, and after the lifecycle requests
restore requests ensure the package is installed, restore the prior Caddyfile
(or its absence) and return ``caddy.service`` to its prior running and enabled
state.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/caddy/caddy_packages.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import (
    CaddyConfig,
    CaddyServiceEnabled,
    CaddyServiceState,
    File,
    caddy,
    files,
    op,
)

DEFAULT_PATH = "/etc/caddy/Caddyfile"


def factory() -> Deploy:
    """Build the Caddy removal/reinstall/restore deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        content = yield fact(
            CaddyConfig, DEFAULT_PATH, name="Read current default Caddyfile"
        )
        meta = yield fact(File, DEFAULT_PATH, name="Read Caddyfile metadata")
        state = yield fact(CaddyServiceState, name="Read Caddy service state")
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
            caddy.packages,
            name="Remove Caddy",
            present=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            caddy.packages,
            name="Verify Caddy removal (no-op)",
            present=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        if original is not None:
            orig_content, mode, user, group = original
            yield op(
                files.install,
                name="Preserve the Caddyfile across reinstall",
                content=orig_content,
                dest=DEFAULT_PATH,
                mode=mode,
                user=user,
                group=group,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
        yield op(
            caddy.packages,
            name="Reinstall Caddy",
            update=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

        yield op(
            caddy.packages,
            name="Ensure Caddy installed after example",
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        if original is None:
            yield op(
                caddy.config,
                name="Restore default Caddyfile absence",
                path=DEFAULT_PATH,
                present=False,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
        else:
            orig_content, mode, user, group = original
            yield op(
                caddy.config,
                name="Restore default Caddyfile",
                path=DEFAULT_PATH,
                content=orig_content,
                mode=mode,
                user=user,
                group=group,
                validate=True,
                reload=running,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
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

# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Authenticate Tailscale nodes using an optional auth key from the environment.

Set ``TAILSCALE_AUTH_KEY`` to enroll nodes that are not running. Optional
``TAILSCALE_HOSTNAME``, ``TAILSCALE_LOGIN_SERVER`` and comma-separated
``TAILSCALE_ADVERTISE_TAGS`` are forwarded as initial-authentication options.
The operation reads the normalized status and no-ops for already-running nodes.
For any other node a missing key raises the operation's typed ``OperationError``
during the dry plan rather than waiting for an interactive login, so this wave
does not skip nodes that are not ``Running`` itself; supply a key or run it only
against already-running hosts. A supplied key is uploaded to a private
temporary file, authenticates, and is removed without exposing the secret in
plans or logs.

This local wave assumes Tailscale is already provisioned on its hosts (for
example through the ``reemote.provision.tailscale.provision`` wave); it does
not install it. Every request carries ``when=is_ubuntu_or_redhat_or_alpine`` and
spreads ``privilege_kwargs(host.family)`` from :mod:`reemote.utilities`
(``sudo=True`` on Ubuntu and RedHat, ``doas=True`` on Alpine), so non-target
families are never contacted. Enrollment changes the node's membership in the
tailnet and is not undone by this wave -- there is no inverse for
authentication here; ``present=False`` of the provisioning wave removes the
daemon's local state.

Run it with the ``local`` action::

    TAILSCALE_AUTH_KEY=... uv run reemote local inventory.json examples/tailscale/tailscale_ensure_authenticated.py factory
"""

import os
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import op, tailscale

AUTH_KEY: str | None = os.environ.get("TAILSCALE_AUTH_KEY") or None
HOSTNAME: str | None = os.environ.get("TAILSCALE_HOSTNAME") or None
LOGIN_SERVER: str | None = os.environ.get("TAILSCALE_LOGIN_SERVER") or None
ADVERTISE_TAGS: tuple[str, ...] = tuple(
    tag.strip()
    for tag in os.environ.get("TAILSCALE_ADVERTISE_TAGS", "").split(",")
    if tag.strip()
)


def factory() -> Deploy:
    """Build the Tailscale authentication deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        yield op(
            tailscale.ensure_authenticated,
            name="Authenticate Tailscale node",
            auth_key=AUTH_KEY,
            hostname=HOSTNAME,
            login_server=LOGIN_SERVER,
            advertise_tags=ADVERTISE_TAGS,
            when=is_ubuntu_or_redhat_or_alpine,
            **privilege_kwargs(host.family),
        )

    return deploy


__all__ = ["factory"]

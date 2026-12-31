# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Ensure Tailscale nodes connect and disconnect, twice each.

This local wave sends the first pair of ``tailscale.ensure_connection_state``
requests with ``present=True`` to run ``tailscale up`` only for nodes that are
not running; the second request in the pair is a no-op after the first applies.
The second pair then runs ``tailscale down`` with ``present=False`` for running
nodes and repeats it as a no-op, so both values are demonstrated. This manages
connection state only; it does not authenticate.

Before the pair the wave reads ``TailscaleStatus`` through an elevated fact
barrier. A logged-out node (``NeedsLogin``) would make ``tailscale up`` print a
login URL and wait for a browser, so without ``TAILSCALE_AUTH_KEY`` the wave
returns for that host without contacting it; with a key it authenticates the
node first and re-reads the status, returning if the node is still logged out.
At the end of the same generator it restores each host to its original
connected state: ``present=True`` for a node that was originally ``Running``
and ``present=False`` for any other state. If a failure aborts the wave
partway through, the closing restore step is skipped and the host keeps
whatever state the completed steps left.

The wave assumes Tailscale is already provisioned on its hosts (for example
through the ``reemote.provision.tailscale.provision`` wave); it does not install
it. Every request carries ``when=is_ubuntu_or_redhat_or_alpine`` and spreads
``privilege_kwargs(host.family)`` from :mod:`reemote.utilities` (``sudo=True``
on Ubuntu and RedHat, ``doas=True`` on Alpine). Hosts outside those families
return before the first fact barrier and are never contacted.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/tailscale/tailscale_ensure_connection_state.py factory
"""

import os
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import TailscaleStatus, op, tailscale

# The one backend state whose ``up`` cannot complete on its own. A node that has
# never joined a tailnet has nothing to bring up: the CLI prints a login URL and
# waits for someone to open it in a browser, which over a non-interactive
# connection means the command neither exits nor returns. ``Stopped`` -- the
# state of a node that authenticated and was taken down -- is deliberately not
# in here: ``tailscale up`` reconnects that node by itself.
INTERACTIVE_LOGIN_STATE = "NeedsLogin"

AUTH_KEY: str | None = os.environ.get("TAILSCALE_AUTH_KEY") or None
HOSTNAME: str | None = os.environ.get("TAILSCALE_HOSTNAME") or None
LOGIN_SERVER: str | None = os.environ.get("TAILSCALE_LOGIN_SERVER") or None
ADVERTISE_TAGS: tuple[str, ...] = tuple(
    tag.strip()
    for tag in os.environ.get("TAILSCALE_ADVERTISE_TAGS", "").split(",")
    if tag.strip()
)


def factory() -> Deploy:
    """Build the connect-and-restore Tailscale connection-state deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat_or_alpine(host):
            return
        become = privilege_kwargs(host.family)
        guard = is_ubuntu_or_redhat_or_alpine
        status = yield fact(
            TailscaleStatus,
            name="Read TailscaleStatus (elevated)",
            **become,
        )
        backend_state = str(status.get("backend_state", "Unknown"))
        if backend_state == INTERACTIVE_LOGIN_STATE:
            if AUTH_KEY is None:
                return
            yield op(
                tailscale.ensure_authenticated,
                name="Authenticate Tailscale node",
                auth_key=AUTH_KEY,
                hostname=HOSTNAME,
                login_server=LOGIN_SERVER,
                advertise_tags=ADVERTISE_TAGS,
                when=guard,
                **become,
            )
            status = yield fact(
                TailscaleStatus,
                name="Re-read TailscaleStatus after authentication (elevated)",
                **become,
            )
            backend_state = str(status.get("backend_state", "Unknown"))
            if backend_state == INTERACTIVE_LOGIN_STATE:
                return
        for name in ("Connect Tailscale node", "Connect Tailscale node again"):
            yield op(
                tailscale.ensure_connection_state,
                name=name,
                present=True,
                when=guard,
                **become,
            )
        for name in ("Disconnect Tailscale node", "Disconnect Tailscale node again"):
            yield op(
                tailscale.ensure_connection_state,
                name=name,
                present=False,
                when=guard,
                **become,
            )
        yield op(
            tailscale.ensure_connection_state,
            name="Restore Tailscale connection state",
            present=backend_state == "Running",
            when=guard,
            **become,
        )

    return deploy


__all__ = ["factory"]

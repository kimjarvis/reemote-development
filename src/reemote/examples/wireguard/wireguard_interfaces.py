# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather ``wireguard.WireguardInterfaces`` on Ubuntu, RedHat and Alpine hosts.

This wave yields the public ``WireguardInterfaces`` fact, which runs
``wg show interfaces`` with that family's escalation tool (``sudo`` on Ubuntu
and RedHat, passwordless ``doas`` on Alpine) and returns the active WireGuard
interface names. It demonstrates the elevated interface listing, the one
WireGuard request form not covered by live fixtures under
``tests/fixtures/live/wireguard/``; unprivileged listing and the other public
WireGuard forms are covered there.

Hosts outside the ``Ubuntu``, ``RedHat`` and ``Alpine`` families return before
the fact barrier and are never contacted. The wave assumes the WireGuard
user-space tools are already provisioned on the target hosts (when ``wg`` is
missing the guarded command reports ``[]``) and makes no host changes -- the
fact is read-only and the run is reversible. The result is printed as JSON.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/wireguard/wireguard_interfaces.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import WireguardInterfaces


def factory() -> Deploy:
    """Build the WireGuard interface-listing fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat_or_alpine(host):
            return
        interfaces = yield fact(
            WireguardInterfaces,
            name="Read wireguard.WireguardInterfaces",
            **privilege_kwargs(host.family),
        )
        print(f"== {host.name}: wireguard.WireguardInterfaces ==")
        print(json.dumps(interfaces, indent=2))

    return deploy


__all__ = ["factory"]

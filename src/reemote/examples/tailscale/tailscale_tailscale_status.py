# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather normalized Tailscale daemon and node status from the supported families.

This local wave reads ``TailscaleStatus`` through a ``fact`` barrier on each
host elevated with the family's escalation tool (``sudo`` on Ubuntu and RedHat,
``doas`` on Alpine) via ``privilege_kwargs(host.family)``. The unprivileged read
is covered by the live fixtures under ``tests/fixtures/live/tailscale/`` in the
reemote library repository; the ``su=True`` form needs the inventory entry's
``privilege`` credentials and is not demonstrated here. The results print as
JSON in inventory order. The wave is read-only and every read answers cleanly
(with the logged-out backend state) on a node that was never authenticated.

The wave assumes Tailscale is already provisioned on its hosts (for example
through the ``reemote.provision.tailscale.provision`` wave); it does not install
it. Hosts outside ``Ubuntu``, ``RedHat`` and ``Alpine`` return before the fact
barrier and are never contacted.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/tailscale/tailscale_tailscale_status.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import TailscaleStatus


def factory() -> Deploy:
    """Build the Tailscale status fact wave.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat_or_alpine(host):
            return
        status = yield fact(
            TailscaleStatus,
            name="Read TailscaleStatus (elevated)",
            **privilege_kwargs(host.family),
        )
        print(f"== {host.name}: tailscale.TailscaleStatus (elevated) ==")
        print(json.dumps(status, indent=2))

    return deploy


__all__ = ["factory"]

# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather normalized Tailscale node preferences from the supported families.

This local wave reads ``TailscalePrefs`` through a ``fact`` barrier on each host
elevated with the family's escalation tool (``sudo`` on Ubuntu and RedHat,
``doas`` on Alpine) via ``privilege_kwargs(host.family)``. The read uses
``tailscale debug prefs``; the unprivileged read is covered by the live fixtures
under ``tests/fixtures/live/tailscale/`` in the reemote library repository, and
the ``su=True`` form needs the inventory entry's ``privilege`` credentials and
is not demonstrated here. The preferences print as JSON in inventory order and
the wave changes nothing.

The wave assumes Tailscale is already provisioned on its hosts (for example
through the ``reemote.provision.tailscale.provision`` wave); it does not install
it. Hosts outside ``Ubuntu``, ``RedHat`` and ``Alpine`` return before the fact
barrier and are never contacted.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/tailscale/tailscale_tailscale_prefs.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import TailscalePrefs


def factory() -> Deploy:
    """Build the Tailscale preferences fact wave.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat_or_alpine(host):
            return
        prefs = yield fact(
            TailscalePrefs,
            name="Read TailscalePrefs (elevated)",
            **privilege_kwargs(host.family),
        )
        print(f"== {host.name}: tailscale.TailscalePrefs (elevated) ==")
        print(json.dumps(prefs, indent=2))

    return deploy


__all__ = ["factory"]

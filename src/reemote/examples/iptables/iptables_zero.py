# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Zero the filter table's packet/byte counters on Ubuntu and RedHat hosts.

This local wave drives ``iptables.zero`` through the barrier-aware wave
driver. ``iptables.zero`` is deliberately **stateless** (like
``selinux.restorecon``): counters grow with every packet, so any fact
comparison is stale before the command runs and "already zero" is never
a stable state on a live firewall. Every request yields ``-Z`` and
reports changed -- including the second one. That is the correct
contract for an audit reset, not an idempotence bug. The audit workflow
is: gather ``IptablesRulesOrdered`` (exact ``-x`` counters), zero, let
traffic flow, gather again -- the delta shows which rules actually
match. Pass ``chain=...`` to scope the reset to one chain.

Zeroing touches only counters, never the rule set, so this wave is safe
to run against a live host; the ``IptablesPersistence`` facts (which
compare rules, not counters) stay synced across a zero.

Zeroing counters is genuinely irreversible: the prior packet/byte totals
are not snapshotted and cannot be put back, so this wave deliberately
has no cleanup pass.

The deploy is branch-free, so its request sequence stays identical in
every step. ``iptables -Z`` needs CAP_NET_ADMIN, so every request is
flagged ``sudo=True`` and carries ``when=is_ubuntu_or_redhat``: the
Alpine host has no netfilter, renders a
``[skipped: when guard is_ubuntu_or_redhat]`` line per request and is
never contacted. This wave assumes iptables and ipset are already
provisioned on the target hosts.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/iptables/iptables_zero.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat

from reemote import iptables, op


def factory() -> Deploy:
    """Build the counter-zero deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Zero the filter table's counters twice -- both always change."""
        yield op(
            iptables.zero,
            name="Zero filter table counters",
            table="filter",
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            iptables.zero,
            name="Zero filter table counters (again)",
            table="filter",
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

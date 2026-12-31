# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather the ``firewalld.FirewalldStatus`` fact on real RedHat hosts.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh). The wave reads a single read-only
fact as a ``fact`` barrier and prints each host's raw record with
``json.dumps(..., indent=2)``.

``FirewalldStatus`` is a reemote original: the baseline ships no firewalld
module at all, so every firewalld deploy starts with a manual
``firewall-cmd --state``. The fact answers both halves of the daemon
question in one shell round-trip (``--state`` and ``--version`` behind
echo markers) and keeps two fields -- ``running`` (whether the daemon
answers) and ``version`` (the daemon's version string, e.g. "2.1.1").
The read is two-tier (the module's privilege note): a passwordless
``sudo -n`` retry, then an elevated re-read through the inventory's
configured privilege when the login is denied -- so a refused read no
longer masquerades as ``running=False``. A stopped daemon or a host
without firewalld still reads ``running=False`` with an empty ``version``
(that nonzero answer is real state the wrapper gates to zero, not a
refusal): the fact is how a deploy tells a firewalld host apart from a
bare one before deciding to manage it. The ``version`` field is also the
capability probe -- policies, for example, only exist on firewalld 0.9 and
newer. Live-fixture capture cannot record a primary command for a fact
whose bare ``COMMAND`` runs through the in-shell ``|| sudo -n`` retry
wrapper, so this fact demonstration stays as a wave rather than a live
fixture.

The wave assumes firewalld is already installed on stock RedHat hosts and
makes no changes. Hosts whose static inventory family is not ``RedHat``
return before the fact barrier and are never contacted.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/firewalld/firewalld_firewalld_status.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_redhat

from reemote import FirewalldStatus


def factory() -> Deploy:
    """Build the FirewalldStatus fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Gather firewalld.FirewalldStatus on RedHat hosts and print JSON."""
        if not is_redhat(host):
            return
        status = yield fact(
            FirewalldStatus,
            name="Read firewalld.FirewalldStatus",
        )
        print(f"== {host.name}: firewalld.FirewalldStatus ==")
        print(json.dumps(status, indent=2))

    return deploy


__all__ = ["factory"]

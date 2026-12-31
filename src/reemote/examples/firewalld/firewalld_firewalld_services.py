# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather the ``firewalld.FirewalldServices`` fact on real RedHat hosts.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh). The wave reads a single read-only
fact as a ``fact`` barrier and prints each host's raw records with
``json.dumps(..., indent=2)``.

``FirewalldServices`` is a reemote original (the baseline ships no firewalld
module): one shell round-trip enumerates ``firewall-cmd --get-services``
and runs ``--info-service`` for every name behind echo markers, keeping
each definition's display text, ports, source ports, protocols, helper
modules and destination addresses. Built-in definitions (http, ssh,
dhcpv6-client, ...) and custom ones created with ``firewalld.service``
appear alike -- the fact is how a deploy checks that a custom bundle
exists with the right ports before attaching it to a zone by name with
``firewalld.zone_service``. The ``destination`` field maps address
families to addresses (``{"ipv4": "192.168.1.0/24", "ipv6": "::1"}``);
the parser splits each token on its first colon so an IPv6 address
survives intact.

Service definitions live in the **permanent** configuration only --
firewalld has no runtime service-definition store -- so the fact has no
``permanent`` argument; the runtime sees a definition after a reload.
The read is two-tier (the module's privilege note): a passwordless
``sudo -n`` retry, then an elevated re-read when the login is denied, so a
refusal no longer reads as the empty ``{}``; a stopped daemon still reads
``{}`` (real state, not a refusal). Live-fixture capture cannot record a
primary command for a fact whose bare ``COMMAND`` runs through the
in-shell ``|| sudo -n`` retry wrapper, so this fact demonstration stays as
a wave rather than a live fixture.

The wave assumes firewalld is already installed on stock RedHat hosts and
makes no changes. Hosts whose static inventory family is not ``RedHat``
return before the fact barrier and are never contacted.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/firewalld/firewalld_firewalld_services.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_redhat

from reemote import FirewalldServices


def factory() -> Deploy:
    """Build the FirewalldServices fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Gather firewalld.FirewalldServices on RedHat hosts and print JSON."""
        if not is_redhat(host):
            return
        services = yield fact(
            FirewalldServices,
            name="Read firewalld.FirewalldServices",
        )
        print(f"== {host.name}: firewalld.FirewalldServices ==")
        print(json.dumps(services, indent=2))

    return deploy


__all__ = ["factory"]

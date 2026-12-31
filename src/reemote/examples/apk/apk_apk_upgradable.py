# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather the pending whole-system apk upgrade plan on Alpine hosts.

This local wave yields the public ``ApkUpgradable`` fact, which runs the
read-only ``apk upgrade [flags] --simulate`` command and returns one
JSON-printable ``ApkPackageUpgrade`` dict per planned action. An empty list
means the simulation completed with no package changes. ``None`` means the
output had no ``OK:`` footer, so no complete plan could be parsed.

The wave reads twice: first with the default ``AVAILABLE``, ``NO_CACHE`` and
``NO_SCRIPTS`` flags, then with all three set, inspecting the same flagged
simulation the matching ``apk.upgrade`` request would execute. The fact needs
no privilege escalation and never changes the host. Hosts whose static
inventory family is not ``Alpine`` return before the fact barrier and are never
contacted. ``apk`` ships with Alpine, so this wave assumes it is already
present. Each fact result is printed as JSON.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/apk/apk_apk_upgradable.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_alpine

from reemote import ApkUpgradable

# The default simulation flags (the common upgrade plan).
AVAILABLE = False
NO_CACHE = False
NO_SCRIPTS = False


def factory() -> Deploy:
    """Build the pending-upgrade-plan fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_alpine(host):
            return
        upgradable = yield fact(
            ApkUpgradable,
            AVAILABLE,
            NO_CACHE,
            NO_SCRIPTS,
            name="Read apk.ApkUpgradable (default flags)",
        )
        print(
            f"== {host.name}: apk.ApkUpgradable(available={AVAILABLE}, "
            f"no_cache={NO_CACHE}, no_scripts={NO_SCRIPTS}) =="
        )
        print(json.dumps(upgradable, indent=2))

        # The flagged read exercises --available, --no-cache and --no-scripts
        # on the simulation command, matching the flagged apk.upgrade request.
        upgradable_flagged = yield fact(
            ApkUpgradable,
            True,
            True,
            True,
            name="Read apk.ApkUpgradable (available, no_cache, no_scripts)",
        )
        print(
            f"== {host.name}: apk.ApkUpgradable(available=True, "
            "no_cache=True, no_scripts=True) =="
        )
        print(json.dumps(upgradable_flagged, indent=2))

    return deploy


__all__ = ["factory"]

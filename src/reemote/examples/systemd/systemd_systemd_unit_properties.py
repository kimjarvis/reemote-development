# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather the ``systemd.SystemdUnitProperties`` fact for one unit.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh): the CLI reads and validates the
inventory, then runs the wave's deploy to read the fact and print it.

``SystemdUnitProperties`` is a reemote original: it runs
``systemctl show <unit> --property=Id,Description,LoadState,ActiveState,
SubState,UnitFileState,FragmentPath,MainPID`` and returns the curated
properties as raw strings (``MainPID`` is ``"0"`` for a stopped unit, not an
int). Where ``SystemdServiceState`` reads one property, this reads a useful
subset in one shot. A bare ``UNIT`` name gets ``.service`` appended; the scope
flags stay at their system-scope defaults here.

The fact is read through a ``fact`` barrier and printed as JSON. Hosts whose
static inventory family is not ``Ubuntu`` or ``RedHat`` return before the
barrier and are never contacted. **Host prerequisite.** systemd is the baseline
init system on Ubuntu and RedHat, so this wave assumes it is already present
and does not provision it. The fact is read-only, so the wave changes nothing
on the host.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd/systemd_systemd_unit_properties.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import SystemdUnitProperties

# The unit whose properties to read. A bare name gets ``.service`` appended.
UNIT = "httpd"


def factory() -> Deploy:
    """Build the unit-properties fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        properties = yield fact(
            SystemdUnitProperties,
            UNIT,
            name="Read SystemdUnitProperties",
        )
        print(f"== {host.name}: systemd.SystemdUnitProperties({UNIT}) ==")
        print(json.dumps(properties, indent=2))

    return deploy


__all__ = ["factory"]

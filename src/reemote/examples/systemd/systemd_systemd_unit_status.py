# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather the ``systemd.SystemdUnitStatus`` fact for one unit.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh): the CLI reads and validates the
inventory, then runs the wave's deploy to read the fact and print it.

``SystemdUnitStatus`` is the full companion to ``SystemdUnitProperties``:
values remain raw strings and multiline ``Exec*`` properties keep their
embedded newlines. A bare ``UNIT`` name gets ``.service`` appended. Pass
``user_mode=True`` in the fact barrier for the login user's manager. This is a
manager/runtime fact, so it does not accept ``global_scope``.

The fact is read through a ``fact`` barrier and printed as JSON. Hosts whose
static inventory family is not ``Ubuntu`` or ``RedHat`` return before the
barrier and are never contacted. **Host prerequisite.** systemd is the baseline
init system on Ubuntu and RedHat, so this wave assumes it is already present
and does not provision it. The fact is read-only, so the wave changes nothing
on the host.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd/systemd_systemd_unit_status.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import SystemdUnitStatus

# The unit whose full status to read. A bare name gets ``.service`` appended.
UNIT = "httpd"


def factory() -> Deploy:
    """Build the unit-status fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        statuses = yield fact(
            SystemdUnitStatus,
            UNIT,
            name="Read SystemdUnitStatus",
        )
        print(f"== {host.name}: systemd.SystemdUnitStatus({UNIT}) ==")
        print(json.dumps(statuses, indent=2))

    return deploy


__all__ = ["factory"]

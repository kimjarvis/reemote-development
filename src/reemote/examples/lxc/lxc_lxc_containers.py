# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather the ``lxc.LxcContainers`` fact on Ubuntu and RedHat hosts.

This local wave yields the public ``LxcContainers`` fact under ``sudo=True``,
running ``lxc-ls -f -F NAME,STATE,IPV4,AUTOSTART -1`` and returning a mapping
from each classic LXC container's name to its ``state``, ``ipv4`` address and
``autostart`` flag. Elevation is needed because a system container's runtime
state is read from root-owned files.

The read is elevated and the wave assumes classic LXC (the liblxc tools) is
already installed on the target hosts; it installs nothing itself. Hosts whose
static inventory family is not ``Ubuntu`` or ``RedHat`` return before the fact
barrier and are never contacted (Alpine is skipped because its demo kernel has
no ``bridge`` module). The wave is read-only, makes no host changes, and prints
the fact result as JSON.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/lxc/lxc_lxc_containers.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import LxcContainers


def factory() -> Deploy:
    """Build the container-listing fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        containers = yield fact(
            LxcContainers,
            sudo=True,
            name="Read LxcContainers (sudo)",
        )
        print(f"== {host.name}: lxc.LxcContainers ==")
        print(json.dumps(containers, indent=2))

    return deploy


__all__ = ["factory"]

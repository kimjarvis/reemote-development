# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather the ``lxc.LxcConfigFile`` fact for ``web-01`` on Ubuntu and RedHat hosts.

This local wave first reads ``LxcConfigPath`` under ``sudo=True`` to discover
the host's configured container directory (``lxc.lxcpath``), then feeds that
runtime path into ``LxcConfigFile("web-01", lxc_path, sudo=True)`` to print the
raw text of ``web-01``'s config file. Reading the per-host path first matters
because ``lxc.lxcpath`` is host-specific rather than always ``/var/lib/lxc``.
The raw-content fact returns ``None`` for an absent file and ``""`` for an
empty one, preserving comments and newlines.

Both fact barriers run under ``sudo=True`` because the container directory and
its config file are root-owned, and the wave assumes classic LXC is already
installed and a container named ``web-01`` exists (an absent container simply
reads as ``None``). Hosts whose static inventory family is not ``Ubuntu`` or
``RedHat`` return before the first fact barrier and are never contacted. The
wave is read-only, makes no host changes, and prints the fact result as JSON.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/lxc/lxc_lxc_config_file.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import LxcConfigFile, LxcConfigPath

CONTAINER_NAME = "web-01"


def factory() -> Deploy:
    """Build the container config-file fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        lxc_path = yield fact(
            LxcConfigPath,
            sudo=True,
            name="Read LxcConfigPath (sudo)",
        )
        config_text = yield fact(
            LxcConfigFile,
            CONTAINER_NAME,
            lxc_path,
            sudo=True,
            name=f"Read LxcConfigFile({CONTAINER_NAME!r}, {lxc_path!r})",
        )
        print(f"== {host.name}: lxc.LxcConfigFile({CONTAINER_NAME!r}) ==")
        print(json.dumps(config_text, indent=2))

    return deploy


__all__ = ["factory"]

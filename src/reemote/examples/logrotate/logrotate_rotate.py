# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Force an immediate logrotate run with the system's main configuration.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh): the CLI reads and validates the
inventory, then runs the wave's deploy to plan and apply its request.

``logrotate.rotate`` is intentionally non-idempotent and runs
``logrotate -vf /etc/logrotate.conf``: it rotates eligible logs immediately,
compresses or removes old archives and updates logrotate's default state file.
It is **irreversible** -- there is no cleanup pass and the wave leaves the
rotated logs and updated state in place, so it has none to fake. Review a dry
plan before applying it on any host whose logs should not be rotated.

The wave assumes ``logrotate`` and ``/etc/logrotate.conf`` are already present
(the distribution's ``logrotate`` package supplies both; on stock hosts it is
pre-installed or installed by the logrotate provisioning wave). Requests carry
``when=is_ubuntu_or_redhat_or_alpine`` and run on Ubuntu and RedHat with
``sudo=True`` and on Alpine with ``doas=True``; other families are skipped by
the guard without being contacted. ``logrotate.rotate`` is stateless, so the
wave yields the request once rather than twice for an idempotence check.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/logrotate/logrotate_rotate.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat_or_alpine

from reemote import logrotate, op


def factory() -> Deploy:
    """Build the forced-rotation deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Force one rotation using ``/etc/logrotate.conf`` and default state."""
        yield op(
            logrotate.rotate,
            name="Force logrotate now",
            config_file="/etc/logrotate.conf",
            sudo=host.family != "Alpine",
            doas=host.family == "Alpine",
            when=is_ubuntu_or_redhat_or_alpine,
        )

    return deploy


__all__ = ["factory"]

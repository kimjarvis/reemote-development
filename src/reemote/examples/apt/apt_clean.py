# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Remove every cached apt package file over a real SSH transport.

``apt.clean`` is the equivalent of Ansible's standalone ``clean: yes`` step:
it runs ``apt-get clean``, removing retrieved package files from apt's archives
without uninstalling anything. The operation is stateless, like ``apt.update``
and ``dnf.clean``: it always reports a change when requested, even when the
cache is already empty. Callers that need change-gated cleanup should gate the
request themselves.

Removing the cached packages is irreversible -- apt re-downloads them if a
later operation needs them -- but no packages are uninstalled and the wave
creates no files of its own to clean up. Every request carries
``when=is_ubuntu``, so the Ubuntu guard skips hosts where apt is unavailable
without materializing the request; the wave assumes ``apt`` is already present
on stock Ubuntu hosts.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/apt/apt_clean.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu

from reemote import apt, op


def factory() -> Deploy:
    """Build the cache-clearing deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Clear apt's package cache; the command needs root."""
        yield op(
            apt.clean,
            name="Clear apt package cache",
            sudo=True,
            when=is_ubuntu,
        )

    return deploy


__all__ = ["factory"]

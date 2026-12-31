# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather pending flatpak application updates on Ubuntu and RedHat hosts.

This local wave yields the public ``FlatpakUpdates`` fact for both installation
scopes: the default ``method="system"`` and ``method="user"``. The fact runs
``flatpak remote-ls --<scope> --app --updates --columns=application`` and
parses the one-column table the same way ``FlatpakPackages`` does: the
``Application ID`` header and blank rows are discarded, duplicate IDs are
dropped, and the answer is a bare ``list[str]`` of application IDs that have a
newer commit available from the configured remotes. The ``2>/dev/null || true``
tail means a host with no pending updates, no configured remotes, or no
``flatpak`` at all reads as ``[]`` rather than raising. This is the same fact
``flatpak.packages(..., latest=True)`` and ``flatpak.latest`` read to gate
their update commands, so a converged installation plans no update.

The fact reads need no privilege escalation and never change the host. Hosts
whose static inventory family is not ``Ubuntu`` or ``RedHat`` return before
the fact barrier and are never contacted. This wave assumes flatpak is already
present on the host (neither demo family ships it out of the box). Each fact
result is printed as JSON.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/flatpak/flatpak_flatpak_updates.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import FlatpakUpdates


def factory() -> Deploy:
    """Build the pending-update fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        system_updates = yield fact(
            FlatpakUpdates,
            name="Read flatpak.FlatpakUpdates(method='system')",
        )
        print(f"== {host.name}: flatpak.FlatpakUpdates(method='system') ==")
        print(json.dumps(system_updates, indent=2))
        user_updates = yield fact(
            FlatpakUpdates,
            method="user",
            name="Read flatpak.FlatpakUpdates(method='user')",
        )
        print(f"== {host.name}: flatpak.FlatpakUpdates(method='user') ==")
        print(json.dumps(user_updates, indent=2))

    return deploy


__all__ = ["factory"]

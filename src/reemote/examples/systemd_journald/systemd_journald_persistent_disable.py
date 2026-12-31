# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Disable persistent journal storage with ``systemd_journald.persistent``.

This local wave shows how a deploy switches journald to volatile storage on
Ubuntu and RedHat hosts. It is a usage example, not part of the library.

``systemd_journald.persistent(enabled=False)`` writes a dedicated
``99-reemote-persistent.conf`` containing ``Storage=volatile``, restarts
journald when that configuration changes, and removes ``/var/log/journal``
when it exists. The wave yields the request twice to show convergence: the
second request reads the drop-in, effective storage mode and directory state
back and is a no-op.

This wave is **destructive and irreversible**: disabling persistence runs
``rm -rf -- /var/log/journal``, which deletes every archived journal stored
there. It therefore runs no cleanup pass and does not restore pre-existing
state; enable persistence again with ``systemd_journald_persistent.py`` if the
directory is needed later. The drop-in, restart and directory removal need
root, so the requests are flagged ``sudo=True``. Review the dry-run plan before
applying.

Every request carries ``when=is_ubuntu_or_redhat``, the declarative eligibility
guard from :mod:`reemote.utilities`; hosts outside the ``Ubuntu`` and
``RedHat`` families such as the OpenRC ``Alpine`` host are skipped and never
contacted.

**Host prerequisite.** systemd-journald ships in the baseline ``systemd``
package on Ubuntu and RedHat, so this wave assumes it is already present and
does not provision it.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd_journald/systemd_journald_persistent_disable.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat

from reemote import op, systemd_journald


def factory() -> Deploy:
    """Build the persistent-storage disable deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        yield op(
            systemd_journald.persistent,
            name="Disable persistent journal storage",
            enabled=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd_journald.persistent,
            name="Re-disable persistent journal storage (no-op)",
            enabled=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

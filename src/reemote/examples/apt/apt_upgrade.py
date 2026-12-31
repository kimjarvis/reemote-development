# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Upgrade all apt packages, gated by a dry-run simulation.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's two-phase execution model
over a **real SSH transport** (asyncssh): the CLI reads and validates the
inventory, then runs the wave's deploy to plan and apply its requests.

``apt.upgrade`` mirrors the baseline's ``apt.upgrade``: the
``SimulateOperationWillChange`` fact first runs ``upgrade --dry-run``
(under ``LC_ALL=C`` and the non-interactive prefix) and parses the
``N upgraded, N newly installed, N to remove and N not upgraded.`` summary
line. When every count is zero the operation is a no-op; otherwise it runs
the real ``upgrade`` -- which, unlike ``dist-upgrade``, never installs new
dependencies or removes conflicting packages. A failed simulation (no
summary line) runs the real command anyway, the baseline's fallback. The wave
yields the *same* request twice to show that idempotence across the two
phases: on a machine with pending upgrades the prepare phase plans both as
changes (nothing is sent yet), while the apply phase upgrades on the first
and reports the second as a no-op, because the fresh per-step fact cache
re-simulates against the upgraded state.

Where the baseline's ``apt.upgrade`` also takes an ``auto_remove`` parameter
(appending ``--autoremove`` to the same command), reemote deliberately
drops it in favour of the standalone ``apt.auto_remove`` operation, so
orphaned dependencies can be cleaned up without also performing an upgrade.
This operation never passes ``--autoremove``.

Upgrading writes to the root-owned dpkg database, so the requests are
flagged ``sudo=True`` and the driver elevates their commands. The dry-run
simulation itself needs no root. Upgrading is irreversible -- an applied
upgrade cannot be undone to the older version -- and the wave creates no
files of its own to clean up.

Every request carries ``when=is_ubuntu``: the predicate from
:mod:`reemote.utilities` reads only static inventory data (``host.family``),
so both phases reach the same skip decision. The driver skips a rejected
request without materializing it -- neither the ``upgrade`` command nor the
``SimulateOperationWillChange`` dry-run behind it runs on a non-Ubuntu host --
and plan and log render ``[skipped: when guard is_ubuntu]``. The wave assumes
``apt`` is already present on stock Ubuntu hosts.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/apt/apt_upgrade.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu

from reemote import apt, op


def factory() -> Deploy:
    """Build the upgrade deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Upgrade all packages -- twice, to show idempotence.

        The first request upgrades whatever the simulation proposes; the second
        carries the same arguments and is a no-op in the apply phase once the
        first upgrade left nothing more to do.
        """
        yield op(
            apt.upgrade,
            name="Upgrade apt packages",
            sudo=True,
            when=is_ubuntu,
        )
        yield op(
            apt.upgrade,
            name="Re-run upgrade (no-op)",
            sudo=True,
            when=is_ubuntu,
        )

    return deploy


__all__ = ["factory"]

# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Upgrade all apt packages with dist-upgrade, gated by a dry-run simulation.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's two-phase execution model
over a **real SSH transport** (asyncssh): the CLI reads and validates the
inventory, then runs the wave's deploy to plan and apply its requests.

``apt.dist_upgrade`` mirrors the baseline's ``apt.dist_upgrade``: the
``SimulateOperationWillChange`` fact first runs ``dist-upgrade --dry-run``
(under ``LC_ALL=C`` and the non-interactive prefix) and parses the
``N upgraded, N newly installed, N to remove and N not upgraded.`` summary
line. When every count is zero the operation is a no-op; otherwise it runs
the real ``dist-upgrade`` -- which, unlike a plain ``upgrade``, may also
install new dependencies and remove conflicting packages, all of which the
simulation counts. A failed simulation (no summary line) runs the real
command anyway, the baseline's fallback. The wave yields the *same* request
twice to show that idempotence across the two phases: on a machine with
pending upgrades the prepare phase plans both as changes (nothing is sent
yet), while the apply phase upgrades on the first and reports the second as
a no-op, because the fresh per-step fact cache re-simulates against the
upgraded state.

Where the baseline's ``apt.dist_upgrade`` also takes an ``auto_remove``
parameter (appending ``--autoremove`` to the same command), reemote
deliberately splits that into the standalone ``apt.auto_remove`` operation,
so orphaned dependencies can be cleaned up without also performing an
upgrade. This operation never passes ``--autoremove``.

Upgrading writes to the root-owned dpkg database, so the requests are
flagged ``sudo=True`` and the driver elevates their commands. The dry-run
simulation itself needs no root. Upgrading packages is irreversible -- the
wave creates no files of its own to clean up, but the prior package versions
are not restored.

Every request carries ``when=is_ubuntu``: the predicate from
:mod:`reemote.utilities` reads only static inventory data (``host.family``),
so both phases reach the same skip decision. The driver skips a rejected
request without materializing it -- neither the ``dist-upgrade`` command nor
the ``SimulateOperationWillChange`` dry-run behind it runs on a non-Ubuntu
host -- and plan and log render ``[skipped: when guard is_ubuntu]``. The wave
assumes ``apt`` is already present on stock Ubuntu hosts.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/apt/apt_dist_upgrade.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu

from reemote import apt, op


def factory() -> Deploy:
    """Build the dist-upgrade deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Dist-upgrade all packages -- twice, to show idempotence.

        The first request upgrades whatever the simulation proposes; the second
        carries the same arguments and is a no-op in the apply phase once the
        first upgrade left nothing more to do.
        """
        yield op(
            apt.dist_upgrade,
            name="Dist-upgrade all packages",
            sudo=True,
            when=is_ubuntu,
        )
        yield op(
            apt.dist_upgrade,
            name="Re-run dist-upgrade (no-op)",
            sudo=True,
            when=is_ubuntu,
        )

    return deploy


__all__ = ["factory"]

# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Upgrade all apk packages with a read-only simulation gate.

This wave runs ``apk.upgrade`` requests on Alpine hosts. Before planning the
real command, ``apk.upgrade`` reads the public ``ApkUpgradable`` fact, which
runs ``apk upgrade --simulate``. Action rows mean the upgrade is needed; a
successful ``OK:`` footer with no action rows is a no-op. If the fact returns
``None`` because the simulation has no ``OK`` footer, the operation runs the
real command anyway so apk reports its genuine failure. The default keeps apk's
normal version-selection rules; ``available`` additionally permits
replacements, downgrades and removals, while ``no_cache`` and ``no_scripts``
reach both the simulation and the real command.

The wave yields the default request twice -- in the prepare phase both plan as
changes, while the apply phase upgrades on the first and reports the second as
a no-op once the fresh per-step simulation sees a converged system -- then
reconciles with ``available=True, no_cache=True, no_scripts=True``, which
exercises all three flags on the simulation (normally a no-op after
convergence). The real upgrade carries ``doas=True`` because it writes the
root-owned apk database. Stock Alpine has no ``sudo``; reemote's passwordless
``doas -n`` needs a ``permit nopass`` rule for the login user in
``/etc/doas.conf``. Every request also carries ``when=is_alpine``, a stable
guard over static inventory data, so non-Alpine hosts skip the command without
materializing the request.

A whole-system upgrade is genuinely irreversible: it replaces installed package
versions and there is no cleanup pass that can restore the prior ones. The
wave assumes ``apk`` is already present on the Alpine hosts, which is true of
every stock Alpine system.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/apk/apk_upgrade.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_alpine

from reemote import apk, op


def factory() -> Deploy:
    """Build the upgrade deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Upgrade twice, then exercise the flagged reconciliation form."""
        yield op(apk.upgrade, name="Upgrade apk packages", doas=True, when=is_alpine)
        yield op(
            apk.upgrade,
            name="Re-run apk upgrade (no-op when converged)",
            doas=True,
            when=is_alpine,
        )
        yield op(
            apk.upgrade,
            name="Reconcile with repositories (flagged simulation)",
            available=True,
            no_cache=True,
            no_scripts=True,
            doas=True,
            when=is_alpine,
        )

    return deploy


__all__ = ["factory"]

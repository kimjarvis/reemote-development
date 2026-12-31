# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Hold packages back from upgrades, then release the holds.

This local wave shows how a deploy drives ``apk.hold`` on Alpine hosts through
the barrier-aware wave driver: two read-only ``fact`` barriers tell the deploy
what the host looked like before the run, then the deploy yields the pinning,
release and restore requests the host's state calls for.

``apk.hold`` is the apk counterpart of ``apt.mark`` and a reemote original --
the baseline ships no apk hold. apk has no ``apt-mark`` verb: it keeps a package
out of upgrades by writing a version *constraint* into ``/etc/apk/world``, so
``present=True`` re-adds each name with ``apk add <pkg>=<version>`` to pin it,
while ``present=False`` re-adds the bare ``apk add <pkg>``, rewriting the
world line without a bound. Releasing a hold therefore keeps the package
installed and drops only the pin -- the mirror image of ``apt-mark unhold``.

The ``version`` argument selects what to pin to. Omitted (as for the core
packages below), each name is pinned to its *currently installed* version --
the newest ``ApkInstalledPackages`` reports -- which is the usual "freeze these at what
is on the box now" patch-window move; a name that is not installed cannot be
pinned this way (there is no version to pin to) and is reported rather than
held. Given (as for ``openssl`` below), it is an explicit constraint: a bare
``1.2.3-r0`` is normalized to ``=1.2.3-r0``, while an operator-led ``>=3.0`` or
``<2.0`` is kept as written, and the pin is written whether or not the package
is installed yet.

Idempotence reads the ``ApkHeldPackages`` fact (a list of ``ApkPackageVersion``
entries -- the bare name with the world constraint, operator included, as its
``version``, the ``@tag`` dropped -- parsed from the same
``/etc/apk/world``, looked up by name and compared on the entry's
``version``): a name is held exactly when its
world constraint already matches the wanted pin, so re-running is a no-op and
re-pinning to a *different* version is detected as a change. The wave yields
the request forms live fixtures do not already cover: a tuple holding several
core packages at their installed versions (``busybox`` and ``musl`` together),
a bare-string ``openssl`` pin with an explicit ``>=3.0`` constraint, and a
multi-package release of all three holds. A pair of read-only fact barriers at
the start of the deploy -- ``ApkInstalledPackages`` and ``ApkHeldPackages`` --
tell the deploy what the host looked like: it removes ``openssl`` only when
the example installed it itself, and restores any hold that was already
present before the example's release-all dropped it. The deploy is therefore
self-restoring.

Holding and releasing both write the root-owned apk database and world file,
so every request is flagged ``doas=True`` and the driver elevates its
command. ``doas`` rather than ``sudo`` because the Alpine host has no
``sudo`` installed at all -- ``sudo apk add`` would die with
``sh: sudo: not found`` (exit 127) before reaching ``apk``. ``doas`` is
passwordless here: reemote always runs ``doas -n``, which fails rather than
prompts, so the host must grant the login user a ``permit nopass`` rule in
``/etc/doas.conf`` (see
``examples/core/privilege/privilege_doas.py``); without one the
driver raises ``PrivilegeError``. No target user is named, so each command
sent is a bare ``doas -n apk add ...`` (doas already targets root, so there
is no ``-u``).

Every request also carries ``when=is_alpine``, the declarative eligibility guard (see
``examples/core/composition/composed_when_guard.py``). Two rules make it
deterministic: the predicate reads only **static** inventory data -- ``host.family``,
set by the ``"family"`` key of the inventory entry -- never a mutable fact, and it is a
stable module-level function, so the prepare and apply phases reach the same skip
decision. On a host the guard rejects, the plan and the run log render the step as
``[skipped: when guard is_alpine]`` and none of its commands -- nor the
``ApkHeldPackages`` and ``ApkInstalledPackages`` facts behind them -- is materialized at
all, which is exactly why an apk-native operation must be guarded rather than run blind
on a host without ``apk``. The deploy also returns before its fact barriers on
a non-Alpine host, so a skipped host is never contacted. The shared
``inventory.json`` holds Alpine hosts alongside hosts in other families, so
the run visibly pins and releases on the Alpine hosts and skips every other
one. ``apk`` ships with Alpine, so this wave assumes it is already present.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/apk/apk_hold.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_alpine

from reemote import ApkHeldPackages, ApkInstalledPackages, apk, op

# Core packages to freeze at whatever version is installed now -- pinned with
# no explicit ``version``, so the operation reads each name's installed version
# from ``ApkInstalledPackages``. A tuple, since ``OperationRequest`` kwargs must stay
# hashable. Both are always present on an Alpine box.
HELD_PACKAGES = ("busybox", "musl")

# A single package pinned to an explicit constraint instead of its installed
# version: ``>=3.0`` holds openssl to any 3.x or newer, and the pin is written
# whether or not the package is installed yet (openssl is not installed on the
# demo host, so this also exercises the install-and-pin path). The constraint
# must be satisfiable by the repository: the demo Alpine host ships openssl
# 3.5.x, so the old ``~3.3`` pin failed with "unable to select packages" --
# ``>=3.0`` is satisfied by 3.5.x. Passed as a bare string to show the one-name
# shorthand (the operation normalizes it to a one-item tuple).
PINNED_PACKAGE = "openssl"
PINNED_VERSION = ">=3.0"

# Every name the release direction drops the pin from: the two installed-version
# holds plus the explicit openssl pin. Tuple concatenation keeps it hashable.
ALL_HELD = HELD_PACKAGES + (PINNED_PACKAGE,)


def factory() -> Deploy:
    """Build the hold/release/restore deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_alpine(host):
            return
        installed = yield fact(
            ApkInstalledPackages,
            name="Read ApkInstalledPackages",
        )
        held = yield fact(
            ApkHeldPackages,
            name="Read ApkHeldPackages",
        )
        preinstalled = frozenset(entry["name"] for entry in installed)
        prior_holds = tuple(
            (entry["name"], entry["version"])
            for entry in held
            if entry["name"] in ALL_HELD
        )
        yield op(
            apk.hold,
            name="Hold core packages at their installed versions",
            packages=HELD_PACKAGES,
            doas=True,
            when=is_alpine,
        )
        yield op(
            apk.hold,
            name="Pin openssl to an explicit >=3.0 constraint",
            packages=PINNED_PACKAGE,
            version=PINNED_VERSION,
            doas=True,
            when=is_alpine,
        )
        yield op(
            apk.hold,
            name="Release every hold",
            packages=ALL_HELD,
            present=False,
            doas=True,
            when=is_alpine,
        )
        if PINNED_PACKAGE not in preinstalled:
            yield op(
                apk.packages,
                name="Remove the openssl installed for the explicit pin",
                packages=(PINNED_PACKAGE,),
                present=False,
                doas=True,
                when=is_alpine,
            )
        for name, constraint in prior_holds:
            yield op(
                apk.hold,
                name=f"Restore the prior {name} hold",
                packages=(name,),
                version=constraint,
                doas=True,
                when=is_alpine,
            )

    return deploy


__all__ = ["factory"]

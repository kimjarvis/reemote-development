# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Install packages by name with version-pin idempotence.

This local wave shows how a deploy drives ``apk.packages`` on Alpine hosts
through the barrier-aware wave driver: a ``fact`` barrier reads the installed
packages, then the deploy yields the install, wildcard-pin and removal
requests the host's state calls for.

``apk.packages`` installs (or with ``present=False`` removes) packages by
name -- here two small CLI utilities, the kind of baseline tooling a deploy
ensures on every Alpine machine. It reads the installed versions through the
``ApkInstalledPackages`` fact and installs only what is missing with ``apk add``, so
re-running is a no-op. A name can be pinned as ``<pkg>=<version>``: a pin
counts as present when an installed version satisfies it -- verbatim for a
literal pin (the baseline's ``ensure_packages`` version match), or by
``fnmatch`` for a wildcard pin such as ``curl=8*``, so "any 8.x" converges
on the second pass instead of reinstalling every run (issue #81, mirroring
``apt.packages``' #41 and ``dnf.packages``' #80). apk's own CLI has no glob
syntax, so such a pin is emitted in apk's prefix grammar -- ``apk add
'curl~8'`` -- while the request keeps the ``<pkg>=<version>`` spelling. (A
wildcard whose prefix ends in punctuation, such as ``curl=8.*`` rendering
``curl~8.``, is rejected by apk-tools 3 as an invalid world dependency, hence
the prefix-shaped ``=8*`` spelling.) ``latest=True`` would additionally upgrade
each requested installed, unpinned name with ``apk upgrade <names>`` (the
baseline's legacy blind upgrade of the requested names; a wildcard pin is still
a pin, so it stays out of that set). apk never prompts,
so the commands carry no ``-y`` flag -- unlike
the apt and dnf examples. Where the baseline's ``apk.packages`` also takes
``update`` and ``upgrade`` options that prefix the operation with a
whole-system ``apk update`` / ``apk upgrade``, reemote drops
both from this operation -- use the standalone ``apk.update`` and
``apk.upgrade`` operations instead -- so those keywords are absorbed with
no effect here.

The wave yields the request forms live fixtures do not already cover: a
tuple naming two packages (``htop`` and ``tree``) so one request installs both;
a wildcard pin on ``curl`` together with ``no_cache=True`` and
``no_scripts=True`` (which add ``--no-cache`` and ``--no-scripts``, bypassing
the package cache and skipping post-install triggers and scriptlets, on the
install path and the ``latest`` upgrade path alike), yielded only when ``curl``
was absent from the pre-run snapshot so an already-installed ``curl`` is never
upgraded; and the removal direction with ``present=False`` for the packages the
example installed itself. The deploy opens with a read-only
``ApkInstalledPackages`` fact barrier: its answer tells each host which of the
example's packages were already installed before the run, so the removal
carries only names the example installed itself and the wildcard pin on
``curl`` is skipped if ``curl`` was already present -- anything that was
already installed stays in place and the deploy restores the host before it
finishes.

Installing packages writes to the root-owned apk database, so the requests
are flagged ``doas=True`` and the driver elevates their commands. ``doas``
rather than ``sudo`` because the Alpine host has no ``sudo`` installed at
all -- ``sudo apk add`` would die with ``sh: sudo: not found`` (exit 127)
before reaching ``apk``. ``doas`` is passwordless here: reemote always runs
``doas -n``, which fails rather than prompts, so the host must grant the
login user a ``permit nopass`` rule in ``/etc/doas.conf`` (see
``examples/core/privilege/privilege_doas.py``); without one the
driver raises ``PrivilegeError``. No target user is named, so the command
sent is a bare ``doas -n apk add ...`` (doas already targets root, so there
is no ``-u``).

Every request also carries ``when=is_alpine``, the declarative eligibility guard (see
``examples/core/composition/composed_when_guard.py``). Two rules make it
deterministic: the predicate reads only **static** inventory data -- ``host.family``,
set by the ``"family"`` key of the inventory entry -- never a mutable fact, and it is a
stable module-level function, so both deploy phases reach the same skip
decision. ``when`` is a meta-parameter like ``doas``: captured on the request, never
forwarded to the operation, and skipped by the *driver*, so every host keeps the
identical request schedule (no ``if`` in the deploy body) and each request still
consumes its lockstep slot. On a host the guard rejects, the plan and the run log render
the step as ``[skipped: when guard is_alpine]`` and none of its commands -- nor the
``ApkInstalledPackages`` fact behind it -- is materialized at all, which is exactly why
a package manager's operations must be guarded rather than run blind on a host without
``apk``. The deploy also returns before its fact barrier on a non-Alpine host,
so a skipped host is never contacted. The shared ``inventory.json`` holds
Alpine hosts alongside hosts in other families, so the run visibly installs
and removes on the Alpine hosts and skips every other one. ``apk`` ships with
Alpine, so this wave assumes it is already present.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/apk/apk_packages.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_alpine

from reemote import ApkInstalledPackages, apk, op

# The packages installed together in one request, as a tuple --
# OperationRequest kwargs must stay hashable.
BASELINE_PACKAGES = ("htop", "tree")

# Every package this example may install, so the removal requests can take
# back exactly what was not installed before the run.
EXAMPLE_PACKAGES = ("htop", "tree", "curl")

# A wildcard pin, matched by fnmatch against installed versions and rendered
# as apk's prefix constraint ``curl~8`` on the wire. The literal prefix has no
# trailing dot: apk-tools 3 rejects a prefix ending in punctuation.
WILDCARD_PIN_PACKAGE = "curl=8*"


def factory() -> Deploy:
    """Build the package install/remove deploy.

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
        preinstalled = frozenset(
            entry["name"]
            for entry in installed
            if entry["name"] in EXAMPLE_PACKAGES
        )
        yield op(
            apk.packages,
            name="Install two packages in one request",
            packages=BASELINE_PACKAGES,
            doas=True,
            when=is_alpine,
        )
        if "curl" not in preinstalled:
            yield op(
                apk.packages,
                name="Install with a wildcard pin and modifiers",
                packages=(WILDCARD_PIN_PACKAGE,),
                no_cache=True,
                no_scripts=True,
                doas=True,
                when=is_alpine,
            )
        to_remove = tuple(pkg for pkg in EXAMPLE_PACKAGES if pkg not in preinstalled)
        if to_remove:
            yield op(
                apk.packages,
                name="Remove the packages this example installed",
                packages=to_remove,
                present=False,
                doas=True,
                when=is_alpine,
            )

    return deploy


__all__ = ["factory"]

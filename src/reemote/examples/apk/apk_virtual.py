# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Manage an apk virtual package group: create it, then tear it down.

This local wave shows how a deploy drives ``apk.virtual`` on Alpine hosts
through the barrier-aware wave driver: a ``fact`` barrier reads the world
file, then the deploy yields the create, teardown and restore requests the
host's state calls for.

``apk.virtual`` is a reemote original -- the baseline's ``apk`` namespace ships
only ``upgrade``, ``update`` and ``packages``, with no virtual-group
management. Alpine's ``apk add -t <tag> <packages>`` (``--virtual``) creates a
temporary *virtual package* ``<tag>`` that depends on ``<packages>`` and
records ``<tag>`` in ``/etc/apk/world``; a single ``apk del <tag>`` later
removes the group and the members nothing else needs. This is the classic
Alpine build-dependency pattern: pull a toolchain in for a compile step, then
tear it back out so it does not linger on the finished image -- which is
exactly what this wave demonstrates, creating a ``.build-deps`` group and
then removing it.

Idempotence reads the ``ApkExplicitPackages`` fact (the world names): the
group is present exactly when its tag appears in ``/etc/apk/world``, so
``present=True`` creates it with ``apk add -t`` only when the tag is absent
and ``present=False`` removes it with ``apk del`` only when the tag is
present. The wave covers the two ``packages`` input forms live fixtures do not
already demonstrate: a tuple of members for the multi-member build-deps group
and a bare string for a single-member group. The deploy opens with a read-only
``ApkExplicitPackages`` fact barrier that records which managed tags were
already in the world: a tag the host already carried is left untouched in both
directions (neither created nor removed), because ``ApkExplicitPackages``
reports only world names and not a virtual group's member list, so restoring a
pre-existing group's membership is not possible. Each managed group is created
and then removed, so the teardown also exercises ``present=False`` on an
existing group. The deploy is therefore self-restoring.

Creating and removing both write the root-owned apk database and world file,
so every request is flagged ``doas=True`` and the driver elevates its
command. ``doas`` rather than ``sudo`` because the Alpine host has no
``sudo`` installed at all -- ``sudo apk add -t`` would die with
``sh: sudo: not found`` (exit 127) before reaching ``apk``. ``doas`` is
passwordless here: reemote always runs ``doas -n``, which fails rather than
prompts, so the host must grant the login user a ``permit nopass`` rule in
``/etc/doas.conf`` (see
``examples/core/privilege/privilege_doas.py``); without one the
driver raises ``PrivilegeError``. No target user is named, so each command
sent is a bare ``doas -n apk ...`` (doas already targets root, so there is
no ``-u``).

Every request also carries ``when=is_alpine``, the declarative eligibility guard (see
``examples/core/composition/composed_when_guard.py``). Two rules make it
deterministic: the predicate reads only **static** inventory data -- ``host.family``,
set by the ``"family"`` key of the inventory entry -- never a mutable fact, and it is a
stable module-level function, so both deploy phases reach the same skip
decision. On a host the guard rejects, the plan and the run log render the step as
``[skipped: when guard is_alpine]`` and none of its commands -- nor the
``ApkExplicitPackages`` fact behind them, the world read -- is materialized at all,
which is exactly why an apk-native operation must be guarded rather than run blind on a
host without ``apk``. The deploy also returns before its fact barrier on a
non-Alpine host, so a skipped host is never contacted. The shared
``inventory.json`` holds Alpine hosts alongside hosts in other families, so
the run visibly creates and removes the groups on the Alpine hosts and skips
every other one. ``apk`` ships with Alpine, so this wave assumes it is already
present and makes no other host changes.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/apk/apk_virtual.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_alpine

from reemote import ApkExplicitPackages, apk, op

# The virtual group's tag -- the name apk records in ``/etc/apk/world``. A
# leading dot is the Alpine convention for a temporary group (here the build
# toolchain a compile step wraps itself in).
VIRTUAL_TAG = ".build-deps"

# A second, single-member group whose member is passed as a bare string.
SINGLE_TAG = ".single-dep"
SINGLE_PACKAGE = "tree"

# The tags this example manages; a tag already present in the pre-run world
# snapshot is left untouched.
MANAGED_TAGS = (VIRTUAL_TAG, SINGLE_TAG)

# The member packages the virtual group depends on, as a tuple --
# OperationRequest kwargs must stay hashable. A *lightweight* but genuine
# compile toolchain: tcc (the Tiny C
# Compiler, ~25 KiB installed) plus the musl C headers and make. The full gcc
# toolchain is deliberately not used -- gcc alone is ~159 MiB installed and
# does not fit the small demo Alpine host's disk (the earlier ``gcc`` member
# failed with "No space left on device") -- while tcc + musl-dev + make really
# can compile C, so the create-then-tear-down pattern is demonstrated for real
# within the host's free space.
BUILD_DEPS = ("tcc", "musl-dev", "make")


def factory() -> Deploy:
    """Build the virtual-group deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_alpine(host):
            return
        entries = yield fact(
            ApkExplicitPackages,
            name="Read ApkExplicitPackages (world names)",
        )
        preexisting = frozenset(
            entry["name"] for entry in entries if entry["name"] in MANAGED_TAGS
        )
        if VIRTUAL_TAG not in preexisting:
            yield op(
                apk.virtual,
                name="Create build-deps virtual group",
                tag=VIRTUAL_TAG,
                packages=BUILD_DEPS,
                doas=True,
                when=is_alpine,
            )
        if SINGLE_TAG not in preexisting:
            yield op(
                apk.virtual,
                name="Create single-member virtual group (bare string)",
                tag=SINGLE_TAG,
                packages=SINGLE_PACKAGE,
                doas=True,
                when=is_alpine,
            )
        if VIRTUAL_TAG not in preexisting:
            yield op(
                apk.virtual,
                name="Remove build-deps virtual group",
                tag=VIRTUAL_TAG,
                present=False,
                doas=True,
                when=is_alpine,
            )
        if SINGLE_TAG not in preexisting:
            yield op(
                apk.virtual,
                name="Remove single-member virtual group",
                tag=SINGLE_TAG,
                present=False,
                doas=True,
                when=is_alpine,
            )

    return deploy


__all__ = ["factory"]

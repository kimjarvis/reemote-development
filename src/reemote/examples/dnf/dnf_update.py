# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Update every dnf package on the hosts, non-idempotently.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh): the CLI reads and validates the
inventory, then runs the wave's deploy to plan and apply its request.

``dnf.update`` runs ``dnf update -y`` over every installed package, bringing
the whole system up to date. Like the baseline's ``dnf.update`` it is
**non-idempotent**: it reads no fact -- there is no cheap way to tell whether
any package actually has a pending upgrade -- so it always reports a change
and always runs, and dnf is itself a no-op when the system is already up to
date. That is why this wave yields the request once rather than twice for an
idempotence demonstration: there is no state to converge on, so the dry-run
plan and the apply log report the very same single change.

The wave assumes ``dnf`` is already present on stock RedHat hosts (which ship
``dnf`` and ``rpm`` in their baseline image). ``dnf.update`` upgrades the
whole system and is irreversible -- there is no inverse that restores
superseded package versions -- so the wave has no cleanup pass and leaves the
eligible hosts updated.

Updating the whole system needs root, so the request is flagged ``sudo=True``
and the driver elevates its ``dnf update -y`` command (rendered in the apply
log as ``sudo dnf update -y``).

The request also carries ``when=is_redhat``, the declarative eligibility
guard from :mod:`reemote.utilities` (see
``examples/core/composition/composed_when_guard.py``). The predicate reads
only **static** inventory data -- ``host.family``, set by the ``"family"``
key of the inventory entry -- and is a stable module-level function. The
driver skips a rejected request without materializing it, so no ``dnf``
command reaches a host without the binary, and plan and log render the step
as ``[skipped: when guard is_redhat]`` in its lockstep slot. The shared
inventory holds RedHat-family hosts alongside hosts in other families, so the
run visibly updates the RedHat hosts and skips every other one.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/dnf/dnf_update.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_redhat

from reemote import dnf, op


def factory() -> Deploy:
    """Build the whole-system update deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Update every package on the host.

        ``dnf.update`` reads no fact, so this single request is planned --
        and applied -- as a change on every eligible host regardless of its
        state. Updating the whole system needs root, so the request is
        flagged ``sudo=True`` and the driver elevates its ``dnf update -y``
        command over SSH.
        """
        yield op(
            dnf.update,
            name="Update all packages",
            sudo=True,
            when=is_redhat,
        )

    return deploy


__all__ = ["factory"]

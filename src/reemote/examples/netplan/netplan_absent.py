# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Stage a netplan drop-in and remove it twice with ``netplan.absent``.

This is a local wave the ``reemote local`` action drives through reemote's
barrier-aware wave driver over a **real SSH transport**: the CLI reads and
validates the inventory, then applies each yielded request before pulling the
next. It demonstrates staging a drop-in and yielding the same removal twice so
both the change and the no-op appear in one sequence -- a form a
single-operation live fixture cannot express. Single removals and the other
netplan facts and operations are covered by ``tests/fixtures/live/netplan/``.

``netplan.absent`` is gated by the same ``NetplanFile`` fact ``netplan.config``
writes against, and that fact's elevated tier is what makes the gate honest: a
``0600`` root-owned file the login user cannot open is still *seen* and
removed, while a genuinely missing file yields nothing at all. Removal is a
plain ``rm -f`` -- the spool pattern is for writing, not deleting -- and
whole-file removal is the operation's only job, so ``config`` has no
``present`` flag.

The wave stages ``/etc/netplan/99-reemote-absent-demo.yaml``, deletes it and
asks for the deletion again. Because the wave driver materializes each request
against a fresh per-step ``NetplanFile`` read, the first removal reports a
change and the second is a guaranteed no-op. The drop-in is removed by the
wave's own request sequence before the run finishes, so nothing is left behind
on a clean run; there is no separate cleanup pass, so a failure partway through
leaves earlier steps in place. Staging uses ``validate=False`` so the drop-in is
never rendered into ``/run``. Removal withdraws the file, not its effect on the
running stack -- a deploy retiring a real interface config follows removal with
its own ``netplan.apply`` request.

Every request is flagged ``sudo=True`` and carries ``when=is_ubuntu``: the
predicate from :mod:`reemote.utilities` reads only static ``host.family``, so
the driver skips a non-Ubuntu host without materializing its commands and
renders ``[skipped: when guard is_ubuntu]``. netplan is Ubuntu-only here (RedHat
EPEL support was dropped, and Alpine has no netplan package); the wave assumes
the base-image ``netplan.io`` package is already present on stock Ubuntu hosts
and does not provision it.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/netplan/netplan_absent.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu

from reemote import netplan, op

PATH = "/etc/netplan/99-reemote-absent-demo.yaml"
CONTENT = "network:\n  version: 2\n"


def factory() -> Deploy:
    """Build the stage, remove and no-op remove deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Yield one staging write, then two removals (the second a no-op)."""
        yield op(
            netplan.config,
            name="Stage the drop-in to retire",
            path=PATH,
            content=CONTENT,
            validate=False,
            sudo=True,
            when=is_ubuntu,
        )
        yield op(
            netplan.absent,
            name="Remove the drop-in",
            path=PATH,
            sudo=True,
            when=is_ubuntu,
        )
        yield op(
            netplan.absent,
            name="Re-remove the drop-in (no-op)",
            path=PATH,
            sudo=True,
            when=is_ubuntu,
        )

    return deploy


__all__ = ["factory"]

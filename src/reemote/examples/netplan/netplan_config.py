# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Write a netplan drop-in twice with ``netplan.config`` and remove it again.

This is a local wave the ``reemote local`` action drives through reemote's
barrier-aware wave driver over a **real SSH transport**: the CLI reads and
validates the inventory, then applies each yielded request before pulling the
next. It demonstrates the repeated-request sequence a single-operation live
fixture cannot express; single writes, metadata overrides and the four netplan
facts are covered by the live scenarios under ``tests/fixtures/live/netplan/``.

``netplan.config`` holds the *whole file*: the ``content`` string is written
verbatim, so a dict or template is dumped/rendered control-side (the base
library imports no YAML or template library, and ``op()`` rejects unhashable
arguments anyway). Idempotence is a whole-file text comparison against the
``NetplanFile`` fact, whose elevated tier can read a ``0600`` root-owned file
the login user cannot open. The write is the spool-and-install pair: an
**unprivileged** scp lands the text in a dest-derived ``/tmp`` directory, then
an **elevated** ``sh -c`` installs it ``0600`` root:root (``mode``/``user``/
``group`` override that) and removes the spool directory.

The wave yields the same write request twice. Because the wave driver
materializes each request against a fresh per-step fact cache after the
previous step has run, the first write installs the file and the second reports
a genuine no-op. A trailing ``netplan.absent`` request then removes the staged
drop-in, so on a clean run the host returns to its prior state. The restoration
rides the wave's own request sequence -- there is no separate cleanup pass, so
a failure partway through leaves the earlier steps in place. Both writes pass
``validate=False``: the default ``netplan generate`` step would render the
drop-in into ``/run``, which a later removal does not undo. A real deploy
should keep the default validation and follow the write with its own
``netplan.apply`` request.

The requests are flagged ``sudo=True`` because installing under ``/etc/netplan``
and removing from it need root, and every request carries ``when=is_ubuntu``:
the predicate from :mod:`reemote.utilities` reads only static ``host.family``,
so the driver skips a non-Ubuntu host without materializing its commands and
renders ``[skipped: when guard is_ubuntu]``. netplan is Ubuntu's own network
configuration generator (RedHat EPEL support was dropped, and Alpine has no
netplan package); the wave assumes the base-image ``netplan.io`` package is
already present on stock Ubuntu hosts and does not provision it. The staged
drop-in declares no interfaces and is never generated or applied, so it
changes no address, route or name server on the running stack.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/netplan/netplan_config.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu

from reemote import netplan, op

# A drop-in declaring only ``network: version: 2`` touches no interface, address
# or route -- which is what makes staging it safe on a shared host.
PATH = "/etc/netplan/99-reemote-example.yaml"
CONTENT = "network:\n  version: 2\n"


def factory() -> Deploy:
    """Build the repeated-write and restore deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Yield the identical write twice, then remove the staged drop-in.

        The first write installs the file, the second is a no-op through the
        fresh per-step ``NetplanFile`` read, and the trailing ``absent``
        restores the host on a clean run.
        """
        yield op(
            netplan.config,
            name="Install netplan drop-in",
            path=PATH,
            content=CONTENT,
            validate=False,
            sudo=True,
            when=is_ubuntu,
        )
        yield op(
            netplan.config,
            name="Re-install netplan drop-in (no-op)",
            path=PATH,
            content=CONTENT,
            validate=False,
            sudo=True,
            when=is_ubuntu,
        )
        yield op(
            netplan.absent,
            name="Remove netplan drop-in (restore host)",
            path=PATH,
            sudo=True,
            when=is_ubuntu,
        )

    return deploy


__all__ = ["factory"]

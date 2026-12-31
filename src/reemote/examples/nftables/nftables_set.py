# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Replace a changed nftables set definition and remove the set.

This local wave is driven by the ``reemote local`` action through reemote's
barrier-aware wave driver over a real SSH transport. Set creation (default
``ipv4_addr``, ``interval`` flag, ``ipv6_addr`` type and initial ``timeout``) is
covered by live scenarios under ``tests/fixtures/live/nftables/set/``. This wave
keeps only changing an existing set's definition (``timeout`` from ``1h`` to
``30m``, which atomically deletes and re-adds only that set) and removing a set
with ``present=False``. These forms are not in the promoted live corpus because
``NftablesSets`` is tuple-keyed and the live harness's JSON round-trip
stringifies tuple keys before offline differential replay.

The wave stages the dedicated ``reemote_set_demo`` table and the ``expiring``
set itself, exercises the definition replacement and removal, and finishes by
removing the demo table with ``present=False``. On a clean run nothing is left
behind; there is no separate cleanup pass, so a failure partway through leaves
earlier steps in place until the wave is re-run or the table removed by hand.

Every request spreads ``privilege_kwargs(host.family)`` from
:mod:`reemote.utilities` (``sudo=True`` on Ubuntu and RedHat, ``doas=True`` on
Alpine) and carries ``when=is_ubuntu_or_redhat_or_alpine``, which reads only
static ``host.family`` so any other inventory family is skipped without
materializing commands. The wave assumes nftables is already installed and
running on stock hosts and does not provision it.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/nftables/nftables_set.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import nftables, op

DEMO_TABLE = "reemote_set_demo"


def factory() -> Deploy:
    """Build the set definition replace/remove deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Replace a timed set's definition, then remove set and table."""
        become = privilege_kwargs(host.family)
        guard = is_ubuntu_or_redhat_or_alpine
        yield op(
            nftables.table,
            name="Ensure demo table",
            table_name=DEMO_TABLE,
            when=guard,
            **become,
        )
        yield op(
            nftables.set,
            name="Ensure expiring set",
            set_name="expiring",
            table=DEMO_TABLE,
            timeout="1h",
            when=guard,
            **become,
        )
        yield op(
            nftables.set,
            name="Replace expiring set with a shorter timeout",
            set_name="expiring",
            table=DEMO_TABLE,
            timeout="30m",
            when=guard,
            **become,
        )
        yield op(
            nftables.set,
            name="Remove expiring set",
            set_name="expiring",
            table=DEMO_TABLE,
            present=False,
            when=guard,
            **become,
        )
        yield op(
            nftables.table,
            name="Remove demo table (inline cleanup)",
            table_name=DEMO_TABLE,
            present=False,
            when=guard,
            **become,
        )

    return deploy


__all__ = ["factory"]

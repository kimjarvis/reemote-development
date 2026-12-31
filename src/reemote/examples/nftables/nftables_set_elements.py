# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Shrink and merge nftables set membership without replacing the set.

This local wave is driven by the ``reemote local`` action through reemote's
barrier-aware wave driver over a real SSH transport. Initial membership
additions are covered by a live scenario under
``tests/fixtures/live/nftables/set_elements/``. This wave keeps only
reconciliation against an already-populated set: shrinking exclusively to
``192.0.2.0/24`` (deleting ``10.0.0.0/8``), adding a range with
``exclusive=False`` so existing members are kept, and a final ``exclusive=True``
request that adds and deletes members in one batched transaction. These forms
are not in the promoted live corpus because ``NftablesSets`` is tuple-keyed and
the live harness's JSON round-trip stringifies tuple keys before offline
differential replay.

The wave stages the dedicated ``reemote_set_elements_demo`` table, the interval
``trusted`` set and its initial members itself, runs the three membership
reconciliations, and finishes by removing the demo table with ``present=False``
(which removes its sets too). On a clean run nothing is left behind; there is no
separate cleanup pass, so a failure partway through leaves earlier steps in
place until the wave is re-run or the table removed by hand.

Every request spreads ``privilege_kwargs(host.family)`` from
:mod:`reemote.utilities` (``sudo=True`` on Ubuntu and RedHat, ``doas=True`` on
Alpine) and carries ``when=is_ubuntu_or_redhat_or_alpine``, which reads only
static ``host.family`` so any other inventory family is skipped without
materializing commands. The wave assumes nftables is already installed and
running on stock hosts and does not provision it.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/nftables/nftables_set_elements.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import nftables, op

DEMO_TABLE = "reemote_set_elements_demo"


def factory() -> Deploy:
    """Build the set membership reconciliation deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Shrink exclusively, merge non-exclusively, batch and clean up."""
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
            name="Ensure trusted set",
            set_name="trusted",
            table=DEMO_TABLE,
            set_type="ipv4_addr",
            flags=("interval",),
            when=guard,
            **become,
        )
        yield op(
            nftables.set_elements,
            name="Seed initial members",
            set_name="trusted",
            table=DEMO_TABLE,
            elements=("10.0.0.0/8", "192.0.2.0/24"),
            when=guard,
            **become,
        )
        yield op(
            nftables.set_elements,
            name="Shrink trusted members exclusively",
            set_name="trusted",
            table=DEMO_TABLE,
            elements=("192.0.2.0/24",),
            exclusive=True,
            when=guard,
            **become,
        )
        yield op(
            nftables.set_elements,
            name="Add a member without removing existing ones",
            set_name="trusted",
            table=DEMO_TABLE,
            elements=("198.51.100.0/24",),
            exclusive=False,
            when=guard,
            **become,
        )
        yield op(
            nftables.set_elements,
            name="Add and delete trusted members in one transaction",
            set_name="trusted",
            table=DEMO_TABLE,
            elements=("10.0.0.0/8", "192.0.2.0/24"),
            exclusive=True,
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

# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Reconcile nftables chain policy and priority drift, then remove it.

This local wave is driven by the ``reemote local`` action through reemote's
barrier-aware wave driver over a real SSH transport. Base and regular chain
creation, named/numeric priorities and pass-2 convergence are covered by live
scenarios under ``tests/fixtures/live/nftables/chain/``. This wave keeps only
the uncovered reconciliation paths on ``forward_demo``: an in-place ``policy``
change (``accept`` -> ``drop`` -> ``accept`` via ``nft chain`` so the chain and
its rules are not recreated), a priority change from ``filter`` to ``mangle``
that forces an atomic delete-and-add replacement, and ``present=False``
removal. These forms are not in the promoted live corpus because
``NftablesChains`` is tuple-keyed and the live harness's JSON round-trip
stringifies tuple keys before offline differential replay.

The forward hook is chosen deliberately: a brief drop policy there cannot cut
the SSH session, whereas an input-hook drop would lock the run out of the host.

The wave stages its own demo table and chain before exercising those drift
paths, removes ``forward_demo`` and finally removes the dedicated
``reemote_chain_demo`` table with ``present=False``. On a clean run the host is
left with no demo objects; there is no separate cleanup pass, so a failure
partway through leaves earlier steps in place until the wave is re-run or the
table removed by hand.

Every request spreads ``privilege_kwargs(host.family)`` from
:mod:`reemote.utilities` (``sudo=True`` on Ubuntu and RedHat, ``doas=True`` on
Alpine) and carries ``when=is_ubuntu_or_redhat_or_alpine``, which reads only
static ``host.family`` so any other inventory family is skipped without
materializing commands. The wave assumes nftables is already installed and
running on stock hosts and does not provision it.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/nftables/nftables_chain.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import nftables, op

DEMO_TABLE = "reemote_chain_demo"


def factory() -> Deploy:
    """Build the chain policy/priority reconciliation deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Reconcile policy and priority drift, then remove chain and table."""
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
            nftables.chain,
            name="Ensure forward demo chain",
            chain_name="forward_demo",
            table=DEMO_TABLE,
            chain_type="filter",
            hook="forward",
            priority="filter",
            policy="accept",
            when=guard,
            **become,
        )
        yield op(
            nftables.chain,
            name="Drop forward demo policy in place",
            chain_name="forward_demo",
            table=DEMO_TABLE,
            chain_type="filter",
            hook="forward",
            priority="filter",
            policy="drop",
            when=guard,
            **become,
        )
        yield op(
            nftables.chain,
            name="Restore forward demo policy in place",
            chain_name="forward_demo",
            table=DEMO_TABLE,
            chain_type="filter",
            hook="forward",
            priority="filter",
            policy="accept",
            when=guard,
            **become,
        )
        yield op(
            nftables.chain,
            name="Change forward demo priority with atomic replace",
            chain_name="forward_demo",
            table=DEMO_TABLE,
            chain_type="filter",
            hook="forward",
            priority="mangle",
            policy="accept",
            when=guard,
            **become,
        )
        yield op(
            nftables.chain,
            name="Remove forward demo chain",
            chain_name="forward_demo",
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

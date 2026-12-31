# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Remove nftables tables with ``present=False`` in two families.

This local wave is driven by the ``reemote local`` action through reemote's
barrier-aware wave driver over a real SSH transport. It keeps only what the
promoted live scenarios do not already demonstrate: ``nftables.table`` with
``present=False`` for a dedicated ``inet`` table and for a non-default
``family="ip"`` table, plus a repeat removal that converges to an already-absent
no-op. Table creation and pass-2 convergence are covered by live scenarios
under ``tests/fixtures/live/nftables/table/``. Removal itself is not in the
promoted live corpus because ``NftablesTables`` keys its result by tuples and
the live harness's JSON round-trip stringifies those keys before offline
differential replay.

The wave first ensures the two dedicated tables (``reemote_demo`` in the default
``inet`` family and ``reemote_demo_ip`` in ``ip``) so the removals have real
state to retire, then removes both with ``present=False`` and removes
``reemote_demo`` a second time. On a clean run nothing is left behind: the
wave's own request sequence restores the pre-run table set. There is no
separate cleanup pass, so a failure partway through leaves the dedicated
tables in place until re-run or manual removal.

Every request spreads ``privilege_kwargs(host.family)`` from
:mod:`reemote.utilities` (``sudo=True`` on Ubuntu and RedHat, ``doas=True`` on
Alpine) and carries ``when=is_ubuntu_or_redhat_or_alpine``, which reads only
static ``host.family`` so any other inventory family is skipped without
materializing commands. nftables is supported on all three reemote families;
the wave assumes nftables is already installed and running on stock hosts and
does not provision it.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/nftables/nftables_table.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import nftables, op

DEMO_TABLE = "reemote_demo"
IP_TABLE = "reemote_demo_ip"


def factory() -> Deploy:
    """Build the stage-then-remove table deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Stage two demo tables, then remove them (one twice)."""
        become = privilege_kwargs(host.family)
        yield op(
            nftables.table,
            name="Ensure inet demo table",
            table_name=DEMO_TABLE,
            when=is_ubuntu_or_redhat_or_alpine,
            **become,
        )
        yield op(
            nftables.table,
            name="Ensure IPv4-family demo table",
            table_name=IP_TABLE,
            family="ip",
            when=is_ubuntu_or_redhat_or_alpine,
            **become,
        )
        yield op(
            nftables.table,
            name="Remove demo table",
            table_name=DEMO_TABLE,
            present=False,
            when=is_ubuntu_or_redhat_or_alpine,
            **become,
        )
        yield op(
            nftables.table,
            name="Remove IPv4-family demo table",
            table_name=IP_TABLE,
            family="ip",
            present=False,
            when=is_ubuntu_or_redhat_or_alpine,
            **become,
        )
        yield op(
            nftables.table,
            name="Re-remove demo table (already absent no-op)",
            table_name=DEMO_TABLE,
            present=False,
            when=is_ubuntu_or_redhat_or_alpine,
            **become,
        )

    return deploy


__all__ = ["factory"]

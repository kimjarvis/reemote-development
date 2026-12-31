# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Refresh apk repository indexes as a standalone, stateless operation.

This wave runs ``apk.update`` on Alpine hosts. Unlike ``apk.packages`` or the
simulation-gated ``apk.upgrade``, ``apk.update`` has no idempotence gate. Every
invocation yields ``apk update`` and reports a change, so a repeat also
refreshes the indexes. The wave yields the same default refresh request twice
to demonstrate that stateless behavior rather than convergence, which live
fixtures (single-pass only) do not cover. Sequence a refresh before package
operations when newly published repository metadata is required; it is not an
implicit prefix of either operation.

The requests carry ``doas=True`` because apk writes the root-owned package
cache. Stock Alpine has no ``sudo``; reemote's passwordless ``doas -n`` needs a
``permit nopass`` rule for the login user in ``/etc/doas.conf``. Every request
also carries ``when=is_alpine``, a stable guard over static inventory data, so
non-Alpine hosts skip the command without materializing the request. There is
no prior state to restore and no cleanup pass: the refresh only updates the
repository indexes. The wave assumes ``apk`` is already present on the Alpine
hosts, which is true of every stock Alpine system.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/apk/apk_update.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_alpine

from reemote import apk, op


def factory() -> Deploy:
    """Build the repository-index refresh deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Refresh indexes with the default flags, then repeat identically."""
        yield op(
            apk.update,
            name="Refresh apk indexes",
            doas=True,
            when=is_alpine,
        )
        yield op(
            apk.update,
            name="Refresh apk indexes again (always runs)",
            doas=True,
            when=is_alpine,
        )

    return deploy


__all__ = ["factory"]

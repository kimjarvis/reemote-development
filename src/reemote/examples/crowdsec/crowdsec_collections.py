# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Reconcile CrowdSec collections from a bare collection name.

This local wave demonstrates the bare-string ``names`` form of
``crowdsec.collections``: ``names="crowdsecurity/sshd"`` reconciles the host's
exact installed collection set to that single collection, installing it when
missing and removing every other installed collection. Sequence requests
(exact-set no-ops, install-only and remove-only deltas, and mixed
install-and-remove deltas) and the singular ``collection`` add/remove
branches are covered by the live fixtures under ``tests/fixtures/live/crowdsec/``
in the reemote library repository.

Because a bare-string request removes every other installed collection, the
wave snapshots ``CrowdSecCollections`` through a ``fact`` barrier before
issuing the demo request and reconciles each host back to its exact original
collection set at the end of the same generator. ``run_waves`` applies each
request before pulling the next item from the generator, so the closing
request runs only after the bare-string request has applied, and its ``names``
value (the sorted tuple of pre-run collection names) is hashable. The plural
operation computes the delta against the host's current set and is a no-op
when that set already matches. If a failure aborts the wave partway through,
the closing restoration step is skipped and the host keeps whatever set the
completed steps left, so review the plan carefully and prefer a disposable
host. Reinstalling removed Hub collections on restore also needs outbound
HTTPS access to the CrowdSec Hub.

The wave assumes CrowdSec and ``cscli`` are already installed and provisioned
on its hosts (for example through the ``reemote.provision.crowdsec.provision``
wave); it does not install CrowdSec itself. Every request carries ``sudo=True``
because ``cscli`` collection management and Hub state belong to root, and
``when=is_ubuntu_or_redhat`` for the ``Ubuntu`` and ``RedHat`` families CrowdSec
publishes stable packages for. The deploy returns before its first fact
barrier on any other family, so ``Alpine`` hosts are never contacted. A host
whose only installed collection is already ``crowdsecurity/sshd`` reports no
change on both requests.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/crowdsec/crowdsec_collections.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import CrowdSecCollections, crowdsec, op

# Bare-string exact-set request (str, not tuple): reconcile to one collection.
BARE_COLLECTION = "crowdsecurity/sshd"


def factory() -> Deploy:
    """Build the bare-string collections reconciliation deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Snapshot, reconcile to one bare collection name, then restore.

        The ``CrowdSecCollections`` fact returns a mapping keyed by collection
        name, so ``tuple(sorted(installed))`` is the exact pre-run name set.
        Both requests elevate with ``sudo=True`` and carry the
        ``when=is_ubuntu_or_redhat`` eligibility guard; non-target hosts return
        before the fact barrier so they are never contacted.
        """
        if not is_ubuntu_or_redhat(host):
            return
        installed = yield fact(
            CrowdSecCollections,
            name="Read installed CrowdSec collections",
            sudo=True,
        )
        original = tuple(sorted(installed))
        yield op(
            crowdsec.collections,
            name="Reconcile CrowdSec collections from a bare name",
            names=BARE_COLLECTION,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            crowdsec.collections,
            name="Restore the original collection set",
            names=original,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

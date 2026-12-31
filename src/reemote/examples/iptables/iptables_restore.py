# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Restore an uploaded rule snapshot, then put the host's ruleset back.

This local wave drives ``iptables.restore`` through the barrier-aware
wave driver. ``iptables.restore`` is the atomic bulk-apply surface:
``iptables-restore`` applies the whole file or fails without partial
state -- the resolution of the ``bulk_rule(rules=[...])`` proposal,
which cannot exist because ``op()`` arguments must be hashable. The path
is HOST-side (reemote transfers are IO-only), so a controller-side
snapshot rides ``files.put`` first: the source here is a module-level
``io.BytesIO``, seekable and identity-stable (a fresh stream inside the
generator would break ``OperationRequest`` equality between steps). The
restore is idempotent on the ``IptablesPersistence`` fact: when the file
already reproduces the live rules, loading it changes nothing and is
skipped. The deploy yields the restore twice: the first restore loads
the uploaded file and the second's fresh per-step fact cache sees live
rules matching it and reports no change.

**This wave replaces the entire live rule set**: a restore with the
default ``noflush=False`` is destructive, and replacing a production
firewall is always an operator decision. The snapshot below keeps
INPUT's policy ACCEPT and an explicit SSH ACCEPT rule so a real run
cannot lock the deploy out, and the wave restores the host's ruleset
itself: the deploy first snapshots the live ruleset into a run-unique
``/tmp`` backup file with ``iptables.save``, uploads and restores the
snapshot twice, reloads the backup with ``iptables.restore`` (idempotent
on ``IptablesPersistence``, so an unchanged ruleset is left alone), and
removes both ``/tmp`` files again -- the backup file elevated because it
is root-owned. The per-process ``RUN_ID`` token makes the remote paths
identical for every request of a run without colliding with (or later
removing) a pre-existing file.

The upload is an unprivileged transfer (sudo/su do not apply to
transfers, so ``files.put`` writes into world-writable ``/tmp`` as the
login user); the restores and the backup save need CAP_NET_ADMIN, so
they are flagged ``sudo=True``. Every request carries
``when=is_ubuntu_or_redhat``: the Alpine host has no netfilter, renders a
``[skipped: when guard is_ubuntu_or_redhat]`` line per request and
receives no file either. This wave assumes iptables and ipset are
already provisioned on the target hosts.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/iptables/iptables_restore.py factory
"""

import io
import secrets
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat

from reemote import files, iptables, op

# The snapshot in iptables-restore format, created once on the control
# machine: the same BytesIO object is passed to the put in every step
# (OperationRequest compares streams by identity). The rule set keeps
# INPUT permissive and SSH explicitly allowed.
RULES_V4 = io.BytesIO(
    b"*filter\n"
    b":INPUT ACCEPT [0:0]\n"
    b":FORWARD ACCEPT [0:0]\n"
    b":OUTPUT ACCEPT [0:0]\n"
    b"-A INPUT -p tcp -m tcp --dport 22 -j ACCEPT\n"
    b"COMMIT\n"
)

# Per-process token for the two remote /tmp paths: identical for every
# request of a run, and unique enough that a pre-existing file is never
# overwritten or removed.
RUN_ID = secrets.token_hex(4)

# The host-side snapshot path under /tmp, writable by the login user, so
# the unprivileged scp transfer can write it; iptables-restore then reads
# it elevated through the sh -c wrapper.
REMOTE_RULES = f"/tmp/reemote-rules-{RUN_ID}.v4"

# Where the deploy snapshots the live ruleset immediately before the
# restore: reloading it puts the host back the way the run found it.
BACKUP_RULES = f"/tmp/reemote-rules-backup-{RUN_ID}.v4"


def factory() -> Deploy:
    """Build the restore deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Back up the live rules, restore the snapshot twice, then restore the backup."""
        yield op(
            iptables.save,
            name="Back up the live iptables rules",
            path=BACKUP_RULES,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            files.put,
            name="Upload the rule snapshot",
            src=RULES_V4,
            dest=REMOTE_RULES,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            iptables.restore,
            name="Restore the rule snapshot",
            path=REMOTE_RULES,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            iptables.restore,
            name="Restore the rule snapshot (again)",
            path=REMOTE_RULES,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            iptables.restore,
            name="Restore the backed-up iptables rules",
            path=BACKUP_RULES,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            files.file,
            name="Remove the uploaded rule snapshot",
            path=REMOTE_RULES,
            present=False,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            files.file,
            name="Remove the ruleset backup file",
            path=BACKUP_RULES,
            present=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

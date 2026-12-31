# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Persist the live iptables rules to disk on Ubuntu and RedHat hosts.

This local wave drives ``iptables.save`` through the barrier-aware wave
driver. ``iptables.save`` is idempotent on the ``IptablesPersistence``
fact: it compares the live ``iptables-save`` output against the snapshot
file with comment lines stripped (the save header's timestamp changes
every run, so raw equality would always drift) and writes only when they
differ. The default path is ``/etc/iptables/rules.v4`` -- the
iptables-persistent location, so a host running netfilter-persistent
reloads exactly these rules at boot. Pass ``path=...`` for another
snapshot file, ``version=6`` for the IPv6 family (default
``rules.v6``). Reloading at boot is the distro service's job, not this
operation's; uploading a snapshot from the controller is ``files.put``
plus ``iptables.restore`` (see ``iptables_restore.py`` in this
directory).

Note the save overwrites the snapshot with whatever is live *now* -- run
it after the rule operations that should survive the reboot, as the last
step of a firewall deploy.

``iptables.save`` redirects into the snapshot but does not create a
missing parent directory, so the deploy picks the path per family --
``/etc/sysconfig/iptables`` on RedHat (whose parent ships with the
distro), ``/etc/iptables/rules.v4`` on Ubuntu -- and precedes the save
with an idempotent ``files.directory`` request that creates that snapshot
directory when the family does not already carry it. The deploy yields
the same save request twice: each request is materialized and applied in
the same step, so the second save's fresh per-step fact cache sees the
first write and reports that the rules already match the file.

The deploy opens with two ``FileExists`` fact barriers -- on the snapshot
file and on its parent directory -- read before any change. A host that
already carries the snapshot returns right after the barriers, so a
pre-existing snapshot is neither overwritten nor removed; otherwise the
closing cleanup removes the snapshot it wrote with ``files.file
present=False`` and removes the parent directory only when this run
created it, so the host is left as found.

Writing under ``/etc`` needs root: every operation is flagged
``sudo=True`` (the descriptor wraps the redirect in ``sh -c`` so the
elevation covers the write) and carries ``when=is_ubuntu_or_redhat``.
The deploy returns before its fact barriers on any other host, so the
Alpine host -- whose kernel has no netfilter -- is never contacted and
its plan and log rows render
``[skipped: when guard is_ubuntu_or_redhat]``. This wave assumes iptables
and ipset are already provisioned on the target hosts.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/iptables/iptables_save.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import FileExists, files, iptables, op

# The snapshot path and its parent directory per family: iptables.save
# does not create a missing parent, and the static ``host.family`` picks
# the same pair in every step.
REDHAT_SNAPSHOT = "/etc/sysconfig/iptables"
REDHAT_PARENT = "/etc/sysconfig"
UBUNTU_SNAPSHOT = "/etc/iptables/rules.v4"
UBUNTU_PARENT = "/etc/iptables"


def factory() -> Deploy:
    """Build the save deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Save the live rules twice, then remove the snapshot this run wrote."""
        if not is_ubuntu_or_redhat(host):
            return
        if host.family == "RedHat":
            path = REDHAT_SNAPSHOT
            parent = REDHAT_PARENT
        else:
            path = UBUNTU_SNAPSHOT
            parent = UBUNTU_PARENT
        snapshot_exists = yield fact(
            FileExists, path, name=f"Read FileExists ({path})"
        )
        parent_exists = yield fact(
            FileExists, parent, name=f"Read FileExists ({parent})"
        )
        if snapshot_exists:
            return
        yield op(
            files.directory,
            name="Ensure the snapshot directory exists",
            path=parent,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            iptables.save,
            name="Persist the live iptables rules",
            path=path,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            iptables.save,
            name="Persist the live iptables rules (again)",
            path=path,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            files.file,
            name="Remove the persisted iptables snapshot (cleanup)",
            path=path,
            present=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        if not parent_exists:
            yield op(
                files.directory,
                name="Remove the created snapshot directory (cleanup)",
                path=parent,
                present=False,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )

    return deploy


__all__ = ["factory"]

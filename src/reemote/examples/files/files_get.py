# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Download a remote file into an in-memory stream with files.get.

This local wave shows the mirror of ``files.put``: ``files.get`` does not run
a command string, it copies a remote file's content down over each host's
asyncssh connection using the scp protocol, into an **IO-like object** on the
control machine.

The destination is a stream, never a local filename -- the baseline's
``files.get`` writes to a local path (with
``add_deploy_dir``/``create_local_dir``/``force`` options reemote deliberately
drops), but here the bytes land in a module-level ``io.BytesIO`` the caller can
read back afterwards. Two rules follow, mirroring ``files.put``. The stream
must be *seekable* and *writable*: it is rewound and truncated before the
download, then rewound again so the caller reads the fresh content from
position 0. And because ``OperationRequest`` equality compares a stream *by
identity*, the deploy must pass the same object in both phases.

There is one wrinkle the put example does not have: a get *writes* into its
destination, so two hosts must not share one stream -- in lockstep they would
overwrite each other, and each host's second get would see the other host's
bytes and wrongly re-download. The wave therefore keeps a per-host sink in a
module-level dict, created once per host name and reused across both phases:
stable identity *and* per-host isolation.

The idempotence check is content-based, mirroring ``files.put``: the remote
file's sha1 (``RemoteFileSha1``, gathered with ``sha1sum`` over SSH) is
compared against the destination stream's current content sha1 computed on the
control machine, and the transfer only happens when they differ. The deploy
gets the same file twice to prove it: the second get is a guaranteed no-op
because the *first* get's download is visible to it through the fresh per-step
fact cache -- exactly the "act, then read" property the lockstep apply phase
provides.

The transfer rides the connection as the login user, so the source must be
readable by that user (``sudo``/``su`` do not apply to transfers); here it is
``/etc/hostname``, present and world-readable on every host. The wave makes no
host changes -- the download only reads ``/etc/hostname`` -- so it has no
cleanup pass and leaves no residue; the downloaded bytes live only in the
control-side sink for the lifetime of the process.

No ``when`` guard is carried here: the deploy needs no OS-family eligibility
check, because every step is family-neutral -- a ``sha1sum`` read plus the
unprivileged scp download of world-readable ``/etc/hostname`` into a
control-side stream. The same deploy therefore runs on hosts in every family in
the inventory (``"Alpine"``, ``"Ubuntu"`` and ``"RedHat"``), and plan and log
show a real command (or "no change") in each host's lockstep slot instead of a
``[skipped: when guard ...]`` line. The wave assumes only base tools (``sha1sum``
and scp over the connection).

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/files/files_get.py factory
"""

import io
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem

from reemote import files, op

# The remote source: present and readable by the login user on every host.
REMOTE_SRC = "/etc/hostname"

# One destination stream per host, created once and reused across both phases:
# the same object is passed to every get for a given host (so the prepare and
# apply request sequences compare equal -- OperationRequest compares it by
# identity), and distinct hosts get distinct sinks (so a get, which *writes*
# into its destination, never lets two hosts clobber each other in lockstep).
SINKS: dict[str, io.BytesIO] = {}


def factory() -> Deploy:
    """Build the get deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Get the same remote file twice: the second get proves sha1 idempotence.

        Branch-free, so the request sequence is identical in the prepare and
        apply phases (a branch on a mutable fact would raise DeterminismError).
        Neither request is elevated: the copy goes over the connection's scp
        channel as the login user. The per-host sink is fetched, not created
        fresh per call, so both phases -- and both gets -- pass the identical
        stream object. Read-only, so there is no cleanup request.
        """
        sink = SINKS.get(host.name)
        if sink is None:
            sink = SINKS[host.name] = io.BytesIO()
        yield op(
            files.get,
            name="Fetch hostname",
            src=REMOTE_SRC,
            dest=sink,
        )
        yield op(
            files.get,
            name="Re-fetch hostname (no-op)",
            src=REMOTE_SRC,
            dest=sink,
        )

    return deploy


__all__ = ["factory"]

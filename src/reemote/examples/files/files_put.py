# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Upload an in-memory stream to real hosts with files.put.

This local wave shows reemote's first **non-shell** operation: ``files.put``
does not run a command string, it copies content from the control machine over
each host's asyncssh connection using the scp protocol.

The source is an **IO-like object only** -- the baseline's ``files.put``
accepts ``str | IO[Any]``, but reemote deliberately supports just the stream
form: here a module-level ``io.BytesIO``. Two rules follow from that. The
stream must be *seekable*: it is rewound to position 0 before every read, so
the prepare-phase hash, the apply-phase hash and the copy itself all see the
same content. And because ``OperationRequest`` equality compares a stream
*by identity* -- an ``IO`` object hashes by identity too, so it satisfies the
request hashability rule -- the deploy must pass the same object in
both phases -- hence the module-level constant rather than a fresh
``BytesIO`` inside the generator (a new object per phase would trip the
determinism guard).

The idempotence check is content-based, mirroring the baseline's
``files.put``: the source's sha1 (computed here on the control machine) is
compared against the remote file's (``RemoteFileSha1``, gathered with
``sha1sum`` over SSH), and the transfer only happens when the two differ. The
deploy puts the same stream twice to prove it: the second put is a guaranteed
no-op because the *first* put's upload is visible to it through the fresh
per-step fact cache -- exactly the "act, then read" property the lockstep apply
phase provides. The destination name carries a per-process token
(``RUN_ID``), so the path is identical in both phases of a run but never
collides with a pre-existing file. A closing cleanup removes that run-unique
uploaded file.

The transfer rides the connection as the login user, so the destination
must be writable by that user (``sudo``/``su`` do not apply to transfers);
here it is a path in ``/tmp``, which any login user can write, so the wave
depends on no account's home directory existing.

No ``when`` guard is carried here: the deploy needs no OS-family eligibility
check, because every step is family-neutral -- a ``stat``/``sha1sum`` read plus
the unprivileged scp transfer of a module-level stream into world-writable
``/tmp``. The same deploy therefore runs on hosts in every family in the
inventory (``"Alpine"``, ``"Ubuntu"`` and ``"RedHat"``), and plan and log show
a real command (or "no change") in each host's lockstep slot instead of a
``[skipped: when guard ...]`` line. The wave assumes only base tools
(``stat``, ``sha1sum`` and scp over the connection) and is reversible: the
cleanup removes the file it uploaded.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/files/files_put.py factory
"""

import io
import secrets
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem

from reemote import files, op

# The IO-like source, created once on the control machine: the same object
# is passed to every put in every phase, so the prepare and apply request
# sequences compare equal (OperationRequest compares it by identity).
LOCAL_SRC = io.BytesIO(b"factory from the reemote files.put example\n")

# The remote destination: a run-unique /tmp path, writable by whatever account
# the inventory logs in as, so the unprivileged scp transfer can create it
# without colliding with (or later deleting) a pre-existing file.
RUN_ID = secrets.token_hex(4)
REMOTE_DEST = f"/tmp/reemote-put-{RUN_ID}.txt"


def factory() -> Deploy:
    """Build the put deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Put the same stream twice: the second put proves sha1 idempotence.

        The destination carries a module-level per-process token, so it is
        identical in the prepare and apply phases and cannot collide with a
        pre-existing file; the request sequence is therefore identical in both
        phases (a branch on a mutable fact would raise DeterminismError).
        Neither request is elevated: the copy goes over the connection's scp
        channel as the login user. The closing cleanup removes the run-unique
        file it uploaded.
        """
        yield op(
            files.put,
            name="Upload message",
            src=LOCAL_SRC,
            dest=REMOTE_DEST,
        )
        yield op(
            files.put,
            name="Re-upload message (no-op)",
            src=LOCAL_SRC,
            dest=REMOTE_DEST,
        )
        yield op(
            files.file,
            name="Remove uploaded file (cleanup)",
            path=REMOTE_DEST,
            present=False,
        )

    return deploy


__all__ = ["factory"]

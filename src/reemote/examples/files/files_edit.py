# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Edit a remote file in place with a pure transform via files.edit.

This local wave shows reemote's generic content-editing primitive,
``files.edit``: instead of a bespoke operation for every config-file format
(the baseline ships ``server.etc_hosts``, ``files.line``, ``files.replace``
and more, each hard-coding one shape of edit), ``files.edit`` reads a file's
current text with the ``FileContents`` fact, applies a **caller-supplied pure
transform**, and writes the result back over the asyncssh connection with
``files.put``'s scp transfer -- but only when the transformed content actually
differs. Any "edit a file in place" task is then just a transform -- a few
common formats have dedicated operations built on the same idea
(``server.etc_hosts`` for the hosts file, ``sysctl.setting`` for sysctl keys),
while the generic primitive covers the rest.

The transform is a plain module-level function taking the current content
(``str``, or ``None`` when the file is absent) and returning the desired
content as a ``str``. Two rules matter:

* It must be **idempotent** -- ``transform(transform(x)) == transform(x)`` --
  so a second run is a no-op. Here ``ensure_marker`` appends a managed marker
  line only when it is not already present.
* It must be a **stable, hashable object** -- a module-level function, never a
  lambda or closure built inside the deploy generator. ``files.edit`` stores it
  in the ``OperationRequest`` kwargs, which the determinism guard compares by
  value across the prepare and apply phases; a fresh callable per phase would
  diverge and raise ``DeterminismError`` (exactly as a fresh IO stream would
  for ``files.put``/``files.get``).

Idempotence is content-equality based: the transform's result is compared
against the current content, and the write happens only when they differ. The
deploy edits the same file twice to prove it -- the second edit is a guaranteed
no-op because the *first* edit's upload is visible to it through the fresh
per-step fact cache, the "act, then read" property the lockstep apply phase
provides. The file name carries a per-process token (``RUN_ID``), so the path
is the same in both phases of a run but never collides with a pre-existing
file. A closing cleanup removes that run-unique ``/tmp`` file it created.

The write rides the connection as the login user (a transfer, so ``sudo``/``su``
do not apply to it), so the target must be **writable by that user** -- here a
path in ``/tmp``, which any login user can write, so the wave depends on no
account's home directory existing. A root-owned file such as ``/etc/hosts``
cannot be written this way; transform it into a writable path first and move it
into place with an elevated shell operation.

No ``when`` guard is carried here: the deploy needs no OS-family eligibility
check, because every step is family-neutral -- a ``cat`` read plus the
unprivileged scp write of the transformed text to world-writable ``/tmp``. The
same deploy therefore runs on hosts in every family in the inventory
(``"Alpine"``, ``"Ubuntu"`` and ``"RedHat"``), and plan and log show a real
command (or "no change") in each host's lockstep slot instead of a ``[skipped:
when guard ...]`` line. The wave assumes only the base system tools (``cat``,
and scp over the connection) and is reversible: the cleanup removes the file it
created.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/files/files_edit.py factory
"""

import secrets
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem

from reemote import files, op

# The remote file to edit: a run-unique /tmp path, writable by whatever
# account the inventory logs in as, so the unprivileged scp transfer can
# create it without colliding with (or later deleting) a pre-existing file.
RUN_ID = secrets.token_hex(4)
REMOTE_PATH = f"/tmp/reemote-edit-{RUN_ID}.txt"

# The managed line the transform ensures is present exactly once.
MARKER_LINE = "# managed by the reemote files.edit example"


def ensure_marker(current: str | None) -> str:
    """Pure, idempotent transform: return content with ``MARKER_LINE`` present.

    Takes the file's current text (or ``None`` when it is absent) and returns
    the desired text. If the marker is already a line, the content is returned
    unchanged -- so a second edit is a fixpoint and ``files.edit`` reports no
    change. Otherwise the marker is appended.
    """
    text = current or ""
    lines = text.splitlines()
    if MARKER_LINE in lines:
        return text
    lines.append(MARKER_LINE)
    return "\n".join(lines) + "\n"


def factory() -> Deploy:
    """Build the edit deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Edit the same file twice: the second edit proves idempotence.

        The path carries a module-level per-process token, so it is identical
        in the prepare and apply phases and cannot collide with a pre-existing
        file; the request sequence is therefore identical in both phases (a
        branch on a mutable fact would raise DeterminismError). The transform
        is a module-level function -- the same object in both phases -- which
        is what keeps the two ``OperationRequest`` values equal. Neither
        request is elevated: the write goes over the connection's scp channel
        as the login user. The closing cleanup removes the run-unique file it
        created.
        """
        yield op(
            files.edit,
            name="Ensure marker",
            path=REMOTE_PATH,
            transform=ensure_marker,
        )
        yield op(
            files.edit,
            name="Re-ensure marker (no-op)",
            path=REMOTE_PATH,
            transform=ensure_marker,
        )
        yield op(
            files.file,
            name="Remove edited file (cleanup)",
            path=REMOTE_PATH,
            present=False,
        )

    return deploy


__all__ = ["factory"]

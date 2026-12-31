# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Set and clear an ext2 attribute flag with files.flags.

This local wave shows ``files.flags`` (baseline ``files.flags`` parity, in the
developer-chosen Linux adaptation): the baseline's BSD verb pair --
``chflags`` reading ``stat -f %Sf`` flag *names* like ``hidden`` -- does not
exist on Linux, so the same set/clear capability is expressed over
``lsattr -d`` attribute *letters* (read back through the ``FileFlags`` fact)
and ``chattr +flag``/``-flag``. Here the ``i`` letter is the immutable
attribute: with it set the file cannot be modified, renamed or removed even by
its owner, until the flag is cleared again.

Two properties shape the wave:

* The idempotence is verbatim the baseline's. A set yields only the requested
  letters *missing* from the current set and a clear only those *present*, so
  a request whose flags already match the file reports "already has 'i'
  set"/"clear" and sends nothing. ``flags`` is a tuple of one-letter strings
  (never a list) because request arguments must stay hashable across the two
  phases; each letter is validated against the ext2 vocabulary before it
  reaches the host.
* ``chattr`` needs ``CAP_LINUX_IMMUTABLE``, so every flags request carries
  the family's escalation tool regardless of who owns the file. The deploy is
  deliberately **self-reversing** -- it sets ``i`` and then clears it in the
  same run -- so the flag is not left permanently immutable. It first creates
  the marker with ``files.file`` because an absent path reads no flags, and a
  ``chattr`` on a missing file would fail at apply. A final cleanup request
  then removes the marker so the example leaves no residue on the shared host.
  The marker name carries a per-process token (``RUN_ID``), so the path is
  identical in both phases of a run but the cleanup never removes a
  pre-existing file.

The marker lives at a run-unique ``/tmp`` path, writable by any login user, so
the create is unprivileged; only the two ``chattr`` steps are elevated.
``files.file`` here is a prerequisite, not a second demonstration of that
operation.

No ``when`` guard is carried here, and the elevation is family-aware: a stock
Alpine image ships no ``sudo`` at all -- only a passwordless ``doas`` -- so a
hard-coded ``sudo=True`` would render on the wire and fail there. Each elevated
request spreads ``privilege_kwargs(host.family)`` from ``reemote.utilities``,
which picks ``doas`` on Alpine and ``sudo`` elsewhere. The requests' own
commands are family-neutral shell text, so the same deploy runs on every host
in the inventory, and plan and log show a real command (or "no change") in each
host's lockstep slot instead of a ``[skipped: when guard ...]`` line. The wave
assumes the base system tools (``touch``, ``chattr``, ``lsattr`` from e2fsprogs)
are present and is reversible: it clears the flag and removes the marker it
created.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/files/files_flags.py factory
"""

import secrets
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import privilege_kwargs

from reemote import files, op

# The marker file the attribute is toggled on. Its run-unique /tmp path keeps
# the create unprivileged whatever account the inventory logs in as and avoids
# touching a pre-existing file; chattr is elevated no matter the owner.
RUN_ID = secrets.token_hex(4)
MARKER = f"/tmp/reemote-flags-{RUN_ID}.txt"

# The immutable attribute letter, as a *tuple* -- op() hashes every argument,
# so a list would be rejected. Each element is validated against the ext2
# vocabulary (``_LINUX_FLAG_LETTERS``) before any command is planned.
IMMUTABLE = ("i",)


def factory() -> Deploy:
    """Build the flag set/clear deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Create the marker, set the immutable flag, then clear it again.

        The marker path carries a module-level per-process token, so it is
        identical in both phases of a run and cannot collide with a
        pre-existing file; the requests are branch-free and hashable: every
        request carries the same ``IMMUTABLE`` tuple in both phases, so the
        prepare plan and the apply log pair step for step. The clear makes the
        run self-reversing, so nothing stays immutable on the host once the
        deploy finishes; the closing cleanup removes the run-unique marker it
        created.
        """
        become = privilege_kwargs(host.family)
        yield op(
            files.file,
            name="Create marker",
            path=MARKER,
        )
        yield op(
            files.flags,
            name="Set immutable",
            path=MARKER,
            flags=IMMUTABLE,
            present=True,
            **become,
        )
        yield op(
            files.flags,
            name="Clear immutable (restore)",
            path=MARKER,
            flags=IMMUTABLE,
            present=False,
            **become,
        )
        yield op(
            files.file,
            name="Remove marker (cleanup)",
            path=MARKER,
            present=False,
        )

    return deploy


__all__ = ["factory"]

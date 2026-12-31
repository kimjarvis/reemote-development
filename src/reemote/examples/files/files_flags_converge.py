# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Converge to a fixed file state (literal no-op on rerun).

This local wave shows a plain **converge-to-state** deploy: every request
declares a desired end state and never undoes it, so a repeat of the same
requests reports *no change on every step*. That is the literal idempotence
guarantee reemote operations are built around, shown across two different
converge dimensions at once:

* ``files.file`` with a fixed ``mode``. It reads the ``File`` fact and yields
  only the gaps: a ``touch`` for the missing file plus a ``chmod`` for the
  requested octal mode (``600`` here, chosen to *differ* from a plain
  ``touch``'s default ``644`` so the first run really does issue the ``chmod``).
  A repeat reads the mode already equal and sends nothing.
* ``files.flags`` with ``present=True``. It reads the ``FileFlags`` fact
  (``lsattr -d`` behind the ``FileFlags`` fact) and yields a ``chattr +i``
  only for the requested letters missing from the current set. A repeat finds
  ``i`` already set and is a no-op.

Both properties hinge on the *fresh per-step fact cache* in the apply phase:
the repeated requests materialize against the state the first pair left
behind, so every comparison closes. ``flags`` is a one-letter tuple (never a
list) because request arguments must stay hashable across the two phases, and
the mode is an octal-digit int. ``chattr`` needs ``CAP_LINUX_IMMUTABLE``, so
the flags request carries the family's escalation tool.

Unlike the self-reversing sibling ``files_flags.py``, the converged pair
itself leaves the marker converged: present, mode ``600`` and immutable. That
residue is exactly the point of a converge deploy -- the deploys themselves
undo nothing. The wave therefore ends with cleanup requests that clear the
immutable flag and remove the marker so the shared host is restored; the flag
is cleared first because an immutable file cannot be removed even by root
until the bit is off. The marker lives at a run-unique ``/tmp`` path (a
per-process token is suffixed to the name at module import, so it is
identical in both phases of a run but never collides with a pre-existing
file), writable by any login user, so only the ``chattr`` is elevated.

No ``when`` guard is carried here, and the elevation is family-aware: a stock
Alpine image ships no ``sudo`` at all -- only a passwordless ``doas`` -- so a
hard-coded ``sudo=True`` would render on the wire and fail there. Each elevated
request spreads ``privilege_kwargs(host.family)`` from ``reemote.utilities``,
which picks ``doas`` on Alpine and ``sudo`` elsewhere. The requests' own
commands are family-neutral shell text, so the same deploy runs on every host
in the inventory, and plan and log show a real command (or "no change") in each
host's lockstep slot instead of a ``[skipped: when guard ...]`` line. The wave
assumes the base system tools (``touch``, ``chattr``, ``lsattr``) are present
and is reversible: the closing cleanup clears the flag and removes the
run-unique marker it created, never a pre-existing file.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/files/files_flags_converge.py factory
"""

import secrets
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import privilege_kwargs

from reemote import files, op

# The marker file the desired state is converged onto. Its /tmp location keeps
# the create unprivileged whatever account the inventory logs in as; only the
# chattr is elevated. The per-process token is computed once at import, so the
# path is identical in both phases of a run yet cannot collide with (or remove)
# a pre-existing file, and it stays distinct from the self-reversing sibling.
RUN_ID = secrets.token_hex(4)
MARKER = f"/tmp/reemote-flags-converge-{RUN_ID}.txt"

# The octal mode to converge onto. Deliberately *not* 644 (what a bare
# ``touch`` leaves), so the create run genuinely issues a ``chmod`` and a
# rerun's equality check closes. An int is hashable, so it survives op().
DESIRED_MODE = 600

# The immutable attribute letter, as a *tuple* -- op() hashes every argument,
# so a list would be rejected. Validated against the ext2 vocabulary before
# any command is planned.
IMMUTABLE = ("i",)


def factory() -> Deploy:
    """Build the converge deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Converge the marker to exists, mode 600 and immutable, then clean up.

        Branch-free and hashable: every request carries the same
        ``DESIRED_MODE`` int and ``IMMUTABLE`` tuple in both phases, so the
        prepare plan and the apply log pair step for step. The marker path
        carries a module-level per-process token, so it is identical in both
        phases yet cannot collide with a pre-existing file. The repeated pair
        finds the state the first pair left and reports no change -- the
        literal idempotence this example demonstrates. The closing cleanup
        clears the immutable flag before removing the run-unique marker, so
        the host is restored without touching anything pre-existing.
        """
        become = privilege_kwargs(host.family)
        yield op(
            files.file,
            name="Ensure marker with fixed mode",
            path=MARKER,
            mode=DESIRED_MODE,
        )
        yield op(
            files.flags,
            name="Ensure immutable flag",
            path=MARKER,
            flags=IMMUTABLE,
            present=True,
            **become,
        )
        yield op(
            files.file,
            name="Re-ensure marker with fixed mode (no-op)",
            path=MARKER,
            mode=DESIRED_MODE,
        )
        yield op(
            files.flags,
            name="Re-ensure immutable flag (no-op)",
            path=MARKER,
            flags=IMMUTABLE,
            present=True,
            **become,
        )
        yield op(
            files.flags,
            name="Clear immutable (cleanup)",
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

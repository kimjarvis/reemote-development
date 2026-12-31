# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""A health-check style deploy combining dnf, files.put and files.get.

This local wave is the reemote take on a relatable baseline scenario -- a
simple web-server health-check / log-rotation deploy -- in one flat generator
that crosses module boundaries:

1. ``dnf.packages`` installs a lightweight, harmless tool (``tree``) so the
   operator can inspect the host; installing a system package needs root, so
   the request is flagged ``sudo=True``.
2. ``files.put`` pushes a message-of-the-day to a run-unique ``/tmp``
   path, simulating a configuration or static-asset deployment. The transfer is
   unprivileged (scp rides the connection as the login user), and ``/tmp`` is
   writable by that user, so no escalation applies -- ``sudo``/``su`` are
   deliberately *not* options on a transfer.
3. ``files.get`` pulls ``/etc/os-release`` -- present and world-readable on
   every Fedora/RHEL host, so a safe stand-in for "fetch the logs" -- back
   into an in-memory stream the application can read afterwards.

Where the baseline original works with local *paths* (``src="files/motd"``,
``dest="local_os_release.txt"``, ``add_deploy_dir=True``), reemote's transfer
operations take **IO-like objects only**: the put source is a module-level
``io.StringIO`` (no local ``files/`` directory needed) and the get destination
is a per-host ``io.BytesIO`` sink. ``files.put`` also has no ``mode`` option;
ownership/permissions would be a follow-up elevated shell operation if needed.
Both streams obey the usual rules: created once at module level so both phases
pass the identical object (``OperationRequest`` compares the stream
by identity), and -- because a get *writes* its destination -- one sink per
host so the two hosts never clobber each other in lockstep.

The deploy opens with a read-only ``DnfPackages`` fact barrier: its answer
tells each host whether ``tree`` was already installed before the run, so the
closing cleanup uninstalls only a ``tree`` this run installed and leaves a
pre-existing package in place. The barrier reads state before any change in
both phases, so the branch is deterministic. The put and get idempotence
checks are content-based (sha1), so the repeated put and get transfer nothing
on their second pass. A closing cleanup removes the uploaded motd and, when
the run installed it, uninstalls ``tree`` on the guarded hosts so the shared
fleet is left as found; the motd destination carries a per-process token
(computed once at import, identical in both phases) so its cleanup never
touches a pre-existing file, and the downloaded OS-release bytes live only
in process memory.

Unlike the pytest suite -- which injects the test framework's ``SimulatedHost``
via ``run``'s ``host_factory`` and never touches the network -- this wave uses
whatever host factory the ``local`` action supplies: each plain ``Host``
lazily opens an asyncssh connection, gathers facts, runs the elevated dnf
command, and transfers content over scp for real. Installing ``tree`` against
a host whose base repos lack it therefore surfaces the library's typed
``CommandError`` naming the host and failing command, plus dnf's own
``Error: Unable to find a match: tree``.

Every request carries ``when=is_redhat``, the declarative eligibility guard: the
predicate reads only **static** inventory data -- ``host.family``, set by the
``"family"`` key of the inventory entry -- and is a stable module-level
function, so the prepare and apply phases reach the same skip decision. The
driver skips a rejected request without materializing it, so on hosts outside
the ``"RedHat"`` family neither the commands nor the facts behind them run,
and plan and log render the step as ``[skipped: when guard is_redhat]`` in its
lockstep slot. The deploy also returns before its fact barrier on a non-RedHat
host, so a skipped host is never contacted.

The wave assumes ``dnf``, ``rpm`` and scp over the connection are already
present on stock RedHat hosts and is reversible: the cleanup removes only the
run-unique motd file and ``tree`` package this run created.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/files/dnf_put_get.py factory
"""

import io
import secrets
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_redhat

from reemote import DnfPackages, dnf, files, op

# The put source, created once on the control machine: a stream, never a local
# path. The same object is passed to put in every phase, so the prepare and
# apply request sequences compare equal (OperationRequest compares it by
# identity), and it is rewound to position 0 before every read.
MOTD_SRC = io.StringIO("Managed by reemote -- report problems to the ops team.\n")

# The remote destination for the motd: under /tmp, so the unprivileged scp
# transfer can write it as the login user. The per-process token is computed
# once at import, so the path is identical in both phases of a run yet cannot
# collide with (or remove) a pre-existing file.
RUN_ID = secrets.token_hex(4)
REMOTE_MOTD = f"/tmp/remote_motd-{RUN_ID}"

# The remote source to pull back: standard and world-readable on every
# Fedora/RHEL host, standing in for a log or diagnostic file.
REMOTE_OS_RELEASE = "/etc/os-release"

# One get sink per host, created once and reused across both phases: stable
# identity for the determinism guard, and per-host isolation because a get
# writes into its destination (two hosts sharing one stream would clobber
# each other in lockstep).
SINKS: dict[str, io.BytesIO] = {}


def factory() -> Deploy:
    """Build the dnf/files health-check deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Install tree, push the motd, pull os-release, then clean up.

        The early return keeps a non-RedHat host from ever being contacted for
        the fact barrier. The ``DnfPackages`` barrier records whether ``tree``
        was already installed before the run, so the cleanup takes back only
        what this run added. The repeated put and get prove content-based
        (sha1) idempotence through the fresh per-step fact cache. Only the dnf
        install is elevated; the two transfers ride the connection's scp
        channel as the login user. The motd destination carries a module-level
        per-process token, so it is identical in both phases yet never
        collides with a pre-existing file. The per-host sink is fetched, not
        created fresh per call, so both phases pass the identical stream
        object.
        """
        if not is_redhat(host):
            return
        installed = yield fact(
            DnfPackages,
            name="Read DnfPackages",
        )
        tree_preinstalled = any(entry["name"] == "tree" for entry in installed)
        yield op(
            dnf.packages,
            name="Install tree via dnf",
            packages=("tree",),
            sudo=True,
            when=is_redhat,
        )
        yield op(
            files.put,
            name="Upload local motd to remote",
            src=MOTD_SRC,
            dest=REMOTE_MOTD,
            when=is_redhat,
        )
        sink = SINKS.get(host.name)
        if sink is None:
            sink = SINKS[host.name] = io.BytesIO()
        yield op(
            files.get,
            name="Download remote OS release info",
            src=REMOTE_OS_RELEASE,
            dest=sink,
            when=is_redhat,
        )
        yield op(
            files.put,
            name="Re-upload local motd (no-op)",
            src=MOTD_SRC,
            dest=REMOTE_MOTD,
            when=is_redhat,
        )
        yield op(
            files.get,
            name="Re-download remote OS release info (no-op)",
            src=REMOTE_OS_RELEASE,
            dest=sink,
            when=is_redhat,
        )
        if not tree_preinstalled:
            yield op(
                dnf.packages,
                name="Uninstall tree via dnf (cleanup)",
                packages=("tree",),
                present=False,
                sudo=True,
                when=is_redhat,
            )
        yield op(
            files.file,
            name="Remove remote motd (cleanup)",
            path=REMOTE_MOTD,
            present=False,
            when=is_redhat,
        )

    return deploy


__all__ = ["factory"]

# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Declare runtime files and directories with ``systemd.tmpfiles``.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh).

``systemd.tmpfiles`` is a reemote original. A ``tmpfiles.d`` fragment under
``/etc/tmpfiles.d/<name>.conf`` declares files, directories and their
ownership/permissions that systemd-tmpfiles creates at boot (and on demand).
The operation writes the fragment only when its content differs from what is
already there (idempotent through the in-namespace content fact), then applies
it with ``systemd-tmpfiles --create <path>`` so the declared runtime paths exist
immediately rather than at the next boot. ``present=False`` removes the config
file only -- already-created runtime files are not cleaned up, which is a
separate ``systemd-tmpfiles --remove`` concern.

The write follows the ``dnf.repo`` spool pattern: an **unprivileged** scp
transfer spools the text into a dest-derived ``/tmp`` directory, then an **elevated**
``sh -c`` install copies it into ``/etc/tmpfiles.d``, ``chmod 0644`` it and
removes the spool. Only the install and the apply are escalated -- the transfer
never is -- so the request is flagged ``sudo=True``.

The parameter is ``filename`` (not ``name``): ``name`` is a reserved ``op``
meta-parameter consumed by the driver and never forwarded to the operation.
``.conf`` is appended when missing. This operation is **system-scope only**
(``/etc/tmpfiles.d`` is the system manager's path).

The wave yields the *same* request twice to show idempotence: the second is a
guaranteed no-op in the apply phase, because the fresh per-step fact cache now
sees the content the first step installed.

**This operation writes root-owned configuration and creates runtime paths, so
the shared demo hosts need the file-install capability the SELinux host policy
section of the docs describes.** Every request carries
``when=is_ubuntu_or_redhat``, the declarative eligibility guard from
:mod:`reemote.utilities`, reading only static ``host.family`` so hosts outside
the ``Ubuntu`` and ``RedHat`` families -- such as an OpenRC ``Alpine`` host --
are skipped rather than failing on a missing ``systemd-tmpfiles``.

**Host prerequisite.** systemd is the baseline init system on Ubuntu and RedHat,
so this wave assumes it is present and does not provision it. The wave is
self-restoring: after the install requests it yields cleanup requests that
remove the config again (``present=False``) and delete the runtime directory it
created with ``files.directory(path="/run/myapp", present=False)``. The
trailing cleanup requests run when the preceding requests succeed; a failing
request aborts the wave before them.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd/systemd_tmpfiles.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat

from reemote import files, op, systemd

# The config name; the file becomes /etc/tmpfiles.d/myapp.conf.
FILENAME = "myapp"

# A tmpfiles.d row declaring a runtime directory. An immutable module-level
# constant, so the same bytes are compared and written on every step.
TMPFILES_CONTENT = "d /run/myapp 0755 root root -\n"


def factory() -> Deploy:
    """Build the tmpfiles deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        yield op(
            systemd.tmpfiles,
            name="Declare myapp runtime directory",
            filename=FILENAME,
            content=TMPFILES_CONTENT,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.tmpfiles,
            name="Re-declare myapp runtime directory (no-op)",
            filename=FILENAME,
            content=TMPFILES_CONTENT,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.tmpfiles,
            name="Remove the example tmpfiles.d config",
            filename=FILENAME,
            content=TMPFILES_CONTENT,
            present=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            files.directory,
            name="Remove the myapp runtime directory",
            path="/run/myapp",
            present=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

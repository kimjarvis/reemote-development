# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Install systemd unit drop-in overrides with ``systemd.dropin``.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh).

``systemd.dropin`` is a reemote original. A drop-in is a fragment under
``/etc/systemd/system/<unit>.d/<name>.conf`` that overrides selected settings of
a vendor unit without editing the packaged file. The operation writes the
fragment only when its content differs from what is already there (idempotent
through the in-namespace content fact), then chains ``systemctl daemon-reload``
so systemd re-reads the unit; ``restart=True`` would additionally restart the
unit so the running process picks up the override. ``present=False`` removes the
fragment (and reloads) instead.

The write follows the ``dnf.repo`` spool pattern: an **unprivileged** scp
transfer spools the text into a dest-derived ``/tmp`` directory, then an
**elevated** ``sh -c`` install creates the ``.d`` directory, copies the file into
place, ``chmod 0644`` it and removes the spool. Only the install is escalated --
the transfer itself never is -- so the request is flagged ``sudo=True`` while the
file lands root-owned with predictable permissions.

The parameter is ``filename`` (not ``name``): ``name`` is a reserved ``op``
meta-parameter consumed by the driver and never forwarded to the operation, so
a file operation exposes its file name under a distinct keyword. ``.conf`` is
appended when missing. ``global_scope=True`` selects the all-users unit-file
tree under ``/etc/systemd/user`` instead and manages only the file itself (no
manager reload or restart can be chained in that scope, and it cannot be
combined with ``user_mode``/``machine``/``user_name``); a per-user
home-directory drop-in remains a ``files.edit`` recipe. ``daemon_reload``
defaults to True for system scope and False for global scope, and an explicit
True is rejected globally; ``restart=True`` chains a restart after the write.
``no_block`` and ``force`` are forwarded to the chained daemon-reload and
restart commands.

The wave yields the *same* httpd request twice to show idempotence: the second
is a guaranteed no-op in the apply phase, because the fresh per-step fact cache
now sees the content the first step installed. The second request passes
``daemon_reload=True`` explicitly and both set ``no_block=True``/``force=True``.
It then installs two drop-ins on the static ``systemd-tmpfiles-clean`` unit:
one with ``daemon_reload=False`` and ``restart=True`` so the write is followed
only by the restart, and one with the default ``daemon_reload=None`` (which is
``True`` in system scope) and ``restart=True`` so the write chains both
daemon-reload and restart through a second, distinct fragment. It also installs
a drop-in under ``global_scope=True`` for the nonexistent ``reemote-example``
unit so the all-users file tree is exercised without any manager command.

**This operation writes root-owned configuration and reloads systemd, so the
shared demo hosts need the file-install capability the SELinux host policy
section of the docs describes.** Every request carries
``when=is_ubuntu_or_redhat``, the declarative eligibility guard from
:mod:`reemote.utilities`, reading only static ``host.family`` so hosts outside
the ``Ubuntu`` and ``RedHat`` families -- such as an OpenRC ``Alpine`` host --
are skipped rather than failing on a missing ``systemctl``.

**Host prerequisite.** systemd is the baseline init system on Ubuntu and RedHat,
so this wave assumes it is present and does not provision it. The wave is
self-restoring: after the install requests it yields removal requests
(``present=False``; the system-scope removals also daemon-reload with
``no_block``/``force``), so the httpd, safe-unit, chain and global drop-ins are
removed again. Removal deletes the drop-in file only, so an empty ``.d``
directory created by the install may remain on the host. The trailing cleanup
requests run when the preceding requests succeed; a failing request aborts the
wave before them.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd/systemd_dropin.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat

from reemote import op, systemd

# The unit the drop-in extends. A bare name gets ``.service`` appended.
UNIT = "httpd"

# The drop-in name; the file becomes
# /etc/systemd/system/httpd.service.d/override.conf (``.conf`` appended).
FILENAME = "override"

# The override fragment. An immutable module-level constant, so every request
# carries the same bytes (a mutable container would be an unhashable kwarg).
DROPIN_CONTENT = "[Service]\nEnvironment=FOO=bar\n"

# The static, normally inactive unit used to exercise daemon_reload=False and
# restart=True without touching a running service.
SAFE_UNIT = "systemd-tmpfiles-clean"
SAFE_FILENAME = "reemote-example"
SAFE_CONTENT = "[Service]\nEnvironment=REEMOTE_EXAMPLE=1\n"

# A second fragment on the same unit so the default daemon_reload + restart
# chain writes a new file instead of taking the idempotent no-op path.
CHAIN_FILENAME = "reemote-example-chain"
CHAIN_CONTENT = "[Service]\nEnvironment=REEMOTE_EXAMPLE_CHAIN=1\n"

# The nonexistent unit used to exercise the all-users global scope.
GLOBAL_UNIT = "reemote-example"
GLOBAL_FILENAME = "reemote-example"
GLOBAL_CONTENT = "[Service]\nEnvironment=REEMOTE_EXAMPLE_GLOBAL=1\n"


def factory() -> Deploy:
    """Build the drop-in deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        yield op(
            systemd.dropin,
            name="Install httpd drop-in",
            unit=UNIT,
            filename=FILENAME,
            content=DROPIN_CONTENT,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.dropin,
            name="Re-install httpd drop-in (no-op)",
            unit=UNIT,
            filename=FILENAME,
            content=DROPIN_CONTENT,
            daemon_reload=True,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.dropin,
            name="Install a safe-unit drop-in without daemon-reload, then restart",
            unit=SAFE_UNIT,
            filename=SAFE_FILENAME,
            content=SAFE_CONTENT,
            daemon_reload=False,
            restart=True,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.dropin,
            name="Install a safe-unit drop-in with default daemon-reload, then restart",
            unit=SAFE_UNIT,
            filename=CHAIN_FILENAME,
            content=CHAIN_CONTENT,
            restart=True,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.dropin,
            name="Install a drop-in in the all-users unit-file scope",
            unit=GLOBAL_UNIT,
            filename=GLOBAL_FILENAME,
            content=GLOBAL_CONTENT,
            global_scope=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.dropin,
            name="Remove the example httpd drop-in",
            unit=UNIT,
            filename=FILENAME,
            content=DROPIN_CONTENT,
            present=False,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.dropin,
            name="Remove the example safe-unit drop-in",
            unit=SAFE_UNIT,
            filename=SAFE_FILENAME,
            content=SAFE_CONTENT,
            present=False,
            daemon_reload=True,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.dropin,
            name="Remove the example chain safe-unit drop-in",
            unit=SAFE_UNIT,
            filename=CHAIN_FILENAME,
            content=CHAIN_CONTENT,
            present=False,
            daemon_reload=True,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.dropin,
            name="Remove the example all-users drop-in",
            unit=GLOBAL_UNIT,
            filename=GLOBAL_FILENAME,
            content=GLOBAL_CONTENT,
            present=False,
            global_scope=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Declare system users and groups with ``systemd.sysusers``.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh).

``systemd.sysusers`` is a reemote original. A ``sysusers.d`` fragment under
``/etc/sysusers.d/<name>.conf`` declares system users and groups that
systemd-sysusers creates at boot (and on demand) -- the declarative alternative
to imperative ``useradd``. The operation writes the fragment only when its
content differs from what is already there (idempotent through the in-namespace
content fact), then applies it with ``systemd-sysusers <path>`` so the declared
accounts exist immediately. ``present=False`` removes the config file only --
it does **not** delete the users/groups it created (``systemd-sysusers`` has no
removal verb; deleting accounts is a separate ``userdel`` concern).

The write follows the ``dnf.repo`` spool pattern: an **unprivileged** scp
transfer spools the text into a dest-derived ``/tmp`` directory, then an
**elevated** ``sh -c`` install copies it into ``/etc/sysusers.d``, ``chmod
0644`` it and removes the spool. Only the install and the apply are escalated
-- the transfer never is -- so the request is flagged ``sudo=True``.

The parameter is ``filename`` (not ``name``): ``name`` is a reserved ``op``
meta-parameter consumed by the driver and never forwarded to the operation.
``.conf`` is appended when missing. This operation is **system-scope only**
(``/etc/sysusers.d`` is the system manager's path).

The wave yields the *same* request twice to show idempotence: the second is a
guaranteed no-op in the apply phase, because the fresh per-step fact cache now
sees the content the first step installed.

**This operation writes root-owned configuration and creates system accounts,
so the shared demo hosts need the file-install capability the SELinux host
policy section of the docs describes.** Every request carries
``when=is_ubuntu_or_redhat``, the declarative eligibility guard from
:mod:`reemote.utilities`, reading only static ``host.family`` so hosts outside
the ``Ubuntu`` and ``RedHat`` families -- such as an OpenRC ``Alpine`` host --
are skipped rather than failing on a missing ``systemd-sysusers``.

**Host prerequisite.** systemd is the baseline init system on Ubuntu and RedHat,
so this wave assumes it is present and does not provision it. The wave is
self-restoring: after the declare requests it yields removal requests that
remove the config again (``present=False``) and delete the ``myapp`` user and
group that ``systemd-sysusers`` created with ``server.user`` and
``server.group`` (``present=False``). The trailing cleanup requests run when
the preceding requests succeed; a failing request aborts the wave before them.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd/systemd_sysusers.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat

from reemote import op, server, systemd

# The config name; the file becomes /etc/sysusers.d/myapp.conf.
FILENAME = "myapp"

# A sysusers.d row declaring a system user. An immutable module-level constant,
# so every request carries the same bytes (a mutable container would be an
# unhashable kwarg).
SYSUSERS_CONTENT = 'u myapp - "My App" /nonexistent /sbin/nologin\n'


def factory() -> Deploy:
    """Build the sysusers deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        yield op(
            systemd.sysusers,
            name="Declare myapp system user",
            filename=FILENAME,
            content=SYSUSERS_CONTENT,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.sysusers,
            name="Re-declare myapp system user (no-op)",
            filename=FILENAME,
            content=SYSUSERS_CONTENT,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.sysusers,
            name="Remove the example sysusers.d config",
            filename=FILENAME,
            content=SYSUSERS_CONTENT,
            present=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            server.user,
            name="Remove the myapp user",
            user="myapp",
            present=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            server.group,
            name="Remove the myapp group",
            group="myapp",
            present=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

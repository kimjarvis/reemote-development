# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Mask a systemd unit so it cannot be started, with ``systemd.mask``.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh).

``systemd.mask`` is a reemote original (the baseline has no ``systemd.mask``). It
is bidirectional and idempotent through one present-flagged path: it reads the
unit's ``UnitFileState`` from the ``SystemdUnitProperties`` fact and yields
``systemctl mask`` only when the unit is not already masked. Masking symlinks
the unit to ``/dev/null`` so neither a manual start nor a dependency can
activate it -- a stronger guarantee than ``disable``, which only clears the
boot setting. ``masked=False`` would instead yield ``systemctl unmask``.

The wave runs a full mask -> no-op -> unmask cycle on httpd, the same shape
the ``selinux.permissive_domain`` example uses to leave the hosts exactly as it
found them. The first request masks httpd and the second carries the same
arguments: the apply phase masks on the first and reports the second as a no-op
through the fresh per-step fact cache. The third request (``masked=False``)
then unmasks httpd again, restoring the original state so a later
``systemd.service`` / ``systemd.preset`` deploy is not blocked by a lingering
mask.

The same mask -> unmask cycle is repeated on the nonexistent dummy unit
``reemote-example-mask`` to exercise the remaining scopes: the per-user
manager (``user_mode=True``), the named user manager (``user_mode=True``
with ``user_name``, with and without ``machine=".host"``), and the all-users
unit-file scope (``global_scope=True``). The system manager's machine-scoped
forms (``machine=".host"`` with ``user_name``, and ``user_name`` alone) request
``masked=False`` on the dummy unit: the fact read finds it unmasked, so no
machine-scoped system command is emitted -- that form needs interactive
authentication even under ``sudo``. Machine-only scopes without ``user_name``
(``machine=".host"`` alone, and ``user_mode=True`` with ``machine=".host"`` but
no ``user_name``) are intentionally not exercised: an unprivileged fact read
cannot authenticate the system-manager form and the user-manager form is
host-dependent. Every request sets ``no_block=True`` and ``force=True``.

Masking httpd momentarily prevents it from starting, but the cycle restores the
unit before the deploy finishes, so the wave is safe to run live.

``systemctl mask`` writes root-owned state, so the system-scope requests are
flagged ``sudo=True`` while per-user manager requests need no escalation. Every
request carries ``when=is_ubuntu_or_redhat`` -- or
``when=(is_ubuntu_or_redhat, has_login_user)`` for the named-user scopes --
where ``is_ubuntu_or_redhat`` is the declarative eligibility guard from
:mod:`reemote.utilities` and ``has_login_user`` reads the static connection
login user; hosts outside the ``Ubuntu`` and ``RedHat`` families such as the
OpenRC ``Alpine`` host are skipped rather than failing on a missing
``systemctl``.

**Host prerequisite.** systemd is the baseline init system on Ubuntu and RedHat,
so this wave assumes it is present and does not provision it. The deploy itself
already includes the unmask steps, and trailing ``Undo:`` requests unmask httpd
and the dummy unit in each scope the deploy masks in (httpd's system scope, the
dummy unit's login-user manager, named user manager with and without
``machine``, and global scope) should the host still carry a mask when they
run. They run when the preceding requests succeed; a failing request aborts the
wave before them. The cleanup unmask is unconditional, so on a host where a
unit was already masked before the run it would unmask it.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd/systemd_mask.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat

from reemote import op, systemd

# The unit to mask. A bare name gets ``.service`` appended.
UNIT = "httpd"

# The nonexistent dummy unit used for the scoped mask -> unmask cycles; a bare
# name gets ``.service`` appended.
SCOPED_UNIT = "reemote-example-mask"


def login_user(host: Host) -> str | None:
    """The inventory login user from the static connection data, or None."""
    user = host.connection.get("username") or host.connection.get("user")
    return user if isinstance(user, str) and user else None


def has_login_user(host: Host) -> bool:
    """``when`` guard: the inventory names a login user for the scoped calls."""
    return login_user(host) is not None


def factory() -> Deploy:
    """Build the mask deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        user = login_user(host)
        yield op(
            systemd.mask,
            name="Mask httpd",
            unit=UNIT,
            masked=True,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.mask,
            name="Re-mask httpd (no-op)",
            unit=UNIT,
            masked=True,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.mask,
            name="Unmask httpd (restore)",
            unit=UNIT,
            masked=False,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.mask,
            name="Mask the dummy unit in the login user's manager",
            unit=SCOPED_UNIT,
            masked=True,
            user_mode=True,
            no_block=True,
            force=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.mask,
            name="Unmask the dummy unit in the login user's manager",
            unit=SCOPED_UNIT,
            masked=False,
            user_mode=True,
            no_block=True,
            force=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.mask,
            name="Mask the dummy unit in the user manager selected by user_name",
            unit=SCOPED_UNIT,
            masked=True,
            user_mode=True,
            user_name=user,
            no_block=True,
            force=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.mask,
            name="Unmask the dummy unit in the user manager selected by user_name",
            unit=SCOPED_UNIT,
            masked=False,
            user_mode=True,
            user_name=user,
            no_block=True,
            force=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.mask,
            name="Mask the dummy unit in the named user manager",
            unit=SCOPED_UNIT,
            masked=True,
            user_mode=True,
            machine=".host",
            user_name=user,
            no_block=True,
            force=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.mask,
            name="Unmask the dummy unit in the named user manager",
            unit=SCOPED_UNIT,
            masked=False,
            user_mode=True,
            machine=".host",
            user_name=user,
            no_block=True,
            force=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.mask,
            name="Ensure the dummy unit is unmasked in the named user session",
            unit=SCOPED_UNIT,
            masked=False,
            machine=".host",
            user_name=user,
            no_block=True,
            force=True,
            sudo=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.mask,
            name="Ensure the dummy unit is unmasked by user_name alone",
            unit=SCOPED_UNIT,
            masked=False,
            user_name=user,
            no_block=True,
            force=True,
            sudo=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.mask,
            name="Mask the dummy unit in the all-users unit-file scope",
            unit=SCOPED_UNIT,
            masked=True,
            global_scope=True,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.mask,
            name="Unmask the dummy unit in the all-users unit-file scope",
            unit=SCOPED_UNIT,
            masked=False,
            global_scope=True,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.mask,
            name="Undo: ensure httpd is unmasked",
            unit=UNIT,
            masked=False,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.mask,
            name="Undo: ensure the dummy unit is unmasked for the login user",
            unit=SCOPED_UNIT,
            masked=False,
            user_mode=True,
            no_block=True,
            force=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.mask,
            name=(
                "Undo: ensure the dummy unit is unmasked in the user "
                "manager selected by user_name"
            ),
            unit=SCOPED_UNIT,
            masked=False,
            user_mode=True,
            user_name=user,
            no_block=True,
            force=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.mask,
            name="Undo: ensure the dummy unit is unmasked for the named user",
            unit=SCOPED_UNIT,
            masked=False,
            user_mode=True,
            machine=".host",
            user_name=user,
            no_block=True,
            force=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.mask,
            name="Undo: ensure the dummy unit is unmasked globally",
            unit=SCOPED_UNIT,
            masked=False,
            global_scope=True,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

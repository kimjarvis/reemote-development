# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Clear a systemd unit's failed state with ``systemd.reset_failed``.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh).

``systemd.reset_failed`` is a reemote original. The baseline folds reset-failed
into ``systemd.service`` (the enhanced ``service`` keeps a ``reset_failed``
flag); this standalone operation covers the reset-only case. It is idempotent:
it reads the ``SystemdServiceState`` fact and yields ``systemctl reset-failed``
only when the unit's ``ActiveState`` is ``failed`` -- any other state is left
alone, because the real command is a no-op then. A failed unit otherwise
refuses to start until its failure is cleared, so this is the recovery step
before a start.

The wave yields the *same* request twice to show idempotence: the second is a
guaranteed no-op in the apply phase, because the fresh per-step fact cache now
sees the state the reset produced.

``systemctl reset-failed`` writes root-owned state, so the system-scope requests
are flagged ``sudo=True`` while per-user manager requests need no escalation.
Every request sets ``no_block=True`` and ``force=True``. The deploy adds
harmless scoped requests on the static, normally inactive
``systemd-tmpfiles-clean`` unit through ``user_mode=True``, the named user
manager (``user_mode=True`` with ``user_name``, with and without
``machine=".host"``), and the system manager's user-session view
(``machine=".host"`` with ``user_name``, and ``user_name`` alone); because the
safe unit is not ``failed`` the operation reads the fact and yields no command.
Machine-only scopes without ``user_name`` (``machine=".host"`` alone, and
``user_mode=True`` with ``machine=".host"`` but no ``user_name``) are
intentionally not exercised: an unprivileged fact read cannot authenticate the
system-manager form and the user-manager form is host-dependent.

Every request carries ``when=is_ubuntu_or_redhat`` -- or
``when=(is_ubuntu_or_redhat, has_login_user)`` for the named-user scopes --
where ``is_ubuntu_or_redhat`` is the declarative eligibility guard from
:mod:`reemote.utilities` and ``has_login_user`` reads the static connection
login user; hosts outside the ``Ubuntu`` and ``RedHat`` families such as the
OpenRC ``Alpine`` host are skipped rather than failing on a missing
``systemctl``.

**Host prerequisite.** systemd is the baseline init system on Ubuntu and RedHat,
so this wave assumes it is present and does not provision it. Clearing a unit's
failed state is an irreversible maintenance action -- there is no meaningful
inverse that re-fails a unit -- and it leaves no file or service artifacts, so
the wave needs no cleanup pass.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd/systemd_reset_failed.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat

from reemote import op, systemd

# The unit whose failed state to clear. A bare name gets ``.service`` appended.
UNIT = "httpd"

# The unit used for the scoped no-op requests: a static oneshot shipped by
# systemd that is normally inactive, so a reset-failed request reads the state
# and yields no command.
SAFE_UNIT = "systemd-tmpfiles-clean"


def login_user(host: Host) -> str | None:
    """The inventory login user from the static connection data, or None."""
    user = host.connection.get("username") or host.connection.get("user")
    return user if isinstance(user, str) and user else None


def has_login_user(host: Host) -> bool:
    """``when`` guard: the inventory names a login user for the scoped calls."""
    return login_user(host) is not None


def factory() -> Deploy:
    """Build the reset-failed deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        user = login_user(host)
        yield op(
            systemd.reset_failed,
            name="Reset httpd failed state",
            unit=UNIT,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.reset_failed,
            name="Re-reset httpd (no-op)",
            unit=UNIT,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.reset_failed,
            name="No-op reset of the safe unit in the login user's manager",
            unit=SAFE_UNIT,
            user_mode=True,
            no_block=True,
            force=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.reset_failed,
            name="No-op reset of the safe unit in the named user manager",
            unit=SAFE_UNIT,
            user_mode=True,
            user_name=user,
            no_block=True,
            force=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.reset_failed,
            name="No-op reset of the safe unit in the named user manager on this host",
            unit=SAFE_UNIT,
            user_mode=True,
            machine=".host",
            user_name=user,
            no_block=True,
            force=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.reset_failed,
            name="No-op reset of the safe unit for the named user session",
            unit=SAFE_UNIT,
            machine=".host",
            user_name=user,
            no_block=True,
            force=True,
            sudo=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.reset_failed,
            name="No-op reset of the safe unit selected by user_name alone",
            unit=SAFE_UNIT,
            user_name=user,
            no_block=True,
            force=True,
            sudo=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )

    return deploy


__all__ = ["factory"]

# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather the ``systemd.SystemdEnabled`` fact on systemd hosts.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh).

``SystemdEnabled`` ports the baseline's ``systemd.SystemdEnabled``: a subclass
of ``SystemdStatus`` that flips the probed property to ``UnitFileState`` and
the accepted values to ``enabled``/``static``. It runs ``systemctl show --all
--property Id --property UnitFileState '*'`` and maps each unit to a bool --
True when the unit is enabled on boot (a ``static`` unit has no [Install]
section but is still pulled in by its dependents, so it counts as enabled;
``masked``/``disabled`` do not).

The wave gathers only the forms not already covered by
``tests/fixtures/live/systemd/SystemdEnabled/``: the unfiltered read, the
``user_mode=True`` read with a tuple ``services`` filter, the named user
manager (``user_mode=True`` with ``user_name``, with and without
``machine=".host"``), and the system manager's user-session view
(``machine=".host"`` with ``user_name``, and ``user_name`` alone). The
single-unit ``services`` string filter is covered live. Machine-only scopes
without ``user_name`` are not gathered because an unprivileged fact read
cannot authenticate the system-manager form and the user-manager form is
host-dependent. Each read is yielded as a ``fact`` barrier and printed as JSON.
Named-user barriers are emitted only for hosts whose static inventory
connection data names a login user.

**Host prerequisite.** systemd is the baseline init system on Ubuntu and RedHat,
so this wave assumes it is present and does not provision it. Hosts whose
static inventory family is not ``Ubuntu`` or ``RedHat`` return before the
first fact barrier and are never contacted. The facts are read-only, so the
wave changes nothing on the host.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd/systemd_systemd_enabled.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import SystemdEnabled

# Filters used to exercise the ``services`` option: a single unit name, a
# tuple of names for the user-mode read, and one unit for the named-user scopes.
SERVICE_ONE = "systemd-journald.service"
SERVICE_FEW = ("systemd-tmpfiles-clean.service", "dbus.service")
USER_SERVICE = "systemd-tmpfiles-clean.service"


def login_user(host: Host) -> str | None:
    """The inventory login user from the static connection data, or None."""
    user = host.connection.get("username") or host.connection.get("user")
    return user if isinstance(user, str) and user else None


def factory() -> Deploy:
    """Build the SystemdEnabled fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        enabled = yield fact(
            SystemdEnabled,
            name="Read SystemdEnabled",
        )
        print(f"== {host.name}: systemd.SystemdEnabled ==")
        print(json.dumps(enabled, indent=2))
        enabled_user = yield fact(
            SystemdEnabled,
            user_mode=True,
            services=SERVICE_FEW,
            name=f"Read SystemdEnabled (user_mode=True, services={SERVICE_FEW!r})",
        )
        print(
            f"== {host.name}: SystemdEnabled(user_mode=True, "
            f"services={SERVICE_FEW!r}) =="
        )
        print(json.dumps(enabled_user, indent=2))
        scoped_enabled: dict[str, dict[str, bool]] = {}
        user = login_user(host)
        if user is not None:
            scoped_enabled["user_manager"] = yield fact(
                SystemdEnabled,
                user_mode=True,
                machine=".host",
                user_name=user,
                services=USER_SERVICE,
                name="Read SystemdEnabled (user manager on this host)",
            )
            scoped_enabled["system_manager_user_session"] = yield fact(
                SystemdEnabled,
                machine=".host",
                user_name=user,
                services=SERVICE_ONE,
                name="Read SystemdEnabled (user session from system manager)",
            )
            scoped_enabled["user_manager_user_name"] = yield fact(
                SystemdEnabled,
                user_mode=True,
                user_name=user,
                services=USER_SERVICE,
                name="Read SystemdEnabled (user manager by user_name)",
            )
            scoped_enabled["system_manager_user_name"] = yield fact(
                SystemdEnabled,
                user_name=user,
                services=SERVICE_ONE,
                name="Read SystemdEnabled (user_name alone)",
            )
        print(f"== {host.name}: SystemdEnabled scoped (named user) ==")
        print(
            json.dumps(
                scoped_enabled,
                indent=2,
                sort_keys=True,
            )
        )

    return deploy


__all__ = ["factory"]

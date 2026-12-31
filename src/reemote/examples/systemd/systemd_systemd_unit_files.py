# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather the ``systemd.SystemdUnitFiles`` fact on systemd hosts.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh).

``SystemdUnitFiles`` is a reemote original: it runs ``systemctl list-unit-files
--no-legend --no-pager`` and maps each unit file to a ``SystemdUnitFile`` entry
(``{state, preset}``). Unlike ``SystemdEnabled`` (which collapses to a bool) it
keeps the raw boot-time state, so ``masked``, ``static``, ``generated`` and
``transient`` stay distinguishable, and the preset policy column is preserved
(``""`` when the row carries only a state). The footer count line is skipped.
This is the fact the ``preset`` operation reads for idempotence.

The wave gathers only the live-uncovered scopes: ``user_mode=True``,
``global_scope=True``, and the named-user manager scopes -- ``user_mode=True``
with ``user_name`` (with and without ``machine=".host"``) and the system
manager's user-session view (``machine=".host"`` with ``user_name``, and
``user_name`` alone). The default system-scope table is covered by
``tests/fixtures/live/systemd/SystemdUnitFiles/``. Machine-only scopes without
``user_name`` are not gathered because an unprivileged fact read cannot
authenticate the system-manager form and the user-manager form is
host-dependent. Each read is yielded as a ``fact`` barrier; a fixed selection
of units is printed from each scoped map as JSON. Named-user barriers are
emitted only for hosts whose static inventory connection data names a login
user.

**Host prerequisite.** systemd is the baseline init system on Ubuntu and RedHat,
so this wave assumes it is present and does not provision it. Hosts whose
static inventory family is not ``Ubuntu`` or ``RedHat`` return before the
first fact barrier and are never contacted. The facts are read-only, so the
wave changes nothing on the host.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd/systemd_systemd_unit_files.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import SystemdUnitFiles

# Units shown from each scoped map instead of dumping the whole table again.
SELECTED_UNITS = (
    "systemd-tmpfiles-setup.service",
    "systemd-tmpfiles-clean.service",
    "dbus.service",
)


def login_user(host: Host) -> str | None:
    """The inventory login user from the static connection data, or None."""
    user = host.connection.get("username") or host.connection.get("user")
    return user if isinstance(user, str) and user else None


def _select(
    files: dict[str, dict[str, str]], units: tuple[str, ...]
) -> dict[str, dict[str, str]]:
    """Keep only the named units present in one scoped unit-file map."""
    return {unit: files[unit] for unit in units if unit in files}


def factory() -> Deploy:
    """Build the SystemdUnitFiles fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        unit_files_user = yield fact(
            SystemdUnitFiles,
            user_mode=True,
            name="Read SystemdUnitFiles (user_mode=True)",
        )
        print(f"== {host.name}: SystemdUnitFiles selected (user_mode=True) ==")
        print(
            json.dumps(
                _select(unit_files_user, SELECTED_UNITS),
                indent=2,
                sort_keys=True,
            )
        )
        unit_files_global = yield fact(
            SystemdUnitFiles,
            global_scope=True,
            name="Read SystemdUnitFiles (global_scope=True)",
        )
        print(f"== {host.name}: SystemdUnitFiles selected (global_scope=True) ==")
        print(
            json.dumps(
                _select(unit_files_global, SELECTED_UNITS),
                indent=2,
                sort_keys=True,
            )
        )
        scoped: dict[str, dict[str, dict[str, str]]] = {}
        user = login_user(host)
        if user is not None:
            by_machine = yield fact(
                SystemdUnitFiles,
                user_mode=True,
                machine=".host",
                user_name=user,
                name="Read SystemdUnitFiles (user manager on this host)",
            )
            scoped["user_manager"] = _select(by_machine, SELECTED_UNITS)
            by_user = yield fact(
                SystemdUnitFiles,
                machine=".host",
                user_name=user,
                name="Read SystemdUnitFiles (user session from system manager)",
            )
            scoped["system_manager_user_session"] = _select(
                by_user, SELECTED_UNITS
            )
            by_user_manager = yield fact(
                SystemdUnitFiles,
                user_mode=True,
                user_name=user,
                name="Read SystemdUnitFiles (user manager by user_name)",
            )
            scoped["user_manager_user_name"] = _select(
                by_user_manager, SELECTED_UNITS
            )
            by_user_name = yield fact(
                SystemdUnitFiles,
                user_name=user,
                name="Read SystemdUnitFiles (user_name alone)",
            )
            scoped["system_manager_user_name"] = _select(
                by_user_name, SELECTED_UNITS
            )
        print(f"== {host.name}: SystemdUnitFiles scoped (named user) ==")
        print(
            json.dumps(
                scoped,
                indent=2,
                sort_keys=True,
            )
        )

    return deploy


__all__ = ["factory"]

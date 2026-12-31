# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Apply a unit's vendor preset policy with ``systemd.preset``.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh).

``systemd.preset`` is a reemote original. A distribution ships *preset*
policies (``/usr/lib/systemd/system-preset``) saying which units should be
enabled or disabled by default; ``systemctl preset <unit>`` applies that policy
rather than an operator's explicit choice. The operation reads the
``SystemdUnitFiles`` fact and yields ``systemctl preset <unit>`` only when the
unit's current ``state`` differs from its ``preset`` policy -- a unit already
matching its preset, or one with no policy at all, is a no-op, and a unit
absent from the table is reported rather than preset blindly.
``all_units=True`` would instead issue a stateless ``systemctl preset-all`` for
every unit.

The wave yields the *same* request twice to show idempotence: the second is a
guaranteed no-op in the apply phase, because the fresh per-step fact cache now
sees the state the preset produced.

``systemctl preset`` writes root-owned boot state, so the system-scope requests
are flagged ``sudo=True`` while per-user manager requests need no escalation.
Every request sets ``no_block=True`` and ``force=True``. The deploy also
exercises the scope options as harmless no-op requests on the static,
preset-less ``systemd-tmpfiles-clean`` unit: ``user_mode=True``, the named user
manager (``user_mode=True`` with ``user_name``, with and without
``machine=".host"``), and the system manager's user-session view
(``machine=".host"`` with ``user_name``, and ``user_name`` alone); a static
unit whose preset column is empty yields no command in any scope. Machine-only
scopes without ``user_name`` (``machine=".host"`` alone, and ``user_mode=True``
with ``machine=".host"`` but no ``user_name``) are intentionally not exercised:
an unprivileged fact read cannot authenticate the system-manager form and the
user-manager form is host-dependent. It then applies the all-users scope: a
single-unit preset of ``systemd-tmpfiles-setup`` with ``global_scope=True`` and
a ``preset-all`` with ``all_units=True`` and ``global_scope=True``.

The wave opens with two ``fact`` barriers reading ``SystemdUnitFiles``: the
default system-scope table for httpd's state and the ``global_scope=True``
all-users table for every entry whose enable/disable state differs from its
preset policy. It is self-restoring: trailing ``systemd.service`` requests
(``running=None``) restore that captured enablement -- re-enabling a unit the
preset disabled or disabling one it enabled -- for httpd and for every recorded
global unit (``global_scope=True``). Hosts where httpd was absent or in a state
other than ``enabled`` or ``disabled`` before the run skip the httpd restore,
since there is no enablement axis to restore there. The trailing restore
requests run when the preceding preset requests succeed; a failing request
aborts the wave before them.

The deploy requests carry ``when=is_ubuntu_or_redhat`` -- or
``when=(is_ubuntu_or_redhat, has_login_user)`` for the named-user scopes --
where ``is_ubuntu_or_redhat`` is the declarative eligibility guard from
:mod:`reemote.utilities` and ``has_login_user`` reads the static connection
login user. Hosts outside the ``Ubuntu`` and ``RedHat`` families such as the
OpenRC ``Alpine`` host return before the first fact barrier and are never
contacted.

**Host prerequisite.** systemd is the baseline init system on Ubuntu and RedHat,
so this wave assumes it is present and does not provision it.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd/systemd_preset.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import SystemdUnitFiles, op, systemd

# The unit to preset. A bare name gets ``.service`` appended.
UNIT = "httpd"

# The static, preset-less unit used for the scoped no-op requests.
SAFE_UNIT = "systemd-tmpfiles-clean"

# The all-users unit managed with ``global_scope=True``.
GLOBAL_UNIT = "systemd-tmpfiles-setup"


def login_user(host: Host) -> str | None:
    """The inventory login user from the static connection data, or None."""
    user = host.connection.get("username") or host.connection.get("user")
    return user if isinstance(user, str) and user else None


def has_login_user(host: Host) -> bool:
    """``when`` guard: the inventory names a login user for the scoped calls."""
    return login_user(host) is not None


def factory() -> Deploy:
    """Build the preset deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        user = login_user(host)
        files = yield fact(
            SystemdUnitFiles,
            name="Read SystemdUnitFiles",
        )
        unit = systemd.unit_name(UNIT)
        entry = files.get(unit)
        prior_state = "" if entry is None else str(entry.get("state", ""))
        global_files = yield fact(
            SystemdUnitFiles,
            global_scope=True,
            name="Read SystemdUnitFiles (global_scope=True)",
        )
        restores: list[tuple[str, bool]] = []
        for name in sorted(global_files):
            global_entry = global_files[name]
            state = str(global_entry.get("state", ""))
            policy = str(global_entry.get("preset", ""))
            if (
                state in ("enabled", "disabled")
                and policy in ("enabled", "disabled")
                and state != policy
            ):
                restores.append((name, state == "enabled"))
        print(f"== {host.name}: Unit enablement (SystemdUnitFiles) ==")
        print(json.dumps({unit: prior_state}, indent=2, sort_keys=True))
        print(
            f"== {host.name}: Global unit enablement to restore "
            "(SystemdUnitFiles) =="
        )
        print(
            json.dumps(
                [
                    {"unit": name, "enabled": enabled}
                    for name, enabled in restores
                ],
                indent=2,
                sort_keys=True,
            )
        )
        yield op(
            systemd.preset,
            name="Apply httpd preset",
            unit=UNIT,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.preset,
            name="Re-apply httpd preset (no-op)",
            unit=UNIT,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.preset,
            name="No-op preset of the safe unit in the login user's manager",
            unit=SAFE_UNIT,
            user_mode=True,
            no_block=True,
            force=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.preset,
            name="No-op preset of the safe unit in the named user manager",
            unit=SAFE_UNIT,
            user_mode=True,
            user_name=user,
            no_block=True,
            force=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.preset,
            name="No-op preset of the safe unit in the named user manager on this host",
            unit=SAFE_UNIT,
            user_mode=True,
            machine=".host",
            user_name=user,
            no_block=True,
            force=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.preset,
            name="No-op preset of the safe unit for the named user session",
            unit=SAFE_UNIT,
            machine=".host",
            user_name=user,
            no_block=True,
            force=True,
            sudo=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.preset,
            name="No-op preset of the safe unit selected by user_name alone",
            unit=SAFE_UNIT,
            user_name=user,
            no_block=True,
            force=True,
            sudo=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.preset,
            name="Apply the all-users preset for the tmpfiles setup unit",
            unit=GLOBAL_UNIT,
            global_scope=True,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.preset,
            name="Apply the all-users preset to every unit",
            all_units=True,
            global_scope=True,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        if prior_state in ("enabled", "disabled"):
            yield op(
                systemd.service,
                name="Undo: restore httpd boot state",
                service=UNIT,
                running=None,
                enabled=prior_state == "enabled",
                no_block=True,
                force=True,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
        for name, enabled in restores:
            yield op(
                systemd.service,
                name=f"Undo: restore global boot state of {name}",
                service=name,
                running=None,
                enabled=enabled,
                global_scope=True,
                no_block=True,
                force=True,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )

    return deploy


__all__ = ["factory"]

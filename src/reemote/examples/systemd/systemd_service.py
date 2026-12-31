# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Manage a systemd unit's runtime and boot state with ``systemd.service``.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh).

``systemd.service`` is the canonical home of the operation formerly known as
``server.service`` (which remains a deprecated alias). It ports the baseline's
``systemd.service`` and manages one unit -- here the Apache web server, which
RHEL-family hosts ship as ``httpd`` and Debian-family hosts ship as ``apache2``
-- along two independent axes. ``running=True`` compares the
``SystemdServiceState`` fact (a unit counts as running only when its
``ActiveState`` is ``active``) and yields ``systemctl start`` only when it
differs; ``enabled=True`` compares the ``SystemdServiceEnabled`` fact and yields
``systemctl enable`` only when the unit is not already enabled on boot. Either
axis can be opted out of with ``None`` (Ansible's ``state: omit``).

The wave opens with ``fact`` barriers reading the per-unit facts directly over
SSH, to exercise their options and scopes, and prints them as JSON:
``SystemdUnitProperties`` (for the web server's ``LoadState``),
``SystemdServiceState`` and ``SystemdServiceEnabled`` for each host's
web-server unit, the global all-users ``SystemdServiceEnabled`` state of the
safe ``systemd-tmpfiles-setup`` unit (``global_scope=True``), and scoped reads
of the static, normally inactive ``systemd-tmpfiles-clean`` unit through
``user_mode=True``, the named user manager (``user_mode=True`` with
``user_name``, with and without ``machine=".host"``), and the system manager's
user-session view (``machine=".host"`` with ``user_name``, and ``user_name``
alone). The named-user barriers are emitted only for hosts whose static
inventory connection data names a login user.

The loaded ``LoadState`` decides whether the web-server requests are yielded at
all: a ``systemctl start`` for a unit no package shipped fails with exit 5
``Unit ... not found``, which would make the row measure the demo inventory's
package state rather than ``systemd.service``. Hosts whose unit is
``not-found`` get only the safe-unit and global requests, and no web-server
request is sent. The deploy requests exercise every ``systemd.service`` option
the baseline example did not: a plain ``reloaded=True`` (``systemctl reload``)
beside the ``soft_reload=True`` variant (``reload-or-try-restart``);
``restarted=True`` on its own (a single ``systemctl restart``) and with
``sleep=1`` (split into stop / sleep / start); the state-gated
``daemon_reload=True`` and ``reset_failed=True`` flags; a disable-then-enable
``now=True`` cycle (``--now``); and ``no_block=True``/``force=True``. The same
start-and-enable request is yielded twice to show idempotence: the second is a
guaranteed no-op in the apply phase, because the fresh per-step fact cache now
sees the state the first step produced.

The scope flags are exercised as harmless no-op requests on
``systemd-tmpfiles-clean`` (already stopped, and ``static`` counts as enabled)
in the user manager (``user_mode=True``), the named user manager
(``user_mode=True`` with ``user_name``, with and without ``machine=".host"``),
and the system manager's user-session view (``machine=".host"`` with
``user_name``, and ``user_name`` alone). The login-user manager request carries
``when=is_ubuntu_or_redhat``; the scopes that name the user carry
``when=(is_ubuntu_or_redhat, has_login_user)``, so an inventory entry without
a login user skips those. Machine-only scopes without ``user_name``
(``machine=".host"`` alone, and ``user_mode=True`` with ``machine=".host"`` but
no ``user_name``) are intentionally not exercised: an unprivileged fact read
cannot authenticate the system-manager form and the user-manager form is
host-dependent. ``global_scope=True`` enables the all-users
``systemd-tmpfiles-setup`` unit (``running=None``, with ``no_block=True`` and
``force=True``), changing it only where the barrier read shows it disabled; the
wave restores that captured enablement.

``systemctl`` writes root-owned state, so system-scope requests are flagged
``sudo=True`` and the driver elevates their commands; per-user manager
requests need no escalation. The unit name itself is chosen per OS family by
``web_server_unit``, which reads only static ``host.family`` (``apache2`` for
the ``Ubuntu`` family, ``httpd`` otherwise), and the requests carry
``when=is_ubuntu_or_redhat``, the declarative eligibility guard from
:mod:`reemote.utilities`, while ``has_login_user`` reads the static connection
login user. Hosts outside the ``Ubuntu`` and ``RedHat`` families such as the
OpenRC ``Alpine`` host return before the first fact barrier and are never
contacted.

**Host prerequisite.** systemd is the baseline init system on Ubuntu and RedHat,
so this wave assumes it is present and does not provision it. The Apache unit
is not provisioned either: the ``LoadState`` barrier skips the web-server
requests on hosts where no package installed it. The wave is self-restoring:
after the main requests it yields cleanup requests that stop and disable the
web server unit and restore the captured global enablement of
``systemd-tmpfiles-setup``. The cleanup stops and disables unconditionally
rather than restoring a captured running/enabled state, so a web server that
was already running before the wave is left stopped. The trailing cleanup
requests run when the preceding requests succeed; a failing request aborts the
wave before them.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd/systemd_service.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import (
    SystemdServiceEnabled,
    SystemdServiceState,
    SystemdUnitProperties,
    op,
    systemd,
)

# The unit whose per-user, machine-scoped and global reads / no-op requests are
# exercised: systemd ships it on both supported families as a static oneshot
# that is normally inactive, so the no-op requests never touch runtime state.
SAFE_UNIT = "systemd-tmpfiles-clean"

# The unit managed with ``global_scope=True``: its all-users enablement is read
# by a fact barrier and restored by the trailing cleanup.
GLOBAL_UNIT = "systemd-tmpfiles-setup"


def web_server_unit(host: Host) -> str:
    """Return the Apache web server's unit name for the host's OS family.

    RHEL-family hosts (``host.family == "RedHat"``) ship ``httpd``; the
    Debian-family hosts (``host.family == "Ubuntu"``) ship the same server
    under ``apache2``. A bare name gets ``.service`` appended by the
    operation; any other systemd suffix (``logrotate.timer``) would be kept
    as is. The branch reads only static inventory data (``host.family``),
    never a mutable fact.
    """
    return "apache2" if host.family == "Ubuntu" else "httpd"


def login_user(host: Host) -> str | None:
    """The inventory login user from the static connection data, or None."""
    user = host.connection.get("username") or host.connection.get("user")
    return user if isinstance(user, str) and user else None


def has_login_user(host: Host) -> bool:
    """``when`` guard: the inventory names a login user for the scoped calls."""
    return login_user(host) is not None


def factory() -> Deploy:
    """Build the web-server deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        service = web_server_unit(host)
        user = login_user(host)
        properties = yield fact(
            SystemdUnitProperties,
            service,
            name="Read SystemdUnitProperties (web server unit)",
        )
        load_state = properties.get("LoadState", "")
        state = yield fact(
            SystemdServiceState,
            service,
            name="Read SystemdServiceState (web server unit)",
        )
        enabled = yield fact(
            SystemdServiceEnabled,
            service,
            name="Read SystemdServiceEnabled (web server unit)",
        )
        global_enabled = yield fact(
            SystemdServiceEnabled,
            GLOBAL_UNIT,
            global_scope=True,
            name="Read SystemdServiceEnabled (global_scope=True)",
        )
        safe_state = yield fact(
            SystemdServiceState,
            SAFE_UNIT,
            user_mode=True,
            name="Read SystemdServiceState (safe unit, user_mode=True)",
        )
        safe_enabled = yield fact(
            SystemdServiceEnabled,
            SAFE_UNIT,
            user_mode=True,
            name="Read SystemdServiceEnabled (safe unit, user_mode=True)",
        )
        scoped_state: dict[str, str | None] = {"user_mode": safe_state}
        scoped_enabled: dict[str, bool] = {"user_mode": safe_enabled}
        if user is not None:
            scopes = (
                ("user_mode_user_name", {"user_mode": True, "user_name": user}),
                (
                    "user_mode_machine_user_name",
                    {"user_mode": True, "machine": ".host", "user_name": user},
                ),
                ("machine_user_name", {"machine": ".host", "user_name": user}),
                ("user_name", {"user_name": user}),
            )
            for label, scope in scopes:
                scoped_state[label] = yield fact(
                    SystemdServiceState,
                    SAFE_UNIT,
                    **scope,
                    name=f"Read SystemdServiceState (safe unit, {label})",
                )
                scoped_enabled[label] = yield fact(
                    SystemdServiceEnabled,
                    SAFE_UNIT,
                    **scope,
                    name=f"Read SystemdServiceEnabled (safe unit, {label})",
                )
        print(f"== {host.name}: Unit LoadState (SystemdUnitProperties) ==")
        print(
            json.dumps(
                {service: load_state},
                indent=2,
                sort_keys=True,
            )
        )
        print(f"== {host.name}: Service state (SystemdServiceState) ==")
        print(
            json.dumps(
                {"system": state, "scoped_safe_unit": scoped_state},
                indent=2,
                sort_keys=True,
            )
        )
        print(f"== {host.name}: Service enabled (SystemdServiceEnabled) ==")
        print(
            json.dumps(
                {
                    "system": enabled,
                    "global": global_enabled,
                    "scoped_safe_unit": scoped_enabled,
                },
                indent=2,
                sort_keys=True,
            )
        )
        has_unit = load_state == "loaded"
        if has_unit:
            yield op(
                systemd.service,
                name="Ensure httpd running and enabled",
                service=service,
                running=True,
                enabled=True,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
            yield op(
                systemd.service,
                name="Re-ensure httpd (no-op)",
                service=service,
                running=True,
                enabled=True,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
            yield op(
                systemd.service,
                name="Soft-reload httpd configuration",
                service=service,
                reloaded=True,
                soft_reload=True,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
            yield op(
                systemd.service,
                name="Reload httpd configuration",
                service=service,
                reloaded=True,
                no_block=True,
                force=True,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
            yield op(
                systemd.service,
                name="Restart httpd",
                service=service,
                restarted=True,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
            yield op(
                systemd.service,
                name="Restart httpd with a one-second pause",
                service=service,
                restarted=True,
                sleep=1,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
            yield op(
                systemd.service,
                name="Reload pending unit files before httpd",
                service=service,
                daemon_reload=True,
                running=None,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
            yield op(
                systemd.service,
                name="Clear a failed httpd state before starting",
                service=service,
                reset_failed=True,
                running=None,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
            yield op(
                systemd.service,
                name="Disable httpd on boot and stop it with --now",
                service=service,
                running=None,
                enabled=False,
                now=True,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
            yield op(
                systemd.service,
                name="Re-enable httpd on boot and start it with --now",
                service=service,
                running=True,
                enabled=True,
                now=True,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
            yield op(
                systemd.service,
                name="Re-assert httpd boot state only",
                service=service,
                running=None,
                enabled=True,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
        yield op(
            systemd.service,
            name="No-op safe unit in the login user's manager",
            service=SAFE_UNIT,
            running=None,
            enabled=True,
            user_mode=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.service,
            name="No-op safe unit for the named user manager",
            service=SAFE_UNIT,
            running=None,
            enabled=True,
            user_mode=True,
            user_name=user,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.service,
            name="No-op safe unit for the named user manager on this host",
            service=SAFE_UNIT,
            running=None,
            enabled=True,
            user_mode=True,
            machine=".host",
            user_name=user,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.service,
            name="No-op safe unit for the user session from the system manager",
            service=SAFE_UNIT,
            running=None,
            enabled=True,
            machine=".host",
            user_name=user,
            sudo=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.service,
            name="No-op safe unit selected by user_name alone",
            service=SAFE_UNIT,
            running=None,
            enabled=True,
            user_name=user,
            sudo=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.service,
            name="Enable the all-users tmpfiles setup unit",
            service=GLOBAL_UNIT,
            running=None,
            enabled=True,
            global_scope=True,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        if has_unit:
            yield op(
                systemd.service,
                name="Undo: stop and disable httpd",
                service=service,
                running=False,
                enabled=False,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
        yield op(
            systemd.service,
            name="Undo: restore the global tmpfiles setup enablement",
            service=GLOBAL_UNIT,
            running=None,
            enabled=global_enabled,
            global_scope=True,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

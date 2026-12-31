# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Reload the systemd daemon with ``systemd.daemon_reload``.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh).

``systemd.daemon_reload`` ports the baseline's operation of the same name and
keeps its contract in the no-unit form: it reads no fact and always yields a
single ``systemctl daemon-reload`` -- every run plans the reload as a change.
That is the right call when something *outside* reemote's knowledge touched a
unit file; a config-writing operation such as ``systemd.dropin`` therefore
chains its own reload only when it actually changed a file.

The ``unit`` form makes the reload **state-gated**: it reads
``SystemdNeedDaemonReload`` -- systemd's own ``NeedDaemonReload`` property
unioned with a stat of the unit load roots -- and yields the command only while
a reload is pending for that unit, either because the fragment it loaded went
stale or because a unit file or drop-in now shadows it (issue #75). This is
the idempotent companion of a ``files.install`` of a unit file -- after the
reload runs, a converged pass reports no change, so a handler request built
with ``restart_handler(..., daemon_reload=True)`` never breaks convergence.
The wave demonstrates the contrast: the stateless reload is planned as a
change, the gated reload of the (unchanged) web-server unit is planned as no
change.

The wave opens with ``fact`` barriers reading ``SystemdNeedDaemonReload``
through each scope and prints them as JSON: the web-server unit per family in
system scope and the static, normally inactive ``systemd-tmpfiles-clean`` unit
through ``user_mode=True``, ``user_mode=True`` with ``user_name`` (with and
without ``machine=".host"``), and the system manager's user-session view
(``machine=".host"`` with ``user_name``, and ``user_name`` alone). The
named-user barriers are emitted only for hosts whose static inventory
connection data names a login user.

The deploy requests exercise the remaining ``systemd.daemon_reload`` options
and scopes: ``no_block=True`` and ``force=True`` beside the stateless system
reload and the state-gated web-server reload, the stateless per-user manager
reload (``user_mode=True``), and the named user manager's reload
(``user_mode=True`` with ``user_name`` and ``no_block``/``force``). The
machine-scoped forms are state-gated on the safe unit: the system-manager
forms (``machine=".host"`` with ``user_name`` and ``user_name`` alone) require
interactive authentication for ``systemctl --machine=... daemon-reload`` even
under ``sudo``, so gating on the unchanged static unit keeps those requests
fact-reading and no-op instead of emitting that command; gating the named
user's manager form (``user_mode=True`` with ``machine=".host"`` and
``user_name``) on the unchanged unit keeps it fact-reading and no-op as well.
Machine-only scopes without ``user_name`` (``machine=".host"`` alone, and
``user_mode=True`` with ``machine=".host"`` but no ``user_name``) are
intentionally not exercised: an unprivileged fact read cannot authenticate the
system-manager form and the user-manager form is host-dependent.

Every request carries ``when=is_ubuntu_or_redhat`` -- or
``when=(is_ubuntu_or_redhat, has_login_user)`` for the named-user scopes --
where ``is_ubuntu_or_redhat`` is the declarative eligibility guard from
:mod:`reemote.utilities` and ``has_login_user`` reads the static connection
login user. Hosts outside the ``Ubuntu`` and ``RedHat`` families such as the
OpenRC ``Alpine`` host return before the first fact barrier and are never
contacted. System-scope requests are flagged ``sudo=True``; per-user manager
requests need no escalation.

**Host prerequisite.** systemd is the baseline init system on Ubuntu and RedHat,
so this wave assumes it is present and does not provision it. A daemon reload
leaves no file or service residue to undo, so the wave needs no cleanup pass.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd/systemd_daemon_reload.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import SystemdNeedDaemonReload, op, systemd

# The unit whose per-user and machine-scoped reload-pending state is read, and
# whose gated system-manager reload is a no-op: systemd ships it as a static
# oneshot that is normally inactive with no drop-ins.
SAFE_UNIT = "systemd-tmpfiles-clean"


def web_server_unit(host: Host) -> str:
    """The installed web-server unit name, by OS family (static data only).

    ``httpd`` on the RHEL-family hosts, ``apache2`` on the Debian-family
    one -- the same static branch the ``systemd_service`` example makes.
    """
    return "httpd" if host.family == "RedHat" else "apache2"


def login_user(host: Host) -> str | None:
    """The inventory login user from the static connection data, or None."""
    user = host.connection.get("username") or host.connection.get("user")
    return user if isinstance(user, str) and user else None


def has_login_user(host: Host) -> bool:
    """``when`` guard: the inventory names a login user for the scoped calls."""
    return login_user(host) is not None


def factory() -> Deploy:
    """Build the daemon-reload deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        user = login_user(host)
        pending_system = yield fact(
            SystemdNeedDaemonReload,
            web_server_unit(host),
            name="Read SystemdNeedDaemonReload (web server unit)",
        )
        scoped: dict[str, bool] = {}
        scoped["user_mode"] = yield fact(
            SystemdNeedDaemonReload,
            SAFE_UNIT,
            user_mode=True,
            name="Read SystemdNeedDaemonReload (safe unit, user_mode=True)",
        )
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
                scoped[label] = yield fact(
                    SystemdNeedDaemonReload,
                    SAFE_UNIT,
                    **scope,
                    name=f"Read SystemdNeedDaemonReload (safe unit, {label})",
                )
        print(f"== {host.name}: Need daemon reload (SystemdNeedDaemonReload) ==")
        print(
            json.dumps(
                {
                    "system": {
                        "unit": web_server_unit(host),
                        "pending": pending_system,
                    },
                    "scoped_safe_unit": scoped,
                },
                indent=2,
                sort_keys=True,
            )
        )
        # The baseline's stateless contract: no fact read, always a change.
        yield op(
            systemd.daemon_reload,
            name="Reload systemd daemon",
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        # The state-gated form: yielded only while a reload is pending for the
        # unit (its loaded fragment went stale, or a new override shadows it),
        # so a converged host plans no change.
        yield op(
            systemd.daemon_reload,
            name="Reload if the web server unit is stale",
            unit=web_server_unit(host),
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        # Per-user manager reloads need no escalation and always succeed; the
        # named-user form is guarded on static inventory data.
        yield op(
            systemd.daemon_reload,
            name="Reload the login user's manager",
            user_mode=True,
            no_block=True,
            force=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.daemon_reload,
            name="Reload the named user's manager",
            user_mode=True,
            user_name=user,
            no_block=True,
            force=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        # The system manager's machine-scoped forms stay state-gated on the
        # safe unit: a machine-scoped system daemon-reload needs interactive
        # authentication even under sudo, and the static safe unit is not
        # pending.
        yield op(
            systemd.daemon_reload,
            name="Reload if the safe unit is stale for the named user session",
            unit=SAFE_UNIT,
            machine=".host",
            user_name=user,
            no_block=True,
            force=True,
            sudo=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.daemon_reload,
            name="Reload if the safe unit is stale for user_name alone",
            unit=SAFE_UNIT,
            user_name=user,
            no_block=True,
            force=True,
            sudo=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )
        yield op(
            systemd.daemon_reload,
            name="Reload if the safe unit is stale in the named user manager",
            unit=SAFE_UNIT,
            user_mode=True,
            machine=".host",
            user_name=user,
            no_block=True,
            force=True,
            when=(is_ubuntu_or_redhat, has_login_user),
        )

    return deploy


__all__ = ["factory"]

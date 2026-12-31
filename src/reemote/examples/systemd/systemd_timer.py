# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Install a systemd timer unit file with ``systemd.timer``.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh).

``systemd.timer`` is a reemote original. It renders a ``.timer`` unit file from
typed ``on_calendar`` and ``persistent`` fields: ``on_calendar`` accepts one
calendar expression or a tuple rendered as repeated ``OnCalendar=`` lines, and
``persistent`` renders ``Persistent=true`` or ``Persistent=false`` so missed
runs are caught up after downtime. An optional ``description`` adds a
``[Unit]`` section; the ``[Install]`` section enables the timer in
``timers.target``. A bare unit name gains ``.timer`` and other unit suffixes
are rejected. The file is written only when the rendered content differs from
what is already there (idempotent through the in-namespace content fact), then
chains ``systemctl daemon-reload`` so systemd re-reads the unit;
``present=False`` removes the file (and reloads) instead.

The write follows the ``dnf.repo`` spool pattern: an **unprivileged** scp
transfer spools the rendered unit file into a dest-derived ``/tmp`` directory,
then an **elevated** ``sh -c`` install creates the parent directory, copies the
file into place, ``chmod 0644`` it and removes the spool. Only the install is
escalated -- the transfer itself never is -- so the request is flagged
``sudo=True`` while the file lands root-owned with predictable permissions.
``global_scope=True`` selects the all-users unit-file tree under
``/etc/systemd/user`` instead and manages only the file itself (no manager
reload can be chained in that scope, and it cannot be combined with
``user_mode``/``machine``/``user_name``). ``daemon_reload`` defaults to True for
system scope and False for global scope, and an explicit True is rejected
globally; ``no_block`` and ``force`` are forwarded to the chained daemon-reload.

The wave yields the *same* system timer request twice to show idempotence: the
second is a guaranteed no-op in the apply phase, because the fresh per-step fact
cache now sees the rendered content the first step installed. It also installs
a second timer in the all-users ``global_scope=True`` tree for the nonexistent
``reemote-example-global`` unit so that scope is exercised without any manager
command. No timer is enabled or started, so the wave never schedules a job on
the host.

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
(``present=False``; the system removal also daemon-reloads with
``no_block``/``force``) that remove the system and global timer files again. The
trailing cleanup requests run when the preceding requests succeed; a failing
request aborts the wave before them.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd/systemd_timer.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat

from reemote import op, systemd

# The system-scope timer name; a bare name gets ``.timer`` appended.
UNIT = "reemote-example"

# Two schedules render as two OnCalendar= lines. An immutable module-level
# constant, so every request carries the same tuple (a mutable container would
# be an unhashable kwarg).
SCHEDULES = ("Mon..Fri *-*-* 06:00:00", "Sat,Sun *-*-* 12:00:00")

# The nonexistent unit used to exercise the all-users global scope.
GLOBAL_UNIT = "reemote-example-global"
GLOBAL_SCHEDULE = "daily"


def factory() -> Deploy:
    """Build the timer-unit deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        yield op(
            systemd.timer,
            name="Install the example timer",
            unit=UNIT,
            on_calendar=SCHEDULES,
            persistent=True,
            description="Reemote example timer",
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.timer,
            name="Re-install the example timer (no-op)",
            unit=UNIT,
            on_calendar=SCHEDULES,
            persistent=True,
            description="Reemote example timer",
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.timer,
            name="Install a timer in the all-users unit-file scope",
            unit=GLOBAL_UNIT,
            on_calendar=GLOBAL_SCHEDULE,
            persistent=False,
            global_scope=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.timer,
            name="Remove the example timer",
            unit=UNIT,
            present=False,
            no_block=True,
            force=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd.timer,
            name="Remove the example all-users timer",
            unit=GLOBAL_UNIT,
            present=False,
            global_scope=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

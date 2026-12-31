# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Kill the running web server's master process by PID with ``server.kill``.

This local wave shows how a deploy drives ``server.kill`` on Ubuntu, RedHat
and Alpine hosts: it converges the family's web server, reads the live process
table through a ``Processes`` fact barrier, sends ``SIGTERM`` to the daemon's
master process, and restores the web server to running and enabled.

``server.kill`` mirrors the baseline ``server.kill`` for sending a signal to a
running process. Like the baseline, the operation takes an explicit ``pid``
(and an optional ``signal``, default ``TERM``): discovering *which* PID to kill
is the caller's job, and this wave demonstrates the barrier-safe way to do it.
The operation itself is stateless and non-idempotent -- it reads no fact and
always yields one ``kill -<signal> <pid>`` command, so every planned kill shows
as a change and a repeat request kills again. The signal flag and the PID are
shell-quoted, so a signal string carrying metacharacters reaches ``kill``
literally. The request is elevated because the master process runs as root;
the run-as user and any password come from the inventory ``privilege`` section,
never from the operation.

The deploy cannot read ``Processes`` itself (the generator is synchronous) but
it can park on a ``fact`` barrier: ``yield fact(server.Processes, ...)`` makes
the wave driver read the process table on the host and send the ``{pid: info}``
mapping back into the generator, which then builds the kill request from that
live value. The helper :func:`master_pid` filters the table to processes whose
``command`` column equals the daemon name -- stripping the BusyBox ``ps``
parser's trailing colon (``nginx`` rewrites its argv, so the five-column parse
yields ``"nginx:"`` where the seven-column one reports the kernel's ``comm``,
``"httpd"``) -- and takes the **lowest** matching PID. nginx and httpd rewrite
their process title (``nginx: master process ...``) and fork their workers from
the master, so the master carries the lowest PID of the family and the workers
exit when it does. Killing every match instead would race with that shutdown:
the second ``kill`` would target a PID the first one had already reaped, exit
non-zero and abort the run with ``CommandError``.

The daemon is the family's own, chosen from static inventory data:
``process_name`` answers ``httpd`` for the ``"RedHat"`` hosts and ``nginx`` for
the ``"Ubuntu"`` and ``"Alpine"`` ones, and the same name selects the unit
``web_server_unit`` manages. Elevation and init system follow the same static
``host.family``: the Ubuntu and RedHat hosts use ``systemd.service`` with
``sudo`` (and ``daemon_reload=True``, because the unit file may be seconds
old), while the Alpine host ships no ``sudo`` binary, so its service requests
are ``openrc.service`` under ``doas`` and so is its kill.

**The wave converges the web server before the barrier.** ``systemd.service``
(``systemctl start``/``enable``) on the systemd hosts and ``openrc.service``
(``rc-service nginx start``, ``rc-update add nginx default``) on the OpenRC one
run first, so the master PID is in the table the barrier reads and a second
invocation finds the process again. On a host where the unit is already running
and enabled the start request plans no change, but it remains a guard: a kill
planned against a PID that has already exited is a ``CommandError``, not a
no-op. After the optional kill the deploy restores the web server to running
and enabled, so the shared hosts come back as the sweep found them. On Alpine
the kill leaves OpenRC's started marker in place and the service ``crashed``,
so the cleanup first yields ``rc-service nginx zap`` -- the stateless
:func:`reset_openrc_service` operation over the public ``RcServiceCommand``
descriptor, because reemote's ``openrc.service`` has no ``zap`` option -- to
clear the marker and then starts and enables the unit, which otherwise refuses
with "has already been started". The restoration rides the wave's own request
sequence (there is no separate cleanup pass), so a failure partway through
leaves the earlier steps in place.

This wave assumes the supporting software is already present on stock hosts:
the family's web server is installed and only needs starting. It does not
provision nginx or httpd itself. Target families are ``Ubuntu``, ``RedHat``
and ``Alpine``: a host outside those families returns before its first yield
and is never contacted, and every request carries its family's declarative
``when`` guard -- ``is_alpine`` on the OpenRC requests, ``is_ubuntu_or_redhat``
on the systemd ones and ``is_ubuntu_or_redhat_or_alpine`` on the kill -- so
the shared inventory visibly kills and restores on the supported hosts and
skips every other one. ``host.family`` is static inventory data and the guard
functions are module-level, so the guard decisions are stable. The run is
reversible when it completes: the kill is the only mutation and the restore
requests put the web server back as running and enabled. All request keyword
arguments stay hashable; the requests carry no lists or dicts.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/server/server_kill.py factory
"""

from collections.abc import AsyncGenerator, Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import (
    is_alpine,
    is_ubuntu_or_redhat,
    is_ubuntu_or_redhat_or_alpine,
)

from reemote import Command, OpContext, RcServiceCommand, op, openrc, server, systemd

# The signal to send. TERM is the operation's own default and the graceful one:
# both masters shut their workers down on it.
SIGNAL = "TERM"


def process_name(host: Host) -> str:
    """The daemon this family runs, as the ``Processes`` fact names it.

    ``httpd`` on the RedHat hosts, ``nginx`` on the Ubuntu and Alpine ones --
    the processes :func:`web_server_unit` manages. ``host.family`` is static
    inventory data, so the name is the same in the barrier result and the
    service requests.
    """
    return "httpd" if host.family == "RedHat" else "nginx"


def web_server_unit(host: Host) -> str:
    """The web-server unit this family manages (static data only).

    The unit name and :func:`process_name` agree by construction, which is what
    lets the start request guarantee that the process the barrier looks for is
    running by the time it reads the process table.
    """
    return process_name(host)


def master_pid(processes: dict[int, dict[str, Any]], name: str) -> int | None:
    """The lowest PID in ``processes`` whose ``command`` names ``name``.

    Strips the BusyBox ``ps`` parser's trailing colon from the command column
    so one comparison covers both the five-column ``"nginx:"`` spelling and the
    seven-column ``"httpd"`` one. The master process forks the workers, so it
    holds the lowest PID and its shutdown takes the rest of the family with it.
    A host with no matching process yields ``None`` and the deploy skips the
    kill request.
    """
    pids = sorted(
        pid
        for pid, info in processes.items()
        if str(info.get("command", "")).rstrip(":") == name
    )
    return pids[0] if pids else None


async def reset_openrc_service(
    ctx: OpContext, service: str, **kwargs: Any
) -> AsyncGenerator[Command]:
    """Clear a crashed OpenRC service's stale started marker.

    Killing the daemon out from under OpenRC leaves
    ``/run/openrc/started/<service>`` in place and ``rc-status`` reports
    ``crashed``; a later ``rc-service <service> start`` then refuses with
    "has already been started". ``rc-service <service> zap`` resets the state
    to ``stopped`` so the following start launches the daemon again. It is
    safe only after a clean stop (or on an already stopped/crashed service),
    which is why the deploy yields it before the ``openrc.service`` request
    starts and enables the unit again. This wave defines the stateless
    one-liner over the public ``RcServiceCommand`` descriptor because
    reemote's ``openrc.service`` has no ``zap`` option. ``**kwargs`` absorbs
    the global arguments ``op()`` already stripped.
    """
    ctx.changed = True
    ctx.reason = f"reset {service} to the stopped state"
    yield RcServiceCommand(service=service, action="zap")


def factory() -> Deploy:
    """Build the kill-the-web-server-master deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Start the web server, kill its master process, then restore it.

        The deploy starts the family's web server, parks on a
        ``server.Processes`` fact barrier, and kills the lowest matching PID
        when one exists. The service requests are idempotent: a converged host
        plans no change, and the restore requests bring the killed daemon back
        to running and enabled. On Alpine the restore first zaps the crashed
        service's stale started marker before starting the unit. A non-target
        family returns before the first yield and is never contacted; every
        request carries its family's ``when`` guard so a skipped step keeps its
        lockstep slot.
        """
        if not is_ubuntu_or_redhat_or_alpine(host):
            return
        doas = is_alpine(host)
        unit = web_server_unit(host)
        if doas:
            yield op(
                openrc.service,
                name="Start the web server",
                service=unit,
                running=True,
                enabled=True,
                doas=True,
                when=is_alpine,
            )
        else:
            yield op(
                systemd.service,
                name="Start the web server",
                service=unit,
                running=True,
                enabled=True,
                daemon_reload=True,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
        processes = yield fact(
            server.Processes,
            name="Read Processes",
        )
        name = process_name(host)
        pid = master_pid(processes, name)
        if pid is not None:
            yield op(
                server.kill,
                name=f"Kill the {name} master ({pid})",
                pid=pid,
                signal=SIGNAL,
                sudo=not doas,
                doas=doas,
                when=is_ubuntu_or_redhat_or_alpine,
            )
        if doas:
            yield op(
                reset_openrc_service,
                name="Clear the crashed web server marker",
                service=unit,
                doas=True,
                when=is_alpine,
            )
            yield op(
                openrc.service,
                name="Restore the web server",
                service=unit,
                running=True,
                enabled=True,
                doas=True,
                when=is_alpine,
            )
        else:
            yield op(
                systemd.service,
                name="Restore the web server",
                service=unit,
                running=True,
                enabled=True,
                daemon_reload=True,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )

    return deploy


__all__ = ["factory"]

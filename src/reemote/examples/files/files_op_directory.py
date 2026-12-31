# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Ensure a web-root directory on real hosts with files.directory.

This local wave drives the ``files.directory`` operation through reemote's
two-phase execution model: the deploy generator yields ``op(...)`` requests --
the ``www`` account steps, then the ``files.directory`` ones -- and the driver
materializes each against each host's real state. In the prepare phase the
operation is planned against the host's pre-deployment state (read-only fact
gathering over SSH) and nothing is sent; in the apply phase prepare runs again
and the requests apply in lockstep across hosts with the fresh per-step fact
cache.

The operation is idempotent: it reads the ``Directory`` fact once and
yields only the commands that close a gap. An absent path is created with
``mkdir -p``, then ``chmod``/``chown`` when ``mode``/``user``/``group`` are
requested; an existing directory re-runs only the ``chmod``/``chown`` whose
values differ from the fact's metadata. The deploy first ensures the
``www`` group and user, then ensures the same directory twice to prove
idempotence: the second directory request is a guaranteed no-op because
the first request's ``mkdir``/``chmod``/``chown`` are visible
to it through the fresh per-step fact cache -- exactly the "act, then read"
property the lockstep apply phase provides.

``/srv/web`` and the ``www`` ownership are root-owned, so both directory
requests carry the family's escalation tool: the driver wraps every shell in
it (the log shows ``$ sudo mkdir -p ...`` on sudo hosts, ``$ doas -n ...`` on
Alpine). The ``www`` account is not assumed to exist: the deploy's first two
requests ensure it with ``server.group`` and
``server.user`` (a system account with a nologin shell and no home), so
the ``chown`` never fails on an unknown user -- both steps are no-ops once
the account is there. The mode is ``755``, not ``750``: the facts read
*unprivileged*, so the web root must stay traversable by the login user
(and by the ``files_op_file.py`` sibling wave's ``File`` fact, which manages
a config file inside it). The deploy opens with ``Groups``, ``Users`` and
``FileExists`` fact barriers that read the pre-state before any change, so a
closing cleanup removes the directory first and then the ``www`` user and
group only when this run created them; pre-existing entries are left in
place. The baseline also offers ``force``/``force_backup`` here;
reemote keeps ``force`` (a non-directory is removed with ``rm -rf`` and
recreated; without it such a path raises ``ValueError``) but deliberately
drops the timestamped backup ``mv``, whose ``datetime.now()`` would differ
between the phases.

No ``when`` guard is carried here, and the elevation is family-aware: a stock
Alpine image ships no ``sudo`` at all -- only a passwordless ``doas`` -- so a
hard-coded ``sudo=True`` would render on the wire and fail there. Each elevated
request spreads ``privilege_kwargs(host.family)`` from ``reemote.utilities``,
which picks ``doas`` on Alpine and ``sudo`` elsewhere. The account pair needs
no per-family pin: ``server.group`` and ``server.user`` probe their own backend
by resolving the ``addgroup`` applet to the busybox binary, so the Ubuntu demo
host -- which ships that binary beside Debian's ``addgroup`` -- still gets the
shadow ``groupadd`` it wants (issue #89). Every other request is
family-neutral shell text, so the same deploy runs on every host in the
inventory, and plan and log show a real command (or "no change") in each host's
lockstep slot instead of a ``[skipped: when guard ...]`` line. The wave assumes
the account tools and ``mkdir``/``chmod``/``chown`` are present on stock hosts
and is reversible: the cleanup removes the directory and the ``www`` account it
created, leaving pre-existing entries in place.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/files/files_op_directory.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import privilege_kwargs

from reemote import FileExists, Groups, Users, files, op, server

# The web-root directory to ensure: root-owned path and ownership, so the
# requests are elevated. The ``www`` owner is provisioned by the deploy's
# first two requests. The mode is 755 so the unprivileged facts (and the
# files_op_file.py sibling) can traverse it.
WEB_DIR = "/srv/web"


def factory() -> Deploy:
    """Build the directory deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Ensure the www account, then the same directory twice for idempotence.

        The opening ``Groups``, ``Users`` and ``FileExists`` barriers read the
        pre-state before any change, so the branch on what this run creates is
        deterministic across the prepare and apply phases. The first two
        requests provision the ``www`` group and system user the directory
        requests chown to -- elevated, and no-ops once the account exists. The
        directory requests are elevated too: ``/srv/web`` and the ``www``
        ownership are root-owned. The octal mode spelling ``"755"`` normalises
        to the int the ``Directory`` fact reports, so a repeat reads as already
        in state; ``755`` (not ``750``) keeps the directory traversable by the
        login user, whose unprivileged fact reads need it. The closing cleanup
        removes the directory and the ``www`` account only when this run
        created them; pre-existing entries are left in place.
        """
        become = privilege_kwargs(host.family)
        existing_groups = yield fact(Groups, name="Read Groups")
        existing_users = yield fact(Users, name="Read Users")
        web_dir_exists = yield fact(
            FileExists, WEB_DIR, name=f"Read FileExists ({WEB_DIR})"
        )
        created_group = "www" not in existing_groups
        created_user = "www" not in existing_users
        created_dir = not web_dir_exists
        yield op(
            server.group,
            name="Ensure www group",
            group="www",
            system=True,
            **become,
        )
        yield op(
            server.user,
            name="Ensure www user",
            user="www",
            group="www",
            system=True,
            shell="/sbin/nologin",
            ensure_home=False,
            **become,
        )
        yield op(
            files.directory,
            name="Ensure web dir",
            path=WEB_DIR,
            mode="755",
            user="www",
            group="www",
            **become,
        )
        yield op(
            files.directory,
            name="Re-ensure web dir (no-op)",
            path=WEB_DIR,
            mode="755",
            user="www",
            group="www",
            **become,
        )
        if created_dir:
            yield op(
                files.directory,
                name="Remove web dir (cleanup)",
                path=WEB_DIR,
                present=False,
                **become,
            )
        if created_user:
            yield op(
                server.user,
                name="Remove www user (cleanup)",
                user="www",
                present=False,
                **become,
            )
        if created_group:
            yield op(
                server.group,
                name="Remove www group (cleanup)",
                group="www",
                present=False,
                **become,
            )

    return deploy


__all__ = ["factory"]

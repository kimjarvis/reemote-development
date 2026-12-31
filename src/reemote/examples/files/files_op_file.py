# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Manage a regular file on real hosts of every family with files.file.

This local wave drives the ``files.file`` operation through reemote's two-phase
execution model: the deploy generator yields ``op(...)`` requests -- the
``www`` account and directory prerequisites, then the ``files.file`` ones --
and the driver materializes each against each host's real state. In the
prepare phase the operation is planned against the host's pre-deployment state
(read-only fact gathering over SSH) and nothing is sent; in the apply phase
prepare runs again and the requests apply in lockstep across hosts with the
fresh per-step fact cache.

The operation is idempotent in exactly the ``files.directory`` shape: it
stats the path once through the ``File`` fact and yields only the commands
that close a gap. An absent file is created with ``touch``, then
``chmod``/``chown`` when ``mode``/``user``/``group`` are requested, and a
missing parent directory is ``mkdir -p``'d first (``create_remote_dir``,
on by default -- an *existing* parent is left alone, so manage its own
mode/owner with ``files.directory``, as the deploy below does). An
existing file re-runs only the
``chmod``/``chown`` whose values differ from the fact's metadata, and
``present=False`` removes a regular file with ``rm -f`` -- the primitive
``files.link``'s readlink-based check cannot provide.

The deploy first ensures the ``www`` group and user and the web-root
directory chain, then ensures the same file twice to prove idempotence:
the second file request is a guaranteed
no-op because the first request's ``touch``/``chmod``/``chown``
are visible to it through the fresh per-step fact cache -- exactly the
"act, then read" property the lockstep apply phase provides. Plain creation,
mode changes and ``present=False`` removal of a regular file are covered by
the live fixtures under ``tests/fixtures/live/files/file/``; the ``www``
ownership and root-owned ``/srv/web`` chain kept here cannot be expressed as
an isolated live scenario.

``/srv/web`` and the ``www`` ownership are root-owned, so those requests
carry the family's escalation tool: the driver wraps every shell in it (the
log shows ``$ sudo touch ...`` on sudo hosts, ``$ doas -n ...`` on Alpine).
The ``www`` account is not assumed to exist: the
deploy's first two requests ensure it with ``server.group`` and
``server.user`` (a system account with a nologin shell and no home), so
the ``chown`` never fails on an unknown user -- both steps are no-ops once
the account is there. The ``/srv/web`` and ``/srv/web/conf.d`` directories
are ensured ``755`` ``www:www`` by ``files.directory`` requests: the
``File`` fact reads *unprivileged*, so every parent must stay traversable
by the login user -- a ``750`` web root would hide the file from the fact
and every run would plan a re-create. The baseline
also offers ``force``/``force_backup`` here; reemote keeps ``force`` (a
non-file is removed with ``rm -rf`` and recreated; without it such a path
raises ``ValueError``) but deliberately drops the timestamped backup ``mv``,
whose ``datetime.now()`` would differ between the phases. The ``touch``
option is *not* used below: like the baseline's, it is deliberately
non-idempotent and would re-run the ``touch`` on every pass.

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
lockstep slot instead of a ``[skipped: when guard ...]`` line. The deploy
opens with ``Groups``, ``Users`` and ``FileExists`` fact barriers that read the
pre-state before any change, so a closing cleanup removes the config file, its
directories and the ``www`` account only when this run created them;
pre-existing entries are left in place. The wave assumes the account tools and
``mkdir``/``chmod``/``chown`` are present on stock hosts and is reversible.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/files/files_op_file.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import privilege_kwargs

from reemote import FileExists, Groups, Users, files, op, server

# The configuration file to ensure: a root-owned path and ownership, so the
# requests are elevated. The ``www`` owner is provisioned by the deploy's
# first two requests; the directory chain ahead of the file is kept
# login-user-traversable (755) so the unprivileged File fact can see it.
CONFIG_PATH = "/srv/web/conf.d/app.conf"
WEB_DIR = "/srv/web"
CONF_DIR = "/srv/web/conf.d"


def factory() -> Deploy:
    """Build the regular-file deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Ensure the www account and dirs, then the same owned file twice.

        The opening ``Groups``, ``Users`` and ``FileExists`` barriers read the
        pre-state before any change, so the branch on what this run creates is
        deterministic across the prepare and apply phases. The first two
        requests provision the ``www`` group and system user the file requests
        chown to -- elevated, and no-ops once the account exists. The next two
        keep the web-root chain ``755`` ``www:www``: the ``File`` fact reads
        unprivileged, so a non-traversable parent would hide the file and break
        the idempotence below. The file requests are elevated too: the path and
        the ``www`` ownership are root-owned. The octal mode spelling ``"640"``
        normalises to the int the ``File`` fact reports, so a repeat reads as
        already in state. The closing cleanup removes the config file, its
        directories and the ``www`` account only when this run created them;
        pre-existing entries are left in place.
        """
        become = privilege_kwargs(host.family)
        existing_groups = yield fact(Groups, name="Read Groups")
        existing_users = yield fact(Users, name="Read Users")
        config_exists = yield fact(
            FileExists, CONFIG_PATH, name=f"Read FileExists ({CONFIG_PATH})"
        )
        conf_dir_exists = yield fact(
            FileExists, CONF_DIR, name=f"Read FileExists ({CONF_DIR})"
        )
        web_dir_exists = yield fact(
            FileExists, WEB_DIR, name=f"Read FileExists ({WEB_DIR})"
        )
        created_group = "www" not in existing_groups
        created_user = "www" not in existing_users
        created_config = not config_exists
        created_conf_dir = not conf_dir_exists
        created_web_dir = not web_dir_exists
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
            name="Ensure web root",
            path=WEB_DIR,
            mode="755",
            user="www",
            group="www",
            **become,
        )
        yield op(
            files.directory,
            name="Ensure conf.d dir",
            path=CONF_DIR,
            mode="755",
            user="www",
            group="www",
            **become,
        )
        yield op(
            files.file,
            name="Ensure app config",
            path=CONFIG_PATH,
            mode="640",
            user="www",
            group="www",
            **become,
        )
        yield op(
            files.file,
            name="Re-ensure app config (no-op)",
            path=CONFIG_PATH,
            mode="640",
            user="www",
            group="www",
            **become,
        )
        if created_config:
            yield op(
                files.file,
                name="Remove app config (cleanup)",
                path=CONFIG_PATH,
                present=False,
                **become,
            )
        if created_conf_dir:
            yield op(
                files.directory,
                name="Remove conf.d dir (cleanup)",
                path=CONF_DIR,
                present=False,
                **become,
            )
        if created_web_dir:
            yield op(
                files.directory,
                name="Remove web root (cleanup)",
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

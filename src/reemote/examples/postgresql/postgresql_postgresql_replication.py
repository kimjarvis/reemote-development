# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather the ``postgresql.PostgresqlReplication`` fact on Linux hosts.

This local wave yields the public ``PostgresqlReplication`` fact through
the barrier-aware wave driver and prints each host's result as JSON. The
fact is a reemote-original visibility fact (the baseline has no
replication fact): it selects ``pg_stat_replication``, one entry per
connected standby, so a deployment can verify a replica is streaming and
in sync before promoting it or cutting traffic over. A primary with no
connected standbys reads as ``[]``.

The fact runs ``psql -Ac '<select>'`` as the login user first and, when
the server refuses that login, retries elevated as ``postgres`` --
``sudo -u postgres`` on Ubuntu/RedHat or ``doas -n -u postgres`` on
Alpine, the ``FileContents`` elevated-fallback precedent. The barrier
passes ``psql_user="postgres"``: the unprivileged attempt fails with
``Peer authentication failed for user postgres`` -- a refusal the fact
recognizes -- and the elevated retry reaches the role peer authentication
does admit. The target inventory entries must carry ``privilege =
{"sudo_user": "postgres"}`` on Ubuntu/RedHat or ``{"doas_user":
"postgres"}`` on Alpine so that retry runs as the ``postgres`` OS user;
no password is involved.

Each printed entry carries ``application_name``, ``client_addr``,
``state``, ``sync_state`` and ``replay_lag``. Hosts whose static
inventory family is not ``Ubuntu``, ``RedHat`` or ``Alpine`` return
before the fact barrier and are never contacted. The wave is read-only and
leaves no host artifacts behind, so it needs no cleanup. It assumes a
running PostgreSQL server with a ``psql`` client already present on the
target hosts (the library's ``postgresql`` provisioning wave installs and
removes it) and provisions nothing itself.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/postgresql/postgresql_postgresql_replication.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine

from reemote import PostgresqlReplication


def factory() -> Deploy:
    """Build the replication fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat_or_alpine(host):
            return
        replication = yield fact(
            PostgresqlReplication,
            psql_user="postgres",
            name="Read PostgresqlReplication",
        )
        print(f"== {host.name}: postgresql.PostgresqlReplication ==")
        print(json.dumps(replication, indent=2))

    return deploy


__all__ = ["factory"]

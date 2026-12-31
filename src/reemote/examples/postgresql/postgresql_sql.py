# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Execute arbitrary SQL on Ubuntu, RedHat and Alpine hosts.

This local wave shows how a deploy drives ``postgresql.sql`` through the
barrier-aware wave driver: a read-only ``PostgresqlTables`` fact barrier
reads the default database before any change, then the deploy runs the same
statement twice and drops the table it created.

``postgresql.sql`` mirrors the baseline's operation: it is *stateless* --
the statement always runs, in every apply -- the escape hatch for anything
the typed operations do not cover. Prefer a fact-comparing operation when
one exists, and a naturally idempotent statement (``CREATE ... IF NOT
EXISTS``, ``ALTER ... SET``) when it does not; this wave uses ``CREATE
TABLE IF NOT EXISTS`` so re-running it converges even though the operation
itself never reports a no-op. The SQL text appears verbatim in the plan
and apply log, so never embed credentials in it. The wave yields the
statement twice, the repeated-request form the live fixtures exercise with
one pass only.

A host that already carries ``public.deploy_marker`` returns right after
the opening fact barrier, so a pre-existing table is never dropped;
otherwise the closing ``postgresql.sql`` request drops the marker table
with ``DROP TABLE IF EXISTS``, leaving the host as found.

Every request passes ``psql_user="postgres"`` and spreads
``privilege_kwargs(host.family)``: ``sudo`` on Ubuntu and RedHat,
passwordless ``doas -n`` on Alpine, which has no ``sudo`` at all. The
target inventory entries must carry ``privilege = {"sudo_user":
"postgres"}`` on Ubuntu/RedHat or ``{"doas_user": "postgres"}`` on
Alpine, so the requests run as the ``postgres`` OS user and reach the
``postgres`` superuser role over the stock peer-authenticated local socket
-- no password is involved -- and fact reads the login user cannot answer
are re-read elevated through the same inventory privilege. No password
travels through operation arguments, plans or logs (the baseline's
``psql_password`` option is deliberately dropped namespace-wide). Every
request carries ``when=is_ubuntu_or_redhat_or_alpine``, the declarative
eligibility guard, and the deploy returns before its fact barrier on any
other family, so such a host is never contacted.

This wave assumes a running PostgreSQL server with a ``psql`` client
already present on the target hosts (the library's ``postgresql``
provisioning wave installs and removes it) and provisions nothing itself.
The run is reversible: the completed deploy removes what it created.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/postgresql/postgresql_sql.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import PostgresqlTables, op, postgresql

# A naturally idempotent statement: the second execution is a server-side
# no-op even though the stateless operation always reports a change.
MARKER_SQL = "CREATE TABLE IF NOT EXISTS public.deploy_marker (id integer)"

# The marker table this wave creates in the default database.
MARKER_SCHEMA = "public"
MARKER_TABLE = "deploy_marker"


def factory() -> Deploy:
    """Build the sql deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat_or_alpine(host):
            return
        become = privilege_kwargs(host.family)
        tables = yield fact(
            PostgresqlTables,
            psql_user="postgres",
            name="Read PostgresqlTables",
        )
        if any(
            table["schema"] == MARKER_SCHEMA and table["name"] == MARKER_TABLE
            for table in tables
        ):
            print(
                f"== {host.name}: {MARKER_SCHEMA}.{MARKER_TABLE} already "
                "exists; leaving the host untouched =="
            )
            return
        yield op(
            postgresql.sql,
            name="Ensure deploy marker table",
            sql=MARKER_SQL,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.sql,
            name="Ensure deploy marker table (again)",
            sql=MARKER_SQL,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.sql,
            name="Drop deploy marker table",
            sql="DROP TABLE IF EXISTS public.deploy_marker",
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )

    return deploy


__all__ = ["factory"]

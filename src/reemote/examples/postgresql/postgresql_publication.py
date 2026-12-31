# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Ensure a logical-replication publication on Linux hosts.

This local wave shows how a deploy drives ``postgresql.publication`` on the
three supported families: a read-only ``PostgresqlDatabases`` fact barrier
reads the cluster before any change, then the deploy ensures the ``appdb``
database exists, creates the table and the publication, and removes both
again so the host is left as found.

``postgresql.publication`` is a reemote-original operation managing
logical-replication publications: it reads the ``PostgresqlPublications``
fact for the database named by ``psql_database`` -- an absent publication
yields CREATE PUBLICATION ... FOR TABLE (the table set sorted and
schema-qualified) or FOR ALL TABLES with ``all_tables=True``, followed by
an owner ALTER when ``owner`` is given; an existing one reconciles its
table set and owner through ALTER PUBLICATION only where they differ.
Switching between FOR TABLE and FOR ALL TABLES raises ``OperationError``
-- drop the publication first. ``present=False`` drops it. Creating a
publication needs no special ``wal_level``; only actual replication does
(``wal_level=logical`` on the publisher, see ``postgresql.setting``).

The wave creates the published table (through the ``postgresql.sql`` escape
hatch with a naturally idempotent statement) and publishes it through a
schema-qualified table name (``public.users``), which passes the operation's
table normalizer unchanged; the live fixtures publish bare table names,
which it prefixes with ``public.``.

A host that already carries ``appdb`` returns right after the opening fact
barrier, so pre-existing state is never altered or dropped; otherwise the
closing ``present=False`` requests drop the publication and then the
``appdb`` database (and its ``users`` table), leaving the provisioned
server as found.

Every request passes ``psql_user="postgres"`` and spreads
``privilege_kwargs(host.family)``: ``sudo`` on Ubuntu and RedHat,
passwordless ``doas -n`` on Alpine, which has no ``sudo`` at all. The
target inventory entries must carry ``privilege = {"sudo_user":
"postgres"}`` on Ubuntu/RedHat or ``{"doas_user": "postgres"}`` on
Alpine, so the requests run as the ``postgres`` OS user and reach the
``postgres`` role over the stock peer-authenticated local socket -- no
password is involved -- and fact reads the login user cannot answer are
re-read elevated through the same inventory privilege. Every request
carries ``when=is_ubuntu_or_redhat_or_alpine``, the declarative eligibility
guard, and the deploy returns before its fact barrier on any other family,
so such a host is never contacted.

This wave assumes a running PostgreSQL server with a ``psql`` client
already present on the target hosts (the library's ``postgresql``
provisioning wave installs and removes it) and provisions nothing itself.
The run is reversible: the completed deploy removes what it created.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/postgresql/postgresql_publication.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import PostgresqlDatabases, op, postgresql

# The database, publication and published table: the demo names this wave
# creates and removes again.
APP_DB = "appdb"
PUBLICATION = "app_pub"
PUBLISHED_TABLE = "public.users"

# The table the publication covers, created through the sql escape hatch
# with a naturally idempotent statement (postgresql has no typed table
# operation).
USERS_SQL = "CREATE TABLE IF NOT EXISTS public.users (id integer, email text)"


def factory() -> Deploy:
    """Build the publication deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat_or_alpine(host):
            return
        become = privilege_kwargs(host.family)
        databases = yield fact(
            PostgresqlDatabases,
            psql_user="postgres",
            name="Read PostgresqlDatabases",
        )
        if APP_DB in databases:
            print(
                f"== {host.name}: {APP_DB!r} already exists; "
                "leaving the host untouched =="
            )
            return
        yield op(
            postgresql.database,
            name="Ensure app database",
            database=APP_DB,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.sql,
            name="Ensure users table",
            sql=USERS_SQL,
            psql_database=APP_DB,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.publication,
            name="Ensure app publication",
            publication=PUBLICATION,
            tables=(PUBLISHED_TABLE,),
            psql_database=APP_DB,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.publication,
            name="Drop app publication",
            publication=PUBLICATION,
            psql_database=APP_DB,
            present=False,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.database,
            name="Drop app database",
            database=APP_DB,
            present=False,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )

    return deploy


__all__ = ["factory"]

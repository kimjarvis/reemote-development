# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Ensure an application database on Ubuntu, RedHat and Alpine hosts.

This local wave shows how a deploy drives ``postgresql.database`` on the
three supported families: read-only ``PostgresqlDatabases`` and
``PostgresqlRoles`` fact barriers read the cluster before any change, then
the deploy creates the owner role and the database and removes both again
so the host is left as found.

``postgresql.database`` mirrors the baseline's operation and extends it
beyond creation: it reads the ``PostgresqlDatabases`` fact, creates an
absent database with the requested options, and reconciles an existing
one's OWNER, SET TABLESPACE, CONNECTION LIMIT and ALLOW_CONNECTIONS
through ALTER DATABASE only where they differ -- creation-only options
(template, encoding, locales) are reported as skipped rather than
pretended to change. Tablespaces resolve by NAME against
``PostgresqlTablespaces``' OIDs, fixing the baseline's comparison of the
name against the OID column, which never matched.

The wave yields the request form the live fixtures do not cover: a CREATE
DATABASE carrying an OWNER clause (``owner="app_user"`` with
``connection_limit=100``) -- the live fixtures create an ownerless
database and alter ownership afterwards. The owner role the clause names
is ensured first with ``postgresql.role``.

A host that already carries ``appdb`` or ``app_user`` returns right after
the opening fact barriers, so a pre-existing database or role is neither
altered nor dropped; otherwise the closing ``present=False`` requests drop
``appdb`` first and then ``app_user`` (reverse dependency order), leaving
the provisioned server as found.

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
guard, and the deploy returns before its fact barriers on any other
family, so such a host is never contacted.

This wave assumes a running PostgreSQL server with a ``psql`` client
already present on the target hosts (the library's ``postgresql``
provisioning wave installs and removes it) and provisions nothing itself.
The run is reversible: the completed deploy removes what it created.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/postgresql/postgresql_database.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import PostgresqlDatabases, PostgresqlRoles, op, postgresql

# The database and its owner role: the demo names this wave creates and
# removes again.
APP_DB = "appdb"
APP_ROLE = "app_user"


def factory() -> Deploy:
    """Build the database deploy.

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
        roles = yield fact(
            PostgresqlRoles,
            psql_user="postgres",
            name="Read PostgresqlRoles",
        )
        if APP_DB in databases or APP_ROLE in roles:
            print(
                f"== {host.name}: {APP_DB!r} or {APP_ROLE!r} already exists; "
                "leaving the host untouched =="
            )
            return
        yield op(
            postgresql.role,
            name="Ensure app owner role",
            role=APP_ROLE,
            login=True,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.database,
            name="Ensure app database",
            database=APP_DB,
            owner=APP_ROLE,
            connection_limit=100,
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
        yield op(
            postgresql.role,
            name="Drop app owner role",
            role=APP_ROLE,
            present=False,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )

    return deploy


__all__ = ["factory"]

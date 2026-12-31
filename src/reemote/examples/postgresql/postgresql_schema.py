# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Ensure an application schema on Ubuntu, RedHat and Alpine hosts.

This local wave shows how a deploy drives ``postgresql.schema`` on the three
supported families: read-only ``PostgresqlDatabases`` and ``PostgresqlRoles``
fact barriers read the cluster before any change, then the deploy ensures
the owner role and the ``appdb`` database exist, creates the schema and
restores the host.

``postgresql.schema`` is a reemote-original operation modeled on Ansible's
``postgresql_schema``: it reads the ``PostgresqlSchemas`` fact for the
database named by ``psql_database`` and manages one schema -- an absent
schema yields CREATE SCHEMA (with AUTHORIZATION when ``owner`` is given),
an existing one is re-owned through ALTER SCHEMA ... OWNER TO only when
the owner differs, and ``present=False`` drops it (``cascade=True``
appends CASCADE).

The wave creates the ``app`` schema with ``owner="app_user"``: an absent
schema yields CREATE SCHEMA ... AUTHORIZATION, the create-with-owner
branch the live fixtures do not cover (they create an ownerless schema and
re-own it afterwards).

A host that already carries ``appdb`` or ``app_user`` returns right after
the opening fact barriers, so pre-existing state is never altered or
dropped; otherwise the closing requests drop the ``app`` schema, the
``appdb`` database and finally the ``app_user`` role, leaving the
provisioned server as found.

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

    uv run reemote local inventory.json examples/postgresql/postgresql_schema.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import PostgresqlDatabases, PostgresqlRoles, op, postgresql

# The schema, the database holding it and the owner role: the demo names
# this wave creates and removes again.
APP_SCHEMA = "app"
APP_DB = "appdb"
APP_ROLE = "app_user"


def factory() -> Deploy:
    """Build the schema deploy.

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
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.schema,
            name="Ensure app schema",
            schema=APP_SCHEMA,
            owner=APP_ROLE,
            psql_database=APP_DB,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.schema,
            name="Drop app schema",
            schema=APP_SCHEMA,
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

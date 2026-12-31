# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Grant table privileges to application roles on Linux hosts.

This local wave shows how a deploy drives ``postgresql.privilege`` on the
three supported families: read-only ``PostgresqlDatabases`` and
``PostgresqlRoles`` fact barriers read the cluster before any change, then
the deploy ensures the grantee roles and the ``appdb`` database exist,
creates the table through ``postgresql.sql``, grants through the uncovered
forms and restores the host.

``postgresql.privilege`` is a reemote-original operation modeled on
Ansible's ``postgresql_privs``: it reads the ``PostgresqlPrivileges`` fact
for the grantee's current grants and touches only the difference --
``present=True`` grants just the missing privileges (``ALL`` expands to
the object type's full set), ``present=False`` revokes just the held
ones, and ``grant_option`` upgrades to WITH GRANT OPTION or withdraws only
the option. Objects are named by ``objects`` (bare or ``schema.name``) or
by ``all_in_schema``. ``role`` also accepts a tuple of grantees (Ansible's
``roles`` plural), each reconciled against its own grants, and the
``default_privs`` object type manages ALTER DEFAULT PRIVILEGES idempotently
against the ``PostgresqlDefaultPrivileges`` fact: ``objects`` names the
object classes (tables, sequences, functions, types, schemas),
``all_in_schema`` scopes IN SCHEMA and ``target_roles`` names the FOR ROLE
targets whose future objects the defaults cover.

The wave creates the table (through the ``postgresql.sql`` escape hatch
with a naturally idempotent statement) and grants through the forms the
live fixtures do not cover: schema-qualified object names
(``public.users``), the ``role`` tuple reconciling several grantees in one
request, and ``default_privs`` with a grantee tuple and a lowercase object
class (``tables``).

A host that already carries ``appdb``, ``app_user`` or ``report_user``
returns right after the opening fact barriers, so pre-existing state is
never altered or dropped; otherwise the closing requests revoke the table
and default privileges, drop ``appdb`` (which removes the ``public.users``
table) and then drop both grantee roles, leaving the provisioned server as
found.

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

    uv run reemote local inventory.json examples/postgresql/postgresql_privilege.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import PostgresqlDatabases, PostgresqlRoles, op, postgresql

# The database and the two grantee roles: the demo names this wave creates
# and removes again.
APP_DB = "appdb"
APP_ROLE = "app_user"
REPORT_ROLE = "report_user"

# The table the grants target, created through the sql escape hatch with a
# naturally idempotent statement (postgresql has no typed table operation).
USERS_SQL = "CREATE TABLE IF NOT EXISTS public.users (id integer, email text)"


def factory() -> Deploy:
    """Build the privilege deploy.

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
        if (
            APP_DB in databases
            or APP_ROLE in roles
            or REPORT_ROLE in roles
        ):
            print(
                f"== {host.name}: {APP_DB!r}, {APP_ROLE!r} or "
                f"{REPORT_ROLE!r} already exists; leaving the host untouched =="
            )
            return
        yield op(
            postgresql.role,
            name="Ensure app grantee role",
            role=APP_ROLE,
            login=True,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.role,
            name="Ensure reporting grantee role",
            role=REPORT_ROLE,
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
            postgresql.sql,
            name="Ensure users table",
            sql=USERS_SQL,
            psql_database=APP_DB,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.privilege,
            name="Grant SELECT and INSERT on users",
            privileges=("SELECT", "INSERT"),
            role=APP_ROLE,
            object_type="table",
            objects=("public.users",),
            psql_database=APP_DB,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        # Ansible's roles plural: one request reconciles both grantees
        # against their own grants -- app_user already holds SELECT, so only
        # report_user's grant is a change.
        yield op(
            postgresql.privilege,
            name="Grant SELECT on users to both grantees",
            privileges=("SELECT",),
            role=(APP_ROLE, REPORT_ROLE),
            object_type="table",
            objects=("public.users",),
            psql_database=APP_DB,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        # default_privs: tables app_user creates in the FUTURE carry SELECT
        # for both grantees. target_roles names the FOR ROLE target
        # explicitly (the database owner), so the SQL and the fact
        # comparison address the same role regardless of who connects.
        yield op(
            postgresql.privilege,
            name="Default SELECT on future app_user tables",
            privileges=("SELECT",),
            role=(APP_ROLE, REPORT_ROLE),
            object_type="default_privs",
            objects=("tables",),
            target_roles=APP_ROLE,
            psql_database=APP_DB,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.privilege,
            name="Revoke default SELECT on future app_user tables",
            privileges=("SELECT",),
            role=(APP_ROLE, REPORT_ROLE),
            object_type="default_privs",
            objects=("tables",),
            target_roles=APP_ROLE,
            psql_database=APP_DB,
            present=False,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.privilege,
            name="Revoke SELECT and INSERT on users",
            privileges=("SELECT", "INSERT"),
            role=APP_ROLE,
            object_type="table",
            objects=("public.users",),
            psql_database=APP_DB,
            present=False,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.privilege,
            name="Revoke SELECT on users from both grantees",
            privileges=("SELECT",),
            role=(APP_ROLE, REPORT_ROLE),
            object_type="table",
            objects=("public.users",),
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
            name="Drop app grantee role",
            role=APP_ROLE,
            present=False,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.role,
            name="Drop reporting grantee role",
            role=REPORT_ROLE,
            present=False,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )

    return deploy


__all__ = ["factory"]

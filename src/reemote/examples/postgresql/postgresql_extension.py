# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Install a PostgreSQL extension on Ubuntu, RedHat and Alpine hosts.

This local wave shows how a deploy drives ``postgresql.extension`` on the
three supported families: a read-only ``PostgresqlDatabases`` fact barrier
reads the cluster before any change, then the deploy ensures the ``appdb``
database exists, installs the extension into it and removes both again so
the host is left as found.

``postgresql.extension`` is a reemote-original operation modeled on
Ansible's ``postgresql_ext``: it reads the ``PostgresqlExtensions`` fact for
the database named by ``psql_database`` -- an absent extension yields
CREATE EXTENSION (with SCHEMA and VERSION when given), an installed one
reconciles a schema move (ALTER EXTENSION ... SET SCHEMA) and a version
update (ALTER EXTENSION ... UPDATE TO) only where they differ, and
``present=False`` drops it (``cascade=True`` appends CASCADE). The wave
installs ``pgcrypto``, which ships with PostgreSQL's contrib packages and
needs no ``shared_preload_libraries`` entry.

The wave installs ``pgcrypto`` without a ``schema`` argument: CREATE
EXTENSION names no schema (the server places the extension in its default
schema), the create form the live fixtures do not cover (they install with
an explicit schema and then move it).

A host that already carries ``appdb`` returns right after the opening fact
barrier, so pre-existing state is never altered or dropped; otherwise the
closing ``present=False`` requests drop the extension and then the
``appdb`` database it was installed in, leaving the provisioned server as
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
guard, and the deploy returns before its fact barrier on any other family,
so such a host is never contacted.

This wave assumes a running PostgreSQL server with a ``psql`` client
already present on the target hosts (the library's ``postgresql``
provisioning wave installs and removes it) and provisions nothing itself.
The run is reversible: the completed deploy removes what it created.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/postgresql/postgresql_extension.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import PostgresqlDatabases, op, postgresql

# The database and the extension this wave creates and removes again.
APP_DB = "appdb"
EXTENSION = "pgcrypto"


def factory() -> Deploy:
    """Build the extension deploy.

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
            postgresql.extension,
            name="Install pgcrypto extension",
            extension=EXTENSION,
            psql_database=APP_DB,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.extension,
            name="Drop pgcrypto extension",
            extension=EXTENSION,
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

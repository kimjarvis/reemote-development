# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Ensure an application role on Ubuntu, RedHat and Alpine hosts.

This local wave shows how a deploy drives ``postgresql.role`` on the three
supported families: a read-only ``PostgresqlRoles`` fact barrier reads the
cluster before any change, then the deploy creates the role, reconciles a
single attribute flag and drops the role again so the host is left as
found.

``postgresql.role`` mirrors the baseline's operation and extends it beyond
creation: it reads the ``PostgresqlRoles`` fact and renders every flag
explicitly as X/NOX pairs on CREATE (so the created role matches the
declared state rather than relying on server defaults). Every attribute
option is tri-state, matching the Ansible ``role_attr_flags`` partial
semantics: on an existing role only the flags the request lists are
reconciled through ``ALTER ROLE``, an unlisted attribute is never touched,
and a request naming no attribute at all is a presence-only no-op. The
baseline's alter branch compared option names against fact keys that never
exist and never actually altered anything.

The wave yields the request forms the live fixtures do not cover: the
``app_user`` role is created with ``login=False`` -- CREATE ROLE renders
NOLOGIN explicitly, where the live fixtures create login roles -- and the
second request lists only ``createdb``, reconciling just that one flag
through ALTER ROLE and leaving every unlisted attribute untouched (the
live fixtures alter two flags at once).

A host that already carries ``app_user`` returns right after the opening
fact barrier, so a pre-existing role is never altered or dropped;
otherwise the closing ``present=False`` request drops the role, leaving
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
guard, and the deploy returns before its fact barrier on any other family,
so such a host is never contacted.

This wave assumes a running PostgreSQL server with a ``psql`` client
already present on the target hosts (the library's ``postgresql``
provisioning wave installs and removes it) and provisions nothing itself.
The run is reversible: the completed deploy removes what it created.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/postgresql/postgresql_role.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import PostgresqlRoles, op, postgresql

# The role this wave creates, reconciles and drops again.
APP_ROLE = "app_user"


def factory() -> Deploy:
    """Build the role deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat_or_alpine(host):
            return
        become = privilege_kwargs(host.family)
        roles = yield fact(
            PostgresqlRoles,
            psql_user="postgres",
            name="Read PostgresqlRoles",
        )
        if APP_ROLE in roles:
            print(
                f"== {host.name}: {APP_ROLE!r} already exists; "
                "leaving the host untouched =="
            )
            return
        yield op(
            postgresql.role,
            name="Create NOLOGIN app role",
            role=APP_ROLE,
            login=False,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.role,
            name="Let the app role create databases",
            role=APP_ROLE,
            createdb=True,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )
        yield op(
            postgresql.role,
            name="Drop app role",
            role=APP_ROLE,
            present=False,
            **become,
            psql_user="postgres",
            when=is_ubuntu_or_redhat_or_alpine,
        )

    return deploy


__all__ = ["factory"]

# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Gather known Docker Compose projects on Ubuntu, RedHat and Alpine hosts.

This wave yields the public ``ComposeProjects`` fact, which runs ``docker
compose ls --all --format json`` and returns the raw Compose project rows,
including stopped projects. The gather is elevated with each family's own tool
(``sudo`` on Ubuntu and RedHat, passwordless ``doas`` on Alpine) because reading
the Docker socket requires root or group membership.

The wave reads with the default ``docker compose`` prefix. The retired script's
second gather with a custom ``compose_command`` prefix is omitted here:
``ComposeProjects`` inherits ``_ComposeFact.process`` without overriding it,
and that base ``process`` builds ``cls.command(*args)`` from positional
arguments only, silently ignoring a ``compose_command`` keyword argument.

Hosts outside the ``"Ubuntu"``, ``"RedHat"`` and ``"Alpine"`` families return
before the fact barrier and are never contacted. This wave assumes Docker and
Compose v2 are already present on the hosts; it is read-only and makes no host
changes. The fact result is printed as JSON.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/docker_compose_v2/docker_compose_v2_projects.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import ComposeProjects


def factory() -> Deploy:
    """Build the Compose projects fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat_or_alpine(host):
            return
        projects = yield fact(
            ComposeProjects,
            name="Read ComposeProjects",
            **privilege_kwargs(host.family),
        )
        print(f"== {host.name}: docker_compose_v2.ComposeProjects ==")
        print(json.dumps(projects, indent=2))

    return deploy


__all__ = ["factory"]

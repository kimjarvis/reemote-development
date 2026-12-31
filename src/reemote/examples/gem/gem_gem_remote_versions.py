# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Read the ``gem.GemRemoteVersions`` fact for one gem on real hosts.

This local wave yields the public ``GemRemoteVersions`` fact for ``rainbow``
with an explicit ``repository``, ``pre_release=True`` and ``norc=False``: the
query form the live fixtures do not cover. ``gem list --remote --all --exact
rainbow --source https://rubygems.org --prerelease`` is rendered (``--norc`` is
omitted so the host's ``.gemrc`` is honoured), and each host's answer is printed
as JSON.

``GemRemoteVersions`` runs ``gem list --remote --all --exact <name> --norc``
and parses the same rows as the installed-package fact. The result is a list of
``GemPackageInfo`` entries in RubyGems' newest-first order, with duplicate
name/version pairs removed and platform tags stripped. Repository and
prerelease choices do not alter the exact-name query. ``gem_home``, ``gem_path``
and ``gem_bin`` relocate the store or name a non-default ``gem`` executable when
a host needs them.

The live fixtures under ``tests/fixtures/live/gem/GemRemoteVersions/`` cover the
default query, the prerelease and explicit-repository queries, an empty answer
and a store-scoped query -- all with the default ``norc=True``. This wave keeps
the one query form the live scenarios do not cover: ``norc=False``, which
honours the host's ``.gemrc`` by omitting ``--norc``.

A successful empty answer is ``[]``. A failed remote command raises
``CommandError`` rather than masquerading as an empty repository, which is what
lets ``gem.packages(latest=True)`` fail loudly instead of claiming convergence.
The simulated test host shares one seeded catalog across repository and
prerelease variants; this real-host wave queries each host's configured source
independently.

Hosts whose static inventory family is not ``Ubuntu``, ``RedHat`` or ``Alpine``
return before the fact barrier and are never contacted. This wave assumes
RubyGems is already present on the host (it does not install the runtime or
RubyGems), makes no host changes and is read-only.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/gem/gem_gem_remote_versions.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact

from reemote import GemRemoteVersions

# Families the wave targets: every family the demo fleet supports carries the
# RubyGems client once provisioned.
SUPPORTED_FAMILIES = ("Ubuntu", "RedHat", "Alpine")

# The gem whose remote versions to read.
PACKAGE = "rainbow"

# The explicit query controls exercised by the fact barrier.
REPOSITORY = "https://rubygems.org"


def factory() -> Deploy:
    """Build the remote-version fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if host.family not in SUPPORTED_FAMILIES:
            return
        remote_versions = yield fact(
            GemRemoteVersions,
            PACKAGE,
            repository=REPOSITORY,
            pre_release=True,
            norc=False,
            name=f"Read gem.GemRemoteVersions({PACKAGE!r})",
        )
        print(
            f"== {host.name}: gem.GemRemoteVersions({PACKAGE}, "
            f"repository={REPOSITORY}, pre_release=True, norc=False) =="
        )
        print(json.dumps(remote_versions, indent=2))

    return deploy


__all__ = ["factory"]

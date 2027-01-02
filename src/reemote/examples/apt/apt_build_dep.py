# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Install a source package's build dependencies over a real SSH transport.

``apt.build_dep`` first simulates ``apt-get build-dep`` and runs the real
command only when apt proposes changes. Build-dependency resolution reads
source-package metadata, so the target needs a ``deb-src`` repository --
without one apt fails with ``E: You must put some 'deb-src' URIs in your
sources.list``, and reemote does not add source repositories automatically.
The example therefore installs its own prerequisite: the first request is
``apt.sources_file``, writing ``/etc/apt/sources.list.d/ubuntu-src.sources``
with ``types=("deb-src",)`` for the archive suite ``factory`` is built from.
Only the source type is declared, because the release's own
``ubuntu.sources`` already configures the binary index; ``signed_by`` points
at the archive keyring the host already trusts, and ``update_cache=True``
makes the operation append the ``apt-get update`` that fetches the source
indexes the build-dep step then reads. The wave yields that request twice,
the same convergence proof the build-dep gets: in the apply phase the write
from the first request is visible to the repeat through the fresh per-step
fact cache, so it plans nothing -- not even the refresh, which an
``apt.sources_file`` appends only on a real change. The gate itself is
``AptSources`` matching a repository wherever it is configured, so a host that
already carries that exact ``deb-src`` entry is a no-op too. The final request
then removes the file again (with another refresh), so the shared demo host
keeps exactly the apt sources it was swept with.

The deploy yields the build-dep request twice. The prepare phase plans both as
changes, while the apply phase installs on the first and reports the second as
a no-op through the fresh per-step fact cache. The optional
``update_cache=True`` refreshes package indexes before resolving build
dependencies; it is left unset on those two requests so the repeat is a
complete no-op -- the refresh the prerequisite needs already happened in the
step before them.

Because the prepare phase sends nothing, its fact reads still describe the
host as it was before the run: there the two build-dependency lines report
``changed: build-dependency simulation failed, will run anyway``, the
operation's fallback when the dry run cannot produce package counts, while the
apply phase -- after the source index has been written and fetched -- reports
real counts on the first request and the no-op on the second. A host that has
run the example before still has the packages installed (the wave removes
only the source file it added, never the dependencies -- installing them is
irreversible and left behind), so there both
apply-phase build-dependency lines read
``no change: build dependencies already present``.

The Ubuntu ``when`` guard skips hosts where apt is unavailable without
materializing the requests -- the prerequisite and the build-dep ride the same
guard, since a source index is only worth writing where apt will read it. The
wave assumes ``apt`` is already present on stock Ubuntu hosts and removes only
the source file it added: installed build dependencies are irreversible
artifacts and are left behind.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/apt/apt_build_dep.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu

from reemote import apt, op

# The prerequisite for ``apt.build_dep``: the Ubuntu archive's source index as
# a deb822 file, declaring the ``deb-src`` type only (the ``deb`` half already
# comes from the release's own ubuntu.sources) for the suite and component
# ``factory`` is built from. signed_by is a path, so nothing is fetched or
# installed: the file points at the archive keyring the host already trusts.
# Tuples keep the values hashable and identical across the two phases. Shared
# by the add request below and, by filename, the removal that undoes it.
UBUNTU_SOURCE_SOURCES = {
    "filename": "ubuntu-src",
    "types": ("deb-src",),
    "uris": ("http://archive.ubuntu.com/ubuntu",),
    "suites": ("noble",),
    "components": ("main",),
    "signed_by": "/usr/share/keyrings/ubuntu-archive-keyring.gpg",
}


def factory() -> Deploy:
    """Build the build-dependency deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Install factory's build dependencies, with the deb-src source they need.

        The first request writes the source index the operation needs and
        refreshes apt's indexes so the fetch covers it; the second carries the
        same arguments and is a no-op in the apply phase. The two
        build-dependency requests demonstrate convergence; the last removes the
        file again (and refreshes once more, so the source indexes go with it),
        leaving the host's apt sources as found.
        """
        yield op(
            apt.sources_file,
            name="Add the Ubuntu archive source index (deb-src)",
            update_cache=True,
            sudo=True,
            when=is_ubuntu,
            **UBUNTU_SOURCE_SOURCES,
        )
        yield op(
            apt.sources_file,
            name="Re-add the Ubuntu archive source index (no-op)",
            update_cache=True,
            sudo=True,
            when=is_ubuntu,
            **UBUNTU_SOURCE_SOURCES,
        )
        yield op(
            apt.build_dep,
            package="factory",
            name="Install build dependencies",
            sudo=True,
            when=is_ubuntu,
        )
        yield op(
            apt.build_dep,
            package="factory",
            name="Re-run build dependencies (no-op)",
            sudo=True,
            when=is_ubuntu,
        )
        yield op(
            apt.sources_file,
            name="Remove the Ubuntu archive source index",
            filename=UBUNTU_SOURCE_SOURCES["filename"],
            present=False,
            update_cache=True,
            sudo=True,
            when=is_ubuntu,
        )

    return deploy


__all__ = ["factory"]

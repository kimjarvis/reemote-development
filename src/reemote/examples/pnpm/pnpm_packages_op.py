# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Install, update and remove global pnpm packages with ``pnpm.packages``.

This local wave shows how a deploy drives ``pnpm.packages`` on Ubuntu, RedHat
and Alpine hosts through the barrier-aware wave driver: a ``PnpmPackages``
fact barrier snapshots each host's global packages and a ``Shell`` action
barrier reads the ``PATH`` that carries pnpm's configured global-bin-dir, then
the deploy yields the install, repeat, update and removal requests the host's
state calls for.

``pnpm.packages`` reads ``PnpmPackages`` and installs only missing names or
versions that do not satisfy an exact pin. Reemote's ``<pkg>=<version>``
spelling is translated to pnpm's native ``<pkg>@<version>`` token.
``latest=True`` updates installed, unpinned packages on every run because the
fact has no registry version to compare. Removal is version-aware but sends
bare package names.

The live fixtures under ``tests/fixtures/live/pnpm/`` cover the project-scoped
forms (``directory=...`` with ``dev=True``) and the module's other facts and
operations. This wave keeps the global write cycle that the live tree does
not stage, because it writes to the invoking user's real global pnpm tree: a
pinned package and an unpinned one are installed, the install is repeated to
converge to a no-op, the unpinned package is updated with ``latest=True``, and
both are removed and the removal repeated. Packages already present in the
opening ``PnpmPackages`` snapshot are skipped, so only packages the cycle
installed are removed and the host is restored when the deploy finishes.

No request is elevated: pnpm itself refuses an elevated global write
(``ERR_PNPM_SUDO_NOT_SUPPORTED``) because its global tree lives in the
invoking user's home directory. Every request carries an ``env`` ``PATH`` read
by the ``Shell`` action barrier: pnpm rechecks, on each ``--global add``, that
the directory it links executables into is on ``PATH``, and on the Ubuntu and
Alpine demo hosts the provisioner's ``~/.local/bin`` is exported only by a
login shell the transport never starts.

The deploy returns before its barriers on a family outside ``Ubuntu``,
``RedHat`` and ``Alpine``, so such a host is never contacted. This wave
assumes pnpm is already provisioned on the host (it does not install the
client) and is reversible: the completed deploy removes what it installed and
leaves pre-existing global packages alone.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/pnpm/pnpm_packages_op.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact

from reemote import PnpmPackages, Shell, act, op, pnpm

# Families the wave targets: every family the demo fleet supports carries the
# pnpm client once provisioned, so no request is family-guarded.
SUPPORTED_FAMILIES = ("Ubuntu", "RedHat", "Alpine")

# Global packages: one exact pin (translated to pnpm's ``is-number@6.0.0``) and
# one unpinned package that the ``latest=True`` request can update.
GLOBAL_PACKAGES = ("is-number=6.0.0", "ms")
LATEST_PACKAGES = ("ms",)

# Read pnpm's configured global-bin-dir back on the host and prepend it to the
# session PATH; a host with nothing to add echoes the session PATH unchanged.
# pnpm refuses ``--global add`` when that directory is not on PATH.
PNPM_GLOBAL_PATH_COMMAND = (
    "sh -c 'd=\"$(pnpm config get global-bin-dir 2>/dev/null)\"; "
    "if [ -n \"$d\" ] && [ -d \"$d\" ]; then "
    'printf "%s:%s\\n" "$d" "$PATH"; '
    "else printf \"%s\\n\" \"$PATH\"; fi'"
)


def _package_name(spec: str) -> str:
    """The bare package name of a reemote ``<pkg>=<version>`` spelling."""
    return spec.partition("=")[0]


def factory() -> Deploy:
    """Build the global pnpm package cycle deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if host.family not in SUPPORTED_FAMILIES:
            return
        installed = yield fact(
            PnpmPackages,
            name="Read PnpmPackages",
        )
        path_result = yield act(
            Shell,
            command=PNPM_GLOBAL_PATH_COMMAND,
            name="Read pnpm global PATH",
        )
        path = (
            (path_result["stdout"] or "").strip()
            if path_result["exit_status"] == 0
            else ""
        )
        env = (("PATH", path),) if path else None
        preexisting = frozenset(entry["name"] for entry in installed)
        packages = tuple(
            package
            for package in GLOBAL_PACKAGES
            if _package_name(package) not in preexisting
        )
        if not packages:
            return
        names = {_package_name(package) for package in packages}
        latest = tuple(
            package
            for package in LATEST_PACKAGES
            if _package_name(package) in names
        )
        yield op(
            pnpm.packages,
            name="Install global pnpm packages",
            packages=packages,
            env=env,
        )
        yield op(
            pnpm.packages,
            name="Repeat global install (no-op)",
            packages=packages,
            env=env,
        )
        if latest:
            yield op(
                pnpm.packages,
                name="Update unpinned global package",
                packages=latest,
                latest=True,
                env=env,
            )
        yield op(
            pnpm.packages,
            name="Remove global pnpm packages",
            packages=packages,
            present=False,
            env=env,
        )
        yield op(
            pnpm.packages,
            name="Repeat global removal (no-op)",
            packages=packages,
            present=False,
            env=env,
        )

    return deploy


__all__ = ["factory"]

# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Install, upgrade and remove RubyGems packages with ``gem.packages``.

This local wave shows how a deploy drives ``gem.packages`` on Ubuntu, RedHat
and Alpine hosts through the barrier-aware wave driver: read-only ``fact``
barriers read the installed gems and the relocated store before any change,
then the deploy yields the install, wildcard-convergence and removal requests
the host's state calls for.

``gem.packages`` installs, updates or removes RubyGems packages given as bare
names or ``<pkg>=<version>`` pins, system-wide (the default), into the invoking
user's gem directory (``user_install=True``), or into a store relocated with
``gem_home``/``gem_path``. The operation is idempotent on the ``GemPackages``
fact (``gem list --local``): a pinned request is present when one of its
installed versions satisfies the pin -- verbatim for a literal one, or by
``fnmatch`` for a wildcard such as ``rainbow=3.1.*`` (issue #81) -- and an
unpinned one when the name is installed at any version, so re-running is a
no-op. With ``latest=True``, every unpinned request instead reads
``GemRemoteVersions`` and converges on the newest *exact* remote version.

The live fixtures under ``tests/fixtures/live/gem/packages/`` already exercise
the operation's ordinary forms: single pinned and bare-string installs,
multi-version and multi-package requests, repeated requests (idempotence),
``latest=True`` (missing install, upgrade, already-newest no-op, version-pin
skip and option forwarding), every scoped removal shape, the no-op and
store-gate branches, the ``gem_source`` local-artifact install and the isolated
store options. This wave therefore yields only the request forms the live
scenarios do not cover:

* **System store with the family escalator** -- the live scenarios isolate
  every write into a ``${RUN_DIR}`` store, so the wave keeps the elevated
  system-store cycle: it installs the mixed pinned/unpinned tuple
  ``rainbow=3.1.1`` and ``paint``, converges through a wildcard pin, then
  removes both. The pin rides through to the install shell translated into
  gem's own grammar as ``rainbow:3.1.1``; removal renders ``--version 3.1.1``
  for the pin (gem's uninstall has no ``name:version`` token) and the bare-name
  ``paint`` goes with ``-a``. Every system request is elevated, because gem's
  root-owned ``GEM_HOME`` writes need root: ``sudo`` on Ubuntu and RedHat, and
  passwordless ``doas -n`` on the Alpine host, which has no ``sudo`` installed
  at all.
* **Wildcard convergence** -- a ``rainbow=3.1.*`` request follows the install.
  In the prepare phase it sees the gem absent and plans an install; apply
  re-evaluates against the fresh listing after the first request landed 3.1.1
  and reports no change, showing the ``fnmatch`` presence gate without feeding a
  glob requirement to gem's CLI.
* **Install controls** -- ``paint=2.3.0`` is installed with ``repository``,
  ``include_dependencies=False``, ``force=True``, ``norc=False``,
  ``pre_release=True``, ``include_doc=True``, ``env_shebang=True`` and
  ``build_flags`` set, so every non-source installation flag is rendered in the
  real command; notably ``include_doc=True`` (``--document``) and
  ``build_flags`` have no live scenario. The exact version it installed is
  removed again.
* **User scope** -- ``rainbow=3.1.1`` is installed into the invoking user's gem
  directory with ``user_install=True`` (unprivileged, no escalation) and removed
  with the same scope. A second pair installs and removes ``paint=2.3.0`` with
  ``override_platform_install_dir=True``, which resolves
  ``GemUserInstallDir`` and passes it as an explicit ``--install-dir`` with
  ``<dir>/bin`` as the default bindir.
* **Relocated store** -- ``rainbow=3.1.1`` is installed into
  ``/tmp/reemote-gem-example-store`` with ``gem_home``, ``gem_path`` and an
  explicit ``bindir`` under that tree, then removed again. The removal names
  only ``gem_home``: RubyGems 3.2 on CentOS Stream 9 builds a ``Gem::RDoc``
  unconditionally in ``gem uninstall``, so a ``GEM_PATH`` pinned solely to the
  relocated store hides the distro's ``rdoc`` gem and aborts the uninstall with
  ``uninitialized constant Gem::RDoc``; leaving the default lookup path keeps
  the same relocated ``GEM_HOME`` target. A store directory the run created is
  deleted again at the end of the deploy.

The opening ``GemPackages`` and ``FileExists`` fact barriers read the pre-state
before any change, so every removal is chosen from what the host had before the
run: a pinned removal is skipped when that exact version was already installed,
a bare removal when the name was already present, and the relocated-store
directory is deleted only when it did not exist before. Anything that was
already installed stays in place and the deploy restores the host before it
finishes. The user-scope and relocated-store requests write under the
connecting user's own directories and carry no escalation. The deploy reads the
family from the host's static ``family`` so both execution phases make the same
escalation decision, and returns before the fact barriers on a family outside
``Ubuntu``, ``RedHat`` and ``Alpine``.

No ``when`` guard is carried: gem is pure-Ruby tooling that all three families
ship once provisioned, so every request runs on every targeted host and the
elevation is family-aware through ``privilege_kwargs(host.family)`` in
``reemote.utilities`` (see ``examples/core/privilege/privilege_doas.py``). The
wave assumes RubyGems is already present on every host -- it is the runtime and
client, which this wave neither installs nor removes -- and is reversible: the
completed deploy removes what it installed and leaves pre-existing gems alone.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/gem/gem_packages.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import privilege_kwargs

from reemote import FileExists, GemPackages, files, gem, op

# Families the wave targets: every family the demo fleet supports carries the
# RubyGems client once provisioned, so no request is family-guarded.
SUPPORTED_FAMILIES = ("Ubuntu", "RedHat", "Alpine")

# A pinned gem and an unpinned gem for the system-store cycle. Module-level
# tuples, so the request kwargs stay hashable and identical in both phases.
PACKAGES = ("rainbow=3.1.1", "paint")
WILDCARD_PACKAGES = ("rainbow=3.1.*",)

# The install controls pair. ``paint=2.3.0`` is the newest published paint.
FLAGS_PACKAGES = ("paint=2.3.0",)
FLAG_REPOSITORY = "https://rubygems.org"
FLAG_BUILD_FLAGS = "--with-cflags=-O2"

# The user-scope pair: ordinary ``--user-install`` then the Fedora-style
# explicit ``--install-dir`` override.
USER_PACKAGES = ("rainbow=3.1.1",)
OVERRIDE_PACKAGES = ("paint=2.3.0",)

# The relocated store, its explicit bindir, and the gem installed there.
RELOCATED_STORE = "/tmp/reemote-gem-example-store"
RELOCATED_BINDIR = "/tmp/reemote-gem-example-store/bin"
RELOCATED_PACKAGES = ("rainbow=3.1.1",)


def _installed_pins(entries: list[dict[str, Any]]) -> frozenset[tuple[str, str]]:
    """The ``(name, version)`` pairs the pre-state fact reported."""
    return frozenset((entry["name"], entry["version"]) for entry in entries)


def _installed_names(entries: list[dict[str, Any]]) -> frozenset[str]:
    """The gem names present in the pre-state fact."""
    return frozenset(entry["name"] for entry in entries)


def _safe_to_remove(
    package: str,
    pre_names: frozenset[str],
    pre_pins: frozenset[tuple[str, str]],
) -> bool:
    """Whether removing ``package`` restores the pre-state rather than eating it.

    A pinned removal removes one exact version, so it only needs that pair to
    have been absent before the run; a bare removal deletes every installed
    version of the name (``-a``), so the whole name must have been absent.
    """
    name, separator, version = package.rpartition("=")
    if separator:
        return (name, version) not in pre_pins
    return package not in pre_names


def factory() -> Deploy:
    """Build the gem install/remove deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Exercise the uncovered system, user and relocated ``gem.packages``
        forms.

        The opening fact barriers read the system store, the user store, the
        relocated store and the store directory's existence before any change,
        so the removal and cleanup requests are chosen from the pre-state in
        both phases. Each install/remove pair converges to a no-op on a repeat.
        """
        if host.family not in SUPPORTED_FAMILIES:
            return
        become = privilege_kwargs(host.family)
        system_before = yield fact(GemPackages, name="Read system GemPackages")
        user_before = yield fact(
            GemPackages,
            user_install=True,
            name="Read user GemPackages",
        )
        relocated_before = yield fact(
            GemPackages,
            gem_home=RELOCATED_STORE,
            gem_path=RELOCATED_STORE,
            name=f"Read relocated GemPackages ({RELOCATED_STORE})",
        )
        store_exists = yield fact(
            FileExists,
            RELOCATED_STORE,
            name=f"Read FileExists ({RELOCATED_STORE})",
        )
        system_names = _installed_names(system_before)
        system_pins = _installed_pins(system_before)
        user_pins = _installed_pins(user_before)
        relocated_pins = _installed_pins(relocated_before)

        # System store: mixed pinned/unpinned tuple install, wildcard
        # convergence, then removal (pinned --version and bare -a). Repeats
        # are live-covered.
        yield op(
            gem.packages,
            name="Install rainbow and paint system-wide",
            packages=PACKAGES,
            **become,
        )
        yield op(
            gem.packages,
            name="Converge rainbow through a wildcard pin",
            packages=WILDCARD_PACKAGES,
            **become,
        )
        system_remove = tuple(
            package
            for package in PACKAGES
            if _safe_to_remove(package, system_names, system_pins)
        )
        if system_remove:
            yield op(
                gem.packages,
                name="Remove them again",
                packages=system_remove,
                present=False,
                **become,
            )

        # Install controls: repository, include_dependencies, force, norc,
        # pre_release, include_doc, env_shebang and build_flags. ``include_doc``
        # and ``build_flags`` have no live scenario.
        if ("paint", "2.3.0") not in system_pins:
            yield op(
                gem.packages,
                name="Install paint with every install control set",
                packages=FLAGS_PACKAGES,
                repository=FLAG_REPOSITORY,
                include_dependencies=False,
                force=True,
                norc=False,
                pre_release=True,
                include_doc=True,
                env_shebang=True,
                build_flags=FLAG_BUILD_FLAGS,
                **become,
            )
            yield op(
                gem.packages,
                name="Remove paint again",
                packages=FLAGS_PACKAGES,
                present=False,
                **become,
            )

        # User scope: ordinary --user-install, unprivileged.
        if ("rainbow", "3.1.1") not in user_pins:
            yield op(
                gem.packages,
                name="Install rainbow into the user gem directory",
                packages=USER_PACKAGES,
                user_install=True,
            )
            yield op(
                gem.packages,
                name="Remove rainbow from the user gem directory",
                packages=USER_PACKAGES,
                present=False,
                user_install=True,
            )

        # Override platform install dir: resolve GemUserInstallDir and pass it
        # as an explicit --install-dir, with <dir>/bin as the default bindir.
        if ("paint", "2.3.0") not in user_pins:
            yield op(
                gem.packages,
                name="Install paint with override_platform_install_dir",
                packages=OVERRIDE_PACKAGES,
                user_install=True,
                override_platform_install_dir=True,
            )
            yield op(
                gem.packages,
                name="Remove paint with override_platform_install_dir",
                packages=OVERRIDE_PACKAGES,
                present=False,
                user_install=True,
                override_platform_install_dir=True,
            )

        # Relocated store under /tmp: gem_home, gem_path and explicit bindir.
        # The install stages the gem for the gem_home-only removal below.
        if ("rainbow", "3.1.1") not in relocated_pins:
            yield op(
                gem.packages,
                name="Install rainbow into a relocated gem store",
                packages=RELOCATED_PACKAGES,
                gem_home=RELOCATED_STORE,
                gem_path=RELOCATED_STORE,
                bindir=RELOCATED_BINDIR,
            )
            # The removal names only gem_home: RubyGems 3.2 on CentOS Stream 9
            # builds a Gem::RDoc unconditionally in ``gem uninstall``, so a
            # GEM_PATH pinned solely to the relocated store hides the distro's
            # rdoc gem and aborts the uninstall with ``uninitialized constant
            # Gem::RDoc``. Leaving GEM_PATH at its default keeps the same
            # relocated GEM_HOME target.
            yield op(
                gem.packages,
                name="Remove rainbow from the relocated store",
                packages=RELOCATED_PACKAGES,
                present=False,
                gem_home=RELOCATED_STORE,
                bindir=RELOCATED_BINDIR,
            )
        if not store_exists:
            yield op(
                files.directory,
                name="Remove the relocated gem store",
                path=RELOCATED_STORE,
                present=False,
            )

    return deploy


__all__ = ["factory"]

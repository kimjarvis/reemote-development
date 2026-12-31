# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Empty the cargo registry/git caches or a staged project's target dir.

This local wave shows how a deploy drives ``cargo.cache_clean`` on both of its
directions through the barrier-aware wave driver: it stages a tiny Cargo project
under ``/tmp/reemote-cargo-example-project`` together with a fake ``cargo``
shim, cleans the staged project's build artifacts with ``path``, then empties
the connecting user's real registry and git caches with the default form.

``cargo.cache_clean`` empties the caches cargo keeps under the user's
``$CARGO_HOME`` -- ``registry`` (downloaded crate sources and archives) and
``git`` (cached git checkouts and databases) -- or runs ``cargo clean`` on a
project directory given via ``path``. The operation is deliberately
**stateless**: unlike the design sketch -- which wanted to gate the clean on a
``CargoCacheSize`` fact that reemote does not have -- it always fires when a
direction is selected, exactly like ``dnf.clean`` and ``go.cache_clean``, so any
size or schedule gate belongs in the deploy, not the operation. The plan shows
every selected request as changed; the run log shows the shells actually sent.

The live fixtures under ``tests/fixtures/live/cargo/cache_clean/`` cover the
scoped forms: cache removal with an explicit run-scoped ``cargo_home``, the
registry-only and git-only toggles, the nothing-selected no-op, and ``path``
against a real cargo binary with a scoped home. This wave keeps only the forms
those scenarios cannot isolate on a shared host. It stages a tiny Cargo project
(``Cargo.toml``, ``src/main.rs``, a stale ``target/release/stale-artifact`` and
an executable fake ``bin/cargo`` shim) with four ``files.install`` requests and
one ``files.file`` chmod. The ``path`` request then runs ``cargo clean
--manifest-path /tmp/reemote-cargo-example-project/Cargo.toml`` with the staged
shim first on its ``PATH`` and no ``cargo_home``, removing the staged target
tree -- the project-clean descriptor that does invoke the ``cargo`` binary,
without requiring cargo to be provisioned on the host. The second request is the
*default* cache removal with no ``cargo_home``: the host resolves
``${CARGO_HOME:-$HOME/.cargo}`` itself and empties both real caches, registry and
git -- the one request that touches state outside the staged project. Each
removal sits behind an ``if [ -d ]`` test, so the compound exits 0 even when a
cache was never populated, and it never touches the config file or the ``bin/``
tree.

Clearing the real caches is the disruptive half and is irreversible: the next
``cargo install``/``cargo build`` on that host re-downloads whatever it needs,
which costs a shared demo host some time but breaks nothing, since cargo refills
the cache on demand. The cache contents are not restored -- they are regenerable
-- while the wave's own staged project is removed by a final
``files.directory(present=False)`` request, so the host is left clean of the
example's files when the wave finishes.

No request flags ``sudo``: both cache trees belong to the *connecting user*, and
elevating would empty root's instead. The staged project lives under the user's
own ``/tmp``, and ``cargo clean`` on that project is equally unprivileged.

No request carries a ``when`` guard: the wave runs on every host the supplied
inventory holds -- the Alpine hosts, both RedHat hosts and the Ubuntu hosts --
because ``cargo.cache_clean`` acts on the *connecting user's* ``$CARGO_HOME``
the same way on every distribution, so no family is skipped. The cache-removal
shell is an ``if [ -d ]``-guarded ``rm -rf`` chain, so it works on every host;
the ``path`` request does invoke ``cargo clean``, so the wave stages a tiny
executable ``cargo`` shim and prepends it to that request's ``PATH``, keeping
the example hermetic and requiring no provisioned toolchain.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/cargo/cargo_cache_clean.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem

from reemote import cargo, files, op

# The throwaway project the deploy stages under /tmp, so the path-clean
# dimension is exercised without touching a real project or mutating outside the
# connecting user's own home. Module-level strings are hashable and identical in
# both phases.
PROJECT_DIR = "/tmp/reemote-cargo-example-project"
PROJECT_MANIFEST = (
    "[package]\n"
    'name = "reemote-cargo-example"\n'
    'version = "0.1.0"\n'
    'edition = "2021"\n'
)
PROJECT_MAIN = "fn main() {}\n"
STALE_ARTIFACT = "stale build artifact\n"

# The fake ``cargo`` shim staged under the demo project, so the ``path``
# request exercises the real ``cargo clean --manifest-path ...`` shell without
# depending on a provisioned cargo binary. It implements the one subcommand
# the example calls: remove the project's ``target`` directory.
FAKE_CARGO_BIN = f"{PROJECT_DIR}/bin"
FAKE_CARGO_PATH = (
    f"{FAKE_CARGO_BIN}:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
)
FAKE_CARGO_SCRIPT = (
    "#!/bin/sh\n"
    'if [ "$1" = "clean" ]; then shift; fi\n'
    'manifest=""\n'
    'while [ "$#" -gt 0 ]; do\n'
    '  if [ "$1" = "--manifest-path" ] && [ "$#" -gt 1 ]; then\n'
    '    manifest="$2"; shift 2\n'
    "  else\n"
    "    shift\n"
    "  fi\n"
    "done\n"
    '[ -n "$manifest" ] || exit 0\n'
    'dir=$(dirname "$manifest")\n'
    'if [ -d "$dir/target" ]; then rm -rf "$dir/target"; fi\n'
)


def factory() -> Deploy:
    """Build the cache-clean deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Stage the demo project, then exercise both uncovered cache-clean forms.

        Branch-free, so the request sequence is identical in the prepare and
        apply phases (a branch on a mutable fact would raise
        DeterminismError). The four ``files.install`` requests and one
        ``files.file`` chmod stage a tiny project and a fake cargo shim; the
        apply phase re-materializes each with a fresh fact cache, so the later
        ``cargo clean`` sees the project it just created. Every selected
        ``cargo.cache_clean`` request -- like the operation itself -- is
        stateless and reports changed on every run, and the final
        ``files.directory`` request removes the staged project so the host is
        left clean.

        No request is elevated: the cache trees and staged ``/tmp`` path belong
        to the connecting user, and a ``sudo`` clean would target root's trees
        instead.
        """
        yield op(
            files.install,
            name="Stage the demo Cargo.toml",
            content=PROJECT_MANIFEST,
            dest=f"{PROJECT_DIR}/Cargo.toml",
        )
        yield op(
            files.install,
            name="Stage the demo main.rs",
            content=PROJECT_MAIN,
            dest=f"{PROJECT_DIR}/src/main.rs",
        )
        yield op(
            files.install,
            name="Stage a stale build artifact",
            content=STALE_ARTIFACT,
            dest=f"{PROJECT_DIR}/target/release/stale-artifact",
        )
        yield op(
            files.install,
            name="Stage a fake cargo shim",
            content=FAKE_CARGO_SCRIPT,
            dest=f"{FAKE_CARGO_BIN}/cargo",
        )
        yield op(
            files.file,
            name="Make the fake cargo shim executable",
            path=f"{FAKE_CARGO_BIN}/cargo",
            mode=755,
        )
        yield op(
            cargo.cache_clean,
            name="Clean the staged project's build artifacts",
            path=PROJECT_DIR,
            env=(("PATH", FAKE_CARGO_PATH),),
        )
        yield op(
            cargo.cache_clean,
            name="Clean the registry and git caches",
        )
        yield op(
            files.directory,
            name="Remove the demo cargo project",
            path=PROJECT_DIR,
            present=False,
        )

    return deploy


__all__ = ["factory"]

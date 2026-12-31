# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Deploy Caddy from its official APT repository on Ubuntu hosts.

This local wave adds repository prerequisites, the Cloudsmith signing key and
APT repository, installs Caddy, writes a validated Caddyfile on ``:8083`` and
reconciles ``caddy.service``. The port avoids ``:80``, which a provisioned web
server may own. Configuration validation runs against the staged bytes before
the live file changes; the service reload is gated on a real content or
metadata change. DNS and firewall configuration remain the operator's
responsibility.

``apt.key`` takes a controller-side stream and a required ``dest`` keyring
name, not a URL; the key stream, key id and repository artifacts are shared
with the library ``caddy.provision`` wave. ``fact`` barriers preflight
installed packages, keys and sources so ``update=True`` is passed only when a
prerequisite or Caddy itself is missing, and non-Ubuntu hosts return before
any fact barrier. The wave assumes Ubuntu's base apt tooling (``gpg`` and apt)
is available on stock hosts.

The wave restores its own host changes at the end of the deploy: it puts back
the prior Caddyfile content/metadata and service running/enabled state, and
removes the repository, keyring and prerequisite packages only when they were
absent before the run. If Caddy itself was absent before the run, the package
installed by the wave is left installed (its repository is still removed only
if the wave added it).

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/caddy/deploy_caddy.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu

from reemote import (
    AptKeys,
    AptPackages,
    AptSources,
    CaddyConfig,
    CaddyServiceEnabled,
    CaddyServiceState,
    File,
    apt,
    caddy,
    files,
    op,
)
from reemote.provision.caddy.provision import (
    CADDY_KEY,
    CADDY_KEY_DEST,
    CADDY_KEYID,
    CADDY_KEYRING_PATH,
    CADDY_REPO_FILENAME,
    CADDY_REPO_SRC,
)

DEFAULT_PATH = "/etc/caddy/Caddyfile"
CADDYFILE = ':8083 {\n\trespond "Caddy is running"\n}\n'
PREREQUISITE_PACKAGES = (
    "debian-keyring",
    "debian-archive-keyring",
    "apt-transport-https",
    "curl",
)
REPO_URL = "https://dl.cloudsmith.io/public/caddy/stable/deb/debian"


def _source_matches(entry: dict[str, Any]) -> bool:
    """Whether one parsed ``AptSources`` entry is the Cloudsmith repository."""
    return (
        entry.get("type") == "deb"
        and entry.get("url") == REPO_URL
        and entry.get("distribution") == "any-version"
        and entry.get("components") == ["main"]
    )


def factory() -> Deploy:
    """Build the Ubuntu vendor-repository deploy and restore deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu(host):
            return
        content = yield fact(
            CaddyConfig, DEFAULT_PATH, name="Read current default Caddyfile"
        )
        meta = yield fact(File, DEFAULT_PATH, name="Read Caddyfile metadata")
        state = yield fact(CaddyServiceState, name="Read Caddy service state")
        enabled = yield fact(
            CaddyServiceEnabled, name="Read Caddy service enabled"
        )
        packages = yield fact(AptPackages, name="Read installed APT packages")
        keys = yield fact(AptKeys, name="Read APT trusted keys")
        sources = yield fact(AptSources, name="Read configured APT sources")

        original: tuple[str, str, str, str] | None = None
        if content is not None:
            if isinstance(meta, dict):
                original = (
                    content,
                    str(meta["mode"]),
                    str(meta["user"]),
                    str(meta["group"]),
                )
            else:
                original = (content, "644", "root", "caddy")
        running = state == "active"
        service_enabled = bool(enabled)
        installed = {entry["name"] for entry in packages}
        missing = tuple(
            package for package in PREREQUISITE_PACKAGES if package not in installed
        )
        caddy_was_installed = "caddy" in installed
        key_was_present = any(key.get("id") == CADDY_KEYID for key in keys)
        repo_was_present = any(_source_matches(entry) for entry in sources)

        yield op(
            apt.packages,
            name="Install Caddy repository prerequisites",
            packages=PREREQUISITE_PACKAGES,
            update=bool(missing),
            sudo=True,
            when=is_ubuntu,
        )
        yield op(
            apt.key,
            name="Add Caddy signing key",
            src=CADDY_KEY,
            dest=CADDY_KEY_DEST,
            keyid=CADDY_KEYID,
            sudo=True,
            when=is_ubuntu,
        )
        yield op(
            apt.repo,
            name="Add Caddy APT repository",
            src=CADDY_REPO_SRC,
            filename=CADDY_REPO_FILENAME,
            sudo=True,
            when=is_ubuntu,
        )
        yield op(
            caddy.packages,
            name="Install Caddy",
            update=not caddy_was_installed,
            sudo=True,
            when=is_ubuntu,
        )
        yield op(
            caddy.config,
            name="Install validated Caddyfile",
            content=CADDYFILE,
            reload=True,
            sudo=True,
            when=is_ubuntu,
        )
        yield op(
            caddy.service,
            name="Ensure Caddy running and enabled",
            sudo=True,
            when=is_ubuntu,
        )

        if original is None:
            yield op(
                caddy.config,
                name="Remove the example Caddyfile",
                path=DEFAULT_PATH,
                present=False,
                sudo=True,
                when=is_ubuntu,
            )
        else:
            orig_content, mode, user, group = original
            yield op(
                caddy.config,
                name="Restore the pre-existing Caddyfile",
                path=DEFAULT_PATH,
                content=orig_content,
                mode=mode,
                user=user,
                group=group,
                validate=True,
                reload=running,
                sudo=True,
                when=is_ubuntu,
            )
        yield op(
            caddy.service,
            name="Restore caddy.service state",
            service="caddy.service",
            running=running,
            enabled=service_enabled,
            sudo=True,
            when=is_ubuntu,
        )
        if not repo_was_present:
            yield op(
                apt.repo,
                name="Remove the Caddy APT repository",
                src=CADDY_REPO_SRC,
                filename=CADDY_REPO_FILENAME,
                present=False,
                sudo=True,
                when=is_ubuntu,
            )
        if not key_was_present:
            yield op(
                files.file,
                name="Remove the Caddy signing keyring",
                path=CADDY_KEYRING_PATH,
                present=False,
                sudo=True,
                when=is_ubuntu,
            )
        if missing:
            yield op(
                apt.packages,
                name="Remove the example repository prerequisites",
                packages=missing,
                present=False,
                sudo=True,
                when=is_ubuntu,
            )

    return deploy


__all__ = ["factory"]

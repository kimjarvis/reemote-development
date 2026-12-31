# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Install pam-u2f on RedHat with ``pam_u2f.install_pam_u2f``, then restore.

This local wave demonstrates only the RedHat dnf/EPEL branch of
``pam_u2f.install_pam_u2f``; the Ubuntu apt branch is covered by live fixtures
under ``tests/fixtures/live/pam_u2f/install_pam_u2f/``. The wave reads the
pre-run ``PamU2fInstalled`` and ``DnfPackages`` facts through barriers, asks
``install_pam_u2f`` to install the module when absent, and then removes only
what the wave itself installed so the host returns to its pre-run state before
the wave finishes. On RedHat ``install_pam_u2f`` enables ``epel-release`` and
installs ``pam-u2f``.

The wave assumes the host's package manager and ``pamu2fcfg`` tooling are
already provisioned as needed (the library's ``pam_u2f.provision`` wave
installs both ``pam-u2f`` and ``pamu2fcfg``). A host where ``pam_u2f.so`` was
already present before the run keeps all of its packages. On a host where the
module was absent, the cleanup removes ``pam-u2f`` and ``pamu2fcfg`` and, only
when the pre-run ``DnfPackages`` read found no installed package whose name
starts with ``epel-release`` (AlmaLinux 10 altarch preinstalls
``epel-release-almalinux-altarch``), removes ``epel-release`` as well.

Every request carries ``when=is_redhat`` and ``sudo=True`` (RedHat hosts use
``sudo``). Because the wave opens with fact barriers, the deploy returns before
its first yield on a non-RedHat host, so hosts in other families (including
Alpine) are never contacted.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/pam_u2f/pam_u2f_install.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_redhat

from reemote import DnfPackages, PamU2fInstalled, dnf, op, pam_u2f

# Packages removed on a host where pam_u2f.so was absent before the run.
REDHAT_PACKAGES = ("pam-u2f", "pamu2fcfg")
EPEL_PACKAGES = ("epel-release",)
EPEL_RELEASE_PREFIX = "epel-release"


def factory() -> Deploy:
    """Build the RedHat pam-u2f install-and-restore deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_redhat(host):
            return
        module_installed = yield fact(
            PamU2fInstalled,
            name="Read PamU2fInstalled",
        )
        packages = yield fact(
            DnfPackages,
            name="Read DnfPackages",
        )
        epel_installed = any(
            str(package.get("name", "")).startswith(EPEL_RELEASE_PREFIX)
            for package in packages
        )
        yield op(
            pam_u2f.install_pam_u2f,
            name="Install pam-u2f on RedHat",
            sudo=True,
            when=is_redhat,
        )
        if not module_installed:
            yield op(
                dnf.packages,
                name="Remove pam-u2f packages",
                packages=REDHAT_PACKAGES,
                present=False,
                sudo=True,
                when=is_redhat,
            )
            if not epel_installed:
                yield op(
                    dnf.packages,
                    name="Remove the EPEL repository this wave added",
                    packages=EPEL_PACKAGES,
                    present=False,
                    sudo=True,
                    when=is_redhat,
                )

    return deploy


__all__ = ["factory"]

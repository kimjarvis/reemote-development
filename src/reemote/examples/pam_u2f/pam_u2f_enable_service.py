# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Protect sudo with ``pam_u2f.enable_pam_u2f_service``, then restore.

This local wave appends an active ``pam_u2f.so`` rule to ``/etc/pam.d/sudo`` on
``Ubuntu`` and ``RedHat`` hosts only when no active pam-u2f auth rule exists;
existing PAM controls and options are never rewritten. The appended rule
carries ``nouserok`` so a user with no entry in the authfile is not locked out
by a missing mapping entry alone.

Two pieces of host state must be present first, and both are probed with
read-only fact barriers rather than assumed. ``/etc/pam.d/sudo`` must exist (the
operation refuses to invent a PAM stack and reports a missing one as an
``OperationError`` naming the host), and ``pam_u2f.so`` must be installed (PAM
treats a module it cannot load as a failure, so an ``auth required`` line naming
an absent module denies sudo to every user, ``nouserok`` or not). When either
probe fails, the deploy returns after its barriers without yielding any
operations, leaving the host untouched.

The wave assumes pam-u2f and ``pamu2fcfg`` are already installed on its hosts
and does not install them. When both probes pass, fact barriers have already
captured ``/etc/pam.d/sudo``'s prior content and metadata, and after the
``enable_pam_u2f_service`` request the wave restores the file from that snapshot
so the host returns to its pre-run state before the wave finishes. File
contents are never printed.

WARNING: a bad PAM stack can lock out sudo or login. Keep an independent root
shell or console session open, test the rule in a second session, and understand
that remote SSH does not automatically forward a local authenticator. Every
operation carries ``when=is_ubuntu_or_redhat`` and ``sudo=True``. Because the
wave opens with fact barriers, the deploy returns before its first yield on a
non-target family (including Alpine), so those hosts are never contacted.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/pam_u2f/pam_u2f_enable_service.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import (
    File,
    FileContents,
    FileExists,
    PamU2fInstalled,
    files,
    op,
    pam_u2f,
)

SERVICE = "sudo"
PAM_DIR = "/etc/pam.d"
SERVICE_PATH = f"{PAM_DIR}/{SERVICE}"

# ``nouserok`` keeps a user without an authfile entry from failing the required
# line on a host where no keys have been enrolled.
RULE = "auth required pam_u2f.so authfile=/etc/u2f_mappings cue nouserok"


def factory() -> Deploy:
    """Build the enable-service-and-restore deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        service_exists = yield fact(
            FileExists,
            path=SERVICE_PATH,
            name=f"Check {SERVICE_PATH} exists",
        )
        module_installed = yield fact(
            PamU2fInstalled,
            name="Read PamU2fInstalled",
        )
        content = yield fact(
            FileContents,
            path=SERVICE_PATH,
            name=f"Read prior {SERVICE_PATH} content",
        )
        meta = yield fact(
            File,
            path=SERVICE_PATH,
            name=f"Read prior {SERVICE_PATH} metadata",
        )
        if not (service_exists and module_installed):
            return
        yield op(
            pam_u2f.enable_pam_u2f_service,
            name="Require U2F for sudo",
            service=SERVICE,
            rule=RULE,
            pam_dir=PAM_DIR,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        if content is not None and isinstance(meta, dict):
            yield op(
                files.install,
                name=f"Restore {SERVICE_PATH}",
                content=content,
                dest=SERVICE_PATH,
                mode=str(meta["mode"]),
                user=str(meta["user"]),
                group=str(meta["group"]),
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
        else:
            yield op(
                files.file,
                name=f"Remove {SERVICE_PATH}",
                path=SERVICE_PATH,
                present=False,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )

    return deploy


__all__ = ["factory"]

# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Configure pam-u2f with ``pam_u2f.configure_pam_u2f``, then restore.

This local wave drives ``pam_u2f.configure_pam_u2f`` on ``Ubuntu`` and
``RedHat`` hosts through the barrier-aware wave driver. It writes the default
``/etc/security/pam_u2f.conf`` with active settings and a second, non-default
demonstration path with a different settings set, exercising the operation's
``settings`` and ``path`` arguments together. Matching content with incorrect
ownership or mode is repaired without rewriting it; the operation enforces
upstream's 4 KiB limit and installs as ``root:root``/``0644``.

The wave assumes pam-u2f is already installed on its hosts (for example with
the library's ``pam_u2f.provision`` wave) and does not install it. Four read-only
fact barriers capture each file's prior content and metadata before the deploy;
after the two configuration requests, the wave restores each path from that
snapshot (or removes it if it was absent), leaving the host in its pre-run state
before the wave finishes. File contents are never printed.

Every operation carries ``when=is_ubuntu_or_redhat`` and ``sudo=True``. Because
the wave opens with fact barriers, the deploy returns before its first yield on
a host outside ``Ubuntu`` and ``RedHat``, so non-target families are never
contacted. The run is reversible and self-restoring.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/pam_u2f/pam_u2f_configure.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import File, FileContents, files, op, pam_u2f

DEFAULT_PATH = "/etc/security/pam_u2f.conf"
DEMO_PATH = "/etc/security/reemote-example-pam_u2f.conf"

# Hashable (name, value) pairs: the default set keeps the mapping path and the
# cue/nouserok empty flags; the demonstration set adds an appid and origin with
# non-empty values and its own authfile path.
DEFAULT_SETTINGS = (
    ("authfile", "/etc/u2f_mappings"),
    ("cue", ""),
    ("nouserok", ""),
)
DEMO_SETTINGS = (
    ("appid", "pam://example.invalid"),
    ("authfile", "/var/lib/reemote-example/u2f_mappings"),
    ("cue", ""),
    ("origin", "https://example.invalid"),
)


def _restore_ops(
    path: str, content: str | None, meta: dict[str, Any] | None
) -> Generator[StageItem, Any]:
    if content is not None and isinstance(meta, dict):
        yield op(
            files.install,
            name=f"Restore {path}",
            content=content,
            dest=path,
            mode=str(meta["mode"]),
            user=str(meta["user"]),
            group=str(meta["group"]),
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
    else:
        yield op(
            files.file,
            name=f"Remove {path}",
            path=path,
            present=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )


def factory() -> Deploy:
    """Build the configure-and-restore deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        default_content = yield fact(
            FileContents,
            path=DEFAULT_PATH,
            name="Read prior default pam_u2f.conf content",
        )
        default_meta = yield fact(
            File,
            path=DEFAULT_PATH,
            name="Read prior default pam_u2f.conf metadata",
        )
        demo_content = yield fact(
            FileContents,
            path=DEMO_PATH,
            name="Read prior demo pam_u2f.conf content",
        )
        demo_meta = yield fact(
            File,
            path=DEMO_PATH,
            name="Read prior demo pam_u2f.conf metadata",
        )
        yield op(
            pam_u2f.configure_pam_u2f,
            name="Configure pam-u2f",
            settings=DEFAULT_SETTINGS,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            pam_u2f.configure_pam_u2f,
            name="Configure the non-default pam-u2f file",
            settings=DEMO_SETTINGS,
            path=DEMO_PATH,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        for path, content, meta in (
            (DEFAULT_PATH, default_content, default_meta),
            (DEMO_PATH, demo_content, demo_meta),
        ):
            yield from _restore_ops(path, content, meta)

    return deploy


__all__ = ["factory"]

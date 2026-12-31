# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Synchronize U2F credentials with ``pam_u2f.sync_u2f_mappings``, then restore.

This local wave drives ``pam_u2f.sync_u2f_mappings`` on ``Ubuntu`` and
``RedHat`` hosts: it writes the default ``/etc/u2f_mappings`` with multi-user
mappings, a non-default authfile with mode ``0440`` and a second user, and a
second non-default path with the empty mapping tuple (clearing the file to
empty text, a documented valid form). The operation replaces the complete
centralized file, installs it as ``root:root``, defaults to mode ``0600``, and
keeps credential contents out of plans and logs.

Enrollment is deliberately manual: run ``pamu2fcfg -u alice`` on a machine with
the authenticator attached and touch the key when prompted, then replace the
placeholder ``keyhandle,userkey,cosetype,options`` entries below (never private
keys). Keep an independent root or console session open when changing
authentication, and test any rule that consumes the authfile in a second
session; remote SSH does not automatically forward a local authenticator.

The wave assumes pam-u2f is already installed on its hosts and does not install
it. Fact barriers snapshot the content and metadata of all three authfiles
before the deploy; after the three sync requests, the wave restores or removes
each path from its snapshot so the host returns to its pre-run state before the
wave finishes. File contents are never printed.

Every operation carries ``when=is_ubuntu_or_redhat`` and ``sudo=True``. Because
the wave opens with fact barriers, the deploy returns before its first yield on
any other family, so non-target hosts are never contacted. The run is
reversible and self-restoring.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/pam_u2f/pam_u2f_sync_mappings.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import File, FileContents, files, op, pam_u2f

DEFAULT_AUTHFILE = "/etc/u2f_mappings"
DEMO_AUTHFILE = "/etc/reemote-example-u2f_mappings"
EMPTY_AUTHFILE = "/etc/reemote-example-u2f_mappings_empty"

# Hashable placeholder mappings: two users on the default path (one with two
# registered keys), one user on the non-default path, and the empty tuple that
# clears the second demonstration path.
DEFAULT_MAPPINGS = (
    (
        "alice",
        (
            "KEY_HANDLE_ALICE,PUBLIC_KEY_ALICE,1,",
            "KEY_HANDLE_ALICE_2,PUBLIC_KEY_ALICE_2,1,",
        ),
    ),
    ("bob", ("KEY_HANDLE_BOB,PUBLIC_KEY_BOB,1,",)),
)
DEMO_MAPPINGS = (("carol", ("KEY_HANDLE_CAROL,PUBLIC_KEY_CAROL,1,",)),)
DEMO_MODE = "0440"
EMPTY_MAPPINGS: tuple[tuple[str, tuple[str, ...]], ...] = ()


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
    """Build the sync-mappings-and-restore deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        default_content = yield fact(
            FileContents,
            path=DEFAULT_AUTHFILE,
            name="Read prior default authfile content",
        )
        default_meta = yield fact(
            File,
            path=DEFAULT_AUTHFILE,
            name="Read prior default authfile metadata",
        )
        demo_content = yield fact(
            FileContents,
            path=DEMO_AUTHFILE,
            name="Read prior demo authfile content",
        )
        demo_meta = yield fact(
            File,
            path=DEMO_AUTHFILE,
            name="Read prior demo authfile metadata",
        )
        empty_content = yield fact(
            FileContents,
            path=EMPTY_AUTHFILE,
            name="Read prior cleared-path authfile content",
        )
        empty_meta = yield fact(
            File,
            path=EMPTY_AUTHFILE,
            name="Read prior cleared-path authfile metadata",
        )
        yield op(
            pam_u2f.sync_u2f_mappings,
            name="Install enrolled U2F credentials",
            user_mappings=DEFAULT_MAPPINGS,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            pam_u2f.sync_u2f_mappings,
            name="Install credentials in a non-default 0440 authfile",
            user_mappings=DEMO_MAPPINGS,
            authfile=DEMO_AUTHFILE,
            mode=DEMO_MODE,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            pam_u2f.sync_u2f_mappings,
            name="Clear an authfile with the empty mapping tuple",
            user_mappings=EMPTY_MAPPINGS,
            authfile=EMPTY_AUTHFILE,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        for path, content, meta in (
            (DEFAULT_AUTHFILE, default_content, default_meta),
            (DEMO_AUTHFILE, demo_content, demo_meta),
            (EMPTY_AUTHFILE, empty_content, empty_meta),
        ):
            yield from _restore_ops(path, content, meta)

    return deploy


__all__ = ["factory"]

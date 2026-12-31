# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Enable persistent journal storage with ``systemd_journald.persistent``.

This local wave shows how a deploy reconciles persistent journal storage on
Ubuntu and RedHat hosts and then restores the host's original state. It is a
usage example, not part of the library.

``systemd_journald.persistent`` repairs ``/var/log/journal`` to
``root:systemd-journal`` mode ``2755``, manages a dedicated
``Storage=persistent`` drop-in, restarts journald when that configuration
changes, and flushes runtime logs into persistent storage. A later drop-in that
overrides the managed ``Storage=`` value raises ``ValueError`` so the conflict
is visible rather than silent. The wave yields the request twice to show
convergence: the second is a no-op once the drop-in, directory metadata and
effective storage setting are correct.

The wave opens with ``FileContents``, ``File`` and ``Directory`` fact barriers
for the dedicated ``99-reemote-persistent.conf``, its parent directory, and
``/var/log/journal``, plus a ``SystemdServiceState`` barrier for journald. Those
barriers read the pre-state before any change, so a non-regular or unreadable
managed path or a service state other than ``active``/``inactive`` fails closed
instead of being treated as absent or not running. The closing cleanup is
deterministic from that snapshot: it restores a pre-existing drop-in's content
and metadata or removes the drop-in the wave created, stops journald only when
the restored drop-in configuration actually differs from the managed state so
journald is not bounced merely to restore directory metadata, restores a
pre-existing ``/var/log/journal`` directory's metadata or
removes it only when it was absent before (so pre-existing journals are never
deleted), removes the drop-in directory when the wave created it, and finally
restores journald's original running state so the restored configuration loads
after the directory is back in place. A failing request aborts the wave before
the cleanup requests, so a partial apply is not silently reported as restored.

Every request carries ``when=is_ubuntu_or_redhat``, the declarative eligibility
guard from :mod:`reemote.utilities`; hosts outside the ``Ubuntu`` and
``RedHat`` families such as the OpenRC ``Alpine`` host return before the first
fact barrier and are never contacted. The directory, drop-in and service
mutations need root, so the requests are flagged ``sudo=True``.

**Host prerequisite.** systemd-journald ships in the baseline ``systemd``
package on Ubuntu and RedHat, so this wave assumes it is already present and
does not provision it. Enabling persistence is reversible through the trailing
cleanup; to disable persistence and remove the persistent directory
irreversibly, see ``systemd_journald_persistent_disable.py``.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd_journald/systemd_journald_persistent.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import (
    Directory,
    File,
    FileContents,
    SystemdServiceState,
    files,
    op,
    systemd,
    systemd_journald,
)

PERSISTENT_DIR = "/var/log/journal"
DROPIN_DIR = "/etc/systemd/journald.conf.d"
PERSISTENT_DROPIN_NAME = "99-reemote-persistent.conf"
PERSISTENT_DROPIN_PATH = f"{DROPIN_DIR}/{PERSISTENT_DROPIN_NAME}"
PERSISTENT_DROPIN_CONTENT = "[Journal]\nStorage=persistent\n"
MANAGED_DIRECTORY = ("2755", "root", "systemd-journal")
SERVICE_NAME = "systemd-journald"

# Only states whose running half is unambiguous may be snapshotted; anything else
# (None when systemctl cannot be read, failed, activating, ...) fails closed
# rather than guessing "not running".
SNAPSHOT_SERVICE_STATES = ("active", "inactive")


def _metadata_tuple(meta: Any) -> tuple[str, str, str]:
    """Return ``(mode, user, group)`` from a File/Directory fact mapping."""
    if not isinstance(meta, dict):
        raise TypeError(f"unexpected metadata: {meta!r}")
    return str(meta["mode"]), str(meta["user"]), str(meta["group"])


def factory() -> Deploy:
    """Build the persistent-storage enable/restore deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        content = yield fact(
            FileContents,
            PERSISTENT_DROPIN_PATH,
            name="Read persistent drop-in content",
        )
        dropin_meta = yield fact(
            File,
            PERSISTENT_DROPIN_PATH,
            name="Read persistent drop-in metadata",
        )
        dropin_dir_meta = yield fact(
            Directory,
            DROPIN_DIR,
            name="Read journald drop-in directory metadata",
        )
        directory_meta = yield fact(
            Directory,
            PERSISTENT_DIR,
            name="Read /var/log/journal metadata",
        )
        state = yield fact(
            SystemdServiceState,
            SERVICE_NAME,
            name="Read SystemdServiceState (systemd-journald)",
        )

        if dropin_meta is False:
            raise ValueError(
                f"{host.name}: {PERSISTENT_DROPIN_PATH} exists but is not "
                "a regular file"
            )
        if dropin_meta is None:
            if content is not None:
                raise ValueError(
                    f"{host.name}: {PERSISTENT_DROPIN_PATH} has content "
                    "but no stat metadata"
                )
            dropin = None
        else:
            if content is None:
                raise ValueError(
                    f"{host.name}: cannot read existing "
                    f"{PERSISTENT_DROPIN_PATH}; refusing to treat it as absent"
                )
            dropin = (content, *_metadata_tuple(dropin_meta))
        if dropin_dir_meta is False:
            raise ValueError(
                f"{host.name}: {DROPIN_DIR} exists but is not a directory"
            )
        dropin_dir_present = isinstance(dropin_dir_meta, dict)
        if directory_meta is False:
            raise ValueError(
                f"{host.name}: {PERSISTENT_DIR} exists but is not a directory"
            )
        directory = (
            _metadata_tuple(directory_meta)
            if isinstance(directory_meta, dict)
            else None
        )
        if state not in SNAPSHOT_SERVICE_STATES:
            raise ValueError(
                f"{host.name}: cannot determine {SERVICE_NAME} running state: "
                f"{state!r}"
            )
        was_running = state == "active"

        yield op(
            systemd_journald.persistent,
            name="Enable persistent journal storage",
            enabled=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            systemd_journald.persistent,
            name="Re-enable persistent journal storage (no-op)",
            enabled=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

        restores_config = False
        if dropin is None:
            restores_config = True
            yield op(
                systemd_journald.config,
                name="Remove the example persistent drop-in",
                dropin_name=PERSISTENT_DROPIN_NAME,
                present=False,
                restarted=False,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
        elif dropin[0] != PERSISTENT_DROPIN_CONTENT:
            restores_config = True
            orig_content, mode, user, group = dropin
            yield op(
                files.install,
                name="Restore the pre-existing persistent drop-in",
                content=orig_content,
                dest=PERSISTENT_DROPIN_PATH,
                mode=mode,
                user=user,
                group=group,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )

        if restores_config:
            # Stop before touching /var/log/journal: a running journald would
            # still have the example's config loaded and could resolve its
            # storage against the directory while it is removed or restored.
            # Directory-only restoration does not bounce journald, since a
            # restart would let a restored persistent configuration recreate
            # the directory the cleanup just removed.
            yield op(
                systemd.service,
                name="Stop journald before restoring persistent storage",
                service=SERVICE_NAME,
                running=False,
                restarted=False,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )

        if directory is None:
            yield op(
                files.directory,
                name="Remove /var/log/journal created by the example",
                path=PERSISTENT_DIR,
                present=False,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
        elif directory != MANAGED_DIRECTORY:
            mode, user, group = directory
            yield op(
                files.directory,
                name="Restore pre-existing /var/log/journal metadata",
                path=PERSISTENT_DIR,
                present=True,
                user=user,
                group=group,
                mode=mode,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )

        if not dropin_dir_present:
            yield op(
                files.directory,
                name="Remove the journald drop-in directory created by the example",
                path=DROPIN_DIR,
                present=False,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )

        yield op(
            systemd.service,
            name="Restore the journald service state",
            service=SERVICE_NAME,
            running=was_running,
            restarted=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

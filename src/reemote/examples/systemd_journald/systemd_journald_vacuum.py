# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Prune archived journals with ``systemd_journald.vacuum``.

This local wave shows how a deploy requests a size-gated journal vacuum on
Ubuntu and RedHat hosts. It is a usage example, not part of the library.

``systemd_journald.vacuum`` maps its options to ``journalctl --vacuum-size``,
``--vacuum-time`` and ``--vacuum-files``. The wave requests a single 500 MiB
ceiling: ``vacuum`` reads ``JournaldDiskUsage`` for the size request and skips
the command when current usage is already within that limit; otherwise it runs
``journalctl --vacuum-size=500M``. The age and count forms are covered by
``tests/fixtures/live/systemd_journald/vacuum/``, so this wave keeps only the
size-gated request.

Vacuuming deletes eligible archived journal files and requires root, so the
request is flagged ``sudo=True``. Vacuuming is irreversible -- deleted archive
files cannot be restored -- so the wave runs no cleanup pass; review the
dry-run plan before applying.

The request carries ``when=is_ubuntu_or_redhat``, the declarative eligibility
guard from :mod:`reemote.utilities`; hosts outside the ``Ubuntu`` and
``RedHat`` families such as the OpenRC ``Alpine`` host are skipped and never
contacted.

**Host prerequisite.** systemd-journald ships in the baseline ``systemd``
package on Ubuntu and RedHat, so this wave assumes it is already present and
does not provision it.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/systemd_journald/systemd_journald_vacuum.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat

from reemote import op, systemd_journald


def factory() -> Deploy:
    """Build the size-gated vacuum deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        yield op(
            systemd_journald.vacuum,
            name="Trim journald logs above 500M",
            size="500M",
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

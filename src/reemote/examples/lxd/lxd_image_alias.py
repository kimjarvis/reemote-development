# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Point an LXD image alias at a cached image on Ubuntu and RedHat hosts.

This local wave drives ``lxd.image`` and ``lxd.image_alias`` on real hosts
through the barrier-aware wave driver. ``lxd.image_alias`` reads the
``LxdImageAliases`` fact: an alias already targeting ``fingerprint`` is a no-op,
one pointing elsewhere is REPOINTED (delete then create), an absent one is
created, and ``present=False`` deletes it. Creating or repointing without a
``fingerprint`` raises ``ValueError`` -- and the daemon rejects an *unknown*
fingerprint at apply time, so a placeholder never works: the target must be the
real fingerprint of a cached image.

That fingerprint only exists after the cache request lands, so the wave reads
it through a ``fact`` barrier: ``run_waves`` applies each request before pulling
the next item, so the ``LxdImages`` barrier after the ``lxd.image`` request sees
the freshly cached image store and sends back its entries. The deploy looks up
the image carrying the ``ubuntu/24.04`` alias, takes its ``fingerprint``, and
builds the alias requests from that value in the same resumed step -- no
gather/snapshot/factory split is needed on the wave path. If no image carries
the alias (or the run failed before caching it) the deploy stops after printing
that finding rather than issuing a guessed fingerprint.

The alias deploy yields the same create request twice: the second is a
guaranteed no-op in the apply phase, because the first alias is visible to it
through the fresh per-step fact cache. Every request is flagged ``sudo=True``,
so the ``lxc`` client talks to the LXD daemon socket as root -- no password
travels through operation arguments, plans or logs.

**Host prerequisite.** This wave assumes LXD is already provisioned on the
hosts and does not provision it; provision it with the ``lxd.provision`` wave
first. On Ubuntu and RedHat that installs the ``lxd`` snap on the ``6/stable``
channel, enables EPEL ``snapd`` on RedHat, runs ``lxd init --auto`` and adds
the login user to the ``lxd`` group.

After the two alias requests the deploy restores the host by removing the
``ubuntu-noble`` alias and then the cached ``ubuntu/24.04`` image
(``present=False``), alias first because it points at the image. The trailing
cleanup requests run when the preceding requests succeed; a failing request
aborts the wave before them.

Every request carries ``when=is_ubuntu_or_redhat``, the declarative eligibility
guard: the shared predicate reads only **static** inventory data --
``host.family``, set by the ``"family"`` key of the inventory entry -- and stays
a stable module-level function. The driver skips a rejected request without
materializing it, so on hosts outside the ``"Ubuntu"`` and ``"RedHat"``
families neither the commands nor the facts behind them run, and plan and log
render the step as ``[skipped: when guard is_ubuntu_or_redhat]`` in its
lockstep slot. The deploy also returns before its fact barrier on a host
outside those two families, so a skipped host is never contacted.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/lxd/lxd_image_alias.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import lxd, op

# The image the deploy caches, and the local alias the barrier selects it by:
# the ubuntu: remote serves the container images, and lxd.image copies the
# reference under this alias (an already-cached image is a no-op).
CACHED_IMAGE = "ubuntu/24.04"
IMAGE_SOURCE = "ubuntu:24.04"

# The alias pointed at the cached image's fingerprint.
TARGET_ALIAS = "ubuntu-noble"


def factory() -> Deploy:
    """Build the image-alias deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return
        yield op(
            lxd.image,
            name=f"Cache the {CACHED_IMAGE} image",
            image=CACHED_IMAGE,
            source=IMAGE_SOURCE,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        images = yield fact(
            lxd.LxdImages,
            name="Read LxdImages",
        )
        entry = next(
            (
                image
                for image in images
                if any(
                    alias.get("name") == CACHED_IMAGE
                    for alias in image.get("aliases") or []
                )
            ),
            None,
        )
        if entry is None:
            print(
                f"== {host.name}: no image aliased {CACHED_IMAGE!r}; "
                "skipping the alias requests =="
            )
            return
        fingerprint = entry["fingerprint"]
        print(f"== {host.name}: {CACHED_IMAGE} -> {fingerprint} ==")
        print(json.dumps(entry, indent=2))
        yield op(
            lxd.image_alias,
            name="Point ubuntu-noble at the cached image",
            alias=TARGET_ALIAS,
            fingerprint=fingerprint,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            lxd.image_alias,
            name="Point ubuntu-noble at the cached image (again)",
            alias=TARGET_ALIAS,
            fingerprint=fingerprint,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            lxd.image_alias,
            name="Remove ubuntu-noble alias",
            alias=TARGET_ALIAS,
            present=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            lxd.image,
            name=f"Remove the cached {CACHED_IMAGE} image",
            image=CACHED_IMAGE,
            present=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

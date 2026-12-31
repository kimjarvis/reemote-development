# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Download URLs directly on the target hosts with files.download.

This local wave shows how a deploy drives ``files.download`` -- the host-side
download: the *target* runs ``curl`` (or ``wget``) itself, so the artifact
crosses the network once, straight onto the host, and never touches the control
machine. That is the shape to reach for when the fleet has internet egress and
your laptop -- or a locked-down control host -- does not.

It is the mirror image of ``files.download_url``, which fetches control-side and
pushes the bytes over scp. Neither subsumes the other:

* ``files.download_url`` -- the control machine fetches; the target needs no
  egress and no ``curl``/``wget``. The body is fetched once per phase and rides
  an unprivileged scp spool plus an elevated ``sh -c`` install.
* ``files.download`` -- the target fetches; the control machine can be offline.
  Every command is shell text, so one ``sudo``/``doas`` request covers the
  download, the digest check, the move and the metadata steps.

How it works:

* **Which tool.** ``Which`` picks ``curl`` when the host has it, then ``wget``,
  and otherwise renders pyinfra's ``( curl ... ) || ( wget ... )`` fallback -- so
  a host with one tool gets one clean command line and a host with neither fails
  at apply with both spellings visible in the log.
* **Spool, verify, move.** The body lands in a dest-derived ``/tmp`` spool file
  (``temp_dir`` overrides the directory), each pinned digest is verified *on the
  spool* with ``sha256sum``/``shasum``/``sha256`` spelling fallbacks, and only
  then is the spool renamed onto ``dest``. A failed fetch or a bad digest
  removes the spool and aborts the run, so a truncated or tampered artifact
  never replaces the destination (pyinfra verifies the installed file instead,
  after the move).
* **Idempotence** is pyinfra's ladder, read from facts rather than by re-running
  the tool: an absent ``dest`` downloads, ``force`` always does, ``cache_time``
  compares the host's own clock (``Date``) against the file's mtime, and each
  ``sha1sum``/``sha256sum``/``sha384sum``/``md5sum`` pin compares the digest the
  destination already holds. A converged file yields no commands -- but a
  changed ``user``/``group``/``mode`` is still reconciled without a re-download.

Reproducibility: pin ``sha256sum`` in production from the vendor's published
value -- the destination's digest then decides idempotence instead of a
re-fetch, and a tampered or truncated body fails before it is moved into place.
This example deliberately pins no digest: a hardcoded value for a live vendor
URL rots, and a stale one would fail the run rather than demonstrate it.

The wave downloads both artifacts, then repeats the same requests: the first
run creates the demo directory and writes both files, the repeats report no
change through the fresh per-step fact cache. The deploy opens with
``FileExists`` fact barriers on the directory and both files, read before any
change, so a final cleanup removes each of them only when this run created it;
pre-existing entries are left in place.

No ``when`` guard is carried here, and the elevation is family-aware: a stock
Alpine image ships no ``sudo`` at all -- only a passwordless ``doas`` -- so a
hard-coded ``sudo=True`` would render on the wire and fail there. Each elevated
request spreads ``privilege_kwargs(host.family)`` from ``reemote.utilities``,
which picks ``doas`` on Alpine and ``sudo`` elsewhere. The wave runs on every
family and assumes the host already has ``curl`` or ``wget`` (RedHat ships
``curl`` with ``rpm``) plus outbound HTTPS. It is reversible: the cleanup
removes only the files and directory it created, leaving pre-existing entries
in place.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/files/files_download.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import privilege_kwargs

from reemote import FileExists, files, op

# The two Docker CE artifacts, fetched by the *hosts*. The destinations are a
# neutral demo directory -- not the RedHat-only /etc/yum.repos.d and
# /etc/pki/rpm-gpg -- so the same deploy runs on every family.
DEMO_DIR = "/etc/reemote-download-demo"
REPO_URL = "https://download.docker.com/linux/centos/docker-ce.repo"
REPO_DEST = f"{DEMO_DIR}/docker-ce.repo"
KEY_URL = "https://download.docker.com/linux/centos/gpg"
KEY_DEST = f"{DEMO_DIR}/RPM-GPG-KEY-DOCKER"


def factory() -> Deploy:
    """Build the host-side download deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Download the Docker CE repo stanza and GPG key on each target host.

        The opening ``FileExists`` barriers read the pre-state before any
        change, so the branches on what this run creates are deterministic
        across the prepare and apply phases. The become spread elevates the
        whole request -- the fetch, the digest check, the ``mv`` into the
        root-owned directory and the metadata steps are all shell text, so one
        flag covers them (unlike ``files.download_url``, whose scp spool
        transfer never elevates). ``cache_time`` re-fetches a copy older than a
        day, which is how the repeated requests report no change without
        pinning a digest for a live vendor file. ``files.download`` requires
        the destination's parent directory to exist, so the deploy first
        ensures the demo directory with ``files.directory``. The closing
        cleanup removes each file and the demo directory only when this run
        created it; pre-existing entries are left in place.
        """
        become = privilege_kwargs(host.family)
        dir_exists = yield fact(
            FileExists, DEMO_DIR, name=f"Read FileExists ({DEMO_DIR})"
        )
        repo_exists = yield fact(
            FileExists, REPO_DEST, name=f"Read FileExists ({REPO_DEST})"
        )
        key_exists = yield fact(
            FileExists, KEY_DEST, name=f"Read FileExists ({KEY_DEST})"
        )
        created_dir = not dir_exists
        created_repo = not repo_exists
        created_key = not key_exists
        yield op(
            files.directory,
            name="Ensure demo download dir",
            path=DEMO_DIR,
            mode="0755",
            **become,
        )
        yield op(
            files.download,
            name="Download Docker CE repo",
            src=REPO_URL,
            dest=REPO_DEST,
            mode="0644",
            cache_time=86400,
            **become,
        )
        yield op(
            files.download,
            name="Download Docker CE GPG key",
            src=KEY_URL,
            dest=KEY_DEST,
            mode="0644",
            cache_time=86400,
            **become,
        )
        yield op(
            files.directory,
            name="Re-ensure demo download dir (no-op)",
            path=DEMO_DIR,
            mode="0755",
            **become,
        )
        yield op(
            files.download,
            name="Re-download Docker CE repo (no-op)",
            src=REPO_URL,
            dest=REPO_DEST,
            mode="0644",
            cache_time=86400,
            **become,
        )
        yield op(
            files.download,
            name="Re-download Docker CE GPG key (no-op)",
            src=KEY_URL,
            dest=KEY_DEST,
            mode="0644",
            cache_time=86400,
            **become,
        )
        if created_repo:
            yield op(
                files.file,
                name="Remove Docker CE repo (cleanup)",
                path=REPO_DEST,
                present=False,
                **become,
            )
        if created_key:
            yield op(
                files.file,
                name="Remove Docker CE GPG key (cleanup)",
                path=KEY_DEST,
                present=False,
                **become,
            )
        if created_dir:
            yield op(
                files.directory,
                name="Remove demo download dir (cleanup)",
                path=DEMO_DIR,
                present=False,
                **become,
            )

    return deploy


__all__ = ["factory"]

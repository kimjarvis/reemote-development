# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Extract a source tarball with files.unarchive (issues #21, #58, #73).

This local wave shows ``files.unarchive``, the pyinfra ``files.unarchive``
migration that closes issue #21 -- Ansible's ``unarchive`` parity for the
build-from-source path: it extracts an archive into a remote directory,
idempotently gated by ``creates``.

The geerlingguy.php-xdebug role is the canonical case. Its first task on the
default (and only) install path is::

    - name: Untar Xdebug.
      unarchive:
        src: "https://xdebug.org/files/xdebug-{{ php_xdebug_version }}.tgz"
        dest: "{{ workspace }}"
        creates: "{{ workspace }}/xdebug-{{ php_xdebug_version }}"
        copy: false

``copy: false`` means the source is a URL, not a controller-side file pushed
first; ``creates:`` skips the whole task once the extracted directory exists.
Before issue #21 that task needed a three-piece workaround -- a control-side
``urllib`` fetch, a ``files.put`` of the tarball into a ``/tmp`` spool, and a
``tar`` ``Shell`` action *outside* the deploys whose ``creates:`` idempotence
was reconstructed control-side from a ``FileExists`` snapshot. Here the whole
task collapses to ONE in-deploy request, restoring Ansible's one-task shape.

How it works:

* **URL or remote path.** ``src`` is auto-detected: an ``http(s)`` URL is
  fetched *control-side* as binary bytes (the ``_fetch_url_bytes`` seam
  ``files.fetch_url`` rides, without its text-only decode -- a ``.tgz`` body
  never raises), spooled to a URL-derived ``/tmp`` name over unprivileged scp,
  extracted, and the spool removed. Any other ``src`` is a remote path already
  on the target, extracted in place and left alone (pyinfra's
  ``remote_src=True``). The control-side fetch works when only the control
  machine has internet egress; the host needs ``tar`` (or ``unzip`` for a
  ``.zip``), never ``curl``/``wget``.
* **The creates gate.** ``creates`` is Ansible's idempotence, resolved
  in-operation through the ``FileExists`` fact (``test -e``, so it sees the
  extracted *directory* Ansible names). A converged host reports
  ``changed=False`` with zero commands and skips the fetch entirely. Without
  ``creates`` the operation is stateless like pyinfra's: extraction always
  yields.
* **dest created when absent.** The workspace directory is created with its
  parents when missing (the issue's requirement -- pyinfra raises instead).
* **Two privilege levels.** The extraction, mkdir, spool cleanup, ownership
  and mode steps are shell text, so the family escalation tool elevates
  them for a root-owned workspace; the scp spool transfer stays unprivileged
  regardless.
* **An archive this same deploy stages (issue #73).** A remote ``src`` that is
  absent raises -- except in a materialization that can never send, where the
  request reports a plan line instead. That is what makes the Ansible
  controller-asset ``unarchive`` (``copy: yes``, a file from the role's
  ``files/`` directory) expressible as one deploy: ``files.install(
  content=<bytes>)`` spools the archive, ``files.unarchive`` extracts it, and
  a dry preview that resolves the fact barriers plans both -- the extraction
  reports a plan line because the archive does not exist yet. The *preview*
  is the issue #73 payoff; in an apply run each request is materialized and
  applied in the same step with a fresh per-step fact cache, so the install
  has spooled the archive before the extraction reads it and the pair
  applies in one run.
* **Ownership and mode.** ``user``/``group`` chown ``dest`` recursively after
  the extraction, and ``mode`` (issue #58, Ansible's ``unarchive`` ``mode:``)
  chmods it recursively after the chown -- a chown clears setuid/setgid bits,
  so the mode lands last. Both cover everything under ``dest``, so extract
  into a dedicated directory rather than a shared one such as ``/tmp``.

Under ``run_waves`` every request is materialized once, in the same step that
applies it (or plans it, for a dry preview). In an apply run the first copy
of a URL request fetches the archive and the repeated copy sees the freshly
applied ``creates`` path and short-circuits before any fetch, so each URL is
fetched once per host unless it was already extracted; in a dry preview with
the fact barriers resolved both copies read the unchanged pre-state, so each
URL is fetched twice per host. Pass ``checksum="sha256:<hexdigest>"`` (the
``files.download_url`` contract) to verify the fetched bytes before anything
is staged. This example omits it so it stays runnable against the live
xdebug.org URL; add it in production from the vendor's published value.

The deploy yields every shape in one sequence: the Xdebug extraction twice,
the helm extraction with Ansible's ``mode="0755"`` twice (issue #58), and the
staged-archive pair -- an ``files.install`` of a tiny generated tarball
followed by ``files.unarchive`` of that remote path (issue #73) -- twice. In
an apply run the second copy of each shape is a no-op because the repeated
request reads the applied state (the repeated URL requests short-circuit
before any fetch); in a dry preview with the fact barriers resolved both
copies are planned against the unchanged pre-state and both report changes.

The deploy opens with six ``FileExists`` fact barriers -- on the Xdebug
directory, the helm destination and its nested ``linux-amd64`` creates path,
the staging directory, the staged archive, and the extracted payload -- read
before any change, so the closing cleanup removes only the files and
directories this run created and never removes a pre-existing path. Two
side effects on pre-existing paths remain: when the helm extraction runs,
``chmod -R 0755`` covers any pre-existing contents of ``HELM_DIR``, and a
pre-existing ``STAGED_ARCHIVE`` whose bytes differ is overwritten by the
elevated ``files.install`` (setting mode 0644 and the install owner) and left
in place rather than restored. The shared ``/usr/local/src`` workspace is
neither gated nor removed: the Xdebug extraction creates it with its parents
when absent and the cleanup leaves it.

No ``when`` guard is carried here, and the elevation is family-aware: a stock
Alpine image ships no ``sudo`` at all -- only a passwordless ``doas`` -- so a
hard-coded ``sudo=True`` would render on the wire and fail there. Each elevated
request spreads ``privilege_kwargs(host.family)`` from ``reemote.utilities``,
which picks ``doas`` on Alpine and ``sudo`` elsewhere. The requests' own
commands are family-neutral shell text, so the same deploy runs on every host
in the inventory, and plan and log show a real command (or "no change") in each
host's lockstep slot instead of a ``[skipped: when guard ...]`` line. The wave
assumes the control machine has outbound HTTPS and the target has ``tar`` (it
ships in every supported family's base image); the host needs no ``curl`` or
``wget``. The cleanup removes the extraction directories, the staged archive
and the extracted payload this run created; it leaves pre-existing paths and
the shared workspace in place, subject to the helm chmod, archive overwrite
and workspace creation caveats above.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/files/files_unarchive.py factory
"""

import io
import tarfile
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import privilege_kwargs

from reemote import FileExists, files, op

# The php-xdebug source tarball: the role's build-from-source first step. The
# URL, workspace and creates path are plain hashable strs, identical in every
# request.
XDEBUG_VERSION = "3.3.2"
TARBALL_URL = f"https://xdebug.org/files/xdebug-{XDEBUG_VERSION}.tgz"
WORKSPACE = "/usr/local/src"
SRC_DIR = f"{WORKSPACE}/xdebug-{XDEBUG_VERSION}"

# Issue #58's motivating case: geerlingguy.helm extracts the vendor tarball and
# spells ``mode: 0755`` on it. The dedicated ``dest`` matters -- the recursive
# chmod covers everything under it, not only the archive's members.
HELM_VERSION = "v3.2.1"
HELM_URL = f"https://get.helm.sh/helm-{HELM_VERSION}-linux-amd64.tar.gz"
HELM_DIR = f"{WORKSPACE}/helm"
HELM_EXTRACTED = f"{HELM_DIR}/linux-amd64"

# Issue #73's shape: the archive is not a URL but a file the *same deploy*
# stages, the Ansible controller asset a role keeps in ``files/``. The bytes
# are a tiny generated tarball (one ``payload`` member, built once at import
# by ``_make_staged_archive``); the extraction below is what reads them.
STAGE_DIR = f"{WORKSPACE}/reemote-example"
STAGED_ARCHIVE = f"{STAGE_DIR}/payload.tar.gz"
# The staged archive's single member: the extraction's ``creates`` path and the
# nested cleanup target when STAGE_DIR itself pre-existed.
STAGED_PAYLOAD = f"{STAGE_DIR}/payload"


def _make_staged_archive() -> bytes:
    """The ``payload.tar.gz`` bytes: one ``payload`` file member.

    Computed once at import, so every ``files.install`` request carries the
    same bytes. ``tar -xz`` (the operation's extraction) needs a real tar
    inside the gzip, not a bare compressed text.
    """
    buf = io.BytesIO()
    payload = b"payload placeholder\n"
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("payload")
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
    return buf.getvalue()


STAGED_CONTENT = _make_staged_archive()


def factory() -> Deploy:
    """Build the unarchive deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Extract the URL tarballs, stage and extract the payload, then clean up.

        The opening six ``FileExists`` barriers read the pre-state before any
        change, so the cleanup branches depend on what existed before the run.
        ``creates=SRC_DIR`` is Ansible's ``creates:`` -- once the extracted
        directory exists the request is a no-op and the tarball is never
        fetched; add ``checksum="sha256:<hex>"`` to verify the fetched bytes
        before staging in production. ``mode="0755"`` is the issue #58
        addition, applied with ``chmod -R`` on ``dest`` after the extraction
        and any ownership step, and gated by ``creates`` too; because the
        recursive chmod covers everything under ``dest``, a pre-existing
        ``HELM_DIR`` with other contents has all of it chmodded when the helm
        extraction runs. The issue #73 pair stages a tiny archive with
        ``files.install`` and extracts it with ``files.unarchive``: in an apply
        run the extraction is materialized and applied after the install step
        and reads the just-spooled archive through the fresh per-step fact
        cache, while in a dry preview it reports the absent-at-plan-time line
        instead of aborting the preview. Each shape is yielded twice: in an
        apply run the second copy is a no-op (the repeated extractions read the
        applied state and short-circuit before fetching), while in a dry
        preview with the fact barriers resolved both copies are planned against
        the unchanged pre-state and both report changes. The closing cleanup
        removes the extraction directories, the nested helm ``linux-amd64``
        tree, the staged archive, and the extracted payload only when this run
        created them (when a parent directory pre-existed, only the newly
        created child is removed); it never removes a pre-existing path. Two
        pre-existing-path side effects remain: a differing pre-existing
        ``STAGED_ARCHIVE`` is overwritten by the elevated ``files.install``
        (setting mode 0644 and the install owner) and left in place rather
        than restored, and the recursive helm chmod above changes pre-existing
        contents of ``HELM_DIR``. The shared ``/usr/local/src`` workspace is
        neither gated nor removed; the Xdebug extraction creates it when absent
        and cleanup leaves it.
        """
        become = privilege_kwargs(host.family)
        src_dir_exists = yield fact(
            FileExists, SRC_DIR, name=f"Read FileExists ({SRC_DIR})"
        )
        helm_dir_exists = yield fact(
            FileExists, HELM_DIR, name=f"Read FileExists ({HELM_DIR})"
        )
        helm_extracted_exists = yield fact(
            FileExists,
            HELM_EXTRACTED,
            name=f"Read FileExists ({HELM_EXTRACTED})",
        )
        stage_dir_exists = yield fact(
            FileExists, STAGE_DIR, name=f"Read FileExists ({STAGE_DIR})"
        )
        staged_archive_exists = yield fact(
            FileExists, STAGED_ARCHIVE, name=f"Read FileExists ({STAGED_ARCHIVE})"
        )
        staged_payload_exists = yield fact(
            FileExists, STAGED_PAYLOAD, name=f"Read FileExists ({STAGED_PAYLOAD})"
        )
        created_src_dir = not src_dir_exists
        created_helm_dir = not helm_dir_exists
        created_helm_extracted = not helm_extracted_exists
        created_stage_dir = not stage_dir_exists
        created_staged_archive = not staged_archive_exists
        created_staged_payload = not staged_payload_exists
        yield op(
            files.unarchive,
            name="Untar Xdebug",
            src=TARBALL_URL,
            dest=WORKSPACE,
            creates=SRC_DIR,
            **become,
        )
        yield op(
            files.unarchive,
            name="Re-untar Xdebug (no-op)",
            src=TARBALL_URL,
            dest=WORKSPACE,
            creates=SRC_DIR,
            **become,
        )
        yield op(
            files.unarchive,
            name="Unpack the helm tarball",
            src=HELM_URL,
            dest=HELM_DIR,
            creates=HELM_EXTRACTED,
            mode="0755",
            **become,
        )
        yield op(
            files.unarchive,
            name="Re-unpack the helm tarball (no-op)",
            src=HELM_URL,
            dest=HELM_DIR,
            creates=HELM_EXTRACTED,
            mode="0755",
            **become,
        )
        yield op(
            files.install,
            name="Spool the payload archive",
            content=STAGED_CONTENT,
            dest=STAGED_ARCHIVE,
            mode="0644",
            **become,
        )
        yield op(
            files.unarchive,
            name="Extract the payload archive",
            src=STAGED_ARCHIVE,
            dest=STAGE_DIR,
            creates=STAGED_PAYLOAD,
            **become,
        )
        yield op(
            files.install,
            name="Re-spool the payload archive (no-op)",
            content=STAGED_CONTENT,
            dest=STAGED_ARCHIVE,
            mode="0644",
            **become,
        )
        yield op(
            files.unarchive,
            name="Re-extract the payload archive (no-op)",
            src=STAGED_ARCHIVE,
            dest=STAGE_DIR,
            creates=STAGED_PAYLOAD,
            **become,
        )
        if created_src_dir:
            yield op(
                files.directory,
                name="Remove Xdebug source dir (cleanup)",
                path=SRC_DIR,
                present=False,
                **become,
            )
        if created_helm_dir:
            yield op(
                files.directory,
                name="Remove helm dir (cleanup)",
                path=HELM_DIR,
                present=False,
                **become,
            )
        elif created_helm_extracted:
            yield op(
                files.directory,
                name="Remove extracted helm dir (cleanup)",
                path=HELM_EXTRACTED,
                present=False,
                **become,
            )
        if created_stage_dir:
            yield op(
                files.directory,
                name="Remove staged payload dir (cleanup)",
                path=STAGE_DIR,
                present=False,
                **become,
            )
        else:
            if created_staged_archive:
                yield op(
                    files.file,
                    name="Remove staged payload archive (cleanup)",
                    path=STAGED_ARCHIVE,
                    present=False,
                    **become,
                )
            if created_staged_payload:
                yield op(
                    files.file,
                    name="Remove staged payload (cleanup)",
                    path=STAGED_PAYLOAD,
                    present=False,
                    **become,
                )

    return deploy


__all__ = ["factory"]

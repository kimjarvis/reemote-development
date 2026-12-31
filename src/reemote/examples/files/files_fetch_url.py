# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Fetch a URL's content control-side with files.fetch_url.

This local wave shows ``files.fetch_url``, the control-side GET helper --
Ansible's ``uri`` with ``return_content: true`` mapped to a plain coroutine:
it fetches an ``http(s)`` URL on the *control* machine and hands the response
body back to the program as text, instead of installing it at a remote path
(that is its sibling ``files.download_url``'s job, which shares the scheme guard
and checksum contract through the same verified-fetch seam -- and, unlike this
helper, also installs a binary body).

The geerlingguy.composer role is the canonical case: a ``uri`` task fetches
the Composer installer's SHA-384 signature from ``composer.github.io`` and
registers its content, then a ``get_url`` task downloads the installer pinned
by ``checksum: "sha384:{{ composer_installer_signature.content }}"``. The
``get_url`` half maps to ``files.download_url(checksum=...)``; the ``uri`` half
is this helper:

1. The ``factory`` is an ``async`` coroutine that awaits ``files.fetch_url(
   SIG_URL)`` once when the wave is loaded and strips the trailing newline.
2. The signature is frozen into the deploy closure through ``signature``, so
   the yielded ``files.download_url`` request carries
   ``checksum=f"sha384:{signature}"`` and pins the installer bytes.

Because ``factory`` is an ``async`` coroutine, direct callers must
``await factory()``; the CLI wave loader awaits it automatically.

How it works -- and why the fetch lives in ``factory``, not in the deploy:

* **Not an operation.** ``fetch_url`` takes no ``OpContext`` and is never
  passed to ``op()``; it is control-side code like the inventory load. An
  operation body runs once per phase per host, so a fetch inside a deploy
  would re-run per phase -- the helper runs exactly when awaited, and the
  determinism recipe is to fetch once and freeze the text into the per-host
  plan the deploy consumes. The checksum pin then makes both phases verify
  the same digest and install byte-identical content.
* **Control-side fetch.** The *control* machine opens the connection
  (``urllib`` in a worker thread), not the target host, so the fetch works
  when only the control side has internet egress and the host never needs
  ``curl``/``wget``. Two faithful deviations from Ansible: ``uri`` runs on
  each target (here the controller fetches for all targets -- the same HTTPS
  trust model), and Ansible re-fetches per host per run (here once per run).
* **Text only.** The body is decoded as UTF-8; a binary response raises
  ``ValueError`` -- installing one at a path is ``files.download_url``'s or
  ``files.install(content=<bytes>)``'s job. A ``file:``/``ftp:``
  scheme raises before any fetch, and an optional Ansible-style
  ``checksum="<algorithm>:<hexdigest>"`` is verified before the caller sees
  the content.

The installer lands at a run-unique ``/tmp/composer-installer-<token>.php``
with mode ``0755`` -- a login-writable path, so no ``sudo`` is needed (a
root-owned destination would need the family-aware escalation
``files_install.py`` spells out). The deploy yields the download twice: the
first writes, the second reports no change through the fresh per-step fact
cache. A cleanup request then removes the run-unique installer it wrote, so
the shared host is left as found without ever touching a pre-existing file.
A real role would gate the fetch on a gathered "composer already installed"
fact (the role's ``when: not composer_bin.stat.exists``); this example fetches
unconditionally to demonstrate the helper. On-target HTTP -- a POST, a
webhook, anything that must run *on the host* -- stays a ``Shell`` action
outside the deploy.

No ``when`` guard is carried here: every step is family-neutral -- a
checksum-pinned download to world-writable ``/tmp`` -- so the wave runs on
every family in the inventory. It assumes the *control* machine has outbound
HTTPS (the target needs no egress and no ``curl``/``wget``), and it is
reversible: the cleanup removes the run-unique installer it wrote.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/files/files_fetch_url.py factory
"""

import secrets
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem

from reemote import files, op

# The two Composer URLs the role uses: the signature (a small text file whose
# content IS the sha384 hexdigest of the installer) and the installer itself
# (a PHP script -- text). Both are plain hashable strs, equal across phases.
SIG_URL = "https://composer.github.io/installer.sig"
INSTALLER_URL = "https://getcomposer.org/installer"

# The per-process token is computed once at import, so the destination is
# identical in both phases of a run yet cannot collide with (or remove) a
# pre-existing file.
RUN_ID = secrets.token_hex(4)
INSTALLER_DEST = f"/tmp/composer-installer-{RUN_ID}.php"


async def factory() -> Deploy:
    """Fetch the signature control-side, then build the pinned download deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """
    signature = (await files.fetch_url(SIG_URL)).strip()

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Download the checksum-pinned installer, then remove it again.

        Branch-free, so the request sequence is identical in the prepare and
        apply phases: ``signature`` is a plain hashable ``str`` frozen into the
        closure, and the destination carries a module-level per-process token,
        so both phases build identical requests without colliding with a
        pre-existing file. The repeated download reports no change through the
        fresh per-step fact cache, and the closing cleanup removes the
        run-unique installer it wrote so the host is left as found. Neither
        request is elevated: the destination is a login-writable ``/tmp`` path
        and the scp transfer rides as the login user.
        """
        yield op(
            files.download_url,
            name="Download Composer installer",
            url=INSTALLER_URL,
            dest=INSTALLER_DEST,
            mode="0755",
            checksum=f"sha384:{signature}",
        )
        yield op(
            files.download_url,
            name="Re-download Composer installer (no-op)",
            url=INSTALLER_URL,
            dest=INSTALLER_DEST,
            mode="0755",
            checksum=f"sha384:{signature}",
        )
        yield op(
            files.file,
            name="Remove Composer installer (cleanup)",
            path=INSTALLER_DEST,
            present=False,
        )

    return deploy


__all__ = ["factory"]

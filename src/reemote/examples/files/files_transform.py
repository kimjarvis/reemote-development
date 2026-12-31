# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Edit a root-owned file with a pure transform via files.transform.

This local wave shows ``files.transform``, the root-owned sibling of
``files.edit``: it applies the same caller-supplied *pure transform* to a
file's current text, but it writes the result back through the
spool-and-install path instead of ``files.edit``'s unprivileged scp. That is
what lets it converge a protected file -- a config under ``/etc`` such as
``/etc/httpd/conf/httpd.conf`` -- in a single deploy.

Why not ``files.edit``? The put/edit transfers ride **unprivileged** scp as
the login user, so ``sudo``/``su`` do not apply to them and the target must be
writable by that user; a root-owned file is out of reach. The old recipe --
``files.edit`` into a writable path, then ``files.move(sudo=True)`` into place
-- spans TWO runs, because ``files.move`` raises on the not-yet-created spool
in the prepare phase. ``files.transform`` reads the file, transforms it and
installs the result from ONE request:

1. Read + transform: the operation reads the target's current text with the
   ``FileContents`` fact (``None`` when the file is absent) and hands it to
   ``transform``.
2. Compare: the transformed text is compared against the file's content; when
   they already match, nothing is yielded and the request reports no change.
3. Spool + install: when they differ, the write is delegated to
   ``files.install`` -- an ``InstallSpoolCommand`` transfer copies the text
   over scp to a dest-derived ``/tmp`` spool (unprivileged regardless of the
   request's ``sudo``), then an ``InstallCommand`` shell runs
   ``mkdir -p``/``cp``/optional ``chown``/``chmod``/``rm -rf`` wrapped in
   ``sh -c`` so the family escalation tool elevates every step.

The transform is a plain module-level function taking the current content
(``str``, or ``None`` when the file is absent) and returning the desired
content as a ``str``. Two rules matter, exactly as for ``files.edit``:

* It must be **idempotent** -- ``transform(transform(x)) == transform(x)`` --
  so a second run is a no-op. Here ``ensure_listen_directive`` sets the
  ``Listen`` directive's port only when it is not already the wanted value,
  preserving every other line, comment and blank line in the file.
* It must be a **stable, hashable object** -- a module-level function, never a
  lambda or closure built inside the deploy generator. ``files.transform``
  stores it in the ``OperationRequest`` kwargs, which the determinism guard
  compares by value across the prepare and apply phases; a fresh callable per
  phase would diverge and raise ``DeterminismError``.

``docs/migrating.md`` describes the transform contract and how to write one in
detail. The optional ``mode``/``user``/``group`` parameters are forwarded to
the install, so the same request that lands the edit can also set the file's
permissions and owner; idempotence stays content-only, so a mode- or owner-only
drift does not re-install (``files.file`` converges metadata).

The deploy transforms a demo config under ``/etc`` twice with the very same
requests: the first writes, the second reads the content back and reports no
change through the fresh per-step fact cache. The deploy opens with a
``FileExists`` fact barrier read before any change, so a closing cleanup
removes the demo config only when this run created it; a pre-existing file is
left in place.

No ``when`` guard is carried here, and the elevation is family-aware: a stock
Alpine image ships no ``sudo`` at all -- only a passwordless ``doas`` -- so a
hard-coded ``sudo=True`` would render on the wire and fail there. Each elevated
request spreads ``privilege_kwargs(host.family)`` from ``reemote.utilities``,
which picks ``doas`` on Alpine and ``sudo`` elsewhere. The requests' own
commands are family-neutral shell text, so the same deploy runs on every host
in the inventory, and plan and log show a real command (or "no change") in each
host's lockstep slot instead of a ``[skipped: when guard ...]`` line. The wave
assumes only base tools (``cat``, scp over the connection and the shell
utilities the install chain calls) and is reversible: the cleanup removes the
demo config it created, leaving a pre-existing file in place.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/files/files_transform.py factory
"""

import re
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import privilege_kwargs

from reemote import FileExists, files, op

# The root-owned file to edit: a demo config under /etc, which the login user
# cannot write directly -- only the elevated install half can. Point this at a
# real protected config (eg /etc/httpd/conf/httpd.conf) on your own hosts.
REMOTE_PATH = "/etc/reemote-transform-demo.conf"

# The port the transform converges the Listen directive to.
LISTEN_PORT = "8080"


def ensure_listen_directive(current: str | None) -> str:
    """Pure, idempotent transform: return content with ``Listen <port>`` set.

    Takes the file's current text (or ``None`` when it is absent) and returns
    the desired text. Any existing ``Listen`` line is rewritten to the wanted
    port; when the file already listens on it -- or has no ``Listen`` line and
    one is appended -- a second pass returns the same text, so the transform is
    a fixpoint and ``files.transform`` reports no change. Every other line,
    comment and blank line is preserved verbatim.
    """
    wanted = f"Listen {LISTEN_PORT}"
    text = current or ""
    lines = text.splitlines()
    replaced = False
    for index, line in enumerate(lines):
        if re.match(r"^\s*Listen\b", line):
            lines[index] = wanted
            replaced = True
    if not replaced:
        lines.append(wanted)
    return "\n".join(lines) + "\n"


def factory() -> Deploy:
    """Build the transform deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Transform the same root-owned file twice: the second proves idempotence.

        The opening ``FileExists`` barrier reads the pre-state before any
        change, so the branch on whether this run created the file is
        deterministic across the prepare and apply phases. The transform is a
        module-level function -- the same object in both phases -- which is
        what keeps the two ``OperationRequest`` values equal. Each request is
        flagged with the family's escalation tool: the scp spool transfer
        always rides as the login user, and only the install half elevates to
        overlay the ``/etc`` file. The closing cleanup removes the demo config
        only when this run created it; a pre-existing file is left in place.
        """
        become = privilege_kwargs(host.family)
        path_exists = yield fact(
            FileExists, REMOTE_PATH, name=f"Read FileExists ({REMOTE_PATH})"
        )
        created_config = not path_exists
        yield op(
            files.transform,
            name="Ensure Listen directive",
            path=REMOTE_PATH,
            transform=ensure_listen_directive,
            **become,
        )
        yield op(
            files.transform,
            name="Re-ensure Listen directive (no-op)",
            path=REMOTE_PATH,
            transform=ensure_listen_directive,
            **become,
        )
        if created_config:
            yield op(
                files.file,
                name="Remove demo config (cleanup)",
                path=REMOTE_PATH,
                present=False,
                **become,
            )

    return deploy


__all__ = ["factory"]

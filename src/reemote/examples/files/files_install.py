# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Install text or binary content at a root-owned path with files.install.

This local wave shows ``files.install``, the generic spool-and-install
operation: it writes arbitrary text or binary content to a path the login user
cannot write directly (anything under ``/etc``, a launcher under
``/usr/local/bin``), the task the namespace-specific operations
(``apt.sources_file``, ``dnf.repo``, ``systemd.dropin``) each spell out for
their own config paths.

Why not ``files.put``? The put/edit transfers ride **unprivileged** scp as
the login user, so a root-owned destination is out of reach. The old recipe
-- ``files.put``/``files.edit`` into ``/tmp`` then ``files.move(sudo=True)``
-- spans TWO runs, because ``files.move`` raises on the not-yet-created
spool file in the prepare phase. ``files.install`` yields the transfer and
the elevated install from ONE request, so the whole write fits a single
deploy:

1. Idempotence: the operation reads the destination's current content --
   the ``FileContents`` fact for a ``str``, the binary-safe ``RemoteFileSha1``
   fact for ``bytes``. When it already equals ``content``, nothing is
   yielded and the request reports no change.
2. Spool: an ``InstallSpoolCommand`` (text) or ``InstallBinarySpoolCommand``
   (bytes) transfer copies the content over scp to
   a dest-derived ``/tmp`` spool file inside a sha1-named directory
   (``/tmp/reemote-install-<sha1 of dest>/content``) -- unprivileged
   regardless of the request's ``sudo``, and named per destination so two
   installs never clobber one spool.
3. Validate (optional): with ``validate=`` set, an ``InstallValidateCommand``
   runs the caller's command against the just-spooled ``/tmp`` file *between*
   the transfer and the install -- the atomic validate-then-install hook
   Ansible's ``template``/``copy`` ``validate:`` provides. A non-zero exit
   raises ``CommandError``, so the install never runs and a bad config never
   reaches the protected path; the bytes checked are the very bytes about to
   be copied into place. The real-world shape is ``nginx -t -c {spool}``,
   which needs root to read every file the config references, so the
   validator inherits the request's escalation and runs elevated.
   ``{spool}``/``{dest}`` are substituted with shell-quoted paths.
4. Install: an ``InstallCommand`` shell runs ``mkdir -p``/``cp``/optional
   ``chown``/``chmod``/``rm -rf`` wrapped in ``sh -c``, so the request's
   family escalation tool elevates every step -- the file lands with the
   requested owner (root when none is named) and mode and the spool
   directory is cleaned up.

``content`` is a plain ``str`` or ``bytes`` (issue #23), so unlike
``files.put``'s IO source no identity-stable module-level stream is needed
-- both are hashable and equal across phases. The bytes path is the binary
spool-and-install: idempotence switches to ``RemoteFileSha1`` (no UTF-8
decode, so any bytes work -- a ``.phar`` launcher, a compiled artifact) and
the spool transfer carries the raw bytes, while the elevated install chain
is the same one the text path uses. The sha1 read-back is unprivileged, so
give a binary install a login-readable mode (the ``0755`` launcher shape
the demo below uses).

Ownership: the optional ``user``/``group`` parameters add a ``chown`` (or
``chgrp`` for a group alone) step inside the elevated install chain, before
the ``chmod`` -- the shape a service config needs (eg a Datadog-style
``dd-agent:dd-agent`` agent config). Like ``mode``, the owner is applied on
every write but never compared: idempotence stays content-only, and an
owner-only drift is ``files.file``'s job to converge. The named owner must
already exist -- the deploy below provisions the ``www`` group and system
user first (the same account the sibling ``files_op_file.py`` example
uses), so the ``chown`` never fails on an unknown user. The read-back is
two-tier: ``FileContents`` cats *unprivileged* first and re-reads elevated
with the host's own escalation tool when the login user cannot read the file (a
``0640`` service-account config), so a restrictive mode keeps content
idempotence too -- the owned demo uses the login-readable ``0644``.

The wave installs an owned demo config and a demo binary, then repeats all
four requests: the first run writes, the repeats report no change through the
fresh per-step fact cache. The deploy opens with ``Groups``, ``Users`` and
``FileExists`` fact barriers that read the pre-state before any change, so a
closing cleanup removes the two installed files and the ``www`` account only
when this run created them; pre-existing entries are left in place. Plain and
validated text installs are covered by the live fixtures under
``tests/fixtures/live/files/install/``; the owned and binary shapes are kept
here because a system account and raw bytes cannot be expressed as isolated
live scenarios.

No ``when`` guard is carried here, and the elevation is family-aware: a stock
Alpine image ships no ``sudo`` at all -- only a passwordless ``doas`` -- so a
hard-coded ``sudo=True`` would render on the wire and fail there. Each elevated
request spreads ``privilege_kwargs(host.family)`` from ``reemote.utilities``,
which picks ``doas`` on Alpine and ``sudo`` elsewhere. The account pair needs
no per-family pin: ``server.group`` and ``server.user`` probe their own backend
by resolving the ``addgroup`` applet to the busybox binary, so the Ubuntu demo
host -- which ships that binary beside Debian's ``addgroup`` -- still gets the
shadow ``groupadd`` it wants (issue #89). Every other request is
family-neutral shell text, so the same deploy runs on every host in the
inventory, and plan and log show a real command (or "no change") in each host's
lockstep slot instead of a ``[skipped: when guard ...]`` line. The wave assumes
the account tools (``groupadd``/``useradd`` and their busybox equivalents) are
present on stock hosts and is reversible: the cleanup removes the two files and
the ``www`` account it created, leaving pre-existing entries in place.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/files/files_install.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import privilege_kwargs

from reemote import FileExists, Groups, Users, files, op, server

# The owned variant: installed www:www by the install chain's chown step.
# The mode is login-readable (0644); a restrictive 0640 would stay idempotent
# too -- FileContents re-reads an unreadable file with the family's
# elevated tool.
OWNED_DEST = "/etc/reemote-install-owned-demo.conf"
OWNED_CONTENT = "# Installed by reemote files.install, owned by www\nmanaged = true\n"

# The binary variant (issue #23): raw bytes at a root-owned executable path,
# the drush-launcher shape. The content is deliberately not valid UTF-8 --
# the bytes path never decodes it. Plain bytes are hashable and equal across
# phases, so like a str they can be built at module level or inline.
BINARY_DEST = "/usr/local/bin/reemote-install-demo-bin"
BINARY_CONTENT = b"\xff\xfe\x00reemote demo binary\n"


def factory() -> Deploy:
    """Build the install deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Provision the www account, then install the owned config and the
        demo binary, repeat them, then clean up.

        The opening ``Groups``, ``Users`` and ``FileExists`` barriers read the
        pre-state before any change, so the branch on what this run creates is
        deterministic across the prepare and apply phases. The become spread
        elevates only the install half -- the scp spool transfer always rides
        as the login user. The mode defaults to "0644"; pass ``mode="0600"``
        for a secret-bearing config. The first two requests ensure the ``www``
        group and system user the owned install chowns to (no-ops once the
        account exists); the owned install then names ``user``/``group`` so the
        file lands ``www:www`` in the same request that writes its content --
        no companion ``files.file`` needed. The repeated four requests report
        no change through the fresh per-step fact cache; the closing cleanup
        removes the two files and the ``www`` account only when this run
        created them; pre-existing entries are left in place.
        """
        become = privilege_kwargs(host.family)
        existing_groups = yield fact(Groups, name="Read Groups")
        existing_users = yield fact(Users, name="Read Users")
        owned_exists = yield fact(
            FileExists, OWNED_DEST, name=f"Read FileExists ({OWNED_DEST})"
        )
        binary_exists = yield fact(
            FileExists, BINARY_DEST, name=f"Read FileExists ({BINARY_DEST})"
        )
        created_group = "www" not in existing_groups
        created_user = "www" not in existing_users
        created_owned = not owned_exists
        created_binary = not binary_exists
        yield op(
            server.group,
            name="Ensure www group",
            group="www",
            system=True,
            **become,
        )
        yield op(
            server.user,
            name="Ensure www user",
            user="www",
            group="www",
            system=True,
            shell="/sbin/nologin",
            ensure_home=False,
            **become,
        )
        yield op(
            files.install,
            name="Install owned demo config",
            content=OWNED_CONTENT,
            dest=OWNED_DEST,
            mode="0644",
            user="www",
            group="www",
            **become,
        )
        yield op(
            files.install,
            name="Install demo binary",
            content=BINARY_CONTENT,
            dest=BINARY_DEST,
            # A login-readable executable mode: the binary idempotence read
            # (RemoteFileSha1's sha1sum) runs unprivileged, so a
            # login-unreadable destination would re-install every deploy.
            mode="0755",
            **become,
        )
        yield op(
            server.group,
            name="Re-ensure www group (no-op)",
            group="www",
            system=True,
            **become,
        )
        yield op(
            server.user,
            name="Re-ensure www user (no-op)",
            user="www",
            group="www",
            system=True,
            shell="/sbin/nologin",
            ensure_home=False,
            **become,
        )
        yield op(
            files.install,
            name="Re-install owned demo config (no-op)",
            content=OWNED_CONTENT,
            dest=OWNED_DEST,
            mode="0644",
            user="www",
            group="www",
            **become,
        )
        yield op(
            files.install,
            name="Re-install demo binary (no-op)",
            content=BINARY_CONTENT,
            dest=BINARY_DEST,
            mode="0755",
            **become,
        )
        if created_owned:
            yield op(
                files.file,
                name="Remove owned demo config (cleanup)",
                path=OWNED_DEST,
                present=False,
                **become,
            )
        if created_binary:
            yield op(
                files.file,
                name="Remove demo binary (cleanup)",
                path=BINARY_DEST,
                present=False,
                **become,
            )
        if created_user:
            yield op(
                server.user,
                name="Remove www user (cleanup)",
                user="www",
                present=False,
                **become,
            )
        if created_group:
            yield op(
                server.group,
                name="Remove www group (cleanup)",
                group="www",
                present=False,
                **become,
            )

    return deploy


__all__ = ["factory"]

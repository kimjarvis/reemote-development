# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Manage htpasswd entries via files.htpasswd.

This local wave shows ``files.htpasswd``, the counterpart of Ansible's
``community.general.htpasswd`` module: it adds, updates or removes **one**
``name:hash`` line of an Apache/Nginx htpasswd file, leaving every other line
of that file alone.

Like ``files.transform``, the write goes the spool-and-install way, which is
what lets one request converge the usual protected file:

1. Read: the operation reads the file's current text with the ``FileContents``
   fact (``None`` when absent). A ``0640`` file the login user cannot read is
   re-read elevated, so a restrictive mode still converges.
2. Edit: ``htpasswd_entry`` produces the desired text control-side. A managed
   line whose stored hash already *verifies* the wanted password is reproduced
   byte-for-byte; only a new or stale line is re-hashed with a fresh salt.
3. Install: the write is delegated to ``files.install`` -- an unprivileged scp
   spools the text to a dest-derived ``/tmp`` path, then one elevated
   ``sh -c`` installs it with ``mkdir -p``/``chown``/``chmod``/``rm -rf``.

Two properties are worth knowing before using it:

* **The hashing happens on the control machine**, in pure Python: ``$apr1$``
  (Apache's MD5-crypt), ``$1$``, ``{SHA}``, ``$2y$`` bcrypt and traditional DES.
  The target needs no ``htpasswd(1)``, no passlib and no ``crypt()`` (removed in
  Python 3.13), and because the hash -- not the password -- is what lands in the
  file, and the file rides a spool descriptor, **no password or hash ever
  appears in a plan or log line**.
* **Idempotence is per entry, and content-only.** The file converges because the
  stored hash is verified, not compared, so the random salt never churns. A
  ``hash_scheme`` change alone does *not* rewrite an entry (a stored ``$apr1$``
  line still verifies), and an owner/group/mode-only drift does not re-install --
  ``files.file`` converges metadata, as the ``htpasswd`` role's companion step
  shows.

The parameter is ``username``, not Ansible's ``name``: ``op()`` already reads
``name`` as the request label, so no operation can take it (the ``crontab``
module's ``cron_name`` set the precedent).

The deploy creates the file and the two entries, drops the retired entry, then
repeats the same three requests: the repeats read the stored hashes back, they
verify, so no line is rewritten despite the fresh salts and every request
reports no change on any host. The deploy opens with ``FileExists`` fact
barriers on the file and its directory, read before any change, so a closing
cleanup removes the ``.htpasswd`` file and its demo directory only when this
run created them; pre-existing entries are left in place.

No ``when`` guard is carried here, and the elevation is family-aware: a stock
Alpine image ships no ``sudo`` at all -- only a passwordless ``doas`` -- so a
hard-coded ``sudo=True`` would render on the wire and fail there. Each elevated
request spreads ``privilege_kwargs(host.family)`` from ``reemote.utilities``,
which picks ``doas`` on Alpine and ``sudo`` elsewhere. The requests' own
commands are family-neutral shell text, so the same deploy runs on every host
in the inventory, and plan and log show a real command (or "no change") in each
host's lockstep slot instead of a ``[skipped: when guard ...]`` line. The wave
assumes only base tools (scp over the connection and the shell utilities the
install chain calls) and is reversible: the cleanup removes the demo file and
directory it created, leaving pre-existing entries in place.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/files/files_htpasswd.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import privilege_kwargs

from reemote import FileExists, files, op

# The directory and file to manage: a demo htpasswd file under /etc, in a
# directory the install creates for it. Point this at a real one (eg
# /etc/apache2/.htpasswd) on your own hosts.
HTPASSWD_DIR = "/etc/reemote-htpasswd-demo"
HTPASSWD_PATH = f"{HTPASSWD_DIR}/.htpasswd"

# The two users to publish, in the two schemes worth demonstrating. No real
# secrets: this is a demo file, and the passwords never leave the control
# machine anyway -- only their hashes are written.
USERS = (
    ("alice", "alice-password-1", "apr_md5_crypt"),
    ("bob", "bob-password-2", "bcrypt"),
)

# A user that is *not* wanted: managing its absence is the other half of the
# operation, and needs no password.
RETIRED_USER = "carol"


def factory() -> Deploy:
    """Build the htpasswd deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Ensure both users and the retired absence, then clean up.

        The opening ``FileExists`` barriers read the pre-state before any
        change, so the branch on what this run creates is deterministic across
        the prepare and apply phases. The three requests share one file: the
        driver applies each before pulling the next, so by the time ``bob`` is
        edited the read-back already holds ``alice``'s line, and the removal
        sees both. The second set repeats them, reporting no change through the
        fresh per-step fact cache. Each request is flagged with the family's
        escalation tool for the install half -- the scp spool transfer always
        rides as the login user. The closing cleanup removes the demo file and
        directory only when this run created them; pre-existing entries are
        left in place.
        """
        become = privilege_kwargs(host.family)
        file_exists = yield fact(
            FileExists, HTPASSWD_PATH, name=f"Read FileExists ({HTPASSWD_PATH})"
        )
        dir_exists = yield fact(
            FileExists, HTPASSWD_DIR, name=f"Read FileExists ({HTPASSWD_DIR})"
        )
        created_file = not file_exists
        created_dir = not dir_exists
        for name, password, scheme in USERS:
            yield op(
                files.htpasswd,
                name=f"Allow {name}",
                path=HTPASSWD_PATH,
                username=name,
                password=password,
                hash_scheme=scheme,
                # The default 0640 keeps the stored hashes off every local
                # account; pass owner/group to hand the file to a service user
                # instead.
                mode="0640",
                **become,
            )
        yield op(
            files.htpasswd,
            name=f"Drop {RETIRED_USER}",
            path=HTPASSWD_PATH,
            username=RETIRED_USER,
            present=False,
            **become,
        )
        for name, password, scheme in USERS:
            yield op(
                files.htpasswd,
                name=f"Re-allow {name} (no-op)",
                path=HTPASSWD_PATH,
                username=name,
                password=password,
                hash_scheme=scheme,
                mode="0640",
                **become,
            )
        yield op(
            files.htpasswd,
            name=f"Re-drop {RETIRED_USER} (no-op)",
            path=HTPASSWD_PATH,
            username=RETIRED_USER,
            present=False,
            **become,
        )
        if created_file:
            yield op(
                files.file,
                name="Remove demo htpasswd file (cleanup)",
                path=HTPASSWD_PATH,
                present=False,
                **become,
            )
        if created_dir:
            yield op(
                files.directory,
                name="Remove demo htpasswd directory (cleanup)",
                path=HTPASSWD_DIR,
                present=False,
                **become,
            )

    return deploy


__all__ = ["factory"]

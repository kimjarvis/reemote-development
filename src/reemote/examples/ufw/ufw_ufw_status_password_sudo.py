# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Read ``ufw.UfwStatus`` on Ubuntu and Alpine with inventory privilege.

This is a *usage* example, not part of the library, and a local wave driven
by ``reemote local``. It shows the fact's elevated rung carrying explicit
inventory credentials, chosen per OS family in the inventory file: a
``sudo_user``/``sudo_password`` ``privilege`` section on the Ubuntu entries
and a passwordless ``doas_user`` section on the Alpine entries. A wave
cannot attach a ``privilege`` section to an already-materialized host's
inventory entry itself, so edit the inventory file before running to give
each supported entry that section, for example::

    {"host": "...", "family": "Ubuntu",
     "privilege": {"sudo_user": "root", "sudo_password": "<login password>"}}
    {"host": "...", "family": "Alpine",
     "privilege": {"doas_user": "root"}}

Both targets are ``root``, because only root may read the live ufw state;
``root`` is each escalator's own default. The demo fleet's sudo is
passwordless (cloud-init's ``NOPASSWD: ALL``), so a placeholder sudo
password is inert there and only consulted on a host whose sudoers really
demands one. A stock Alpine image ships no ``sudo``; its ``doas`` is
passwordless (``permit nopass`` in ``/etc/doas.conf``), so Alpine takes a
run-as target and no credential.

The read is two-tier (the module's privilege note):

1. A cheap in-shell probe runs ``ufw status verbose`` as the login user,
   and on failure retries under passwordless ``sudo -n``. On a host whose
   user has no passwordless sudo this whole probe is denied (and on stock
   Alpine, where ``sudo`` itself is absent, so is the retry).
2. When the probe is *denied* -- recognised by an error signature such as
   "a password is required", never by empty output -- the fact re-reads
   through ``host.run_shell_privileged_auto``, which uses the inventory's
   ``privilege.method`` when named or probes sudo, then doas, then su. On
   Ubuntu an attached ``sudo_password`` elevates over a generated askpass
   helper; on Alpine an attached ``doas_user`` runs passwordless ``doas -n``.
   This matters for ufw specifically: an unprivileged login used to fall
   back to the *inactive-shaped* empty record, and ``ufw.state`` read that
   as "already disabled" and skipped a needed disable. The elevated re-read
   returns the true ``active`` flag.

Privilege stays an *inventory* parameter: the ``fact`` barrier names neither
user nor password, and the credential never reaches the parsed fact or any
log -- it lives only in the execution string sent over the encrypted
channel. If the host *rejects* the configured sudo password, that is sudo's
own authentication failure and raises ``PrivilegeError`` rather than
travelling back as an empty status. A host without ``ufw`` installed raises
``CommandNotFoundError`` instead.

The result is printed as JSON after the fact barrier. The wave makes no host
changes: it is read-only and reversible by construction. It assumes ufw is
already installed on stock hosts, and hosts outside ``Ubuntu`` and
``Alpine`` (including RedHat, where ufw is unsupported) return before the
fact barrier and are never contacted.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/ufw/ufw_ufw_status_password_sudo.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_alpine

from reemote import UfwStatus


def factory() -> Deploy:
    """Build the privileged UfwStatus fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Gather ufw.UfwStatus on Ubuntu and Alpine and print JSON."""
        if not is_ubuntu_or_alpine(host):
            return
        status = yield fact(
            UfwStatus,
            name="Read ufw.UfwStatus (inventory privilege)",
        )
        print(f"== {host.name}: ufw.UfwStatus ==")
        print(json.dumps(status, indent=2))

    return deploy


__all__ = ["factory"]

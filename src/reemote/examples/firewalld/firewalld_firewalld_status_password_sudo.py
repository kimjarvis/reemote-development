# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Read ``firewalld.FirewalldStatus`` on a RedHat host needing a sudo password.

This is a *usage* example, not part of the library, and a local wave driven
by ``reemote local``. Where the plain fact wave
(``examples/firewalld/firewalld_firewalld_status.py``) reads the daemon
state over key-based SSH and lets the fact's own privilege ladder stop at
passwordless ``sudo -n``, this wave shows the *elevated* rung of that
ladder actually carrying a credential. A wave cannot attach a
``privilege`` section itself, so the RedHat inventory entries must carry
one (``sudo_user``: ``root``, ``sudo_password``: the login user's real
password), which ``Host.from_inventory`` copies onto each materialized
host. Edit the inventory file to give the RedHat entries that section.
The demo fleet's sudo is passwordless, so the value is inert there and
only ever consulted on a host whose sudoers really demands one.

The read is two-tier (the module's privilege note):

1. A cheap in-shell probe runs the marked ``firewall-cmd --state`` /
   ``--version`` shell as the login user, retrying under passwordless
   ``sudo -n`` on failure. On a host whose user has no passwordless sudo
   this whole probe is denied.
2. When the probe is *denied* -- recognised by an error signature such as
   "a password is required", never by emptiness -- the fact re-reads
   through ``host.run_shell_privileged(command, sudo=True)``, which
   elevates with the inventory's ``sudo_password`` over a generated
   askpass helper. This keeps a refusal from masquerading as
   ``running=False``.

The wrapper still distinguishes a genuine non-root answer from a refusal:
a *stopped* daemon (or a host without firewalld) is real state the
failure gate turns into a clean zero, so it reads ``running=False`` with
an empty ``version`` on either tier rather than elevating.

Privilege stays an *inventory* parameter: the ``fact`` barrier names
neither user nor password, and the credential never reaches the parsed
fact or any log -- it lives only in the execution string sent over the
encrypted channel. If the host *rejects* the configured password, that
is sudo's own authentication failure and raises ``PrivilegeError`` rather
than travelling back as ``running=False``. A host without ``firewall-cmd``
installed raises ``CommandNotFoundError`` instead.

The result is printed as JSON after the fact barrier. Hosts whose static
inventory family is not ``RedHat`` return before the fact barrier and are
never contacted. The wave assumes firewalld is already installed on stock
RedHat hosts and makes no host changes; it is read-only.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/firewalld/firewalld_firewalld_status_password_sudo.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_redhat

from reemote import FirewalldStatus


def factory() -> Deploy:
    """Build the privileged FirewalldStatus fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Gather firewalld.FirewalldStatus on RedHat hosts and print JSON."""
        if not is_redhat(host):
            return
        status = yield fact(
            FirewalldStatus,
            name="Read firewalld.FirewalldStatus (inventory sudo privilege)",
        )
        print(f"== {host.name}: firewalld.FirewalldStatus ==")
        print(json.dumps(status, indent=2))

    return deploy


__all__ = ["factory"]

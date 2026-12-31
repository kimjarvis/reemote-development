# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Read ``iptables.IptablesRules`` on RedHat hosts with an inventory sudo credential.

This local wave gathers the public ``IptablesRules`` fact on the RedHat
hosts of the inventory. Where a plain ``IptablesRules`` gather reads the
ruleset over key-based SSH and lets the fact's own privilege ladder stop
at passwordless ``sudo -n``, this wave shows the *elevated* rung of that
ladder actually carrying a credential: the wave cannot attach a
``privilege`` section itself, so the inventory entries must carry one
(``sudo_user``: ``root``, ``sudo_password``: the login user's real
password), which ``Host.from_inventory`` copies onto each materialized
host. Edit the inventory file to give the RedHat entries that section.
The demo fleet's sudo is passwordless, so the value is inert there and
only ever consulted on a host whose sudoers really demands one.

The read is two-tier (the module's privilege note):

1. A cheap in-shell probe runs ``iptables-save`` as the login user, and
   on failure retries under passwordless ``sudo -n``. On a host whose
   user has no passwordless sudo this whole probe is denied.
2. When the probe is *denied* -- recognised by an error signature such
   as "a password is required", never by empty output, since an empty
   ruleset is real state -- the fact re-reads through
   ``host.run_shell_privileged(command, sudo=True)``, which elevates with
   the inventory's ``sudo_password`` over a generated askpass helper, so
   the true ruleset comes back instead of the silent empty default that
   used to break rule/flush idempotence.

Privilege stays an *inventory* parameter: the fact call names neither
user nor password, and the credential never reaches the parsed fact or
any log -- it lives only in the execution string sent over the
encrypted channel. If the host *rejects* the configured password, that
is sudo's own authentication failure and raises ``PrivilegeError`` (the
privilege counterpart of ``HostConnectionError``) rather than travelling
back as an empty ruleset. A host without ``iptables-save`` installed
raises ``CommandNotFoundError`` instead.

The result is printed as JSON after the fact barrier. Hosts whose static
inventory family is not ``RedHat`` return before the fact barrier and are
never contacted: the iptables module is netfilter-scoped (Ubuntu and
RedHat only, never Alpine, whose kernel has no netfilter), and this wave
narrows the target to RedHat alone, so the Ubuntu and Alpine hosts are
both skipped. This wave assumes iptables and ipset are already
provisioned on the target hosts, makes no host changes and is read-only.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/iptables/iptables_iptables_rules_password_sudo.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_redhat

from reemote import IptablesRules


def factory() -> Deploy:
    """Build the IptablesRules fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Gather iptables.IptablesRules on RedHat hosts and print JSON."""
        if not is_redhat(host):
            return
        rules = yield fact(
            IptablesRules,
            name="Read iptables.IptablesRules",
        )
        print(f"== {host.name}: iptables.IptablesRules ==")
        print(json.dumps(rules, indent=2))

    return deploy


__all__ = ["factory"]

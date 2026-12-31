# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Enable runtime IP forwarding for Tailscale routing, then restore it.

This local wave covers the no-op case without advertised routes or an exit node,
then enables IPv4-only forwarding for exit-node mode (``ipv6=False``) and IPv4
plus IPv6 forwarding for subnet routes, repeating each case to show apply
idempotence. It composes ``sysctl.setting`` to persist both values in a
dedicated drop-in at ``/etc/sysctl.d/99-tailscale.conf``.

Before the forwarding requests the wave reads runtime ``Sysctl`` values and the
prior content of the dedicated drop-in through fact barriers. At the end of the
same generator it puts back any runtime key this example changed (runtime
sysctls have no "unset", so only keys the host originally reported as other
than ``1`` are restored, with ``persist=False`` and ``reload=False``), removes a
drop-in this example created or restores its prior content, and leaves
untouched anything that already matched. If a failure aborts the wave partway
through, the closing restore steps are skipped.

The wave assumes Tailscale is already provisioned on its hosts (for example
through the ``reemote.provision.tailscale.provision`` wave); it does not install
it. The subnet advert itself still needs a node that is connected to its
tailnet. Every operation needs root, carries
``when=is_ubuntu_or_redhat_or_alpine`` and spreads
``privilege_kwargs(host.family)`` from :mod:`reemote.utilities` (``sudo=True``
on Ubuntu and RedHat, ``doas=True`` on Alpine). Hosts outside those families
return before the first fact barrier and are never contacted. The routing
values are documentation examples; replace them with the routes managed by your
tailnet before applying.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/tailscale/tailscale_configure_ip_forwarding.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import Sysctl, SysctlFile, files, op, sysctl, tailscale

# The documentation route and the forwarding keys, module-level tuples so the
# request kwargs stay hashable, plus the dedicated drop-in the wave persists.
ROUTES = ("192.0.2.0/24",)
SYSCTL_KEYS = ("net.ipv4.ip_forward", "net.ipv6.conf.all.forwarding")
SYSCTL_DROPIN = "/etc/sysctl.d/99-tailscale.conf"


def _restore_value(value: Any) -> str | int:
    """Render a snapshotted sysctl value for ``sysctl.setting``."""
    if isinstance(value, list):
        return " ".join(str(item) for item in value)
    return value


def factory() -> Deploy:
    """Build the forwarding enable-and-restore deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat_or_alpine(host):
            return
        become = privilege_kwargs(host.family)
        guard = is_ubuntu_or_redhat_or_alpine
        live = yield fact(
            Sysctl,
            name="Read runtime Sysctl forwarding values",
        )
        prior_dropin = yield fact(
            SysctlFile,
            SYSCTL_DROPIN,
            name=f"Read prior {SYSCTL_DROPIN} content",
        )
        original = {key: live[key] for key in SYSCTL_KEYS if key in live}
        yield op(
            tailscale.configure_ip_forwarding,
            name="No forwarding without routes or exit node",
            when=guard,
            **become,
        )
        for name in (
            "Enable exit-node forwarding (IPv4 only)",
            "Enable exit-node forwarding again",
        ):
            yield op(
                tailscale.configure_ip_forwarding,
                name=name,
                advertise_exit_node=True,
                ipv6=False,
                when=guard,
                **become,
            )
        for name in (
            "Enable subnet-route forwarding (IPv4 and IPv6)",
            "Enable subnet-route forwarding again",
        ):
            yield op(
                tailscale.configure_ip_forwarding,
                name=name,
                advertise_routes=ROUTES,
                when=guard,
                **become,
            )
        for key in SYSCTL_KEYS:
            yield op(
                sysctl.setting,
                name=f"Persist {key}",
                key=key,
                value=1,
                sysctl_file=SYSCTL_DROPIN,
                when=guard,
                **become,
            )
        for key in SYSCTL_KEYS:
            if key in original and original[key] != 1:
                yield op(
                    sysctl.setting,
                    name=f"Restore {key}",
                    key=key,
                    value=_restore_value(original[key]),
                    persist=False,
                    reload=False,
                    when=guard,
                    **become,
                )
        if prior_dropin is None:
            yield op(
                files.file,
                name="Remove the example sysctl drop-in",
                path=SYSCTL_DROPIN,
                present=False,
                when=guard,
                **become,
            )
        else:
            yield op(
                files.install,
                name="Restore the prior sysctl drop-in",
                content=prior_dropin,
                dest=SYSCTL_DROPIN,
                mode="0644",
                when=guard,
                **become,
            )

    return deploy


__all__ = ["factory"]

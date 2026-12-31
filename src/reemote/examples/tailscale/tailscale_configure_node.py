# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Reconcile Tailscale routing, exit-node, DNS, shields and SSH preferences.

This local wave exercises each ``tailscale.configure_node`` preference against
``TailscalePrefs`` and uses ``tailscale set`` for only the changed flags,
repeating every transition so the second request is a no-op during apply. It
covers subnet routes, exit-node mode with its implicit default routes
(``0.0.0.0/0`` and ``::/0``), explicit route clearing while exit-node mode stays
enabled, ``accept_dns``, ``shields_up``, ``accept_routes`` and Tailscale SSH,
then disables exit-node mode and clears the default routes again.

Before the preference transitions the wave reads ``TailscaleStatus`` and
``TailscalePrefs`` through fact barriers (both elevated) and at the end of the
same generator restores every preference this example touches from that
snapshot, so a clean run leaves each host with its original preferences. If a
failure aborts the wave partway through, the closing restore step is skipped
and the host keeps whatever the completed steps left. The daemon being present
is not enough: nodes must already be members of the tailnet, because
``tailscale set`` refuses on a node that is not ``Running``. When a node is not
``Running`` and ``TAILSCALE_AUTH_KEY`` is set, the wave authenticates it first;
without a key it returns for that host without configuring it. Enabling
Tailscale SSH can interrupt a management connection carried over Tailscale.

The wave assumes Tailscale is already provisioned on its hosts (for example
through the ``reemote.provision.tailscale.provision`` wave); it does not install
it. Every request carries ``when=is_ubuntu_or_redhat_or_alpine`` and spreads
``privilege_kwargs(host.family)`` from :mod:`reemote.utilities` (``sudo=True``
on Ubuntu and RedHat, ``doas=True`` on Alpine). Hosts outside those families
return before the first fact barrier and are never contacted.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/tailscale/tailscale_configure_node.py factory
"""

import os
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat_or_alpine, privilege_kwargs

from reemote import TailscalePrefs, TailscaleStatus, op, tailscale

# The documentation subnet route, a module-level tuple so the request kwargs
# stay hashable.
ROUTES = ("192.0.2.0/24",)

AUTH_KEY: str | None = os.environ.get("TAILSCALE_AUTH_KEY") or None
HOSTNAME: str | None = os.environ.get("TAILSCALE_HOSTNAME") or None
LOGIN_SERVER: str | None = os.environ.get("TAILSCALE_LOGIN_SERVER") or None
ADVERTISE_TAGS: tuple[str, ...] = tuple(
    tag.strip()
    for tag in os.environ.get("TAILSCALE_ADVERTISE_TAGS", "").split(",")
    if tag.strip()
)


def factory() -> Deploy:
    """Build the configure-and-restore Tailscale node deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat_or_alpine(host):
            return
        become = privilege_kwargs(host.family)
        guard = is_ubuntu_or_redhat_or_alpine
        status = yield fact(
            TailscaleStatus,
            name="Read TailscaleStatus (elevated)",
            **become,
        )
        prior = yield fact(
            TailscalePrefs,
            name="Read TailscalePrefs (elevated)",
            **become,
        )
        if str(status.get("backend_state", "Unknown")) != "Running":
            if AUTH_KEY is None:
                return
            yield op(
                tailscale.ensure_authenticated,
                name="Authenticate Tailscale node",
                auth_key=AUTH_KEY,
                hostname=HOSTNAME,
                login_server=LOGIN_SERVER,
                advertise_tags=ADVERTISE_TAGS,
                when=guard,
                **become,
            )
        for name in ("Configure Tailscale node", "Configure Tailscale node again"):
            yield op(
                tailscale.configure_node,
                name=name,
                advertise_routes=ROUTES,
                accept_routes=True,
                ssh=True,
                when=guard,
                **become,
            )
        for name in (
            "Advertise Tailscale exit node",
            "Advertise Tailscale exit node again",
        ):
            yield op(
                tailscale.configure_node,
                name=name,
                advertise_routes=ROUTES,
                advertise_exit_node=True,
                when=guard,
                **become,
            )
        for name in (
            "Clear explicit routes with exit node",
            "Clear explicit routes with exit node again",
        ):
            yield op(
                tailscale.configure_node,
                name=name,
                advertise_routes=(),
                advertise_exit_node=True,
                when=guard,
                **become,
            )
        for name in (
            "Configure Tailscale DNS and shields",
            "Configure Tailscale DNS and shields again",
        ):
            yield op(
                tailscale.configure_node,
                name=name,
                accept_dns=False,
                shields_up=True,
                when=guard,
                **become,
            )
        for name in (
            "Disable exit node and clear routes",
            "Disable exit node and clear routes again",
        ):
            yield op(
                tailscale.configure_node,
                name=name,
                advertise_routes=(),
                advertise_exit_node=False,
                when=guard,
                **become,
            )
        yield op(
            tailscale.configure_node,
            name="Restore Tailscale preferences",
            advertise_routes=tuple(prior.get("advertise_routes") or ()),
            advertise_exit_node=bool(prior.get("advertise_exit_node", False)),
            accept_routes=bool(prior.get("accept_routes", False)),
            accept_dns=bool(prior.get("accept_dns", False)),
            shields_up=bool(prior.get("shields_up", False)),
            ssh=bool(prior.get("ssh_enabled", False)),
            when=guard,
            **become,
        )

    return deploy


__all__ = ["factory"]

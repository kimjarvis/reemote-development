# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Aggregate one-way provisioning wave composing every ``reemote.provision`` wave.

Load this file as a local wave through ``reemote local`` from the
``reemote-development`` repository root; it is a wave module, not a standalone
script::

    uv run reemote local inventory/ubuntu.json proxmox/provision_guests.py provision_guests
    uv run reemote local inventory/ubuntu.json proxmox/provision_guests.py provision_guests -D module=uv
    uv run reemote local inventory/ubuntu.json proxmox/provision_guests.py provision_guests --dry

It composes the selected ``reemote.provision.<module>`` waves from this
repository's ``src/reemote/provision`` sources in the dependency order they
require and delegates their execution and ``--dry`` preview to the CLI's
``run_waves`` driver. Provisioning is strictly one-way: there is no
``present`` variable on this wave, and a resolved ``present=False`` for a child
wave selects removal, so it is rejected rather than applied.

The ``module`` variable narrows the run to named waves (default: all 51).
Pass a single name (``-D module=uv``), a comma-separated list
(``-D module=files,uv``) or a sequence (``-D 'module=["files", "uv"]'``), or set
``roles.provision_guests.module`` per host in the inventory. Selection always runs in ``WAVE_ORDER`` order, and
unknown wave names fail variable validation before any host is contacted.

The order encodes the cross-wave prerequisites: ``files`` and ``server`` first
so ``curl`` exists for downloads; ``firewalld`` before ``fail2ban`` so the
firewalld daemon is up when ``fail2ban-firewalld`` starts; ``cargo`` before
``rustup`` so Ubuntu 24.04+ gets its default toolchain; ``podman`` before
``quadlet``, ``buildx`` and ``docker_compose_v2`` so podman's repository
definition wins; ``uv`` before ``ruff`` so the standalone ``uv`` wins the PATH
guards; and ``incus`` last so an enabled Alpine ``reboot_if_needed`` cannot
interrupt another wave. Remaining waves are independent and run alphabetically.

Two global policy overrides resolve the port conflicts between provisioned
daemons: Caddy listens on ``:8085`` (leaving nginx/httpd on ``:80``) and
CrowdSec's LAPI listens on ``127.0.0.1:6060`` (leaving ``127.0.0.1:8080`` free
for test scripts). Both services stay running and enabled.

Per-host preflight runs at the top of ``deploy`` before the host yields its
first request (and before any lazy host connection is opened for it): it checks
the connection username, resolves every wave's ``roles["<name>.provision"]``
mapping (unknown keys or bad values raise) and rejects ``present=False`` on the
selected waves. Per the local-wave contract, variables of child waves are read
from each ``Host`` at deploy time rather than resolved for the whole inventory
up front.
"""

import importlib
import sys
from collections.abc import Generator, Sequence
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

import reemote
from reemote import Deploy, Host, StageItem, VarsSet, resolve_vars, scoped

Inventory = list[dict[str, Any]]

#: One entry per wave in dependency order. ``files`` and ``server`` run before
#: any download; ``firewalld`` precedes ``fail2ban``; ``cargo`` precedes
#: ``rustup``; ``podman`` precedes the Docker CE waves; ``uv`` precedes
#: ``ruff``; ``incus`` is last so an opted-in Alpine reboot cannot disturb the
#: other waves. The rest are independent and alphabetical.
WAVE_ORDER = (
    "files",
    "server",
    "firewalld",
    "fail2ban",
    "cargo",
    "rustup",
    "podman",
    "uv",
    "ruff",
    "apk",
    "apt",
    "buildx",
    "caddy",
    "crontab",
    "crowdsec",
    "dnf",
    "docker_compose_v2",
    "flatpak",
    "fluent_bit",
    "gem",
    "git",
    "go",
    "gpg",
    "hardware",
    "iptables",
    "logrotate",
    "lxc",
    "lxd",
    "mysql",
    "netplan",
    "nftables",
    "npm",
    "openrc",
    "pam_u2f",
    "pip",
    "pnpm",
    "postgresql",
    "quadlet",
    "selinux",
    "snap",
    "step_ca",
    "sysctl",
    "sysctl_d",
    "systemd",
    "systemd_journald",
    "systemd_networkd",
    "tailscale",
    "ufw",
    "wireguard",
    "zfs",
    "incus",
)

#: Uniform per-wave overrides carrying the global conflict policy: Caddy off
#: ``:80`` (C1) and the CrowdSec LAPI off ``127.0.0.1:8080`` (C2).
POLICY_OVERRIDES: dict[str, dict[str, Any]] = {
    "caddy": {"listen_port": 8085},
    "crowdsec": {"lapi_listen": "127.0.0.1:6060"},
}

#: Waves that contact nothing and yield no request; listed in ``WAVE_ORDER`` so
#: every ``reemote.provision`` package is covered.
NOOP_WAVES = frozenset(
    {
        "apk",
        "dnf",
        "openrc",
        "sysctl",
        "sysctl_d",
        "systemd",
        "systemd_journald",
        "systemd_networkd",
    }
)


class PreflightError(ValueError):
    """A controller-side precondition failed for a host before it is contacted."""


def select_waves(module: Sequence[str] | None = None) -> tuple[str, ...]:
    """Return the ordered subset named by ``module`` (all waves when omitted)."""
    if not module:
        return WAVE_ORDER
    unknown = sorted(set(module) - set(WAVE_ORDER))
    if unknown:
        raise PreflightError(
            f"unknown wave(s) for module: {', '.join(unknown)}; "
            f"valid names are: {', '.join(WAVE_ORDER)}"
        )
    requested = set(module)
    return tuple(name for name in WAVE_ORDER if name in requested)


class ProvisionAllVars(BaseModel):
    """The aggregate wave's variables, bound under ``roles["provision_guests"]`` or ``-D``.

    ``module`` accepts either a single wave name (as ``-D module=uv`` delivers
    a raw string) or a sequence of names (comma-separated, JSON array or tuple
    spellings on the command line, or a JSON list in inventory ``roles``).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    module: tuple[str, ...] = ()

    @field_validator("module", mode="before")
    @classmethod
    def _coerce_module(cls, value: Any) -> tuple[str, ...]:
        if value is None or value == "":
            return ()
        if isinstance(value, str):
            return (value,)
        if isinstance(value, (list, tuple)) and all(
            isinstance(item, str) for item in value
        ):
            return tuple(value)
        raise ValueError("module must be a wave name or a sequence of wave names")

    @field_validator("module")
    @classmethod
    def _known_waves(cls, names: tuple[str, ...]) -> tuple[str, ...]:
        select_waves(names)
        return names


@cache
def _provision_package():
    """Import ``reemote.provision`` from this repository's wave sources.

    ``reemote`` resolves through the editable install to the library
    checkout; prepending this repository's ``src/reemote`` directory to the
    package search path makes ``reemote.provision`` -- and every wave
    subpackage, including absolute ``reemote.provision.<wave>`` imports
    between waves -- load from ``src/reemote/provision`` here.
    """
    repo_src = Path(__file__).resolve().parents[1] / "src" / "reemote"
    if str(repo_src) not in reemote.__path__:
        reemote.__path__.insert(0, str(repo_src))
    return importlib.import_module("reemote.provision")


def _wave_model(name: str):
    """The wave package's single ``*ProvisionVars`` role-variable model."""
    package = getattr(_provision_package(), name)
    return next(
        value for key, value in vars(package).items() if key.endswith("ProvisionVars")
    )


def _resolve_wave_vars(name: str, inventory: Inventory):
    """Resolve one wave's role variables for every inventory entry."""
    model = _wave_model(name)
    overrides = POLICY_OVERRIDES.get(name, {})
    return resolve_vars(model, f"{name}.provision", inventory, overrides=overrides)


def _wave_families(name: str) -> tuple[str, ...]:
    """The families a wave effectively acts on (supported minus narrowings)."""
    package = getattr(_provision_package(), name)
    module = sys.modules[package.provision.__module__]
    supported = tuple(getattr(module, "SUPPORTED_FAMILIES", ()))
    provisioned = tuple(getattr(module, "PROVISIONED_FAMILIES", supported))
    return tuple(family for family in supported if family in provisioned)


def preflight_inventory(inventory: Inventory) -> list[str]:
    """Check the inventory preconditions the waves rely on.

    Every entry must carry a connection username (or user), because the incus
    wave grants that login user the admin socket's group and fails mid-run
    without it. A warning is returned for a root login on Ubuntu/RedHat, where
    the lxd wave's ``usermod -aG lxd "$SUDO_USER"`` under sudo may see an unset
    ``SUDO_USER``.
    """
    warnings = []
    for entry in inventory:
        connection = entry.get("connection") or {}
        username = connection.get("username") or connection.get("user")
        if not username:
            raise PreflightError(
                f"inventory entry {entry.get('host')!r} has no connection "
                "username (or user); incus needs it to grant the admin socket "
                "group to the login user"
            )
        if str(username).strip() == "root" and entry.get("family") in (
            "Ubuntu",
            "RedHat",
        ):
            warnings.append(
                f"host {entry.get('host')!r} logs in as root; the lxd wave "
                'runs usermod -aG lxd "$SUDO_USER" under sudo, which needs a '
                "normal login user so SUDO_USER is set"
            )
    return warnings


def preflight_one_way(resolved: dict[str, Any], selected: Sequence[str]) -> None:
    """Reject resolved ``present=False`` for the waves that will run.

    In the per-module waves ``present=False`` removes the software rather than
    opting the host out; the aggregate's contract is one-way provisioning only.
    Waves omitted from ``selected`` (via ``module``) are not checked.
    """
    removals = [
        f"{name}.provision on host {host!r}"
        for name in selected
        for host, host_vars in sorted(resolved[name].values.items())
        if not host_vars.present
    ]
    if removals:
        listed = ", ".join(removals[:10])
        if len(removals) > 10:
            listed += f", and {len(removals) - 10} more"
        raise PreflightError(
            "one-way provisioning forbids present=False, which removes software "
            "rather than skipping a wave (narrow the run with the module variable, "
            "or run the child wave directly for deprovisioning): " + listed
        )


def _host_inventory_entry(host: Host) -> dict[str, Any]:
    """Rebuild one inventory entry from ``host`` so ``resolve_vars`` applies its roles."""
    return {
        "host": host.name,
        "family": host.family,
        "connection": host.connection,
        "roles": host.roles,
    }


def provision_guests(v: VarsSet[ProvisionAllVars]) -> Deploy:
    """Compose the selected waves into one per-host deploy.

    Each wave's own family guard runs inside its child generator, so an
    unsupported host returns immediately without being contacted; the
    ``scoped`` label gives the report tree one branch per wave. Variables of
    each child wave are resolved for the host from its ``roles`` mapping plus
    ``POLICY_OVERRIDES`` before that host yields its first request.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        hv = v.for_host(host)
        selected = select_waves(hv.module)
        entry = _host_inventory_entry(host)
        for warning in preflight_inventory([entry]):
            print(f"WARNING: {warning}", file=sys.stderr)
        # Resolve all wave models for this host so a misspelled role key or bad
        # value fails before this host's first request, even if unselected.
        resolved = {name: _resolve_wave_vars(name, [entry]) for name in WAVE_ORDER}
        preflight_one_way(resolved, selected)
        for name in selected:
            child = getattr(_provision_package(), name).provision(resolved[name])
            yield from scoped(f"{name}.provision", child)(host)

    return deploy


__all__ = ["ProvisionAllVars", "provision_guests"]

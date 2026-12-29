# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Proxmox and fleet-provisioning wave modules.

Re-exports the guest-rebuild wave factory and its role variables from
``rebuild_guests_from_templates.py`` so they are reachable as
``proxmox.rebuild_guests_from_templates`` and
``proxmox.DevHostsProvisionVars`` through the package name.
"""

from .rebuild_guests_from_templates import (
    DevHostsProvisionVars,
    rebuild_guests_from_templates,
)

__all__ = ["DevHostsProvisionVars", "rebuild_guests_from_templates"]

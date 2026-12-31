# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Read the ``apk.ApkPackage`` fact for one package on Alpine hosts.

This wave yields the public ``ApkPackage`` fact, which runs ``apk info -a
curl`` and parses its labelled field sections into the package's
version-and-release, one-line description, upstream webpage, license, installed
size and its ``depends on``/``provides`` lists. This example inspects ``curl``,
whose ``depends on`` and ``provides`` lists are populated -- the fields a
name-only live gather does not check. An absent package (or a host without apk)
prints no field header -- the command's ``2>/dev/null || true`` swallows the
non-zero exit -- so it reports ``None`` outright, the ``apt.DebPackage``
tolerance. This is the detail view ``ApkInstalledPackages`` cannot give: its
``apk list --installed`` rows report only whether a name is installed and at
which version, never its dependencies, size or description, so a deploy
validating a specific package's version or dependency set reads it here. One
deliberate gap against the sibling ``apt.AptPolicy``: apk's ``apk info`` prints
no repository field, so the package's own metadata is all this fact reports --
the ``{origin}`` source package of every installed name is what
``ApkInstalledPackages`` parses and the configured repositories are what
``ApkRepositories`` reports.

Hosts outside the ``"Alpine"`` family return before the fact barrier and are
never contacted. ``apk`` ships with Alpine, so this wave assumes it is already
present and makes no host changes. The fact result is printed as JSON.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/apk/apk_apk_package.py factory
"""

import json
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_alpine

from reemote import apk

# The package whose detail to inspect: version, description, size, license and
# its populated dependency and provides sets.
PACKAGE = "curl"


def factory() -> Deploy:
    """Build the package-detail fact deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_alpine(host):
            return
        apk_package = yield fact(
            apk.ApkPackage,
            PACKAGE,
            name=f"Read apk.ApkPackage({PACKAGE!r})",
        )
        print(f"== {host.name}: apk.ApkPackage({PACKAGE!r}) ==")
        print(json.dumps(apk_package, indent=2))

    return deploy


__all__ = ["factory"]

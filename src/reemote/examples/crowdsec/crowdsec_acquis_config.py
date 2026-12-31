# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Install CrowdSec acquisition YAML from binary streams, then restore.

This local wave shows ``crowdsec.acquis_config``'s spool-and-install flow with
``io.BytesIO`` binary source streams. The operation reads the destination's
current raw text through ``CrowdSecAcquisConfigFile`` and is a no-op when it
already matches; otherwise it uploads the stream's bytes to a
destination-derived temporary spool as the login user and installs them at the
target ``path`` and ``mode`` under ``sudo``, optionally reloading CrowdSec.

Live fixtures under ``tests/fixtures/live/crowdsec/`` in the reemote library
repository cover text streams (``"io:..."`` StringIO values); binary
``BytesIO`` kwargs cannot be serialized by live harvest capture, so this wave
keeps the binary stream form. Both YAML payloads carry a ``labels`` mapping
because CrowdSec 1.7+ rejects acquisition items without one. The wave exercises
non-default ``path`` and ``mode`` arguments and both values of ``reload``: one
demo file is installed with ``reload=True`` and mode ``0640``, and a second
with ``reload=False`` and the default mode. Both write demo-scoped paths
outside ``/etc/crowdsec/acquis.yaml`` and ``/etc/crowdsec/acquis.d/``, so the
engine's own log capture is never replaced.

``run_waves`` runs each generator body once and applies each yielded request
before pulling the next, so there is no prepare/apply identity check and each
``io.BytesIO`` is constructed fresh inside the generator body -- no seek
position is ever shared between concurrent hosts or successive runs. Two
``CrowdSecAcquisConfigFile`` fact barriers read both demo paths before the
demo installs; the closing requests restore each path to its prior content
(``files.install`` when it existed, ``files.file(present=False)`` when absent)
and finish with a state-gated ``systemd.service`` reload so the engine returns
to its original state. Restoration rides the wave's own request sequence
rather than a separate ``finally`` pass: a failure partway through leaves the
steps completed before it in place. A demo path that existed beforehand is
restored at mode ``0644`` with ``root:root`` ownership.

The wave assumes CrowdSec is already installed and provisioned on its hosts
(for example through the ``reemote.provision.crowdsec.provision`` wave); it
does not install CrowdSec itself. Every request and fact barrier elevates
with ``sudo=True`` and every request carries ``when=is_ubuntu_or_redhat``
(``Ubuntu`` and ``RedHat`` only). The deploy returns before its first fact
barrier on any other family, so ``Alpine`` hosts are never contacted. The run
is reversible for the two demo paths.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/crowdsec/crowdsec_acquis_config.py factory
"""

import io
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_redhat

from reemote import CrowdSecAcquisConfigFile, crowdsec, files, op, systemd

DEMO_PATH = "/etc/crowdsec/reemote-demo-acquis.yaml"
DEMO_MODE = "0640"
NO_RELOAD_PATH = "/etc/crowdsec/reemote-demo-acquis-no-reload.yaml"

# Both YAML payloads carry labels (required by CrowdSec 1.7+).
ACQUIS_YAML = (
    "filenames:\n  - /var/log/auth.log\n  - /var/log/syslog\nlabels:\n  type: syslog\n"
)
NO_RELOAD_YAML = "filenames:\n  - /var/log/messages\nlabels:\n  type: syslog\n"


def factory() -> Deploy:
    """Build the acquisition configuration demo-and-restore deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Install both demo files, then restore prior contents and reload.

        The two ``CrowdSecAcquisConfigFile`` barriers capture pre-run state
        before any mutation. The demo requests run first, then the restore
        branches on the captured values: ``run_waves`` applies each request
        before pulling the next item, so the restore branches never race the
        demo installs.
        """
        if not is_ubuntu_or_redhat(host):
            return
        prior_demo = yield fact(
            CrowdSecAcquisConfigFile,
            path=DEMO_PATH,
            sudo=True,
            name="Read prior demo acquisition configuration",
        )
        prior_no_reload = yield fact(
            CrowdSecAcquisConfigFile,
            path=NO_RELOAD_PATH,
            sudo=True,
            name="Read prior no-reload acquisition configuration",
        )
        yield op(
            crowdsec.acquis_config,
            name="Install acquisition configuration",
            content=io.BytesIO(ACQUIS_YAML.encode("utf-8")),
            path=DEMO_PATH,
            mode=DEMO_MODE,
            reload=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        yield op(
            crowdsec.acquis_config,
            name="Install acquisition configuration without reload",
            content=io.BytesIO(NO_RELOAD_YAML.encode("utf-8")),
            path=NO_RELOAD_PATH,
            reload=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )
        if prior_demo is None:
            yield op(
                files.file,
                name="Remove the demo acquisition configuration",
                path=DEMO_PATH,
                present=False,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
        else:
            yield op(
                files.install,
                name="Restore the original acquisition configuration",
                content=prior_demo,
                dest=DEMO_PATH,
                mode="0644",
                user="root",
                group="root",
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
        if prior_no_reload is None:
            yield op(
                files.file,
                name="Remove the no-reload demo acquisition configuration",
                path=NO_RELOAD_PATH,
                present=False,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
        else:
            yield op(
                files.install,
                name="Restore the original no-reload acquisition configuration",
                content=prior_no_reload,
                dest=NO_RELOAD_PATH,
                mode="0644",
                user="root",
                group="root",
                sudo=True,
                when=is_ubuntu_or_redhat,
            )
        yield op(
            systemd.service,
            name="Reload CrowdSec after the acquisition cleanup",
            service="crowdsec",
            running=None,
            reloaded=True,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

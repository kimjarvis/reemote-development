# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Install a ``.rpm`` file already on the host, with version idempotence.

This local wave shows how a deploy drives ``dnf.rpm`` on RedHat hosts through
the barrier-aware wave driver: a ``LinuxDistribution`` ``fact`` barrier picks
the host's Enterprise Linux major payload and a ``RpmPackage`` barrier records
whether ``sl`` was installed before the run, then the deploy stages the
``.rpm``, installs it twice, drops the artifact, and removes the package again
when the run installed it.

``dnf.rpm`` installs (or with ``present=False`` removes) a ``.rpm`` file that
already exists on the *target host* -- here ``sl``, the steam-locomotive ``ls``
joke, the kind of small standalone ``.rpm`` one commonly downloads from a
mirror and installs by hand. The ``src`` is therefore a **remote** path, not a
controller-side one: upload the file first with ``files.put`` (or place it
there by any other means). Unlike the baseline -- whose ``dnf.rpm`` can also
*download* a remote ``.rpm`` mid-deploy -- reemote's ``dnf.rpm`` installs a
*binary* file that must already be on the host, so a ``src`` with a URL scheme
raises ``ValueError``; stage a URL with ``files.download_url`` (which fetches
control-side and installs a binary body intact since #23) or, as here, on the
host itself. This example stages the file with a demo-side ``curl`` one-liner
(a raw ``StringCommand``, the same pattern as ``server_op_sysctl.py``'s
``sysctl_set``) yielded before the install, so the ``.rpm`` really exists on
the host when ``dnf.rpm`` reads it. ``sl`` is deliberately small (~16 KB, and
its only library dependency ``ncurses-libs`` is part of the RedHat base on
both Enterprise Linux majors) so ``rpm -i`` installs it without resolving
anything; point an entry of :data:`SL_RPMS` at any standalone ``.rpm`` to
install a different package.

EPEL splits its tree by Enterprise Linux major and names the build after it,
so the payload is keyed by major rather than hardcoded:
``sl-5.02-1.el9.x86_64.rpm`` lives under ``epel/9`` and
``sl-5.02-1.el10_1.x86_64.rpm`` under ``epel/10`` (both measured against
``dl.fedoraproject.org``). ``host.family`` reads the same ``"RedHat"`` on EL9
and EL10, so the wave reads ``LinuxDistribution`` through a ``fact`` barrier
and :func:`sl_stage` turns the reported major into the path and URL the
requests carry. The old hard-coded EL9 URL was not a loud failure either:
``rpm -i --test`` of the EL9 build on the EL10 demo host exits 0, so an EL10
host quietly ends up with an Enterprise Linux 9 package -- the silent form of
an unavailable-package bug, which is why the payload is resolved per major
here.

``dnf.rpm`` reads the file's ``name``/``version`` through the ``RpmPackage``
fact, then reads the installed package of that name, and counts the package
as present only when the installed version matches the file's. It installs
with ``rpm -i`` only when it does not, so re-running is a no-op. The wave
yields the *same* install request twice: the wave driver materializes and
applies each request in its own step, so the first installs and the second
reports a no-op through the fresh per-step fact cache, which sees the package
the first step installed. A cleanup request then ``rm -f``s the staged
``.rpm`` -- the state a tmpreaper, a container-image slimming step or a hand
eventually puts a real host in -- and a final ``present=False`` request
removes ``sl`` when the ``RpmPackage`` barrier found it absent before the run,
because every ``dnf.rpm`` request carries ``package="sl"``, the *identity
hint* that lets the presence test fall back to the installed rpm database
when the artifact no longer answers (issue #55). Without the hint that last
request would silently no-op (only the file carried the name) and leave
``sl`` behind. Every ``dnf.rpm`` request also carries ``version=`` with the
major's rpm ``VERSION-RELEASE`` (``5.02-1.el9`` on EL9, ``5.02-1.el10_1`` on
EL10), compared verbatim, pinning the fallback further. Both are fallbacks
and never overrides -- while the file is readable its ``name``/``version``
decide, so an upgrade against a new ``.rpm`` still fires. So the wave is
*self-restoring*: it removes only the package it installed and leaves a
pre-existing ``sl`` untouched, so the shared RedHat hosts come back as the
sweep found them. The restoration rides the wave's own request sequence
(removing the staged artifact and, when this run installed it, the package);
there is no separate cleanup pass, so a failure partway through leaves the
earlier steps in place.

Installing a package writes to the root-owned rpm database, so the three
``dnf.rpm`` requests are flagged ``sudo=True`` and the driver elevates their
``rpm -i``/``dnf remove`` commands. Because the wave driver materializes each
request against a fresh per-step fact cache, the command is a plain ``rpm -i``
-- not the baseline's defensive ``rpm -q `rpm -qp <src>` ... || rpm -i <src>``
runtime check -- which also keeps elevation correct (a ``sudo``-prefixed
``|| ...`` chain would leave its fallback arm unprivileged). The staging and
artifact-cleanup steps stay unprivileged: writing to ``/tmp`` and running
``curl`` or ``rm -f`` on the login user's own file need no root.

The wave assumes ``dnf`` and ``rpm`` are already present on stock RedHat hosts
(they ship in its baseline image); it does not provision the software itself.
Every request also carries ``when=is_redhat``, the declarative eligibility
guard (see ``examples/core/composition/composed_when_guard.py``). The
predicate reads only **static** inventory data -- ``host.family``, set by the
``"family"`` key of the inventory entry -- and is a stable module-level
function. The driver skips a rejected request without materializing it, so a
guarded step renders as ``[skipped: when guard is_redhat]``, and the deploy
returns before its fact barriers on a non-RedHat host so on the Alpine and
Ubuntu hosts neither the commands nor the fact reads run. The shared
``inventory.json`` holds RedHat-family hosts alongside hosts in other
families, so the run visibly installs and restores on the RedHat hosts and
skips every other one.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/dnf/dnf_rpm.py factory
"""

from collections.abc import AsyncGenerator, Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_redhat

from reemote import (
    Command,
    LinuxDistribution,
    OpContext,
    RpmPackage,
    StringCommand,
    dnf,
    op,
)

# The ``.rpm`` to install, as a ``(path on the target host, URL to stage it
# from, rpm VERSION-RELEASE hint)`` triple per Enterprise Linux major. A ``.rpm``
# is binary, so it is curled onto the host here (``files.download_url`` would
# fetch it control-side and install the bytes intact) before ``dnf.rpm`` reads
# it. EPEL publishes a distinct build per major -- measured December 2026 against
# dl.fedoraproject.org, whose ``epel/9`` tree carries
# ``sl-5.02-1.el9.x86_64.rpm`` and whose ``epel/10`` tree carries
# ``sl-5.02-1.el10_1.x86_64.rpm`` -- so the triple is keyed by the host's read
# major instead of hardcoded, and an EL10 host is never handed the EL9 payload.
# The path and version are shared by the install and removal requests below so
# they carry identical operation kwargs (only the log ``name`` and ``present``
# differ), and SL_PACKAGE is the identity hint (issue #55) they all carry, so
# the requests still converge once the cleanup step removes the staged artifact.
SL_RPMS: dict[int, tuple[str, str, str]] = {
    9: (
        "/tmp/sl-5.02-1.el9.x86_64.rpm",
        (
            "https://dl.fedoraproject.org/pub/epel/9/Everything/x86_64/Packages/s/"
            "sl-5.02-1.el9.x86_64.rpm"
        ),
        "5.02-1.el9",
    ),
    10: (
        "/tmp/sl-5.02-1.el10_1.x86_64.rpm",
        (
            "https://dl.fedoraproject.org/pub/epel/10/Everything/x86_64/Packages/s/"
            "sl-5.02-1.el10_1.x86_64.rpm"
        ),
        "5.02-1.el10_1",
    ),
}
SL_DEFAULT = 9
SL_PACKAGE = "sl"


def sl_stage(distro: dict[str, Any]) -> tuple[str, str, str]:
    """The ``(path, url, version)`` triple this host's Enterprise Linux major installs.

    Reads ``major`` from the ``LinuxDistribution`` ``fact`` barrier result.
    The family cannot express the choice -- it reads ``"RedHat"`` on EL9 and
    EL10 alike -- so the major comes from the fact. A missing or unparseable
    value falls back to :data:`SL_DEFAULT`. The result is a plain tuple, so
    the request kwargs stay hashable.
    """
    try:
        return SL_RPMS[int(distro["major"])]
    except (KeyError, TypeError, ValueError):
        return SL_RPMS[SL_DEFAULT]


async def download_rpm(
    ctx: OpContext, path: str, url: str
) -> AsyncGenerator[Command]:
    """Stage the ``sl`` ``.rpm`` on the host (demo-side download step).

    reemote's ``dnf.rpm`` takes a *remote* path and a ``.rpm`` is binary, so
    the file must already exist on the target host. This wave stages it with a
    stateless one-liner over the public raw ``StringCommand`` descriptor -- the
    same demo-side pattern as ``server_op_sysctl.py``'s ``sysctl_set``. The
    ``test -f ... || curl`` guard downloads only when the file is absent, so a
    re-run is cheap; like the baseline's download step it reads no fact and
    always reports a change. Writing to ``/tmp`` and running ``curl`` need no
    root, so the request is *not* elevated (the ``dnf.rpm`` install that
    follows is). ``path`` and ``url`` arrive as the host's per-major pair from
    :func:`sl_stage`.
    """
    ctx.changed = True
    ctx.reason = "will stage the sl .rpm on the host with curl"
    yield StringCommand(f"test -f {path} || curl -fsSL -o {path} {url}")


async def remove_staged_rpm(ctx: OpContext, path: str) -> AsyncGenerator[Command]:
    """Delete the staged ``.rpm`` from the host (demo-side cleanup step).

    The point of the request is to take the artifact away *while the package
    stays installed*, which is the state a tmpreaper, an image-slimming step or
    a hand eventually puts a real host in -- and the state the hinted
    ``dnf.rpm`` removal below has to work from. Like the staging step it is a
    stateless raw ``StringCommand`` (``rm -f`` succeeds whether or not the file
    is there) and needs no root, since the login user created the file in
    ``/tmp``.
    """
    ctx.changed = True
    ctx.reason = "will remove the staged sl .rpm from the host"
    yield StringCommand(f"rm -f {path}")


def factory() -> Deploy:
    """Build the ``sl`` .rpm install/remove deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Stage the ``sl`` ``.rpm``, install it twice, drop the artifact, then
        remove the package.

        The ``LinuxDistribution`` fact barrier supplies the host's Enterprise
        Linux major for :func:`sl_stage`, and the ``RpmPackage`` fact barrier
        records whether ``sl`` was installed before the run. The first request
        stages the file on the host with a demo-side ``curl`` (``dnf.rpm``
        takes a remote path, and a ``.rpm`` is binary so the file has to be
        put there before it is read); it is unprivileged, since writing
        ``/tmp`` and running ``curl`` need no root. The next two requests
        install the file's package: the first installs, the second carries
        the same arguments and is a guaranteed no-op, because the wave driver
        materializes each step against a fresh per-step fact cache that sees
        the package the first step installed. The three ``dnf.rpm`` requests
        carry the ``package`` identity hint, together with the major's
        ``version`` pin. The fourth request removes the staged ``.rpm``
        itself, and when ``sl`` was absent before the run the last request
        removes the package (``present=False``): with the artifact gone the
        hinted request reads the rpm database instead of no-opping silently,
        so the wave stays self-restoring and leaves the shared RedHat hosts as
        it found them. A host that already had ``sl`` keeps it.

        Installing and removing a package write to the root-owned rpm
        database, so the three ``dnf.rpm`` requests are flagged ``sudo=True``
        and the driver elevates their commands over SSH; the staging and
        cleanup steps stay unprivileged.

        Any request a host skips still keeps its lockstep slot, rendered as
        ``[skipped: when guard is_redhat]``; eligibility is expressed with the
        ``when=is_redhat`` guard each request carries and the early return
        before the fact barriers, so a non-RedHat host is never contacted.
        """
        if not is_redhat(host):
            return
        distro = yield fact(
            LinuxDistribution,
            name="Read LinuxDistribution",
        )
        preinstalled = yield fact(
            RpmPackage,
            SL_PACKAGE,
            name="Read RpmPackage (installed sl)",
        )
        path, url, version = sl_stage(distro)
        yield op(
            download_rpm,
            name="Stage sl rpm on the host",
            path=path,
            url=url,
            when=is_redhat,
        )
        yield op(
            dnf.rpm,
            name="Install sl rpm",
            src=path,
            package=SL_PACKAGE,
            version=version,
            sudo=True,
            when=is_redhat,
        )
        yield op(
            dnf.rpm,
            name="Re-install sl rpm (no-op)",
            src=path,
            package=SL_PACKAGE,
            version=version,
            sudo=True,
            when=is_redhat,
        )
        yield op(
            remove_staged_rpm,
            name="Remove the staged sl rpm",
            path=path,
            when=is_redhat,
        )
        if preinstalled is None:
            yield op(
                dnf.rpm,
                name="Remove sl rpm (file gone, via package=)",
                src=path,
                present=False,
                package=SL_PACKAGE,
                version=version,
                sudo=True,
                when=is_redhat,
            )

    return deploy


__all__ = ["factory"]

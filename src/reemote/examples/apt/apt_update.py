# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Update apt repositories -- the standalone, stateless package-list refresh.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's two-phase execution model
over a **real SSH transport** (asyncssh): the CLI reads and validates the
inventory, then runs the wave's deploy to plan and apply its requests.

``apt.update`` mirrors the baseline's ``apt.update``: it refreshes the package
lists with the bare ``apt-get update`` -- no non-interactive wrapper, since
``update`` asks no questions. By default it is **non-idempotent**: it reads
no fact and always reports a change, exactly like the stateless
``update=True`` prefix of ``apt.packages``. That default refresh is covered
by the live fixtures, so this wave yields only the remaining,
live-uncovered form: a request with ``cache_valid_time=300``.

``cache_valid_time`` (Ansible's ``apt`` module option of the same name) gates
that yield on the in-namespace ``AptUpdateStamp`` fact -- the mtime of
``/var/lib/apt/periodic/update-success-stamp``, which ``apt-get update``
itself touches on success (the operation never yields a separate
``touch``). When ``cache_valid_time > 0`` and the stamp is at most that many
seconds old, the operation returns with reason ``apt update skipped, cache
is fresh`` and no change is reported, making it idempotent within that
window; when the stamp is stale it refreshes the lists as above. The age is
compared against the *controller's* UTC clock (Ansible's shape -- a fact read
of the target's clock would double the gather for a gate that is only ever
approximate); a missing or unreadable stamp counts as stale, so the update
still runs; ``cache_valid_time=0`` (the default) keeps the always-update
behaviour. This is the reversal of the earlier
"the baseline's ``cache_time`` is deliberately dropped" decision -- with
``AptUpdateStamp`` in-namespace, the Ansible-shaped parameter is expressible
without breaking the namespaces' zero-cross-module-import invariant (the
baseline reads the stamp through its ``files.File``/``server.Date`` pair).
The baseline's ``cache_time`` keyword is still absorbed by ``**kwargs``
with no effect -- the first-class spelling is ``cache_valid_time``,
matching Ansible. ``wait_for_lock=True`` (or an int) makes apt wait for its
lock instead of failing instantly, useful when unattended-upgrades may hold
it right after boot.

Refreshing the lists writes to the root-owned ``/var/lib/apt`` state, so
the request is flagged ``sudo=True`` and the driver elevates its command.

Every request carries ``when=is_ubuntu``: the predicate from
:mod:`reemote.utilities` reads only static inventory data (``host.family``),
so both phases reach the same skip decision. The driver skips a rejected
request without materializing it -- the ``apt-get update`` command never
runs on a non-Ubuntu host -- and plan and log render
``[skipped: when guard is_ubuntu]``. The wave assumes ``apt`` is already
present on stock Ubuntu hosts and creates no files of its own to clean up;
it only refreshes apt's index state, which apt re-fetches on demand.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/apt/apt_update.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu

from reemote import apt, op


def factory() -> Deploy:
    """Build the freshness-gated update deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Yield the freshness-gated update form.

        The request reads ``AptUpdateStamp`` through ``cache_valid_time=300``:
        a fresh stamp skips the refresh with no change, while a stale or
        missing stamp refreshes the lists under ``sudo=True``.
        """
        yield op(
            apt.update,
            name="Update apt repositories (freshness gate)",
            cache_valid_time=300,
            sudo=True,
            when=is_ubuntu,
        )

    return deploy


__all__ = ["factory"]

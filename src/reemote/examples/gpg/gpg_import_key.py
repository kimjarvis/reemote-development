# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Import a GPG key into the login keychain with keyid idempotence.

This local wave shows how a deploy drives ``gpg.import_key`` on hosts in every
family the inventory holds (Alpine, Ubuntu and RedHat). The key content is a
controller-side seekable IO stream, never a filename or URL: one request spools
the stream to a sha1-derived ``/tmp`` directory over scp as the login user and
imports it with ``gpg --batch --yes --import``. Without a ``keyid`` the import
is deliberately non-idempotent -- the stream's fingerprint is unknowable
controller-side, so gpg always runs -- so the wave passes ``keyid=...`` to
compare against the ``GpgKeys`` fact instead. The deploy sends the import
twice: the first request imports the key, the second sees it in ``GpgKeys`` and
is the idempotent no-op repeat. The no-``keyid``, ``dest=...`` keyring-file and
``secret=True`` import forms are covered by the live fixtures.

The stream is built inside the deploy body, once per deploy. ``run_waves``
materializes and applies each request in the same step, so there is no second
phase comparing the stream by identity, and a fresh ``io.BytesIO`` per deploy
cannot go stale between runs; the operation rewinds it before every read.

The embedded stream carries the real Docker CE release signing key for
CentOS/rpm (fingerprint ``060A61C51B558A7F742B77AAC52FEB6B621E9F35``, published
at ``https://download.docker.com/linux/centos/gpg``), so the import succeeds on
the demo hosts; swap in your own vendor key when deploying elsewhere. Every
request stays unprivileged, so the key lands in the *login user's* keychain --
the one the ``GpgKeys`` fact probe reads -- and no request carries a ``when``
guard, because every step is family-neutral. The wave assumes gpg is already
installed on every host.

The deploy opens with a read-only ``GpgKeys`` fact barrier: its answer tells
each host whether the demo key was already in the login keychain before the
run, so the closing ``gpg.delete_key`` deletes only a key this run imported --
a pre-existing key is left in place and the host is restored as found.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/gpg/gpg_import_key.py factory
"""

import io
from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact

from reemote import GpgKeys, gpg, op

# The key content: real armored bytes, the Docker CE release signing key for
# CentOS/rpm. A fresh io.BytesIO over these bytes is built per deploy.
GPG_KEY_BYTES = (
    b"-----BEGIN PGP PUBLIC KEY BLOCK-----\n"
    b"\n"
    b"mQINBFit5IEBEADDt86QpYKz5flnCsOyZ/fk3WwBKxfDjwHf/GIflo+4GWAXS7wJ\n"
    b"1PSzPsvSDATV10J44i5WQzh99q+lZvFCVRFiNhRmlmcXG+rk1QmDh3fsCCj9Q/yP\n"
    b"w8jn3Hx0zDtz8PIB/18ReftYJzUo34COLiHn8WiY20uGCF2pjdPgfxE+K454c4G7\n"
    b"gKFqVUFYgPug2CS0quaBB5b0rpFUdzTeI5RCStd27nHCpuSDCvRYAfdv+4Y1yiVh\n"
    b"KKdoe3Smj+RnXeVMgDxtH9FJibZ3DK7WnMN2yeob6VqXox+FvKYJCCLkbQgQmE50\n"
    b"uVK0uN71A1mQDcTRKQ2q3fFGlMTqJbbzr3LwnCBE6hV0a36t+DABtZTmz5O69xdJ\n"
    b"WGdBeePCnWVqtDb/BdEYz7hPKskcZBarygCCe2Xi7sZieoFZuq6ltPoCsdfEdfbO\n"
    b"+VBVKJnExqNZCcFUTEnbH4CldWROOzMS8BGUlkGpa59Sl1t0QcmWlw1EbkeMQNrN\n"
    b"spdR8lobcdNS9bpAJQqSHRZh3cAM9mA3Yq/bssUS/P2quRXLjJ9mIv3dky9C3udM\n"
    b"+q2unvnbNpPtIUly76FJ3s8g8sHeOnmYcKqNGqHq2Q3kMdA2eIbI0MqfOIo2+Xk0\n"
    b"rNt3ctq3g+cQiorcN3rdHPsTRSAcp+NCz1QF9TwXYtH1XV24A6QMO0+CZwARAQAB\n"
    b"tCtEb2NrZXIgUmVsZWFzZSAoQ0UgcnBtKSA8ZG9ja2VyQGRvY2tlci5jb20+iQI3\n"
    b"BBMBCgAhBQJYrep4AhsvBQsJCAcDBRUKCQgLBRYCAwEAAh4BAheAAAoJEMUv62ti\n"
    b"Hp816C0P/iP+1uhSa6Qq3TIc5sIFE5JHxOO6y0R97cUdAmCbEqBiJHUPNQDQaaRG\n"
    b"VYBm0K013Q1gcJeUJvS32gthmIvhkstw7KTodwOM8Kl11CCqZ07NPFef1b2SaJ7l\n"
    b"TYpyUsT9+e343ph+O4C1oUQw6flaAJe+8ATCmI/4KxfhIjD2a/Q1voR5tUIxfexC\n"
    b"/LZTx05gyf2mAgEWlRm/cGTStNfqDN1uoKMlV+WFuB1j2oTUuO1/dr8mL+FgZAM3\n"
    b"ntWFo9gQCllNV9ahYOON2gkoZoNuPUnHsf4Bj6BQJnIXbAhMk9H2sZzwUi9bgObZ\n"
    b"XO8+OrP4D4B9kCAKqqaQqA+O46LzO2vhN74lm/Fy6PumHuviqDBdN+HgtRPMUuao\n"
    b"xnuVJSvBu9sPdgT/pR1N9u/KnfAnnLtR6g+fx4mWz+ts/riB/KRHzXd+44jGKZra\n"
    b"IhTMfniguMJNsyEOO0AN8Tqcl0eRBxcOArcri7xu8HFvvl+e+ILymu4buusbYEVL\n"
    b"GBkYP5YMmScfKn+jnDVN4mWoN1Bq2yMhMGx6PA3hOvzPNsUoYy2BwDxNZyflzuAi\n"
    b"g59mgJm2NXtzNbSRJbMamKpQ69mzLWGdFNsRd4aH7PT7uPAURaf7B5BVp3UyjERW\n"
    b"5alSGnBqsZmvlRnVH5BDUhYsWZMPRQS9rRr4iGW0l+TH+O2VJ8aQ\n"
    b"=0Zqq\n"
    b"-----END PGP PUBLIC KEY BLOCK-----\n"
)

# The key's full fingerprint, for the keyid-keyed idempotence probes and the
# cleanup delete.
GPG_KEY_FINGERPRINT = "060A61C51B558A7F742B77AAC52FEB6B621E9F35"


def factory() -> Deploy:
    """Build the key import deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Import the key with keyid twice, then remove it unless pre-existing.

        Every request is unprivileged, so the keychain import targets the login
        user's keychain -- the one the ``GpgKeys`` fact probe reads -- and the
        spool transfer is the same unprivileged scp on every host.
        """
        key_stream = io.BytesIO(GPG_KEY_BYTES)
        keys = yield fact(GpgKeys, name="Read GpgKeys")
        already_present = any(
            entry.get("fingerprint", "").upper() == GPG_KEY_FINGERPRINT
            or GPG_KEY_FINGERPRINT.endswith(entry["id"].upper())
            for entry in keys
        )
        yield op(
            gpg.import_key,
            name="Import demo GPG key with keyid",
            src=key_stream,
            keyid=GPG_KEY_FINGERPRINT,
        )
        yield op(
            gpg.import_key,
            name="Import demo GPG key with keyid (again)",
            src=key_stream,
            keyid=GPG_KEY_FINGERPRINT,
        )
        if not already_present:
            yield op(
                gpg.delete_key,
                name="Delete the imported demo key",
                keyid=GPG_KEY_FINGERPRINT,
            )

    return deploy


__all__ = ["factory"]

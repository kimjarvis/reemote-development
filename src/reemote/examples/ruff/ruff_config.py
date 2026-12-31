# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Write a nested Ruff TOML configuration file with ruff.config.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's two-phase execution model
over a **real SSH transport** (asyncssh): the CLI reads and validates the
inventory, then runs the wave's deploy to plan and apply its requests.

``ruff.config`` renders a deterministic TOML document from hashable
tuple-of-pairs configuration and delegates the content write to
``files.install`` (and mode convergence or removal to ``files.file``). The
live fixtures under ``tests/fixtures/live/ruff/config/`` cover the
flat-configuration write, idempotence, mode convergence and removal; the YAML
schema has no tuple type, so nested tables arrive as lists the renderer
rejects, and this wave keeps the nested-table and array shape: scalars, nested
``lint`` and ``format`` tables, arrays, and per-file ignores.

The deploy opens with a ``FileExists`` fact barrier for the `/tmp` target path.
When the path is already present the wave yields nothing, so pre-existing state
is left untouched; otherwise it writes the configuration and removes it again
in a closing cleanup request, leaving the host as found. The configuration is
written unprivileged under `/tmp` through ``files.install`` and needs neither
``uv`` nor ``ruff`` on the host.

No ``when`` guard is carried here: ``ruff.config`` writes through
``files.install`` under `/tmp` and every request is family-neutral shell text,
so the deploy runs on every host in the inventory and plan and log show a real
command (or "no change") in each host's lockstep slot. The wave assumes only
the stock shell and filesystem tools and is reversible.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/ruff/ruff_config.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact

from reemote import FileExists, op, ruff

CONFIG_PATH = "/tmp/reemote-ruff-example.toml"
CONFIG = (
    ("line-length", 100),
    ("target-version", "py312"),
    ("fix", True),
    ("show-fixes", False),
    ("unsafe-fixes", False),
    (
        "lint",
        (
            ("select", ("E", "F", "I", "UP", "B")),
            ("ignore", ("E501",)),
            ("preview", True),
            ("explicit-preview-rules", False),
        ),
    ),
    (
        "format",
        (
            ("quote-style", "double"),
            ("indent-style", "space"),
            ("indent-width", 4),
            ("line-ending", "lf"),
            ("skip-magic-trailing-comma", False),
        ),
    ),
    (
        "per-file-ignores",
        (
            ("tests/*", ("S101",)),
            ("__init__.py", ("F401",)),
        ),
    ),
)


def factory() -> Deploy:
    """Build the nested-configuration deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Write the nested config and remove it again when this run created it.

        The opening ``FileExists`` barrier reads the pre-state before any
        change: a pre-existing file is left untouched, while an absent one is
        written by ``ruff.config`` and removed in the closing cleanup request.
        """
        existing = yield fact(
            FileExists,
            CONFIG_PATH,
            name=f"Read FileExists ({CONFIG_PATH})",
        )
        if existing:
            return
        yield op(
            ruff.config,
            name="Write nested Ruff configuration",
            path=CONFIG_PATH,
            config=CONFIG,
            mode="0644",
        )
        yield op(
            ruff.config,
            name="Remove nested Ruff configuration (cleanup)",
            path=CONFIG_PATH,
            present=False,
        )

    return deploy


__all__ = ["factory"]

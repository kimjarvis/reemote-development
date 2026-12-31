# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Add a tuple multiport ``ufw.rule`` on Ubuntu and Alpine, then remove it.

This is a *usage* example, not part of the library. It is a local wave the
``reemote local`` action drives through reemote's barrier-aware wave driver
over a **real SSH transport** (asyncssh). A ``UfwRules`` fact barrier reads
the stored ruleset before the demo adds anything, so the wave can hand each
host back the ruleset it started with.

The wave demonstrates the one ``ufw.rule`` request form the live fixtures
cannot express: a **tuple** of ports (``port=(80, 443)``) rendered as one
multiport rule from a trusted subnet. Request arguments must stay hashable
for ``OperationRequest``, and YAML has no tuple type -- live scenario
``kwargs`` lists stay Python lists, while ``ufw.rule`` joins tuples into one
comma multiport token. Every other ``ufw.rule`` request form (int ports,
string multiports and ranges, source ports, app profiles, routes, logging,
``insert``, source/destination addresses and ``allow``/``deny``/``reject``/
``limit`` actions, plus ``present=False`` deletion and pass-2 no-ops) is
exercised and asserted live under ``tests/fixtures/live/ufw/rule/``, as are
``ufw.state``, ``ufw.default_policy``, ``ufw.logging``, ``ufw.reset`` and the
``UfwStatus``/``UfwRules``/``UfwApplications`` facts.

ufw maintains IPv4 and IPv6 rules side by side, so one add creates both the
plain row and its ``(v6)`` twin. ``present=False`` deletes by rule
*specification* -- ``ufw delete <action> <spec>`` rather than by shifting
rule number.

The wave is self-restoring: after the add request it yields a matching
``present=False`` delete (by specification, comment omitted, mirroring ufw's
comment-less delete) **only when** the pre-run ``UfwRules`` snapshot did not
already hold the rule's comment-less identity signature. A pre-existing
matching rule is left untouched, and an already-absent delete plans a no-op
rather than a failing ``ufw delete``. Like every wave cleanup written as
trailing requests, the removal runs on normal wave completion rather than
in a Python ``finally`` block.

The wave assumes ufw is already installed on stock Ubuntu and Alpine hosts
(it does not install or enable ufw). It runs on ``Ubuntu`` and ``Alpine``
only: the deploy returns before its fact barrier on any other family, and
every request also carries ``when=is_ubuntu_or_alpine`` so a skipped host is
never contacted. Requests elevate with the family's tool via
``privilege_kwargs(host.family)`` -- ``sudo`` on Ubuntu and passwordless
``doas`` on Alpine.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/ufw/ufw_rule.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem, fact
from reemote.utilities import is_ubuntu_or_alpine, privilege_kwargs

from reemote import UfwRules, op, ufw

# The demo rule, spelled as ``ufw.rule`` kwargs so the add, the snapshot
# comparison and the cleanup agree on one identity. ``port`` is a tuple
# (never a list, which ``OperationRequest`` would reject as unhashable).
DEMO_RULE = {
    "port": (80, 443),
    "protocol": "tcp",
    "from_ip": "192.168.0.0/24",
    "comment": "Allow HTTP/HTTPS from internal subnet",
}


def _port_token(port: int | str | tuple) -> str:
    """Render a demo port argument as ufw prints it back in a rule row."""
    if isinstance(port, tuple):
        return ",".join(str(item) for item in port)
    return str(port)


def _addr_token(addr: str | None) -> str:
    """Render a demo address argument as ufw prints it back in a rule row."""
    if addr in (None, "any", "Anywhere", "0.0.0.0/0", "::/0"):
        return "Anywhere"
    return addr


def rule_identity(
    action: str,
    direction: str,
    log: bool,
    to_addr: str,
    port: str,
    protocol: str,
    app: str,
    from_addr: str,
    from_port: str,
    interface: str,
    interface_out: str,
) -> frozenset:
    """The delete-matched identity of a rule, as a hashable frozenset.

    Only the fields ``ufw.rule``'s ``present=False`` matches on participate
    (the comment rides along with the rule but the delete grammar ignores
    it, and ``number``/``v6`` are position/family, not identity). The v6 twin
    ufw stores beside each rule shares the signature, so one key covers both
    families.
    """
    return frozenset(
        (
            ("action", action),
            ("direction", direction),
            ("log", log),
            ("to_addr", to_addr),
            ("port", port),
            ("protocol", protocol),
            ("app", app),
            ("from_addr", from_addr),
            ("from_port", from_port),
            ("interface", interface),
            ("interface_out", interface_out),
        )
    )


def demo_identity(rule: dict) -> frozenset:
    """The identity signature of the demo rule's ``ufw.rule`` kwargs."""
    return rule_identity(
        rule.get("action", "allow").upper(),
        "FWD" if rule.get("route") else rule.get("direction", "in").upper(),
        bool(rule.get("log", False)),
        _addr_token(rule.get("to_ip")),
        _port_token(rule["port"]) if rule.get("port") is not None else "",
        rule.get("protocol") or "",
        rule.get("app") or "",
        _addr_token(rule.get("from_ip")),
        _port_token(rule["from_port"]) if rule.get("from_port") is not None else "",
        rule.get("interface_in") or rule.get("interface") or "",
        rule.get("interface_out") or "",
    )


def captured_identity(rule: dict) -> frozenset:
    """The identity signature of one parsed ``UfwRules`` row."""
    return rule_identity(
        rule["action"],
        rule["direction"],
        bool(rule["log"]),
        rule["to_addr"],
        rule["port"],
        rule["protocol"],
        rule["app"],
        rule["from_addr"],
        rule["from_port"],
        rule["interface"],
        rule["interface_out"],
    )


def delete_kwargs(rule: dict) -> dict:
    """The ``ufw.rule`` kwargs that delete one demo rule by specification.

    Leaves out the comment (ufw's comment-less delete ignores it) and
    ``insert`` (which positions a new rule only). ``present=False`` renders
    the delete form.
    """
    return {
        "port": rule.get("port"),
        "from_port": rule.get("from_port"),
        "protocol": rule.get("protocol"),
        "action": rule.get("action", "allow"),
        "direction": rule.get("direction", "in"),
        "route": rule.get("route", False),
        "from_ip": rule.get("from_ip"),
        "to_ip": rule.get("to_ip"),
        "app": rule.get("app"),
        "interface": rule.get("interface"),
        "interface_in": rule.get("interface_in"),
        "interface_out": rule.get("interface_out"),
        "log": rule.get("log", False),
        "present": False,
    }


def factory() -> Deploy:
    """Build the tuple multiport add/remove deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        """Add the tuple multiport rule and remove it if new to this host."""
        if not is_ubuntu_or_alpine(host):
            return
        rules = yield fact(
            UfwRules,
            name="Read UfwRules before adding the demo rule",
        )
        snapshot = frozenset(captured_identity(rule) for rule in rules)
        yield op(
            ufw.rule,
            name="Allow HTTP/HTTPS from the internal subnet",
            when=is_ubuntu_or_alpine,
            **DEMO_RULE,
            **privilege_kwargs(host.family),
        )
        if demo_identity(DEMO_RULE) not in snapshot:
            yield op(
                ufw.rule,
                name=f"Remove demo rule: {DEMO_RULE['comment']}",
                **delete_kwargs(DEMO_RULE),
                when=is_ubuntu_or_alpine,
                **privilege_kwargs(host.family),
            )

    return deploy


__all__ = ["factory"]

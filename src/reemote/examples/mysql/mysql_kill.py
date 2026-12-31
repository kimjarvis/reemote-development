# Copyright (c) 2026 Kim Jarvis.
# SPDX-License-Identifier: EPL-2.0

"""Example: cancel a running query that this wave started itself.

This local wave drives reemote's wave execution model end to end: the
deploy stages its own MySQL session, reads its connection ID back from a
``MysqlConnections`` fact barrier, cancels that query with ``mysql.kill``
and drops the demo database again.

``mysql.kill`` is a reemote-original operation, the ``server.kill`` shape:
STATELESS, always yields -- a connection ID is a snapshot value, so comparing
it against the ``MysqlConnections`` fact inside the operation would race the
server anyway. ``query_only=True`` renders KILL QUERY (abort the running
statement, keep the connection open); the default renders KILL, closing the
connection. Killing an already-gone ID errors server-side (``Unknown thread
id``), surfaced as ``CommandError`` at apply time.

**The connection is the prerequisite, so the wave creates one.** A hard-coded
``process_id`` can only ever be a placeholder: connection IDs are per-server
and short-lived, and an ID that is not live makes the apply phase fail with
``Unknown thread id``. Instead the body stages its own session and reads its
ID back, in three stages:

1. ``mysql.database`` creates ``reemote_demo`` -- the database the demo
   session opens, and the only column of ``MysqlConnections`` that can
   identify it. The fact deliberately omits the ``INFO`` column (query text can
   carry credentials), so the query being run is not visible to the read; the
   dedicated database is what makes the session findable.
2. ``yield act(Shell, command=SLEEPER, sudo=True)`` -- an action *barrier*
   starts a second ``mysql`` client that runs ``SELECT SLEEP(30)`` and
   detaches. It is an action, not a request, because no operation can leave
   work running: an operation's commands are all applied before its step
   ends. The driver runs the barrier as one elevated shell command, and the
   ``Result`` it hands back carries the launcher's exit status as data -- a
   non-zero exit never raises, so the body checks it.
3. ``yield fact(MysqlConnections)`` -- read in the wave *after* the action, so
   the sleeping session is on the server by then. The body picks the entry
   whose ``database`` is ``reemote_demo`` and builds the final ``mysql.kill``
   request from that host's own ID: a different number on every run, on every
   host, which is exactly what a barrier-reading body is for. The two-phase
   ``run`` driver cannot express this -- its prepare phase would read the
   processlist before the session existed -- and a mid-run branch like this
   one is legal on the wave path precisely because ``run_waves`` pulls each
   body once.

The closing ``mysql.database(present=False)`` drops the demo database, so a
run leaves the server as it found it; the killed session is already gone
(KILL QUERY aborts the statement, and a ``mysql -e`` client exits once its
statement ends). The wave is therefore reversible.

Every operation request is flagged ``sudo=True``, so the ``mysql`` client
rides under root and connects through unix-socket authentication -- no
password travels through operation arguments, plans or logs -- and so does
the staged session, which is why its action is elevated too. ``KILL QUERY``
on another session needs CONNECTION_ADMIN, hence the elevation. Fact reads
ride the login user first and are re-read elevated with ``sudo`` when the
server denies them (the ``FileContents`` fallback precedent), so the login OS
user needs no MySQL account of its own.

Every operation request carries ``when=is_ubuntu_or_redhat``, the declarative
eligibility guard: the predicate reads only **static** inventory data --
``host.family``, set by the ``"family"`` key of the inventory entry -- and is
a stable module-level function, so every pass reaches the same skip decision.
The driver skips a rejected request without materializing it, so on hosts
outside the supported ``Ubuntu`` and ``RedHat`` families (the ``Alpine`` hosts
in particular) neither the commands nor the facts behind them run. Barriers
have no ``when`` parameter, so the deploy returns before its first yield on a
non-target host and is never contacted.

This wave assumes a running MySQL server with an ``mysql`` client already
present on the target hosts (the library's ``mysql`` provisioning wave
installs and removes it) and provisions nothing itself.

Run it with the ``local`` action::

    uv run reemote local inventory.json examples/mysql/mysql_kill.py factory
"""

from collections.abc import Generator
from typing import Any

from reemote.hosts import Host
from reemote.stages import Deploy, StageItem
from reemote.utilities import is_ubuntu_or_redhat

from reemote import MysqlConnections, Shell, act, fact, mysql, op

# The database the staged session opens. MysqlConnections reports no query text,
# so this name -- not the SQL -- is how the body recognises its own connection.
DEMO_DB = "reemote_demo"

# Long enough that the processlist read and the kill both land well before the
# statement finishes on its own, so a run never waits on it and nothing survives
# a failure in between for longer than this.
SLEEP_SECONDS = 30

# ``nohup`` plus redirected streams so the session outlives the channel the
# action closes, and a trailing foreground sleep so the client has connected by
# the time the next wave reads the processlist. Rendered after ``sudo`` and
# backgrounded by the login shell, which is what makes the query concurrent with
# the rest of the deploy.
SLEEPER = (
    f'nohup mysql -D {DEMO_DB} -e "SELECT SLEEP({SLEEP_SECONDS})" '
    ">/dev/null 2>&1 & sleep 2"
)


def factory() -> Deploy:
    """Build the stage-session, kill-query and drop-database deploy.

    Returns:
        A deploy for :func:`~reemote.run_waves`.
    """

    def deploy(host: Host) -> Generator[StageItem, Any]:
        if not is_ubuntu_or_redhat(host):
            return

        yield op(
            mysql.database,
            name="Create the demo database",
            database=DEMO_DB,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

        # Two barriers, two waves: the action lands the session, the fact reads
        # back a processlist that contains it.
        result = yield act(
            Shell, command=SLEEPER, name="Start the demo query", sudo=True
        )
        connections = yield fact(MysqlConnections, name="Read the processlist")
        target = next(
            (c for c in connections if c["database"] == DEMO_DB),
            None,
        )
        if target is None:
            # A non-zero launcher exit is data, never an exception, so say so
            # here instead of killing a connection that was never opened.
            print(
                f"{host.name}: no session on {DEMO_DB} in the processlist "
                f"(launcher exit {result['exit_status']}: "
                f"{result['stderr'].strip()})"
            )
        else:
            print(
                f"{host.name}: connection {target['id']} is "
                f"{target['state']!r} after {target['time']}s"
            )
            yield op(
                mysql.kill,
                name=f"Cancel the query on connection {target['id']}",
                process_id=target["id"],
                query_only=True,
                sudo=True,
                when=is_ubuntu_or_redhat,
            )

        yield op(
            mysql.database,
            name="Drop the demo database",
            database=DEMO_DB,
            present=False,
            sudo=True,
            when=is_ubuntu_or_redhat,
        )

    return deploy


__all__ = ["factory"]

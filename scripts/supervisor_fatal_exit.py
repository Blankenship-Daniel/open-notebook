#!/usr/bin/python3
"""supervisord event listener: stop the container when any program goes FATAL.

Registered in supervisord.conf as

    [eventlistener:fatal_exit]
    command=/usr/bin/python3 /app/scripts/supervisor_fatal_exit.py
    events=PROCESS_STATE_FATAL

supervisord marks a program FATAL after `startretries` failed starts and then
just keeps running, so the container stays "Up" with a dead api/worker/frontend
and `restart: always` never fires. This listener sends SIGTERM to supervisord
(our parent, container PID 1) on the first PROCESS_STATE_FATAL event;
supervisord then stops the remaining programs and exits, the container stops,
and the orchestrator restarts it.

Speaks the standard supervisor event-listener protocol (READY / header line /
payload / RESULT) — see `supervisor.childutils`. It is used when importable,
with a minimal stdlib fallback so the script does not depend on which python
the `supervisor` package is installed into.
"""

import os
import signal
import sys

try:
    from supervisor import childutils  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - fallback protocol implementation
    childutils = None


def _listen_fallback(stdin, stdout):
    """Minimal re-implementation of childutils.listener.wait/ok."""
    while True:
        stdout.write("READY\n")
        stdout.flush()
        line = stdin.readline()
        if not line:
            return None
        headers = dict(x.split(":", 1) for x in line.strip().split())
        payload = stdin.read(int(headers["len"]))
        yield headers, payload
        stdout.write("RESULT 2\nOK")
        stdout.flush()


def _events():
    if childutils is not None:
        while True:
            try:
                headers, payload = childutils.listener.wait(sys.stdin, sys.stdout)
            except (KeyError, ValueError):
                # stdin closed (supervisord going away): stop quietly.
                return
            yield headers, payload
            childutils.listener.ok(sys.stdout)
    else:
        yield from _listen_fallback(sys.stdin, sys.stdout)


def main() -> int:
    for headers, payload in _events():
        if headers.get("eventname") != "PROCESS_STATE_FATAL":
            continue
        fields = dict(x.split(":", 1) for x in payload.split())
        name = fields.get("processname", "?")
        sys.stderr.write(
            f"[fatal_exit] program '{name}' entered FATAL state; "
            "terminating supervisord so the container exits and can be restarted\n"
        )
        sys.stderr.flush()
        os.kill(os.getppid(), signal.SIGTERM)
    return 0


if __name__ == "__main__":
    sys.exit(main())

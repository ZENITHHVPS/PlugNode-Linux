#!/bin/sh
#
# supervise.sh - respawn supervisor for sensord (member 2)
#
# BusyBox init cannot respawn a service the way systemd or inittab "respawn"
# does, so the init script starts this tiny shell loop instead.  It is the
# process-supervision layer of the project:
#
#   * restarts sensord if it crashes or is killed;
#   * backs off exponentially (5s -> 60s) while it keeps crashing, so a
#     hardware fault does not spin the CPU or flood the log;
#   * resets the backoff once sensord stayed up for a minute;
#   * stops for good when /run/plugnode/stop-request exists, which is how
#     /etc/init.d/S51sensord asks for a clean shutdown.
#
DAEMON=${SENSORD_BIN:-/opt/plugnode/sensord.py}
CONF=${SENSORD_CONF:-/etc/plugnode/sensord.conf}
RUN_DIR=/run/plugnode
STOP_FILE="$RUN_DIR/stop-request"
BASE_DELAY=${SENSORD_RESTART_DELAY:-5}
MAX_DELAY=${SENSORD_RESTART_MAX_DELAY:-60}

log() {
    logger -t sensord-sup "$*" 2>/dev/null || echo "sensord-sup: $*" >&2
}

mkdir -p "$RUN_DIR"
delay=$BASE_DELAY
log "supervisor started (pid $$, base delay ${BASE_DELAY}s)"

while :; do
    started=$(cut -d' ' -f1 /proc/uptime 2>/dev/null | cut -d. -f1)
    [ -n "$started" ] || started=0

    "$DAEMON" --config "$CONF"
    rc=$?

    if [ -f "$STOP_FILE" ]; then
        log "stop requested, supervisor exiting (sensord rc=$rc)"
        exit 0
    fi

    now=$(cut -d' ' -f1 /proc/uptime 2>/dev/null | cut -d. -f1)
    [ -n "$now" ] || now=0
    elapsed=$(( now - started ))

    if [ "$elapsed" -ge 60 ]; then
        delay=$BASE_DELAY            # it ran fine for a while: treat as a blip
    else
        delay=$(( delay * 2 ))
        [ "$delay" -gt "$MAX_DELAY" ] && delay=$MAX_DELAY
    fi

    log "sensord exited (rc=$rc) after ${elapsed}s, restarting in ${delay}s"
    sleep "$delay"
done

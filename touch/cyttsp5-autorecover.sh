#!/bin/sh
# AGS-W09: retry the boot when the cyttsp5 touch controller fails to probe.
# Observed failure: /proc/bus/input/devices has no cyttsp5 entry and the
# kernel log ends with 'probe with driver cyttsp5 failed with error -22'.
# A simple re-bind cannot recover that state (the IRQ is lost), so reboot.
STATE_DIR=/var/lib/cyttsp5-autorecover
COUNT_FILE=$STATE_DIR/failures
MAX_RETRIES=3
WAIT_SECS=20

mkdir -p "$STATE_DIR" || exit 0
log() { logger -t cyttsp5-autorecover -- "$*"; }
present() { grep -q '^N: Name="cyttsp5"$' /proc/bus/input/devices 2>/dev/null; }

i=0
while [ "$i" -lt "$WAIT_SECS" ]; do
    if present; then
        # A successful boot clears the consecutive-failure counter.
        if [ "$(cat "$COUNT_FILE" 2>/dev/null || echo 0)" != 0 ]; then
            echo 0 > "$COUNT_FILE"
        fi
        exit 0
    fi
    sleep 1
    i=$((i + 1))
done

count=$(cat "$COUNT_FILE" 2>/dev/null || echo 0)
case "$count" in ''|*[!0-9]*) count=0 ;; esac
if [ "$count" -ge "$MAX_RETRIES" ]; then
    log "cyttsp5 still missing after $count consecutive automatic retries; not rebooting again"
    exit 1
fi
count=$((count + 1))
echo "$count" > "$COUNT_FILE"
sync
log "cyttsp5 input missing after ${WAIT_SECS}s; automatic reboot $count/$MAX_RETRIES"
sleep 3
systemctl --no-block reboot
exit 0

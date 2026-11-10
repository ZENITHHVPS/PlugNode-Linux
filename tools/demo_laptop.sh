#!/bin/sh
#
# demo_laptop.sh - run the complete member 2 module on a laptop, no Pi needed
#
# Uses the mock GPIO backend and state_dir/mock.json, so the whole pipeline
# (registry -> workers -> events -> UNIX socket -> consumer -> status file)
# runs exactly as it does on the target.  Useful for:
#
#   * developing before the image boots;
#   * recording the demo video;
#   * showing the class that the service really does handle events, failures
#     and status, independently of the hardware.
#
#   ./tools/demo_laptop.sh            ~15 s run, prints a summary
#
set -e

ROOT=$(cd "$(dirname "$0")/.." && pwd)
OPTDIR="$ROOT/board/plugnode/rootfs-overlay/opt/plugnode"
STATE=${STATE_DIR:-/tmp/plugnode-demo}

rm -rf "$STATE"
mkdir -p "$STATE"

# -- a registry that uses the mock backend -----------------------------
cat > "$STATE/sensors.json" <<'JSON'
{
  "schema": "plugnode.registry.v1",
  "device_id": "plugnode-demo",
  "sensors": [
    {"id": "dht11-1", "type": "dht11", "gpio": 4, "backend": "mock",
     "poll_interval_s": 2.0,
     "options": {"mock": {"temperature_c": 27.4, "humidity_pct": 61.0}}},
    {"id": "pir-1", "type": "pir", "gpio": 17, "backend": "mock",
     "poll_interval_s": 0.2,
     "options": {"warmup_s": 0, "hold_s": 2.0}}
  ]
}
JSON

cat > "$STATE/sensord.conf" <<EOF
[sensord]
device_id = plugnode-demo
registry = $STATE/sensors.json
state_dir = $STATE
log_level = info
log_file = $STATE/sensord.log
status_interval_s = 1
heartbeat_s = 0
sensor_stagger_ms = 0

[sink]
kind = socket
also = file
socket_path = %(state_dir)s/events.sock
file_path = $STATE/events.jsonl
EOF

export PLUGNODE_CONF="$STATE/sensord.conf"

echo "== 1. configuration check =========================================="
"$OPTDIR/sensord.py" --check

echo
echo "== 2. sensorctl validate / supported ==============================="
"$OPTDIR/sensorctl.py" validate
echo
"$OPTDIR/sensorctl.py" supported | head -6

echo
echo "== 3. starting sensord (mock sensors) =============================="
"$OPTDIR/sensord.py" --foreground > "$STATE/console.log" 2>&1 &
SENSORD_PID=$!
sleep 1.5

python3 "$ROOT/tools/consume_events.py" --socket "$STATE/events.sock" \
    --raw > "$STATE/consumed.jsonl" 2> "$STATE/consumer.err" &
CONSUMER_PID=$!

echo "   sensord pid $SENSORD_PID, consumer pid $CONSUMER_PID"

echo
echo "== 4. driving the mock hardware ===================================="
echo "   t=3s   PIR line -> 1 (movement), temperature -> 30.5 C"
printf '{"pir-1": {"value": 1}, "dht11-1": {"temperature_c": 30.5, "humidity_pct": 58.0}}\n' > "$STATE/mock.json"
sleep 5
echo "   t=8s   PIR line -> 0 (movement stops, hold timer starts)"
printf '{"pir-1": {"value": 0}, "dht11-1": {"temperature_c": 30.5, "humidity_pct": 58.0}}\n' > "$STATE/mock.json"
sleep 5

echo
echo "== 5. live status (what the dashboard reads) ======================="
"$OPTDIR/sensorctl.py" status

echo
echo "== 6. one-off read through the driver =============================="
"$OPTDIR/sensorctl.py" read dht11-1

echo
echo "== 7. shutting down ================================================"
kill -TERM "$SENSORD_PID" 2>/dev/null || true
sleep 1.5
kill -TERM "$CONSUMER_PID" 2>/dev/null || true
wait "$SENSORD_PID" 2>/dev/null || true

echo
echo "== 8. what the consumer received ==================================="
python3 - "$STATE/consumed.jsonl" <<'PY'
import collections, json, sys
counts = collections.Counter()
rows = []
for line in open(sys.argv[1]):
    line = line.strip()
    if not line:
        continue
    event = json.loads(line)
    key = (event.get("sensor_id", "service"),
           event.get("metric", event.get("event")))
    counts[key] += 1
    rows.append(event)
print("events received: %d" % len(rows))
for key, count in sorted(counts.items()):
    print("  %-12s %-12s %d" % (key[0], key[1], count))
print("\nfirst three raw events:")
for event in rows[:3]:
    print("  " + json.dumps(event, sort_keys=True))
if rows:
    last = rows[-1]
    print("\nlast event: %s %s=%s"
          % (last.get("ts"), last.get("metric", last.get("event")),
             last.get("value", last.get("state"))))
PY

echo
echo "state directory: $STATE"
echo "  events.jsonl   - file sink output"
echo "  consumed.jsonl - what a consumer received over the socket"
echo "  status.json    - status snapshot"
echo "  sensord.log    - service log"

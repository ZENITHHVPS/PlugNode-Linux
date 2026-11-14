#!/bin/sh
echo "=== Member 2: Sensor Daemon & Fault Recovery Test ==="

echo "[Test 1] Checking if S90sensordaemon is running..."
/etc/init.d/S90sensordaemon status

echo "[Test 2] Verifying JSON payloads are being generated..."
tail -n 5 /var/log/sensor_manager.log

echo "[Test 3] Fault Injection: Killing sensor_manager.py with SIGKILL (-9)..."
PID=$(pgrep -f sensor_manager.py)
echo "Current Python PID: $PID"
kill -9 $PID
echo "Waiting 4 seconds for watchdog auto-recovery..."
sleep 4

NEW_PID=$(pgrep -f sensor_manager.py)
echo "New Python PID after recovery: $NEW_PID"
if [ -n "$NEW_PID" ] && [ "$PID" != "$NEW_PID" ]; then
    echo "[PASS] Service automatically recovered from crash!"
else
    echo "[FAIL] Service did not restart."
fi
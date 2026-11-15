#!/bin/sh
DB=/data/queue.db
count() { sqlite3 "$DB" "select count(*) from readings;"; }
MQ=$(ls /etc/init.d | grep -i mosquitto | head -n 1)
echo "[1] queue before outage: $(count)"
echo "[2] stopping broker ($MQ) to simulate outage"; /etc/init.d/$MQ stop
sleep 20
echo "[3] queue during outage: $(count)   (should be higher)"
echo "[4] restoring broker"; /etc/init.d/$MQ start
sleep 20
echo "[5] queue after recovery: $(count)  (should fall toward 0)"
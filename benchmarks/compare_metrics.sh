#!/bin/sh
#
# Member 4: System Resource Benchmarks
# Demonstrates custom Buildroot OS efficiency vs standard OS.
#

echo "=========================================="
echo "    PLUGNODE LINUX SYSTEM BENCHMARKS      "
echo "=========================================="
echo ""

echo "[1] Memory Footprint (RAM Usage):"
free -h
echo ""

echo "[2] Filesystem Disk Utilization:"
df -h
echo ""

echo "[3] Active System Daemons & PIDs:"
ps aux | grep -E "python|mosquitto|init"
echo ""

echo "[4] Kernel Uptime & Load Average:"
uptime
echo ""
echo "=== Benchmarking Complete ==="
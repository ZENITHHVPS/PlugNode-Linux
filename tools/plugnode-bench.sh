#!/bin/sh
# =====================================================================
# plugnode-bench.sh - Module 9 measurements, run ON THE PI.
# Works on BOTH PlugNode (BusyBox) and Raspberry Pi OS Lite (systemd),
# so both systems are measured the same way.
#
# Usage on the Pi:   sh plugnode-bench.sh [label]
#   e.g.             sh plugnode-bench.sh plugnode-run1
# It waits until the Pi has been up 2 minutes (idle settling), then
# prints a report and saves it plus one CSV line in /tmp.
# =====================================================================
LABEL="${1:-run}"
SETTLE=120

up() { cut -d' ' -f1 /proc/uptime | cut -d. -f1; }
u=$(up)
if [ "$u" -lt "$SETTLE" ]; then
  echo "Pi has been up ${u}s; waiting $((SETTLE - u))s so it is idle before measuring..."
  sleep $((SETTLE - u))
fi

HOST=$(hostname)
OS=$(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-unknown}")
KERNEL=$(uname -r)

# ---- Boot time (kernel start -> end of startup), in seconds --------
if command -v systemd-analyze >/dev/null 2>&1; then
  INIT=systemd
  # "Startup finished in 2.1s (kernel) + 9.8s (userspace) = 11.9s"
  BOOT=$(systemd-analyze 2>/dev/null | head -1 | sed -n 's/.*= *\([0-9.]*\)\(min\)\{0,1\} *\([0-9.]*\)s.*/\1 \2 \3/p' |
         awk '{ if ($2=="min") print $1*60+$3; else print $1 }')
  BOOT_SRC="systemd-analyze (kernel + userspace)"
else
  INIT=busybox
  BOOT=$(cat /tmp/boot-seconds.txt 2>/dev/null)
  BOOT_SRC="/tmp/boot-seconds.txt from S99bootdone"
fi
[ -n "$BOOT" ] || BOOT="n/a"

# ---- Memory (same formula on both: MemTotal - MemAvailable) -------
mem() { awk -v k="$1:" '$1==k {print int($2/1024)}' /proc/meminfo; }
MEM_TOTAL=$(mem MemTotal); MEM_AVAIL=$(mem MemAvailable); MEM_USED=$((MEM_TOTAL - MEM_AVAIL))

# ---- Processes (read /proc directly, so ps differences don't matter)
PROCS=0; KTHREADS=0
for d in /proc/[0-9]*; do
  [ -r "$d/cmdline" ] || continue
  PROCS=$((PROCS + 1))
  c=$(tr '\0' ' ' < "$d/cmdline" 2>/dev/null)
  [ -n "$c" ] || KTHREADS=$((KTHREADS + 1))   # kernel threads have an empty cmdline
done
USERPROCS=$((PROCS - KTHREADS))

# ---- Services ------------------------------------------------------
if [ "$INIT" = systemd ]; then
  SVC_LIST=$(systemctl list-units --type=service --state=running --no-legend --plain 2>/dev/null | awk '{print $1}')
else
  SVC_LIST=$(ls /etc/init.d/ 2>/dev/null | grep '^S[0-9]')
fi
SVCS=$(echo "$SVC_LIST" | grep -c .)

# ---- Disk, kernel modules, listening ports -------------------------
DISK_USED=$(df -k / | awk 'NR==2 {print int($3/1024)}')
DISK_SIZE=$(df -k / | awk 'NR==2 {print int($2/1024)}')
MODS=$(grep -c . /proc/modules 2>/dev/null); MODS=${MODS:-0}
if command -v ss >/dev/null 2>&1; then PORTS=$(ss -Htuln 2>/dev/null | grep -c .)
else PORTS=$(netstat -tuln 2>/dev/null | grep -c LISTEN); fi
if command -v dpkg-query >/dev/null 2>&1; then PKGS=$(dpkg-query -f '.\n' -W 2>/dev/null | grep -c .); else PKGS="n/a (no package manager)"; fi
LOAD=$(cut -d' ' -f1-3 /proc/loadavg)

# ---- Is the gateway job running? (fair comparison) -----------------
running() { for p in /proc/[0-9]*; do tr '\0' ' ' < "$p/cmdline" 2>/dev/null; echo; done | grep -c "$1"; }
JOB="mosquitto:$(running '[m]osquitto') lighttpd:$(running '[l]ighttpd') python3:$(running '[p]ython3') avahi:$(running '[a]vahi-daemon')"

OUT=/tmp/bench-$HOST-$LABEL.txt
{
  echo "=== PlugNode Module 9 benchmark: $LABEL ==="
  echo "Date           : $(date '+%Y-%m-%d %H:%M:%S')"
  echo "Host / OS      : $HOST / $OS"
  echo "Kernel / init  : $KERNEL / $INIT"
  echo "Uptime         : $(up) s"
  echo "Boot time      : $BOOT s   [$BOOT_SRC]"
  echo "RAM used       : $MEM_USED MB of $MEM_TOTAL MB   (MemTotal - MemAvailable)"
  echo "Processes      : $PROCS total = $USERPROCS userspace + $KTHREADS kernel threads"
  echo "Services       : $SVCS"
  echo "Disk used (/)  : $DISK_USED MB of $DISK_SIZE MB"
  echo "Kernel modules : $MODS loaded"
  echo "Listening ports: $PORTS"
  echo "Packages       : $PKGS"
  echo "Load average   : $LOAD"
  echo "Gateway job    : $JOB   (number of matching processes)"
  echo "--- services ---"; echo "$SVC_LIST"
} | tee "$OUT"

CSV=/tmp/bench.csv
[ -f "$CSV" ] || echo "date,label,host,init,boot_s,ram_used_mb,ram_total_mb,procs_total,procs_user,kthreads,services,disk_used_mb,modules,ports" > "$CSV"
echo "$(date '+%Y-%m-%d %H:%M'),$LABEL,$HOST,$INIT,$BOOT,$MEM_USED,$MEM_TOTAL,$PROCS,$USERPROCS,$KTHREADS,$SVCS,$DISK_USED,$MODS,$PORTS" >> "$CSV"
echo
echo "Saved: $OUT  and one line added to $CSV"

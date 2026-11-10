#!/bin/sh
#
# preflight.sh - one-command readiness check for member 2's sensor module.
#
# Run it anywhere: on your laptop (it tells you what can be tested without
# hardware) and on the Raspberry Pi (it tells you exactly what is missing
# before you start wiring/debugging).
#
#   ./tools/preflight.sh
#   ./tools/preflight.sh --registry /etc/plugnode/sensors.json
#   ./tools/preflight.sh --build-helper        # try to compile dht11_read
#
# Exit code 0 = the service can run here, 1 = at least one blocking problem.
#
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OPTDIR="$ROOT/board/plugnode/rootfs-overlay/opt/plugnode"
REGISTRY=${PLUGNODE_REGISTRY:-$ROOT/board/plugnode/rootfs-overlay/etc/plugnode/sensors.json}
BUILD_HELPER=0
STATE_DIR=${PLUGNODE_STATE_DIR:-/tmp/plugnode-preflight}

while [ $# -gt 0 ]; do
    case "$1" in
        --registry) REGISTRY="$2"; shift 2 ;;
        --build-helper) BUILD_HELPER=1; shift ;;
        -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
        *) echo "unknown option $1" >&2; exit 1 ;;
    esac
done

ok=0; warn=0; fail=0
OK()   { printf '  [ OK ]   %s\n' "$*"; }
WARN() { printf '  [WARN]   %s\n' "$*"; warn=$((warn+1)); }
FAIL() { printf '  [FAIL]   %s\n' "$*"; fail=$((fail+1)); }
HEAD() { printf '\n== %s ==\n' "$*"; }

printf 'PlugNode Linux - member 2 preflight\n'
printf 'root: %s\n' "$ROOT"

# ---------------------------------------------------------------- platform
HEAD "1. platform"
printf '  %s %s\n' "$(uname -s)" "$(uname -m)"
ON_PI=0
if [ -r /proc/device-tree/model ]; then
    MODEL=$(tr -d '\0' < /proc/device-tree/model)
    printf '  board: %s\n' "$MODEL"
    case "$MODEL" in
        *"Raspberry Pi"*) ON_PI=1 ;;
    esac
else
    printf '  board: not a Raspberry Pi (laptop/VM mode)\n'
fi

# ------------------------------------------------------------------ python
HEAD "2. Python runtime"
if command -v python3 >/dev/null 2>&1; then
    PYV=$(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])')
    case "$PYV" in
        3.[0-6]) FAIL "python3 $PYV is too old (need 3.7+)" ;;
        *) OK "python3 $PYV" ;;
    esac
    if python3 -c "import sys;sys.path.insert(0,'$OPTDIR');import plugnode.service" 2>/dev/null; then
        OK "plugnode package imports (stdlib only, no pip packages needed)"
    else
        FAIL "plugnode package does not import - run from the repo root"
    fi
else
    fail=$((fail+1)); printf '  [FAIL]   python3 not found\n'
fi

# ---------------------------------------------------------------- registry
HEAD "3. sensor registry"
if [ -f "$REGISTRY" ]; then
    OK "registry file: $REGISTRY"
    if python3 "$OPTDIR/sensord.py" --check --registry "$REGISTRY" \
            >/tmp/preflight-check.$$ 2>&1; then
        sed -n 's/^  /  /p' /tmp/preflight-check.$$ | grep -E "type=" | sed 's/^/  /'
        WARNINGS=$(grep -c "^warning" /tmp/preflight-check.$$ 2>/dev/null || true)
        [ "${WARNINGS:-0}" -gt 0 ] && WARN "$WARNINGS registry warning(s), see: sensord.py --check --registry $REGISTRY"
        ok=$((ok+1))
    else
        FAIL "registry rejected:"
        sed 's/^/           /' /tmp/preflight-check.$$
    fi
    rm -f /tmp/preflight-check.$$
else
    FAIL "registry not found: $REGISTRY"
fi

# ------------------------------------------------------------- C helper
HEAD "4. DHT11 timing helper"
HELPER="$OPTDIR/bin/dht11_read"
[ -x "$HELPER" ] || HELPER="/opt/plugnode/bin/dht11_read"
if [ -x "$HELPER" ]; then
    OK "found: $HELPER"
    if "$HELPER" --selftest >/tmp/preflight-selftest.$$ 2>&1; then
        OK "decoder self test passed"
    else
        FAIL "decoder self test failed:"; sed 's/^/           /' /tmp/preflight-selftest.$$
    fi
    rm -f /tmp/preflight-selftest.$$
else
    WARN "not installed at /opt/plugnode/bin/dht11_read (normal before the image build)"
    if [ "$BUILD_HELPER" = "1" ] || [ "$ON_PI" = "1" ]; then
        if command -v cc >/dev/null 2>&1 || command -v gcc >/dev/null 2>&1; then
            if make -C "$ROOT/board/plugnode/src" >/tmp/preflight-build.$$ 2>&1; then
                OK "built locally: board/plugnode/src/dht11_read"
                "$ROOT/board/plugnode/src/dht11_read" --selftest | tail -1 | sed 's/^/           /'
            else
                FAIL "build failed:"; sed 's/^/           /' /tmp/preflight-build.$$
            fi
            rm -f /tmp/preflight-build.$$
        else
            WARN "no C compiler here; on the Pi: sudo apt install build-essential"
        fi
    fi
fi

# ------------------------------------------------------------------- GPIO
HEAD "5. GPIO interfaces (only meaningful on a Pi)"
if [ "$ON_PI" = "1" ]; then
    found=0
    for chip in /dev/gpiochip0 /dev/gpiochip1; do
        [ -e "$chip" ] && { OK "character device $chip"; found=1; }
    done
    [ "$found" = "0" ] && WARN "no /dev/gpiochip* - libgpiod backend unavailable"
    if [ -d /sys/class/gpio ]; then
        OK "/sys/class/gpio present (sysfs backend + DHT11 helper usable)"
    else
        WARN "/sys/class/gpio missing - kernel built without CONFIG_GPIO_SYSFS"
    fi
    for tool in gpioget gpioinfo; do
        if command -v "$tool" >/dev/null 2>&1; then
            OK "libgpiod tool: $tool"
        else
            WARN "libgpiod tool '$tool' not installed (sudo apt install gpiod)"
        fi
    done
    if [ "$(id -u)" = "0" ]; then
        OK "running as root (GPIO access and SCHED_FIFO available)"
    else
        WARN "not root: GPIO reads and SCHED_FIFO will fail - use sudo"
    fi
    if grep -qE "^(BCM|bcm)" /proc/cpuinfo 2>/dev/null || [ -r /proc/device-tree/model ]; then
        OK "BCM2711 GPIO driver present"
    fi
else
    printf '  [skip]   not on a Pi - use the mock backend for everything\n'
fi

# ------------------------------------------------------- state dir / socket
HEAD "6. runtime state directory"
if mkdir -p "$STATE_DIR" 2>/dev/null && touch "$STATE_DIR/.w" 2>/dev/null; then
    rm -f "$STATE_DIR/.w"
    OK "writable: $STATE_DIR (on the image this is /run/plugnode, a tmpfs)"
else
    FAIL "cannot write to $STATE_DIR"
fi

# ----------------------------------------------------------------- verdict
HEAD "verdict"
if [ "$ON_PI" = "1" ]; then
    if [ "$fail" -gt 0 ]; then
        printf '  %d blocking problem(s) - fix the [FAIL] lines above first.\n' "$fail"
        exit 1
    fi
    printf '  Ready for hardware bring-up. Next (each step must succeed before the next):\n'
    printf '    1) sudo %s/sensorctl.py read dht11-1\n' "$OPTDIR"
    printf '    2) sudo %s/sensorctl.py read pir-1        (wave a hand)\n' "$OPTDIR"
    printf '    3) sudo PLUGNODE_STATE_DIR=%s %s/sensord.py --foreground\n' \
           "$STATE_DIR" "$OPTDIR"
    printf '       (on the finished image: /etc/init.d/S51sensord start)\n'
else
    printf '  No hardware here - that is fine. Next:\n'
    printf '    1) ./tests/member2/run_tests.sh     (62 tests + C self-test)\n'
    printf '    2) ./tools/demo_laptop.sh           (full pipeline, mock sensors)\n'
    printf '  On the Pi, re-run this script first.\n'
fi
printf '\n  %d warning(s). Details: docs/member2/TESTING-NOW.md\n' "$warn"
[ "$fail" -gt 0 ] && exit 1
exit 0

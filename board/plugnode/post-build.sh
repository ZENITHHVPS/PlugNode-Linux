#!/bin/sh
#
# post-build.sh - Buildroot post-build hook for PlugNode Linux (member 2)
#
# Registers with the defconfig line
#
#   BR2_ROOTFS_POST_BUILD_SCRIPT="$(BR2_EXTERNAL_...)/board/plugnode/post-build.sh"
#
# (or, if build.sh assembles the overlay by hand, call it from build.sh after
#  the Buildroot build with TARGET_DIR and HOST_DIR exported).
#
# What it does:
#   1. cross-compiles the DHT11 timing helper and installs it into the target
#      root filesystem as /opt/plugnode/bin/dht11_read;
#   2. pre-compiles the Python sources so a broken overlay fails the build
#      instead of the boot;
#   3. sets the executable bits the overlay files need.
#
set -e

TARGET_DIR="${TARGET_DIR:-$1}"
BOARD_DIR="$(cd "$(dirname "$0")" && pwd)"

if [ -z "$TARGET_DIR" ] || [ ! -d "$TARGET_DIR" ]; then
    echo "post-build.sh: TARGET_DIR is not a directory ($TARGET_DIR)" >&2
    exit 1
fi

# ---- 1. locate the Buildroot cross compiler --------------------------
if [ -z "$CROSS_CC" ]; then
    if [ -n "$HOST_DIR" ]; then
        CROSS_CC=$(ls "$HOST_DIR"/bin/*-buildroot-linux-*-gcc 2>/dev/null | head -n1)
    fi
fi
if [ -z "$CROSS_CC" ]; then
    CROSS_CC=$(ls "$TARGET_DIR"/../host/bin/*-buildroot-linux-*-gcc 2>/dev/null | head -n1)
fi

mkdir -p "$TARGET_DIR/opt/plugnode/bin"
if [ -n "$CROSS_CC" ] && [ -x "$CROSS_CC" ]; then
    echo "post-build.sh: building dht11_read with $CROSS_CC"
    "$CROSS_CC" -O2 -Wall -Wextra -o \
        "$TARGET_DIR/opt/plugnode/bin/dht11_read" \
        "$BOARD_DIR/src/dht11_read.c"
    if command -v "${CROSS_CC%gcc}strip" >/dev/null 2>&1; then
        "${CROSS_CC%gcc}strip" "$TARGET_DIR/opt/plugnode/bin/dht11_read" || true
    fi
else
    echo "post-build.sh: WARNING: cross compiler not found, dht11_read not" >&2
    echo "               installed. The DHT11 then needs backend 'iio' or 'mock'." >&2
fi

# ---- 2. byte-compile the service (fails the build, not the boot) -----
PYTHON="$TARGET_DIR/usr/bin/python3"
if [ -x "$PYTHON" ]; then
    "$PYTHON" -m compileall -q "$TARGET_DIR/opt/plugnode" >/dev/null || {
        echo "post-build.sh: Python sources do not compile" >&2
        exit 1
    }
else
    echo "post-build.sh: WARNING: no python3 in target, sensord cannot run" >&2
fi

# ---- 3. permissions --------------------------------------------------
chmod -R go-w "$TARGET_DIR/etc/plugnode" 2>/dev/null || true
chmod 0755 "$TARGET_DIR/opt/plugnode/sensord.py" \
           "$TARGET_DIR/opt/plugnode/sensorctl.py" \
           "$TARGET_DIR/opt/plugnode/supervise.sh" \
           "$TARGET_DIR/etc/init.d/S51sensord" 2>/dev/null || true
[ -f "$TARGET_DIR/opt/plugnode/bin/dht11_read" ] && \
    chmod 0755 "$TARGET_DIR/opt/plugnode/bin/dht11_read"

# ---- 4. optional device-tree overlay for the IIO DHT11 backend ------
DTC="${HOST_DIR:-}/bin/dtc"
if [ -f "$BOARD_DIR/overlays/plugnode-dht11.dts" ] && [ -x "$DTC" ]; then
    echo "post-build.sh: compiling plugnode-dht11.dtbo"
    "$DTC" -@ -I dts -O dtb -o /tmp/plugnode-dht11.dtbo \
        "$BOARD_DIR/overlays/plugnode-dht11.dts" || {
        echo "post-build.sh: WARNING: overlay did not compile" >&2
    }
    for dir in "$TARGET_DIR/boot/overlays" \
               "${BINARIES_DIR:-}/rpi-firmware/overlays"; do
        if [ -d "$dir" ] && [ -f /tmp/plugnode-dht11.dtbo ]; then
            install -m 0644 /tmp/plugnode-dht11.dtbo "$dir/"
        fi
    done
    rm -f /tmp/plugnode-dht11.dtbo
fi

echo "post-build.sh: PlugNode member 2 module installed"

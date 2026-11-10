#!/bin/sh
#
# install-into-repo.sh - copy the member 2 module into an existing clone.
#
# Run it from the *extracted download* (member2-plugnode/), not from your
# repository:
#
#     cd ~/Downloads/member2-plugnode
#     ./tools/install-into-repo.sh ~/sonali/projects/OS_PlugNode-Linux
#
# It only ADDS files. It never overwrites member 1's config.txt, cmdline.txt,
# defconfig, build.sh or README.md - the only paths that can collide are
# inside docs/ and the rootfs overlay, and there it adds new files/dirs.
#
set -e

SRC=$(cd "$(dirname "$0")/.." && pwd)
DEST=${1:-}

if [ -z "$DEST" ]; then
    echo "usage: $0 /path/to/PlugNode-Linux" >&2
    exit 2
fi
if [ ! -d "$DEST" ]; then
    echo "[FAIL] $DEST is not a directory" >&2
    exit 2
fi
DEST=$(cd "$DEST" && pwd)

echo "source     : $SRC"
echo "destination: $DEST"
echo

# ---- sanity checks ---------------------------------------------------
if [ -d "$DEST/board/plugnode" ]; then
    echo "[ OK ] member 1's board/plugnode/ found"
else
    echo "[WARN] $DEST/board/plugnode/ not found - is this the PlugNode repo?"
    echo "       copying anyway (the paths will be created)"
fi
[ -d "$DEST/.git" ] && echo "[ OK ] git repository" || \
    echo "[WARN] no .git here - copy the files, then git init/checkout as usual"

for f in board/plugnode/config.txt board/plugnode/cmdline.txt build.sh; do
    [ -e "$DEST/$f" ] && echo "[ OK ] will not touch $f"
done
echo

# ---- copy ------------------------------------------------------------
for part in board docs tests tools; do
    if [ -d "$SRC/$part" ]; then
        mkdir -p "$DEST/$part"
        cp -a "$SRC/$part/." "$DEST/$part/"
        echo "copied $part/"
    fi
done
[ -f "$SRC/00-README-MEMBER2.md" ] && \
    cp -a "$SRC/00-README-MEMBER2.md" "$DEST/" && \
    echo "copied 00-README-MEMBER2.md"

# ---- executable bits (some unzip GUIs drop them) ----------------------
cd "$DEST"
chmod +x board/plugnode/post-build.sh 2>/dev/null || true
chmod +x board/plugnode/rootfs-overlay/opt/plugnode/sensord.py \
         board/plugnode/rootfs-overlay/opt/plugnode/sensorctl.py \
         board/plugnode/rootfs-overlay/opt/plugnode/supervise.sh 2>/dev/null || true
chmod +x board/plugnode/rootfs-overlay/etc/init.d/S51sensord 2>/dev/null || true
chmod +x tests/member2/run_tests.sh tests/member2/fixtures/fake_dht11_helper 2>/dev/null || true
chmod +x tools/*.sh tools/*.py 2>/dev/null || true
chmod -x docs/member2/*.md docs/member2/*.svg 2>/dev/null || true
echo "executable bits set"
echo

# ---- verify ----------------------------------------------------------
echo "== verification ===================================================="
if ./tools/preflight.sh > /tmp/install-preflight.$$ 2>&1; then
    tail -12 /tmp/install-preflight.$$ | sed 's/^/    /'
else
    echo "    preflight reported a problem:"; sed 's/^/    /' /tmp/install-preflight.$$
fi
rm -f /tmp/install-preflight.$$

echo
echo "== files added (git view) =========================================="
if [ -d "$DEST/.git" ]; then
    git -C "$DEST" status --short | head -40
    echo
    echo "next:"
    echo "  git -C $DEST checkout -b member2     # or: git checkout member2"
    echo "  git -C $DEST add board docs tests tools 00-README-MEMBER2.md"
    echo "  git -C $DEST commit -m 'member2: sensor management service (DHT11 + PIR)'"
    echo "  git -C $DEST push -u origin member2"
else
    ls -d "$DEST"/board/plugnode/rootfs-overlay/opt/plugnode/plugnode \
          "$DEST"/docs/member2 "$DEST"/tests/member2 "$DEST"/tools
fi
echo
echo "test it now:"
echo "  cd $DEST && ./tests/member2/run_tests.sh && ./tools/demo_laptop.sh"

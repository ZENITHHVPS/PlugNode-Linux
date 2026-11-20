#!/bin/bash
# setup.sh - copies THIS REPO's PlugNode config into Buildroot and loads it.
#   Repo layout:      board/  (cmdline.txt, config.txt, *.fragment, rootfs-overlay/), configs/
#   Buildroot layout: board/plugnode/...
# Usage (from the repo folder):   ./setup.sh ~/plugnode/buildroot
# Your real Wi-Fi file lives only inside Buildroot and is never overwritten.
set -e
BR="${1:-$HOME/plugnode/buildroot}"
HERE="$(cd "$(dirname "$0")" && pwd)"
[ -f "$BR/Makefile" ] || { echo "Buildroot not found at $BR"; exit 1; }
[ -f "$HERE/configs/plugnode_rpi4_defconfig" ] || { echo "configs/plugnode_rpi4_defconfig not found next to setup.sh"; exit 1; }
command -v rsync >/dev/null || { echo "Install rsync first: sudo apt install -y rsync"; exit 1; }
DST="$BR/board/plugnode"
mkdir -p "$DST"
rsync -a --delete --exclude 'rootfs-overlay/etc/wpa_supplicant.conf' "$HERE/board/" "$DST/"
cp "$HERE/configs/plugnode_rpi4_defconfig" "$BR/configs/"
W="$DST/rootfs-overlay/etc/wpa_supplicant.conf"
if [ ! -f "$W" ]; then
  mkdir -p "$(dirname "$W")"; cp "$DST/wpa_supplicant.conf.example" "$W"
  echo ">>> Created $W - edit it with your hotspot name and password, then run setup.sh again."; exit 0
fi
if sed 's/#.*//' "$W" | grep -qE 'YOUR_|WIFI_NAME|Placeholder'; then
  echo ">>> $W still has placeholder Wi-Fi details. Edit it first."; exit 1
fi
chmod +x "$DST"/rootfs-overlay/etc/init.d/* "$DST"/rootfs-overlay/usr/bin/* 2>/dev/null || true
crlf=$(grep -rlI $'\r' "$DST" 2>/dev/null || true)
if [ -n "$crlf" ]; then
  echo "WARNING: these files have Windows (CRLF) line endings and may break on the Pi:"
  echo "$crlf" | sed 's/^/   /'
  echo "Fix with: sed -i 's/\r\$//' <file>   (in the repo, then commit)"
fi
cd "$BR"
make plugnode_rpi4_defconfig
echo; echo "Checking nothing was silently dropped:"
grep -E '^BR2_[A-Z0-9_]+=' configs/plugnode_rpi4_defconfig | while IFS= read -r l; do
  grep -qxF "$l" .config || echo "  DROPPED: $l"
done
echo "Done. If no DROPPED lines above:  cd $BR && make 2>&1 | tee build.log"

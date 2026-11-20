#!/bin/bash
# =====================================================================
# plugnode-verify.sh - checks every Module 4 file AND what is inside
# the built image, then tells you exactly what to fix / rebuild.
# Usage:  bash plugnode-verify.sh ~/plugnode/buildroot
# Changes nothing. Safe to run as often as you like.
# =====================================================================
BR="${1:-$HOME/plugnode/buildroot}"
B="$BR/board/plugnode"; O="$B/rootfs-overlay"; T="$BR/output/target"; I="$BR/output/images"
pass=0; fail=0; warn=0; fixes=()
ok()   { echo "  OK    $*"; pass=$((pass+1)); }
bad()  { echo "  FAIL  $*"; fail=$((fail+1)); }
wrn()  { echo "  WARN  $*"; warn=$((warn+1)); }
fix()  { for f in "${fixes[@]}"; do [ "$f" = "$1" ] && return; done; fixes+=("$1"); }
rel()  { echo "${1#$BR/}"; }

# file must exist, use Linux line endings, and contain each given text
need() {
  local f="$1"; shift
  [ -f "$f" ] || { bad "$(rel "$f") is MISSING"; return 1; }
  if grep -q $'\r' "$f"; then
    bad "$(rel "$f") has Windows line endings (breaks it on the Pi)"
    fix "sed -i 's/\r\$//' $f"
  fi
  local s; for s in "$@"; do
    grep -qF -- "$s" "$f" && ok "$(rel "$f"): $s" || bad "$(rel "$f"): missing  $s"
  done
}
execok() { [ -x "$1" ] && ok "$(rel "$1") is executable" || { bad "$(rel "$1") is not executable"; fix "chmod +x $1"; }; }

[ -f "$BR/Makefile" ] || { echo "Buildroot not found at $BR. Run: bash plugnode-verify.sh ~/plugnode/buildroot"; exit 1; }
echo "Checking $BR"

# ---------------------------------------------------------------------
echo; echo "[1] Board files you created in Module 4 (board/plugnode/)"
need "$B/cmdline.txt" "root=/dev/sda2" "rootwait" "console=tty1"
[ -f "$B/cmdline.txt" ] && { [ "$(grep -c . "$B/cmdline.txt")" -eq 1 ] && ok "cmdline.txt is one line" || bad "cmdline.txt must be ONE line"; }
grep -q "mmcblk0" "$B/cmdline.txt" 2>/dev/null && bad "cmdline.txt still says mmcblk0 (SD card)"
if grep -qw ro "$B/cmdline.txt" 2>/dev/null && grep -q '^BR2_TARGET_GENERIC_REMOUNT_ROOTFS_RW=y' "$BR/.config" 2>/dev/null; then
  wrn "cmdline.txt has 'ro' but the defconfig still remounts / read-write at boot: root will NOT stay read-only (see Member 3)"
fi
need "$B/config.txt" "arm_64bit=1" "kernel=Image" "dtoverlay=miniuart-bt" "hdmi_force_hotplug=1"
need "$B/linux-plugnode.fragment" "CONFIG_USB_STORAGE=y" "CONFIG_USB_XHCI_PCI=y" "CONFIG_EXT4_FS=y" \
     "CONFIG_VFAT_FS=y" "CONFIG_BRCMFMAC=m" "CONFIG_GPIO_CDEV=y" "CONFIG_DHT11=m" "CONFIG_PRINTK_TIME=y"
need "$B/busybox.fragment" "CONFIG_FEATURE_DATE_NANO=y"

# ---------------------------------------------------------------------
echo; echo "[2] Overlay files (copied onto the Pi's root filesystem)"
need "$O/etc/network/interfaces" "iface wlan0 inet dhcp" "wpa_supplicant -B" "/etc/wpa_supplicant.conf" "iface eth0 inet dhcp"
for ifc in wlan0 eth0; do
  if awk -v i="$ifc" '$1=="iface"{f=($2==i);next} $1=="auto"{f=0} f&&$1=="hostname"&&$2=="plugnode"{y=1} END{exit !y}' "$O/etc/network/interfaces" 2>/dev/null; then
    ok "interfaces: 'hostname plugnode' is inside the $ifc block"
  else
    bad "interfaces: 'hostname plugnode' is missing from the $ifc block (the Pi won't send its name on $ifc)"
    fix "In plugnode-config/board/plugnode/rootfs-overlay/etc/network/interfaces add '    hostname plugnode' under 'iface $ifc inet dhcp', then run setup.sh"
  fi
done
S="$O/etc/ssh/sshd_config"
if need "$S" "Subsystem sftp"; then
  if grep -qiE '^\s*PasswordAuthentication\s+no' "$S"; then
    ok "SSH is key-only (Member 3's hardening): password logins are off"
    AK=$(awk 'tolower($1)=="authorizedkeysfile"{print $2}' "$S"); AK=${AK:-/root/.ssh/authorized_keys}
    case "$AK" in
      /data/*) wrn "SSH keys are read from $AK on /data: make sure S30storage puts them there, or nobody can log in" ;;
      *) if grep -qE '^(ssh-|ecdsa-)' "$O$AK" 2>/dev/null; then ok "$(grep -cE '^(ssh-|ecdsa-)' "$O$AK") SSH public key(s) in $AK"
         else bad "no SSH public keys in rootfs-overlay$AK: with password login off, NOBODY can log in"
              fix "Add each teammate's public key (one line from their id_ed25519.pub) to board/rootfs-overlay$AK in the repo"; fi ;;
    esac
    grep -qiE '^\s*HostKey\s+/data/' "$S" && wrn "SSH host key lives on /data: S30storage must create /data/ssh before sshd (S50) starts"
  else
    ok "SSH allows password login (lab setting)"
  fi
fi
for s in etc/init.d/S98bootreport etc/init.d/S99bootdone usr/bin/plugnode-check; do
  need "$O/$s" "#!/bin/sh" && execok "$O/$s"
done

# ---------------------------------------------------------------------
echo; echo "[3] Wi-Fi file (rootfs-overlay/etc/wpa_supplicant.conf)"
W="$O/etc/wpa_supplicant.conf"
if need "$W" "ctrl_interface=/var/run/wpa_supplicant" "country=IN"; then
  A=$(sed 's/#.*//' "$W")                       # active lines only (comments removed)
  wfix() { fix "nano $W     # type the real hotspot name + password, then Ctrl+O, Enter, Ctrl+X"; fix "cat $W     # confirm it really saved"; }
  if echo "$A" | grep -qE 'YOUR_|WIFI_NAME|Placeholder'; then bad "still has a YOUR_... placeholder in an active line"; wfix; fi
  if grep -q '[“”‘’]' "$W"; then bad "has curly quotes; retype every \" with the keyboard in nano"; wfix; fi
  nb=$(echo "$A" | grep -c 'network={'); open=$(echo "$A" | grep -o '{' | wc -l); close=$(echo "$A" | grep -o '}' | wc -l)
  [ "$nb" -ge 1 ] && ok "$nb active network block(s)" || { bad "no active network={ } block"; wfix; }
  [ "$open" -eq "$close" ] && ok "every { has a matching }" || { bad "{ and } don't match ($open vs $close)"; wfix; }
  echo "$A" | grep -oE 'ssid="[^"]*"' | while read -r l; do echo "        network name: ${l#ssid=}"; done
  echo "$A" | grep -E '^\s*psk=' | while read -r l; do
    p=$(echo "$l" | sed -E 's/^\s*psk="?([^"]*)"?.*/\1/'); n=${#p}
    if [ "$n" -ge 8 ] && [ "$n" -le 63 ]; then echo "        password: ${p:0:2}****** ($n characters, OK)"
    else echo "  FAIL  password is $n characters (must be 8-63)"; fi
  done
  echo "$A" | grep -qE '^\s*psk="[^"]{0,7}"|^\s*psk="[^"]{64,}"' && { fail=$((fail+1)); wfix; }
  echo "$A" | grep -qE '^\s*(ssid|psk)=[^"]' && { bad "ssid/psk value must be inside \"double quotes\""; wfix; }
fi

# ---------------------------------------------------------------------
echo; echo "[4] Buildroot configuration (.config) matches the defconfig"
D="$BR/configs/plugnode_rpi4_defconfig"
if [ -f "$D" ] && [ -f "$BR/.config" ]; then
  miss=0
  while IFS= read -r l; do grep -qxF "$l" "$BR/.config" || { bad "not active: $l"; miss=1; }; done < <(grep -E '^BR2_[A-Z0-9_]+=' "$D")
  [ $miss -eq 0 ] && ok "all $(grep -cE '^BR2_[A-Z0-9_]+=' "$D") defconfig lines are active"
  grep -q '^BR2_PACKAGE_DROPBEAR=y' "$BR/.config" && bad "Dropbear is on (only OpenSSH should be)"
  grep -q '^BR2_PACKAGE_LIBGPIOD=y' "$BR/.config" && bad "libgpiod v1 is on (should be libgpiod2)"
  grep -q '^BR2_PACKAGE_AVAHI_DAEMON=y' "$BR/.config" && ok "Avahi on (plugnode.local will work)" || wrn "Avahi off: use the IP address, plugnode.local won't work"
  [ "$D" -nt "$BR/.config" ] && { bad "defconfig changed after it was loaded"; fix "cd $BR && make plugnode_rpi4_defconfig"; }
else bad "configs/plugnode_rpi4_defconfig or .config missing"; fix "cd $BR && make plugnode_rpi4_defconfig"; fi

# ---------------------------------------------------------------------
echo; echo "[5] What is actually inside the image you built"
IMG="$I/sdcard.img"
if [ ! -f "$IMG" ]; then bad "no sdcard.img yet"; fix "cd $BR && make 2>&1 | tee build.log"
else
  ok "sdcard.img built $(date -r "$IMG" '+%d %b %H:%M')"
  # overlay files must be identical in output/target (what went into the image)
  for s in etc/wpa_supplicant.conf etc/network/interfaces etc/ssh/sshd_config etc/init.d/S98bootreport usr/bin/plugnode-check; do
    if [ ! -f "$T/$s" ]; then bad "image is missing /$s"; fix "cd $BR && make"
    elif cmp -s "$O/$s" "$T/$s"; then ok "image has your current /$s"
    else bad "image has an OLD copy of /$s"; fix "cd $BR && make"; fi
  done
  [ "$(cat "$T/etc/hostname" 2>/dev/null)" = "plugnode" ] && ok "image hostname is plugnode" || bad "image hostname is not plugnode"
  # content checks (timestamps are unreliable: setup.sh re-copies files)
  for f in cmdline.txt config.txt; do
    if cmp -s "$B/$f" "$I/rpi-firmware/$f"; then ok "image has your current $f"
    else bad "image has an OLD $f"; fix "cd $BR && make rpi-firmware-dirclean all"; fi
  done
  BB=$(ls -d "$BR"/output/build/busybox-*/.config 2>/dev/null | head -1)
  if [ -n "$BB" ]; then
    miss=0; while IFS= read -r c; do grep -qxF "$c" "$BB" || miss=1; done < <(grep -E '^CONFIG_' "$B/busybox.fragment")
    [ $miss -eq 0 ] && ok "BusyBox built with every line of busybox.fragment" || { bad "BusyBox not built with busybox.fragment"; fix "cd $BR && make busybox-dirclean all"; }
  fi
  K=$(ls -d "$BR"/output/build/linux-*/.config 2>/dev/null | grep -v headers | head -1)
  if [ -n "$K" ]; then
    km=""; while IFS= read -r c; do grep -qxF "$c" "$K" || km="$km $c"; done < <(grep -E '^CONFIG_' "$B/linux-plugnode.fragment")
    if [ -z "$km" ]; then ok "kernel built with all $(grep -cE '^CONFIG_' "$B/linux-plugnode.fragment") lines of linux-plugnode.fragment"
    else
      crit=""; for c in CONFIG_USB_STORAGE=y CONFIG_USB_XHCI_PCI=y CONFIG_EXT4_FS=y CONFIG_BRCMFMAC=m CONFIG_GPIO_CDEV=y; do
        case " $km " in *" $c "*) crit="$crit $c";; esac; done
      if [ -n "$crit" ]; then bad "kernel NOT built with boot-critical:$crit"; fix "cd $BR && make linux-dirclean all"
      else wrn "kernel differs from fragment on:$km (dependencies can adjust these; not needed for booting, no rebuild)"; fi
    fi
  else wrn "kernel build folder not found (skipped kernel checks)"; fi
  ls "$T"/lib/firmware/brcm/*43455* >/dev/null 2>&1 && ok "Wi-Fi firmware is in the image" || bad "Wi-Fi firmware missing from image"
  if grep -q '^BR2_PACKAGE_AVAHI_DAEMON=y' "$BR/.config"; then
    [ -x "$T/usr/sbin/avahi-daemon" ] && ok "avahi-daemon is in the image" || { bad "avahi-daemon not in the image yet"; fix "cd $BR && make"; }
  fi
fi

# ---------------------------------------------------------------------
echo; echo "=============================================================="
echo " $pass OK   $fail FAIL   $warn WARN"
if [ $fail -eq 0 ]; then
  echo " Everything checks out. The image is ready to flash (Module 6)."
else
  echo " Fix the FAIL lines. Then run, in this order:"
  for f in "${fixes[@]}"; do echo "   $f"; done
  echo "   bash $0 $BR      # run this check again"
fi
echo "=============================================================="

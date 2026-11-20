# How PlugNode Linux boots

PlugNode boots from a USB drive (no SD card) on a Raspberry Pi 4 and goes from power-on to a running IoT gateway in about 15 seconds of Linux startup. This document follows the boot from the first instruction the chip runs to the last start script, and explains the disk layout that keeps the system safe from power cuts.

## Overview

```text
Power on
  │
  ▼
1. Boot ROM (inside the BCM2711 chip)          fixed, cannot be changed
  │  loads
  ▼
2. EEPROM bootloader (on the Pi's board)       follows BOOT_ORDER, finds the USB drive
  │  loads from /dev/sda1 (FAT)
  ▼
3. GPU firmware: start4.elf + fixup4.dat       reads config.txt, loads kernel + device tree
  │  starts the ARM cores
  ▼
4. Linux kernel 6.12 (Image)                    built-in USB drivers, mounts /dev/sda2 read-only
  │  runs /sbin/init
  ▼
5. BusyBox init (PID 1)                         reads /etc/inittab, mounts /data and tmpfs
  │  runs /etc/init.d/rcS
  ▼
6. Start scripts S01 … S99                      network, MQTT, sensors, storage, SSH
  │
  ▼
Gateway running; login on SSH (key only), HDMI (tty1) and serial (ttyAMA0)
```

## Stage 1: Boot ROM

The BCM2711 system-on-chip contains a small read-only program that runs at power-on. It cannot be modified. Its only job is to load the second-stage bootloader from the SPI EEPROM chip on the Pi 4 board.

## Stage 2: EEPROM bootloader

The bootloader in the EEPROM decides where to boot from using its `BOOT_ORDER` setting. On our Pi it tries the SD card slot first, finds it empty, then tries USB mass storage. It finds the USB drive, reads the partition table, and loads the GPU firmware from the first partition (`/dev/sda1`, FAT32).

Booting from USB without an SD card is a feature of the Pi 4's EEPROM bootloader (supported since September 2020).

## Stage 3: GPU firmware

On a Raspberry Pi the GPU starts before the ARM CPU. The firmware files `start4.elf` and `fixup4.dat` (Buildroot package `rpi-firmware`, Pi 4 variant) run on the GPU and prepare everything Linux needs:

1. **Read `config.txt`** (our version: `board/config.txt` in the repo):

   | Setting | Effect |
   | --- | --- |
   | `arm_64bit=1` | Start the ARM cores in 64-bit (AArch64) mode |
   | `kernel=Image` | The kernel file to load |
   | `dtoverlay=miniuart-bt` | Give the full UART to the serial console (`ttyAMA0`) instead of Bluetooth |
   | `dtoverlay=dht11,gpiopin=4` | Describe the DHT11 sensor on GPIO4 (physical pin 7) so the kernel driver can find it |
   | `hdmi_force_hotplug=1` | Output HDMI even if no screen is detected at power-on |

2. **Load the device tree** `bcm2711-rpi-4-b.dtb` and apply the overlays. The device tree tells the kernel what hardware exists (USB controller, Wi-Fi chip, GPIO, UARTs) since ARM boards cannot discover it on their own.
3. **Load `cmdline.txt`**, the kernel command line:

   ```text
   root=/dev/sda2 ro rootwait console=tty1 console=ttyAMA0,115200
   ```

   | Argument | Meaning |
   | --- | --- |
   | `root=/dev/sda2` | The root filesystem is partition 2 of the USB drive (an SD-card image would say `/dev/mmcblk0p2`) |
   | `ro` | Mount it read-only |
   | `rootwait` | Wait until the USB drive has been detected; USB appears later than an SD card |
   | `console=tty1` and `console=ttyAMA0,115200` | Kernel messages on HDMI and on the serial port |

4. **Load the kernel** `Image` into memory and start the ARM cores at its entry point.

## Stage 4: Linux kernel

The kernel is the Raspberry Pi Foundation's Linux 6.12, built from the `bcm2711` configuration plus our fragment `board/linux-plugnode.fragment`.

There is no initramfs, so every driver needed to **reach** the root filesystem must be built into the kernel (`=y`), not as a loadable module. The chain is:

```text
PCIe controller (CONFIG_PCIE_BRCMSTB)
  → VL805 USB 3 controller (CONFIG_USB_XHCI_PCI)
    → USB mass storage / UAS (CONFIG_USB_STORAGE, CONFIG_USB_UAS)
      → SCSI disk /dev/sda (CONFIG_BLK_DEV_SD)
        → ext4 filesystem (CONFIG_EXT4_FS)
```

The kernel mounts `/dev/sda2` read-only on `/`, mounts `devtmpfs` on `/dev` (`CONFIG_DEVTMPFS_MOUNT`), and runs `/sbin/init`.

Drivers needed only later are modules, loaded automatically by `mdev` in stage 6: Wi-Fi (`brcmfmac`, `cfg80211`), the DHT11 driver (`dht11`), and the firewall modules (`nf_conntrack`, `iptable_filter`).

`CONFIG_PRINTK_TIME=y` timestamps every kernel message, and `CONFIG_IKCONFIG_PROC=y` makes the running kernel configuration readable with `zcat /proc/config.gz`.

## Stage 5: BusyBox init

PlugNode uses **BusyBox init**, not systemd. BusyBox is a single small program that provides `init`, the shell and about 300 standard commands. `init` reads `/etc/inittab` and, during system initialisation:

1. Mounts `/proc`, `/dev/pts`, `/dev/shm`, `/sys`.
2. Runs `mount -a`, which mounts everything in `/etc/fstab`:
   - `/dev/sda3` on `/data` (writable ext4)
   - `tmpfs` on `/tmp` and `/run` (RAM-backed, writable)
3. **Does not** remount `/` read-write. Buildroot's default `inittab` has a `mount -o remount,rw /` line; our build turns it off (`BR2_TARGET_GENERIC_REMOUNT_ROOTFS_RW` unset), so the `ro` from `cmdline.txt` stays in force.
4. Sets the hostname from `/etc/hostname` (`plugnode`).
5. Runs `/etc/init.d/rcS`, which runs every start script.
6. Starts login prompts (`getty`) on the serial console and on HDMI (`tty1`), and restarts them if they exit.

## Stage 6: Start scripts

`rcS` runs every `/etc/init.d/S??name` script with the argument `start`, in alphabetical (therefore numerical) order. At shutdown, `rcK` runs them in reverse with `stop`.

| Script | From | What it does |
| --- | --- | --- |
| `S01seedrng` | Buildroot | Seeds the kernel random-number generator |
| `S01syslogd` | BusyBox | System log daemon (`/var/log/messages`, in RAM) |
| `S02klogd` | BusyBox | Forwards kernel messages to syslog |
| `S02sysctl` | Buildroot | Applies kernel tunables |
| `S10mdev` | BusyBox | Creates device files and loads driver modules for the detected hardware (Wi-Fi, DHT11) |
| `S11modules` | Buildroot | Loads any modules listed for loading at boot |
| `S30storage_queue` | Member 3 | Makes sure `/data` is mounted, creates `/data/ssh` and the SSH host key, starts the buffer manager (delivers readings queued during network outages) |
| `S35iptables` | Member 3 | Loads the firewall rules |
| `S40network` | Buildroot | `ifup -a`: loads the Wi-Fi driver, starts `wpa_supplicant` (joins the phone hotspot), gets an IP with `udhcpc` on `wlan0`; tries Ethernet (`eth0`) as a backup |
| `S49chronyd` | Buildroot | Sets the clock from the internet (the Pi has no battery-backed clock) |
| `S50avahi-daemon` | Buildroot | Answers for `plugnode.local` on the network (mDNS) |
| `S50crond` | BusyBox | Scheduled-task daemon |
| `S50lighttpd` | Buildroot | Web server for the dashboard |
| `S50mosquitto` | Buildroot | MQTT broker (port 1883, WebSockets 9001 for the dashboard) |
| `S50sshd` | Buildroot | OpenSSH server, key-only login |
| `S90sensordaemon` | Member 2 | Sensor manager: reads DHT11 and PIR, publishes JSON over MQTT, queues readings if MQTT is down; restarts itself if it crashes |
| `S98bootreport` | Member 1 | In the background, waits 15 s, then writes a network and service report to the BOOT partition (readable on Windows) |
| `S99bootdone` | Member 1 | Records the seconds since kernel start in `/tmp/boot-seconds.txt` (boot-time benchmark) |

The numbering expresses dependencies: storage (S30) is ready before anything writes data, the network (S40) before the services that use it (S49–S50), and the MQTT broker (S50) before the sensor service that publishes to it (S90).

`S98bootreport` runs its work in the background. An earlier version ran in the foreground and its 15-second wait delayed `S99bootdone`, doubling the measured boot time (30.9 s to 14.9 s after the fix; see `results.md`).

## Disk layout

The image (`sdcard.img`, built by Buildroot's `genimage` from `board/genimage.cfg`) has three partitions:

| Partition | Size | Filesystem | Mounted at | Contents | Writable |
| --- | --- | --- | --- | --- | --- |
| `/dev/sda1` boot | 32 MB | FAT32 | (not mounted; only by the boot report) | Firmware, kernel, device tree, overlays, `config.txt`, `cmdline.txt` | Read by the firmware |
| `/dev/sda2` rootfs | 512 MB | ext4 | `/` | The operating system: BusyBox, libraries, Python, Mosquitto, the team's code (about 110 MB used) | **No (read-only)** |
| `/dev/sda3` data | 512 MB | ext4 | `/data` | `queue.db` (buffered readings), SSH host key, Mosquitto state | Yes |

Everything else that must change at runtime lives in RAM: `/tmp`, `/run`, and `/var/log` (a link to `/tmp`).

### Why a read-only root

- **Power cuts can't corrupt the OS.** A gateway is often unplugged without shutting down. With `/` read-only, nothing is half-written on the system partition, so it always boots.
- **Tampering is harder.** System files and programs can't be changed at runtime, which supports the security hardening (SSH keys, firewall).
- **State is in one place.** Only `/data` holds data that must survive a reboot, which makes it easy to back up, inspect or wipe.

For maintenance, `mount -o remount,rw /` makes the root writable until the next reboot.

## Shutdown

`poweroff` (or `reboot`) makes init run `/etc/init.d/rcK`, which stops the start scripts in reverse order: the sensor service stops publishing, the buffer manager syncs `/data`, then the network and logging stop. Init then unmounts the filesystems and asks the kernel to power off. Because the root is read-only, an unplanned power cut only risks the most recent writes on `/data`, and the SQLite queue is configured for this (`journal_mode=WAL`, `synchronous=FULL`).

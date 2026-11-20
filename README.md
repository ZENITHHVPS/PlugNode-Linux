# OS_PlugNode-Linux project

PlugNode Linux is an application specific Linux distribution, built with Buildroot, that turns a Raspberry Pi 4 into a dedicated IoT gateway for a DHT11 temperature/humidity sensor and a PIR motion sensor. It boots from a USB drive, manages its sensors as supervised services, publishes readings over MQTT and its benchmarks are evaluated against Raspberry Pi OS Lite.

1.1 Problem Statement
Traditional IoT gateways often need manual configuration, sensor-specific setup and service restarts when devices are added or fail, which raises deployment and maintenance effort. General purpose operating systems also carry components a dedicated gateway does not need.
This project builds PlugNode Linux, a lightweight Linux distribution for the Raspberry Pi 4 that initialises and supervises its configured sensors automatically, publishes their data over MQTT, buffers readings during network outages and applies selected OS-level security measures. The distribution is compared with Raspberry Pi OS Lite on image size, memory use, boot time and running services.

1.2 Objectives
- Custom Linux distribution: a minimal, bootable Buildroot image with a tailored kernel, root filesystem and only the services the gateway needs.
- Hardware and sensor integration: GPIO support for a DHT11 (temperature and humidity) and a PIR (motion) sensor.
- Automatic sensor initialisation and management: a service that keeps a registry of configured sensors and their GPIO pins, handles read failures and retries without a reboot.
- MQTT-based communication: standardised JSON messages carrying device identity, measurement type, unit, timestamp and value.
- Live monitoring dashboard: temperature, humidity and motion status shown from the MQTT stream.
- Reliability and security: persistent buffering during outages, a read-only root filesystem with separate writable storage, and key-based remote access.
- Performance evaluation: a documented comparison with Raspberry Pi OS Lite on the same hardware.

**Viewing the dashboard**

Power on the PlugNode Pi on the same network as your computer.
Find the Pi's IP address (router or hotspot device list, or plugnode-boot-report.txt on the boot partition of the USB drive).
Open http:///dashboard.html in a browser.
The page shows live temperature, humidity and motion. "Show graph" displays the last five minutes. The page connects to the Mosquitto broker on the Pi (WebSocket port 9001) and needs internet access once to load the MQTT client library, unless mqtt.min.js is placed next to dashboard.html.

Without a rebuilt image, run the page locally instead:

cd board/rootfs-overlay/var/www
python -m http.server 8000
and open http://localhost:8000/dashboard.html?host=

## Viewing the dashboard

1. Power on the PlugNode Pi on the same network as your computer.
2. Find the Pi's IP address (router or hotspot device list, or
   plugnode-boot-report.txt on the boot partition of the USB drive).
3. Open http://<pi-ip>/dashboard.html in a browser.

The page shows live temperature, humidity and motion. "Show graph" displays
the last five minutes. The page connects to the Mosquitto broker on the Pi
(WebSocket port 9001) and needs internet access once to load the MQTT
client library, unless mqtt.min.js is placed next to dashboard.html.

Without a rebuilt image, run the page locally instead:

    cd board/rootfs-overlay/var/www
    python -m http.server 8000

and open http://localhost:8000/dashboard.html?host=<pi-ip>

## Building PlugNode Linux

PlugNode is built with Buildroot 2026.02 on a Linux machine (Ubuntu, or WSL2 on Windows). The first build takes 1–3 hours; later builds take minutes.

### 1. Install the build tools (once)

```bash
sudo apt update
sudo apt install -y build-essential gcc g++ make binutils diffutils patch gzip bzip2 \
  perl tar cpio unzip rsync file bc findutils wget python3 libncurses-dev git sed xz-utils
```

On WSL2: work inside your Linux home folder (`~`), never under `/mnt/c`, and disable Windows paths in `/etc/wsl.conf` (`[interop]` → `appendWindowsPath = false`); Buildroot refuses to build when `PATH` contains spaces.

### 2. Get this repo and Buildroot

```bash
git clone https://github.com/ZENITHHVPS/OS_PlugNode-Linux.git ~/PlugNode-Linux
mkdir -p ~/plugnode && cd ~/plugnode
git clone --branch 2026.02 --depth 1 https://gitlab.com/buildroot.org/buildroot.git buildroot
```

The repo holds the configuration; Buildroot is kept in a separate folder.

### 3. Set your Wi-Fi details (once)

The first run of `setup.sh` creates the Wi-Fi file inside Buildroot:

```bash
cd ~/PlugNode-Linux
./setup.sh ~/plugnode/buildroot
nano ~/plugnode/buildroot/board/plugnode/rootfs-overlay/etc/wpa_supplicant.conf
```

Put your phone hotspot's exact name and password in the `ssid=` and `psk=` lines (set the hotspot to 2.4 GHz and WPA2). This file stays inside Buildroot and is never committed.

To log in later, add your SSH public key (one line from `~/.ssh/id_ed25519.pub`, or `C:\Users\<you>\.ssh\id_ed25519.pub` on Windows) to `board/rootfs-overlay/etc/ssh/authorized_keys` in this repo. Password login is disabled.

### 4. Build

```bash
cd ~/PlugNode-Linux && ./setup.sh ~/plugnode/buildroot
cd ~/plugnode/buildroot && make 2>&1 | tee build.log
```

`setup.sh` copies this repo's `board/` folder and `configs/plugnode_rpi4_defconfig` into Buildroot, loads the configuration, and reports any setting that didn't take effect. The image is written to `~/plugnode/buildroot/output/images/sdcard.img`.

Check the build before flashing:

```bash
bash ~/PlugNode-Linux/tools/plugnode-verify.sh ~/plugnode/buildroot      # must end with 0 FAIL
```

### 5. Flash and boot

1. Copy the image to Windows if you built in WSL: `cp ~/plugnode/buildroot/output/images/sdcard.img /mnt/c/Users/<you>/Downloads/plugnode.img`
2. Raspberry Pi Imager → Device: Raspberry Pi 4 → OS: **Use Custom** → `plugnode.img` → Storage: the USB drive. Answer **No** to OS customisation.
3. Plug the drive into a blue USB 3 port on the Pi (no SD card needed), turn on the hotspot, and power the Pi.
4. After about 30 seconds, from a laptop on the same hotspot:

   ```bash
   ssh root@plugnode.local        # or root@<ip from the hotspot's device list>
   ```

After re-flashing, the Pi has a new SSH host key; remove the old one first with `ssh-keygen -R plugnode.local` (and the IP).

The dashboard is at `http://plugnode.local/dashboard.html`.

### Changing something

Edit files in this repo, run `./setup.sh ~/plugnode/buildroot`, then rebuild in the Buildroot folder:

| You changed | Run in `~/plugnode/buildroot` |
| --- | --- |
| Anything under `board/rootfs-overlay/` (code, configs, start scripts) | `make` |
| `board/cmdline.txt` or `board/config.txt` | `make rpi-firmware-dirclean all` |
| `board/linux-plugnode.fragment` | `make linux-dirclean all` |
| `board/busybox.fragment` | `make busybox-dirclean all` |
| `configs/plugnode_rpi4_defconfig` (adding a package) | `make` |
| `configs/plugnode_rpi4_defconfig` (removing a package) | `make clean all` |

There is no `apt` or `pip` on the Pi: every program and library must be added in the defconfig and built into the image.

### Repository layout

```text
board/
  cmdline.txt               kernel command line (boot from USB, read-only root)
  config.txt                Raspberry Pi firmware settings
  genimage.cfg              disk layout: boot + rootfs + data partitions
  linux-plugnode.fragment   kernel options added to the Pi 4 kernel config
  busybox.fragment          BusyBox options
  wpa_supplicant.conf.example
  rootfs-overlay/           files copied onto the Pi's filesystem at the same paths
    etc/init.d/             start scripts (S30storage_queue, S90sensordaemon, ...)
    etc/network/interfaces  Wi-Fi (wlan0) and Ethernet (eth0) by DHCP
    etc/ssh/                sshd_config, authorized_keys
    etc/mosquitto/          MQTT broker configuration
    opt/plugnode/           the team's Python services
    var/www/                the dashboard
configs/plugnode_rpi4_defconfig   all Buildroot, toolchain, kernel and package settings
setup.sh                          copies this repo into Buildroot and loads the configuration
tools/                            plugnode-verify.sh, plugnode-bench.sh, boot-timer.ps1
docs/                             boot-process.md, results.md
```

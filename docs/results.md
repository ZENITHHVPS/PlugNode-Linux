# PlugNode Linux vs Raspberry Pi OS Lite: benchmark results

Running the same IoT gateway on the same Raspberry Pi 4, PlugNode boots about 2× faster, uses 41% less RAM, and needs about 36× less disk space than Raspberry Pi OS Lite. Its whole image, gateway software included, is a 52 MB download, against 525 MB for the bare Pi OS Lite image.

## Results

Average of 3 boots per system; individual runs in brackets.

| Metric | PlugNode v1.1 | Raspberry Pi OS Lite | Difference |
| --- | --- | --- | --- |
| Compressed image (MB) | **52** (whole gateway included) | 525 (bare OS, official download) | −473 MB, about 10× smaller |
| Disk used by the OS (MB) | **109** | 3937 | −3828 MB, about 36× smaller |
| Boot to SSH ready, wall clock (s) | **29.7** (23.8, 27.6, 37.7) | 54.1 (41.3, 72.0, 49.1) | −24.4 s, about 1.8× faster |
| Boot, kernel start → startup finished (s) | **15.6** (14.71, 17.56, 14.60) | 34.1 (32.54, 33.11, 36.77) | −18.5 s, about 2.2× faster |
| RAM used, 2 min after boot (MB) | **129.7** (131, 129, 129) | 219.7 (225, 231, 203) | −90 MB, 41% less |
| Kernel modules loaded | **25** | 66 | −41, 62% fewer |
| Listening network ports | **9** | 12 | −3 |
| Services | 18 start scripts, about 12 long-running | 17 running systemd services | about 5 fewer long-running |
| Userspace processes | 23 | 25 | about the same |
| Installed packages | no package manager | 644 | — |
| Message delivery / latency | (Member 4) | (Member 4) | |

## Test setup

| Item | Value |
| --- | --- |
| Hardware | Raspberry Pi 4 Model B, 4 GB RAM (3771–3794 MB visible to Linux) |
| Storage | The same 64 GB USB drive, same blue USB 3 port, for both systems |
| Network | The same phone hotspot (2.4 GHz); laptop on the same hotspot |
| Peripherals | No screen or keyboard attached during measurements |
| PlugNode | Release v1.1: Buildroot 2026.02, Linux 6.12.61, BusyBox init, read-only root + `/data` partition |
| Raspberry Pi OS Lite | 64-bit, 6 Oct 2026 release (Debian 13 "trixie"), Linux 6.18.50, systemd |

### The same gateway job on both systems

Both systems ran the identical workload during every measurement, confirmed by the benchmark script (`mosquitto:1 lighttpd:1 python3:2 avahi:2` in every run):

- Mosquitto MQTT broker, with a WebSocket listener for the dashboard
- lighttpd serving Member 4's dashboard
- Member 2's sensor manager and Member 3's buffer manager (Python)
- Avahi (Raspberry Pi OS runs it by default, so it was left on in PlugNode too)

On Raspberry Pi OS Lite the same software was installed with `apt`, the team's Python code copied to `/opt/plugnode`, and each PlugNode start script recreated as a systemd service.

## How it was measured

Two scripts, used identically on both systems:

- **`tools/plugnode-bench.sh`**, run on the Pi. It waits until the Pi has been up 2 minutes, then records the metrics below. It reads `/proc` directly, so differences between BusyBox and Debian command-line tools don't affect the numbers.
- **`tools/boot-timer.ps1`**, run on the laptop. It starts timing when power is plugged in and stops when the Pi accepts a connection on SSH port 22. It uses the Pi's IP address, so name-lookup time isn't counted.

Each system was booted 3 times, shutting down cleanly and unplugging the power between runs.

| Metric | Definition |
| --- | --- |
| Boot to SSH ready | Wall-clock time from power-on until port 22 accepts a connection. Includes firmware, kernel, joining the hotspot and DHCP |
| Kernel start → startup finished | PlugNode: `/proc/uptime` recorded by the last start script (`S99bootdone`). Pi OS: `systemd-analyze` total (kernel + userspace). Both exclude the firmware stage |
| RAM used | `MemTotal − MemAvailable` from `/proc/meminfo` |
| Processes | Entries in `/proc`; kernel threads (empty command line) counted separately |
| Services | PlugNode: start scripts in `/etc/init.d`. Pi OS: running systemd services |
| Disk used | `df` on `/` |
| Kernel modules | Lines in `/proc/modules` |
| Listening ports | `ss -tuln` |
| Compressed image | PlugNode: `sdcard.img.xz` built with `xz`. Pi OS: official download size |

## Finding: one blocking start script doubled boot time

The first PlugNode measurements gave a kernel-to-startup time of **30.9 s**, longer than the wall-clock time to SSH. The cause was our own boot-report script, `S98bootreport`, which waits 15 seconds for Wi-Fi before writing its report. It ran in the foreground, so BusyBox init waited for it before starting the next script.

Moving that work into a background process (`( … ) &`) removed the delay:

| | Kernel → startup finished | Boot to SSH ready |
| --- | --- | --- |
| Before the fix | 30.9 s | 30.8 s |
| After the fix | 14.9 s | 25.3 s |

Lesson: with a sequential init system, a single slow script delays everything after it. Anything that waits should run in the background.

## Why PlugNode is lighter

- **Boot:** Raspberry Pi OS starts a general-purpose stack before it is ready: NetworkManager, D-Bus, journald, logind, udev, Bluetooth, a login console. PlugNode replaces these with small BusyBox equivalents (`mdev`, `syslogd`, `udhcpc`) or leaves them out, and runs a short, ordered list of shell scripts.
- **Disk and image size:** PlugNode contains only the packages chosen in Buildroot: no package manager, documentation, locales or general-purpose tools. Raspberry Pi OS Lite ships 644 packages before any gateway software is added.
- **RAM:** fewer background daemons, and BusyBox implements dozens of tools in one small program.
- **Kernel modules and ports:** a trimmed driver set (25 modules against 66) and fewer network services (9 listening ports against 12) give a smaller attack surface, which supports the security work (read-only root, key-only SSH, firewall).

## Limitations

- **Wall-clock boot time varies** (PlugNode 23.8–37.7 s, Pi OS 41.3–72.0 s), mainly because joining the phone hotspot and getting an IP takes a different time on each boot. Averages of 3 runs are reported; the kernel-to-startup metric, which excludes the network join, is much more stable.
- **The image-size comparison favours Pi OS:** its 525 MB is the bare OS before Mosquitto, lighttpd and Python libraries were installed. PlugNode's 52 MB includes all of them.
- **Services are counted differently** on the two init systems (start scripts against running systemd units), so both PlugNode figures are given.
- **Userspace process counts are similar** (23 against 25): the savings come from which services run, not from the number of processes, because the gateway's own processes dominate.
- **Pi OS's first boot was excluded.** It took over 7 minutes (cloud-init, filesystem resize, package updates); only normal boots after setup were measured.
- **Different kernel versions** (6.12 against 6.18), as each system ships its own.

## Reproducing the measurements

```bash
# On the Pi (PlugNode: put the script on /data, since / is read-only)
sh /data/plugnode-bench.sh plugnode-run1
```

```powershell
# On the laptop, starting at the moment power is plugged in
powershell -ExecutionPolicy Bypass -File .\boot-timer.ps1 -Target <pi-ip> -Label PlugNode
```

Results are written to `/tmp/bench-<host>-<label>.txt` and `/tmp/bench.csv` on the Pi (copy them off after each run, since `/tmp` is cleared at reboot), and to `boot-times.csv` on the laptop's Desktop.

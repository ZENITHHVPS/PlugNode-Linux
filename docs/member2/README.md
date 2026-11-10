# Member 2 — Device Management and OS Services

**Module:** sensor management service for PlugNode Linux
**Owner:** Member 2
**Scope:** DHT11 + PIR integration, GPIO device access, the sensor-management
service, registry-driven automatic initialisation, error handling and
recovery, automatic start-up under the image's init system, logging and status.
**Not in scope (other members):** Buildroot/kernel image (M1), persistent
buffering + filesystem hardening (M3), MQTT + dashboard + benchmarks (M4).

---

## 1. What this module does

```text
              ┌──────────────────────────── sensord (one process) ────────────────────────────┐
 /etc/plugnode│                                                                              │
 /sensors.json│  registry  ──►  SensorWorker(DHT11)  ──►  Dht11Driver  ──►  dht11_read (C)     │
   (data)     │      │                                    ├─► IIO /sys/bus/iio (kernel drv)  │
              │      │                                    └─► mock (dev/tests)                │
              │      └──►  SensorWorker(PIR)    ──►  PirDriver   ──►  gpiod | sysfs | mock   │
              │                     │                                                        │
              │                     ▼  EventFactory (plugnode.event.v1 JSON)                 │
              │                 Sink chain ──► UNIX socket  ──► M4 bridge ──► Mosquitto        │
              │                            ├──► file (JSONL)  ──► M3 queue / bring-up         │
              │                            └──► mqtt (optional)                                │
              │                     ▼                                                        │
              └─── /run/plugnode/status.json  (dashboard + health checks) ────────────────────┘
```

* **Registry-driven.** Which sensors exist, on which GPIO pin, at which polling
  rate is *data* (`/etc/plugnode/sensors.json`), never code. Because both
  sensors are plain GPIO devices there is no bus to enumerate, so the registry
  plus validation is the "automatic discovery" this hardware allows — the same
  position the project scope statement takes.
* **One thread per sensor.** A DHT11 read blocks for ~25 ms (and up to ~3 s
  with retries); the PIR must be sampled every 200 ms. Separate workers mean a
  slow sensor cannot starve a fast one.
* **Everything is an event.** One JSON envelope for readings, motion
  transitions, errors and state changes; member 4 publishes it, member 3
  buffers it, the dashboard plots it. The contract is in `docs/member2/INTERFACE.md`.
* **Failures are normal.** A sensor that does not answer is retried with
  exponential backoff, then re-initialised, and only that worker is affected.
  The process is restarted by a supervisor if it dies. No reboot is ever
  required for a sensor to come back.
* **Observable.** `status.json`, a heartbeat event, structured syslog lines and
  `sensorctl status|validate|read|watch`.

## 2. File map (everything this member adds to the repository)

```text
board/plugnode/
├── post-build.sh                        Buildroot post-build hook: cross-compiles
│                                        dht11_read, byte-compiles the service,
│                                        builds the optional dtbo
├── src/
│   ├── dht11_read.c                     DHT11 timing helper (sysfs GPIO, SCHED_FIFO,
│   │                                    checksum + range validation, --selftest)
│   └── Makefile                         native build / ${CROSS_CC} build
├── overlays/plugnode-dht11.dts          OPTIONAL overlay for the in-kernel IIO driver
├── linux-plugnode-m2.fragment           kernel options needed by this module
├── buildroot-plugnode-m2.fragment       defconfig lines needed by this module
└── rootfs-overlay/
    ├── etc/init.d/S51sensord            BusyBox init script: start/stop/restart/reload/status
    ├── etc/systemd/system/plugnode-sensord.service   equivalent unit if systemd is used
    ├── etc/plugnode/sensors.json        the supported-device registry (wiring data)
    ├── etc/plugnode/sensord.conf        service configuration (sink, paths, rates)
    └── opt/plugnode/
        ├── sensord.py                   service entry point (--check, --foreground)
        ├── sensorctl.py                 operator CLI
        ├── supervise.sh                 respawn supervisor with exponential backoff
        └── plugnode/
            ├── config.py                INI + env overrides
            ├── registry.py              supported types, pin validation, defaults
            ├── gpio.py                  gpiod / sysfs / mock GPIO backends
            ├── drivers/base.py          driver interface + mock data source
            ├── drivers/dht11.py         helper / IIO / mock DHT11 backends
            ├── drivers/pir.py           edge detection, warm-up, debounce/hold
            ├── events.py                plugnode.event.v1 schema
            ├── sinks.py                 socket / file / stdio / mqtt / null + guarding
            ├── service.py               workers, retries, status, reload, shutdown
            ├── status.py                atomic status snapshot
            └── logging_setup.py         syslog with file/stderr fallback
tests/member2/                           C self-test + 62 Python unit/integration tests
tools/consume_events.py                  reference consumer (starting point for M4)
tools/demo_laptop.sh                     full module demo with no hardware
docs/member2/                            this document, INTERFACE.md, TEST-REPORT.md, PUSH-GUIDE.md
```

## 3. Design decisions (and the OS reason behind each)

| Decision | Why |
|---|---|
| DHT11 bit-banging in **C**, service in **Python** | A DHT11 bit is 26 µs or 70 µs long; a Python loop cannot sample at that resolution. The helper runs `SCHED_FIFO` so a competing process cannot stretch the pulse. This is the "C where required" boundary of the project. |
| **sysfs GPIO** in the helper | Zero library dependency; keeps the helper a single static-ish binary on a minimal rootfs. |
| **libgpiod / sysfs / IIO / mock** for other reads | Different kernel interfaces for the same hardware concept: character device (modern), sysfs (legacy), kernel driver via IIO (device tree), and a fake for development. All behind one `read()` interface. |
| **Registry as JSON data**, validated at start-up | Adding a sensor is not a code change; a wrong pin number is caught before it silently reads the wrong line. |
| **One thread per sensor** | Blocking on one device must not delay another. Interpreter-level simplicity beats a process-per-sensor here, and a hung worker is bounded by subprocess timeouts. |
| **Exponential backoff + re-init** | A disconnected sensor must not spin the CPU or flood the log, and must recover without a reboot. |
| **Respawn supervisor in shell** | BusyBox init has no unit supervision; `/etc/init.d/S51sensord` starts `supervise.sh`, which restarts `sensord` and backs off if it keeps dying. |
| **SIGHUP reloads the registry** | Reconfiguration without dropping motion detection; a broken edit is rejected and the running configuration is kept. |
| **Atomic status write** (`tmp` + `rename`) | A reader must never see half a JSON document, even if the process is killed mid-write. |
| **State in `/run`, never on the rootfs** | The final image has a read-only root filesystem (member 3); volatile state belongs on tmpfs, and the init script creates it. |
| **Sink abstraction with a guard wrapper** | The sensor loop is never allowed to fail because a consumer (or the broker) is missing. |

## 4. OS concepts demonstrated (viva map)

| Concept | Where to point at it |
|---|---|
| Boot process & init system | `/etc/init.d/S51sensord` (numeric ordering after `S40network`), `supervise.sh`, `inittab`-style semantics, `logread` integration |
| Process creation & supervision | `supervise.sh` restart loop, backoff, `start-stop-daemon -S -b -m -p`, pidfile, clean SIGTERM shutdown |
| Signals | SIGTERM/SIGINT → orderly shutdown; SIGHUP → registry reload without restart |
| Threads & concurrency | one `SensorWorker` per sensor, shared `StatusBoard` under a lock, per-worker stop events |
| Scheduling | `sched_setscheduler(SCHED_FIFO)` around the timing-critical capture window in `dht11_read.c` |
| Device interfaces | `/dev/gpiochip0` (libgpiod), `/sys/class/gpio` (sysfs GPIO), `/sys/bus/iio/devices` (IIO), device tree overlay |
| Cross-compilation | `post-build.sh` builds `dht11_read.c` with `${HOST_DIR}/bin/*-gcc` for ARM |
| Filesystem layout | `/etc` = read-only config, `/run` = volatile tmpfs, `/opt` = application, `/var/log` = logs |
| Atomic file update | `status.py` (`mkstemp` + `os.replace`) |
| Logging | `logging.handlers.SysLogHandler('/dev/log')` with file/stderr fallbacks |
| Fault tolerance | per-sensor state machine, bounded retries, degraded state, automatic recovery |
| IPC | UNIX domain socket, newline-delimited JSON, non-blocking broadcast to N consumers |
| Least privilege (hook for M3) | `SENSORD_RUNAS=plugnode` in the init script drops root before `sensord` starts |

## 5. Hardware wiring

| Sensor | Module pin | Pi physical pin | BCM | Notes |
|---|---|---|---|---|
| DHT11 VCC | 1 | 1 (3V3) | – | 3.3 V module; bare 4-pin sensor needs a 10 kΩ pull-up |
| DHT11 DATA | 2 | **7** | **GPIO4** | 10 kΩ pull-up to 3V3 required; do not use GPIO2/3 (I²C, fixed pull-ups) |
| DHT11 GND | 4 | 6 (GND) | – | |
| PIR VCC | 1 | 2 (5V) or 4 (5V) | – | HC-SR501 works from 5 V; its OUT is 3.3 V-safe |
| PIR OUT | 3 | **11** | **GPIO17** | jumper set to repeat/non-retriggering or single; module has its own pull-ups |
| PIR GND | 2 | 14 (GND) | – | |

Both defaults live in `etc/plugnode/sensors.json`; changing a pin is a JSON
edit plus `S51sensord reload`, never a rebuild.

## 6. Building it into the image (coordination with member 1)

1. Kernel options — append `board/plugnode/linux-plugnode-m2.fragment` to
   `BR2_LINUX_KERNEL_CONFIG_FRAGMENT_FILES` (needs `CONFIG_GPIO_SYSFS=y`,
   `CONFIG_GPIOLIB=y`, optional `CONFIG_IIO`/`CONFIG_DHT11`).
2. Buildroot options — add the lines from
   `board/plugnode/buildroot-plugnode-m2.fragment`:
   `BR2_PACKAGE_PYTHON3`, `BR2_PACKAGE_LIBGPIOD`, `BR2_PACKAGE_LIBGPIOD_TOOLS`,
   `BR2_PACKAGE_PYTHON3_SSL` (for M4's TLS), and
   `BR2_ROOTFS_POST_BUILD_SCRIPT=".../board/plugnode/post-build.sh"`.
3. No new overlay path is needed: everything lives inside the existing
   `board/plugnode/rootfs-overlay/`.
4. Rebuild and flash. On first boot the log shows the registry, both
   initialisations and the first readings.

Verification after flashing:

```sh
S51sensord status                     # -> sensord is running (pid ...)
sensorctl.py validate                 # registry accepted
sensorctl.py status                   # both sensors "ready"
sensorctl.py read dht11-1             # 27.4 C / 61 %
S51sensord reload                     # SIGHUP path
logread | grep sensord                # service log lines
cat /run/plugnode/status.json         # what the dashboard reads
```

## 7. Failure behaviour (what to expect on the bench)

| Action | Expected behaviour |
|---|---|
| Start with the DHT11 data wire unplugged | `dht11-1` logs `init_failed` / `read_failed`, state `degraded`, retries at 2 s, 4 s, 8 s … capped at 60 s; `pir-1` keeps publishing |
| Plug the DHT11 back in | next retry initialises it; state returns to `ready`; a `status: ready` event is published |
| Kill `sensord` (`kill -9`) | `supervise.sh` restarts it after 5 s, no reboot |
| Break `sensors.json` and `S51sensord reload` | reload refused, log explains why, old configuration keeps running |
| Disconnect the laptop hotspot | irrelevant to this module: it publishes to a local socket; the queue/MQTT layer (M3/M4) absorbs the outage |
| Pull the PIR signal wire | GPIO line reads garbage → PIR reports read failures, re-initialises; DHT11 unaffected |
| Read while another process holds the line | `gpioget` exits non-zero → `SensorReadError`, retried, logged, rate limited |

## 8. Measurements this module contributes to member 4's benchmark

```sh
# service footprint (RSS in kB, threads, open fds)
ps -o pid,rss,vsz,nlwp,comm -C python3 | grep sensord
ls /proc/$(pidof sensord.py)/fd | wc -l

# boot-time contribution: timestamp of the first reading after boot
grep -m1 "initialised on gpio" /var/log/plugnode/sensord.log
dmesg | grep -m1 "initrd"         # compare with system boot timestamps

# event rate and CPU cost of the pipeline
sensorctl.py watch | while read -r line; do :; done &   # or tools/consume_events.py --stats
top -b -n1 | grep sensord
```

## 9. Local development without the Pi

```sh
./tools/demo_laptop.sh          # whole module, mock sensors, ~15 s
./tests/member2/run_tests.sh    # C self-test + 62 tests, ~15 s
```

`state_dir/mock.json` drives the fake hardware at runtime, which is also how
the failure/recovery tests are scripted:

```json
{"dht11-1": {"temperature_c": 30.5, "humidity_pct": 58.0}, "pir-1": {"value": 1}}
```

## 10. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `DHT11 helper ... is missing or not executable` | `post-build.sh` did not run or found no cross compiler — check the build log, confirm `BR2_ROOTFS_POST_BUILD_SCRIPT`, `ls -l /opt/plugnode/bin/dht11_read` |
| `sysfs GPIO interface missing` | kernel built without `CONFIG_GPIO_SYSFS`; use `backend: "iio"` (with the overlay) or install libgpiod tools |
| `gpioget not found` | `BR2_PACKAGE_LIBGPIOD_TOOLS` missing |
| `cannot export gpioN: Device or resource busy` | another process (or a stale sysfs export) holds the pin; `cat /sys/kernel/debug/gpio` |
| DHT11 always `timeout` | missing 10 kΩ pull-up, no 3.3 V, or the 18 ms start pulse is being disturbed — run `dht11_read --gpio 4 --raw` by hand |
| DHT11 always `checksum` | wiring too long / noisy; add a 100 nF decoupling cap, shorten the wire, keep the read interval ≥ 2 s |
| PIR reports no motion | HC-SR501 needs 30–60 s warm-up; adjust the two potentiometers; check `active_high` |
| `no status file` from `sensorctl status` | `sensord` is not running, or `/run` is not writable on a read-only rootfs (see `ensure_runtime_dir` in `S51sensord`) |
| Socket consumer cannot connect | it must run as a user in the socket's group (default `0660`), or change `socket_path`/permissions |

## 11. Viva questions this module should be able to answer

1. *Why is the DHT11 read in C and the rest in Python?* — 26 µs/70 µs pulses; interpreter overhead and scheduler latency exceed the pulse width.
2. *Why `SCHED_FIFO` only around the capture window?* — the busy-wait must not be preempted; keeping it short avoids starving the system.
3. *Why one thread per sensor instead of one loop?* — isolation of blocking time; a 3 s DHT11 retry must not delay 200 ms PIR sampling.
4. *What exactly does "automatic initialisation" mean for GPIO sensors?* — the registry declares the topology, the service opens/validates each configured line at boot, retries failures, and can re-initialise at runtime. Arbitrary hot-plug discovery is not possible on a single-wire GPIO device.
5. *How does the service survive its own crash?* — shell supervisor with exponential backoff, plus init script start at boot; `logread` records the restart.
6. *Why does a broken `sensors.json` not stop the gateway?* — reload validates into a new registry object first and only swaps workers on success.
7. *Why is `status.json` written atomically?* — readers must never see a partially written document; `rename()` within one filesystem is atomic.
8. *Where does state live and why?* — `/run` (tmpfs) because the rootfs is read-only in the final image and this state is boot-scoped.
9. *What happens to readings when the network is down?* — this module does not touch the network; delivery stops at the sink and member 3's persistent queue owns the outage.
10. *Which kernel interface would you use if sysfs GPIO is removed?* — the character device via libgpiod (already implemented as the `gpiod` backend) or the IIO `dht11` driver through a device tree overlay (implemented as `iio`).
11. *Why validate the polling interval against the sensor type?* — a DHT11 sampled faster than 1 Hz returns stale/checksum-bad frames; the limit is enforced at configuration time, not discovered in the field.
12. *How would you add a third sensor?* — registry entry + a driver class implementing `probe/read/close`; nothing else changes.
13. *What is the cost of the 200 ms PIR polling?* — one sysfs `read()` (~µs) or one `gpioget` process spawn (~5 ms, hence sysfs is preferred for polling); measured with `top`.
14. *How do you prove the failure handling works?* — `tests/member2/test_service.py`: disconnect → `read_failed` → `degraded` → reconnect → `ready`, plus "one dead sensor does not stop the healthy one".

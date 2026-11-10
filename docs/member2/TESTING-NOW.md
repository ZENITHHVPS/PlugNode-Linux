# Testing member 2 — right now

Two independent test paths. **A** needs only your laptop (5 minutes, do it
first). **B** needs the Pi and the sensors. Every step below has an expected
output; if you do not get it, jump to §E.

Diagram of the wiring: `docs/member2/wiring.svg`
Hardware tables: `docs/member2/README.md` §5

---

## A. Laptop only — no hardware (5 min)

```bash
cd PlugNode-Linux           # the extracted member2-plugnode/ folder is fine too
./tools/preflight.sh
```

Expected: 6 sections, `[ OK ]` on python/registry/state dir, `[WARN]` about the
helper not being installed and `[skip]` for GPIO, then `No hardware here - that
is fine`.

```bash
./tests/member2/run_tests.sh
```

Expected tail:

```
selftest: PASSED (0 failure(s))
Ran 62 tests in ~15s
OK
```

```bash
./tools/demo_laptop.sh
```

Expected (about 15 s, mock sensors): a validated registry, then

```
device plugnode-demo   pid 1234   uptime 11.0s   sink multi:socket+file
SENSOR       TYPE   GPIO STATE     BACKEND  OK     FAIL   LAST
dht11-1      dht11  4    ready     mock     6      0      humidity=58.0,temperature=30.5
pir-1        pir    17   ready     mock     55     0      motion=0

events received: 12
  dht11-1      humidity     5
  dht11-1      temperature  5
  pir-1        motion       2      # one rising, one falling
```

That is the whole module — registry → workers → events → socket → consumer →
status file — running without a Raspberry Pi. **Screenshot this for the report.**

---

## B. Hardware — connections

Power the Pi **off** while wiring.

| Sensor | Sensor pin | Pi physical pin | BCM | Note |
|---|---|---|---|---|
| DHT11 (module) | VCC / `+` | 1 | – | 3V3 |
| DHT11 | DATA / `OUT` / `S` | **7** | **GPIO4** | 10 kΩ pull-up to 3V3 **required** on a bare sensor |
| DHT11 | GND / `-` | 6 | – | |
| PIR HC-SR501 | VCC | 2 or 4 | – | 5V |
| PIR | OUT | **11** | **GPIO17** | 3.3 V-safe |
| PIR | GND | 14 | – | |

Notes that save 90 % of debugging time:
* Bare 4-pin DHT11 (no PCB) → you must add the 10 kΩ resistor. Blue 3-pin
  "DHT11 module" boards already have it.
* Never use GPIO2/3 (physical 3/5) — I²C with fixed pull-ups.
* HC-SR501 needs 30–60 s after power-on before it behaves; the service already
  suppresses readings during `warmup_s`.
* Both sensor GNDs must go to the Pi GND — a floating ground looks exactly like
  a broken sensor.

---

## C. Hardware — bring-up on Raspberry Pi OS Lite (15 min)

Do this **before** the PlugNode image: it separates "wiring is wrong" from
"image is wrong".

```bash
# 1. get the code onto the Pi
git clone <your repo> ~/PlugNode-Linux && cd ~/PlugNode-Linux

# 2. toolchain + libgpiod tools (optional but useful)
sudo apt update && sudo apt install -y build-essential gpiod

# 3. readiness check
./tools/preflight.sh

# 4. build the DHT11 helper natively and install it where the registry expects it
make -C board/plugnode/src
sudo mkdir -p /opt/plugnode/bin
sudo cp board/plugnode/src/dht11_read /opt/plugnode/bin/
/opt/plugnode/bin/dht11_read --selftest        # decoder self test, no hardware

# 5. THE decisive hardware test — raw sensor, no service involved
sudo /opt/plugnode/bin/dht11_read --gpio 4 --raw
```

Expected for step 5 (repeat it a few times; keep reads ≥2 s apart):

```
{"ok":true,"temperature_c":27.0,"humidity_pct":61.0,"attempts":1,"bytes":"3d 00 1b 00 58"}
```

* `{"ok":false,"error":"timeout"}` → sensor does not answer: pull-up, 3V3, GND,
  or wrong pin.
* `{"ok":false,"error":"checksum"}` → wiring is electrically OK but noisy;
  shorter wires, add 100 nF across VCC/GND, keep the sensor away from the CPU
  fan/heat.

```bash
# 6. PIR — watch the raw line change while you wave your hand
sudo gpioget --bias=pull-up gpiochip0 17       # libgpiod 2.x
sudo gpioget -B pull-up gpiochip0 17           # libgpiod 1.x
# no gpiod installed? this works too:
sudo sh -c 'echo 17 > /sys/class/gpio/export; echo in > /sys/class/gpio/gpio17/direction; cat /sys/class/gpio/gpio17/value'
```

```bash
# 7. now the service layer, on Raspberry Pi OS, mock-free
export PLUGNODE_CONF=$PWD/board/plugnode/rootfs-overlay/etc/plugnode/sensord.conf
export PLUGNODE_STATE_DIR=/tmp/plugnode
export PLUGNODE_REGISTRY=$PWD/board/plugnode/rootfs-overlay/etc/plugnode/sensors.json

sudo -E python3 board/plugnode/rootfs-overlay/opt/plugnode/sensord.py --check
sudo -E python3 board/plugnode/rootfs-overlay/opt/plugnode/sensorctl.py read dht11-1
sudo -E python3 board/plugnode/rootfs-overlay/opt/plugnode/sensorctl.py read pir-1
```

Expected: `temperature 27.0 C` / `humidity 61.0 %`, and `motion 1 bool` when you
are in front of the PIR.

```bash
# 8. run the service and watch the real event stream
sudo -E python3 board/plugnode/rootfs-overlay/opt/plugnode/sensord.py --foreground &
sudo -E python3 board/plugnode/rootfs-overlay/opt/plugnode/sensorctl.py watch
# in another shell:  sudo -E ... sensorctl.py status
```

Expected: `event: reading` lines every 5 s from `dht11-1`, and a `motion`
rising/falling pair from `pir-1` when you move. `status` shows
`dht11-1 dht11 4 ready helper` and `pir-1 pir 17 ready sysfs` (or `gpiod`).

---

## D. Hardware — on the PlugNode Linux image (after member 1's rebuild)

```bash
./tools/preflight.sh                     # must be all [ OK ]
/etc/init.d/S51sensord status             # sensord is running (pid N)
sensorctl.py validate
sensorctl.py status
sensorctl.py read dht11-1
logread | grep -i sensord | tail -20
cat /run/plugnode/status.json
```

---

## E. Failure tests (these are the graded ones — record the output)

| # | Do this | Expect | Evidence to keep |
|---|---|---|---|
| 1 | Unplug the DHT11 DATA wire while running | `read_failed` error event → state `degraded`; retries at 2 s, 4 s, 8 s… capped 60 s; PIR keeps publishing | `sensorctl status` screenshot + log lines |
| 2 | Plug DATA back in | next retry → `status: ready`, readings resume, **no reboot** | log line `initialised on gpio4 using helper` + `status ready` |
| 3 | `sudo kill -9 $(pidof sensord.py)` | supervisor restarts it within ~5 s; both sensors ready again | `logread \| grep sensord-sup` |
| 4 | Put an invalid pin (e.g. `99`) in `sensors.json`, then `/etc/init.d/S51sensord reload` | reload **refused**, service keeps running, log explains | log + `sensorctl status` still ready |
| 5 | Add a second entry with `"enabled": false`, reload | accepted, disabled sensor not started | `sensorctl validate` output |
| 6 | Disconnect the laptop hotspot | sensor events keep flowing into the socket; only M4's publishing stops | proves M2 is network-independent |
| 7 | Cover the DHT11 / breathe on it | temperature / humidity change within one poll interval | two `watch` lines |

Automated equivalents already exist: `tests/member2/test_service.py`
(`test_read_failures_then_recovery`, `test_a_dead_sensor_does_not_stop_the_healthy_one`,
`test_broken_registry_does_not_replace_a_running_one`, `test_reload_picks_up_a_new_sensor`).

---

## F. If something fails

| Symptom | Fix |
|---|---|
| `[FAIL] python3 not found` | the image is missing `BR2_PACKAGE_PYTHON3` |
| `[WARN] not installed at /opt/plugnode/bin/dht11_read` | on RPi OS: `make -C board/plugnode/src && sudo cp ... /opt/plugnode/bin/`; on the image: `BR2_ROOTFS_POST_BUILD_SCRIPT` not set (PUSH-GUIDE §3) |
| `[WARN] no /dev/gpiochip*` | libgpiod tools absent — harmless, the sysfs backend is used instead |
| `DHT11 helper ... missing`, but it exists | not executable → `chmod +x`, or the registry points elsewhere (`options.helper_path`) |
| `timeout` on every DHT11 read | pull-up / 3V3 / GND / wrong physical pin. Verify with `dht11_read --gpio 4 --raw` before blaming the service |
| `checksum` errors | long or noisy wires; read interval < 1 s; sensor too close to heat |
| PIR never triggers | warm-up (wait 60 s), jumper/potentiometers, `active_high` in `sensors.json` |
| `gpioget: error: ... busy` | something else owns the pin — `cat /sys/kernel/debug/gpio` |
| `permission denied` on GPIO | run with `sudo` (or add the user to the `gpio` group and adjust `SENSORD_RUNAS`) |
| `no status file at /run/plugnode/status.json` | service not running, or `/run` not writable (read-only rootfs → the init script mounts tmpfs) |
| socket consumer cannot connect | wrong `socket_path`, or user not in the socket's group (`0660`) |

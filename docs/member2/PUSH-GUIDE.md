# Member 2 — push guide (50 minutes, start to finish)

You are pushing onto the repository after member 1 has finished the image.
Nothing here deletes or rewrites her work: every file below is either new or a
one-line addition to a file she owns, and those two additions are called out
explicitly.

## 1. Copy the files into your clone

From the delivered tree, copy these paths into `PlugNode-Linux/`:

```text
board/plugnode/post-build.sh
board/plugnode/src/                       (new directory)
board/plugnode/overlays/                  (new directory)
board/plugnode/linux-plugnode-m2.fragment
board/plugnode/buildroot-plugnode-m2.fragment
board/plugnode/rootfs-overlay/etc/init.d/S51sensord
board/plugnode/rootfs-overlay/etc/plugnode/          (new directory)
board/plugnode/rootfs-overlay/etc/systemd/system/plugnode-sensord.service
board/plugnode/rootfs-overlay/opt/plugnode/          (already exists, add contents)
docs/member2/                             (new directory)
tests/member2/                            (new directory)
tools/                                    (new directory)
```

Keep the executable bits:

```sh
chmod +x board/plugnode/post-build.sh \
         board/plugnode/rootfs-overlay/opt/plugnode/sensord.py \
         board/plugnode/rootfs-overlay/opt/plugnode/sensorctl.py \
         board/plugnode/rootfs-overlay/opt/plugnode/supervise.sh \
         board/plugnode/rootfs-overlay/etc/init.d/S51sensord \
         tests/member2/run_tests.sh \
         tests/member2/fixtures/fake_dht11_helper \
         tools/*.sh tools/*.py
```

## 2. Verify before committing

```sh
./tests/member2/run_tests.sh            # 62 tests + C decoder self-test
./tools/demo_laptop.sh                  # full module with mock sensors
python3 board/plugnode/rootfs-overlay/opt/plugnode/sensord.py --check \
    --registry board/plugnode/rootfs-overlay/etc/plugnode/sensors.json
```

All three must pass. This is also the evidence for the "test suite" part of
your individual deliverable.

## 3. Two additions for member 1 (ask her / do it in a separate commit)

**a. `configs/plugnode_rpi4_defconfig`** — add:

```text
BR2_PACKAGE_PYTHON3=y
BR2_PACKAGE_LIBGPIOD=y
BR2_PACKAGE_LIBGPIOD_TOOLS=y
BR2_PACKAGE_PYTHON3_SSL=y
BR2_ROOTFS_POST_BUILD_SCRIPT="$(BR2_EXTERNAL_PLUGNODE_PATH)/board/plugnode/post-build.sh"
```

(full rationale: `board/plugnode/buildroot-plugnode-m2.fragment`)

**b. kernel fragment list** — add `board/plugnode/linux-plugnode-m2.fragment`
next to her existing one:

```text
BR2_LINUX_KERNEL_CONFIG_FRAGMENT_FILES="$(BR2_EXTERNAL_PLUGNODE_PATH)/board/plugnode/linux-plugnode.fragment \
                                         $(BR2_EXTERNAL_PLUGNODE_PATH)/board/plugnode/linux-plugnode-m2.fragment"
```

If `build.sh` does not set `BR2_EXTERNAL_PLUGNODE_PATH`, use the same style of
absolute/relative path that `BR2_ROOTFS_OVERLAY` already uses in her defconfig.

If the defconfig must not be touched at all, the fallback is to call
`board/plugnode/post-build.sh` from `build.sh` after the Buildroot build with
`TARGET_DIR` and `HOST_DIR` exported — the script works either way.

## 4. Commit

```sh
git add board/plugnode docs/member2 tests/member2 tools
git commit -m "member2: sensor management service (DHT11 + PIR, registry, recovery)

- registry-driven sensor management: /etc/plugnode/sensors.json + validation
- DHT11 via C timing helper (sysfs GPIO, SCHED_FIFO) or in-kernel IIO driver
- PIR driver with warm-up, edge detection and hold/debounce state machine
- per-sensor workers, exponential-backoff init retries, degraded->ready recovery
- plugnode.event.v1 JSON events over a UNIX socket (M4) and/or JSONL file (M3)
- BusyBox init script S51sensord + respawn supervisor + systemd unit fallback
- atomic status.json, syslog logging, SIGHUP registry reload
- docs/member2 (design, interface contract, test report) and tests/member2 (62 tests)"
git push origin <your-branch>
```

## 5. What member 3 and member 4 will touch (do not pre-empt it)

They extend downstream: M3 owns the persistent queue + read-only rootfs
`/data`, M4 owns the MQTT bridge, dashboard and benchmarks. Give them
`docs/member2/INTERFACE.md` as the starting point — the socket, the event
schema and `status.json` are stable. Ask them to run
`./tests/member2/run_tests.sh` before they push, so the sensor layer keeps
working.

## 6. If the image build or the first boot fails

| Build/boot symptom | Fix |
|---|---|
| Buildroot build error mentioning `post-build.sh` | the path in `BR2_ROOTFS_POST_BUILD_SCRIPT` is wrong; print it with `make printvars VARS=BR2_ROOTFS_POST_BUILD_SCRIPT` |
| `WARNING: cross compiler not found` in the build log | `HOST_DIR` not exported to the script; the service still runs with `backend: "iio"` or `"mock"`, but the DHT11 needs the helper |
| Boot log: `sensord: sensor registry invalid` | check the JSON syntax; `sensorctl.py validate` shows the exact message |
| Boot log: `DHT11 helper ... missing` | `BR2_PACKAGE_PYTHON3` or the post-build hook missing; verify with `ls -l /opt/plugnode/bin/` |
| `gpioget not found` | `BR2_PACKAGE_LIBGPIOD_TOOLS` missing (only affects the `gpiod` backend; sysfs works without it) |
| `sysfs GPIO interface missing` | `CONFIG_GPIO_SYSFS` missing from the kernel fragment |
| `/run` not writable | `S51sensord` mounts a tmpfs on `/run`; if it fails, run as root and check `mount` output |
| DHT11 always timeout on hardware | 10 kΩ pull-up on the data line, solid ground, short wires — see README §10 |

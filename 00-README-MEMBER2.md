# PlugNode Linux — Member 2 deliverable (Device Management & OS Services)

## Install into your clone (one command)
    cd member2-plugnode
    ./tools/install-into-repo.sh ~/sonali/projects/OS_PlugNode-Linux
It only adds files; `board/plugnode/{config.txt,cmdline.txt}`, `build.sh` and
member 1's `docs/` stay untouched.

Or by hand: copy `board/`, `docs/`, `tests/`, `tools/` into your clone.
Nothing here overwrites member 1's files; two small additions to her defconfig
are listed in `docs/member2/PUSH-GUIDE.md` §3.

## Verify (no hardware needed, ~30 s)
    ./tools/preflight.sh              # environment + config readiness check
    ./tests/member2/run_tests.sh      # 62 tests + C decoder self-test
    ./tools/demo_laptop.sh            # full pipeline with mock sensors

## Read, in this order
    docs/member2/TESTING-NOW.md       how to test (laptop, then Pi), step by step
    docs/member2/wiring.svg           wiring diagram (open in a browser)
    docs/member2/PUSH-GUIDE.md        what to copy, what to ask member 1, commit message
    docs/member2/README.md            design, wiring, OS concepts, viva Q&A
    docs/member2/INTERFACE.md         contract for members 3 and 4 (socket, events, status.json)
    docs/member2/TEST-REPORT.md       test matrix + on-hardware test steps H1-H12

## One-line summary of the module
A registry-driven sensor-management service: DHT11 (C timing helper or kernel
IIO driver) + PIR (edge/hold state machine) -> plugnode.event.v1 JSON -> UNIX
socket (member 4) / JSONL file (member 3), with per-sensor retries, exponential
backoff, degraded->ready recovery, supervisor restart, SIGHUP reload and an
atomic status.json — started at boot by /etc/init.d/S51sensord.

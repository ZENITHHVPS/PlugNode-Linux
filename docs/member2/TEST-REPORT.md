# Member 2 — test report

Reproduce everything below with:

```sh
./tests/member2/run_tests.sh
```

## 1. Automated results (run on the development machine, no hardware)

| Suite | Tests | Result | Time |
|---|---|---|---|
| `test_registry.py` — registry validation, defaults, capability matrix, shipped registry | 16 | **pass** | 0.00 s |
| `test_events.py` — schema, sequence, timestamps, unsynced-clock flag, validator | 8 | **pass** | 0.00 s |
| `test_drivers.py` — DHT11 helper/IIO/mock backends, PIR edge/hold/warm-up logic | 17 | **pass** | 0.05 s |
| `test_sinks.py` — socket broadcast, file rotation, guarded/multi sink, config | 12 | **pass** | 2.01 s |
| `test_service.py` — end-to-end service, failure, recovery, reload, health | 9 | **pass** | 13.77 s |
| `dht11_read --selftest` — decoder, threshold, checksum, range rejection | 4 checks | **pass** | <0.01 s |
| **Total** | **62 + 4** | **all pass** | ~16 s |

`dht11_read --selftest` output:

```text
selftest: nominal frame           ok (27.0 C, 61.0 %RH)
selftest: threshold boundary      ok (decoded, checksum rejected)
selftest: corrupt checksum        ok (rejected)
selftest: out-of-range frame      ok (rejected)
selftest: PASSED (0 failure(s))
```

## 2. Behavioural test matrix (functional requirements)

| # | Requirement | Test | Result |
|---|---|---|---|
| F1 | Registry accepts both supported sensors and fills defaults | `test_valid_registry_is_accepted`, `test_defaults_are_filled_in` | pass |
| F2 | Wrong pin / duplicate pin / unknown type / bad interval rejected at start-up | `test_duplicate_gpio_is_rejected`, `test_pin_outside_header_is_rejected`, `test_unknown_type_is_rejected`, `test_interval_below_the_sensor_minimum_is_rejected` | pass |
| F3 | Pins normally used by UART/I²C produce a warning, not a failure | `test_reserved_pin_produces_a_warning_not_an_error` | pass |
| F4 | DHT11 temperature + humidity published as separate standardised events | `test_both_sensors_publish_and_status_is_written` | pass |
| F5 | PIR rising edge produces exactly one motion event; hold delays the clear | `test_rising_edge_emits_one_motion_event`, `test_falling_edge_after_hold_time`, `test_hold_time_delays_the_clear_event` | pass |
| F6 | PIR warm-up suppresses start-up noise | `test_warmup_suppresses_noise` | pass |
| F7 | Every published event satisfies the shared schema | `test_every_event_matches_the_shared_contract` | pass |
| F8 | Second sensor keeps working while the first fails to initialise | `test_a_dead_sensor_does_not_stop_the_healthy_one` | pass |
| F9 | Read failure → error event → degraded → recovery after the sensor returns | `test_read_failures_then_recovery` | pass |
| F10 | Retry uses backoff and never gives up (no reboot needed) | `test_a_dead_sensor_does_not_stop_the_healthy_one` (≥2 retries observed within 10 s) | pass |
| F11 | Broken registry on reload does not replace the running configuration | `test_broken_registry_does_not_replace_a_running_one` | pass |
| F12 | Reload picks up a newly added sensor without a restart | `test_reload_picks_up_a_new_sensor` | pass |
| F13 | Invalid registry refuses to start with a clear error | `test_invalid_registry_refuses_to_start` | pass |
| F14 | Event delivery works to an external consumer over the UNIX socket | `test_socket_sink_feeds_a_consumer`, `test_event_reaches_a_connected_consumer` | pass |
| F15 | Missing consumer is not an error and is counted | `test_no_consumer_is_not_an_error` | pass |
| F16 | Delivery failure never propagates into the sensor loop | `test_guarded_sink_swallows_failures`, `test_multi_sink_keeps_delivering_when_one_child_fails` | pass |
| F17 | `status.json` is written and reports per-sensor state/counters | `test_both_sensors_publish_and_status_is_written`, `test_health_report` | pass |
| F18 | Shipped `sensors.json` and `sensord.conf` are valid | `test_shipped_registry_is_valid`, `sensord.py --check` | pass |
| F19 | IIO (kernel driver) backend reads temperature/humidity and reports errors | `test_iio_backend_reads_the_kernel_driver`, `test_iio_read_error_is_a_read_error` | pass |
| F20 | Helper backend surfaces the C helper's failure modes correctly | `test_helper_backend_reports_failure`, `test_helper_backend_missing_binary_fails_at_init` | pass |

## 3. Demonstration run (`tools/demo_laptop.sh`, mock hardware)

```text
device plugnode-demo   pid 2138   uptime 11.0s   sink multi:socket+file
SENSOR       TYPE   GPIO STATE     BACKEND  OK     FAIL   LAST
dht11-1      dht11  4    ready     mock     6      0      humidity=58.0,temperature=30.5
pir-1        pir    17   ready     mock     55     0      motion=0

events received: 12
  dht11-1      humidity     5
  dht11-1      temperature  5
  pir-1        motion       2
```

## 4. Tests to run on the actual hardware (fill in during the demo)

| # | Procedure | Pass criterion | Observed |
|---|---|---|---|
| H1 | Boot the image with both sensors wired | `S51sensord status` → running; log shows `dht11-1 ... initialised on gpio4 using helper` and `pir-1 ... initialised on gpio17` | |
| H2 | `sensorctl.py read dht11-1` with a hand over the sensor | temperature rises within 2 s; humidity plausible | |
| H3 | Breathe on the DHT11 | humidity rises | |
| H4 | Wave a hand in front of the PIR | one `motion=1` event, then `motion=0` after `hold_s` | |
| H5 | Unplug the DHT11 data wire while running | `read_failed` → `degraded`; PIR keeps working; retries at 2/4/8 s | |
| H6 | Plug it back | `status: ready` event; readings resume, no reboot | |
| H7 | `kill -9 $(pidof sensord.py)` | restarted within ~5 s by the supervisor; both sensors ready again | |
| H8 | Edit a pin to an invalid value, `S51sensord reload` | reload refused, log explains, service keeps running | |
| H9 | Add a second registry entry (disabled duplicate), `reload` | accepted, disabled sensor not started | |
| H10 | Reboot, measure first-reading time | record timestamp for member 4's boot-time table | |
| H11 | `ps -o rss,nlwp -C python3` while idle and while busy | record RSS/threads for member 4's RAM table | |
| H12 | Consumer connected vs not | `status.json.sink.dropped_no_consumer` increments only when no consumer | |

Record the H10/H11/H12 numbers in member 4's benchmark report; they are the
sensor-service share of PlugNode's footprint.

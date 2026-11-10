# Interface contract — what members 3 and 4 consume

Everything below is stable from the moment member 2 pushes. Members 3 and 4
add code *downstream* of these two artifacts; they do not need to change
anything in `opt/plugnode/plugnode/`.

Two integration points:

1. the **event stream** — newline-delimited JSON on a UNIX socket;
2. the **status snapshot** — `state_dir/status.json`.

---

## 1. Event stream (sensor service → MQTT bridge / queue)

* Endpoint: `/run/plugnode/events.sock` (`sink.socket_path`, configurable)
* Protocol: `SOCK_STREAM`, one JSON object per line, service is the **server**,
  consumers connect and read. Multiple consumers may be connected at once; if
  nobody is connected the event is dropped (and counted in `status.json` as
  `dropped_no_consumer`) — the sensor service always keeps running.
* Socket mode `0660`. Add the consumer's user to the group, or relax it in
  `S51sensord`/`sensord.conf` if member 3 changes ownership.
* Starting point for a consumer: `tools/consume_events.py` (connect, read
  lines, hand each dict to a callback). Copy that pattern for the bridge.

### Envelope

```json
{
  "schema": "plugnode.event.v1",
  "event": "reading",
  "device_id": "plugnode-01",
  "sensor_id": "dht11-1",
  "sensor_type": "dht11",
  "gpio": 4,
  "metric": "temperature",
  "value": 27.4,
  "unit": "C",
  "ts": "2026-11-10T09:15:00.123Z",
  "ts_source": "wall",
  "uptime_s": 312.44,
  "seq": 41
}
```

`event` is one of:

| `event` | Extra keys | Meaning |
|---|---|---|
| `reading` | `metric`, `value`, `unit` | a measurement (`temperature`/`humidity`) |
| `motion` | `metric: "motion"`, `value: 1/0`, `unit: "bool"`, `edge` (`rising`/`falling`/`repeat`), `event_count`, `hold_s` (falling only) | PIR transition |
| `error` | `code` (`init_failed`, `read_failed`), `message`, `attempt`/`consecutive_failures` | the sensor failed |
| `status` | `state` (`ready`/`degraded`), `reason`, optional `backend`, `action`; with `sensor_id: null` and `state: "heartbeat"` it is the service heartbeat | lifecycle |

Notes for consumers:

* `ts` is UTC ISO-8601 with milliseconds. A Pi has no RTC: until NTP syncs,
  `ts_source` is `"unsynced"` and `ts` starts at 1970 — use `uptime_s` if you
  need correct ordering before the first sync (relevant to member 4's
  dashboard and to member 3's queue replay ordering).
* `seq` is a per-process monotonic counter — useful to detect gaps after a
  restart (it resets to 1).
* Values are already rounded: temperature/humidity to 0.1, motion to 0/1.
* The event is self-contained: no lookups needed to publish or store it.

### Suggested MQTT mapping (member 4 owns the final topics)

`plugnode/<device_id>/sensor/<sensor_id>/<metric>` — configured in
`sensord.conf` as `sink.mqtt_topic` if the direct `sink=mqtt` path is used:

```
plugnode/plugnode-01/sensor/dht11-1/temperature   27.4
plugnode/plugnode-01/sensor/dht11-1/humidity      61.0
plugnode/plugnode-01/sensor/pir-1/motion          1
plugnode/plugnode-01/service/status               <error/status envelope>
```

Payload = the whole envelope (retain `event`/`metric`/`unit`/`ts` so the
dashboard does not have to guess from the topic).

## 2. Status snapshot (`/run/plugnode/status.json`)

Rewritten every `status_interval_s` (default 5 s) **atomically**.

```json
{
  "status_version": 1,
  "device_id": "plugnode-01",
  "service": "sensord",
  "service_version": "1.0.0",
  "pid": 512,
  "uptime_s": 812.4,
  "updated": "2026-11-10T09:15:00Z",
  "sensors": [
    {"id": "dht11-1", "type": "dht11", "gpio": 4, "backend": "helper",
     "state": "ready", "reads_ok": 162, "reads_failed": 2,
     "init_attempts": 1, "consecutive_failures": 0,
     "last_values": {"temperature": 27.4, "humidity": 61.0},
     "last_value": 61.0, "last_ts": "2026-11-10T09:14:58Z",
     "last_error": null, "next_retry_in_s": null}
  ],
  "sink": {"kind": "socket", "delivered": 320, "delivery_errors": 0,
           "clients_connected": 1, "dropped_no_consumer": 0}
}
```

The dashboard should treat this file as *read-only monitoring data* and the
event stream as *the data source for charts*; `state`/`reads_failed` is also
what member 4 should quote in the benchmark report.

## 3. Where member 3's persistent queue plugs in

Two equivalent placements — pick one, they do not conflict:

* **In the bridge (recommended).** M4's bridge consumes the socket and, when
  the broker is unreachable, hands each event to M3's queue (SQLite or
  spooled JSONL) instead of publishing; on reconnect it drains the queue.
  The sensor service needs no change and nothing is lost while the socket has
  a consumer.
* **As an extra sink.** `sink.also = file` already appends every event to
  `/var/log/plugnode/events.jsonl` (rotating, NLJSON). M3's writer can tail
  that file. Only do this if the file lives on writable storage — on the
  read-only image point `sink.file_path` at `/data/…` (M3's writable
  partition), not at `/var/log`.

Neither placement needs a code change in member 2's module; both are config
or downstream-service work.

## 4. Config keys members 3/4 may touch

`/etc/plugnode/sensord.conf`

| Key | Effect |
|---|---|
| `sensord.device_id` | identity stamped in every event and status |
| `sensord.state_dir` | where `status.json` + socket live (must be writable) |
| `sensord.heartbeat_s` | heartbeat event interval (0 = off) |
| `sink.kind` | `socket` (default), `file`, `stdio`, `mqtt`, `null` |
| `sink.also` | comma-separated extra sinks, e.g. `file` |
| `sink.socket_path` | IPC endpoint path |
| `sink.mqtt_*` | broker host/port/topic/qos/TLS CA if `sink.kind=mqtt` |

Environment overrides (used by `S51sensord`, tests, benchmarks):
`PLUGNODE_CONF`, `PLUGNODE_DEVICE_ID`, `PLUGNODE_STATE_DIR`, `PLUGNODE_SINK`,
`PLUGNODE_SOCKET_PATH`, `PLUGNODE_MQTT_HOST`, `PLUGNODE_MQTT_CA_FILE`,
`PLUGNODE_LOG_LEVEL`, `PLUGNODE_MOCK_FILE`.

**Do not change** `registry.py`, `drivers/*`, `service.py` — extend instead
(new sensor type = new driver class + registry entry). If something must
change, ping member 2 so the tests keep passing.

## 5. Regression checklist before you push

```sh
./tests/member2/run_tests.sh            # must stay green (62 tests + C self-test)
python3 opt/plugnode/sensord.py --check # config/registry still valid
tools/consume_events.py --stats         # your consumer still parses every event
```

If your change alters an event field, update `plugnode/events.py`
(`validate_event`) and this document in the same commit — the schema is the
contract, and the dashboard, the queue and the benchmark scripts all rely on it.

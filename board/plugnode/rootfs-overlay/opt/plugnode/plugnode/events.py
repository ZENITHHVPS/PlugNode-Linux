"""Standardised PlugNode event schema.

Every measurement, motion transition and error leaves the sensor service as
one JSON object with the same envelope, so the MQTT bridge (member 4), the
persistent queue (member 3) and the dashboard all consume one contract.

    {
      "schema":      "plugnode.event.v1",
      "event":       "reading" | "motion" | "error" | "status",
      "device_id":   "plugnode-01",
      "sensor_id":   "dht11-1",
      "sensor_type": "dht11",
      "gpio":        4,
      "metric":      "temperature",          # reading/motion only
      "value":       27.0,                   # reading/motion only
      "unit":        "C",                    # reading/motion only
      "ts":          "2026-11-10T09:15:00.123Z",
      "ts_source":   "wall" | "unsynced",    # Pi has no RTC
      "uptime_s":    312.44,
      "seq":         41
    }

Error events carry "code" and "message" instead of metric/value/unit.
Status events carry "state" and an optional "detail".
"""

import threading
import time

SCHEMA = "plugnode.event.v1"

#: A Raspberry Pi has no RTC.  If NTP has not synchronised yet the wall clock
#: starts in 1970, so anything before this year is flagged as "unsynced" and
#: consumers should prefer uptime_s until the first successful NTP sync.
CLOCK_SANE_YEAR = 2024

_REQUIRED_COMMON = ("schema", "event", "device_id", "ts", "ts_source",
                    "uptime_s", "seq")


def _iso_utc(epoch_seconds):
    tm = time.gmtime(epoch_seconds)
    millis = int(epoch_seconds * 1000) % 1000
    return time.strftime("%Y-%m-%dT%H:%M:%S", tm) + ".%03dZ" % millis


class EventFactory:
    """Builds schema-conformant events and hands out a monotonic sequence."""

    def __init__(self, device_id, clock=None):
        self.device_id = device_id
        self._clock = clock or time.time          # injectable for tests
        self._seq = 0
        self._lock = threading.Lock()
        self._boot_mono = time.monotonic()

    def _next_seq(self):
        with self._lock:
            self._seq += 1
            return self._seq

    def _base(self, event, sensor=None):
        now = self._clock()
        sane = time.gmtime(now).tm_year >= CLOCK_SANE_YEAR
        ev = {
            "schema": SCHEMA,
            "event": event,
            "device_id": self.device_id,
            "ts": _iso_utc(now),
            "ts_source": "wall" if sane else "unsynced",
            "uptime_s": round(time.monotonic() - self._boot_mono, 3),
            "seq": self._next_seq(),
        }
        if sensor is not None:
            ev["sensor_id"] = sensor["id"]
            ev["sensor_type"] = sensor["type"]
            if sensor.get("gpio") is not None:
                ev["gpio"] = sensor["gpio"]
        return ev

    # -- event builders --------------------------------------------------

    def reading(self, sensor, metric, value, unit, extra=None):
        ev = self._base("reading", sensor)
        ev["metric"] = metric
        ev["value"] = value
        ev["unit"] = unit
        if extra:
            ev.update(extra)
        return ev

    def motion(self, sensor, active, extra=None):
        ev = self._base("motion", sensor)
        ev["metric"] = "motion"
        ev["value"] = 1 if active else 0
        ev["unit"] = "bool"
        if extra:
            ev.update(extra)
        return ev

    def error(self, sensor, code, message, extra=None):
        ev = self._base("error", sensor)
        ev["code"] = code
        ev["message"] = message
        if extra:
            ev.update(extra)
        return ev

    def status(self, sensor, state, detail=None):
        ev = self._base("status", sensor)
        ev["state"] = state
        if detail:
            ev["detail"] = detail
        return ev


def validate_event(ev):
    """Return a list of contract violations (empty list means valid).

    Used by our tests and by members 3/4 to check their consumers.
    """
    problems = []
    for key in _REQUIRED_COMMON:
        if key not in ev:
            problems.append("missing key: %s" % key)
    if ev.get("schema") != SCHEMA:
        problems.append("schema is not %s" % SCHEMA)
    if ev.get("event") not in ("reading", "motion", "error", "status"):
        problems.append("unknown event type: %r" % ev.get("event"))
    if ev.get("event") in ("reading", "motion"):
        for key in ("sensor_id", "sensor_type", "metric", "value", "unit"):
            if key not in ev:
                problems.append("missing key: %s" % key)
        if not isinstance(ev.get("value"), (int, float)):
            problems.append("value is not numeric")
    if ev.get("event") == "error":
        for key in ("sensor_id", "code", "message"):
            if key not in ev:
                problems.append("missing key: %s" % key)
    return problems

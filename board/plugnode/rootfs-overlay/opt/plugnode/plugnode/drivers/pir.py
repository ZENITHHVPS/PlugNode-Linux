"""PIR motion sensor driver.

The PIR module drives its output high while it detects movement.  Raw line
values are not events, so this driver adds the state machine the pipeline
needs:

  * warm-up window: a PIR needs 30-60 s to stabilise after power-up, readings
    during that window are suppressed instead of being published as noise;
  * debounce / hold: after the line drops the driver keeps reporting motion
    until ``hold_s`` has elapsed, so a short pulse still becomes one clean
    event instead of a flood;
  * edge detection: an event is produced on the rising edge, on the falling
    edge after the hold time, and optionally repeated every ``repeat_s``
    while motion continues.
"""

import time

from ..errors import SensorInitError, SensorReadError
from ..gpio import open_line
from .base import SensorDriver, mock_snapshot


class PirDriver(SensorDriver):
    type_name = "pir"

    def __init__(self, spec, logger=None, state_dir=None):
        SensorDriver.__init__(self, spec, logger, state_dir)
        options = spec.get("options", {})
        self.active_high = bool(options.get("active_high", True))
        self.hold_s = float(options.get("hold_s", 3.0))
        self.repeat_s = float(options.get("repeat_s", 0.0))
        self.warmup_s = float(options.get("warmup_s", 30.0))
        self.chip = options.get("chip", "gpiochip0")
        self._mock_sequence = options.get("mock_sequence")
        self._static_mock = int(options.get("mock", 0))
        self._line = None
        self._active = False
        self._last_active = 0.0
        self._last_report = 0.0
        self._ready_at = 0.0
        self.event_count = 0
        self.suppressed = 0

    # -- lifecycle -------------------------------------------------------

    def probe(self):
        if self._line is not None:
            self.close()
        values = self._mock_sequence if self._mock_sequence is not None \
            else self._static_mock
        try:
            self._line = open_line(self.spec["gpio"],
                                   backend=self.spec["backend"],
                                   chip=self.chip,
                                   active_low=not self.active_high,
                                   mock_values=values,
                                   logger=self.log)
        except Exception as exc:                    # GpioError and friends
            raise SensorInitError("cannot open gpio%d for PIR: %s"
                                  % (self.spec["gpio"], exc))

        self.backend_used = "mock" if self._line.backend == "mock" \
            else self._line.describe()
        self._ready_at = time.monotonic() + self.warmup_s
        self._active = False
        self._last_active = 0.0
        self._last_report = 0.0
        if self.log and self.warmup_s:
            self.log.info("PIR on gpio%d warming up for %.0fs",
                          self.spec["gpio"], self.warmup_s)

    def close(self):
        if self._line is not None:
            self._line.close()
            self._line = None

    # -- sampling --------------------------------------------------------

    def _line_value(self):
        """Raw line value, with an optional mock override from mock.json."""
        override = mock_snapshot(self.spec, self.state_dir)
        if "value" in override:
            try:
                return int(override["value"])
            except (TypeError, ValueError):
                raise SensorReadError("mock 'value' must be 0 or 1")
        try:
            return int(self._line.read())
        except Exception as exc:
            raise SensorReadError("PIR read failed on gpio%d: %s"
                                  % (self.spec["gpio"], exc))

    def read(self):
        """Sample the line and return zero or more motion events."""
        now = time.monotonic()
        active = bool(self._line_value())

        if now < self._ready_at:
            self.suppressed += 1
            if active:
                self._last_active = max(self._last_active, now)
            return []

        readings = []
        if active:
            self._last_active = now
            if not self._active:
                self._active = True
                self.event_count += 1
                self._last_report = now
                readings.append(self._reading(
                    "motion", 1, "bool",
                    {"edge": "rising", "event_count": self.event_count}))
            elif self.repeat_s > 0 and (now - self._last_report) >= self.repeat_s:
                self._last_report = now
                readings.append(self._reading(
                    "motion", 1, "bool",
                    {"edge": "repeat", "event_count": self.event_count}))
        elif self._active and (now - self._last_active) >= self.hold_s:
            self._active = False
            self._last_report = now
            readings.append(self._reading(
                "motion", 0, "bool",
                {"edge": "falling",
                 "event_count": self.event_count,
                 "hold_s": self.hold_s}))
        return readings

    def status_extra(self):
        return {"motion_active": self._active,
                "motion_events": self.event_count}

"""The supported-device registry.

The registry is the single source of truth for "which sensors does this
gateway know about, and on which GPIO pins do they live".  It is data
(/etc/plugnode/sensors.json), not code, so adding a sensor is an edit to a
JSON file plus a reboot - no rebuild of the image.

Because the DHT11 and the PIR sensor are both plain GPIO devices there is no
bus to scan: the registry is what turns a *configured* connection into an
*initialised* device.  Validation is strict and happens at start-up, so a
typo in a pin number is reported in the log instead of silently reading the
wrong line.
"""

import json
import os

from .errors import RegistryError

#: BCM numbers that can actually be reached on the 40-pin header of a Pi 4.
HEADER_PINS = frozenset(range(2, 28))

#: Pins that are electrically valid but normally already taken.
PIN_NOTES = {
    0: "ID_SD, HAT EEPROM (do not use)",
    1: "ID_SC, HAT EEPROM (do not use)",
    2: "I2C1 SDA",
    3: "I2C1 SCL",
    7: "SPI0 CS1",
    8: "SPI0 CS0",
    9: "SPI0 MISO",
    10: "SPI0 MOSI",
    11: "SPI0 SCLK",
    14: "UART0 TXD (serial console on a default image)",
    15: "UART0 RXD (serial console on a default image)",
    18: "PCM_CLK / PWM0",
}

#: What the platform supports.  Extending PlugNode to a new sensor means
#: adding an entry here plus a driver class - that is the extension point.
SUPPORTED = {
    "dht11": {
        "description": "DHT11 temperature and humidity, single-wire GPIO",
        "interface": "single-wire (host-timed, needs a native helper)",
        "metrics": [("temperature", "C"), ("humidity", "%")],
        "backends": ["auto", "helper", "iio", "mock"],
        "default_backend": "auto",
        "min_interval_s": 2.0,
        "default_interval_s": 5.0,
        "default_options": {
            "helper_path": "/opt/plugnode/bin/dht11_read",
            "iio_device_name": "dht11",
            "helper_retries": 3,
            "helper_retry_delay_ms": 1100,
            "helper_timeout_s": 12,
        },
    },
    "pir": {
        "description": "PIR motion detector, digital GPIO output",
        "interface": "digital input",
        "metrics": [("motion", "bool")],
        "backends": ["auto", "gpiod", "sysfs", "mock"],
        "default_backend": "auto",
        "min_interval_s": 0.05,
        "default_interval_s": 0.2,
        "default_options": {
            "active_high": True,
            "hold_s": 3.0,
            "repeat_s": 0.0,
            "warmup_s": 30.0,
        },
    },
}

_ID_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789-_")


class SensorSpec(dict):
    """Normalised view of one registry entry (dict so it serialises itself)."""

    @property
    def id(self):
        return self["id"]

    @property
    def type(self):
        return self["type"]

    @property
    def gpio(self):
        return self["gpio"]

    @property
    def backend(self):
        return self["backend"]

    @property
    def interval(self):
        return self["poll_interval_s"]

    @property
    def options(self):
        return self["options"]


def _fail(problems):
    if problems:
        raise RegistryError("; ".join(problems))


def load_registry(path):
    """Read and validate the registry file.  Raises RegistryError."""
    if not os.path.exists(path):
        raise RegistryError("sensor registry %s does not exist" % path)
    try:
        with open(path, "r") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise RegistryError("cannot read %s: %s" % (path, exc))
    registry = build_registry(data, path=path)
    return registry


class Registry(object):
    def __init__(self, sensors, device_id=None, path=None, warnings=None):
        self.sensors = sensors
        self.device_id = device_id
        self.path = path
        self.warnings = warnings or []

    @property
    def enabled(self):
        return [sensor for sensor in self.sensors if sensor["enabled"]]

    def by_id(self, sensor_id):
        for sensor in self.sensors:
            if sensor["id"] == sensor_id:
                return sensor
        return None

    def summary(self):
        return [
            {"id": s["id"], "type": s["type"], "gpio": s["gpio"],
             "backend": s["backend"], "poll_interval_s": s["poll_interval_s"],
             "enabled": s["enabled"]}
            for s in self.sensors
        ]


def build_registry(data, path=None):
    """Validate already-parsed registry data and return a Registry."""
    problems = []
    warnings = []

    if not isinstance(data, dict):
        raise RegistryError("registry root must be a JSON object")
    if "sensors" not in data or not isinstance(data["sensors"], list):
        raise RegistryError("registry needs a 'sensors' list")
    if not data["sensors"]:
        raise RegistryError("registry contains no sensors")

    sensors = []
    used_ids = set()
    used_pins = {}

    for index, raw in enumerate(data["sensors"]):
        where = "sensors[%d]" % index
        if not isinstance(raw, dict):
            problems.append("%s is not an object" % where)
            continue

        sensor_id = str(raw.get("id", "")).strip()
        if not sensor_id:
            problems.append("%s has no id" % where)
            continue
        where = "sensor '%s'" % sensor_id
        if not set(sensor_id) <= _ID_CHARS:
            problems.append("%s: id may only contain a-z, 0-9, '-' and '_'"
                            % where)
        if sensor_id in used_ids:
            problems.append("%s: duplicate id" % where)
            continue
        used_ids.add(sensor_id)

        sensor_type = str(raw.get("type", "")).strip().lower()
        if sensor_type not in SUPPORTED:
            problems.append("%s: unsupported type %r (supported: %s)"
                            % (where, sensor_type,
                               ", ".join(sorted(SUPPORTED))))
            continue
        spec_info = SUPPORTED[sensor_type]

        if "gpio" not in raw:
            problems.append("%s: 'gpio' (BCM pin) is required" % where)
            continue
        try:
            gpio = int(raw["gpio"])
        except (TypeError, ValueError):
            problems.append("%s: gpio must be an integer" % where)
            continue
        if gpio not in HEADER_PINS:
            problems.append("%s: gpio %d is not usable on the 40-pin header "
                            "(allowed: 2-27)" % (where, gpio))
            continue

        backend = str(raw.get("backend") or spec_info["default_backend"]).lower()
        if backend not in spec_info["backends"]:
            problems.append("%s: backend %r not supported for %s (use: %s)"
                            % (where, backend, sensor_type,
                               ", ".join(spec_info["backends"])))
            continue

        enabled = bool(raw.get("enabled", True))

        try:
            interval = float(raw.get("poll_interval_s",
                                     spec_info["default_interval_s"]))
        except (TypeError, ValueError):
            problems.append("%s: poll_interval_s must be a number" % where)
            continue
        if interval < spec_info["min_interval_s"]:
            problems.append(
                "%s: poll_interval_s must be >= %.2fs for a %s"
                % (where, spec_info["min_interval_s"], sensor_type))

        options = dict(spec_info["default_options"])
        extra_options = raw.get("options") or {}
        if not isinstance(extra_options, dict):
            problems.append("%s: options must be an object" % where)
            extra_options = {}
        options.update(extra_options)

        if enabled:
            if gpio in used_pins:
                problems.append("%s: gpio %d already used by sensor '%s'"
                                % (where, gpio, used_pins[gpio]))
            else:
                used_pins[gpio] = sensor_id
            if gpio in PIN_NOTES:
                warnings.append("%s: gpio %d is normally used for %s"
                                % (where, gpio, PIN_NOTES[gpio]))

        sensor = SensorSpec({
            "id": sensor_id,
            "type": sensor_type,
            "gpio": gpio,
            "enabled": enabled,
            "backend": backend,
            "poll_interval_s": interval,
            "retries": int(raw.get("retries", 3)),
            "retry_backoff_s": float(raw.get("retry_backoff_s", 2.0)),
            "max_backoff_s": float(raw.get("max_backoff_s", 60.0)),
            "max_read_failures": int(raw.get("max_read_failures", 3)),
            "options": options,
            "description": raw.get("description", spec_info["description"]),
        })
        sensors.append(sensor)

    _fail(problems)
    if not [s for s in sensors if s["enabled"]]:
        raise RegistryError("registry has no enabled sensors")

    device_id = data.get("device_id")
    return Registry(sensors, device_id=device_id, path=path, warnings=warnings)


def describe_supported():
    """Human readable capability matrix, used by ``sensorctl supported``."""
    lines = []
    for name in sorted(SUPPORTED):
        info = SUPPORTED[name]
        metrics = ", ".join("%s (%s)" % (m, u) for m, u in info["metrics"])
        lines.append("%-6s %s" % (name, info["description"]))
        lines.append("       interface : %s" % info["interface"])
        lines.append("       metrics   : %s" % metrics)
        lines.append("       backends  : %s" % ", ".join(info["backends"]))
        lines.append("       min poll  : %.2fs" % info["min_interval_s"])
    return "\n".join(lines)

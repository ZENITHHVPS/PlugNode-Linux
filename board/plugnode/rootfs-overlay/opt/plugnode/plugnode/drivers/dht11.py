"""DHT11 temperature/humidity driver.

Three backends, all producing the same two metrics:

    helper   /opt/plugnode/bin/dht11_read (C, sysfs GPIO, timing critical)
    iio      the in-kernel IIO dht11 driver, read through /sys/bus/iio
             (needs the device-tree overlay in board/plugnode/overlays)
    mock     values from state_dir/mock.json, for tests and demos

``backend: "auto"`` prefers the helper because it works on any kernel
configuration that has sysfs GPIO, and falls back to IIO when the helper is
not installed in the image.
"""

import glob
import json
import os
import subprocess

from ..errors import SensorInitError, SensorReadError
from .base import SensorDriver, mock_snapshot

IIO_ROOT = "/sys/bus/iio/devices"


class _HelperBackend(object):
    name = "helper"

    def __init__(self, spec, logger=None, state_dir=None):
        self.spec = spec
        self.log = logger
        options = spec.get("options", {})
        self.path = options.get("helper_path", "/opt/plugnode/bin/dht11_read")
        self.retries = int(options.get("helper_retries", 3))
        self.retry_delay_ms = int(options.get("helper_retry_delay_ms", 1100))
        self.timeout = float(options.get("helper_timeout_s", 12))

    def available(self):
        return os.path.isfile(self.path) and os.access(self.path, os.X_OK)

    def probe(self):
        if not self.available():
            raise SensorInitError(
                "DHT11 helper %s is missing or not executable" % self.path)

    def read(self):
        args = [self.path, "--gpio", str(self.spec["gpio"]),
                "--retries", str(self.retries),
                "--retry-delay", str(self.retry_delay_ms), "--quiet"]
        try:
            proc = subprocess.run(args, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE,
                                  timeout=self.timeout)
        except FileNotFoundError:
            raise SensorInitError("DHT11 helper %s not found" % self.path)
        except subprocess.TimeoutExpired:
            raise SensorReadError(
                "DHT11 helper timed out after %.0fs on gpio%d"
                % (self.timeout, self.spec["gpio"]))
        except OSError as exc:
            raise SensorReadError("cannot execute DHT11 helper: %s" % exc)

        payload = _last_json_line(proc.stdout.decode(errors="replace"))
        if payload is None:
            raise SensorReadError(
                "DHT11 helper returned unparsable output on gpio%d (rc=%d)"
                % (self.spec["gpio"], proc.returncode))
        if not payload.get("ok"):
            raise SensorReadError(
                "DHT11 read failed on gpio%d: %s"
                % (self.spec["gpio"], payload.get("error", "unknown")))
        try:
            return (float(payload["temperature_c"]),
                    float(payload["humidity_pct"]))
        except (KeyError, TypeError, ValueError):
            raise SensorReadError("DHT11 helper payload incomplete: %r"
                                  % (payload,))


class _IioBackend(object):
    name = "iio"

    def __init__(self, spec, logger=None, state_dir=None):
        self.spec = spec
        self.log = logger
        self.device_name = spec.get("options", {}).get("iio_device_name",
                                                       "dht11")
        self.device_dir = None

    def _find_device(self):
        for candidate in sorted(glob.glob(os.path.join(IIO_ROOT,
                                                      "iio:device*"))):
            try:
                with open(os.path.join(candidate, "name")) as handle:
                    if handle.read().strip() == self.device_name:
                        return candidate
            except OSError:
                continue
        return None

    def probe(self):
        self.device_dir = self._find_device()
        if not self.device_dir:
            raise SensorInitError(
                "no IIO device named '%s' (load plugnode-dht11.dtbo and "
                "build the kernel with CONFIG_DHT11)" % self.device_name)

    def _read_attr(self, name):
        path = os.path.join(self.device_dir, name)
        try:
            with open(path) as handle:
                return int(handle.read().strip())
        except OSError as exc:
            # the kernel driver returns -EIO when the sensor does not answer
            raise SensorReadError("cannot read %s: %s" % (path, exc))
        except ValueError:
            raise SensorReadError("non-numeric content in %s" % path)

    def read(self):
        if not self.device_dir:
            self.probe()
        temperature = self._read_attr("in_temp_input") / 1000.0
        humidity = self._read_attr("in_humidityrelative_input") / 1000.0
        return temperature, humidity


class _MockBackend(object):
    name = "mock"

    def __init__(self, spec, logger=None, state_dir=None):
        self.spec = spec
        self.state_dir = state_dir
        self.static = spec.get("options", {}).get("mock", {}) or {}
        self.fail_until = int(spec.get("options", {}).get("mock_fail_until", 0))
        self.calls = 0

    def probe(self):
        return True

    def read(self):
        self.calls += 1
        values = mock_snapshot(self.spec, self.state_dir)
        values = dict(self.static, **values)
        if self.calls <= self.fail_until:
            raise SensorReadError("simulated read failure #%d" % self.calls)
        try:
            return (float(values.get("temperature_c", 25.0)),
                    float(values.get("humidity_pct", 50.0)))
        except (TypeError, ValueError):
            raise SensorReadError("mock values are not numeric: %r" % (values,))


def _last_json_line(text):
    for line in reversed([ln.strip() for ln in text.splitlines() if ln.strip()]):
        try:
            return json.loads(line)
        except ValueError:
            continue
    return None


class Dht11Driver(SensorDriver):
    type_name = "dht11"

    def __init__(self, spec, logger=None, state_dir=None):
        SensorDriver.__init__(self, spec, logger, state_dir)
        requested = (spec.get("backend") or "auto").lower()
        backend = None

        if requested in ("helper", "auto"):
            candidate = _HelperBackend(spec, logger, state_dir)
            if candidate.available():
                backend = candidate
            elif requested == "helper":
                raise SensorInitError(
                    "backend 'helper' selected but %s is not executable"
                    % candidate.path)

        if backend is None and requested in ("iio", "auto"):
            candidate = _IioBackend(spec, logger, state_dir)
            if candidate._find_device() or requested == "iio":
                backend = candidate

        if backend is None and requested in ("mock", "auto"):
            if requested == "mock":
                backend = _MockBackend(spec, logger, state_dir)

        if backend is None:
            raise SensorInitError(
                "no usable DHT11 backend (helper binary not installed, no IIO "
                "device, mock not selected)")

        self.backend = backend
        self.backend_used = backend.name

    def probe(self):
        self.backend.probe()

    def read(self):
        temperature, humidity = self.backend.read()
        return [
            self._reading("temperature", round(temperature, 1), "C"),
            self._reading("humidity", round(humidity, 1), "%"),
        ]

    def close(self):
        pass

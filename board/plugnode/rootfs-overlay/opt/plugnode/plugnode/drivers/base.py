"""Sensor driver interface.

A driver owns exactly one configured device.  The service only ever calls
three methods, which is what makes the difference between "a script that
reads a sensor" and "a device-management service":

    probe()  initialise / validate the device   -> SensorInitError on failure
    read()   produce measurements               -> SensorReadError on failure
    close()  release the device

Everything else - retries, state transitions, backoff, logging, publishing -
lives in the service, so all sensors behave the same way even though their
hardware is completely different.
"""

import json
import os

from ..errors import SensorError, SensorInitError, SensorReadError


class SensorDriver(object):
    type_name = "base"

    def __init__(self, spec, logger=None, state_dir=None):
        self.spec = dict(spec)
        self.log = logger
        self.state_dir = state_dir or "/run/plugnode"
        self.backend_used = self.spec.get("backend", "auto")

    # -- interface -------------------------------------------------------

    def probe(self):
        raise NotImplementedError

    def read(self):
        raise NotImplementedError

    def close(self):
        pass

    # -- helpers ---------------------------------------------------------

    def describe(self):
        return {
            "sensor_id": self.spec["id"],
            "type": self.type_name,
            "gpio": self.spec["gpio"],
            "backend": self.backend_used,
        }

    def option(self, name, default=None):
        return self.spec.get("options", {}).get(name, default)

    def _reading(self, metric, value, unit, extra=None):
        item = {"metric": metric, "value": value, "unit": unit}
        if extra:
            item["extra"] = extra
        return item


def mock_snapshot(spec, state_dir):
    """Read developer-supplied fake sensor data.

    A JSON file (state_dir/mock.json, or $PLUGNODE_MOCK_FILE) can hold values
    per sensor id, e.g.

        {"dht11-1": {"temperature_c": 27.4, "humidity_pct": 61.0},
         "pir-1":   {"value": 1}}

    This is how the whole pipeline can be demonstrated, and how the automated
    tests drive failure scenarios, without a Raspberry Pi.
    """
    path = os.environ.get("PLUGNODE_MOCK_FILE") or os.path.join(state_dir,
                                                               "mock.json")
    try:
        with open(path, "r") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    values = data.get(spec["id"])
    return values if isinstance(values, dict) else {}


__all__ = ["SensorDriver", "SensorError", "SensorInitError",
           "SensorReadError", "mock_snapshot"]

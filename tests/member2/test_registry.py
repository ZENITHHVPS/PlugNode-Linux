"""Registry validation: a wrong pin or a duplicate must fail loudly."""

import os
import unittest

import plugnode_path  # noqa: F401  (adds the overlay to sys.path)

from plugnode.errors import RegistryError
from plugnode.registry import (HEADER_PINS, SUPPORTED, build_registry,
                               load_registry)


def registry_data(sensors, device_id="test-01"):
    return {"device_id": device_id, "sensors": sensors}


GOOD = [
    {"id": "dht11-1", "type": "dht11", "gpio": 4, "backend": "mock"},
    {"id": "pir-1", "type": "pir", "gpio": 17, "backend": "mock"},
]


class RegistryValidationTest(unittest.TestCase):

    def test_valid_registry_is_accepted(self):
        registry = build_registry(registry_data(GOOD))
        self.assertEqual(len(registry.sensors), 2)
        self.assertEqual(len(registry.enabled), 2)
        self.assertEqual(registry.by_id("pir-1")["gpio"], 17)
        self.assertEqual(registry.device_id, "test-01")

    def test_defaults_are_filled_in(self):
        registry = build_registry(registry_data(GOOD))
        dht = registry.by_id("dht11-1")
        self.assertGreaterEqual(dht["poll_interval_s"], 2.0)
        self.assertEqual(dht["max_read_failures"], 3)
        self.assertIn("helper_path", dht["options"])
        pir = registry.by_id("pir-1")
        self.assertIn("hold_s", pir["options"])

    def test_duplicate_gpio_is_rejected(self):
        data = registry_data([
            {"id": "dht11-1", "type": "dht11", "gpio": 4},
            {"id": "pir-1", "type": "pir", "gpio": 4},
        ])
        with self.assertRaises(RegistryError) as ctx:
            build_registry(data)
        self.assertIn("already used", str(ctx.exception))

    def test_duplicate_id_is_rejected(self):
        data = registry_data([
            {"id": "sensor-1", "type": "dht11", "gpio": 4},
            {"id": "sensor-1", "type": "pir", "gpio": 17},
        ])
        with self.assertRaises(RegistryError):
            build_registry(data)

    def test_unknown_type_is_rejected(self):
        with self.assertRaises(RegistryError) as ctx:
            build_registry(registry_data(
                [{"id": "bme280-1", "type": "bme280", "gpio": 4}]))
        self.assertIn("unsupported type", str(ctx.exception))

    def test_pin_outside_header_is_rejected(self):
        for pin in (0, 1, 28, 40, -1):
            with self.assertRaises(RegistryError):
                build_registry(registry_data(
                    [{"id": "dht11-1", "type": "dht11", "gpio": pin}]))

    def test_pin_that_must_be_an_integer(self):
        with self.assertRaises(RegistryError):
            build_registry(registry_data(
                [{"id": "dht11-1", "type": "dht11", "gpio": "four"}]))

    def test_interval_below_the_sensor_minimum_is_rejected(self):
        with self.assertRaises(RegistryError) as ctx:
            build_registry(registry_data(
                [{"id": "dht11-1", "type": "dht11", "gpio": 4,
                  "poll_interval_s": 0.5}]))
        self.assertIn("poll_interval_s", str(ctx.exception))

    def test_unknown_backend_for_type_is_rejected(self):
        with self.assertRaises(RegistryError):
            build_registry(registry_data(
                [{"id": "pir-1", "type": "pir", "gpio": 17,
                  "backend": "helper"}]))

    def test_disabled_sensor_is_kept_but_not_started(self):
        data = registry_data([
            {"id": "dht11-1", "type": "dht11", "gpio": 4},
            {"id": "pir-1", "type": "pir", "gpio": 17, "enabled": False},
        ])
        registry = build_registry(data)
        self.assertEqual(len(registry.sensors), 2)
        self.assertEqual([s["id"] for s in registry.enabled], ["dht11-1"])

    def test_disabled_sensor_may_share_a_pin(self):
        data = registry_data([
            {"id": "dht11-1", "type": "dht11", "gpio": 4},
            {"id": "pir-1", "type": "pir", "gpio": 4, "enabled": False},
        ])
        build_registry(data)                      # must not raise

    def test_reserved_pin_produces_a_warning_not_an_error(self):
        registry = build_registry(registry_data(
            [{"id": "pir-1", "type": "pir", "gpio": 14}]))
        self.assertTrue(any("serial console" in w for w in registry.warnings))

    def test_empty_and_malformed_registries(self):
        for data in ({}, {"sensors": []}, {"sensors": "nope"}, []):
            with self.assertRaises(RegistryError):
                build_registry(data)

    def test_all_enabled_sensors_disabled_is_an_error(self):
        with self.assertRaises(RegistryError):
            build_registry(registry_data(
                [{"id": "pir-1", "type": "pir", "gpio": 17,
                  "enabled": False}]))

    def test_shipped_registry_is_valid(self):
        """The registry that actually ships in the image must validate."""
        path = os.path.join(plugnode_path.OVERLAY, "etc", "plugnode",
                            "sensors.json")
        registry = load_registry(path)
        self.assertEqual(len(registry.enabled), 2)
        types = sorted(s["type"] for s in registry.enabled)
        self.assertEqual(types, ["dht11", "pir"])

    def test_capability_matrix_mentions_both_sensors(self):
        self.assertIn("dht11", SUPPORTED)
        self.assertIn("pir", SUPPORTED)
        self.assertIn(4, HEADER_PINS)
        self.assertNotIn(40, HEADER_PINS)


if __name__ == "__main__":
    unittest.main()

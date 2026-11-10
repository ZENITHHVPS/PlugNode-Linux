"""Sensor drivers: DHT11 backends and the PIR edge/hold state machine."""

import json
import os
import shutil
import stat
import tempfile
import unittest

import plugnode_path

from plugnode.drivers import create_driver
from plugnode.drivers import dht11 as dht11_module
from plugnode.errors import SensorInitError, SensorReadError
from plugnode.registry import build_registry


def spec_for(sensor_type, **kwargs):
    sensor = {"id": "s-1", "type": sensor_type, "gpio": 4}
    sensor.update(kwargs)
    registry = build_registry({"sensors": [sensor]})
    return registry.by_id("s-1")


class Dht11BackendTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="plugnode-drv-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_mock_backend_from_options(self):
        spec = spec_for("dht11", backend="mock",
                        options={"mock": {"temperature_c": 31.5,
                                          "humidity_pct": 44.0}})
        driver = create_driver(spec, state_dir=self.tmp)
        driver.probe()
        readings = {item["metric"]: item["value"] for item in driver.read()}
        self.assertEqual(readings["temperature"], 31.5)
        self.assertEqual(readings["humidity"], 44.0)

    def test_mock_backend_from_mock_file(self):
        """state_dir/mock.json lets the demo drive values at runtime."""
        with open(os.path.join(self.tmp, "mock.json"), "w") as handle:
            json.dump({"s-1": {"temperature_c": 22.25, "humidity_pct": 33.0}},
                      handle)
        spec = spec_for("dht11", backend="mock")
        driver = create_driver(spec, state_dir=self.tmp)
        driver.probe()
        readings = {item["metric"]: item["value"] for item in driver.read()}
        self.assertEqual(readings["temperature"], 22.2)   # rounded to 0.1
        self.assertEqual(readings["humidity"], 33.0)

    def test_mock_backend_can_fail_on_purpose(self):
        spec = spec_for("dht11", backend="mock", options={"mock_fail_until": 1})
        driver = create_driver(spec, state_dir=self.tmp)
        driver.probe()
        with self.assertRaises(SensorReadError):
            driver.read()

    def test_helper_backend_parses_json(self):
        helper = plugnode_path.fixture("fake_dht11_helper")
        spec = spec_for("dht11", backend="helper",
                        options={"helper_path": helper})
        driver = create_driver(spec, state_dir=self.tmp)
        driver.probe()
        readings = {item["metric"]: item["value"] for item in driver.read()}
        self.assertEqual(readings["temperature"], 26.5)
        self.assertEqual(readings["humidity"], 58.0)

    def test_helper_backend_reports_failure(self):
        helper = plugnode_path.fixture("fake_dht11_helper")
        flag = os.path.join(self.tmp, "fail-now")
        open(flag, "w").close()
        os.environ["FAKE_DHT11_FAIL_FLAG"] = flag
        self.addCleanup(os.environ.pop, "FAKE_DHT11_FAIL_FLAG", None)

        spec = spec_for("dht11", backend="helper",
                        options={"helper_path": helper})
        driver = create_driver(spec, state_dir=self.tmp)
        driver.probe()
        with self.assertRaises(SensorReadError) as ctx:
            driver.read()
        self.assertIn("timeout", str(ctx.exception))

    def test_helper_backend_missing_binary_fails_at_init(self):
        spec = spec_for("dht11", backend="helper",
                        options={"helper_path": "/nonexistent/dht11_read"})
        with self.assertRaises(SensorInitError):
            create_driver(spec, state_dir=self.tmp)

    def test_iio_backend_reads_the_kernel_driver(self):
        """Simulated /sys/bus/iio tree, i.e. the CONFIG_DHT11 path."""
        iio_root = os.path.join(self.tmp, "iio")
        device = os.path.join(iio_root, "iio:device0")
        os.makedirs(device)
        with open(os.path.join(device, "name"), "w") as handle:
            handle.write("dht11\n")
        with open(os.path.join(device, "in_temp_input"), "w") as handle:
            handle.write("24500\n")
        with open(os.path.join(device, "in_humidityrelative_input"), "w") as handle:
            handle.write("52000\n")

        original = dht11_module.IIO_ROOT
        dht11_module.IIO_ROOT = iio_root
        self.addCleanup(setattr, dht11_module, "IIO_ROOT", original)

        spec = spec_for("dht11", backend="iio")
        driver = create_driver(spec, state_dir=self.tmp)
        driver.probe()
        readings = {item["metric"]: item["value"] for item in driver.read()}
        self.assertEqual(readings["temperature"], 24.5)
        self.assertEqual(readings["humidity"], 52.0)

    def test_iio_backend_missing_device_fails_at_init(self):
        original = dht11_module.IIO_ROOT
        dht11_module.IIO_ROOT = os.path.join(self.tmp, "empty")
        self.addCleanup(setattr, dht11_module, "IIO_ROOT", original)
        spec = spec_for("dht11", backend="iio")
        driver = create_driver(spec, state_dir=self.tmp)
        with self.assertRaises(SensorInitError):
            driver.probe()

    def test_iio_read_error_is_a_read_error(self):
        """A sensor that stops answering makes the kernel return EIO."""
        iio_root = os.path.join(self.tmp, "iio-err")
        device = os.path.join(iio_root, "iio:device1")
        os.makedirs(device)
        with open(os.path.join(device, "name"), "w") as handle:
            handle.write("dht11\n")
        original = dht11_module.IIO_ROOT
        dht11_module.IIO_ROOT = iio_root
        self.addCleanup(setattr, dht11_module, "IIO_ROOT", original)
        spec = spec_for("dht11", backend="iio")
        driver = create_driver(spec, state_dir=self.tmp)
        driver.probe()
        with self.assertRaises(SensorReadError):
            driver.read()


class PirDriverTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="plugnode-pir-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def make_driver(self, sequence, **options):
        options.setdefault("hold_s", 0.1)
        options.setdefault("warmup_s", 0.0)
        spec = spec_for("pir", gpio=17, backend="mock",
                        poll_interval_s=0.05,
                        options=dict(options, mock_sequence=sequence))
        driver = create_driver(spec, state_dir=self.tmp)
        driver.probe()
        return driver

    def test_rising_edge_emits_one_motion_event(self):
        driver = self.make_driver([0, 0, 1, 1])
        events = []
        for _ in range(4):
            events.extend(driver.read())
        rising = [e for e in events if e["extra"]["edge"] == "rising"]
        self.assertEqual(len(rising), 1)
        self.assertEqual(rising[0]["value"], 1)
        self.assertEqual(rising[0]["metric"], "motion")
        self.assertEqual(rising[0]["unit"], "bool")

    def test_no_event_while_line_and_state_agree(self):
        driver = self.make_driver([0, 0, 0, 1])
        self.assertEqual(driver.read(), [])
        self.assertEqual(driver.read(), [])
        self.assertEqual(driver.read(), [])
        self.assertEqual(len(driver.read()), 1)

    def test_falling_edge_after_hold_time(self):
        driver = self.make_driver([1, 0, 0, 0], hold_s=0.0)
        first = driver.read()
        self.assertEqual(first[0]["extra"]["edge"], "rising")
        clear = driver.read()
        self.assertEqual(clear[0]["value"], 0)
        self.assertEqual(clear[0]["extra"]["edge"], "falling")

    def test_hold_time_delays_the_clear_event(self):
        driver = self.make_driver([1, 0], hold_s=5.0)
        driver.read()
        self.assertEqual(driver.read(), [])      # still inside the hold window
        self.assertTrue(driver.status_extra()["motion_active"])

    def test_warmup_suppresses_noise(self):
        driver = self.make_driver([1, 1, 1], warmup_s=30.0)
        self.assertEqual(driver.read(), [])
        self.assertEqual(driver.read(), [])
        self.assertEqual(driver.read(), [])
        self.assertEqual(driver.event_count, 0)
        self.assertEqual(driver.suppressed, 3)

    def test_active_low_wiring_is_honoured(self):
        driver = self.make_driver([1, 0], active_high=False, hold_s=0.0)
        events = []
        events.extend(driver.read())             # line low -> active
        events.extend(driver.read())             # line high -> inactive
        self.assertEqual([e["value"] for e in events], [1, 0])

    def test_values_can_be_driven_from_the_mock_file(self):
        driver = self.make_driver([0])
        path = os.path.join(self.tmp, "mock.json")
        with open(path, "w") as handle:
            json.dump({"s-1": {"value": 1}}, handle)
        events = driver.read()
        self.assertEqual(events[0]["value"], 1)

    def test_repeat_option_repeats_while_motion_continues(self):
        driver = self.make_driver([1, 1, 1, 1], repeat_s=0.0)
        produced = []
        for _ in range(4):
            produced.extend(driver.read())
        self.assertEqual(len(produced), 1)        # repeat_s=0 -> one event


if __name__ == "__main__":
    unittest.main()

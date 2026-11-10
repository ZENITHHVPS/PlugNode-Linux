"""End-to-end behaviour of the sensor-management service.

Everything runs on the developer machine: the mock GPIO backend and the fake
DHT11 helper replace the real hardware, so the failure and recovery paths
(which are hard to trigger on a desk) are exercised deterministically.
"""

import json
import os
import shutil
import tempfile
import threading
import time
import unittest

import plugnode_path

from plugnode.config import Config
from plugnode.errors import RegistryError
from plugnode.logging_setup import setup_logging
from plugnode.service import SensorService

HELPER = plugnode_path.fixture("fake_dht11_helper")


def wait_for(predicate, timeout=15.0, interval=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


class ServiceTestBase(unittest.TestCase):

    def setUp(self):
        os.chmod(HELPER, 0o755)
        self.tmp = tempfile.mkdtemp(prefix="plugnode-svc-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.registry_path = os.path.join(self.tmp, "sensors.json")
        self.events_path = os.path.join(self.tmp, "events.jsonl")
        self.status_path = os.path.join(self.tmp, "status.json")
        self.logger = setup_logging("error", log_file=None, console=False)
        self.service = None

    # -- helpers ---------------------------------------------------------

    def write_registry(self, sensors):
        with open(self.registry_path, "w") as handle:
            json.dump({"device_id": "plugnode-test", "sensors": sensors},
                      handle)

    def make_config(self, overrides=None):
        values = {
            ("sensord", "device_id"): "plugnode-test",
            ("sensord", "registry"): self.registry_path,
            ("sensord", "state_dir"): self.tmp,
            ("sensord", "status_interval_s"): "1",
            ("sensord", "heartbeat_s"): "0",
            ("sensord", "sensor_stagger_ms"): "0",
            ("sensord", "log_level"): "error",
            ("sink", "kind"): "file",
            ("sink", "file_path"): self.events_path,
        }
        values.update(overrides or {})
        return Config(values)

    def start_service(self, config=None):
        self.service = SensorService(config or self.make_config(),
                                     self.logger)
        thread = threading.Thread(target=self.service.run, daemon=True)
        thread.start()
        self.addCleanup(self.stop_service)
        return self.service

    def stop_service(self):
        if self.service is not None:
            self.service.stopping.set()
            self.service.shutdown()
            self.service = None

    def events(self):
        if not os.path.exists(self.events_path):
            return []
        with open(self.events_path) as handle:
            return [json.loads(line) for line in handle if line.strip()]

    def events_of(self, event_type, sensor_id=None):
        return [e for e in self.events()
                if e["event"] == event_type and
                (sensor_id is None or e.get("sensor_id") == sensor_id)]

    def healthy_sensor(self, sensor_id):
        if not os.path.exists(self.status_path):
            return False
        with open(self.status_path) as handle:
            status = json.load(handle)
        for entry in status["sensors"]:
            if entry["id"] == sensor_id:
                return entry["state"] == "ready" and entry["reads_ok"] > 0
        return False


class HappyPathTest(ServiceTestBase):

    def test_both_sensors_publish_and_status_is_written(self):
        self.write_registry([
            {"id": "dht11-1", "type": "dht11", "gpio": 4, "backend": "mock",
             "poll_interval_s": 2.0,
             "options": {"mock": {"temperature_c": 27.4,
                                  "humidity_pct": 61.0}}},
            {"id": "pir-1", "type": "pir", "gpio": 17, "backend": "mock",
             "poll_interval_s": 0.1,
             "options": {"mock_sequence": [0, 1, 1, 0], "warmup_s": 0,
                         "hold_s": 0.1}},
        ])
        self.start_service()

        self.assertTrue(wait_for(lambda: self.events_of("reading"), 10),
                        "no readings were published")
        self.assertTrue(wait_for(lambda: self.events_of("motion"), 10),
                        "no motion event was published")
        self.assertTrue(wait_for(lambda: os.path.exists(self.status_path), 5))

        readings = {e["metric"]: e["value"] for e in self.events_of("reading")}
        self.assertEqual(readings["temperature"], 27.4)
        self.assertEqual(readings["humidity"], 61.0)

        motion = self.events_of("motion")[0]
        self.assertEqual(motion["value"], 1)
        self.assertEqual(motion["edge"], "rising")

        with open(self.status_path) as handle:
            status = json.load(handle)
        states = {entry["id"]: entry["state"] for entry in status["sensors"]}
        self.assertEqual(states["dht11-1"], "ready")
        self.assertEqual(states["pir-1"], "ready")
        self.assertIn("sink", status)

    def test_every_event_matches_the_shared_contract(self):
        from plugnode.events import validate_event
        self.write_registry([
            {"id": "dht11-1", "type": "dht11", "gpio": 4, "backend": "mock"},
        ])
        self.start_service()
        self.assertTrue(wait_for(lambda: self.events_of("reading"), 10))
        for event in self.events():
            self.assertEqual(validate_event(event), [], event)

    def test_socket_sink_feeds_a_consumer(self):
        import socket
        self.write_registry([
            {"id": "dht11-1", "type": "dht11", "gpio": 4, "backend": "mock"},
        ])
        sock_path = os.path.join(self.tmp, "events.sock")
        config = self.make_config({("sink", "kind"): "socket",
                                   ("sink", "socket_path"): sock_path,
                                   ("sink", "also"): ""})
        service = self.start_service(config)

        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(10.0)
        self.assertTrue(wait_for(lambda: os.path.exists(sock_path), 5))
        client.connect(sock_path)
        self.addCleanup(client.close)

        buffer = b""
        deadline = time.time() + 10
        while time.time() < deadline and b"\n" not in buffer:
            buffer += client.recv(4096)
        self.assertIn(b"plugnode.event.v1", buffer)
        self.assertGreaterEqual(service.sink.stats()["delivered"], 1)


class FailureTest(ServiceTestBase):

    def test_a_dead_sensor_does_not_stop_the_healthy_one(self):
        """Initialisation of a missing device retries forever, in isolation."""
        self.write_registry([
            {"id": "dht11-dead", "type": "dht11", "gpio": 4,
             "backend": "helper", "poll_interval_s": 2.0,
             "retry_backoff_s": 0.2, "max_backoff_s": 0.4,
             "options": {"helper_path": "/nonexistent/dht11_read"}},
            {"id": "pir-1", "type": "pir", "gpio": 17, "backend": "mock",
             "poll_interval_s": 0.1,
             "options": {"mock_sequence": [0, 1, 0], "warmup_s": 0,
                         "hold_s": 0.1}},
        ])
        self.start_service()

        self.assertTrue(wait_for(lambda: len(self.events_of(
            "error", "dht11-dead")) >= 2, 10),
            "the failing sensor was not retried")
        self.assertTrue(wait_for(lambda: self.events_of("motion"), 10),
                        "the healthy sensor stopped working")
        self.assertEqual(self.events_of("error", "dht11-dead")[0]["code"],
                         "init_failed")
        self.assertTrue(wait_for(lambda: self.healthy_sensor("pir-1"), 10))

    def test_read_failures_then_recovery(self):
        """Disconnect the sensor, watch it degrade, reconnect, watch it heal."""
        flag = os.path.join(self.tmp, "disconnected")
        open(flag, "w").close()
        os.environ["FAKE_DHT11_FAIL_FLAG"] = flag
        self.addCleanup(os.environ.pop, "FAKE_DHT11_FAIL_FLAG", None)

        self.write_registry([
            {"id": "dht11-1", "type": "dht11", "gpio": 4,
             "backend": "helper", "poll_interval_s": 2.0,
             "max_read_failures": 1, "retry_backoff_s": 0.2,
             "max_backoff_s": 0.4,
             "options": {"helper_path": HELPER}},
        ])
        self.start_service()

        self.assertTrue(wait_for(lambda: self.events_of("error", "dht11-1"), 10),
                        "a read failure was not reported")
        self.assertEqual(self.events_of("error", "dht11-1")[0]["code"],
                         "read_failed")
        self.assertTrue(wait_for(
            lambda: [e for e in self.events_of("status", "dht11-1")
                     if e.get("state") == "degraded"], 10),
            "the sensor was never marked degraded")

        os.unlink(flag)                       # "reconnect" the sensor
        self.assertTrue(wait_for(lambda: self.healthy_sensor("dht11-1"), 20),
                        "the sensor did not recover")
        self.assertTrue([e for e in self.events_of("status", "dht11-1")
                         if e.get("state") == "ready"])

    def test_broken_registry_does_not_replace_a_running_one(self):
        self.write_registry([
            {"id": "dht11-1", "type": "dht11", "gpio": 4, "backend": "mock"},
        ])
        service = self.start_service()
        self.assertTrue(wait_for(lambda: service.workers, 5))

        with open(self.registry_path, "w") as handle:
            handle.write("{ this is not json ")
        self.assertFalse(service.reload_registry())
        self.assertTrue(service.workers, "workers were dropped by a bad reload")

    def test_reload_picks_up_a_new_sensor(self):
        self.write_registry([
            {"id": "dht11-1", "type": "dht11", "gpio": 4, "backend": "mock"},
        ])
        service = self.start_service()
        self.assertTrue(wait_for(lambda: self.healthy_sensor("dht11-1"), 10))

        self.write_registry([
            {"id": "dht11-1", "type": "dht11", "gpio": 4, "backend": "mock"},
            {"id": "pir-1", "type": "pir", "gpio": 17, "backend": "mock",
             "poll_interval_s": 0.1,
             "options": {"mock_sequence": [1, 0], "warmup_s": 0,
                         "hold_s": 0.1}},
        ])
        self.assertTrue(service.reload_registry())
        self.assertTrue(wait_for(lambda: self.healthy_sensor("pir-1"), 10))

    def test_invalid_registry_refuses_to_start(self):
        with open(self.registry_path, "w") as handle:
            handle.write('{"sensors": [{"id": "x", "type": "dht11", '
                         '"gpio": 99}]}')
        with self.assertRaises(RegistryError):
            SensorService(self.make_config(), self.logger)

    def test_health_report(self):
        self.write_registry([
            {"id": "dht11-1", "type": "dht11", "gpio": 4, "backend": "mock"},
        ])
        service = self.start_service()
        self.assertTrue(wait_for(lambda: self.healthy_sensor("dht11-1"), 10))
        health = service.health()
        self.assertEqual(health["sensors_total"], 1)
        self.assertEqual(health["sensors_ready"], 1)
        self.assertTrue(health["ok"])


if __name__ == "__main__":
    unittest.main()

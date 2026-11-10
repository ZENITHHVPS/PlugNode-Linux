"""Event schema and the message contract shared with members 3 and 4."""

import unittest

import plugnode_path  # noqa: F401

from plugnode.events import SCHEMA, EventFactory, validate_event

SENSOR = {"id": "dht11-1", "type": "dht11", "gpio": 4}


class EventTest(unittest.TestCase):

    def setUp(self):
        self.factory = EventFactory("plugnode-test")

    def test_reading_event_is_schema_conformant(self):
        event = self.factory.reading(SENSOR, "temperature", 27.4, "C")
        self.assertEqual(validate_event(event), [])
        self.assertEqual(event["schema"], SCHEMA)
        self.assertEqual(event["event"], "reading")
        self.assertEqual(event["device_id"], "plugnode-test")
        self.assertEqual(event["sensor_id"], "dht11-1")
        self.assertEqual(event["sensor_type"], "dht11")
        self.assertEqual(event["gpio"], 4)
        self.assertEqual(event["metric"], "temperature")
        self.assertEqual(event["value"], 27.4)
        self.assertEqual(event["unit"], "C")

    def test_motion_event(self):
        event = self.factory.motion(SENSOR, True, {"edge": "rising"})
        self.assertEqual(validate_event(event), [])
        self.assertEqual(event["event"], "motion")
        self.assertEqual(event["value"], 1)
        self.assertEqual(event["unit"], "bool")
        self.assertEqual(event["edge"], "rising")

    def test_error_event(self):
        event = self.factory.error(SENSOR, "read_failed", "timeout")
        self.assertEqual(validate_event(event), [])
        self.assertEqual(event["event"], "error")
        self.assertEqual(event["code"], "read_failed")
        self.assertNotIn("value", event)

    def test_status_and_heartbeat(self):
        event = self.factory.status(SENSOR, "ready", {"backend": "mock"})
        self.assertEqual(validate_event(event), [])
        self.assertEqual(event["state"], "ready")
        heartbeat = self.factory.status(None, "heartbeat", {"sensors": 2})
        self.assertEqual(validate_event(heartbeat), [])

    def test_sequence_numbers_are_unique_and_increasing(self):
        seqs = [self.factory.reading(SENSOR, "temperature", 1.0, "C")["seq"]
                for _ in range(50)]
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual(len(set(seqs)), 50)

    def test_timestamp_is_iso8601_utc(self):
        event = self.factory.reading(SENSOR, "temperature", 1.0, "C")
        self.assertRegex(event["ts"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}"
                                     r"\.\d{3}Z$")

    def test_unsynced_clock_is_flagged(self):
        """A Pi without RTC boots with a 1970 timestamp; say so explicitly."""
        dead_clock = EventFactory("x", clock=lambda: 0.0)
        event = dead_clock.reading(SENSOR, "temperature", 1.0, "C")
        self.assertEqual(event["ts_source"], "unsynced")
        self.assertIn("uptime_s", event)

    def test_validator_catches_broken_events(self):
        broken = self.factory.reading(SENSOR, "temperature", 1.0, "C")
        del broken["metric"]
        self.assertIn("missing key: metric", validate_event(broken))
        self.assertTrue(validate_event({"event": "nope"}))


if __name__ == "__main__":
    unittest.main()

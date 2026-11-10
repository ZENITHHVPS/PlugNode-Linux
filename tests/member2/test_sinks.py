"""Event delivery: the socket the other members connect to, file sink, and
the guarantee that a delivery failure never reaches the sensor loop."""

import json
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest

import plugnode_path  # noqa: F401

from plugnode.config import Config
from plugnode.sinks import (FileSink, GuardedSink, MultiSink, NullSink,
                            Sink, StdioSink, UnixSocketSink, build_sink)

EVENT = {"schema": "plugnode.event.v1", "event": "reading",
         "device_id": "t", "sensor_id": "dht11-1", "sensor_type": "dht11",
         "metric": "temperature", "value": 21.5, "unit": "C",
         "ts": "2026-11-10T00:00:00.000Z", "ts_source": "wall",
         "uptime_s": 1.0, "seq": 1}


class FileSinkTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="plugnode-sink-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_writes_one_json_object_per_line(self):
        path = os.path.join(self.tmp, "events.jsonl")
        sink = FileSink(path)
        self.addCleanup(sink.close)
        sink.emit(EVENT)
        sink.emit(dict(EVENT, seq=2))
        sink.close()
        with open(path) as handle:
            lines = [json.loads(line) for line in handle if line.strip()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]["metric"], "temperature")

    def test_rotates_when_the_size_limit_is_reached(self):
        path = os.path.join(self.tmp, "events.jsonl")
        sink = FileSink(path, max_bytes=200, backups=2)
        self.addCleanup(sink.close)
        for index in range(20):
            sink.emit(dict(EVENT, seq=index))
        sink.close()
        self.assertTrue(os.path.exists(path + ".1"))
        self.assertLessEqual(os.path.getsize(path), 400)


class UnixSocketSinkTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="plugnode-sock-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, "events.sock")

    def test_event_reaches_a_connected_consumer(self):
        sink = UnixSocketSink(self.path)
        self.addCleanup(sink.close)
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(5.0)
        client.connect(self.path)
        self.addCleanup(client.close)

        received = []
        thread = threading.Thread(
            target=lambda: received.append(client.recv(4096)), daemon=True)
        thread.start()

        time.sleep(0.2)
        sink.emit(EVENT)
        thread.join(timeout=5.0)
        self.assertTrue(received)
        payload = json.loads(received[0].decode().strip())
        self.assertEqual(payload["value"], 21.5)
        self.assertEqual(payload["sensor_id"], "dht11-1")

    def test_no_consumer_is_not_an_error(self):
        sink = UnixSocketSink(self.path)
        try:
            for _ in range(5):
                sink.emit(EVENT)             # must not raise
            stats = sink.stats()
            self.assertEqual(stats["dropped_no_consumer"], 5)
            self.assertEqual(stats["clients_connected"], 0)
        finally:
            sink.close()

    def test_socket_is_removed_on_close(self):
        sink = UnixSocketSink(self.path)
        self.assertTrue(os.path.exists(self.path))
        sink.close()
        self.assertFalse(os.path.exists(self.path))


class GuardTest(unittest.TestCase):

    def test_guarded_sink_swallows_failures(self):
        class Broken(Sink):
            name = "broken"

            def emit(self, event):
                raise IOError("disk on fire")

        guarded = GuardedSink(Broken())
        guarded.emit(EVENT)                  # must not raise
        self.assertEqual(guarded.errors, 1)
        self.assertEqual(guarded.stats()["delivery_errors"], 1)

    def test_multi_sink_keeps_delivering_when_one_child_fails(self):
        received = []

        class Good(Sink):
            name = "good"

            def emit(self, event):
                received.append(event)

        class Bad(Sink):
            name = "bad"

            def emit(self, event):
                raise IOError("nope")

        MultiSink([Bad(), Good()]).emit(EVENT)
        self.assertEqual(len(received), 1)


class BuildSinkTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="plugnode-build-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_socket_sink_is_the_default(self):
        config = Config({("sensord", "state_dir"): self.tmp})
        sink = build_sink(config)
        try:
            self.assertEqual(sink.stats()["kind"], "socket")
            self.assertTrue(os.path.exists(
                os.path.join(self.tmp, "events.sock")))
        finally:
            sink.close()

    def test_multi_sink_from_config(self):
        config = Config({
            ("sensord", "state_dir"): self.tmp,
            ("sink", "kind"): "null",
            ("sink", "also"): "file",
            ("sink", "file_path"): os.path.join(self.tmp, "e.jsonl"),
        })
        sink = build_sink(config)
        self.addCleanup(sink.close)
        try:
            sink.emit(EVENT)
            self.assertIn("multi", sink.stats()["kind"])
            with open(os.path.join(self.tmp, "e.jsonl")) as handle:
                self.assertEqual(len(handle.readlines()), 1)
        finally:
            sink.close()

    def test_unknown_sink_kind_is_rejected(self):
        from plugnode.errors import SinkError
        config = Config({("sink", "kind"): "carrier-pigeon"})
        with self.assertRaises(SinkError):
            build_sink(config)

    def test_stdio_sink_writes_json(self):
        import io
        stream = io.StringIO()
        StdioSink(stream).emit(EVENT)
        self.assertEqual(json.loads(stream.getvalue())["unit"], "C")

    def test_null_sink_accepts_everything(self):
        NullSink().emit(EVENT)


if __name__ == "__main__":
    unittest.main()

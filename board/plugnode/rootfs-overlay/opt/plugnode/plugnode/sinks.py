"""Event sinks - where a produced event is delivered.

The sensor service does not know what is downstream of it.  ``sink`` in
sensord.conf picks the delivery method:

    socket   (default) newline-delimited JSON over a UNIX domain socket.
             The service *is the server*; the MQTT bridge (member 4) and
             the persistent-queue writer (member 3) connect as clients.
             No consumer connected simply means "nobody is listening", the
             sensor service keeps running.
    file     append JSONL (with size based rotation) - handy for bring-up,
             and the format member 3's queue can replay.
    stdio    print to stdout, for debugging in the foreground.
    mqtt     publish directly (needs python-paho-mqtt in the image).
    null     discard, for benchmarking the sensor service alone.

Any sink failure must never stop the sensor service, so every sink is
wrapped in GuardedSink, which counts and rate-limits delivery errors.
"""

import json
import os
import socket
import threading

from .errors import SinkError


class Sink(object):
    name = "null"

    def emit(self, event):
        pass

    def close(self):
        pass

    def stats(self):
        return {"kind": self.name}


class NullSink(Sink):
    name = "null"


class StdioSink(Sink):
    name = "stdio"

    def __init__(self, stream=None):
        import sys
        self.stream = stream or sys.stdout

    def emit(self, event):
        self.stream.write(json.dumps(event, sort_keys=True) + "\n")
        self.stream.flush()


class FileSink(Sink):
    """Newline-delimited JSON with simple size based rotation."""

    name = "file"

    def __init__(self, path, max_bytes=1048576, backups=3):
        self.path = path
        self.max_bytes = int(max_bytes)
        self.backups = int(backups)
        self._handle = None
        self._open()

    def _open(self):
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        self._handle = open(self.path, "a", buffering=1)

    def _rotate(self):
        self._handle.close()
        for index in range(self.backups - 1, 0, -1):
            src = "%s.%d" % (self.path, index)
            dst = "%s.%d" % (self.path, index + 1)
            if os.path.exists(src):
                os.replace(src, dst)
        if self.backups:
            os.replace(self.path, self.path + ".1")
        self._open()

    def emit(self, event):
        line = json.dumps(event, sort_keys=True, separators=(",", ":")) + "\n"
        try:
            if self._handle.tell() + len(line) > self.max_bytes:
                self._rotate()
            self._handle.write(line)
        except OSError:
            self._open()                     # e.g. log file replaced
            self._handle.write(line)


class UnixSocketSink(Sink):
    """Publish events to every connected UNIX-domain-socket client.

    The socket lives in the state directory (a tmpfs under /run) so it
    disappears with the boot, which is correct for an IPC endpoint.
    """

    name = "socket"

    def __init__(self, path, backlog=8, mode=0o660, logger=None):
        self.path = path
        self.log = logger
        self._clients = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self.clients_seen = 0
        self.dropped_no_client = 0

        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        if os.path.exists(path):
            os.unlink(path)                  # stale socket from previous run
        self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self._server.bind(path)
            os.chmod(path, mode)
            self._server.listen(int(backlog))
        except OSError as exc:
            raise SinkError("cannot listen on %s: %s" % (path, exc))
        self._server.settimeout(0.5)

        self._thread = threading.Thread(target=self._accept_loop,
                                        name="sink-accept", daemon=True)
        self._thread.start()

    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                client, _ = self._server.accept()
            except (socket.timeout, OSError):
                continue
            client.settimeout(1.0)
            with self._lock:
                self._clients.append(client)
                self.clients_seen += 1
                count = len(self._clients)
            if self.log:
                self.log.info("event consumer connected (%d total)", count)

    def emit(self, event):
        line = (json.dumps(event, sort_keys=True,
                           separators=(",", ":")) + "\n").encode()
        with self._lock:
            clients = list(self._clients)
        if not clients:
            self.dropped_no_client += 1
            return
        dead = []
        for client in clients:
            try:
                client.sendall(line)
            except OSError:
                dead.append(client)
        if dead:
            with self._lock:
                for client in dead:
                    if client in self._clients:
                        self._clients.remove(client)
                    try:
                        client.close()
                    except OSError:
                        pass

    def stats(self):
        with self._lock:
            connected = len(self._clients)
        return {"kind": self.name, "path": self.path,
                "clients_connected": connected,
                "clients_seen": self.clients_seen,
                "dropped_no_consumer": self.dropped_no_client}

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)
        with self._lock:
            for client in self._clients:
                try:
                    client.close()
                except OSError:
                    pass
            self._clients = []
        try:
            self._server.close()
        except OSError:
            pass
        try:
            os.unlink(self.path)
        except OSError:
            pass


class MqttSink(Sink):
    """Direct MQTT publish.  Member 4 owns the real bridge and TLS setup;
    this exists so the pipeline can be exercised end to end on day one."""

    name = "mqtt"

    def __init__(self, host, port=1883, topic_template="plugnode/%(device_id)s/"
                 "sensor/%(sensor_id)s/%(metric)s", client_id=None, qos=0,
                 keepalive=30, username=None, password=None, ca_file=None,
                 logger=None):
        self.log = logger
        self.qos = int(qos)
        self.topic_template = topic_template
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            raise SinkError("python-paho-mqtt is not installed in this image; "
                            "use sink=socket and let member 4's bridge publish")
        self._mqtt = mqtt
        self._client = mqtt.Client(client_id=client_id or "")
        if username:
            self._client.username_pw_set(username, password or None)
        if ca_file:
            self._client.tls_set(ca_certs=ca_file)
        try:
            self._client.connect(host, int(port), int(keepalive))
            self._client.loop_start()
        except OSError as exc:
            raise SinkError("cannot connect to MQTT broker %s:%s: %s"
                            % (host, port, exc))
        self.published = 0

    def _topic(self, event):
        fields = {
            "device_id": event.get("device_id", "unknown"),
            "sensor_id": event.get("sensor_id", "service"),
            "sensor_type": event.get("sensor_type", "service"),
            "metric": event.get("metric", event.get("event", "status")),
        }
        try:
            return self.topic_template % fields
        except (KeyError, TypeError, ValueError):
            return "plugnode/%s/%s" % (fields["device_id"], fields["metric"])

    def emit(self, event):
        self._client.publish(self._topic(event),
                             json.dumps(event, sort_keys=True), qos=self.qos)
        self.published += 1

    def stats(self):
        return {"kind": self.name, "published": self.published}

    def close(self):
        try:
            self._client.loop_stop()
            self._client.disconnect()
        except Exception:                            # pragma: no cover
            pass


class MultiSink(Sink):
    name = "multi"

    def __init__(self, sinks, logger=None):
        self.sinks = list(sinks)
        self.log = logger
        self.name = "multi:" + "+".join(s.name for s in self.sinks)

    def emit(self, event):
        for sink in self.sinks:
            try:
                sink.emit(event)
            except Exception as exc:                 # pragma: no cover
                if self.log:
                    self.log.warning("sink %s failed: %s", sink.name, exc)

    def stats(self):
        return {"kind": self.name,
                "children": [sink.stats() for sink in self.sinks]}

    def close(self):
        for sink in self.sinks:
            try:
                sink.close()
            except Exception:                        # pragma: no cover
                pass


class GuardedSink(Sink):
    """Never let a delivery failure propagate into the sensor loop."""

    name = "guarded"

    def __init__(self, inner, logger=None):
        self.inner = inner
        self.log = logger
        self.errors = 0
        self.delivered = 0
        self._last_logged = 0

    def emit(self, event):
        try:
            self.inner.emit(event)
            self.delivered += 1
        except Exception as exc:
            self.errors += 1
            if self.log and (self.errors == 1 or self.errors % 100 == 0):
                self.log.warning("event delivery failed (%d so far): %s",
                                 self.errors, exc)

    def stats(self):
        stats = dict(self.inner.stats())
        stats.update({"delivered": self.delivered, "delivery_errors":
                      self.errors})
        return stats

    def close(self):
        try:
            self.inner.close()
        except Exception:                            # pragma: no cover
            pass

    @property
    def raw(self):
        """The unwrapped sink (used by tests)."""
        return self.inner


def build_sink(config, logger=None):
    """Create the sink chain described by sensord.conf."""
    kind = (config.get("sink", "kind") or "socket").strip().lower()
    kinds = [kind]
    also = config.get("sink", "also").strip()
    if also:
        kinds.extend([item.strip().lower() for item in also.split(",")
                      if item.strip()])

    sinks = []
    for name in kinds:
        if name in ("socket", "unix", "unixsocket"):
            sinks.append(UnixSocketSink(
                config.get("sink", "socket_path"),
                backlog=config.get_int("sink", "socket_backlog"),
                logger=logger))
        elif name == "file":
            sinks.append(FileSink(config.get("sink", "file_path"),
                                  config.get_int("sink", "file_max_bytes"),
                                  config.get_int("sink", "file_backups")))
        elif name == "stdio":
            sinks.append(StdioSink())
        elif name in ("null", "none"):
            sinks.append(NullSink())
        elif name == "mqtt":
            sinks.append(MqttSink(
                config.get("sink", "mqtt_host"),
                config.get_int("sink", "mqtt_port"),
                topic_template=config.get("sink", "mqtt_topic"),
                client_id=config.get("sink", "mqtt_client_id"),
                qos=config.get_int("sink", "mqtt_qos"),
                keepalive=config.get_int("sink", "mqtt_keepalive"),
                username=config.get("sink", "mqtt_username") or None,
                password=config.get("sink", "mqtt_password") or None,
                ca_file=config.get("sink", "mqtt_ca_file") or None,
                logger=logger))
        else:
            raise SinkError("unknown sink kind %r" % (name,))

    inner = sinks[0] if len(sinks) == 1 else MultiSink(sinks, logger=logger)
    return GuardedSink(inner, logger=logger)

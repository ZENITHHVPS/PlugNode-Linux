"""Status snapshot shared with the dashboard and with health checks.

The service rewrites <state_dir>/status.json every few seconds.  The write is
atomic (write to a temporary file in the same directory, then rename), so a
reader - the dashboard, ``sensorctl status`` or a benchmark script - can
never observe a half-written file even if the service is killed mid-update.
On a read-only root filesystem state_dir is a tmpfs under /run, which is
exactly where volatile state belongs.
"""

import json
import os
import tempfile
import threading
import time

STATUS_VERSION = 1


class StatusBoard(object):
    def __init__(self, device_id, path, version="1.0.0"):
        self.device_id = device_id
        self.path = path
        self.version = version
        self.started_mono = time.monotonic()
        self._entries = {}
        self._lock = threading.Lock()
        self._sink_stats = {}

    # -- per sensor ------------------------------------------------------

    def register(self, spec):
        with self._lock:
            self._entries[spec["id"]] = {
                "id": spec["id"],
                "type": spec["type"],
                "gpio": spec["gpio"],
                "backend": spec["backend"],
                "state": "init",
                "reads_ok": 0,
                "reads_failed": 0,
                "init_attempts": 0,
                "consecutive_failures": 0,
                "last_value": None,
                "last_ts": None,
                "last_error": None,
                "started_at": None,
            }

    def update(self, sensor_id, **fields):
        with self._lock:
            entry = self._entries.get(sensor_id)
            if entry is None:
                return
            entry.update(fields)

    def bump(self, sensor_id, field, amount=1):
        with self._lock:
            entry = self._entries.get(sensor_id)
            if entry is not None:
                entry[field] = entry.get(field, 0) + amount

    def set_sink_stats(self, stats):
        with self._lock:
            self._sink_stats = dict(stats)

    def entry(self, sensor_id):
        with self._lock:
            entry = self._entries.get(sensor_id)
            return dict(entry) if entry else None

    # -- whole document --------------------------------------------------

    def snapshot(self):
        with self._lock:
            sensors = [dict(value) for value in self._entries.values()]
            sink = dict(self._sink_stats)
        return {
            "status_version": STATUS_VERSION,
            "device_id": self.device_id,
            "service": "sensord",
            "service_version": self.version,
            "pid": os.getpid(),
            "uptime_s": round(time.monotonic() - self.started_mono, 1),
            "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "sensors": sensors,
            "sink": sink,
        }

    def write(self):
        payload = self.snapshot()
        directory = os.path.dirname(self.path) or "."
        try:
            os.makedirs(directory, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=directory, prefix=".status-")
            try:
                with os.fdopen(fd, "w") as handle:
                    json.dump(payload, handle, indent=2, sort_keys=True)
                    handle.write("\n")
                os.chmod(tmp, 0o644)
                os.replace(tmp, self.path)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            return True
        except OSError:
            # /run may be missing in a bare test harness; not fatal.
            return False


def read_status(path):
    with open(path, "r") as handle:
        return json.load(handle)

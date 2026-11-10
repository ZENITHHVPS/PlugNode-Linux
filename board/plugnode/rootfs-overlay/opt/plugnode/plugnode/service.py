"""The sensor-management service.

Responsibilities (member 2's part of PlugNode Linux):

  * read the supported-device registry and create one worker per sensor;
  * initialise each device, and keep retrying initialisation with an
    exponential backoff instead of dying or requiring a reboot;
  * poll each device at its own rate (one thread per sensor, so a slow DHT11
    read never delays PIR edge detection);
  * convert every measurement into a standardised JSON event and hand it to
    the configured sink;
  * detect read failures, mark the sensor degraded, re-initialise it and
    recover automatically;
  * publish a status snapshot and heartbeat so the dashboard and the
    benchmark scripts have something to observe;
  * reload the registry on SIGHUP and shut down cleanly on SIGTERM/SIGINT
    (that is what the init script's supervisor relies on).

Design note: threads (not processes) because the work is I/O bound and
per-sensor state is shared with the status board.  A stuck driver is bounded
by timeouts on every blocking call, and the supervisor in /etc/init.d
restarts the whole process if it ever stops responding.
"""

import signal
import threading
import time

from . import __version__
from .drivers import create_driver
from .errors import PlugNodeError, RegistryError, SensorReadError
from .events import EventFactory
from .registry import load_registry
from .sinks import build_sink
from .status import StatusBoard

# sensor states reported in the status snapshot
STATE_INIT = "init"           # never successfully initialised yet
STATE_READY = "ready"         # initialised and reading
STATE_DEGRADED = "degraded"   # failing, re-initialisation scheduled
STATE_STOPPED = "stopped"


class SensorWorker(threading.Thread):
    """Owns exactly one sensor: init, sample, publish, recover."""

    def __init__(self, spec, service):
        threading.Thread.__init__(self,
                                  name="sensor-%s" % spec["id"], daemon=True)
        self.spec = spec
        self.service = service
        self.log = service.log
        self.driver = None
        self.stop_event = threading.Event()
        self.state = STATE_INIT
        self.init_attempts = 0
        self.reads_ok = 0
        self.reads_failed = 0
        self.consecutive_failures = 0
        self.last_values = {}
        self.backoff = max(0.1, float(spec["retry_backoff_s"]))
        self.next_attempt = 0.0

    # -- helpers ---------------------------------------------------------

    def _status(self, **fields):
        self.service.board.update(self.spec["id"], **fields)

    def _stopevent(self):
        return (self.stop_event.is_set() or self.service.stopping.is_set())

    def _wait(self, seconds):
        """Sleep, but wake immediately on a stop request."""
        if seconds <= 0:
            return
        end = time.monotonic() + seconds
        while not self._stopevent():
            remaining = end - time.monotonic()
            if remaining <= 0:
                break
            self.stop_event.wait(min(remaining, 0.2))

    def _schedule_retry(self, reason):
        delay = min(self.backoff, float(self.spec["max_backoff_s"]))
        self.next_attempt = time.monotonic() + delay
        self._status(state=self.state, next_retry_in_s=round(delay, 1),
                     last_error=reason)
        self.backoff = min(self.backoff * 2.0, float(self.spec["max_backoff_s"]))

    def _emit(self, event):
        self.service.publish(event)

    # -- lifecycle -------------------------------------------------------

    def _initialise(self):
        self.init_attempts += 1
        self.service.board.bump(self.spec["id"], "init_attempts")
        try:
            driver = create_driver(self.spec, logger=self.log,
                                   state_dir=self.service.config.state_dir)
            driver.probe()
        except (PlugNodeError, OSError, Exception) as exc:   # noqa: B014
            self.driver = None
            self.state = STATE_DEGRADED
            reason = "%s: %s" % (type(exc).__name__, exc)
            self.log.warning("%s: initialisation failed (attempt %d): %s",
                             self.spec["id"], self.init_attempts, reason)
            self._schedule_retry(reason)
            self._emit(self.service.factory.error(
                self.spec, "init_failed", reason,
                {"attempt": self.init_attempts}))
            self._emit(self.service.factory.status(
                self.spec, STATE_DEGRADED,
                {"reason": reason, "attempt": self.init_attempts}))
            return False

        self.driver = driver
        self.state = STATE_READY
        self.consecutive_failures = 0
        self.backoff = max(0.1, float(self.spec["retry_backoff_s"]))
        self.next_attempt = 0.0
        detail = driver.describe()
        self._status(state=STATE_READY, backend=detail.get("backend"),
                     started_at=time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                              time.gmtime()),
                     next_retry_in_s=None, last_error=None)
        self.log.info("%s: initialised on gpio%s using %s (attempt %d)",
                      self.spec["id"], self.spec["gpio"],
                      detail.get("backend"), self.init_attempts)
        self._emit(self.service.factory.status(
            self.spec, STATE_READY,
            {"backend": detail.get("backend"),
             "init_attempts": self.init_attempts}))
        return True

    def _handle_read_failure(self, exc):
        self.reads_failed += 1
        self.consecutive_failures += 1
        reason = str(exc) or type(exc).__name__
        self._status(reads_failed=self.reads_failed,
                     consecutive_failures=self.consecutive_failures,
                     last_error=reason)

        # log/emit the first failure and then one per max_read_failures to
        # keep a flapping sensor from flooding the log and the MQTT topic
        boundary = max(1, int(self.spec["max_read_failures"]))
        if (self.consecutive_failures == 1 or
                self.consecutive_failures % boundary == 0):
            self.log.warning("%s: read failed (%d in a row): %s",
                             self.spec["id"], self.consecutive_failures, reason)
            self._emit(self.service.factory.error(
                self.spec, "read_failed", reason,
                {"consecutive_failures": self.consecutive_failures}))

        if self.consecutive_failures >= max(1, int(self.spec["max_read_failures"])):
            # the device is gone, not just noisy: re-initialise it
            self.log.warning("%s: %d consecutive read failures, "
                             "re-initialising the device",
                             self.spec["id"], self.consecutive_failures)
            try:
                self.driver.close()
            except Exception:                          # pragma: no cover
                pass
            self.driver = None
            self.state = STATE_DEGRADED
            self.consecutive_failures = 0
            self._schedule_retry(reason)
            self._emit(self.service.factory.status(
                self.spec, STATE_DEGRADED,
                {"reason": reason, "action": "reinitialise"}))

    def _publish_readings(self, readings):
        for item in readings:
            metric = item["metric"]
            value = item["value"]
            unit = item.get("unit", "")
            extra = item.get("extra")
            self.last_values[metric] = value
            if metric == "motion":
                event = self.service.factory.motion(
                    self.spec, bool(value), extra)
            else:
                event = self.service.factory.reading(
                    self.spec, metric, value, unit, extra)
            self._emit(event)
        if readings:
            self._status(last_values=dict(self.last_values),
                         last_ts=time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                               time.gmtime()),
                         last_value=readings[-1]["value"],
                         state=STATE_READY)

    def run(self):
        self.log.debug("%s: worker started", self.spec["id"])
        interval = float(self.spec["poll_interval_s"])
        while not self._stopevent():
            if self.driver is None:
                if time.monotonic() < self.next_attempt:
                    self._wait(0.2)
                    continue
                if not self._initialise():
                    continue

            started = time.monotonic()
            try:
                readings = self.driver.read()
            except SensorReadError as exc:
                self._handle_read_failure(exc)
            except PlugNodeError as exc:
                self._handle_read_failure(exc)
            except Exception as exc:                   # defensive: never die
                self.log.exception("%s: unexpected driver error",
                                   self.spec["id"])
                self._handle_read_failure(exc)
            else:
                self.reads_ok += 1
                if self.state != STATE_READY:
                    self.log.info("%s: recovered, back to ready",
                                  self.spec["id"])
                    self.state = STATE_READY
                    self._emit(self.service.factory.status(
                        self.spec, STATE_READY, {"reason": "recovered"}))
                self.service.board.update(self.spec["id"],
                                          reads_ok=self.reads_ok,
                                          consecutive_failures=0)
                self._publish_readings(readings)

            elapsed = time.monotonic() - started
            self._wait(max(0.0, interval - elapsed))

        self.close()
        self.state = STATE_STOPPED
        self._status(state=STATE_STOPPED)
        self.log.info("%s: worker stopped", self.spec["id"])

    def close(self):
        if self.driver is not None:
            try:
                self.driver.close()
            except Exception:                          # pragma: no cover
                pass
            self.driver = None


class SensorService(object):
    """Supervises all workers, the sink and the status snapshot."""

    def __init__(self, config, logger):
        self.config = config
        self.log = logger
        self.stopping = threading.Event()
        self.registry = load_registry(config.registry_path)
        self.factory = EventFactory(config.device_id)
        self.board = StatusBoard(config.device_id, config.status_path,
                                 version=__version__)
        self.sink = build_sink(config, logger=logger)
        self.workers = []
        self.started_mono = time.monotonic()
        self._reload_requested = threading.Event()
        self._signals_installed = False

        for warning in self.registry.warnings:
            self.log.warning("registry: %s", warning)
        if self.registry.device_id and \
                self.registry.device_id != config.device_id:
            self.log.warning("registry device_id %r differs from config %r",
                             self.registry.device_id, config.device_id)

    # -- publication -----------------------------------------------------

    def publish(self, event):
        self.sink.emit(event)

    # -- lifecycle -------------------------------------------------------

    def _spawn_workers(self):
        stagger = self.config.get_float("sensord", "sensor_stagger_ms") / 1000.0
        self.workers = []
        for spec in self.registry.enabled:
            self.board.register(spec)
            worker = SensorWorker(spec, self)
            worker.start()
            self.workers.append(worker)
            if stagger:
                # stagger start-up so two sensors do not fight over the CPU
                # during their timing critical first read
                time.sleep(stagger)

    def start(self):
        self.log.info("sensord %s starting: device=%s sensors=%d sink=%s",
                      __version__, self.config.device_id,
                      len(self.registry.enabled), self.sink.stats().get("kind"))
        for spec in self.registry.enabled:
            self.log.info("registry: %s type=%s gpio=%s backend=%s every %.2fs",
                          spec["id"], spec["type"], spec["gpio"],
                          spec["backend"], spec["poll_interval_s"])
        self._spawn_workers()
        self.board.write()

    def _install_signals(self):
        def _handler(signum, _frame):
            if signum in (signal.SIGTERM, signal.SIGINT):
                self.log.info("received %s, shutting down",
                              signal.Signals(signum).name)
                self.stopping.set()
            elif signum == signal.SIGHUP:
                self.log.info("received SIGHUP, reloading the registry")
                self._reload_requested.set()

        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            try:
                signal.signal(signum, _handler)
            except (ValueError, OSError):
                # not the main thread (tests) - caller stops us explicitly
                return
        self._signals_installed = True

    def reload_registry(self):
        """Re-read sensors.json and restart the workers (SIGHUP target)."""
        path = self.config.registry_path
        try:
            registry = load_registry(path)
        except RegistryError as exc:
            # keep the old, working configuration; a broken edit must not
            # take the running gateway down
            self.log.error("registry reload failed, keeping current "
                           "configuration: %s", exc)
            return False

        self.log.info("registry reloaded: %d enabled sensor(s)",
                      len(registry.enabled))
        self._stop_workers()
        self.registry = registry
        for warning in registry.warnings:
            self.log.warning("registry: %s", warning)
        self._spawn_workers()
        return True

    def _stop_workers(self):
        """Stop and join the current workers without stopping the service."""
        for worker in self.workers:
            worker.stop_event.set()
        for worker in self.workers:
            worker.join(timeout=5.0)
        self.workers = []

    def run(self):
        self._install_signals()
        self.start()
        status_interval = max(1.0, self.config.get_float(
            "sensord", "status_interval_s"))
        heartbeat = max(0.0, self.config.get_float("sensord", "heartbeat_s"))
        next_status = time.monotonic() + status_interval
        next_heartbeat = time.monotonic() + heartbeat if heartbeat else None

        while not self.stopping.is_set():
            self.stopping.wait(0.25)
            now = time.monotonic()
            if now >= next_status:
                next_status = now + status_interval
                self.board.set_sink_stats(self.sink.stats())
                self.board.write()
            if next_heartbeat is not None and now >= next_heartbeat:
                next_heartbeat = now + heartbeat
                self.publish(self.factory.status(
                    None, "heartbeat",
                    {"uptime_s": round(now - self.started_mono, 1),
                     "sensors": len(self.workers),
                     "sink": self.sink.stats()}))
            if self._reload_requested.is_set():
                self._reload_requested.clear()
                self.reload_registry()

        return self.shutdown()

    def shutdown(self):
        self.log.info("stopping sensor workers")
        self.stopping.set()
        deadline = time.monotonic() + 5.0
        for worker in self.workers:
            worker.join(timeout=max(0.1, deadline - time.monotonic()))
        self.board.set_sink_stats(self.sink.stats())
        self.board.write()
        self.sink.close()
        self.log.info("sensord stopped")
        return 0

    # -- introspection ---------------------------------------------------

    def health(self):
        entries = [self.board.entry(spec["id"]) for spec in
                   self.registry.enabled]
        ready = [e for e in entries if e and e["state"] == STATE_READY]
        return {
            "ok": len(ready) == len(entries) and bool(entries),
            "sensors_total": len(entries),
            "sensors_ready": len(ready),
            "sink": self.sink.stats(),
        }

"""GPIO access backends.

Linux gives userspace three ways to touch a GPIO, and this module abstracts
all of them behind one object with ``read()`` / ``close()``:

    gpiod   libgpiod command line tools (gpioget) -> /dev/gpiochipN, the
            modern character-device interface.  libgpiod v1 and v2 use
            different flag spellings, so each known invocation is probed
            once at start-up and the first one that works is cached.
    sysfs   /sys/class/gpio (legacy interface; one small read() per sample,
            cheapest option for high-rate polling such as the PIR sensor)
    mock    scripted values - lets the whole service be developed, tested
            and demonstrated on a laptop with no Raspberry Pi attached.

The service never talks to sysfs or to gpioget directly; it asks
``open_line()`` for a backend, which is why swapping the hardware access
method is a one-line configuration change.
"""

import errno
import os
import subprocess
import threading

from .errors import GpioError

SYSFS_ROOT = "/sys/class/gpio"
DEFAULT_CHIP = "gpiochip0"


def _pin_to_offset(pin):
    try:
        pin = int(pin)
    except (TypeError, ValueError):
        raise GpioError("GPIO pin %r is not an integer" % (pin,))
    if pin < 0:
        raise GpioError("GPIO pin %r is negative" % (pin,))
    return pin


class Line(object):
    """One readable GPIO input line."""

    backend = "none"

    def read(self):
        raise NotImplementedError

    def close(self):
        pass

    def describe(self):
        return self.backend


class GpiodLine(Line):
    """libgpiod command line backend (character device)."""

    backend = "gpiod"

    # (chip, pin) are appended to each candidate; the first working wins.
    CANDIDATES = (
        ("-B", "pull-up"),          # libgpiod >= 1.6 / v2 bias syntax
        ("--bias=pull-up",),
        ("-B", "up"),
        (),
    )

    _cache = {}
    _cache_lock = threading.Lock()

    def __init__(self, pin, chip=DEFAULT_CHIP, logger=None):
        self.pin = _pin_to_offset(pin)
        self.chip = chip
        self.log = logger
        self._args = self._resolve_args()
        self.read()                     # fail fast if the line is unusable

    def _resolve_args(self):
        key = self.chip
        with self._cache_lock:
            cached = GpiodLine._cache.get(key)
        if cached is not None:
            return cached

        errors = []
        for extra in self.CANDIDATES:
            args = ["gpioget"] + list(extra) + [self.chip, str(self.pin)]
            try:
                proc = subprocess.run(args, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, timeout=3)
            except FileNotFoundError:
                raise GpioError(
                    "gpioget not found: enable BR2_PACKAGE_LIBGPIOD and "
                    "BR2_PACKAGE_LIBGPIOD_TOOLS, or use the sysfs backend")
            except subprocess.TimeoutExpired:
                errors.append("%s -> timeout" % " ".join(args))
                continue
            if proc.returncode == 0:
                with self._cache_lock:
                    GpiodLine._cache[key] = tuple(extra)
                if self.log:
                    self.log.debug("gpiod invocation: gpioget %s %s <pin>",
                                   " ".join(extra), self.chip)
                return tuple(extra)
            errors.append("%s -> %s" % (" ".join(args),
                                        proc.stderr.decode().strip() or
                                        "rc=%d" % proc.returncode))
        raise GpioError("no working gpioget invocation for %s: %s"
                        % (self.chip, "; ".join(errors)))

    def read(self):
        args = ["gpioget"] + list(self._args) + [self.chip, str(self.pin)]
        try:
            proc = subprocess.run(args, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, timeout=3)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise GpioError("gpioget failed on %s:%d: %s"
                            % (self.chip, self.pin, exc))
        if proc.returncode != 0:
            raise GpioError("gpioget %s:%d exited %d: %s"
                            % (self.chip, self.pin, proc.returncode,
                               proc.stderr.decode().strip()))
        return _parse_gpioget(proc.stdout.decode())

    def describe(self):
        return "gpiod:%s:%d" % (self.chip, self.pin)


def _parse_gpioget(text):
    """Accept the output of both libgpiod generations.

    v1: ``17=active`` / ``17=inactive`` / ``1`` (with --numeric)
    v2: ``1`` / ``0``
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        raise GpioError("gpioget produced no output")
    token = lines[-1]
    if "=" in token:
        token = token.rsplit("=", 1)[1].strip()
    token = token.lower()
    if token in ("1", "active", "high", "true"):
        return 1
    if token in ("0", "inactive", "low", "false"):
        return 0
    raise GpioError("cannot parse gpioget output: %r" % text)


class SysfsLine(Line):
    """Legacy /sys/class/gpio input line."""

    backend = "sysfs"

    def __init__(self, pin, active_low=False, logger=None):
        self.pin = _pin_to_offset(pin)
        self.active_low = bool(active_low)
        self.log = logger
        self.base = os.path.join(SYSFS_ROOT, "gpio%d" % self.pin)

        if not os.path.isdir(SYSFS_ROOT):
            raise GpioError(
                "sysfs GPIO interface missing: kernel is built without "
                "CONFIG_GPIO_SYSFS (use the gpiod or iio backend)")

        if not os.path.isdir(self.base):
            try:
                self._write(os.path.join(SYSFS_ROOT, "export"), str(self.pin))
            except GpioError as exc:
                if "Device or resource busy" not in str(exc):
                    raise
            for _ in range(200):
                if os.path.isdir(self.base):
                    break
                import time
                time.sleep(0.001)
            if not os.path.isdir(self.base):
                raise GpioError("gpio%d did not appear in sysfs" % self.pin)

        self._write(os.path.join(self.base, "direction"), "in")
        try:
            self._fd = os.open(os.path.join(self.base, "value"), os.O_RDONLY)
        except OSError as exc:
            raise GpioError("cannot open %s/value: %s" % (self.base, exc))

    @staticmethod
    def _write(path, value):
        try:
            with open(path, "w") as handle:
                handle.write(value)
        except OSError as exc:
            raise GpioError("cannot write %r to %s: %s" % (value, path, exc))

    def read(self):
        try:
            os.lseek(self._fd, 0, os.SEEK_SET)
            data = os.read(self._fd, 1)
        except OSError as exc:
            if exc.errno == errno.EIO:
                raise GpioError("gpio%d read failed (errno EIO)" % self.pin)
            raise GpioError("gpio%d read failed: %s" % (self.pin, exc))
        if not data:
            raise GpioError("gpio%d returned no data" % self.pin)
        value = 1 if data[:1] in (b"1", "1") else 0
        return (1 - value) if self.active_low else value

    def close(self):
        try:
            os.close(self._fd)
        except (OSError, AttributeError):
            pass

    def describe(self):
        return "sysfs:gpio%d" % self.pin


class MockLine(Line):
    """Scripted input line for development and automated tests.

    ``values`` may be an int, a list (cycled on every read) or a callable.
    """

    backend = "mock"

    def __init__(self, pin, values=0, logger=None):
        self.pin = pin
        self._values = values
        self._index = 0
        self.reads = 0

    def read(self):
        self.reads += 1
        values = self._values
        if callable(values):
            return int(values())
        if isinstance(values, (list, tuple)):
            if not values:
                return 0
            value = values[self._index % len(values)]
            self._index += 1
            return int(value)
        return int(values)

    def describe(self):
        return "mock:gpio%s" % self.pin


def open_line(pin, backend="auto", chip=DEFAULT_CHIP, active_low=False,
              mock_values=0, logger=None):
    """Create a GPIO input line with the requested backend.

    ``backend="auto"`` prefers the character-device interface and falls back
    to sysfs, which is what a fresh image needs when libgpiod tools are not
    installed yet.
    """
    backend = (backend or "auto").lower()
    if backend == "mock":
        return MockLine(pin, values=mock_values, logger=logger)
    if backend == "gpiod":
        return GpiodLine(pin, chip=chip, logger=logger)
    if backend == "sysfs":
        return SysfsLine(pin, active_low=active_low, logger=logger)
    if backend != "auto":
        raise GpioError("unknown GPIO backend %r" % (backend,))

    errors = []
    for factory in (lambda: GpiodLine(pin, chip=chip, logger=logger),
                    lambda: SysfsLine(pin, active_low=active_low,
                                      logger=logger)):
        try:
            line = factory()
        except GpioError as exc:
            errors.append(str(exc))
            continue
        if logger:
            logger.info("gpio%d using %s backend", pin, line.describe())
        return line
    raise GpioError("no usable GPIO backend for gpio%s: %s"
                    % (pin, " | ".join(errors)))

#!/usr/bin/env python3
"""
PIR Motion Sensor Driver
Pin: GPIO 17 (Physical Pin 11)
Order of attempts: libgpiod v2 (Python), v2 CLI, v1 (Python), v1 CLI, simulation.
"""
import subprocess
import sys
import time

GPIO_CHIP = "gpiochip0"
PIR_PIN = 17

try:
    import gpiod
    HAS_GPIOD = True
except ImportError:
    gpiod = None
    HAS_GPIOD = False


class PIRReader:
    def __init__(self, chip_name=GPIO_CHIP, line_offset=PIR_PIN):
        self.chip_name = chip_name
        self.line_offset = line_offset
        self.chip = None
        self.line = None
        self.request = None
        self.active_value = None
        self.mode = "sim"
        self._init_hardware()

    def _cli(self, args):
        return subprocess.run(args, capture_output=True, text=True, timeout=1)

    def _init_hardware(self):
        path = self.chip_name if self.chip_name.startswith("/") else "/dev/" + self.chip_name

        # 1. libgpiod v2 Python bindings
        if HAS_GPIOD and hasattr(gpiod, "request_lines"):
            try:
                from gpiod.line import Direction, Value
                self.request = gpiod.request_lines(
                    path, consumer="plugnode_pir",
                    config={self.line_offset: gpiod.LineSettings(direction=Direction.INPUT)})
                self.active_value = Value.ACTIVE
                self.mode = "gpiod_v2"
                print(f"[PIR] Initialized on {path} line {self.line_offset} (libgpiod v2)")
                return
            except Exception as e:
                print(f"[PIR] libgpiod v2 init failed: {e}", file=sys.stderr)

        # 2. libgpiod v2 command line:  gpioget -c gpiochip0 17  ->  "17"=active
        try:
            res = self._cli(["gpioget", "-c", self.chip_name, str(self.line_offset)])
            if res.returncode == 0:
                self.mode = "cli_v2"
                print(f"[PIR] Initialized on {self.chip_name} line {self.line_offset} (gpioget v2 CLI)")
                return
        except Exception:
            pass

        # 3. libgpiod v1 Python bindings
        if HAS_GPIOD and hasattr(gpiod, "Chip"):
            try:
                self.chip = gpiod.Chip(self.chip_name)
                self.line = self.chip.get_line(self.line_offset)
                self.line.request(consumer="plugnode_pir", type=gpiod.LINE_REQ_DIR_IN)
                self.mode = "gpiod_v1"
                print(f"[PIR] Initialized on {self.chip_name} line {self.line_offset} (libgpiod v1)")
                return
            except Exception:
                pass

        # 4. libgpiod v1 command line:  gpioget gpiochip0 17  ->  1
        try:
            res = self._cli(["gpioget", self.chip_name, str(self.line_offset)])
            if res.returncode == 0:
                self.mode = "cli_v1"
                print(f"[PIR] Initialized on {self.chip_name} line {self.line_offset} (gpioget v1 CLI)")
                return
        except Exception:
            pass

        print("[PIR] Hardware not detected. Running in SIMULATION mode.")
        self.mode = "sim"

    def read_motion(self, tick=0):
        try:
            if self.mode == "gpiod_v2":
                return self.request.get_value(self.line_offset) == self.active_value
            if self.mode == "gpiod_v1" and self.line:
                return bool(self.line.get_value())
            if self.mode == "cli_v2":
                res = self._cli(["gpioget", "-c", self.chip_name, str(self.line_offset)])
                return res.stdout.strip().endswith("=active")
            if self.mode == "cli_v1":
                res = self._cli(["gpioget", self.chip_name, str(self.line_offset)])
                return res.stdout.strip() == "1"
            return (tick % 6 == 0 and tick > 0)
        except Exception as e:
            print(f"[PIR:WARN] Read error: {e}", file=sys.stderr)
            return False

    def close(self):
        try:
            if self.mode == "gpiod_v2" and self.request:
                self.request.release()
            elif self.mode == "gpiod_v1" and self.line:
                self.line.release()
                self.chip.close()
        except Exception:
            pass


if __name__ == "__main__":
    reader = PIRReader()
    t = 0
    try:
        while True:
            if reader.read_motion(t):
                print(f"[{time.strftime('%H:%M:%S')}] [EVENT] Motion detected on GPIO {PIR_PIN}")
            time.sleep(0.5)
            t += 1
    except KeyboardInterrupt:
        reader.close()
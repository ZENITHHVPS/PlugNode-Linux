#!/usr/bin/env python3
"""
PIR Motion Sensor Driver (Final)
Pin: GPIO 17 (Physical Pin 11)
"""
import subprocess
import sys
import time

GPIO_CHIP = "gpiochip0"
PIR_PIN = 17

# Try importing gpiod Python bindings; fallback to gpioget CLI or simulation
try:
    import gpiod
    HAS_GPIOD = True
except ImportError:
    HAS_GPIOD = False


class PIRReader:
    def __init__(self, chip_name=GPIO_CHIP, line_offset=PIR_PIN):
        self.chip_name = chip_name
        self.line_offset = line_offset
        self.chip = None
        self.line = None
        self.mode = "sim"
        self._init_hardware()

    def _init_hardware(self):
        if HAS_GPIOD:
            try:
                self.chip = gpiod.Chip(self.chip_name)
                self.line = self.chip.get_line(self.line_offset)
                self.line.request(consumer="plugnode_pir", type=gpiod.LINE_REQ_DIR_IN)
                self.mode = "gpiod_v1"
                print(f"[PIR] Initialized on {self.chip_name} line {self.line_offset} (libgpiod)")
                return
            except Exception:
                pass

        # Fallback: check if /dev/gpiochip0 exists and use Buildroot's gpioget tool
        try:
            res = subprocess.run(["gpioget", self.chip_name, str(self.line_offset)],
                                 capture_output=True, text=True, timeout=1)
            if res.returncode == 0:
                self.mode = "cli"
                print(f"[PIR] Initialized on {self.chip_name} line {self.line_offset} (gpioget CLI)")
                return
        except Exception:
            pass

        print("[PIR] Hardware not detected. Running in SIMULATION mode.")
        self.mode = "sim"

    def read_motion(self, tick=0):
        try:
            if self.mode == "gpiod_v1" and self.line:
                return bool(self.line.get_value())
            elif self.mode == "cli":
                res = subprocess.run(["gpioget", self.chip_name, str(self.line_offset)],
                                     capture_output=True, text=True, timeout=1)
                return res.stdout.strip() == "1"
            else:
                return (tick % 6 == 0 and tick > 0)
        except Exception as e:
            print(f"[PIR:WARN] Read error: {e}", file=sys.stderr)
            return False

    def close(self):
        if self.mode == "gpiod_v1" and self.line:
            try:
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
                print(f"[{time.strftime('%H:%M:%S')}] [EVENT] Motion Detected on GPIO 17!")
            time.sleep(0.5)
            t += 1
    except KeyboardInterrupt:
        reader.close()
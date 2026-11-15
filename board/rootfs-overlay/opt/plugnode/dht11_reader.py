#!/usr/bin/env python3
"""
DHT11 Temperature & Humidity Driver (Final)
Pin: GPIO 4 (Physical Pin 7)
"""
import glob
import random
import sys
import time

DHT_PIN = 4

try:
    import board
    import adafruit_dht
    HAS_ADAFRUIT = True
except (ImportError, NotImplementedError, Exception):
    HAS_ADAFRUIT = False


class DHT11Reader:
    def __init__(self, max_retries=5):
        self.max_retries = max_retries
        self.consecutive_faults = 0
        self.device = None
        self.iio_path = None
        self.mode = "sim"
        self._init_sensor()

    def _init_sensor(self):
        # 1. Check if Linux Kernel IIO DHT11 driver is active (/sys/bus/iio/devices/iio:device*)
        iio_Devs = glob.glob("/sys/bus/iio/devices/iio:device*")
        if iio_Devs:
            self.iio_path = iio_Devs[0]
            self.mode = "iio"
            print(f"[DHT11] Initialized via Linux Kernel IIO driver at {self.iio_path}")
            return

        # 2. Check if Adafruit CircuitPython DHT is available
        if HAS_ADAFRUIT:
            try:
                self.device = adafruit_dht.DHT11(board.D4)
                self.mode = "adafruit"
                print("[DHT11] Initialized on GPIO 4 (adafruit_dht)")
                return
            except Exception as e:
                print(f"[DHT11:WARN] Adafruit init failed: {e}", file=sys.stderr)

        print("[DHT11] Hardware driver unavailable or running on PC. Using fallback/simulation mode.")
        self.mode = "sim"

    def read_metrics(self):
        if self.mode == "iio":
            try:
                with open(f"{self.iio_path}/in_temp_input", "r") as f:
                    temp = round(int(f.read().strip()) / 1000.0, 1)
                with open(f"{self.iio_path}/in_humidityrelative_input", "r") as f:
                    hum = round(int(f.read().strip()) / 1000.0, 1)
                self.consecutive_faults = 0
                return temp, hum
            except Exception as e:
                self.consecutive_faults += 1
                raise IOError(f"IIO DHT11 transient read error: {e}")

        elif self.mode == "adafruit" and self.device:
            try:
                t = self.device.temperature
                h = self.device.humidity
                if t is not None and h is not None:
                    self.consecutive_faults = 0
                    return round(float(t), 1), round(float(h), 1)
                raise IOError("Empty reading")
            except RuntimeError as e:
                self.consecutive_faults += 1
                raise IOError(f"Checksum/timing glitch: {e}")

        else:
            # Simulation / Fallback mode with realistic 15% fault test
            if random.random() < 0.15:
                self.consecutive_faults += 1
                raise IOError("Simulated single-wire checksum mismatch")
            self.consecutive_faults = 0
            return round(random.uniform(24.0, 28.5), 1), round(random.uniform(45.0, 62.0), 1)

    def close(self):
        if self.mode == "adafruit" and self.device:
            try:
                self.device.exit()
            except Exception:
                pass


if __name__ == "__main__":
    dht = DHT11Reader()
    try:
        while True:
            try:
                t, h = dht.read_metrics()
                print(f"[{time.strftime('%H:%M:%S')}] [OK] Temp: {t}C | Humidity: {h}%")
            except IOError as err:
                print(f"[{time.strftime('%H:%M:%S')}] [WARN] {err} (Faults: {dht.consecutive_faults})")
            time.sleep(2.5)
    except KeyboardInterrupt:
        dht.close()
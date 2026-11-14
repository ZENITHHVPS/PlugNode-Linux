#!/usr/bin/env python3
"""
PlugNode Linux - Unified Sensor Management Service (Member 2 Final)
Integrates DHT11 & PIR, Device Registry, Fault Recovery, and hooks for Member 3 & 4.
"""
import json
import logging
import signal
import sys
import threading
import time

from dht11_reader import DHT11Reader
from pir_reader import PIRReader

# Optional Auto-Integration with Member 3 (Storage) & Member 4 (MQTT)
try:
    from mqtt_publisher import publish_sensor_data
    HAS_MQTT = True
except ImportError:
    HAS_MQTT = False

try:
    from persistent_queue import enqueue_reading
    HAS_QUEUE = True
except ImportError:
    HAS_QUEUE = False

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)

DEVICE_REGISTRY = {
    "dht11": {
        "device_id": "sensor-env-01",
        "pin": 4,
        "poll_interval": 3.0,
        "max_retries": 5
    },
    "pir": {
        "device_id": "sensor-motion-01",
        "pin": 17,
        "poll_interval": 0.5
    }
}

running = True


def handle_sigterm(signum, frame):
    global running
    logging.info(f"Received signal {signum}. Stopping Sensor Manager gracefully...")
    running = False


signal.signal(signal.SIGTERM, handle_sigterm)
signal.signal(signal.SIGINT, handle_sigterm)


def make_payload(device_id, reading_type, unit, value):
    return {
        "device_id": device_id,
        "type": reading_type,
        "unit": unit,
        "value": value,
        "timestamp": int(time.time())
    }


def dispatch_payload(payload):
    """Sends JSON to stdout, Member 4 MQTT, and falls back to Member 3 Queue on failure."""
    json_str = json.dumps(payload)
    logging.info(f"PAYLOAD: {json_str}")

    # Always write latest reading to /tmp/plugnode_latest.json for easy CLI inspection
    try:
        with open("/tmp/plugnode_latest.json", "a") as f:
            f.write(json_str + "\n")
    except Exception:
        pass

    sent = False
    if HAS_MQTT:
        try:
            sent = publish_sensor_data(payload)
        except Exception as e:
            logging.warning(f"MQTT publish failed: {e}")
            sent = False

    if not sent and HAS_QUEUE:
        try:
            enqueue_reading(payload)
            logging.info("Buffered reading to Member 3 persistent storage queue.")
        except Exception as e:
            logging.error(f"Queue write failed: {e}")


def dht11_loop():
    cfg = DEVICE_REGISTRY["dht11"]
    reader = DHT11Reader(max_retries=cfg["max_retries"])
    while running:
        try:
            temp, hum = reader.read_metrics()
            if temp is not None and hum is not None:
                dispatch_payload(make_payload(cfg["device_id"], "temperature", "celsius", temp))
                dispatch_payload(make_payload(cfg["device_id"], "humidity", "percent", hum))
        except IOError as err:
            logging.warning(f"DHT11 Read Glitch: {err} (Consecutive: {reader.consecutive_faults})")
            if reader.consecutive_faults >= cfg["max_retries"]:
                logging.error("DHT11 exceeded max retries! Re-initializing sensor driver...")
                reader.close()
                time.sleep(1)
                reader._init_sensor()
        except Exception as e:
            logging.error(f"Unexpected DHT11 error: {e}")

        time.sleep(cfg["poll_interval"])
    reader.close()


def pir_loop():
    cfg = DEVICE_REGISTRY["pir"]
    reader = PIRReader(line_offset=cfg["pin"])
    tick = 0
    last_state = False
    while running:
        try:
            motion = reader.read_motion(tick)
            if motion and not last_state:
                dispatch_payload(make_payload(cfg["device_id"], "motion", "boolean", True))
            last_state = motion
            tick += 1
        except Exception as e:
            logging.error(f"PIR error: {e}")
        time.sleep(cfg["poll_interval"])
    reader.close()


def main():
    logging.info("=== PlugNode Linux Sensor Manager Starting ===")
    logging.info(f"Device Registry: {json.dumps(DEVICE_REGISTRY)}")

    t1 = threading.Thread(target=dht11_loop, daemon=True)
    t2 = threading.Thread(target=pir_loop, daemon=True)
    t1.start()
    t2.start()

    while running:
        time.sleep(0.5)

    logging.info("=== PlugNode Linux Sensor Manager Stopped ===")


if __name__ == "__main__":
    main()
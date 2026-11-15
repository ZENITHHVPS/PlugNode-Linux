#!/usr/bin/env python3
"""Member 4: MQTT publisher. publish_sensor_data() returns True only if the broker acknowledged the message."""
import json
import os
import threading
import time

try:
    import paho.mqtt.client as mqtt
except ImportError:
    mqtt = None

MQTT_HOST = os.environ.get("PLUGNODE_MQTT_HOST", "localhost")
MQTT_PORT = 1883
TOPIC_PREFIX = "plugnode/sensors"        # plugnode/sensors/temperature, /humidity, /motion

_client = None
_lock = threading.Lock()


def _make_client():
    cid = f"plugnode_{os.getpid()}"       # unique per process: sensor_manager and buffer_manager must not share an ID
    try:
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid)   # paho 2.x
    except AttributeError:
        c = mqtt.Client(client_id=cid)                                      # paho 1.x
    c.connect_async(MQTT_HOST, MQTT_PORT, keepalive=30)
    c.reconnect_delay_set(min_delay=1, max_delay=5)
    c.loop_start()                        # background thread reconnects automatically
    for _ in range(10):                   # give the first connection up to 1 s
        if c.is_connected():
            break
        time.sleep(0.1)
    return c


def publish_sensor_data(payload):
    """Called by sensor_manager and buffer_manager. False means 'not delivered', so the caller queues it."""
    global _client
    if mqtt is None:
        return False
    try:
        with _lock:
            if _client is None:
                _client = _make_client()
            c = _client
        if not c.is_connected():
            return False                  # don't let paho hold it internally, or it could arrive twice
        topic = f"{TOPIC_PREFIX}/{payload.get('type', 'unknown')}"
        info = c.publish(topic, json.dumps(payload), qos=1)
        info.wait_for_publish(timeout=2)
        return info.is_published()
    except Exception:
        return False
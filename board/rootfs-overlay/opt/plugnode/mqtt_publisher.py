#!/usr/bin/env python3
"""
MQTT Publisher Driver (Member 4 Final)
Compatible with Member 2's sensor_manager.py dispatch contract.
Publishes JSON telemetry to local Mosquitto MQTT broker (localhost:1883).
"""
import json
import sys

try:
    import paho.mqtt.client as mqtt
    HAS_PAHO = True
except ImportError:
    HAS_PAHO = False

MQTT_BROKER = "127.0.0.1"
MQTT_PORT = 1883
MQTT_TOPIC = "plugnode/sensors"

_client = None


def _get_client():
    global _client
    if not HAS_PAHO:
        return None
    if _client is None:
        try:
            # Initialize MQTT client (supports paho-mqtt v1.x and v2.x)
            if hasattr(mqtt, "CallbackAPIVersion"):
                _client = mqtt.Client(
                    client_id="plugnode_publisher",
                    callback_api_version=mqtt.CallbackAPIVersion.VERSION1
                )
            else:
                _client = mqtt.Client(client_id="plugnode_publisher")

            _client.connect(MQTT_BROKER, MQTT_PORT, keepalive=30)
            _client.loop_start()
        except Exception as e:
            print(f"[MQTT:WARN] Connection to broker at {MQTT_BROKER}:{MQTT_PORT} failed: {e}", file=sys.stderr)
            _client = None
    return _client


def publish_sensor_data(payload_dict):
    """
    Called automatically by Member 2's sensor_manager.py.
    Takes sensor dictionary payload and publishes to MQTT topic 'plugnode/sensors'.
    Returns True on success, False on failure (triggering persistent queue backup).
    """
    if not HAS_PAHO:
        return False

    client = _get_client()
    if client is None:
        return False

    try:
        payload_str = json.dumps(payload_dict)
        info = client.publish(MQTT_TOPIC, payload_str, qos=1)
        # Check if publish was successful
        return info.rc == mqtt.MQTT_ERR_SUCCESS
    except Exception as e:
        print(f"[MQTT:ERROR] Publish execution failed: {e}", file=sys.stderr)
        global _client
        if _client:
            try:
                _client.loop_stop()
                _client.disconnect()
            except Exception:
                pass
            _client = None
        return False


if __name__ == "__main__":
    # Standalone module verification test
    sample_payload = {
        "device_id": "sensor-env-01",
        "type": "temperature",
        "unit": "celsius",
        "value": 26.5,
        "timestamp": 1794589181
    }
    result = publish_sensor_data(sample_payload)
    print(f"Standalone MQTT Publish Test Result: {result}")
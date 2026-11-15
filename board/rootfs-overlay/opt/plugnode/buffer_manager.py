#!/usr/bin/env python3
"""Member 3: delivers queued readings through Member 4's MQTT publisher once the broker is back."""
import logging, signal, sys, time
import persistent_queue as q

try:
    from mqtt_publisher import publish_sensor_data
except ImportError:
    publish_sensor_data = None

logging.basicConfig(level=logging.INFO, format="%(asctime)s [buffer] %(message)s", stream=sys.stdout)
running = True


def _stop(signum, frame):
    global running
    running = False


signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)


def main():
    if publish_sensor_data is None:
        logging.warning("mqtt_publisher not found: buffering only")
    backoff = 2
    while running:
        rows = q.get_queued_readings(50) if publish_sensor_data else []
        sent = []
        for row_id, payload in rows:
            try:
                ok = publish_sensor_data(payload)
            except Exception:
                ok = False
            if not ok:
                break
            sent.append(row_id)
        if sent:
            q.remove_queued_readings(sent)
            logging.info("delivered %d queued readings, %d left", len(sent), q.queue_length())
        drained = bool(rows) and len(sent) == len(rows)
        backoff = min(backoff * 2, 30) if (rows and not drained) else 2
        time.sleep(0.2 if drained else backoff)


if __name__ == "__main__":
    main()
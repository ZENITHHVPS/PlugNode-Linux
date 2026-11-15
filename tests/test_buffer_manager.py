import os, sys, tempfile, threading, time, types, unittest

os.environ["PLUGNODE_DB"] = os.path.join(tempfile.mkdtemp(), "q.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "board", "rootfs-overlay", "opt", "plugnode"))

broker_up = False
sent = []
stub = types.ModuleType("mqtt_publisher")


def publish_sensor_data(payload):
    if not broker_up:
        return False
    sent.append(payload)
    return True


stub.publish_sensor_data = publish_sensor_data
sys.modules["mqtt_publisher"] = stub

import persistent_queue as q
import buffer_manager as bm


class T(unittest.TestCase):
    def test_delivery_after_outage(self):
        global broker_up
        for i in range(5):
            q.enqueue_reading({"value": i, "timestamp": i})
        threading.Thread(target=bm.main, daemon=True).start()
        time.sleep(1)
        self.assertEqual(q.queue_length(), 5)          # broker down: nothing lost, nothing sent
        broker_up = True
        time.sleep(6)                                  # next retry after backoff
        bm.running = False
        self.assertEqual(q.queue_length(), 0)
        self.assertEqual([p["value"] for p in sent], [0, 1, 2, 3, 4])   # delivered, in order


if __name__ == "__main__":
    unittest.main()
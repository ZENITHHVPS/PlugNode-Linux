import os, sys, tempfile, unittest
os.environ["PLUGNODE_DB"] = os.path.join(tempfile.mkdtemp(), "q.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "board", "rootfs-overlay", "opt", "plugnode"))
import persistent_queue as q


class T(unittest.TestCase):
    def test_roundtrip(self):
        for i in range(3):
            self.assertTrue(q.enqueue_reading({"value": i, "timestamp": i}))
        rows = q.get_queued_readings(10)
        self.assertEqual([p["value"] for _, p in rows], [0, 1, 2])
        q.remove_queued_readings([rows[0][0]])
        self.assertEqual(q.queue_length(), 2)


if __name__ == "__main__":
    unittest.main()
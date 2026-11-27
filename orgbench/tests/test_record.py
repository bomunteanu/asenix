import os
import tempfile
import unittest

from orgbench.record import Record, read


class RecordTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "colony", "record.jsonl")

    def tearDown(self):
        self.dir.cleanup()

    def test_events_survive_reopening_in_order(self):
        r = Record(self.path)
        r.append({"kind": "a", "n": 1})
        r.append({"kind": "b", "n": 2})
        r.close()
        again = Record(self.path)
        self.assertEqual([(e["kind"], e["n"]) for e in again.events], [("a", 1), ("b", 2)])
        self.assertTrue(all("t" in e for e in again.events))
        again.append({"kind": "a", "n": 3})
        again.close()
        self.assertEqual([e["n"] for e in read(self.path)], [1, 2, 3])

    def test_a_line_cut_short_by_a_crash_is_dropped(self):
        r = Record(self.path)
        r.append({"kind": "a"})
        r.close()
        with open(self.path, "a") as f:
            f.write('{"kind": "b", "half')
        again = Record(self.path)
        again.append({"kind": "c"})
        again.close()
        self.assertEqual([e["kind"] for e in read(self.path)], ["a", "c"])

    def test_public_events_hide_secrets(self):
        r = Record(self.path)
        r.append({"kind": "submission", "id": 1, "secret": {"held": 42.0}})
        self.assertEqual(r.of("submission")[0]["secret"]["held"], 42.0)
        self.assertNotIn("secret", r.public()[0])
        r.close()

"""Regression checks for the packaged model, chronological split and missing inputs."""
from contextlib import closing
from datetime import datetime, timedelta
import unittest

from app import connect, read_assets
from engine import CLASSES, KEYS, classify


class ProjectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets = read_assets()

    def test_runtime_predictions_reproduce_test_confusion_matrix(self):
        model = self.assets["model"]
        counts = [[0 for _ in CLASSES] for _ in CLASSES]
        with closing(connect()) as db:
            rows = db.execute("SELECT * FROM observations WHERE partition = 'test'")
            for row in rows:
                result = classify(model, {key: row[key] for key in KEYS})
                counts[CLASSES.index(row["incident_type"])][CLASSES.index(result["label"])] += 1
        self.assertEqual(counts, self.assets["evaluation"]["tree"]["matrix"])

    def test_split_is_ordered_with_a_thirty_minute_gap(self):
        with closing(connect()) as db:
            rows = db.execute("SELECT partition, MIN(timestamp), MAX(timestamp), COUNT(*) "
                              "FROM observations GROUP BY partition")
            bounds = {part: (datetime.fromisoformat(a), datetime.fromisoformat(b), n) for part, a, b, n in rows}
        self.assertLess(bounds["train"][1], bounds["gap"][0])
        self.assertLess(bounds["gap"][1], bounds["test"][0])
        self.assertGreaterEqual(bounds["test"][0] - bounds["train"][1], timedelta(minutes=30))
        for part in bounds:
            self.assertEqual(bounds[part][2], self.assets["evaluation"][part])

    def test_blank_value_uses_training_median_in_same_tree(self):
        model = self.assets["model"]
        with closing(connect()) as db:
            row = db.execute("SELECT * FROM observations WHERE record_id=?",
                             (self.assets["overview"]["examples"]["disk_overload"],)).fetchone()
        data = {key: row[key] for key in KEYS}
        data["cpu_usage_pct"] = model["medians"]["cpu_usage_pct"]
        explicit = classify(model, data)
        data["cpu_usage_pct"] = None
        filled = classify(model, data)
        self.assertEqual(filled["path"], explicit["path"])
        self.assertEqual(filled["label"], explicit["label"])
        self.assertEqual(filled["imputed"], ["cpu_usage_pct"])
        for values in ({key: None for key in KEYS}, {**data, "cpu_usage_pct": 101},
                       {**data, "pod_restarts": 1.5}, {**data, "incident_type": "normal"}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                classify(model, values)


if __name__ == "__main__":
    unittest.main()

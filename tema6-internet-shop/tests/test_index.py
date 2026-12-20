"""Эксперимент с индексом на отдельной вспомогательной базе."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from helpers import main


class IndexExperimentTests(unittest.TestCase):
    def test_result_is_stable_and_plan_uses_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp) / "results"
            experiment = main.run_index_experiment(
                rows=10_000, results_dir=results
            )
            self.assertGreater(experiment["result"], 0)
            self.assertIn(
                "idx_bench_orders_status_created", experiment["plan_after"]
            )
            self.assertEqual(len(experiment["timings_before"]), 7)
            self.assertEqual(len(experiment["timings_after"]), 7)
            for name in (
                "explain_before.txt", "explain_after.txt", "index_timings.txt"
            ):
                self.assertTrue((results / name).exists())


if __name__ == "__main__":
    unittest.main()

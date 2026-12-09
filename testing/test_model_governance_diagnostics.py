import unittest

import numpy as np

from services.learning.test_diagnostics import (
    classification_metrics,
    split_label_diagnostics,
)
from stocks.models.train_xgboost_model import _build_promotion_decision


class ModelGovernanceDiagnosticsTest(unittest.TestCase):
    def test_split_label_diagnostics_flags_extreme_eval_imbalance(self):
        diagnostics = split_label_diagnostics(
            train=np.array([0, 1, 0, 1, 1, 0]),
            validation=np.array([1] * 9 + [0]),
            test=np.array([1] * 19 + [0]),
            max_eval_majority_baseline=0.80,
        )

        self.assertFalse(diagnostics["eval_split_healthy"])
        self.assertEqual(diagnostics["eval_split_issue"], "eval_majority_baseline_extreme")
        self.assertEqual(diagnostics["validation"]["majority_acc"], 0.9)
        self.assertEqual(diagnostics["test"]["majority_acc"], 0.95)

    def test_classification_metrics_include_balanced_accuracy_and_mcc(self):
        metrics = classification_metrics(
            y_true=np.array([1, 1, 1, 0]),
            y_pred=np.array([1, 1, 0, 0]),
        )

        self.assertEqual(metrics["accuracy"], 0.75)
        self.assertAlmostEqual(metrics["balanced_accuracy"], (2 / 3 + 1.0) / 2, places=4)
        self.assertGreater(metrics["mcc"], 0.0)

    def test_promotion_rejects_unhealthy_eval_split_even_with_high_accuracy(self):
        decision = _build_promotion_decision(
            symbol="RELIANCE",
            horizon=63,
            candidate_version=2,
            candidate_metrics={
                "dir_acc_val": 0.98,
                "baseline_up_acc": 0.95,
                "baseline_down_acc": 0.05,
                "baseline_prevdir_acc": 0.40,
                "val_test_gap": 0.01,
                "fit_status": "healthy",
                "eval_split_healthy": False,
                "eval_split_issue": "eval_majority_baseline_extreme",
                "eval_majority_baseline_acc": 0.95,
            },
            existing_entry={},
        )

        self.assertFalse(decision["promoted"])
        self.assertFalse(decision["eval_split_healthy"])
        self.assertTrue(decision["beats_baseline"])


if __name__ == "__main__":
    unittest.main()

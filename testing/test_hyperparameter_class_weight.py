import unittest

import numpy as np

from stocks.models.hyperparameter_tuning import compute_scale_pos_weight


class HyperparameterClassWeightTest(unittest.TestCase):
    def test_compute_scale_pos_weight_uses_negative_to_positive_ratio(self):
        y = np.array([0, 0, 0, 0, 1])

        self.assertEqual(compute_scale_pos_weight(y), 4.0)

    def test_compute_scale_pos_weight_falls_back_to_one_for_one_class(self):
        self.assertEqual(compute_scale_pos_weight(np.array([0, 0, 0])), 1.0)
        self.assertEqual(compute_scale_pos_weight(np.array([1, 1, 1])), 1.0)


if __name__ == "__main__":
    unittest.main()

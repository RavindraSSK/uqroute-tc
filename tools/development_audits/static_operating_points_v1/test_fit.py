"""Check inclusive score ties and infeasible forced referrals."""

import unittest

from tools.development_audits.static_operating_points_v1.fit import fit_cap


class TestStaticCap(unittest.TestCase):
    def test_boundary_ties_stay_together(self):
        fitted = fit_cap([0.1, 0.2, 0.2, 0.2, 0.3, 0.4, 0.4, None])
        self.assertEqual(fitted["threshold_inclusive"], 0.4)
        self.assertEqual(fitted["training_allowed_fallback"], 2)
        self.assertEqual(fitted["training_fallback_rows"], 1)

    def test_missing_scores_can_make_cap_infeasible(self):
        fitted = fit_cap([0.1, 0.2, None, None])
        self.assertFalse(fitted["feasible"])
        self.assertIsNone(fitted["threshold_inclusive"])

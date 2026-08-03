"""Regression coverage for the bundled clips2 / pred_results_female alignment."""

from __future__ import annotations

import json
import sys
import unittest
from collections import Counter
from pathlib import Path


CORE_PACKAGE = Path(__file__).resolve().parents[1]
PROJECT_ROOT = CORE_PACKAGE.parent
if str(CORE_PACKAGE) not in sys.path:
    sys.path.insert(0, str(CORE_PACKAGE))

from pipeline.ball_evidence import build_ball_evidence


class RealBallEvidenceDatasetTests(unittest.TestCase):
    def test_clips2_and_female_tracking_have_expected_safe_match_coverage(self) -> None:
        events = json.loads(
            (PROJECT_ROOT / "clips2" / "key_events_from_prediction_summary.json").read_text(encoding="utf-8")
        )["events"]
        prediction_summary = json.loads(
            (PROJECT_ROOT / "pred_results_female" / "prediction_summary.json").read_text(encoding="utf-8")
        )
        all_ball_analysis = json.loads(
            (PROJECT_ROOT / "pred_results_female" / "all_ball_analysis.json").read_text(encoding="utf-8")
        )

        evidence = build_ball_evidence(events, prediction_summary, all_ball_analysis)
        statuses = Counter(item["status"] for item in evidence.values())

        self.assertEqual(63, len(evidence))
        self.assertEqual(40, statuses["matched_high_confidence"])
        self.assertEqual(23, statuses["unmatched"])
        self.assertEqual(0, statuses["ambiguous"])
        self.assertEqual(0, statuses["matched_low_quality"])
        self.assertEqual(0, statuses["matched_without_analysis"])
        self.assertEqual(0, evidence[0]["provenance"]["segment_index"])
        self.assertEqual(1, evidence[1]["provenance"]["segment_index"])
        self.assertEqual(5, evidence[5]["provenance"]["segment_index"])


if __name__ == "__main__":
    unittest.main()

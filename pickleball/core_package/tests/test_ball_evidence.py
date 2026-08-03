"""Public-interface tests for high-confidence ball-tracking evidence."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path


CORE_PACKAGE = Path(__file__).resolve().parents[1]
if str(CORE_PACKAGE) not in sys.path:
    sys.path.insert(0, str(CORE_PACKAGE))

from pipeline.ball_evidence import build_ball_evidence


def _event(event_id: int, start: float, end: float) -> dict:
    return {
        "event_id": event_id,
        "event_start_timestamp": start,
        "event_end_timestamp": end,
    }


def _prediction(segment_index: int, start: float, end: float) -> dict:
    return {
        "segment_index": segment_index,
        "start": start,
        "end": end,
        "duration": end - start,
        "total_frames": 600,
        "visible_frames": 420,
    }


def _analysis(
    segment_index: int,
    *,
    visible_frames: int = 420,
    total_frames: int = 600,
    hits: int = 5,
    bounces: int = 4,
    crossings: int = 4,
) -> dict:
    return {
        "folder_idx": segment_index,
        "fps": 60,
        "total_frames": total_frames,
        "vis_time_info": {
            "vis_frame_count": visible_frames,
            "vis_start_clip_sec": 0.6,
            "vis_end_clip_sec": 8.4,
        },
        "hit_points": [{"frame": 60 + i * 40, "X": 100 + i, "Y": 200 + i} for i in range(hits)],
        "bounce_points": [{"frame": 80 + i * 40, "X": 300 + i, "Y": 400 + i, "distance_to_line": 1.0} for i in range(bounces)],
        "crossings": [{"frame": 70 + i * 40, "direction": "toward_up"} for i in range(crossings)],
        "ball_paths": [],
    }


class BuildBallEvidenceTests(unittest.TestCase):
    def test_returns_high_confidence_unique_time_match_with_safe_sustained_fact(self) -> None:
        result = build_ball_evidence(
            [_event(7, 10.00, 20.00)],
            [_prediction(3, 10.10, 19.90)],
            [_analysis(3)],
        )

        evidence = result[7]
        self.assertEqual("matched_high_confidence", evidence["status"])
        self.assertEqual(3, evidence["provenance"]["segment_index"])
        self.assertEqual("high", evidence["tracking_quality"])
        self.assertIn("sustained_rally", evidence["confirmed_fact_ids"])
        self.assertNotIn("court_zone", evidence)
        self.assertIn("court_zone_unavailable_without_profile", evidence["rejected_inferences"])

    def test_returns_unmatched_when_nearest_segment_exceeds_endpoint_tolerance(self) -> None:
        result = build_ball_evidence(
            [_event(7, 10.00, 20.00)],
            [_prediction(3, 10.16, 19.90)],
            [_analysis(3)],
        )

        evidence = result[7]
        self.assertEqual("unmatched", evidence["status"])
        self.assertEqual([], evidence["confirmed_fact_ids"])
        self.assertIn("no_unique_time_match", evidence["rejected_inferences"])

    def test_marks_competing_events_as_ambiguous_instead_of_reusing_one_segment(self) -> None:
        result = build_ball_evidence(
            [_event(1, 10.00, 20.00), _event(2, 10.05, 20.05)],
            [_prediction(3, 10.00, 20.00)],
            [_analysis(3)],
        )

        self.assertEqual("ambiguous", result[1]["status"])
        self.assertEqual("ambiguous", result[2]["status"])
        self.assertEqual([], result[1]["confirmed_fact_ids"])
        self.assertEqual([], result[2]["confirmed_fact_ids"])

    def test_low_tracking_quality_keeps_metrics_but_withholds_commentary_facts(self) -> None:
        result = build_ball_evidence(
            [_event(7, 10.00, 20.00)],
            [_prediction(3, 10.00, 20.00)],
            [_analysis(3, visible_frames=90, total_frames=600)],
        )

        evidence = result[7]
        self.assertEqual("matched_low_quality", evidence["status"])
        self.assertEqual("low", evidence["tracking_quality"])
        self.assertEqual(5, evidence["metrics"]["hit_count"])
        self.assertEqual([], evidence["confirmed_fact_ids"])
        self.assertIn("tracking_quality_below_prompt_threshold", evidence["rejected_inferences"])

    def test_brief_rally_is_a_safe_fact_and_never_uses_raw_pixel_zone(self) -> None:
        result = build_ball_evidence(
            [_event(7, 10.00, 20.00)],
            [_prediction(3, 10.00, 20.00)],
            [_analysis(3, hits=2, bounces=1, crossings=1)],
        )

        evidence = result[7]
        self.assertEqual("matched_high_confidence", evidence["status"])
        self.assertIn("brief_rally", evidence["confirmed_fact_ids"])
        self.assertNotIn("front_court", " ".join(evidence["confirmed_fact_ids"]))
        self.assertNotIn("back_court", " ".join(evidence["confirmed_fact_ids"]))


if __name__ == "__main__":
    unittest.main()

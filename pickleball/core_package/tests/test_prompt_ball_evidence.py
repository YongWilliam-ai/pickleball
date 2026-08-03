"""Regression tests for merging safe ball evidence into the active Cantonese facts block."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path


CORE_PACKAGE = Path(__file__).resolve().parents[1]
if str(CORE_PACKAGE) not in sys.path:
    sys.path.insert(0, str(CORE_PACKAGE))

from run_simple_commentary import _build_facts_block, _build_prompt


def _score_event() -> dict:
    return {
        "event": "score",
        "state_after": {
            "players": {"p1": "ANNA LEIGH WATERS", "p2": "KATE FAHEY"},
            "current_game_points": {"p1": 1, "p2": 0},
            "server_side": 1,
        },
        "meta": {"point_winner": 1},
    }


class PromptBallEvidenceTests(unittest.TestCase):
    def test_high_confidence_tracking_adds_only_neutral_rally_rhythm(self) -> None:
        block = _build_facts_block(
            _score_event(),
            "zh",
            ball_evidence={
                "status": "matched_high_confidence",
                "tracking_quality": "high",
                "confirmed_facts_zh": ["球軌跡證據：回合有連續來回。"],
            },
        )

        self.assertIn("已确认本分得分方：Waters", block)
        self.assertIn("这分过后比分：1-0", block)
        self.assertIn("球軌跡證據：回合有連續來回。", block)
        self.assertNotIn("在前场", block)
        self.assertNotIn("在后场", block)
        self.assertNotIn("贴近厨房线", block)
        self.assertNotIn("最后落点", block)

    def test_low_quality_tracking_does_not_change_event_facts(self) -> None:
        event = _score_event()
        baseline = _build_facts_block(event, "zh")
        with_low_quality = _build_facts_block(
            event,
            "zh",
            ball_evidence={
                "status": "matched_low_quality",
                "tracking_quality": "low",
                "confirmed_facts_zh": ["球軌跡證據：回合有連續來回。"],
            },
        )

        self.assertEqual(baseline, with_low_quality)

    def test_side_out_score_and_server_facts_are_not_replaced_by_ball_evidence(self) -> None:
        event = {
            "event": "side_out",
            "state_after": {
                "players": {"p1": "ANNA LEIGH WATERS", "p2": "KATE FAHEY"},
                "current_game_points": {"p1": 4, "p2": 3},
                "server_side": 2,
            },
            "meta": {},
        }
        block = _build_facts_block(
            event,
            "zh",
            ball_evidence={
                "status": "matched_high_confidence",
                "tracking_quality": "high",
                "confirmed_facts_zh": ["球軌跡證據：回合較短。"],
            },
        )

        self.assertIn("side-out", block)
        self.assertIn("不加分", block)
        self.assertIn("下一分准备发球方：Fahey", block)
        self.assertNotIn("这分过后比分", block)
        self.assertIn("球軌跡證據：回合較短。", block)

    def test_ball_evidence_never_invents_an_actor_when_event_data_has_none(self) -> None:
        event = {
            "event": "unknown",
            "state_after": {"current_game_points": {"p1": 7, "p2": 6}},
            "meta": {},
        }
        block = _build_facts_block(
            event,
            "zh",
            ball_evidence={
                "status": "matched_high_confidence",
                "tracking_quality": "high",
                "confirmed_facts_zh": ["球軌跡證據：回合有連續來回。"],
            },
        )

        self.assertIn("这分过后比分：7-6", block)
        self.assertIn("球軌跡證據：回合有連續來回。", block)
        self.assertNotIn("Waters", block)
        self.assertNotIn("Fahey", block)

    def test_cantonese_prompt_keeps_detailed_commentary_strategy_and_safety_limits(self) -> None:
        event = {
            "event": "score",
            "key_events": ["drive", "volley", "forced_error"],
            "state_after": {
                "players": {"p1": "ANNA LEIGH WATERS", "p2": "KATE FAHEY"},
                "current_game_points": {"p1": 1, "p2": 0},
                "server_side": 1,
            },
            "meta": {"point_winner": 1},
        }

        prompt = _build_prompt(
            event,
            10.73,
            "style1",
            "zh",
            ball_evidence={
                "status": "matched_high_confidence",
                "tracking_quality": "high",
                "confirmed_facts_zh": ["球軌跡證據：回合有連續來回。"],
            },
        )

        self.assertIn("長片段或有「連續來回」證據時", prompt)
        self.assertIn("有 drive 就可寫", prompt)
        self.assertIn("有 volley 就可寫", prompt)
        self.assertIn("有 forced_error 就寫", prompt)
        self.assertIn("結果同比分要靠近結尾", prompt)
        self.assertIn("短片段或冇安全節奏事實時", prompt)
        self.assertIn("唔可以推斷邊位球員執行", prompt)
        self.assertIn("唔可以把它解讀成前後場、廚房線、落點、球速、戰術或任何球員動作", prompt)


if __name__ == "__main__":
    unittest.main()
